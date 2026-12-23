from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

import pytest
from opencg_ingestion import pipeline_runner, sync
from opencg_ingestion.chunking import Chunk
from opencg_ingestion.connectors.git import GitDocument, _stable_id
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

    # add-document-understanding: the skip rule's read and the two writes.
    async def understanding_state(self, **kwargs):
        return None

    async def store_understanding(self, **kwargs) -> bool:
        return True

    async def record_understanding_failure(self, **kwargs) -> None:
        return None

    async def now(self):
        from datetime import UTC, datetime

        return datetime(2026, 12, 10, tzinfo=UTC)

    async def stale_entities(self, **kwargs) -> list:
        return []

    async def tombstoned_chunk_ids(self, **kwargs) -> list:
        return []

    def _require_pool(self):
        return _NoPool()


class _NoPool:
    """Ontology reads and the name-match pass are best-effort: an unusable pool."""

    def acquire(self):
        raise RuntimeError("no database in this test")


class _Vector:
    upserts: ClassVar[list[str]] = []

    def __init__(self, **kwargs) -> None:
        self.upserts = []
        _Vector.upserts = self.upserts

    async def ensure_collection(self, source: str) -> None:
        return None

    async def upsert(self, *, entity_id: str, **kwargs) -> None:
        self.upserts.append(entity_id)

    async def delete(self, **kwargs) -> None:
        return None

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
    """Stub chat client: no test in this file makes a real model call."""

    model = "test-chat"
    provider = "ollama"
    calls: ClassVar[list[str]] = []

    def __init__(self, **kwargs) -> None:
        return None

    async def chat(self, *, system, user, response_schema=None):
        from opencg_pipeline.providers import ChatResult

        _Chat.calls.append(user)
        text = "A policy that sets out how staff report suspected wrongdoing and who handles it."
        return ChatResult(
            content=f'{{"understanding": "{text}"}}', tokens_in=10, tokens_out=5, model=self.model
        )

    async def close(self) -> None:
        return None


@pytest.fixture(autouse=True)
def _stub_chat(monkeypatch):
    _Chat.calls = []
    monkeypatch.setattr(pipeline_runner, "build_chat", lambda endpoint: _Chat())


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


def _cfg_with_chat() -> openCGConfig:
    return openCGConfig.model_validate(
        {"providers": {"chat": {"provider": "ollama", "base_url": "http://x", "model": "m"}}}
    )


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
    monkeypatch.setattr(pipeline_runner, "build_embeddings", lambda cfg: _Embeddings())
    monkeypatch.setattr(pipeline_runner, "build_chat", lambda cfg: _Chat())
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
        cfg=_cfg_with_chat(),
        tenant="default",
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
    monkeypatch.setattr(sync, "CatalogStore", _Catalog)
    monkeypatch.setattr(pipeline_runner, "VectorIndex", _Vector)
    monkeypatch.setattr(pipeline_runner, "build_embeddings", lambda cfg: _Embeddings())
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
        tenant="default",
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
    monkeypatch.setattr(pipeline_runner, "build_embeddings", lambda cfg: _Embeddings())
    monkeypatch.setattr(pipeline_runner, "build_chat", lambda cfg: _Chat())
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
        cfg=_cfg_with_chat(),
        tenant="default",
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
    monkeypatch.setattr(sync, "CatalogStore", _Catalog)
    monkeypatch.setattr(pipeline_runner, "VectorIndex", _Vector)
    monkeypatch.setattr(pipeline_runner, "build_embeddings", lambda cfg: _Embeddings())
    monkeypatch.setattr(pipeline_runner, "setup_otel", lambda *args, **kwargs: _Tracer())
    monkeypatch.setattr(pipeline_runner, "load_vocabulary", vocab)
    monkeypatch.setattr(pipeline_runner, "is_code_path", lambda path: False)
    monkeypatch.setattr(
        pipeline_runner, "chunk_text", lambda text, **kwargs: [Chunk(index=0, text=text)]
    )


def _doc(index: int) -> GitDocument:
    # A stable ID, as the connector framework checks it on every fetched document.
    return GitDocument(
        entity_id=_stable_id("default", f"git://repo/{index}.md"),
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
    await pipeline_runner.ingest_documents([_doc(0), _doc(1)], cfg=cfg, tenant="default")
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
    await pipeline_runner.run("https://example.com/repo.git", cfg, "default", run_id="run-1")
    assert _sample("opencg_ingestion_runs_total", ok) == ok_before + 1
    assert _sample("opencg_ingestion_chunks_total", {"connector": "git"}) == chunks_before + 1

    def refuse(url, tenant, **kwargs):
        raise RuntimeError("clone refused")

    monkeypatch.setattr(git_connector, "ingest_repo", refuse)
    with pytest.raises(RuntimeError):
        await pipeline_runner.run("https://example.com/repo.git", cfg, "default")
    assert _sample("opencg_ingestion_runs_total", failed) == failed_before + 1


@pytest.mark.asyncio
@pytest.mark.parametrize("profile_on", [True, False])
async def test_document_profile_switch_reaches_the_connector_titles(monkeypatch, profile_on):
    from opencg_ingestion.connectors import git as git_connector

    _text_only(monkeypatch)
    seen: list[bool] = []

    def ingest_repo(url, tenant, *, content_titles, unreadable):
        seen.append(content_titles)
        return []

    monkeypatch.setattr(git_connector, "ingest_repo", ingest_repo)
    cfg = openCGConfig()
    cfg.providers.extraction.enabled = False
    cfg.retrieval.basics.document_profile = profile_on
    await pipeline_runner.run("https://example.com/repo.git", cfg, "default")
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
    await pipeline_runner.ingest_documents([doc], cfg=cfg, tenant="default")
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
    await pipeline_runner.ingest_documents(
        [_doc(0)], cfg=cfg, tenant="default", classification="confidential:legal"
    )
    assert classes and set(classes) == {"confidential:legal"}  # parent and chunk rows
    assert payloads and {p["classification"] for p in payloads} == {"confidential:legal"}


@pytest.mark.asyncio
async def test_declared_versions_reach_the_document_and_chunk_rows(monkeypatch):
    _text_only(monkeypatch)
    rows: list[dict] = []

    class Catalog(_Catalog):
        async def insert_entity(self, **kwargs) -> None:
            rows.append(kwargs)

    monkeypatch.setattr(pipeline_runner, "CatalogStore", Catalog)
    cfg = openCGConfig()
    cfg.providers.extraction.enabled = False
    doc = _doc(0)
    doc.metadata = {"path": "0.md", "doc_id": "fee-v1", "superseded_by": ["fee"]}
    await pipeline_runner.ingest_documents([doc], cfg=cfg, tenant="default")
    assert [r.get("parent_entity_id") for r in rows] == [None, doc.entity_id]
    for row in rows:  # the document row and its chunk
        assert row["metadata"]["doc_id"] == "fee-v1"
        assert row["metadata"]["superseded_by"] == ["fee"]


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
    monkeypatch.setattr(pipeline_runner, "build_embeddings", lambda cfg: _RecordingEmbeddings())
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
    await pipeline_runner.ingest_documents([doc], cfg=cfg, tenant="default")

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


class _FlakyEmbeddings(_Embeddings):
    """Answers chunk 0 with `failure`, every other chunk normally."""

    failure: ClassVar[BaseException] = RuntimeError("unset")

    async def embed(self, text: str) -> EmbeddingResult:
        if "document 0" in text:
            raise self.failure
        return await super().embed(text)


@pytest.mark.asyncio
async def test_invalid_embedding_response_skips_the_chunk(monkeypatch, caplog):
    from opencg_pipeline.providers import ProviderResponseError

    _text_only(monkeypatch)
    _FlakyEmbeddings.failure = ProviderResponseError("embeddings response has no `data` list")
    monkeypatch.setattr(pipeline_runner, "build_embeddings", lambda cfg: _FlakyEmbeddings())
    cfg = openCGConfig()
    cfg.providers.extraction.enabled = False
    await pipeline_runner.ingest_documents([_doc(0), _doc(1)], cfg=cfg, tenant="default")
    # Document 1's chunk is embedded and stored; document 0's is logged and skipped.
    assert len(_Vector.upserts) == 1
    assert "embed failed for git://repo/0.md chunk 0" in caplog.text


@pytest.mark.asyncio
async def test_ollama_missing_embedding_still_fails_the_run(monkeypatch):
    _text_only(monkeypatch)
    _FlakyEmbeddings.failure = RuntimeError("Ollama returned no embedding")
    monkeypatch.setattr(pipeline_runner, "build_embeddings", lambda cfg: _FlakyEmbeddings())
    cfg = openCGConfig()
    cfg.providers.extraction.enabled = False
    with pytest.raises(RuntimeError, match="no embedding"):
        await pipeline_runner.ingest_documents([_doc(0), _doc(1)], cfg=cfg, tenant="default")


# --- descriptions (add-entity-descriptions) -----------------------------------

_POLICY = (
    "---\ntitle: Whistleblower\nsummary: How employees report suspected wrongdoing.\n"
    "owner: Chief Human Resources Officer\ndoc_type: policy\n---\n"
    "# Whistleblower\n\n"
    "This policy explains how staff raise concerns in confidence and what happens next.\n\n"
    "## Fees\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"
)


def _policy_doc(*, described: bool) -> GitDocument:
    from opencg_ingestion.describe import document_fields

    fields = document_fields(_POLICY, "policy.md")
    return GitDocument(
        entity_id="policy",
        title="Whistleblower",
        body=_POLICY,
        source="git",
        source_uri="git://repo/policy.md",
        source_revision="abc",
        content_hash="hash",
        metadata={"path": "policy.md", "ext": ".md", **(fields.metadata if described else {})},
        description=fields.description if described else None,
        owner=fields.owner if described else None,
    )


async def _ingest_recording(monkeypatch, doc: GitDocument, *, chunks: list[Chunk]):
    rows: list[dict] = []
    embedded: list[str] = []
    payloads: list[dict] = []

    class Catalog(_Catalog):
        async def insert_entity(self, **kwargs) -> None:
            rows.append(kwargs)

    class Embeddings(_Embeddings):
        async def embed(self, text: str) -> EmbeddingResult:
            embedded.append(text)
            return await super().embed(text)

    class Vector(_Vector):
        async def upsert(self, *, entity_id: str, **kwargs) -> None:
            payloads.append(kwargs["payload"])

    _text_only(monkeypatch)
    monkeypatch.setattr(pipeline_runner, "CatalogStore", Catalog)
    monkeypatch.setattr(pipeline_runner, "build_embeddings", lambda cfg: Embeddings())
    monkeypatch.setattr(pipeline_runner, "VectorIndex", Vector)
    monkeypatch.setattr(pipeline_runner, "chunk_text", lambda text, **kwargs: chunks)
    cfg = openCGConfig()
    cfg.providers.extraction.enabled = False
    await pipeline_runner.ingest_documents([doc], cfg=cfg, tenant="default")
    return rows, embedded, payloads


_CHUNKS = [
    Chunk(
        index=0,
        text="# Whistleblower\n\nThis policy explains how staff raise concerns in confidence.",
        metadata={"heading_path": "Whistleblower"},
    ),
    Chunk(index=1, text="## Fees\n\n| a | b |\n|---|---|", metadata={"heading_path": "Fees"}),
    Chunk(index=2, text="## More\n\nA second section that has a prose lead of its own here."),
]


@pytest.mark.asyncio
async def test_document_and_chunks_get_description_and_owner(monkeypatch):
    rows, _, _ = await _ingest_recording(monkeypatch, _policy_doc(described=True), chunks=_CHUNKS)
    parent, *chunks = rows
    assert parent["description"] == "How employees report suspected wrongdoing."
    assert parent["owner"] == "Chief Human Resources Officer"
    assert parent["metadata"]["front_matter"] == {"doc_type": "policy"}
    assert parent["metadata"]["description_source"] == "front_matter"
    # Owner on every chunk; each chunk describes itself, never from front matter.
    assert [c["owner"] for c in chunks] == ["Chief Human Resources Officer"] * 3
    assert (
        chunks[0]["description"] == "This policy explains how staff raise concerns in confidence."
    )
    assert chunks[0]["metadata"]["description_source"] == "first_paragraph"
    assert chunks[1]["description"] is None
    assert "description_source" not in chunks[1]["metadata"]
    assert chunks[1]["metadata"]["description_derived"] is None
    assert chunks[2]["description"].startswith("A second section")
    for chunk in chunks:
        assert "front_matter" not in chunk["metadata"]
        assert chunk["metadata"]["path"] == "policy.md"


@pytest.mark.asyncio
async def test_chunk_description_error_does_not_fail_the_ingest(monkeypatch):
    from opencg_ingestion import describe

    def boom(*args, **kwargs):
        raise RuntimeError("bad rule")

    monkeypatch.setattr(describe, "describe", boom)
    rows, embedded, _ = await _ingest_recording(
        monkeypatch, _policy_doc(described=True), chunks=_CHUNKS
    )
    assert len(rows) == 4 and len(embedded) == 3
    assert all(r["description"] is None for r in rows[1:])


@pytest.mark.asyncio
async def test_descriptions_leave_embedded_text_and_payload_unchanged(monkeypatch):
    """Design D14: the same bytes are embedded and stored in Qdrant with or without them."""
    _, embedded_with, payloads_with = await _ingest_recording(
        monkeypatch, _policy_doc(described=True), chunks=_CHUNKS
    )
    _, embedded_without, payloads_without = await _ingest_recording(
        monkeypatch, _policy_doc(described=False), chunks=_CHUNKS
    )
    assert embedded_with == embedded_without
    assert payloads_with == payloads_without
    for payload in payloads_with:
        assert not {"description", "owner", "front_matter", "doc_type"} & set(payload)


# --- document understanding (add-document-understanding, design D4, D5) ------


class _UnderstandingCatalog(_Catalog):
    """Records understanding writes; `stored` is what the skip rule reads."""

    stored: ClassVar[dict] = {}
    writes: ClassVar[list[dict]] = []
    failures: ClassVar[list[dict]] = []

    async def understanding_state(self, *, tenant, entity_id):
        return _UnderstandingCatalog.stored.get(entity_id)

    async def store_understanding(self, **kwargs) -> bool:
        _UnderstandingCatalog.writes.append(kwargs)
        return True

    async def record_understanding_failure(self, **kwargs) -> None:
        _UnderstandingCatalog.failures.append(kwargs)


def _understanding_setup(monkeypatch, *, stored=None):
    _text_only(monkeypatch)
    _UnderstandingCatalog.stored = stored or {}
    _UnderstandingCatalog.writes = []
    _UnderstandingCatalog.failures = []
    monkeypatch.setattr(pipeline_runner, "CatalogStore", _UnderstandingCatalog)
    monkeypatch.setattr(
        pipeline_runner,
        "chunk_text",
        lambda text, **kwargs: [Chunk(index=0, text="one"), Chunk(index=1, text="two")],
    )
    cfg = _cfg_with_chat()
    cfg.providers.extraction.enabled = False
    return cfg


@pytest.mark.asyncio
async def test_new_document_gets_one_understanding_and_chunks_none(monkeypatch):
    cfg = _understanding_setup(monkeypatch)
    doc = _doc(0)
    doc.metadata = {"path": "0.md", "front_matter": {"doc_type": "policy"}}
    doc.owner = "CHRO"
    summary = await pipeline_runner.ingest_documents([doc], cfg=cfg, tenant="default")

    assert len(_Chat.calls) == 1  # one call for the parent, none for its two chunks
    assert "doc_type: policy" in _Chat.calls[0] and "owner: CHRO" in _Chat.calls[0]
    [write] = _UnderstandingCatalog.writes
    assert write["entity_id"] == doc.entity_id
    assert write["meta"]["prompt_version"] == "understanding-v1"
    assert write["meta"]["content_hash"] == doc.content_hash
    assert len(write["text"].split()) <= 100
    assert summary.understandings_generated == 1
    assert summary.chunks == 2


@pytest.mark.asyncio
async def test_unchanged_document_makes_no_call(monkeypatch):
    doc = _doc(0)
    current = {
        "content_hash": doc.content_hash,
        "model": _Chat.model,
        "prompt_version": "understanding-v1",
        "understanding_hash": "u",
    }
    cfg = _understanding_setup(monkeypatch, stored={doc.entity_id: current})
    summary = await pipeline_runner.ingest_documents([doc], cfg=cfg, tenant="default")
    assert _Chat.calls == []
    assert _UnderstandingCatalog.writes == []
    assert summary.understandings_skipped == 1


@pytest.mark.asyncio
async def test_changed_document_is_understood_again(monkeypatch):
    doc = _doc(0)
    old = {
        "content_hash": "an-older-hash",
        "model": _Chat.model,
        "prompt_version": "understanding-v1",
        "understanding_hash": "u",
    }
    cfg = _understanding_setup(monkeypatch, stored={doc.entity_id: old})
    await pipeline_runner.ingest_documents([doc], cfg=cfg, tenant="default")
    assert len(_Chat.calls) == 1
    assert len(_UnderstandingCatalog.writes) == 1


@pytest.mark.asyncio
async def test_switch_off_makes_no_call_and_leaves_stored_understandings(monkeypatch):
    cfg = _understanding_setup(monkeypatch)
    cfg.ingestion.understanding.enabled = False
    await pipeline_runner.ingest_documents([_doc(0)], cfg=cfg, tenant="default")
    assert _Chat.calls == []
    assert _UnderstandingCatalog.writes == []
    assert _UnderstandingCatalog.failures == []


@pytest.mark.asyncio
async def test_no_chat_endpoint_makes_no_call(monkeypatch):
    cfg = _understanding_setup(monkeypatch)
    cfg.providers.chat.base_url = ""
    summary = await pipeline_runner.ingest_documents([_doc(0)], cfg=cfg, tenant="default")
    assert _Chat.calls == []
    assert summary.understandings_generated == summary.understandings_failed == 0


@pytest.mark.asyncio
async def test_provider_timeout_does_not_fail_the_ingest(monkeypatch):
    class TimingOut(_Chat):
        async def chat(self, **kwargs):
            raise TimeoutError

    cfg = _understanding_setup(monkeypatch)
    monkeypatch.setattr(pipeline_runner, "build_chat", lambda endpoint: TimingOut())
    before = _sample("opencg_understanding_errors_total", {"reason": "timeout"})
    summary = await pipeline_runner.ingest_documents([_doc(0)], cfg=cfg, tenant="default")
    assert summary.chunks == 2  # the document's chunks are indexed
    assert len(_Vector.upserts) == 2
    assert summary.understandings_failed == 1
    assert _UnderstandingCatalog.writes == []
    assert _UnderstandingCatalog.failures[0]["reason"] == "timeout"
    assert _sample("opencg_understanding_errors_total", {"reason": "timeout"}) == before + 1


@pytest.mark.asyncio
async def test_a_catalogue_error_in_the_hook_does_not_fail_the_ingest(monkeypatch):
    class Broken(_UnderstandingCatalog):
        async def understanding_state(self, **kwargs):
            raise RuntimeError("column understanding_meta does not exist")

    cfg = _understanding_setup(monkeypatch)
    monkeypatch.setattr(pipeline_runner, "CatalogStore", Broken)
    summary = await pipeline_runner.ingest_documents([_doc(0), _doc(1)], cfg=cfg, tenant="default")
    assert summary.parents == 2
    assert summary.understandings_failed == 2


@pytest.mark.asyncio
async def test_understanding_runs_with_extraction_off_but_extraction_stays_off(monkeypatch):
    calls: list[str] = []

    async def extract(**kwargs):
        calls.append(kwargs["chunk_entity_id"])
        raise AssertionError("extraction is off")

    cfg = _understanding_setup(monkeypatch)
    monkeypatch.setattr(pipeline_runner, "extract_for_chunk", extract)
    await pipeline_runner.ingest_documents([_doc(0)], cfg=cfg, tenant="default")
    assert calls == []
    assert len(_Chat.calls) == 1


# --- declared document links (add-document-links, design D4) ---------------------


def _link_env(monkeypatch):
    async def vocab(*args, **kwargs):
        return []

    monkeypatch.setattr(pipeline_runner, "CatalogStore", _Catalog)
    monkeypatch.setattr(pipeline_runner, "VectorIndex", _Vector)
    monkeypatch.setattr(pipeline_runner, "build_embeddings", lambda cfg: _Embeddings())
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
        tenant="default",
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
    await pipeline_runner.ingest_documents([_link_doc("a.md")], cfg=cfg, tenant="default")
    assert calls == []


@pytest.mark.asyncio
async def test_link_failure_does_not_fail_the_ingest(monkeypatch):
    """The real import against a catalogue without a pool fails, is counted, and the
    document's chunks are still written."""
    _link_env(monkeypatch)
    cfg = openCGConfig()
    cfg.providers.extraction.enabled = False
    summary = await pipeline_runner.ingest_documents(
        [_link_doc("a.md"), _link_doc("b.md")], cfg=cfg, tenant="default"
    )
    assert (summary.parents, summary.chunks) == (2, 2)
    assert len(_Catalog.inserted) == 4
    assert len(_Vector.upserts) == 2


class _FailingRunner:
    def __init__(self, **kwargs) -> None:
        pass

    async def induce(self, **kwargs):
        raise RuntimeError("model down")


class _CountingRunner:
    calls: ClassVar[list[dict]] = []

    def __init__(self, **kwargs) -> None:
        pass

    async def induce(self, **kwargs):
        _CountingRunner.calls.append(kwargs)
        return pipeline_runner.OntologySummary(kinds_created=2, concepts_kinded=5)


@pytest.mark.asyncio
async def test_a_failed_induction_leaves_the_run_succeeded(monkeypatch):
    monkeypatch.setattr(pipeline_runner, "OntologyRunner", _FailingRunner)
    monkeypatch.setattr(pipeline_runner, "KindStore", lambda pool, tenant: None)
    summary = await pipeline_runner._induce_after_run(
        _Catalog("dsn"), openCGConfig(), object(), object(), "git://repo/", None
    )
    assert summary.errors == 1 and summary.kinds_created == 0


@pytest.mark.asyncio
async def test_induction_covers_only_the_concepts_this_run_created(monkeypatch):
    monkeypatch.setattr(pipeline_runner, "OntologyRunner", _CountingRunner)
    monkeypatch.setattr(pipeline_runner, "KindStore", lambda pool, tenant: None)
    summary = await pipeline_runner._induce_after_run(
        _Catalog("dsn"), openCGConfig(), object(), object(), "git://repo/", "t0"
    )
    assert _CountingRunner.calls == [{"source_prefix": "git://repo/", "since": "t0"}]
    assert summary.kinds_created == 2 and summary.concepts_kinded == 5


def test_the_source_prefix_is_the_repository_root():
    doc = GitDocument(
        entity_id="e",
        title="a",
        body="",
        source="git",
        source_uri="git://github.com/acme/repo/docs/a.md",
        source_revision="r1",
        content_hash="h",
        metadata={"path": "docs/a.md"},
    )
    assert pipeline_runner._source_prefix(doc) == "git://github.com/acme/repo/"
