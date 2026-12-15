"""Ingest publishes new and changed documents, once, best-effort (design D5)."""

from __future__ import annotations

import pytest
from enrichment_fakes import FakeValkey
from opencg_ingestion import pipeline_runner
from opencg_ingestion.chunking import Chunk
from opencg_ingestion.connectors.git import GitDocument
from opencg_ingestion.enrichment.events import INGEST_STREAM, EventPublisher
from opencg_pipeline.storage.catalog import EntityWrite
from opencg_shared import openCGConfig
from opencg_shared.metrics import REGISTRY
from test_pipeline_runner import _Catalog, _Embeddings, _Tracer, _Vector


def _doc() -> GitDocument:
    return GitDocument(
        entity_id="parent",
        title="README.md",
        body="one\n\ntwo",
        source="git",
        source_uri="git://repo/README.md",
        source_revision="abc",
        content_hash="new-hash",
        metadata={"path": "README.md"},
    )


def _patch(monkeypatch, *, previous: str | None | bool, valkey: FakeValkey):
    class Catalog(_Catalog):
        async def insert_entity(self, **kwargs):
            await super().insert_entity(**kwargs)
            if kwargs["entity_id"] == "parent":
                return EntityWrite(
                    previous_hash=previous, changed=previous != kwargs["content_hash"]
                )
            return EntityWrite(previous_hash=None, changed=False)  # chunks: ignored

    monkeypatch.setattr(pipeline_runner, "CatalogStore", Catalog)
    monkeypatch.setattr(pipeline_runner, "VectorIndex", _Vector)
    monkeypatch.setattr(pipeline_runner, "build_embeddings", lambda cfg: _Embeddings())
    monkeypatch.setattr(pipeline_runner, "setup_otel", lambda *a, **k: _Tracer())
    monkeypatch.setattr(pipeline_runner, "is_code_path", lambda path: False)
    monkeypatch.setattr(
        pipeline_runner,
        "chunk_text",
        lambda text, **kw: [Chunk(index=0, text="one"), Chunk(index=1, text="two")],
    )
    monkeypatch.setattr(
        EventPublisher, "from_config", classmethod(lambda cls, cfg: EventPublisher(valkey))
    )


def _events(valkey: FakeValkey) -> list[dict[str, str]]:
    return [fields for _id, fields in valkey.streams.get(INGEST_STREAM, [])]


@pytest.mark.asyncio
async def test_new_document_publishes_created_once_and_no_chunk_events(monkeypatch):
    valkey = FakeValkey()
    _patch(monkeypatch, previous=None, valkey=valkey)
    await pipeline_runner.ingest_documents([_doc()], cfg=openCGConfig(), tenant="default")
    assert _events(valkey) == [
        {
            "type": "document_created",
            "tenant": "default",
            "entity_id": "parent",
            "source": "git",
            "source_uri": "git://repo/README.md",
            "content_hash": "new-hash",
        }
    ]


@pytest.mark.asyncio
async def test_changed_document_publishes_updated(monkeypatch):
    valkey = FakeValkey()
    _patch(monkeypatch, previous="old-hash", valkey=valkey)
    await pipeline_runner.ingest_documents([_doc()], cfg=openCGConfig(), tenant="default")
    assert [e["type"] for e in _events(valkey)] == ["document_updated"]


@pytest.mark.asyncio
async def test_unchanged_reingest_publishes_nothing(monkeypatch):
    valkey = FakeValkey()
    _patch(monkeypatch, previous="new-hash", valkey=valkey)
    await pipeline_runner.ingest_documents([_doc()], cfg=openCGConfig(), tenant="default")
    assert _events(valkey) == []


@pytest.mark.asyncio
async def test_valkey_down_leaves_the_ingest_result_unchanged(monkeypatch):
    valkey = FakeValkey()
    valkey.down = True
    _patch(monkeypatch, previous=None, valkey=valkey)
    key = {"event": "document_created", "outcome": "error"}
    before = REGISTRY.get_sample_value("opencg_enrichment_events_total", key) or 0.0
    parents, chunks = await pipeline_runner.ingest_documents(
        [_doc()], cfg=openCGConfig(), tenant="default"
    )
    assert (parents, chunks) == (1, 2)
    assert REGISTRY.get_sample_value("opencg_enrichment_events_total", key) == before + 1


@pytest.mark.asyncio
async def test_publisher_is_off_when_enrichment_is_disabled():
    cfg = openCGConfig.model_validate({"enrichment": {"enabled": False}})
    assert EventPublisher.from_config(cfg) is None
