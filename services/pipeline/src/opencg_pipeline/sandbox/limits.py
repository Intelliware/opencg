"""Per-principal limits (design D8): one question in flight, and an hourly turn count."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Protocol

from opencg_pipeline.sandbox.valkey import Valkey, ValkeyError

LOCK_TTL_SECONDS = 120
# An agent run holds the lock for its time budget plus this, for the last model call.
AGENT_LOCK_MARGIN_SECONDS = 120
WINDOW_SECONDS = 3600

_RELEASE = (
    "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) "
    "else return 0 end"
)


class LimitStore(Protocol):
    async def acquire(self, key: str, token: str, ttl: int) -> bool: ...
    async def release(self, key: str, token: str) -> None: ...
    async def hit(self, key: str, window: int) -> tuple[int, int]: ...


class LimiterUnavailable(Exception):
    """The limit store could not be reached; the sandbox fails closed."""


class Busy(Exception):
    pass


class RateLimited(Exception):
    def __init__(self, retry_after: int) -> None:
        super().__init__(f"retry after {retry_after}s")
        self.retry_after = retry_after


class ValkeyLimitStore:
    def __init__(self, client: Valkey) -> None:
        self._client = client

    async def acquire(self, key: str, token: str, ttl: int) -> bool:
        return await self._client.execute("SET", key, token, "NX", "EX", ttl) == "OK"

    async def release(self, key: str, token: str) -> None:
        await self._client.execute("EVAL", _RELEASE, 1, key, token)

    async def hit(self, key: str, window: int) -> tuple[int, int]:
        count = int(await self._client.execute("INCR", key))
        if count == 1:
            await self._client.execute("EXPIRE", key, window)
        ttl = int(await self._client.execute("TTL", key))
        if ttl < 0:  # a key left without expiry (a crash between INCR and EXPIRE)
            await self._client.execute("EXPIRE", key, window)
            ttl = window
        return count, ttl

    async def close(self) -> None:
        await self._client.close()


class MemoryLimitStore:
    """In-process store for tests."""

    def __init__(self) -> None:
        self.locks: dict[str, tuple[str, float]] = {}
        self.counts: dict[str, tuple[int, float]] = {}

    async def acquire(self, key: str, token: str, ttl: int) -> bool:
        held = self.locks.get(key)
        if held and held[1] > time.monotonic():
            return False
        self.locks[key] = (token, time.monotonic() + ttl)
        return True

    async def release(self, key: str, token: str) -> None:
        if self.locks.get(key, ("", 0))[0] == token:
            del self.locks[key]

    async def hit(self, key: str, window: int) -> tuple[int, int]:
        count, expires = self.counts.get(key, (0, 0.0))
        now = time.monotonic()
        if expires <= now:
            count, expires = 0, now + window
        self.counts[key] = (count + 1, expires)
        return count + 1, max(1, int(expires - now))

    async def close(self) -> None:
        return None


@dataclass
class Lease:
    key: str
    token: str


class SandboxLimiter:
    def __init__(self, store: LimitStore, *, turns_per_hour: int) -> None:
        self._store = store
        self._turns_per_hour = turns_per_hour

    @staticmethod
    def _key(tenant: str, principal: str, kind: str) -> str:
        return f"opencg:sandbox:{tenant}:{principal}:{kind}"

    async def admit(
        self,
        tenant: str,
        principal: str,
        *,
        kind: str = "turns",
        limit: int | None = None,
        lock_ttl: int = LOCK_TTL_SECONDS,
    ) -> Lease:
        """Take the in-flight lock, then count the turn (or, with `kind`, another counter
        such as agent runs, against `limit`). The lock is shared by every kind, so one
        sandbox request is in flight per principal. Raises Busy, RateLimited or
        LimiterUnavailable; on success the caller must `release` the lease."""
        lease = Lease(self._key(tenant, principal, "inflight"), uuid.uuid4().hex)
        allowed = self._turns_per_hour if limit is None else limit
        try:
            if not await self._store.acquire(lease.key, lease.token, lock_ttl):
                raise Busy()
            try:
                count, ttl = await self._store.hit(
                    self._key(tenant, principal, kind), WINDOW_SECONDS
                )
            except BaseException:
                await self._store.release(lease.key, lease.token)
                raise
        except ValkeyError as exc:
            raise LimiterUnavailable(str(exc)) from None
        if count > allowed:
            await self.release(lease)
            raise RateLimited(retry_after=max(1, ttl))
        return lease

    async def release(self, lease: Lease) -> None:
        try:
            await self._store.release(lease.key, lease.token)
        except ValkeyError:
            pass  # the lock expires on its own after LOCK_TTL_SECONDS
