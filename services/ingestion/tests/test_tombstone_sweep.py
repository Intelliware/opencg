"""The removal sweep (tombstone-deleted-git-files) across real multi-run sequences.

`_Store` is an in-memory stand-in for `CatalogStore` with the semantics the sweep
relies on: upserts stamp `updated_at` from one clock and clear `tombstoned_at`,
the candidate query and the guarded tombstone filter like the SQL in
`opencg_pipeline.storage.catalog`, and a tombstone's `on_conn` runs inside its
"transaction", so a failing audit insert leaves the row live.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from opencg_ingestion import pipeline_runner, sync
from opencg_ingestion.chunking import Chunk
from opencg_ingestion.connectors import git as git_connector
from opencg_ingestion.connectors.git import GitDocument, _stable_id
from opencg_pipeline.providers import EmbeddingResult
from opencg_shared import metrics, openCGConfig

TENANT = openCGConfig().tenant
PREFIX = "git://repo/"


@dataclass
class _Row:
    entity_id: str
    source_uri: str
    parent_entity_id: str | None
    updated_at: datetime
    tombstoned_at: datetime | None = None


class _AuditConn:
    def __init__(self, store: _Store) -> None:
        self.store = store

    async def execute(self, sql: str, *args: Any) -> None:
        if self.store.fail_audit:
            raise RuntimeError("audit insert failed")
        self.store.audit.append(args)


@dataclass
class _Store:
    rows: dict[str, _Row] = field(default_factory=dict)
    audit: list[tuple] = field(default_factory=list)
    tombstone_calls: list[str] = field(default_factory=list)
    fail_audit: bool = False
    fail_cleanup_query: bool = False
    clock: datetime = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)

    def _require_pool(self) -> None:
        return None  # only the name-match pass asks, and the env fixture stubs it

    # Called just before each guarded tombstone, and before the cleanup query:
    # lets a test play a concurrent writer.
    before_tombstone: Any = None
    before_cleanup: Any = None

    def tick(self) -> datetime:
        self.clock += timedelta(seconds=1)
        return self.clock

    # --- the CatalogStore surface the runner uses ---
    async def connect(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def now(self) -> datetime:
        return self.tick()

    async def insert_entity(self, *, tenant: str, **row: Any) -> None:
        self.rows[row["entity_id"]] = _Row(
            entity_id=row["entity_id"],
            source_uri=row["source_uri"],
            parent_entity_id=row.get("parent_entity_id"),
            updated_at=self.tick(),
        )

    async def stale_entities(self, *, tenant, source, uri_prefix, written_before):
        hits = [
            r
            for r in self.rows.values()
            if r.source_uri.startswith(uri_prefix)
            and r.tombstoned_at is None
            and r.updated_at < written_before
        ]
        hits.sort(key=lambda r: (r.parent_entity_id is None, r.entity_id))
        return [(r.entity_id, r.parent_entity_id) for r in hits]

    async def tombstone(self, *, tenant, entity_id, on_conn=None, written_before=None):
        if self.before_tombstone is not None:
            self.before_tombstone(self, entity_id)
        self.tombstone_calls.append(entity_id)
        row = self.rows.get(entity_id)
        if row is None:
            return None
        if written_before is not None and (
            row.tombstoned_at is not None or row.updated_at >= written_before
        ):
            return None
        if on_conn is not None:
            await on_conn(_AuditConn(self))  # raises -> nothing committed
        row.tombstoned_at = row.tombstoned_at or self.tick()
        return {"entity_id": entity_id}

    async def tombstoned_chunk_ids(self, *, tenant, source, uri_prefix):
        if self.before_cleanup is not None:
            self.before_cleanup(self)
        if self.fail_cleanup_query:
            raise RuntimeError("postgres went away")
        return [
            r.entity_id
            for r in self.rows.values()
            if r.source_uri.startswith(uri_prefix)
            and r.parent_entity_id is not None
            and r.tombstoned_at is not None
        ]

    # --- helpers for assertions ---
    def live(self, uri_prefix: str) -> set[str]:
        return {
            r.source_uri
            for r in self.rows.values()
            if r.source_uri.startswith(uri_prefix) and r.tombstoned_at is None
        }

    def dead(self, uri_prefix: str) -> set[str]:
        return {
            r.source_uri
            for r in self.rows.values()
            if r.source_uri.startswith(uri_prefix) and r.tombstoned_at is not None
        }

    def id_of(self, uri: str) -> str:
        return next(r.entity_id for r in self.rows.values() if r.source_uri == uri)


class _Vector:
    def __init__(self) -> None:
        self.points: set[str] = set()
        self.deleted: list[str] = []
        self.fail_delete = False

    async def ensure_collection(self, source: str) -> None:
        return None

    async def upsert(self, *, entity_id: str, **kwargs) -> None:
        self.points.add(entity_id)

    async def delete(self, *, source: str, entity_ids: list[str]) -> None:
        if self.fail_delete:
            raise RuntimeError("qdrant down")
        self.deleted.extend(entity_ids)
        self.points.difference_update(entity_ids)

    async def close(self) -> None:
        return None


class _Embeddings:
    def __init__(self, **kwargs) -> None:
        return None

    async def embed(self, text: str) -> EmbeddingResult:
        return EmbeddingResult(vector=[0.1], tokens_in=1, model="test", provider="ollama")

    async def close(self) -> None:
        return None


class _Span:
    def __init__(self, attrs: dict) -> None:
        self.attrs = attrs

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None

    def set_attribute(self, key, value):
        self.attrs[key] = value


class _Tracer:
    def __init__(self) -> None:
        self.attrs: dict[str, Any] = {}

    def start_as_current_span(self, name: str, **_kwargs) -> _Span:
        return _Span(self.attrs if name == "ingestion.run" else {})


@pytest.fixture
def env(monkeypatch):
    store = _Store()
    vector = _Vector()
    tracer = _Tracer()
    monkeypatch.setattr(pipeline_runner, "CatalogStore", lambda dsn: store)

    async def no_name_match(pool, tenant):
        return 0

    monkeypatch.setattr(pipeline_runner, "run_name_match", no_name_match)
    monkeypatch.setattr(sync, "CatalogStore", lambda dsn: store)
    monkeypatch.setattr(pipeline_runner, "VectorIndex", lambda **kwargs: vector)
    monkeypatch.setattr(pipeline_runner, "build_embeddings", lambda cfg: _Embeddings())
    monkeypatch.setattr(pipeline_runner, "setup_otel", lambda *args, **kwargs: tracer)
    monkeypatch.setattr(pipeline_runner, "is_code_path", lambda path: False)
    # One chunk per non-empty paragraph, so tests control the chunk count.
    monkeypatch.setattr(
        pipeline_runner,
        "chunk_text",
        lambda text, **kwargs: [
            Chunk(index=i, text=p) for i, p in enumerate(p for p in text.split("\n\n") if p)
        ],
    )
    cfg = openCGConfig()
    cfg.providers.extraction.enabled = False
    return store, vector, tracer, cfg


def _doc(path: str, body: str = "one", prefix: str = PREFIX) -> GitDocument:
    uri = f"{prefix}{path}"
    return GitDocument(
        entity_id=_stable_id(TENANT, uri),
        title=path,
        body=body,
        source="git",
        source_uri=uri,
        source_revision="r",
        content_hash=f"h-{path}-{len(body)}",
        metadata={"path": path},
    )


async def _ingest(store, cfg, docs, *, prefix=PREFIX, actor=None, unreadable=(), **kwargs):
    sweep = pipeline_runner.Sweep(
        repo_prefix=prefix,
        started_at=await store.now(),
        actor=actor or pipeline_runner.CLI_ACTOR,
        unreadable=frozenset(unreadable),
    )
    return await pipeline_runner.ingest_documents(
        docs, cfg=cfg, tenant="default", sweep=sweep, **kwargs
    )


# --- what gets swept -------------------------------------------------------------


@pytest.mark.asyncio
async def test_deleted_file_and_its_chunks_are_tombstoned_and_audited(env):
    store, vector, tracer, cfg = env
    await _ingest(store, cfg, [_doc("a.md"), _doc("b.md", "one\n\ntwo")])

    summary = await _ingest(store, cfg, [_doc("a.md")], run_id="run-2")

    assert summary.tombstoned == 3  # b.md and its two chunks
    assert store.dead(PREFIX) == {
        f"{PREFIX}b.md",
        f"{PREFIX}b.md#chunk=0",
        f"{PREFIX}b.md#chunk=1",
    }
    assert store.live(PREFIX) == {f"{PREFIX}a.md", f"{PREFIX}a.md#chunk=0"}
    # Chunks before their parent.
    parent = store.id_of(f"{PREFIX}b.md")
    assert store.tombstone_calls[-1] == parent
    # One audit row per entity, with the design D4 values.
    assert len(store.audit) == 3
    for args in store.audit:
        (cid, service, principal, roles, tenant, method, action, resource, decision, reason) = args[
            :10
        ]
        assert (cid, service, principal, roles, tenant, method) == (
            "run-2",
            "ingestion",
            "opencg-ingest",
            [],
            TENANT,
            "cli",
        )
        assert (action, decision, reason) == ("entity.tombstone", "allow", "source_removed")
        assert args[10:] == (None, None)  # no OPA decision is claimed
    assert {a[7] for a in store.audit} == {store.id_of(u) for u in store.dead(PREFIX)}
    assert tracer.attrs["tombstoned"] == 3 and "tombstone_skipped" not in tracer.attrs


@pytest.mark.asyncio
async def test_renamed_file_moves_and_its_old_points_are_deleted(env):
    store, vector, _, cfg = env
    await _ingest(store, cfg, [_doc("guide.md")])
    old_chunk = store.id_of(f"{PREFIX}guide.md#chunk=0")
    assert old_chunk in vector.points

    summary = await _ingest(store, cfg, [_doc("docs/guide.md")])

    assert summary.tombstoned == 2
    assert store.dead(PREFIX) == {f"{PREFIX}guide.md", f"{PREFIX}guide.md#chunk=0"}
    assert store.live(PREFIX) == {f"{PREFIX}docs/guide.md", f"{PREFIX}docs/guide.md#chunk=0"}
    new_chunk = store.id_of(f"{PREFIX}docs/guide.md#chunk=0")
    assert old_chunk not in vector.points and new_chunk in vector.points


@pytest.mark.asyncio
async def test_unchanged_rerun_tombstones_nothing(env):
    store, _, tracer, cfg = env
    docs = [_doc("a.md"), _doc("b.md", "one\n\ntwo")]
    await _ingest(store, cfg, docs)

    summary = await _ingest(store, cfg, docs)

    assert summary.tombstoned == 0
    assert store.dead(PREFIX) == set() and store.audit == []
    assert tracer.attrs["tombstoned"] == 0


@pytest.mark.asyncio
async def test_chunk_a_changed_file_no_longer_produces_is_tombstoned(env):
    store, _, _, cfg = env
    await _ingest(store, cfg, [_doc("a.md", "one\n\ntwo\n\nthree")])

    summary = await _ingest(store, cfg, [_doc("a.md", "one\n\ntwo")])

    assert summary.tombstoned == 1
    assert store.dead(PREFIX) == {f"{PREFIX}a.md#chunk=2"}
    assert store.live(PREFIX) == {f"{PREFIX}a.md", f"{PREFIX}a.md#chunk=0", f"{PREFIX}a.md#chunk=1"}


@pytest.mark.asyncio
async def test_unreadable_file_and_its_chunks_are_kept(env):
    store, _, _, cfg = env
    await _ingest(store, cfg, [_doc("a.md"), _doc("locked.md", "one\n\ntwo")])
    locked = _stable_id(TENANT, f"{PREFIX}locked.md")

    summary = await _ingest(store, cfg, [_doc("a.md")], unreadable={locked})

    assert summary.tombstoned == 0
    assert f"{PREFIX}locked.md#chunk=1" in store.live(PREFIX)


@pytest.mark.asyncio
async def test_other_repositories_are_never_candidates(env):
    store, _, _, cfg = env
    other = "git://repo_beta/"
    await _ingest(store, cfg, [_doc("x.md", prefix=other)], prefix=other)
    await _ingest(store, cfg, [_doc("a.md"), _doc("b.md")])

    await _ingest(store, cfg, [_doc("a.md")])

    assert store.live(other) == {f"{other}x.md", f"{other}x.md#chunk=0"}


# --- when the sweep must not run ------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", [{"max_documents": 1}, {"max_chunks": 1}])
async def test_truncated_run_skips_the_sweep(env, limit):
    store, _, tracer, cfg = env
    await _ingest(store, cfg, [_doc("a.md"), _doc("b.md")])
    tracer.attrs.clear()

    summary = await _ingest(store, cfg, [_doc("a.md"), _doc("c.md")], **limit)

    assert summary.tombstoned is None
    assert store.dead(PREFIX) == set() and store.tombstone_calls == []
    assert tracer.attrs["tombstone_skipped"] is True and "tombstoned" not in tracer.attrs


@pytest.mark.asyncio
async def test_a_limit_that_is_not_reached_still_sweeps(env):
    store, _, _, cfg = env
    await _ingest(store, cfg, [_doc("a.md"), _doc("b.md")])

    summary = await _ingest(store, cfg, [_doc("a.md")], max_documents=5, max_chunks=5)

    assert summary.tombstoned == 2


@pytest.mark.asyncio
async def test_run_that_raises_midway_tombstones_nothing(env, monkeypatch):
    store, _, _, cfg = env
    await _ingest(store, cfg, [_doc("a.md"), _doc("b.md"), _doc("c.md")])
    real_insert = store.insert_entity

    async def insert_entity(**row):
        if row["source_uri"] == f"{PREFIX}b.md":
            raise RuntimeError("catalogue write failed")
        await real_insert(**row)

    monkeypatch.setattr(store, "insert_entity", insert_entity)
    with pytest.raises(RuntimeError, match="catalogue write failed"):
        await _ingest(store, cfg, [_doc("a.md"), _doc("b.md")])

    assert store.dead(PREFIX) == set() and store.audit == []


@pytest.mark.asyncio
async def test_without_a_sweep_nothing_is_tombstoned(env):
    store, _, tracer, cfg = env
    await _ingest(store, cfg, [_doc("a.md"), _doc("b.md")])
    tracer.attrs.clear()

    summary = await pipeline_runner.ingest_documents([_doc("a.md")], cfg=cfg, tenant="default")

    assert summary.tombstoned is None and store.tombstone_calls == []
    assert "tombstone_skipped" not in tracer.attrs and "tombstoned" not in tracer.attrs


@pytest.mark.asyncio
async def test_row_rewritten_before_its_tombstone_is_kept(env):
    store, vector, _, cfg = env
    await _ingest(store, cfg, [_doc("a.md"), _doc("b.md", "one\n\ntwo")])
    rewritten = {store.id_of(f"{PREFIX}b.md"), store.id_of(f"{PREFIX}b.md#chunk=0")}
    swept = store.id_of(f"{PREFIX}b.md#chunk=1")

    def concurrent_writer(s: _Store, entity_id: str) -> None:
        if entity_id in rewritten:
            s.rows[entity_id].updated_at = s.tick()  # another run re-wrote it just now

    store.before_tombstone = concurrent_writer
    summary = await _ingest(store, cfg, [_doc("a.md")])

    assert summary.tombstoned == 1  # only the chunk nobody rewrote
    assert {f"{PREFIX}b.md", f"{PREFIX}b.md#chunk=0"} <= store.live(PREFIX)
    assert {a[7] for a in store.audit} == {swept}
    chunk = store.id_of(f"{PREFIX}b.md#chunk=0")
    assert chunk in vector.points and chunk not in vector.deleted
    assert swept not in vector.points


@pytest.mark.asyncio
async def test_audit_failure_rolls_the_tombstone_back_and_fails_the_run(env):
    store, _, _, cfg = env
    await _ingest(store, cfg, [_doc("a.md"), _doc("b.md")])
    store.fail_audit = True

    with pytest.raises(RuntimeError, match="audit insert failed"):
        await _ingest(store, cfg, [_doc("a.md")])

    assert store.dead(PREFIX) == set()


# --- vector cleanup ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_vector_delete_failure_does_not_fail_the_run(env, caplog):
    store, vector, _, cfg = env
    await _ingest(store, cfg, [_doc("a.md"), _doc("b.md")])
    vector.fail_delete = True

    summary = await _ingest(store, cfg, [_doc("a.md")])

    assert summary.tombstoned == 2 and f"{PREFIX}b.md" in store.dead(PREFIX)
    assert "vector cleanup failed" in caplog.text


@pytest.mark.asyncio
async def test_cleanup_query_failure_does_not_fail_the_run(env, caplog):
    store, _, _, cfg = env
    await _ingest(store, cfg, [_doc("a.md"), _doc("b.md")])
    store.fail_cleanup_query = True

    summary = await _ingest(store, cfg, [_doc("a.md")])

    assert summary.tombstoned == 2
    assert "vector cleanup failed" in caplog.text


@pytest.mark.asyncio
async def test_points_left_by_an_earlier_failed_cleanup_are_retried(env):
    store, vector, _, cfg = env
    await _ingest(store, cfg, [_doc("a.md"), _doc("b.md")])
    stale = store.id_of(f"{PREFIX}b.md#chunk=0")
    vector.fail_delete = True
    await _ingest(store, cfg, [_doc("a.md")])
    assert stale in vector.points
    vector.fail_delete = False

    await _ingest(store, cfg, [_doc("a.md")])  # unchanged re-run

    assert stale not in vector.points


@pytest.mark.asyncio
async def test_chunk_restored_before_the_cleanup_keeps_its_point(env):
    store, vector, _, cfg = env
    await _ingest(store, cfg, [_doc("a.md"), _doc("b.md")])
    chunk = store.id_of(f"{PREFIX}b.md#chunk=0")

    def concurrent_restore(s: _Store) -> None:
        # Another run re-ingests b.md between this run's tombstones and its cleanup.
        s.rows[chunk].tombstoned_at = None
        s.rows[chunk].updated_at = s.tick()

    store.before_cleanup = concurrent_restore
    summary = await _ingest(store, cfg, [_doc("a.md")])

    assert summary.tombstoned == 2  # b.md and its chunk were swept...
    assert chunk in vector.points and chunk not in vector.deleted  # ...but the point stays


@pytest.mark.asyncio
async def test_file_that_comes_back_is_restored_with_its_point(env):
    store, vector, _, cfg = env
    await _ingest(store, cfg, [_doc("a.md"), _doc("b.md")])
    await _ingest(store, cfg, [_doc("a.md")])
    await _ingest(store, cfg, [_doc("a.md"), _doc("b.md")])  # b.md comes back

    chunk = store.id_of(f"{PREFIX}b.md#chunk=0")
    assert f"{PREFIX}b.md#chunk=0" in store.live(PREFIX)
    assert chunk in vector.points


# --- through the real walk: skipped and ignored files ------------------------------


@pytest.mark.asyncio
async def test_files_the_walk_now_skips_or_ignores_are_swept(env, tmp_path):
    store, _, _, cfg = env
    repo = tmp_path / "repo"
    (repo / "vendor").mkdir(parents=True)
    (repo / "keep.md").write_text("keep")
    (repo / "big.md").write_text("small for now")
    (repo / "latin1.md").write_text("plain for now")
    (repo / "vendor" / "lib.py").write_text("def vendored():\n    return 1\n")

    def walk() -> list[GitDocument]:
        return list(
            git_connector.walk_repo(
                tenant=TENANT,
                repo_url="https://example.com/repo.git",
                repo_path=repo,
                revision="r",
            )
        )

    await _ingest(store, cfg, walk())
    assert f"{PREFIX}vendor/lib.py" in store.live(PREFIX)

    (repo / "big.md").write_text("x" * (git_connector.MAX_FILE_BYTES + 1))
    (repo / "latin1.md").write_bytes("caf\xe9".encode("latin-1"))
    (repo / ".graphifyignore").write_text("vendor/\n")
    summary = await _ingest(store, cfg, walk())

    assert summary.tombstoned == 6  # three files and one chunk each
    assert store.live(PREFIX) == {f"{PREFIX}keep.md", f"{PREFIX}keep.md#chunk=0"}


# --- run(): clock before the clone, actor, metric ---------------------------------


def _patch_repo(monkeypatch, store: _Store, docs, *, during_clone=None, unreadable=()):
    def ingest_repo(url, tenant, *, content_titles, unreadable: set[str]):
        if during_clone is not None:
            during_clone(store)
        unreadable.update(_unreadable)
        return list(docs)

    _unreadable = set(unreadable)
    monkeypatch.setattr(git_connector, "ingest_repo", ingest_repo)


@pytest.mark.asyncio
async def test_run_reads_the_clock_before_the_clone(env, monkeypatch):
    store, _, _, cfg = env
    _patch_repo(monkeypatch, store, [_doc("a.md"), _doc("b.md")])
    await pipeline_runner.run("https://example.com/repo.git", cfg, "default")

    def concurrent_run_adds_new_md(s: _Store) -> None:
        uri = f"{PREFIX}new.md"
        s.rows["new"] = _Row(
            entity_id="new", source_uri=uri, parent_entity_id=None, updated_at=s.tick()
        )

    # This run's tree predates new.md (another run wrote it while we cloned).
    _patch_repo(monkeypatch, store, [_doc("a.md")], during_clone=concurrent_run_adds_new_md)
    summary = await pipeline_runner.run("https://example.com/repo.git", cfg, "default")

    assert f"{PREFIX}new.md" in store.live(PREFIX)
    assert f"{PREFIX}b.md" in store.dead(PREFIX)
    assert summary.tombstoned == 2


@pytest.mark.asyncio
async def test_run_passes_unreadable_ids_and_the_actor_and_counts_the_metric(env, monkeypatch):
    store, _, _, cfg = env
    _patch_repo(monkeypatch, store, [_doc("a.md"), _doc("b.md"), _doc("locked.md")])
    await pipeline_runner.run("https://example.com/repo.git", cfg, "default")
    locked = _stable_id(TENANT, f"{PREFIX}locked.md")
    _patch_repo(monkeypatch, store, [_doc("a.md")], unreadable={locked})
    labels = {"connector": "git"}
    before = metrics.REGISTRY.get_sample_value("opencg_ingestion_tombstoned_total", labels) or 0
    actor = pipeline_runner.RunActor(principal="alice", roles=("admin",), auth_method="oidc")

    summary = await pipeline_runner.run(
        "https://example.com/repo.git", cfg, "default", run_id="run-9", actor=actor
    )

    assert summary.tombstoned == 2  # b.md and its chunk; locked.md is kept
    assert f"{PREFIX}locked.md" in store.live(PREFIX)
    assert len(store.audit) == 2
    for args in store.audit:
        assert (args[0], args[2], args[3], args[5]) == ("run-9", "alice", ["admin"], "oidc")
    after = metrics.REGISTRY.get_sample_value("opencg_ingestion_tombstoned_total", labels)
    assert after == before + 2


@pytest.mark.asyncio
async def test_a_tree_with_every_file_removed_is_swept(env, monkeypatch):
    store, _, _, cfg = env
    _patch_repo(monkeypatch, store, [_doc("a.md"), _doc("b.md")])
    await pipeline_runner.run("https://example.com/repo.git", cfg, "default")
    assert store.live(PREFIX)

    _patch_repo(monkeypatch, store, [])
    summary = await pipeline_runner.run("https://example.com/repo.git", cfg, "default")

    assert summary.parents == 0
    assert store.live(PREFIX) == set()
    assert summary.tombstoned == len(store.dead(PREFIX))
