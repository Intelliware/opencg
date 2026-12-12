"""Scheduled runs of configured sources, with retry and backoff (design D9).

One asyncio task in the ingestion service. Each wake it reloads every source's
saved state, runs the sources that are due one after another, and sleeps until
the next is due (at most a minute). Due times come from `connector_state`, so a
restart doesn't re-run a source that isn't due, and a run from the CLI moves the
schedule too. The functions below are also what `GET /connectors` reports.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import Awaitable, Callable, Iterable
from datetime import UTC, datetime, timedelta

from opencg_shared import SourceStatus
from opencg_shared.config import IngestionSourceCfg
from opencg_shared.metrics import record_ingestion_retry

from opencg_ingestion.source_state import SourceState

log = logging.getLogger(__name__)

# The scheduler never starts one source twice within this, whatever its saved
# state says, so a source whose state can't be saved can't spin.
FLOOR_SECONDS = 60
MAX_SLEEP_SECONDS = 60
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

LoadStates = Callable[[], Awaitable[dict[str, SourceState]]]
RunOne = Callable[[IngestionSourceCfg, str], Awaitable[object]]


def _utcnow() -> datetime:
    return datetime.now(UTC)


def jitter(tenant: str, source_name: str, last_run_at: datetime, failures: int) -> float:
    """A factor in [0.5, 1): spread across sources, the same for one failure every time."""
    micros = (last_run_at - _EPOCH) // timedelta(microseconds=1)
    key = f"{tenant}\0{source_name}\0{micros}\0{failures}".encode()
    u = int.from_bytes(hashlib.sha256(key).digest()[:8], "big") / 2**64
    return 0.5 + 0.5 * u


def retry_pending(source: IngestionSourceCfg, state: SourceState | None) -> bool:
    return state is not None and 0 < state.consecutive_failures < source.retry.max_attempts


def next_run_at(
    source: IngestionSourceCfg, state: SourceState | None, *, tenant: str, now: datetime
) -> datetime | None:
    """When the source is next due; `None` for a source without a schedule."""
    if source.schedule is None:
        return None
    if state is None or state.last_run_at is None:
        return now
    if retry_pending(source, state):
        retry = source.retry
        failures = state.consecutive_failures
        base = min(retry.initial_backoff_seconds * 2 ** (failures - 1), retry.max_backoff_seconds)
        delay = base * jitter(tenant, source.name, state.last_run_at, failures)
    else:
        delay = source.schedule.every_minutes * 60
    return state.last_run_at + timedelta(seconds=delay)


def source_status(
    source: IngestionSourceCfg, state: SourceState | None, *, running: bool, enabled: bool
) -> str:
    if running:
        return "running"
    if source.schedule is None or not enabled:
        return "manual"
    if state is not None and state.consecutive_failures >= source.retry.max_attempts:
        return "failed"
    if retry_pending(source, state):
        return "retrying"
    return "scheduled"


def status_of(
    source: IngestionSourceCfg,
    state: SourceState | None,
    *,
    tenant: str,
    running: bool,
    enabled: bool,
    state_known: bool,
    now: datetime,
) -> SourceStatus:
    """A source's entry on `GET /connectors`; state fields are null when unknown."""
    every = source.schedule.every_minutes if source.schedule else None
    status = source_status(source, state, running=running, enabled=enabled)
    if not state_known:
        return SourceStatus(
            name=source.name,
            classification=source.classification,
            every_minutes=every,
            status=status,
        )
    due = next_run_at(source, state, tenant=tenant, now=now) if enabled else None
    return SourceStatus(
        name=source.name,
        classification=source.classification,
        every_minutes=every,
        status=status,
        last_run_at=state.last_run_at if state else None,
        last_status=state.last_status if state else None,
        last_error=state.last_error if state else None,
        next_run_at=due,
        error_count=state.consecutive_failures if state else 0,
        embed_errors=state.last_embed_errors if state else 0,
    )


class Scheduler:
    def __init__(
        self,
        sources: Iterable[IngestionSourceCfg],
        *,
        tenant: str,
        load_states: LoadStates,
        run_one: RunOne,
        clock: Callable[[], datetime] = _utcnow,
        sleep: Callable[[float], Awaitable[object]] = asyncio.sleep,
    ) -> None:
        self.sources = [source for source in sources if source.schedule is not None]
        self.tenant = tenant
        self._load_states = load_states
        self._run_one = run_one
        self._clock = clock
        self._sleep = sleep
        self.running: set[str] = set()
        self._states: dict[str, SourceState] = {}
        self._loaded = False
        self._last_started: dict[str, datetime] = {}

    def _due_at(self, source: IngestionSourceCfg, now: datetime) -> datetime:
        state = self._states.get(source.name)
        due = next_run_at(source, state, tenant=self.tenant, now=now)
        started = self._last_started.get(source.name)
        if started is None:
            return due
        # The floor applies only when the last run we started left no newer state.
        if state is None or state.last_run_at is None or state.last_run_at < started:
            due = max(due, started + timedelta(seconds=FLOOR_SECONDS))
        return due

    async def tick(self) -> float:
        """Run every due source once; return the seconds to sleep before the next tick."""
        try:
            self._states = await self._load_states()
            self._loaded = True
        except Exception as exc:
            log.warning("scheduler could not load source state: %s", exc)
            if not self._loaded:
                # Without any saved state every source would look never-run.
                return MAX_SLEEP_SECONDS
        now = self._clock()
        due = sorted(
            ((self._due_at(source, now), source) for source in self.sources),
            key=lambda pair: pair[0],
        )
        ran = False
        for due_at, source in due:
            if due_at > now or source.name in self.running:
                continue
            ran = True
            trigger = (
                "retry" if retry_pending(source, self._states.get(source.name)) else "schedule"
            )
            if trigger == "retry":
                record_ingestion_retry(connector=source.connector)
            self._last_started[source.name] = self._clock()
            self.running.add(source.name)
            try:
                await self._run_one(source, trigger)
            except Exception as exc:
                # run_source has already recorded and redacted the failure.
                log.warning("scheduled run of source %r failed: %s", source.name, exc)
            finally:
                self.running.discard(source.name)
        if ran:
            return 1.0
        now = self._clock()
        upcoming = [self._due_at(source, now) for source in self.sources]
        if not upcoming:
            return MAX_SLEEP_SECONDS
        wait = (min(upcoming) - now).total_seconds()
        return min(MAX_SLEEP_SECONDS, max(1.0, wait))

    async def run_forever(self) -> None:
        while True:
            try:
                wait = await self.tick()
            except Exception:
                log.exception("scheduler tick failed")
                wait = MAX_SLEEP_SECONDS
            await self._sleep(wait)
