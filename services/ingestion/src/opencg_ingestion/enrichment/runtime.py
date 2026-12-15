"""A small durable job runtime on Valkey (add-background-enrichment, design D3, D4).

Two registrations, both generic (the runtime knows an entry or a schedule name,
never a document):

* `consume(stream, group, handler, on_dead_letter, job=None)`: at-least-once delivery
  through a consumer group. An entry is acked after its handler returns,
  reclaimed when pending longer than the visibility timeout, and given up on
  after `max_attempts` deliveries, when `on_dead_letter` records the failure.
* `every(name, interval, handler)`: an interval schedule whose last start lives
  in Postgres and which runs under a Valkey lock, so replicas never overlap and
  a restart neither re-runs nor skips one.

The runtime writes no job state of its own; it counts
`opencg_enrichment_jobs_total{job,outcome}` and the handler duration.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from opencg_shared.config import openCGConfig
from opencg_shared.metrics import observe_enrichment_job, record_enrichment_job

from opencg_ingestion.enrichment import state

log = logging.getLogger("opencg.enrichment.runtime")

Handler = Callable[[dict[str, str]], Awaitable[str | None]]
DeadLetter = Callable[[dict[str, str], str, int], Awaitable[None]]
ScheduleHandler = Callable[[], Awaitable[None]]

LOCK_PREFIX = "opencg:enrichment:lock:"
MAX_LEASE = timedelta(minutes=15)
POLL_SECONDS = 30.0
READ_BLOCK_MS = 1000
READ_COUNT = 10


@dataclass
class _Consumer:
    stream: str
    group: str
    handler: Handler
    on_dead_letter: DeadLetter
    job: str = ""

    def __post_init__(self) -> None:
        self.job = self.job or f"{self.stream}:{self.group}"


@dataclass
class _Schedule:
    name: str
    interval: timedelta
    handler: ScheduleHandler


class Runtime:
    def __init__(
        self,
        *,
        valkey: Any,
        pool: Any,
        cfg: openCGConfig,
        tenant: str,
        consumer_name: str | None = None,
        poll_seconds: float = POLL_SECONDS,
    ) -> None:
        self._valkey = valkey
        self._pool = pool
        self.cfg = cfg
        self._tenant = tenant
        self._name = consumer_name or f"worker-{uuid.uuid4().hex[:8]}"
        self._poll = poll_seconds
        self._consumers: list[_Consumer] = []
        self._schedules: list[_Schedule] = []
        self._stop = asyncio.Event()
        self._tasks: list[asyncio.Task[None]] = []

    # -- registration ------------------------------------------------------

    def consume(
        self,
        stream: str,
        group: str,
        handler: Handler,
        on_dead_letter: DeadLetter,
        job: str | None = None,
    ) -> None:
        """Register a consumer; `job` is the metric label (default `stream:group`)."""
        self._consumers.append(_Consumer(stream, group, handler, on_dead_letter, job or ""))

    def every(self, name: str, interval: timedelta, handler: ScheduleHandler) -> None:
        self._schedules.append(_Schedule(name, interval, handler))

    # -- lifecycle ---------------------------------------------------------

    async def run(self) -> None:
        """Run every registration until `stop()`; returns after a clean shutdown."""
        self._tasks = [asyncio.create_task(self._consume_loop(c)) for c in self._consumers]
        self._tasks += [asyncio.create_task(self._schedule_loop(s)) for s in self._schedules]
        await self._stop.wait()
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    def stop(self) -> None:
        self._stop.set()

    # -- stream consumers --------------------------------------------------

    async def _ensure_group(self, c: _Consumer) -> None:
        try:
            await self._valkey.xgroup_create(c.stream, c.group, id="0", mkstream=True)
        except Exception as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    async def _consume_loop(self, c: _Consumer) -> None:
        ready = False
        while True:
            try:
                if not ready:
                    await self._ensure_group(c)
                    ready = True
                await self.poll_once(c)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                ready = False
                log.warning("consumer %s: %s", c.job, exc)
                await asyncio.sleep(min(self._poll, 1.0))

    async def poll_once(self, c: _Consumer, *, block_ms: int = READ_BLOCK_MS) -> None:
        """Reclaim stale entries, then read and handle one batch of new ones."""
        await self._reclaim(c)
        reply = await self._valkey.xreadgroup(
            c.group, self._name, {c.stream: ">"}, count=READ_COUNT, block=block_ms
        )
        for _stream, entries in reply or []:
            for entry_id, fields in entries:
                await self._deliver(c, entry_id, fields, attempts=1)

    async def _reclaim(self, c: _Consumer) -> None:
        idle_ms = self.cfg.enrichment.stream.visibility_timeout_seconds * 1000
        result = await self._valkey.xautoclaim(
            c.stream, c.group, self._name, min_idle_time=idle_ms, start_id="0-0", count=READ_COUNT
        )
        for entry_id, fields in result[1]:
            if fields is None:  # the entry was trimmed from the stream
                await self._valkey.xack(c.stream, c.group, entry_id)
                continue
            pending = await self._valkey.xpending_range(
                c.stream, c.group, min=entry_id, max=entry_id, count=1
            )
            attempts = int(pending[0]["times_delivered"]) if pending else 2
            await self._deliver(c, entry_id, fields, attempts=attempts)

    async def _deliver(self, c: _Consumer, entry_id: str, fields: dict[str, str], *, attempts: int):
        max_attempts = self.cfg.enrichment.stream.max_attempts
        if attempts > max_attempts:  # workers kept dying on it: give up without running
            await self._dead_letter(c, entry_id, fields, "delivery limit reached", attempts - 1)
            return
        started = time.monotonic()
        try:
            outcome = await c.handler(fields) or "ok"
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("job %s entry %s attempt %d failed: %s", c.job, entry_id, attempts, exc)
            if attempts >= max_attempts:
                await self._dead_letter(
                    c, entry_id, fields, str(exc) or type(exc).__name__, attempts
                )
            else:
                record_enrichment_job(c.job, "retry")
            return
        observe_enrichment_job(c.job, time.monotonic() - started)
        await self._valkey.xack(c.stream, c.group, entry_id)
        record_enrichment_job(c.job, outcome)

    async def _dead_letter(
        self, c: _Consumer, entry_id: str, fields: dict[str, str], error: str, attempts: int
    ) -> None:
        await self._valkey.xack(c.stream, c.group, entry_id)
        record_enrichment_job(c.job, "dead_letter")
        try:
            await c.on_dead_letter(fields, error, attempts)
        except Exception:
            log.exception("dead-letter callback for %s entry %s failed", c.job, entry_id)

    # -- schedules ---------------------------------------------------------

    async def _schedule_loop(self, s: _Schedule) -> None:
        while True:
            try:
                await self.run_schedule(s.name)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("schedule %s: %s", s.name, exc)
            await asyncio.sleep(min(self._poll, s.interval.total_seconds()))

    async def run_schedule(self, name: str, *, force: bool = False) -> bool:
        """Run schedule `name` if it is due and the lock is free; True when it ran."""
        s = next(x for x in self._schedules if x.name == name)
        if not force and not await state.schedule_is_due(
            self._pool, tenant=self._tenant, name=name, interval=s.interval
        ):
            return False
        lease = min(s.interval, MAX_LEASE)
        key = LOCK_PREFIX + name
        token = uuid.uuid4().hex
        if not await self._valkey.set(key, token, nx=True, px=int(lease.total_seconds() * 1000)):
            return False
        renew = asyncio.create_task(self._renew(key, token, lease))
        try:
            # Re-check under the lock: another worker may have just finished it.
            if not force and not await state.schedule_is_due(
                self._pool, tenant=self._tenant, name=name, interval=s.interval
            ):
                return False
            await state.schedule_start(self._pool, tenant=self._tenant, name=name)
            started = time.monotonic()
            try:
                await s.handler()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.exception("schedule %s failed", name)
                await state.schedule_finish(
                    self._pool,
                    tenant=self._tenant,
                    name=name,
                    status="failed",
                    error=str(exc) or type(exc).__name__,
                )
                record_enrichment_job(name, "error")
            else:
                await state.schedule_finish(self._pool, tenant=self._tenant, name=name, status="ok")
                record_enrichment_job(name, "ok")
            observe_enrichment_job(name, time.monotonic() - started)
            return True
        finally:
            renew.cancel()
            await asyncio.gather(renew, return_exceptions=True)
            try:
                if await self._valkey.get(key) == token:
                    await self._valkey.delete(key)
            except Exception:
                log.warning("could not release lock %s", key)

    async def _renew(self, key: str, token: str, lease: timedelta) -> None:
        while True:
            await asyncio.sleep(lease.total_seconds() / 3)
            try:
                if await self._valkey.get(key) == token:
                    await self._valkey.pexpire(key, int(lease.total_seconds() * 1000))
            except Exception:
                log.warning("could not renew lock %s", key)
