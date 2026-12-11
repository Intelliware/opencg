"""Sandbox limits and the minimal Valkey client (add-answer-sandbox D8)."""

from __future__ import annotations

import asyncio

import pytest
from opencg_pipeline.sandbox.limits import (
    Busy,
    LimiterUnavailable,
    MemoryLimitStore,
    RateLimited,
    SandboxLimiter,
    ValkeyLimitStore,
)
from opencg_pipeline.sandbox.valkey import Valkey, ValkeyError, encode, read_reply


@pytest.mark.asyncio
async def test_one_question_in_flight_per_principal():
    limiter = SandboxLimiter(MemoryLimitStore(), turns_per_hour=30)
    lease = await limiter.admit("default", "bob")
    with pytest.raises(Busy):
        await limiter.admit("default", "bob")
    other = await limiter.admit("default", "alice")
    await limiter.release(lease)
    await limiter.release(other)
    await limiter.release(await limiter.admit("default", "bob"))


@pytest.mark.asyncio
async def test_hourly_limit_returns_retry_after_and_frees_the_lock():
    limiter = SandboxLimiter(MemoryLimitStore(), turns_per_hour=2)
    for _ in range(2):
        await limiter.release(await limiter.admit("default", "bob"))
    with pytest.raises(RateLimited) as exc:
        await limiter.admit("default", "bob")
    assert 1 <= exc.value.retry_after <= 3600
    with pytest.raises(RateLimited):  # not Busy: the refused turn released its lock
        await limiter.admit("default", "bob")


class _FakeServer:
    """Speaks just enough RESP for ValkeyLimitStore."""

    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.ttl: dict[str, int] = {}
        self.commands: list[list[str]] = []

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        while True:
            try:
                cmd = await read_reply(reader)
            except (ValkeyError, asyncio.IncompleteReadError):
                break
            self.commands.append(cmd)
            writer.write(self.reply(cmd))
            await writer.drain()
        writer.close()

    def reply(self, cmd: list[str]) -> bytes:
        name, args = cmd[0].upper(), cmd[1:]
        if name == "SET":
            key, value = args[0], args[1]
            if "NX" in args and key in self.data:
                return b"$-1\r\n"
            self.data[key] = value
            return b"+OK\r\n"
        if name == "INCR":
            value = int(self.data.get(args[0], "0")) + 1
            self.data[args[0]] = str(value)
            return f":{value}\r\n".encode()
        if name == "EXPIRE":
            self.ttl[args[0]] = int(args[1])
            return b":1\r\n"
        if name == "TTL":
            return f":{self.ttl.get(args[0], -1)}\r\n".encode()
        if name == "EVAL":
            key, token = args[2], args[3]
            if self.data.get(key) == token:
                del self.data[key]
                return b":1\r\n"
            return b":0\r\n"
        return b"-ERR unknown command\r\n"


@pytest.mark.asyncio
async def test_valkey_store_against_a_resp_server():
    fake = _FakeServer()
    server = await asyncio.start_server(fake.handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    store = ValkeyLimitStore(Valkey(f"redis://127.0.0.1:{port}/0"))
    try:
        limiter = SandboxLimiter(store, turns_per_hour=1)
        lease = await limiter.admit("t", "bob")
        with pytest.raises(Busy):
            await limiter.admit("t", "bob")
        await limiter.release(lease)
        with pytest.raises(RateLimited) as exc:
            await limiter.admit("t", "bob")
        assert exc.value.retry_after == 3600
        assert ["EXPIRE", "opencg:sandbox:t:bob:turns", "3600"] in fake.commands
        with pytest.raises(ValkeyError, match="unknown command"):
            await store._client.execute("PING")
    finally:
        await store.close()
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_unreachable_valkey_fails_closed():
    limiter = SandboxLimiter(
        ValkeyLimitStore(Valkey("redis://127.0.0.1:1/0", timeout=0.5)), turns_per_hour=5
    )
    with pytest.raises(LimiterUnavailable):
        await limiter.admit("t", "bob")


def test_encode():
    assert encode("SET", "k", 5) == b"*3\r\n$3\r\nSET\r\n$1\r\nk\r\n$1\r\n5\r\n"
