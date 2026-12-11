"""The structured-data MCP client against a fake server (add-structured-data-routing, D7)."""

from __future__ import annotations

import json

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


async def test_text_items_are_joined_with_blank_lines():
    fake = FakeMcp(answer="Q3: 1,204", more_text=["Q2: 1,150"])
    assert await _call(fake) == "Q3: 1,204\n\nQ2: 1,150"


async def test_oversized_event_stream_is_protocol():
    assert await _reason(FakeMcp(stream=True, oversize=True)) == "protocol"


def _initialize_reply(body: bytes) -> httpx.Response | None:
    """A good initialize answer; None for any other request."""
    message = json.loads(body) if body else {}
    if message.get("method") != "initialize":
        return None
    result = {"protocolVersion": "2025-06-18", "capabilities": {}, "serverInfo": {"name": "m"}}
    return httpx.Response(200, json={"jsonrpc": "2.0", "id": message["id"], "result": result})


@pytest.mark.parametrize(
    "tools_call",
    [
        # Unexpected content type.
        httpx.Response(200, text="<html></html>", headers={"content-type": "text/html"}),
        # Malformed JSON.
        httpx.Response(200, text="{not json", headers={"content-type": "application/json"}),
        # A stream that closes without the response.
        httpx.Response(
            200,
            text='data: {"jsonrpc": "2.0", "method": "notifications/progress"}\n\n',
            headers={"content-type": "text/event-stream"},
        ),
        # A string id "2" is not the request's integer id 2.
        httpx.Response(200, json={"jsonrpc": "2.0", "id": "2", "result": {"content": []}}),
    ],
)
async def test_malformed_answers_are_protocol(tools_call):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            return httpx.Response(200)
        return _initialize_reply(request.content) or (
            httpx.Response(202) if b"notifications/initialized" in request.content else tools_call
        )

    with pytest.raises(StructuredCallError) as err:
        await call_tool(
            url=URL,
            tool="ask",
            arguments={"question": "q"},
            authorization=BEARER,
            correlation_id="cid-1",
            timeout=1.0,
            client_version="0.0.0",
            transport=httpx.MockTransport(handler),
        )
    assert err.value.reason == "protocol"


async def test_a_boolean_id_does_not_match_request_one():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": True, "result": {}})

    with pytest.raises(StructuredCallError) as err:
        await call_tool(
            url=URL,
            tool="ask",
            arguments={"question": "q"},
            authorization=BEARER,
            correlation_id="cid-1",
            timeout=1.0,
            client_version="0.0.0",
            transport=httpx.MockTransport(handler),
        )
    assert err.value.reason == "protocol"


async def test_invalid_url_is_transport_not_a_crash():
    with pytest.raises(StructuredCallError) as err:
        await call_tool(
            url="https://warehouse.example:99999/mcp",
            tool="ask",
            arguments={"question": "q"},
            authorization=BEARER,
            correlation_id="cid-1",
            timeout=1.0,
            client_version="0.0.0",
        )
    assert err.value.reason == "transport"
