"""The structured-data MCP client against a fake server (add-structured-data-routing, D7)."""

from __future__ import annotations

import httpx
import pytest
from fake_mcp import NEGOTIATED, SESSION, FakeMcp
from opencg_pipeline.structured_client import PROTOCOL_VERSION, StructuredCallError, call_tool

pytestmark = pytest.mark.asyncio

URL = "https://warehouse.example/mcp"
BEARER = "Bearer caller-token"


async def _call(fake: FakeMcp, *, timeout: float = 5.0) -> str:
    return await call_tool(
        url=URL,
        tool="ask",
        arguments={"question": "How many accounts opened in Q3?"},
        authorization=BEARER,
        correlation_id="cid-1",
        timeout=timeout,
        client_version="0.0.0",
        transport=httpx.ASGITransport(app=fake),
    )


async def _reason(fake: FakeMcp, **kwargs) -> str:
    with pytest.raises(StructuredCallError) as err:
        await _call(fake, **kwargs)
    return err.value.reason


async def test_json_answer_and_the_request_sequence():
    fake = FakeMcp()
    assert await _call(fake) == fake.answer
    assert fake.methods() == ["initialize", "notifications/initialized", "tools/call", "DELETE"]
    init, _, call, _ = (r.body for r in fake.requests)
    assert init["params"]["protocolVersion"] == PROTOCOL_VERSION
    assert init["params"]["clientInfo"] == {"name": "opencg-pipeline", "version": "0.0.0"}
    assert init["params"]["capabilities"] == {}
    assert call == {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": "ask", "arguments": {"question": "How many accounts opened in Q3?"}},
    }


async def test_every_request_carries_the_caller_and_the_correlation_id():
    fake = FakeMcp()
    await _call(fake)
    for r in fake.requests:
        assert r.headers["authorization"] == BEARER
        assert r.headers["x-correlation-id"] == "cid-1"
        assert r.url == URL


async def test_session_and_protocol_headers_after_initialize():
    fake = FakeMcp()
    await _call(fake)
    first, *rest = fake.requests
    assert "mcp-session-id" not in first.headers
    for r in rest:
        assert r.headers["mcp-session-id"] == SESSION
        assert r.headers["mcp-protocol-version"] == NEGOTIATED
    for r in fake.requests:
        if r.method == "POST":
            assert r.headers["accept"] == "application/json, text/event-stream"


async def test_event_stream_answer_skips_notifications_and_sse_ids():
    fake = FakeMcp(stream=True)
    assert await _call(fake) == fake.answer


async def test_server_without_sessions_gets_no_delete():
    fake = FakeMcp(session_id=None)
    assert await _call(fake) == fake.answer
    assert "DELETE" not in fake.methods()


async def test_redirect_is_never_followed():
    fake = FakeMcp(status={"initialize": 307})
    assert await _reason(fake) == "http_307"
    assert [r.url for r in fake.requests] == [URL]


@pytest.mark.parametrize(
    ("fake", "reason"),
    [
        (FakeMcp(rpc_error=True), "rpc_error"),
        (FakeMcp(tool_error=True), "tool_error"),
        (FakeMcp(no_text=True), "protocol"),
        (FakeMcp(oversize=True), "protocol"),
        (FakeMcp(status={"tools/call": 500}), "http_500"),
        (FakeMcp(status={"notifications/initialized": 404}), "http_404"),
    ],
)
async def test_failures_have_a_reason(fake, reason):
    assert await _reason(fake) == reason


async def test_the_session_is_closed_after_a_failure():
    fake = FakeMcp(tool_error=True)
    await _reason(fake)
    assert fake.methods()[-1] == "DELETE"


async def test_slow_steps_add_up_to_the_cap():
    # Each step is under the cap; the three together are not.
    fake = FakeMcp(delay_seconds=0.12)
    assert await _reason(fake, timeout=0.3) == "timeout"


async def test_unreachable_server_is_transport():
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(StructuredCallError) as err:
        await call_tool(
            url=URL,
            tool="ask",
            arguments={"question": "q"},
            authorization=BEARER,
            correlation_id="cid-1",
            timeout=1.0,
            client_version="0.0.0",
            transport=httpx.MockTransport(refuse),
        )
    assert err.value.reason == "transport"
    assert "caller-token" not in str(err.value)


async def test_unexpected_content_type_is_protocol():
    def html(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html></html>", headers={"content-type": "text/html"})

    with pytest.raises(StructuredCallError) as err:
        await call_tool(
            url=URL,
            tool="ask",
            arguments={"question": "q"},
            authorization=BEARER,
            correlation_id="cid-1",
            timeout=1.0,
            client_version="0.0.0",
            transport=httpx.MockTransport(html),
        )
    assert err.value.reason == "protocol"
