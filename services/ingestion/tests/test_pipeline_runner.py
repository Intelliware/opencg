from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

import pytest
from opencg_ingestion import pipeline_runner
from opencg_ingestion.chunking import Chunk
from opencg_ingestion.connectors.git import GitDocument
from opencg_pipeline.providers import EmbeddingResult
from opencg_shared import openCGConfig
from opencg_shared.config import EmbeddingProfileCfg


class _Catalog:
    inserted: ClassVar[list[str]] = []

    def __init__(self, dsn: str) -> None:
        self.inserted = []
        _Catalog.inserted = self.inserted

    async def connect(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def insert_entity(self, **kwargs) -> None:
        self.inserted.append(kwargs["entity_id"])


class _Vector:
    upserts: ClassVar[list[str]] = []

    def __init__(self, **kwargs) -> None:
        self.upserts = []
        _Vector.upserts = self.upserts

    async def ensure_collection(self, source: str) -> None:
        return None

    async def upsert(self, *, entity_id: str, **kwargs) -> None:
        self.upserts.append(entity_id)

    async def close(self) -> None:
        return None


class _Embeddings:
    def __init__(self, **kwargs) -> None:
        return None

    async def embed(self, text: str) -> EmbeddingResult:
        return EmbeddingResult(
            vector=[0.1, 0.2],
            tokens_in=2,
            model="test",
            provider="ollama",
        )

    async def close(self) -> None:
        return None


class _Chat:
    model = "test-chat"

    def __init__(self, **kwargs) -> None:
        return None

    async def close(self) -> None:
        return None


@dataclass
class _Span:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None

    def set_attribute(self, *args, **kwargs):
        return None

    def record_exception(self, *args, **kwargs):
        return None


class _Tracer:
    def start_as_current_span(self, name: str, **_kwargs) -> _Span:
        return _Span()


@pytest.mark.asyncio
async def test_extractor_timeout_does_not_abort_chunk_loop(monkeypatch):
    calls: list[str] = []

    async def timeout_extract(**kwargs):
        calls.append(kwargs["chunk_entity_id"])
        raise TimeoutError("slow model")

    async def vocab(*args, **kwargs):
        return ["depends_on"]

    monkeypatch.setattr(pipeline_runner, "CatalogStore", _Catalog)
    monkeypatch.setattr(pipeline_runner, "VectorIndex", _Vector)
    monkeypatch.setattr(pipeline_runner, "OllamaEmbeddings", _Embeddings)
    monkeypatch.setattr(pipeline_runner, "OllamaChat", _Chat)
    monkeypatch.setattr(pipeline_runner, "setup_otel", lambda *args, **kwargs: _Tracer())
    monkeypatch.setattr(pipeline_runner, "load_vocabulary", vocab)
    monkeypatch.setattr(pipeline_runner, "extract_for_chunk", timeout_extract)
    monkeypatch.setattr(pipeline_runner, "is_code_path", lambda path: False)
    monkeypatch.setattr(
        pipeline_runner,
        "chunk_text",
        lambda text, **kwargs: [Chunk(index=0, text="one"), Chunk(index=1, text="two")],
    )

    doc = GitDocument(
        entity_id="parent",
        title="README.md",
        body="one\n\ntwo",
        source="git",
        source_uri="git://repo/README.md",
        source_revision="abc",
        content_hash="hash",
        metadata={"path": "README.md"},
    )
    parents, chunks = await pipeline_runner.ingest_documents(
        [doc],
        cfg=openCGConfig(),
    )

    assert (parents, chunks) == (1, 2)
    assert len(calls) == 2
    assert len(_Catalog.inserted) == 3  # parent + both chunks
    assert len(_Vector.upserts) == 2


@pytest.mark.asyncio
async def test_document_limit_stops_before_second_parent(monkeypatch):
    async def vocab(*args, **kwargs):
        return []

    monkeypatch.setattr(pipeline_runner, "CatalogStore", _Catalog)
    monkeypatch.setattr(pipeline_runner, "VectorIndex", _Vector)
    monkeypatch.setattr(pipeline_runner, "OllamaEmbeddings", _Embeddings)
    monkeypatch.setattr(pipeline_runner, "setup_otel", lambda *args, **kwargs: _Tracer())
    monkeypatch.setattr(pipeline_runner, "load_vocabulary", vocab)
    monkeypatch.setattr(pipeline_runner, "is_code_path", lambda path: False)
    monkeypatch.setattr(
        pipeline_runner,
        "chunk_text",
        lambda text, **kwargs: [Chunk(index=0, text=text)],
    )
    cfg = openCGConfig()
    cfg.providers.extraction.enabled = False
    docs = [
        GitDocument(
            entity_id=f"parent-{index}",
            title=f"{index}.md",
            body=f"document {index}",
            source="git",
            source_uri=f"git://repo/{index}.md",
            source_revision="abc",
            content_hash=f"hash-{index}",
            metadata={"path": f"{index}.md"},
        )
        for index in range(2)
    ]

    summary = await pipeline_runner.ingest_documents(
        docs,
        cfg=cfg,
        max_documents=1,
    )

    assert summary.parents == 1
    assert summary.chunks == 1
    assert summary.documents_truncated is True
    assert len(_Catalog.inserted) == 2


@pytest.mark.asyncio
async def test_chunk_limit_stops_downstream_work(monkeypatch):
    extract_calls: list[str] = []

    async def vocab(*args, **kwargs):
        return ["related_to"]

    async def extract(**kwargs):
        extract_calls.append(kwargs["chunk_entity_id"])
        from opencg_shared import ExtractionResult

        return ExtractionResult(concepts=[], relations=[]), None

    monkeypatch.setattr(pipeline_runner, "CatalogStore", _Catalog)
    monkeypatch.setattr(pipeline_runner, "VectorIndex", _Vector)
    monkeypatch.setattr(pipeline_runner, "OllamaEmbeddings", _Embeddings)
    monkeypatch.setattr(pipeline_runner, "OllamaChat", _Chat)
    monkeypatch.setattr(pipeline_runner, "setup_otel", lambda *args, **kwargs: _Tracer())
    monkeypatch.setattr(pipeline_runner, "load_vocabulary", vocab)
    monkeypatch.setattr(pipeline_runner, "extract_for_chunk", extract)
    monkeypatch.setattr(pipeline_runner, "is_code_path", lambda path: False)
    monkeypatch.setattr(
        pipeline_runner,
        "chunk_text",
        lambda text, **kwargs: [
            Chunk(index=0, text="one"),
            Chunk(index=1, text="two"),
            Chunk(index=2, text="three"),
        ],
    )
    doc = GitDocument(
        entity_id="parent",
        title="README.md",
        body="one two three",
        source="git",
        source_uri="git://repo/README.md",
        source_revision="abc",
        content_hash="hash",
        metadata={"path": "README.md"},
    )

    summary = await pipeline_runner.ingest_documents(
        [doc],
        cfg=openCGConfig(),
        max_chunks=2,
    )

    assert summary.parents == 1
    assert summary.chunks == 2
    assert summary.chunks_truncated is True
    assert len(_Catalog.inserted) == 3
    assert len(_Vector.upserts) == 2
    assert len(extract_calls) == 2


# --- observability ---------------------------------------------------------------


def _sample(name: str, labels: dict[str, str]) -> float:
    from opencg_shared import metrics

    return metrics.REGISTRY.get_sample_value(name, labels) or 0.0


def _text_only(monkeypatch):
    async def vocab(*args, **kwargs):
        return []

    monkeypatch.setattr(pipeline_runner, "CatalogStore", _Catalog)
    monkeypatch.setattr(pipeline_runner, "VectorIndex", _Vector)
    monkeypatch.setattr(pipeline_runner, "OllamaEmbeddings", _Embeddings)
    monkeypatch.setattr(pipeline_runner, "setup_otel", lambda *args, **kwargs: _Tracer())
    monkeypatch.setattr(pipeline_runner, "load_vocabulary", vocab)
    monkeypatch.setattr(pipeline_runner, "is_code_path", lambda path: False)
    monkeypatch.setattr(
        pipeline_runner, "chunk_text", lambda text, **kwargs: [Chunk(index=0, text=text)]
    )


def _doc(index: int) -> GitDocument:
    return GitDocument(
        entity_id=f"obs-parent-{index}",
        title=f"{index}.md",
        body=f"document {index}",
        source="git",
        source_uri=f"git://repo/{index}.md",
        source_revision="abc",
        content_hash=f"hash-{index}",
        metadata={"path": f"{index}.md"},
    )


@pytest.mark.asyncio
async def test_ingest_embedding_tokens_are_counted(monkeypatch):
    _text_only(monkeypatch)
    cfg = openCGConfig()
    cfg.providers.extraction.enabled = False
    labels = {
        "stage": "ingest_embed",
        "model": "test",
        "provider": "ollama",
        "tenant": cfg.tenant,
        "direction": "in",
    }
    before = _sample("opencg_tokens_total", labels)
    await pipeline_runner.ingest_documents([_doc(0), _doc(1)], cfg=cfg)
    # _Embeddings reports 2 tokens per chunk; one chunk per document.
    assert _sample("opencg_tokens_total", labels) == before + 4


@pytest.mark.asyncio
async def test_run_counts_success_and_failure(monkeypatch):
    from opencg_ingestion.connectors import git as git_connector

    _text_only(monkeypatch)
    cfg = openCGConfig()
    cfg.providers.extraction.enabled = False
    ok = {"connector": "git", "status": "succeeded"}
    failed = {"connector": "git", "status": "failed"}
    ok_before = _sample("opencg_ingestion_runs_total", ok)
    failed_before = _sample("opencg_ingestion_runs_total", failed)
    chunks_before = _sample("opencg_ingestion_chunks_total", {"connector": "git"})

    monkeypatch.setattr(git_connector, "ingest_repo", lambda url, tenant, **kwargs: [_doc(0)])
    await pipeline_runner.run("https://example.com/repo.git", cfg, run_id="run-1")
    assert _sample("opencg_ingestion_runs_total", ok) == ok_before + 1
    assert _sample("opencg_ingestion_chunks_total", {"connector": "git"}) == chunks_before + 1

    def refuse(url, tenant, **kwargs):
        raise RuntimeError("clone refused")

    monkeypatch.setattr(git_connector, "ingest_repo", refuse)
    with pytest.raises(RuntimeError):
        await pipeline_runner.run("https://example.com/repo.git", cfg)
    assert _sample("opencg_ingestion_runs_total", failed) == failed_before + 1


@pytest.mark.asyncio
@pytest.mark.parametrize("profile_on", [True, False])
async def test_document_profile_switch_reaches_the_connector_titles(monkeypatch, profile_on):
    from opencg_ingestion.connectors import git as git_connector

    _text_only(monkeypatch)
    seen: list[bool] = []

    def ingest_repo(url, tenant, *, content_titles):
        seen.append(content_titles)
        return []

    monkeypatch.setattr(git_connector, "ingest_repo", ingest_repo)
    cfg = openCGConfig()
    cfg.providers.extraction.enabled = False
    cfg.retrieval.basics.document_profile = profile_on
    await pipeline_runner.run("https://example.com/repo.git", cfg)
    assert seen == [profile_on]


@pytest.mark.asyncio
@pytest.mark.parametrize(("path", "headings"), [("guide.md", True), ("config.yaml", False)])
async def test_only_markdown_text_gets_heading_paths(monkeypatch, path, headings):
    _text_only(monkeypatch)
    calls: list[bool] = []

    def chunk_text(text, **kwargs):
        calls.append(kwargs["headings"])
        return [Chunk(index=0, text=text)]

    monkeypatch.setattr(pipeline_runner, "chunk_text", chunk_text)
    cfg = openCGConfig()
    cfg.providers.extraction.enabled = False
    doc = _doc(0)
    doc.metadata = {"path": path}
    await pipeline_runner.ingest_documents([doc], cfg=cfg)
    assert calls == [headings]


@pytest.mark.asyncio
async def test_classification_reaches_catalogue_and_vector_payload(monkeypatch):
    _text_only(monkeypatch)
    payloads: list[dict] = []
    classes: list[str] = []

    class Vector(_Vector):
        async def upsert(self, *, entity_id: str, **kwargs) -> None:
            payloads.append(kwargs["payload"])

    class Catalog(_Catalog):
        async def insert_entity(self, **kwargs) -> None:
            classes.append(kwargs["classification"])

    monkeypatch.setattr(pipeline_runner, "VectorIndex", Vector)
    monkeypatch.setattr(pipeline_runner, "CatalogStore", Catalog)
    cfg = openCGConfig()
    cfg.providers.extraction.enabled = False
    await pipeline_runner.ingest_documents([_doc(0)], cfg=cfg, classification="confidential:legal")
    assert classes and set(classes) == {"confidential:legal"}  # parent and chunk rows
    assert payloads and {p["classification"] for p in payloads} == {"confidential:legal"}


# --- embedded text and profile (improve-retrieval-basics, design D3) ---------


def test_embedding_input_fills_the_profile_template():
    cfg = openCGConfig()
    assert (
        pipeline_runner.embedding_input(cfg, title="NSF Fee", heading_path="Fees > NSF", text="x")
        == "search_document: NSF Fee\nFees > NSF\n\nx"
    )
    assert (
        pipeline_runner.embedding_input(cfg, title="NSF Fee", heading_path="", text="x")
        == "search_document: NSF Fee\n\nx"
    )
    assert pipeline_runner.embedding_input(cfg, title="", heading_path="", text="x") == (
        "search_document: x"
    )


@pytest.mark.parametrize(
    ("template", "title", "expected"),
    [
        ("Passage:\n{text}", "", "Passage:\nx"),  # a leading literal line is kept
        ("{title}\nPassage: {text}", "", "Passage: x"),
        ("Title: {title}\n\n{text}", "", "Title: \n\nx"),  # a literal with a field is kept
        ("{{tag}} {title}\n{text}", "T", "{tag} T\nx"),  # escaped braces are literal
    ],
)
def test_embedding_input_keeps_literal_text(template, title, expected):
    cfg = openCGConfig()
    cfg.embeddings.profile = EmbeddingProfileCfg(document_prefix="", document_template=template)
    assert pipeline_runner.embedding_input(cfg, title=title, heading_path="", text="x") == expected


def test_embedding_input_off_is_the_raw_chunk():
    cfg = openCGConfig()
    cfg.retrieval.basics.document_profile = False
    assert pipeline_runner.embedding_input(cfg, title="T", heading_path="H", text="x") == "x"


@pytest.mark.asyncio
@pytest.mark.parametrize("profile_on", [True, False])
async def test_chunks_embed_the_profile_text_and_store_the_raw_text(monkeypatch, profile_on):
    embedded: list[str] = []
    payloads: list[dict] = []
    bodies: list[str] = []

    class _RecordingEmbeddings(_Embeddings):
        async def embed(self, text: str) -> EmbeddingResult:
            embedded.append(text)
            return await super().embed(text)

    class _RecordingVector(_Vector):
        async def upsert(self, *, entity_id: str, **kwargs) -> None:
            payloads.append(kwargs["payload"])

    class _RecordingCatalog(_Catalog):
        async def insert_entity(self, **kwargs) -> None:
            bodies.append(kwargs["body"])

    monkeypatch.setattr(pipeline_runner, "CatalogStore", _RecordingCatalog)
    monkeypatch.setattr(pipeline_runner, "VectorIndex", _RecordingVector)
    monkeypatch.setattr(pipeline_runner, "OllamaEmbeddings", _RecordingEmbeddings)
    monkeypatch.setattr(pipeline_runner, "setup_otel", lambda *args, **kwargs: _Tracer())
    monkeypatch.setattr(pipeline_runner, "is_code_path", lambda path: False)
    monkeypatch.setattr(
        pipeline_runner,
        "chunk_text",
        lambda text, **kwargs: [
            Chunk(index=0, text="the fee is ten", metadata={"heading_path": "Fees"})
        ],
    )
    cfg = openCGConfig()
    cfg.providers.extraction.enabled = False
    cfg.retrieval.basics.document_profile = profile_on
    doc = GitDocument(
        entity_id="parent",
        title="NSF Fee Procedure",
        body="the fee is ten",
        source="git",
        source_uri="git://repo/nsf.md",
        source_revision="abc",
        content_hash="hash",
        metadata={"path": "nsf.md"},
    )
    await pipeline_runner.ingest_documents([doc], cfg=cfg)

    if profile_on:
        assert embedded == ["search_document: NSF Fee Procedure\nFees\n\nthe fee is ten"]
        assert payloads[0]["embed_profile"] == "nomic-v1"
        assert payloads[0]["embed_profile_fingerprint"] == (
            cfg.embeddings.profile.document_fingerprint
        )
    else:
        assert embedded == ["the fee is ten"]
        assert "embed_profile" not in payloads[0]
        assert "embed_profile_fingerprint" not in payloads[0]
    assert payloads[0]["text"] == "the fee is ten"
    assert bodies[-1] == "the fee is ten"  # the chunk row stores the raw text


# --- declared document links (add-document-links, design D4) ---------------------


def _link_env(monkeypatch):
    async def vocab(*args, **kwargs):
        return []

    monkeypatch.setattr(pipeline_runner, "CatalogStore", _Catalog)
    monkeypatch.setattr(pipeline_runner, "VectorIndex", _Vector)
    monkeypatch.setattr(pipeline_runner, "OllamaEmbeddings", _Embeddings)
    monkeypatch.setattr(pipeline_runner, "setup_otel", lambda *args, **kwargs: _Tracer())
    monkeypatch.setattr(pipeline_runner, "load_vocabulary", vocab)
    monkeypatch.setattr(pipeline_runner, "is_code_path", lambda path: path.suffix == ".py")
    monkeypatch.setattr(
        pipeline_runner, "chunk_text", lambda text, **kwargs: [Chunk(index=0, text=text)]
    )

    async def no_code(tracer, doc, path):
        return [Chunk(index=0, text=doc.body)], None

    monkeypatch.setattr(pipeline_runner, "_extract_code", no_code)


def _link_doc(path: str, body: str = "---\nrefers_to: x\n---\n# T\n") -> GitDocument:
    return GitDocument(
        entity_id=f"id-{path}",
        title=path,
        body=body,
        source="git",
        source_uri=f"git://repo/{path}",
        source_revision="rev-1",
        content_hash=f"hash-{path}",
        metadata={"path": path},
    )


@pytest.mark.asyncio
async def test_links_imported_for_markdown_with_extraction_off(monkeypatch):
    _link_env(monkeypatch)
    calls: list[dict] = []

    async def record(**kwargs):
        calls.append(kwargs)
        return "ok"

    monkeypatch.setattr(pipeline_runner, "import_document_links", record)
    cfg = openCGConfig()
    cfg.providers.extraction.enabled = False
    summary = await pipeline_runner.ingest_documents(
        [
            _link_doc("a.md"),
            _link_doc("b.MARKDOWN"),
            _link_doc("c.txt"),
            _link_doc("d.py", "x = 1\n"),
        ],
        cfg=cfg,
        run_id="ingest-42",
    )
    assert summary.parents == 4
    assert [c["source_uri"] for c in calls] == ["git://repo/a.md", "git://repo/b.MARKDOWN"]
    first = calls[0]
    assert first["document_entity_id"] == "id-a.md"
    assert first["content_hash"] == "hash-a.md"
    assert first["source_revision"] == "rev-1"
    assert first["front_matter_keys"] == {"refers_to": "refers_to", "related": "related_to"}
    assert first["markdown_links"] is True
    assert first["correlation_id"] == "ingest-42"


@pytest.mark.asyncio
async def test_links_switch_off(monkeypatch):
    _link_env(monkeypatch)
    calls: list[dict] = []

    async def record(**kwargs):
        calls.append(kwargs)
        return "ok"

    monkeypatch.setattr(pipeline_runner, "import_document_links", record)
    cfg = openCGConfig()
    cfg.providers.extraction.enabled = False
    cfg.graph.document_links.enabled = False
    await pipeline_runner.ingest_documents([_link_doc("a.md")], cfg=cfg)
    assert calls == []


@pytest.mark.asyncio
async def test_link_failure_does_not_fail_the_ingest(monkeypatch):
    """The real import against a catalogue without a pool fails, is counted, and the
    document's chunks are still written."""
    _link_env(monkeypatch)
    cfg = openCGConfig()
    cfg.providers.extraction.enabled = False
    summary = await pipeline_runner.ingest_documents(
        [_link_doc("a.md"), _link_doc("b.md")], cfg=cfg
    )
    assert (summary.parents, summary.chunks) == (2, 2)
    assert len(_Catalog.inserted) == 4
    assert len(_Vector.upserts) == 2
