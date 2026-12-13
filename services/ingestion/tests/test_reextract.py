from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest
from click.testing import CliRunner
from opencg_ingestion import cli, reextract
from opencg_ingestion.reextract import (
    ReextractSummary,
    current_extractor_version,
    is_current,
    reextract_rows,
    version_is_current_or_newer,
)
from opencg_pipeline.storage.catalog import CatalogStore
from opencg_shared import ExtractionResult, openCGConfig


def test_version_filter_skips_current_and_newer():
    current = current_extractor_version("gemma3:4b")
    assert version_is_current_or_newer(current, current)
    assert version_is_current_or_newer("text-extractor/v2/other-model", current)
    assert not version_is_current_or_newer("text-extractor/v0/old", current)
    assert not version_is_current_or_newer(None, current)


def test_reextract_cli_passes_filters_and_prints_summary(monkeypatch):
    captured = {}

    def fake_run(cfg, tenant, *, source, since, force):
        captured["source"] = source
        captured["since"] = since
        captured["force"] = force
        return ReextractSummary(succeeded=4, failed=1, skipped=2)

    monkeypatch.setattr(cli, "reextract_sync", fake_run)
    result = CliRunner().invoke(
        cli.main,
        ["re-extract", "--source", "git", "--since", "2026-06-01"],
    )

    assert result.exit_code == 0
    assert captured == {
        "source": "git",
        "since": datetime(2026, 6, 1),
        "force": False,
    }
    assert "succeeded=4 failed=1 skipped=2" in result.output


def test_reextract_cli_force_flag(monkeypatch):
    captured = {}

    def fake_run(cfg, tenant, *, source, since, force):
        captured["force"] = force
        return ReextractSummary()

    monkeypatch.setattr(cli, "reextract_sync", fake_run)
    result = CliRunner().invoke(cli.main, ["re-extract", "--force"])

    assert result.exit_code == 0
    assert captured == {"force": True}


VERSION = current_extractor_version("gemma3:4b")


def _row(entity_id: str, **state: Any) -> dict[str, Any]:
    return {
        "entity_id": entity_id,
        "body": f"body of {entity_id}",
        "content_hash": "h1",
        "classification": "public",
        "state_content_hash": None,
        "state_classification": None,
        "state_extractor_version": None,
        **state,
    }


def _current_row(entity_id: str) -> dict[str, Any]:
    return _row(
        entity_id,
        state_content_hash="h1",
        state_classification="public",
        state_extractor_version=VERSION,
    )


def test_skip_rule_needs_a_record_for_the_current_revision():
    assert is_current(_current_row("c"), VERSION)
    # Legacy chunk: concepts but no edges and no record.
    assert not is_current(_row("legacy"), VERSION)
    assert not is_current({**_current_row("c"), "content_hash": "h2"}, VERSION)
    assert not is_current({**_current_row("c"), "classification": "confidential:legal"}, VERSION)
    assert not is_current(
        {**_current_row("c"), "state_extractor_version": "text-extractor/v0/old"}, VERSION
    )


class _Tx:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *exc: object) -> None:
        return None


class _Conn:
    def __init__(self) -> None:
        self.statements: list[tuple[str, tuple[Any, ...]]] = []

    async def execute(self, sql: str, *args: Any) -> None:
        self.statements.append((sql, args))

    async def fetchrow(self, sql: str, *args: Any) -> dict[str, Any]:
        self.statements.append((sql, args))
        if "INSERT INTO opencg.relationship_edge" in sql:
            return {"edge_id": str(args[0]), "state": "candidate", "confidence": args[6]}
        return {"concept_id": str(args[0]), "state": "candidate"}

    async def fetchval(self, sql: str, *args: Any) -> Any:
        self.statements.append((sql, args))
        if "parent_entity_id" in sql:
            return "doc"
        if "INSERT INTO opencg.graph_provenance " in sql:
            return len(self.statements)
        if "INSERT INTO opencg.concept_link " in sql:
            return str(args[0])
        return None

    def transaction(self) -> _Tx:
        return _Tx()


class _Acquire:
    def __init__(self, conn: _Conn) -> None:
        self._conn = conn

    async def __aenter__(self) -> _Conn:
        return self._conn

    async def __aexit__(self, *exc: object) -> None:
        return None


class _Pool:
    def __init__(self, conn: _Conn) -> None:
        self._conn = conn

    def acquire(self) -> _Acquire:
        return _Acquire(self._conn)


def _catalog(conn: _Conn) -> CatalogStore:
    catalog = CatalogStore("postgresql://unused")
    catalog._pool = _Pool(conn)  # type: ignore[assignment]
    return catalog


@pytest.fixture
def extracted(monkeypatch) -> list[str]:
    calls: list[str] = []

    async def fake_extract(*, chunk_entity_id, **_kwargs):
        calls.append(chunk_entity_id)
        if chunk_entity_id == "broken":
            raise RuntimeError("chat model failed")
        result = ExtractionResult.model_validate(
            {
                "concepts": [{"name": "Payments API"}, {"name": "Ledger"}],
                "relations": [
                    {
                        "from": "Payments API",
                        "relation": "depends_on",
                        "to": "Ledger",
                        "confidence": 0.9,
                    }
                ],
            }
        )
        return result, None

    monkeypatch.setattr(reextract, "extract_for_chunk", fake_extract)
    return calls


async def _run(conn: _Conn, rows: list[dict[str, Any]], *, force: bool) -> ReextractSummary:
    return await reextract_rows(
        _catalog(conn),
        chat=None,  # type: ignore[arg-type]
        rows=rows,
        cfg=openCGConfig(),
        vocabulary=["depends_on"],
        version=VERSION,
        force=force,
    )


@pytest.mark.asyncio
async def test_legacy_chunk_is_processed_and_current_record_is_skipped(extracted):
    conn = _Conn()
    summary = await _run(conn, [_row("legacy"), _current_row("current")], force=False)

    assert extracted == ["legacy"]
    assert (summary.succeeded, summary.skipped, summary.failed) == (1, 1, 0)


@pytest.mark.asyncio
async def test_force_processes_a_current_record(extracted):
    conn = _Conn()
    summary = await _run(conn, [_current_row("current")], force=True)

    assert extracted == ["current"]
    assert summary.succeeded == 1


@pytest.mark.asyncio
async def test_reextracted_chunk_replaces_its_rows_without_duplicate_evidence(extracted):
    conn = _Conn()
    await _run(conn, [_row("chunk")], force=True)
    await _run(conn, [_row("chunk")], force=True)

    statements = [sql.strip().split("\n")[0] for sql, _ in conn.statements]
    deletes = [
        i
        for i, sql in enumerate(statements)
        if sql.startswith("DELETE FROM opencg.relationship_evidence")
    ]
    inserts = [
        i
        for i, sql in enumerate(statements)
        if sql.startswith("INSERT INTO opencg.relationship_evidence")
    ]
    # Each run deletes the chunk's evidence before writing exactly one row.
    assert len(deletes) == 2 and len(inserts) == 2
    assert deletes[0] < inserts[0] < deletes[1] < inserts[1]
    states = [
        args for sql, args in conn.statements if "INSERT INTO opencg.entity_graph_state" in sql
    ]
    assert [args[:3] for args in states] == [("chunk", "h1", "public")] * 2


@pytest.mark.asyncio
async def test_a_failed_chunk_writes_nothing_and_the_run_continues(extracted):
    conn = _Conn()
    summary = await _run(conn, [_row("broken"), _row("ok")], force=False)

    assert (summary.succeeded, summary.failed) == (1, 1)
    written = {args[0] for sql, args in conn.statements if "entity_graph_state" in sql}
    assert written == {"ok"}


class _ReextractCatalog:
    def __init__(self, dsn: str) -> None:
        return None

    def _require_pool(self) -> None:
        return None

    async def connect(self) -> None:
        return None

    async def close(self) -> None:
        return None


@pytest.mark.asyncio
async def test_reextract_builds_chat_through_the_registry(monkeypatch):
    """With chat on an OpenAI-compatible endpoint, re-extraction uses that client,
    versions the evidence with its model, and closes it."""
    import os
    from pathlib import Path

    from opencg_ingestion import reextract
    from opencg_pipeline.openai_compatible import OpenAICompatibleChat
    from opencg_shared.config import load_config

    for key in list(os.environ):
        if key.startswith("OPENCG__PROVIDERS__"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("OPENCG__PROVIDERS__CHAT__ADAPTER", "openai-compatible")
    monkeypatch.setenv("OPENCG__PROVIDERS__CHAT__PROVIDER", "vllm")
    monkeypatch.setenv("OPENCG__PROVIDERS__CHAT__BASE_URL", "http://vllm:8000/v1")
    monkeypatch.setenv("OPENCG__PROVIDERS__CHAT__MODEL", "qwen3-8b")
    cfg = load_config(Path(__file__).resolve().parents[3] / "opencg.yaml")

    seen: dict = {}

    async def chunks(catalog, **kwargs):
        return [
            {
                "entity_id": "c1",
                "body": "text",
                "extractor_version": None,
                "content_hash": "h",
                "classification": "internal",
            }
        ]

    async def vocab(catalog, tenant):
        return ["depends_on"]

    async def extract(**kwargs):
        seen["chat"] = kwargs["chat"]
        return object(), None

    async def write(**kwargs):
        seen["version"] = kwargs["extractor_version"]

    async def no_kinds(pool, cfg, embeddings):
        return None

    monkeypatch.setattr(reextract, "CatalogStore", _ReextractCatalog)
    monkeypatch.setattr(reextract, "load_extraction_kinds", no_kinds)
    monkeypatch.setattr(reextract, "_list_chunks", chunks)
    monkeypatch.setattr(reextract, "load_vocabulary", vocab)
    monkeypatch.setattr(reextract, "extract_for_chunk", extract)
    monkeypatch.setattr(reextract, "write_text_graph", write)

    summary = await reextract.reextract_chunks(cfg, "default")

    assert summary == ReextractSummary(succeeded=1)
    chat = seen["chat"]
    assert type(chat) is OpenAICompatibleChat
    assert (chat.provider, chat.model) == ("vllm", "qwen3-8b")
    assert seen["version"] == current_extractor_version("qwen3-8b")
    assert chat._client.is_closed


@pytest.mark.asyncio
async def test_reextract_does_nothing_with_extraction_off(monkeypatch):
    from opencg_ingestion import reextract
    from opencg_shared import openCGConfig

    def refuse(cfg):
        raise AssertionError("no chat client should be built")

    monkeypatch.setattr(reextract, "build_chat", refuse)
    cfg = openCGConfig()
    cfg.providers.extraction.enabled = False
    assert await reextract.reextract_chunks(cfg, "default") == ReextractSummary()


def test_the_kind_prompt_moves_the_extractor_version():
    assert reextract.current_extractor_version("gemma4:31b") == "text-extractor/v2/gemma4:31b"


class _Vectors:
    def __init__(self, stored: list[float] | None) -> None:
        self.stored = stored
        self.calls: list[tuple[str, str]] = []

    async def vector_of(self, *, source: str, entity_id: str):
        self.calls.append((source, entity_id))
        return self.stored


class _Embedder:
    def __init__(self) -> None:
        self.texts: list[str] = []

    async def embed(self, text: str):
        from opencg_pipeline.providers import EmbeddingResult

        self.texts.append(text)
        return EmbeddingResult(
            vector=[0.5, 0.5], tokens_in=4, model="nomic-embed-text", provider="ollama"
        )


@pytest.mark.asyncio
async def test_re_extract_reads_the_chunks_stored_vector():
    vectors, embedder = _Vectors([0.1, 0.2]), _Embedder()
    row = {"entity_id": "chunk-1", "source": "git", "body": "text"}
    got = await reextract.chunk_vector(
        row, cfg=openCGConfig(), vectors=vectors, embeddings=embedder
    )
    assert got == [0.1, 0.2]
    assert vectors.calls == [("git", "chunk-1")] and embedder.texts == []


@pytest.mark.asyncio
async def test_re_extract_embeds_a_chunk_whose_vector_is_missing():
    from opencg_shared import metrics

    labels = {
        "stage": "ingest_embed",
        "model": "nomic-embed-text",
        "provider": "ollama",
        "tenant": "default",
        "direction": "in",
    }
    before = metrics.REGISTRY.get_sample_value("opencg_tokens_total", labels) or 0.0
    vectors, embedder = _Vectors(None), _Embedder()
    row = {"entity_id": "chunk-1", "source": "git", "body": "text"}
    got = await reextract.chunk_vector(
        row, cfg=openCGConfig(), vectors=vectors, embeddings=embedder
    )
    assert got == [0.5, 0.5] and embedder.texts == ["text"]
    assert metrics.REGISTRY.get_sample_value("opencg_tokens_total", labels) == before + 4
