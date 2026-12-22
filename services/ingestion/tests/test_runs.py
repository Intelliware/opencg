"""`RunStore` against a fake asyncpg pool that records SQL and arguments."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from opencg_ingestion.runs import (
    INTERRUPTED_ERROR,
    MAX_ERROR_CHARS,
    InvalidCursor,
    RunStore,
    decode_cursor,
    encode_cursor,
)

TENANT = "acme"


class _Conn:
    def __init__(self, pool: _Pool) -> None:
        self.pool = pool

    async def fetchrow(self, sql: str, *args: Any) -> Any:
        self.pool.calls.append((sql, args))
        return self.pool.row_for(args)

    async def fetch(self, sql: str, *args: Any) -> list[Any]:
        self.pool.calls.append((sql, args))
        return self.pool.rows

    async def execute(self, sql: str, *args: Any) -> str:
        self.pool.calls.append((sql, args))
        return self.pool.status


class _Acquire:
    def __init__(self, conn: _Conn) -> None:
        self.conn = conn

    async def __aenter__(self) -> _Conn:
        return self.conn

    async def __aexit__(self, *exc: object) -> None:
        return None


class _Pool:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple]] = []
        self.rows: list[dict] = []
        self.status = "DELETE 0"
        self.updated: dict | None = None

    def acquire(self) -> _Acquire:
        return _Acquire(_Conn(self))

    def row_for(self, args: tuple) -> dict | None:
        """INSERT echoes the row it was given; UPDATE returns `updated` (or no row)."""
        sql = self.calls[-1][0]
        if "INSERT" in sql:
            keys = ("run_id", "tenant", "connector", "source", "repo", "trigger")
            row = _row(**dict(zip(keys, args, strict=False)))
            row.update(classification=args[6], requested_by=args[7], started_at=args[8])
            return row
        return self.updated


def _row(**kw: Any) -> dict:
    base = {
        "run_id": uuid4(),
        "connector": "git",
        "source": None,
        "repo": None,
        "trigger": "manual",
        "status": "queued",
        "classification": "internal",
        "requested_by": None,
        "started_at": datetime(2026, 12, 1, tzinfo=UTC),
        "finished_at": None,
        "parents": None,
        "chunks": None,
        "tombstoned": None,
        "embed_errors": None,
        "kinds_created": None,
        "kinds_reused": None,
        "concepts_kinded": None,
        "error": None,
    }
    base.update(kw)
    return base


def _store(pool: _Pool) -> RunStore:
    return RunStore(pool, TENANT, retention_days=30)


@pytest.mark.asyncio
async def test_add_inserts_a_queued_row_for_the_tenant():
    pool = _Pool()
    run = await _store(pool).add(
        connector="git",
        repo="https://x",
        source="handbook",
        trigger="schedule",
        requested_by="p",
        classification="public",
    )
    sql, args = pool.calls[0]
    assert "INSERT INTO opencg.ingestion_run" in sql and "'queued'" in sql
    assert args[1] == TENANT
    assert (run.status, run.source, run.trigger, run.requested_by) == (
        "queued",
        "handbook",
        "schedule",
        "p",
    )
    assert run.classification == "public"
    assert run.run_id == str(args[0])
    assert run.finished_at is None


@pytest.mark.asyncio
async def test_update_coalesces_filters_on_tenant_and_stamps_finished_at():
    pool = _Pool()
    pool.updated = _row(status="succeeded", parents=5, chunks=23)
    run = await _store(pool).update(
        str(pool.updated["run_id"]), status="succeeded", parents=5, chunks=23, finished=True
    )
    sql, args = pool.calls[0]
    assert "COALESCE($3, status)" in sql and "COALESCE($4, parents)" in sql
    assert "WHERE tenant = $1 AND run_id = $2" in sql
    assert "CASE WHEN $12 THEN now() ELSE finished_at END" in sql
    assert args[0] == TENANT and args[2] == "succeeded" and args[-1] is True
    assert (run.status, run.parents, run.chunks) == ("succeeded", 5, 23)


@pytest.mark.asyncio
async def test_update_cuts_a_long_error():
    pool = _Pool()
    pool.updated = _row()
    await _store(pool).update(str(uuid4()), status="failed", error="x" * 5000, finished=True)
    assert len(pool.calls[0][1][6]) == MAX_ERROR_CHARS


@pytest.mark.asyncio
async def test_update_unknown_or_malformed_id_returns_none():
    pool = _Pool()
    assert await _store(pool).update(str(uuid4()), status="failed") is None
    assert await _store(pool).update("missing", status="failed") is None


@pytest.mark.asyncio
async def test_list_recent_is_newest_first_capped_at_100_for_the_tenant():
    pool = _Pool()
    pool.rows = [_row(repo="b"), _row(repo="a")]
    runs = await _store(pool).list_recent()
    sql, args = pool.calls[0]
    assert "ORDER BY started_at DESC, run_id DESC" in sql and "tenant = $1" in sql
    assert args == (TENANT, 101)
    assert [r.repo for r in runs] == ["b", "a"]


@pytest.mark.asyncio
async def test_list_page_filters_and_returns_a_cursor_when_more_rows_exist():
    pool = _Pool()
    start = datetime(2026, 12, 1, tzinfo=UTC)
    pool.rows = [_row(started_at=start - timedelta(minutes=i), source="s") for i in range(3)]
    runs, nxt = await _store(pool).list_page(limit=2, source="s", status="failed")
    sql, args = pool.calls[0]
    assert "source = $2" in sql and "status = $3" in sql
    assert args == (TENANT, "s", "failed", 3)
    assert len(runs) == 2 and nxt is not None
    stamp, last_id = decode_cursor(nxt)
    assert (stamp, str(last_id)) == (runs[-1].started_at, runs[-1].run_id)


@pytest.mark.asyncio
async def test_list_page_on_the_last_page_has_no_cursor_and_keysets_on_before():
    pool = _Pool()
    pool.rows = [_row()]
    cursor = encode_cursor(datetime(2026, 12, 1, tzinfo=UTC), str(uuid4()))
    runs, nxt = await _store(pool).list_page(limit=5, before=cursor)
    sql, args = pool.calls[0]
    assert "(started_at, run_id) < ($2, $3)" in sql
    assert isinstance(args[2], UUID)
    assert len(runs) == 1 and nxt is None


@pytest.mark.parametrize(
    "bad", ["", "!!!", "bm90LWEtY3Vyc29y", encode_cursor(datetime(2026, 1, 1), "x")]
)
@pytest.mark.asyncio
async def test_malformed_cursor_is_rejected_before_any_query(bad):
    pool = _Pool()
    with pytest.raises(InvalidCursor):
        await _store(pool).list_page(before=bad)
    assert pool.calls == []


def test_cursor_round_trips():
    stamp, rid = datetime(2026, 12, 1, 9, 30, tzinfo=UTC), str(uuid4())
    assert decode_cursor(encode_cursor(stamp, rid)) == (stamp, UUID(rid))


@pytest.mark.asyncio
async def test_recover_marks_active_runs_interrupted_and_returns_their_connectors():
    pool = _Pool()
    pool.rows = [{"connector": "git"}, {"connector": "web"}]
    assert await _store(pool).recover_interrupted() == ["git", "web"]
    sql, args = pool.calls[0]
    assert "status = 'interrupted'" in sql and "status IN ('queued', 'running')" in sql
    assert "WHERE tenant = $1" in sql and "RETURNING connector" in sql
    assert args == (TENANT, INTERRUPTED_ERROR)


@pytest.mark.asyncio
async def test_prune_deletes_only_finished_rows_older_than_the_retention():
    pool = _Pool()
    pool.status = "DELETE 4"
    assert await _store(pool).prune() == 4
    sql, args = pool.calls[0]
    assert "status NOT IN ('queued', 'running')" in sql and "tenant = $1" in sql
    assert "started_at < now() - make_interval(days => $2)" in sql
    assert args == (TENANT, 30)


@pytest.mark.asyncio
async def test_a_per_call_tenant_overrides_the_stores_default():
    pool = _Pool()
    await _store(pool).add(connector="git", repo="r", tenant="acme")
    assert pool.calls[0][1][1] == "acme"
    pool = _Pool()
    pool.rows = [_row()]
    await _store(pool).list_page(tenant="acme")
    assert pool.calls[0][1][0] == "acme"
