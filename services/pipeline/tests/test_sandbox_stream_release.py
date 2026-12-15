"""The in-flight lock is freed when a sandbox stream's client goes away mid-stream."""

from __future__ import annotations

import asyncio

import pytest
from opencg_pipeline.sandbox.routes import _event_stream


class _Limiter:
    def __init__(self) -> None:
        self.released: list[object] = []

    async def release(self, lease: object) -> None:
        self.released.append(lease)


@pytest.mark.asyncio
async def test_background_closes_the_stream_and_releases_the_lease():
    closed = asyncio.Event()

    async def events():
        try:
            yield "event: start\ndata: {}\n\n"
            await asyncio.sleep(3600)
            yield "never"
        finally:
            closed.set()

    gen = events()
    limiter = _Limiter()
    response = _event_stream(gen, limiter, "lease-1")
    # The client read one event, then left: the response stops without closing `gen`.
    assert await gen.__anext__() == "event: start\ndata: {}\n\n"

    await response.background()

    assert closed.is_set()
    assert limiter.released == ["lease-1"]


@pytest.mark.asyncio
async def test_background_releases_after_a_finished_stream():
    async def events():
        yield "event: answer\ndata: {}\n\n"

    gen = events()
    limiter = _Limiter()
    response = _event_stream(gen, limiter, "lease-2")
    assert [e async for e in gen] == ["event: answer\ndata: {}\n\n"]

    await response.background()

    assert limiter.released == ["lease-2"]
