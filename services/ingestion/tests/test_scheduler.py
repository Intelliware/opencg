"""Scheduled runs, retry and backoff, status values, driven by an injected clock."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from opencg_ingestion.scheduler import (
    MAX_SLEEP_SECONDS,
    Scheduler,
    jitter,
    next_run_at,
    source_status,
    status_of,
)
from opencg_ingestion.source_state import SourceState
from opencg_shared import metrics
from opencg_shared.config import IngestionSourceCfg

pytestmark = pytest.mark.asyncio

T0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def _source(name="handbook", every=60, **overrides) -> IngestionSourceCfg:
    return IngestionSourceCfg.model_validate(
        {
            "name": name,
            "connector": "git",
            "schedule": {"every_minutes": every},
            "retry": {"max_attempts": 3, "initial_backoff_seconds": 60, "max_backoff_seconds": 90},
            "options": {"repo_url": f"https://example.com/{name}.git"},
            **overrides,
        }
    )


class Clock:
    def __init__(self, now: datetime = T0) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class Harness:
    """A scheduler whose runs succeed or fail on demand and save state like run_source."""

    def __init__(self, *sources, states=None, fail=(), save=True) -> None:
        self.clock = Clock()
        self.states: dict[str, SourceState] = dict(states or {})
        self.fail = set(fail)
        self.save = save
        self.started: list[tuple[str, str, datetime]] = []
        self.load_error: Exception | None = None
        self.scheduler = Scheduler(
            sources,
            tenant="default",
            load_states=self._load,
            run_one=self._run,
            clock=self.clock,
        )

    async def _load(self):
        if self.load_error:
            raise self.load_error
        return dict(self.states)

    async def _run(self, source, trigger):
        self.started.append((source.name, trigger, self.clock.now))
        old = self.states.get(source.name)
        failed = source.name in self.fail
        if self.save:
            self.states[source.name] = SourceState(
                source_name=source.name,
                connector="git",
                last_run_at=self.clock.now,
                last_status="failed" if failed else "succeeded",
                consecutive_failures=((old.consecutive_failures if old else 0) + 1)
                if failed
                else 0,
            )
        if failed:
            raise RuntimeError("clone of <options.repo_url> failed")


def _retries() -> float:
    return (
        metrics.REGISTRY.get_sample_value("opencg_ingestion_retries_total", {"connector": "git"})
        or 0.0
    )


async def test_a_never_run_source_runs_at_startup():
    h = Harness(_source())
    await h.scheduler.tick()
    assert h.started == [("handbook", "schedule", T0)]


async def test_restart_keeps_the_schedule():
    state = SourceState(
        "handbook", "git", last_run_at=T0 - timedelta(minutes=10), last_status="succeeded"
    )
    h = Harness(_source(), states={"handbook": state})
    wait = await h.scheduler.tick()
    assert h.started == []
    assert wait == MAX_SLEEP_SECONDS
    assert next_run_at(_source(), state, tenant="default", now=T0) == T0 + timedelta(minutes=50)


async def test_a_failure_is_retried_with_backoff_and_counted():
    source = _source()
    h = Harness(source, fail={"handbook"})
    await h.scheduler.tick()
    first = h.states["handbook"]
    due = next_run_at(source, first, tenant="default", now=h.clock.now)
    assert timedelta(seconds=30) <= due - first.last_run_at < timedelta(seconds=60)
    before = _retries()
    h.clock.now = due
    await h.scheduler.tick()
    assert h.started[-1][:2] == ("handbook", "retry")
    assert _retries() == before + 1


async def test_backoff_doubles_and_is_capped():
    source = _source()
    second = SourceState(
        "handbook", "git", last_run_at=T0, last_status="failed", consecutive_failures=2
    )
    delay = next_run_at(source, second, tenant="default", now=T0) - T0
    # 60 * 2 = 120, capped at max_backoff_seconds = 90, then * j in [0.5, 1).
    assert timedelta(seconds=45) <= delay < timedelta(seconds=90)
    uncapped = _source(
        retry={"max_attempts": 3, "initial_backoff_seconds": 60, "max_backoff_seconds": 600}
    )
    delay = next_run_at(uncapped, second, tenant="default", now=T0) - T0
    assert timedelta(seconds=60) <= delay < timedelta(seconds=120)


async def test_retries_exhausted_wait_a_full_interval_as_a_schedule_run():
    source = _source()
    exhausted = SourceState(
        "handbook", "git", last_run_at=T0, last_status="failed", consecutive_failures=3
    )
    assert next_run_at(source, exhausted, tenant="default", now=T0) == T0 + timedelta(minutes=60)
    assert source_status(source, exhausted, running=False, enabled=True) == "failed"
    h = Harness(source, states={"handbook": exhausted}, fail={"handbook"})
    h.clock.now = T0 + timedelta(minutes=60)
    before = _retries()
    await h.scheduler.tick()
    assert h.started[-1][1] == "schedule"
    assert _retries() == before


async def test_the_retry_time_is_stable():
    source = _source()
    state = SourceState(
        "handbook", "git", last_run_at=T0 + timedelta(microseconds=123), consecutive_failures=1
    )
    times = {
        next_run_at(source, state, tenant="default", now=T0 + timedelta(seconds=s))
        for s in range(5)
    }
    assert len(times) == 1
    # Jitter spreads sources and failures apart.
    assert jitter("default", "a", T0, 1) != jitter("default", "b", T0, 1)
    assert 0.5 <= jitter("default", "a", T0, 1) < 1


async def test_a_run_error_does_not_stop_the_other_sources():
    h = Harness(_source("broken"), _source("healthy"), fail={"broken"})
    await h.scheduler.tick()
    assert {name for name, _, _ in h.started} == {"broken", "healthy"}


async def test_a_source_whose_state_cannot_be_saved_runs_at_most_once_a_minute():
    h = Harness(_source(), fail={"handbook"}, save=False)
    await h.scheduler.tick()
    h.clock.advance(30)
    await h.scheduler.tick()
    assert len(h.started) == 1
    h.clock.advance(31)
    await h.scheduler.tick()
    assert len(h.started) == 2


async def test_a_state_load_error_keeps_the_last_known_state():
    state = SourceState("handbook", "git", last_run_at=T0, last_status="succeeded")
    h = Harness(_source(), states={"handbook": state})
    await h.scheduler.tick()
    h.load_error = RuntimeError("postgres down")
    h.clock.advance(60)
    await h.scheduler.tick()
    assert h.started == []


async def test_status_values():
    source = _source()
    ok = SourceState("handbook", "git", last_run_at=T0, last_status="succeeded")
    retrying = SourceState("handbook", "git", last_run_at=T0, consecutive_failures=1)
    assert source_status(source, None, running=False, enabled=True) == "scheduled"
    assert source_status(source, ok, running=True, enabled=True) == "running"
    assert source_status(source, retrying, running=False, enabled=True) == "retrying"
    assert source_status(source, ok, running=False, enabled=False) == "manual"
    manual = _source(schedule=None)
    assert source_status(manual, ok, running=False, enabled=True) == "manual"
    status = status_of(
        manual, ok, tenant="default", running=False, enabled=True, state_known=True, now=T0
    )
    assert status.next_run_at is None and status.error_count == 0


async def test_unscheduled_sources_are_never_started():
    h = Harness(_source(schedule=None))
    wait = await h.scheduler.tick()
    assert h.started == [] and wait == MAX_SLEEP_SECONDS


async def test_a_state_load_error_before_any_load_starts_nothing():
    h = Harness(_source())
    h.load_error = RuntimeError("postgres down")
    wait = await h.scheduler.tick()
    assert h.started == [] and wait == MAX_SLEEP_SECONDS
    h.load_error = None
    await h.scheduler.tick()
    assert len(h.started) == 1
