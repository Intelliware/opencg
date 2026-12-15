from __future__ import annotations

import asyncio
import contextlib
from typing import Any

import pytest
from opencg_ingestion.communities import job
from opencg_shared.config import CommunitiesCfg


class _Conn:
    """Records SQL; answers the job's reads from canned rows."""

    def __init__(self, *, edges, lock=True, last_fingerprint=None, previous=None, fail_on=None):
        self.calls: list[tuple[str, str, tuple[Any, ...]]] = []
        self.lock = lock
        self.last = last_fingerprint
        self.previous = previous or []
        self.edges = edges
        self.fail_on = fail_on
        self.in_txn = 0

    async def fetchval(self, sql, *args):
        self.calls.append(("fetchval", sql, args))
        if "pg_try_advisory_lock" in sql:
            return self.lock
        if "SELECT fingerprint" in sql:
            return self.last
        return None

    async def fetch(self, sql, *args):
        self.calls.append(("fetch", sql, args))
        if "relationship_edge" in sql:
            return [{"a": a, "b": b} for a, b in self.edges]
        if "community_member" in sql:
            return self.previous
        return [{"concept_id": c} for e in self.edges for c in e]

    async def execute(self, sql, *args):
        self.calls.append(("execute", sql, args))
        if self.fail_on and self.fail_on in sql:
            raise RuntimeError("boom")

    async def executemany(self, sql, rows):
        self.calls.append(("executemany", sql, tuple(rows)))

    @contextlib.asynccontextmanager
    async def transaction(self):
        yield

    def sqls(self, needle):
        return [c for c in self.calls if needle in c[1]]


EDGES = [("a", "b"), ("b", "c"), ("a", "c"), ("x", "y"), ("y", "z"), ("x", "z")]
CFG = CommunitiesCfg()


@pytest.mark.asyncio
async def test_a_run_writes_communities_and_swaps_current():
    conn = _Conn(edges=EDGES)
    result = await job.run_job(conn, CFG, tenant="default", trigger="cli")
    assert result.outcome == "succeeded" and result.community_count == 2
    members = conn.sqls("INSERT INTO opencg.community_member")[0][2]
    assert len(members) == 6
    sqls = [c[1] for c in conn.calls]
    clear = next(i for i, s in enumerate(sqls) if "SET is_current = false" in s)
    set_current = next(i for i, s in enumerate(sqls) if "is_current = true" in s)
    assert clear < set_current
    assert conn.sqls("pg_advisory_unlock")  # lock released
    assert any("DELETE FROM opencg.community_run" in s for s in sqls)


@pytest.mark.asyncio
async def test_an_unchanged_graph_is_skipped_unless_forced():
    first = _Conn(edges=EDGES)
    await job.run_job(first, CFG, tenant="default", trigger="cli")
    fingerprint = first.sqls("is_current = true")[0][2][1]

    skipped = _Conn(edges=EDGES, last_fingerprint=fingerprint)
    result = await job.run_job(skipped, CFG, tenant="default", trigger="schedule")
    assert result.outcome == "skipped"
    assert not skipped.sqls("INSERT INTO opencg.community ")
    assert not skipped.sqls("is_current = true")

    forced = _Conn(edges=EDGES, last_fingerprint=fingerprint)
    assert (
        await job.run_job(forced, CFG, tenant="default", trigger="cli", force=True)
    ).outcome == "succeeded"


@pytest.mark.asyncio
async def test_failure_leaves_the_current_run_and_releases_the_lock():
    conn = _Conn(edges=EDGES, fail_on="is_current = true")
    result = await job.run_job(conn, CFG, tenant="default", trigger="cli")
    assert result.outcome == "failed" and "boom" in (result.error or "")
    failed = [c for c in conn.sqls("SET status = $2")]
    assert failed and failed[-1][2][1] == "failed"
    unlock = conn.sqls("pg_advisory_unlock")
    assert unlock and unlock[0][2] == (job.lock_key("default"),)


@pytest.mark.asyncio
async def test_a_held_lock_returns_without_touching_anything():
    conn = _Conn(edges=EDGES, lock=False)
    result = await job.run_job(conn, CFG, tenant="default", trigger="schedule")
    assert result.outcome == "locked"
    assert [c[0] for c in conn.calls] == ["fetchval"]


@pytest.mark.asyncio
async def test_a_stable_community_keeps_its_id_across_runs():
    previous = [{"community_id": "old-1", "concept_id": c} for c in "abc"]
    conn = _Conn(edges=EDGES, previous=previous)
    await job.run_job(conn, CFG, tenant="default", trigger="cli")
    ids = {row[1] for row in conn.sqls("INSERT INTO opencg.community_member")[0][2]}
    assert "old-1" in ids


@pytest.mark.asyncio
async def test_a_summary_hook_failure_does_not_fail_the_run():
    async def boom(conn, run_id, communities):
        raise RuntimeError("model down")

    conn = _Conn(edges=EDGES)
    result = await job.run_job(conn, CFG, tenant="default", trigger="cli", after_members=boom)
    assert result.outcome == "succeeded"


@pytest.mark.asyncio
async def test_the_hook_runs_after_members_and_before_the_swap():
    seen: list[int] = []

    async def hook(conn, run_id, communities):
        seen.append(len(conn.calls))
        assert len(communities) == 2

    conn = _Conn(edges=EDGES)
    await job.run_job(conn, CFG, tenant="default", trigger="cli", after_members=hook)
    sqls = [c[1] for c in conn.calls]
    assert seen[0] > next(
        i for i, s in enumerate(sqls) if "community_member" in s and "INSERT" in s
    )
    assert seen[0] <= next(i for i, s in enumerate(sqls) if "is_current = true" in s)


@pytest.mark.asyncio
async def test_the_schedule_is_off_when_disabled_or_zero():
    ran = []

    async def run_once():
        ran.append(1)

    await job.schedule_loop(CommunitiesCfg(every_minutes=0), run_once)
    await job.schedule_loop(CommunitiesCfg(enabled=False), run_once)
    assert ran == []


@pytest.mark.asyncio
async def test_the_schedule_runs_each_interval_survives_errors_and_cancels():
    sleeps: list[float] = []
    ran: list[int] = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) > 3:
            await asyncio.sleep(3600)

    async def run_once():
        ran.append(1)
        if len(ran) == 1:
            raise RuntimeError("one bad run")

    task = asyncio.create_task(
        job.schedule_loop(CommunitiesCfg(every_minutes=5), run_once, sleep=fake_sleep)
    )
    for _ in range(20):
        await asyncio.sleep(0)
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    assert sleeps[:3] == [300, 300, 300] and len(ran) == 3


@pytest.mark.asyncio
async def test_cancellation_marks_the_run_failed_and_releases_the_lock():
    async def cancelled(conn, run_id, communities):
        raise asyncio.CancelledError

    conn = _Conn(edges=EDGES)
    with pytest.raises(asyncio.CancelledError):
        await job.run_job(conn, CFG, tenant="default", trigger="cli", after_members=cancelled)
    failed = conn.sqls("SET status = $2")
    assert failed and failed[-1][2][1] == "failed"
    assert conn.sqls("pg_advisory_unlock")
