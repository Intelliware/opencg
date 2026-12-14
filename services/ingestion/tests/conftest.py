"""Fakes for runs through the connector framework (`sync.run_source`).

`framework` replaces the stores `run_source` and `ingest_documents` talk to:
the catalogue (entities, tombstones and the audit rows written beside them),
the source-state table, Qdrant and the embedding model. Each fake records what
it was asked to do, so tests assert on behaviour, not on mocks of the run.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from opencg_ingestion import pipeline_runner, sync
from opencg_ingestion.connectors import registry
from opencg_ingestion.connectors.testing import FixturePlan, fixture_connector
from opencg_pipeline.providers import EmbeddingResult
from opencg_shared import openCGConfig

_LONG_AGO = datetime(2000, 1, 1, tzinfo=UTC)

# Column order of opencg_pipeline.security.INSERT_SQL.
_AUDIT_COLUMNS = (
    "correlation_id",
    "service",
    "principal",
    "roles",
    "tenant",
    "auth_method",
    "action",
    "resource",
    "decision",
    "reason",
    "policy_package",
    "policy_revision",
)


@dataclass
class World:
    """Everything the fakes saw, shared across the fake instances of one test."""

    entities: dict[str, dict[str, Any]] = field(default_factory=dict)
    upserts: list[dict[str, Any]] = field(default_factory=list)
    collections: list[str] = field(default_factory=list)
    audit: list[dict[str, Any]] = field(default_factory=list)
    states: dict[tuple[str, str], Any] = field(default_factory=dict)
    embed_failures: int = 0
    fail_audit: bool = False
    fail_state_save: bool = False
    fail_state_load: bool = False
    catalog_connects: int = 0
    vector_opens: int = 0


class _AuditConn:
    def __init__(self, world: World) -> None:
        self.world = world

    async def execute(self, sql: str, *args: Any) -> None:
        if "access_audit_log" in sql:
            if self.world.fail_audit:
                raise RuntimeError("audit insert failed")
            self.world.audit.append(dict(zip(_AUDIT_COLUMNS, args, strict=True)))


class _Acquire:
    def __init__(self, conn: _AuditConn) -> None:
        self.conn = conn

    async def __aenter__(self) -> _AuditConn:
        return self.conn

    async def __aexit__(self, *exc: object) -> None:
        return None


class _Pool:
    def __init__(self, world: World) -> None:
        self.world = world

    def acquire(self) -> _Acquire:
        return _Acquire(_AuditConn(self.world))


def make_catalog(world: World):
    class FakeCatalog:
        def __init__(self, dsn: str) -> None:
            self.pool = _Pool(world)

        async def connect(self) -> None:
            world.catalog_connects += 1

        async def close(self) -> None:
            return None

        def _require_pool(self) -> _Pool:
            return self.pool

        async def insert_entity(self, *, tenant: str, **row: Any) -> None:
            world.entities[row["entity_id"]] = {
                **row,
                "tenant": tenant,
                "tombstoned": False,
                "updated_at": datetime.now(UTC),
            }

        async def now(self) -> datetime:
            return datetime.now(UTC)

        async def stale_entities(
            self, *, tenant: str, source: str, uri_prefix: str, written_before: datetime
        ) -> list[tuple[str, str | None]]:
            rows = [
                (eid, row.get("parent_entity_id"))
                for eid, row in world.entities.items()
                if str(row.get("source_uri", "")).startswith(uri_prefix)
                and not row["tombstoned"]
                and row.get("updated_at", _LONG_AGO) < written_before
            ]
            return sorted(rows, key=lambda r: (r[1] is None, r[0]))

        async def tombstoned_chunk_ids(
            self, *, tenant: str, source: str, uri_prefix: str
        ) -> list[str]:
            return []

        async def live_child_ids(self, *, tenant: str, parent_entity_id: str) -> list[str]:
            return sorted(
                eid
                for eid, row in world.entities.items()
                if row.get("parent_entity_id") == parent_entity_id and not row["tombstoned"]
            )

        async def live_entity_ids(self, *, tenant: str, entity_ids: list[str]) -> set[str]:
            return {
                eid
                for eid in entity_ids
                if eid in world.entities and not world.entities[eid]["tombstoned"]
            }

        async def tombstone(
            self, *, tenant: str, entity_id: str, on_conn=None, written_before=None
        ):
            row = world.entities.get(entity_id)
            if row is None:
                return None
            if written_before is not None and row.get("updated_at", _LONG_AGO) >= written_before:
                return None
            if on_conn is not None:
                await on_conn(_AuditConn(world))  # raises before the row changes
            row["tombstoned"] = True
            return {"entity_id": entity_id}

    return FakeCatalog


def make_state_store(world: World):
    class FakeStateStore:
        def __init__(self, pool: Any) -> None:
            return None

        async def load(self, tenant: str, name: str):
            if world.fail_state_load:
                raise RuntimeError("state load failed")
            return world.states.get((tenant, name))

        async def load_all(self, tenant: str):
            return {n: s for (t, n), s in world.states.items() if t == tenant}

        async def save(self, tenant: str, state) -> None:
            if world.fail_state_save:
                raise RuntimeError("state save failed")
            world.states[(tenant, state.source_name)] = state

    return FakeStateStore


def make_vector(world: World):
    class FakeVector:
        def __init__(self, **kwargs: Any) -> None:
            world.vector_opens += 1

        async def ensure_collection(self, source: str) -> None:
            world.collections.append(source)

        async def upsert(self, *, source: str, entity_id: str, vector, payload) -> None:
            world.upserts.append({"source": source, "entity_id": entity_id, **payload})

        async def delete(self, *, source: str, entity_ids: list[str]) -> None:
            return None

        async def close(self) -> None:
            return None

    return FakeVector


def make_embeddings(world: World):
    class FakeEmbeddings:
        def __init__(self, **kwargs: Any) -> None:
            return None

        async def embed(self, text: str) -> EmbeddingResult:
            if world.embed_failures:
                world.embed_failures -= 1
                raise httpx.ConnectError("embedding model unreachable")
            return EmbeddingResult(vector=[0.1, 0.2], tokens_in=2, model="test", provider="ollama")

        async def close(self) -> None:
            return None

    return FakeEmbeddings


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


@pytest.fixture
def world(monkeypatch) -> World:
    world = World()
    catalog = make_catalog(world)
    monkeypatch.setattr(sync, "CatalogStore", catalog)
    monkeypatch.setattr(sync, "SourceStateStore", make_state_store(world))
    monkeypatch.setattr(pipeline_runner, "CatalogStore", catalog)
    monkeypatch.setattr(pipeline_runner, "VectorIndex", make_vector(world))
    monkeypatch.setattr(pipeline_runner, "build_embeddings", lambda cfg: make_embeddings(world)())
    monkeypatch.setattr(pipeline_runner, "setup_otel", lambda *a, **k: _Tracer())
    return world


@pytest.fixture
def quiet_cfg() -> openCGConfig:
    """A configuration with the chat extractor off, so no chat client is built."""
    cfg = openCGConfig()
    cfg.providers.extraction.enabled = False
    return cfg


@pytest.fixture
def fixture_plan(monkeypatch) -> FixturePlan:
    """Register a fresh `fixture` connector and return the plan it serves."""
    plan = FixturePlan()
    monkeypatch.setitem(registry.CONNECTORS, "fixture", fixture_connector(plan))
    return plan
