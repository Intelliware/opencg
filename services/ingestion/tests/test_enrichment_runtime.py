"""The enrichment runtime: delivery, retries, dead letters, schedules (design D3, D4)."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from enrichment_fakes import FakePool, FakeValkey
from opencg_ingestion.enrichment import state
from opencg_ingestion.enrichment.runtime import Runtime
from opencg_shared.config import openCGConfig
from opencg_shared.metrics import REGISTRY

STREAM, GROUP = "opencg:test:stream", "g"


def _jobs(job: str, outcome: str) -> float:
    return (
        REGISTRY.get_sample_value("opencg_enrichment_jobs_total", {"job": job, "outcome": outcome})
        or 0.0
    )


def _runtime(valkey, pool, *, name="w1") -> Runtime:
    cfg = openCGConfig()
    cfg.enrichment.stream.max_attempts = 3
    cfg.enrichment.stream.visibility_timeout_seconds = 300
    return Runtime(valkey=valkey, pool=pool, cfg=cfg, tenant="t", consumer_name=name)


async def _start(rt: Runtime, valkey: FakeValkey, handler, dead, job=None):
    rt.consume(STREAM, GROUP, handler, dead, job=job)
    await rt._ensure_group(rt._consumers[0])


@pytest.mark.asyncio
async def test_success_acks_and_counts_once():
    v, pool = FakeValkey(), FakePool()
    rt = _runtime(v, pool)
    seen = []

    async def handler(fields):
        seen.append(fields)

    async def dead(*a):
        raise AssertionError("not expected")

    await _start(rt, v, handler, dead, job="relationship_inference")
    await v.xadd(STREAM, {"entity_id": "e1"})
    before = _jobs("relationship_inference", "ok")
    await rt.poll_once(rt._consumers[0], block_ms=0)

    assert seen == [{"entity_id": "e1"}]
    assert v.groups[(STREAM, GROUP)]["pending"] == {}
    assert _jobs("relationship_inference", "ok") == before + 1


def test_job_label_defaults_to_stream_and_group():
    rt = _runtime(FakeValkey(), FakePool())
    rt.consume(STREAM, GROUP, None, None)
    assert rt._consumers[0].job == f"{STREAM}:{GROUP}"


@pytest.mark.asyncio
async def test_failure_is_redelivered_then_dead_lettered_once():
    v, pool = FakeValkey(), FakePool()
    rt = _runtime(v, pool)
    calls, dead_calls = [], []

    async def handler(fields):
        calls.append(fields)
        raise RuntimeError("model timeout")

    async def dead(fields, error, attempts):
        dead_calls.append((fields, error, attempts))

    await _start(rt, v, handler, dead)
    c = rt._consumers[0]
    await v.xadd(STREAM, {"entity_id": "e1"})
    for _ in range(3):
        await rt.poll_once(c, block_ms=0)
        assert len(dead_calls) == (1 if len(calls) == 3 else 0)
        v.now_ms += 301_000  # past the visibility timeout: the next poll reclaims it
    await rt.poll_once(c, block_ms=0)

    assert len(calls) == 3  # exactly max_attempts runs
    assert dead_calls == [({"entity_id": "e1"}, "model timeout", 3)]
    assert v.groups[(STREAM, GROUP)]["pending"] == {}  # acked after the third failure


@pytest.mark.asyncio
async def test_dead_letter_callback_error_does_not_stop_the_loop():
    v, pool = FakeValkey(), FakePool()
    rt = _runtime(v, pool)

    async def handler(fields):
        raise RuntimeError("x")

    async def dead(*a):
        raise RuntimeError("callback broke")

    await _start(rt, v, handler, dead)
    c = rt._consumers[0]
    await v.xadd(STREAM, {"a": "1"})
    for _ in range(3):
        await rt.poll_once(c, block_ms=0)
        v.now_ms += 301_000
    assert v.groups[(STREAM, GROUP)]["pending"] == {}


@pytest.mark.asyncio
async def test_entry_pending_past_the_timeout_is_reclaimed_by_another_worker():
    v, pool = FakeValkey(), FakePool()
    dead_runtime = _runtime(v, pool, name="dies")
    seen = []

    async def crash(fields):
        raise KeyboardInterrupt  # not an Exception: the worker "dies" before acking

    async def ok(fields):
        seen.append(fields)

    async def dead(*a):
        pass

    await _start(dead_runtime, v, crash, dead)
    await v.xadd(STREAM, {"entity_id": "e9"})
    with pytest.raises(KeyboardInterrupt):
        await dead_runtime.poll_once(dead_runtime._consumers[0], block_ms=0)

    survivor = _runtime(v, pool, name="lives")
    survivor.consume(STREAM, GROUP, ok, dead)
    await survivor.poll_once(survivor._consumers[0], block_ms=0)
    assert seen == []  # not idle long enough yet
    v.now_ms += 301_000
    await survivor.poll_once(survivor._consumers[0], block_ms=0)
    assert seen == [{"entity_id": "e9"}]
    assert v.groups[(STREAM, GROUP)]["pending"] == {}


@pytest.mark.asyncio
async def test_schedule_runs_once_across_two_runtimes():
    v, pool = FakeValkey(), FakePool()
    runs = []

    async def work():
        runs.append(1)

    a, b = _runtime(v, pool, name="a"), _runtime(v, pool, name="b")
    for rt in (a, b):
        rt.every("freshness", timedelta(hours=1), work)
    assert await a.run_schedule("freshness") is True
    assert await b.run_schedule("freshness") is False  # not due: last start is recent
    assert len(runs) == 1
    row = pool.schedules[("t", "freshness")]
    assert row["last_status"] == "ok"


@pytest.mark.asyncio
async def test_held_lock_blocks_a_second_worker_even_when_due():
    v, pool = FakeValkey(), FakePool()
    runs = []

    async def work():
        runs.append(1)

    rt = _runtime(v, pool)
    rt.every("s", timedelta(hours=1), work)
    await v.set("opencg:enrichment:lock:s", "someone-else", nx=True, px=60_000)
    assert await rt.run_schedule("s") is False
    assert runs == []
    assert ("t", "s") not in pool.schedules


@pytest.mark.asyncio
async def test_restart_does_not_rerun_early_but_runs_when_due():
    now = [datetime(2026, 1, 1, 12, 0)]
    v, pool = FakeValkey(), FakePool(clock=lambda: now[0])
    runs = []

    async def work():
        runs.append(1)

    first = _runtime(v, pool, name="before")
    first.every("hourly", timedelta(hours=1), work)
    assert await first.run_schedule("hourly") is True
    now[0] += timedelta(minutes=10)  # a restart ten minutes later: a fresh runtime
    second = _runtime(v, pool, name="after")
    second.every("hourly", timedelta(hours=1), work)
    assert await second.run_schedule("hourly") is False
    now[0] += timedelta(minutes=51)
    assert await second.run_schedule("hourly") is True
    assert len(runs) == 2


@pytest.mark.asyncio
async def test_failed_schedule_is_recorded_and_the_lock_released():
    v, pool = FakeValkey(), FakePool()

    async def boom():
        raise RuntimeError("db gone")

    rt = _runtime(v, pool)
    rt.every("s", timedelta(hours=1), boom)
    assert await rt.run_schedule("s") is True
    row = pool.schedules[("t", "s")]
    assert row["last_status"] == "failed" and "db gone" in row["last_error"]
    assert await v.get("opencg:enrichment:lock:s") is None


@pytest.mark.asyncio
async def test_record_failure_writes_failed_and_counts_once():
    pool = FakePool()
    key = {"job": "relationship_inference", "reason": "timeout"}
    before = REGISTRY.get_sample_value("opencg_enrichment_errors_total", key) or 0.0
    await state.record_failure(
        pool,
        job="relationship_inference",
        tenant="t",
        entity_id="e1",
        content_hash="h",
        job_version="v1",
        attempts=3,
        error="x" * 900,
        reason="timeout",
    )
    row = pool.jobs[("t", "e1", "relationship_inference")]
    assert row["status"] == "failed" and row["attempts"] == 3 and len(row["last_error"]) == 500
    assert REGISTRY.get_sample_value("opencg_enrichment_errors_total", key) == before + 1
