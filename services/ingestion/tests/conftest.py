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
from uuid import uuid4

import httpx
import pytest
from opencg_ingestion import pipeline_runner, sync
from opencg_ingestion.connectors import registry
from opencg_ingestion.connectors.testing import FixturePlan, fixture_connector
from opencg_ingestion.runs import (
    INTERRUPTED_ERROR,
    MAX_ERROR_CHARS,
    RECENT_LIMIT,
    decode_cursor,
    encode_cursor,
)
from opencg_pipeline.providers import EmbeddingResult
from opencg_shared import IngestionRun, openCGConfig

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


_RUN_TENANT: dict[str, str] = {}  # run_id -> tenant; untracked rows belong to `default`


class MemoryRunStore:
    """The Postgres `RunStore` interface over a list, standing in for the table.

    Two stores built on the same `rows` list model two service processes on one
    database. `fail` makes a method raise, to test the best-effort paths.
    """

    def __init__(
        self, rows: list[IngestionRun] | None = None, *, fail: dict[str, Exception] | None = None
    ) -> None:
        self.rows: list[IngestionRun] = rows if rows is not None else []
        self.fail: dict[str, Exception] = fail if fail is not None else {}
        self.calls: list[str] = []
        self.pruned = 0

    def _enter(self, method: str) -> None:
        self.calls.append(method)
        if method in self.fail:
            raise self.fail[method]

    async def add(
        self,
        *,
        connector: str,
        repo: str | None,
        classification: str = "internal",
        requested_by: str | None = None,
        source: str | None = None,
        trigger: str = "manual",
        tenant: str | None = None,
    ) -> IngestionRun:
        self._enter("add")
        run = IngestionRun(
            run_id=str(uuid4()),
            connector=connector,
            repo=repo,
            started_at=datetime.now(UTC),
            status="queued",
            classification=classification,
            requested_by=requested_by,
            source=source,
            trigger=trigger,  # type: ignore[arg-type]
        )
        _RUN_TENANT[run.run_id] = tenant or "default"
        self.rows.append(run)
        return run

    async def update(
        self,
        run_id: str,
        *,
        finished: bool = False,
        error: str | None = None,
        tenant: str | None = None,
        **fields: Any,
    ) -> IngestionRun | None:
        self._enter("update")
        for i, run in enumerate(self.rows):
            if run.run_id == run_id:
                changes = {k: v for k, v in fields.items() if v is not None}
                if error is not None:
                    changes["error"] = error[:MAX_ERROR_CHARS]
                if finished:
                    changes["finished_at"] = datetime.now(UTC)
                self.rows[i] = run.model_copy(update=changes)
                return self.rows[i]
        return None

    async def list_page(
        self,
        *,
        limit: int = 50,
        before: str | None = None,
        source: str | None = None,
        status: str | None = None,
        tenant: str | None = None,
    ) -> tuple[list[IngestionRun], str | None]:
        self._enter("list_page")
        ordered = sorted(self.rows, key=lambda r: (r.started_at, r.run_id), reverse=True)
        ordered = [
            r for r in ordered if _RUN_TENANT.get(r.run_id, "default") == (tenant or "default")
        ]
        if before is not None:
            stamp, last_id = decode_cursor(before)
            ordered = [r for r in ordered if (r.started_at, r.run_id) < (stamp, str(last_id))]
        if source is not None:
            ordered = [r for r in ordered if r.source == source]
        if status is not None:
            ordered = [r for r in ordered if r.status == status]
        page = ordered[:limit]
        more = len(ordered) > limit
        return page, encode_cursor(page[-1].started_at, page[-1].run_id) if more else None

    async def list_recent(self, tenant: str | None = None) -> list[IngestionRun]:
        self._enter("list_recent")
        runs, _ = await self.list_page(limit=RECENT_LIMIT, tenant=tenant)
        return runs

    async def recover_interrupted(self, tenant: str | None = None) -> list[str]:
        self._enter("recover_interrupted")
        recovered = []
        for i, run in enumerate(self.rows):
            if run.status in ("queued", "running") and _RUN_TENANT.get(run.run_id, "default") == (
                tenant or "default"
            ):
                self.rows[i] = run.model_copy(
                    update={
                        "status": "interrupted",
                        "finished_at": datetime.now(UTC),
                        "error": INTERRUPTED_ERROR,
                    }
                )
                recovered.append(run.connector)
        return recovered

    async def prune(self, tenant: str | None = None) -> int:
        self._enter("prune")
        self.pruned += 1
        return 0
