from __future__ import annotations

import pytest
from opencg_ingestion.runs import RunStore


@pytest.mark.asyncio
async def test_add_returns_queued_run_with_timestamps():
    store = RunStore()
    run = await store.add(tenant="default", connector="git", repo="https://x")
    assert run.connector == "git"
    assert run.repo == "https://x"
    assert run.status == "queued"
    assert run.run_id
    assert run.started_at is not None
    assert run.finished_at is None


@pytest.mark.asyncio
async def test_update_status_and_finished_writes_finished_at():
    store = RunStore()
    run = await store.add(tenant="default", connector="git", repo="https://x")

    running = await store.update(run.run_id, status="running")
    assert running is not None
    assert running.status == "running"
    assert running.finished_at is None

    done = await store.update(run.run_id, status="succeeded", parents=5, chunks=23, finished=True)
    assert done is not None
    assert done.status == "succeeded"
    assert done.parents == 5
    assert done.chunks == 23
    assert done.finished_at is not None


@pytest.mark.asyncio
async def test_update_failure_records_error():
    store = RunStore()
    run = await store.add(tenant="default", connector="git", repo="https://x")
    failed = await store.update(run.run_id, status="failed", error="boom", finished=True)
    assert failed is not None
    assert failed.status == "failed"
    assert failed.error == "boom"


@pytest.mark.asyncio
async def test_update_unknown_id_returns_none():
    store = RunStore()
    out = await store.update("missing", status="failed")
    assert out is None


@pytest.mark.asyncio
async def test_list_recent_returns_most_recent_first():
    store = RunStore()
    a = await store.add(tenant="default", connector="git", repo="a")
    b = await store.add(tenant="default", connector="git", repo="b")
    items = await store.list_recent("default")
    assert [r.run_id for r in items] == [b.run_id, a.run_id]


@pytest.mark.asyncio
async def test_cap_evicts_oldest():
    store = RunStore(cap=3)
    runs = []
    for i in range(5):
        runs.append(await store.add(tenant="default", connector="git", repo=f"r{i}"))
    items = await store.list_recent("default")
    assert len(items) == 3
    # Newest three are kept; the first two are evicted.
    assert [r.repo for r in items] == ["r4", "r3", "r2"]


@pytest.mark.asyncio
async def test_list_recent_returns_only_the_tenants_runs_under_one_shared_cap():
    store = RunStore(cap=2)
    await store.add(tenant="acme", connector="git", repo="a0")
    a1 = await store.add(tenant="acme", connector="git", repo="a1")
    kept = await store.add(tenant="default", connector="git", repo="d0")
    # The cap is shared across tenants (per-tenant history is deferred).
    assert [r.repo for r in await store.list_recent("acme")] == ["a1"]
    assert [r.run_id for r in await store.list_recent("default")] == [kept.run_id]
    assert await store.list_recent("unknown") == []
    done = await store.update(a1.run_id, status="running")
    assert done is not None and done.status == "running"
