"""Fakes for the enrichment tests: a Valkey client and a Postgres pool."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any


class FakeValkey:
    """The slice of `redis.asyncio.Redis` the runtime and publisher use."""

    def __init__(self) -> None:
        self.now_ms = 0
        self.streams: dict[str, list[tuple[str, dict[str, str]]]] = {}
        self.groups: dict[tuple[str, str], dict[str, Any]] = {}
        self.kv: dict[str, tuple[str, int | None]] = {}
        self._seq = 0
        self.down = False

    def _check(self) -> None:
        if self.down:
            raise ConnectionError("valkey is down")

    async def xadd(self, name, fields, maxlen=None, approximate=True, **_):
        self._check()
        self._seq += 1
        entry_id = f"{self._seq}-0"
        self.streams.setdefault(name, []).append((entry_id, dict(fields)))
        return entry_id

    async def xgroup_create(self, name, groupname, id="0", mkstream=False):
        self._check()
        if (name, groupname) in self.groups:
            raise Exception("BUSYGROUP Consumer Group name already exists")
        self.streams.setdefault(name, [])
        self.groups[(name, groupname)] = {"cursor": 0, "pending": {}}

    async def xreadgroup(self, groupname, consumername, streams, count=None, block=None):
        self._check()
        out = []
        for name in streams:
            group = self.groups[(name, groupname)]
            entries = self.streams[name][group["cursor"] : group["cursor"] + (count or 10)]
            group["cursor"] += len(entries)
            for entry_id, _fields in entries:
                group["pending"][entry_id] = {
                    "delivered_at": self.now_ms,
                    "times": 1,
                    "consumer": consumername,
                }
            if entries:
                out.append((name, list(entries)))
        return out

    def _fields(self, name, entry_id):
        return next((f for i, f in self.streams[name] if i == entry_id), None)

    async def xack(self, name, groupname, *ids):
        self._check()
        for entry_id in ids:
            self.groups[(name, groupname)]["pending"].pop(entry_id, None)

    async def xautoclaim(
        self, name, groupname, consumername, min_idle_time, start_id="0-0", count=None
    ):
        self._check()
        group = self.groups[(name, groupname)]
        claimed = []
        for entry_id, meta in sorted(group["pending"].items()):
            if self.now_ms - meta["delivered_at"] >= min_idle_time:
                meta.update(
                    delivered_at=self.now_ms, times=meta["times"] + 1, consumer=consumername
                )
                claimed.append((entry_id, self._fields(name, entry_id)))
        return ["0-0", claimed, []]

    async def xpending_range(self, name, groupname, min, max, count, **_):
        self._check()
        meta = self.groups[(name, groupname)]["pending"].get(min)
        return [{"message_id": min, "times_delivered": meta["times"]}] if meta else []

    async def set(self, key, value, nx=False, px=None):
        self._check()
        current = self.kv.get(key)
        if current is not None and (current[1] is None or current[1] > self.now_ms) and nx:
            return None
        self.kv[key] = (value, self.now_ms + px if px else None)
        return True

    async def get(self, key):
        self._check()
        current = self.kv.get(key)
        if current is None or (current[1] is not None and current[1] <= self.now_ms):
            return None
        return current[0]

    async def delete(self, key):
        self.kv.pop(key, None)

    async def pexpire(self, key, ms):
        if key in self.kv:
            self.kv[key] = (self.kv[key][0], self.now_ms + ms)

    async def ping(self):
        self._check()
        return True


class FakePool:
    """Just enough of asyncpg for `enrichment.state`: schedule + job-state tables."""

    def __init__(self, clock=None) -> None:
        self.clock = clock or (lambda: datetime(2026, 1, 1))
        self.schedules: dict[tuple[str, str], dict[str, Any]] = {}
        self.jobs: dict[tuple[str, str, str], dict[str, Any]] = {}
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    async def fetchrow(self, sql: str, *args: Any):
        self.calls.append((sql, args))
        if "FROM opencg.enrichment_schedule" in sql:
            row = self.schedules.get((args[0], args[1]))
            if row is None:
                return None
            started = row["last_started_at"]
            interval: timedelta = args[2]
            return {"due": started is None or started + interval <= self.clock()}
        if "FROM opencg.enrichment_job_state" in sql:
            tenant, entity_id, job, content_hash, version = args
            row = self.jobs.get((tenant, entity_id, job))
            ok = (
                row
                and row["content_hash"] == content_hash
                and row["job_version"] == version
                and row["status"] in ("ok", "skipped")
            )
            return {"?column?": 1} if ok else None
        raise AssertionError(sql)

    async def execute(self, sql: str, *args: Any):
        self.calls.append((sql, args))
        flat = re.sub(r"\s+", " ", sql).strip()
        if flat.startswith("INSERT INTO opencg.enrichment_schedule"):
            self.schedules[(args[0], args[1])] = {
                "last_started_at": self.clock(),
                "last_status": "running",
                "last_error": None,
            }
        elif flat.startswith("UPDATE opencg.enrichment_schedule"):
            self.schedules[(args[0], args[1])].update(last_status=args[2], last_error=args[3])
        elif flat.startswith("INSERT INTO opencg.enrichment_job_state"):
            tenant, entity_id, job, content_hash, version, status, attempts, error = args
            self.jobs[(tenant, entity_id, job)] = {
                "content_hash": content_hash,
                "job_version": version,
                "status": status,
                "attempts": attempts,
                "last_error": error,
            }
        else:
            raise AssertionError(sql)
