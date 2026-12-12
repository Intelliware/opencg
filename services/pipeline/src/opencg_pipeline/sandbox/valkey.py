"""A minimal async Valkey (Redis protocol) client for the sandbox's limits.

The pipeline needs five commands (SET NX EX, INCR, EXPIRE, TTL, EVAL), so this
speaks RESP2 over one asyncio connection instead of adding a dependency.
"""

from __future__ import annotations

import asyncio
from typing import Any
from urllib.parse import unquote, urlparse


class ValkeyError(Exception):
    """A connection failure or an error reply."""


def encode(*args: Any) -> bytes:
    out = [f"*{len(args)}\r\n".encode()]
    for arg in args:
        data = arg if isinstance(arg, bytes) else str(arg).encode()
        out.append(f"${len(data)}\r\n".encode() + data + b"\r\n")
    return b"".join(out)


async def read_reply(reader: asyncio.StreamReader) -> Any:
    line = await reader.readline()
    if not line.endswith(b"\r\n"):
        raise ValkeyError("connection closed")
    kind, rest = line[:1], line[1:-2]
    if kind == b"+":
        return rest.decode()
    if kind == b"-":
        raise ValkeyError(rest.decode())
    if kind == b":":
        return int(rest)
    if kind == b"$":
        size = int(rest)
        if size < 0:
            return None
        data = await reader.readexactly(size + 2)
        return data[:-2].decode()
    if kind == b"*":
        size = int(rest)
        if size < 0:
            return None
        return [await read_reply(reader) for _ in range(size)]
    raise ValkeyError(f"unexpected reply type {kind!r}")


class Valkey:
    """One lazily opened connection, serialised by a lock; reconnects after a failure."""

    def __init__(self, url: str, *, timeout: float = 2.0) -> None:
        parsed = urlparse(url)
        self._host = parsed.hostname or "localhost"
        self._port = parsed.port or 6379
        self._password = unquote(parsed.password) if parsed.password else None
        self._username = unquote(parsed.username) if parsed.username else None
        path = (parsed.path or "/").lstrip("/")
        self._db = int(path) if path.isdigit() else 0
        self._timeout = timeout
        self._lock = asyncio.Lock()
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None

    async def _connect(self) -> None:
        self._reader, self._writer = await asyncio.open_connection(self._host, self._port)
        if self._password:
            auth = (self._username, self._password) if self._username else (self._password,)
            await self._roundtrip("AUTH", *auth)
        if self._db:
            await self._roundtrip("SELECT", self._db)

    async def _roundtrip(self, *args: Any) -> Any:
        assert self._reader is not None and self._writer is not None
        self._writer.write(encode(*args))
        await self._writer.drain()
        return await read_reply(self._reader)

    async def execute(self, *args: Any) -> Any:
        async with self._lock:
            try:
                async with asyncio.timeout(self._timeout):
                    if self._writer is None:
                        await self._connect()
                    return await self._roundtrip(*args)
            except ValkeyError as exc:
                if str(exc) == "connection closed":
                    await self._drop()
                raise
            except (OSError, TimeoutError, asyncio.IncompleteReadError) as exc:
                await self._drop()
                raise ValkeyError(f"{type(exc).__name__}: {exc}") from None

    async def _drop(self) -> None:
        writer, self._reader, self._writer = self._writer, None, None
        if writer is not None:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

    async def close(self) -> None:
        async with self._lock:
            await self._drop()
