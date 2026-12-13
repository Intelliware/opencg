"""The structured-data MCP client against a fake server (add-structured-data-routing, D7)."""

from __future__ import annotations

import asyncio
import gzip
import json
import time
from collections.abc import AsyncIterator, Callable

import httpx
import pytest
from fake_mcp import NEGOTIATED, SESSION, FakeMcp
from opencg_pipeline import structured_client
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


# --- round-2 hardening ------------------------------------------------------------------------

ANSWER = {"jsonrpc": "2.0", "id": 2, "result": {"content": [{"type": "text", "text": "42"}]}}


def _handler(
    tools_call: Callable[[], httpx.Response], *, init: dict | None = None, log: list | None = None
) -> Callable[[httpx.Request], httpx.Response]:
    """A server whose initialize answers `init` (a good one by default)."""

    def handle(request: httpx.Request) -> httpx.Response:
        message = json.loads(request.content) if request.content else {}
        if log is not None:
            log.append(message.get("method", request.method))
        if request.method == "DELETE":
            return httpx.Response(200)
        if message.get("method") == "initialize":
            reply = init or {
                "jsonrpc": "2.0",
                "id": message["id"],
                "result": {"protocolVersion": NEGOTIATED, "capabilities": {}},
            }
            return httpx.Response(200, json=reply, headers={"mcp-session-id": SESSION})
        if message.get("method") == "notifications/initialized":
            return httpx.Response(202)
        return tools_call()

    return handle


async def _mock_call(handler, *, correlation_id: str = "cid-1", timeout: float = 1.0) -> str:
    return await call_tool(
        url=URL,
        tool="ask",
        arguments={"question": "q"},
        authorization=BEARER,
        correlation_id=correlation_id,
        timeout=timeout,
        client_version="0.0.0",
        transport=httpx.MockTransport(handler),
    )


def _good() -> httpx.Response:
    return httpx.Response(200, json=ANSWER)


@pytest.mark.parametrize(
    "init",
    [
        {"jsonrpc": "2.0", "id": 1, "result": {"capabilities": {}}},  # no version
        {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "1999-01-01"}},  # unknown
        {"id": 1, "result": {"protocolVersion": NEGOTIATED}},  # not a JSON-RPC 2.0 envelope
    ],
)
async def test_a_failed_handshake_sends_no_question(init):
    log: list = []
    with pytest.raises(StructuredCallError) as err:
        await _mock_call(_handler(_good, init=init, log=log))
    assert err.value.reason == "protocol"
    assert log == ["initialize"]


async def test_an_answer_without_the_jsonrpc_member_is_protocol():
    reply = {k: v for k, v in ANSWER.items() if k != "jsonrpc"}
    with pytest.raises(StructuredCallError) as err:
        await _mock_call(_handler(lambda: httpx.Response(200, json=reply)))
    assert err.value.reason == "protocol"


async def test_compressed_answers_are_refused_before_reading():
    seen: list[str] = []
    bomb = gzip.compress(b" " * (8 << 20))  # 8 MiB of JSON whitespace, a few KiB on the wire

    def tools_call() -> httpx.Response:
        return httpx.Response(
            200,
            content=bomb,
            headers={"content-type": "application/json", "content-encoding": "gzip"},
        )

    handle = _handler(tools_call)

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("accept-encoding", ""))
        return handle(request)

    with pytest.raises(StructuredCallError) as err:
        await _mock_call(record)
    assert err.value.reason == "protocol"
    assert seen and all(value == "identity" for value in seen[:-1])  # every POST


async def test_an_unpaired_surrogate_is_protocol_not_a_crash():
    raw = b'{"jsonrpc":"2.0","id":2,"result":{"content":[{"type":"text","text":"\\ud800"}]}}'
    with pytest.raises(StructuredCallError) as err:
        await _mock_call(
            _handler(
                lambda: httpx.Response(
                    200, content=raw, headers={"content-type": "application/json"}
                )
            )
        )
    assert err.value.reason == "protocol"


@pytest.mark.parametrize("cid", ["cid-é", "cid\r\nx-injected: 1"])
async def test_an_unsendable_correlation_id_sends_nothing(cid):
    log: list = []
    with pytest.raises(StructuredCallError) as err:
        await _mock_call(_handler(_good, log=log), correlation_id=cid)
    assert err.value.reason == "protocol"
    assert log == []


def _sse(body: str) -> Callable[[], httpx.Response]:
    return lambda: httpx.Response(
        200, content=body.encode(), headers={"content-type": "text/event-stream"}
    )


@pytest.mark.parametrize("end", ["\r", "\r\n", "\n"])
async def test_event_stream_line_endings(end):
    note = json.dumps({"jsonrpc": "2.0", "method": "notifications/progress"})
    body = f"id: 1{end}data: {note}{end}{end}data: {json.dumps(ANSWER)}{end}{end}"
    assert await _mock_call(_handler(_sse(body))) == "42"


async def test_an_event_cut_off_by_the_end_of_the_stream_is_dropped():
    body = f"data: {json.dumps(ANSWER)}\n"  # no blank line: the event never completed
    with pytest.raises(StructuredCallError) as err:
        await _mock_call(_handler(_sse(body)))
    assert err.value.reason == "protocol"


class _OpenStream(httpx.AsyncByteStream):
    """Sends `chunks`, then stays open, as a server holding the stream for more events."""

    def __init__(self, chunks: list[bytes]) -> None:
        self.chunks = chunks

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for chunk in self.chunks:
            yield chunk
        await asyncio.Event().wait()


async def test_answer_returns_while_the_stream_stays_open():
    # A CRLF split across chunks, and the response arriving before the stream ends.
    event = f"data: {json.dumps(ANSWER)}\r".encode()
    stream = _OpenStream([event, b"\n\r", b"\n"])
    tools_call = lambda: httpx.Response(  # noqa: E731
        200, stream=stream, headers={"content-type": "text/event-stream"}
    )
    started = time.perf_counter()
    assert await _mock_call(_handler(tools_call), timeout=5.0) == "42"
    assert time.perf_counter() - started < 2.0


async def test_environment_proxies_are_ignored(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:9")
    mounts: list[dict] = []
    real = httpx.AsyncClient

    class Spy(real):
        def __init__(self, **kwargs) -> None:
            super().__init__(**kwargs)
            mounts.append(dict(self._mounts))

    assert real()._mounts, "the environment proxy should mount on a default client"
    monkeypatch.setattr(structured_client.httpx, "AsyncClient", Spy)
    with pytest.raises(StructuredCallError):
        await call_tool(
            url="https://127.0.0.1:1/mcp",
            tool="ask",
            arguments={"question": "q"},
            authorization=BEARER,
            correlation_id="cid-1",
            timeout=1.0,
            client_version="0.0.0",
        )
    assert mounts == [{}]


async def test_an_unsendable_session_id_sends_nothing_more():
    log: list = []
    handle = _handler(_good, log=log)

    def bad_session(request: httpx.Request) -> httpx.Response:
        response = handle(request)
        if log == ["initialize"]:
            response.headers["mcp-session-id"] = "sess ion"  # a space is not visible ASCII
        return response

    with pytest.raises(StructuredCallError) as err:
        await _mock_call(bad_session)
    assert err.value.reason == "protocol"
    assert log == ["initialize"]


@pytest.mark.parametrize("texts", [[""], ["  ", "\n"]])
async def test_blank_text_is_protocol(texts):
    reply = {
        "jsonrpc": "2.0",
        "id": 2,
        "result": {"content": [{"type": "text", "text": t} for t in texts]},
    }
    with pytest.raises(StructuredCallError) as err:
        await _mock_call(_handler(lambda: httpx.Response(200, json=reply)))
    assert err.value.reason == "protocol"


async def test_sse_ignores_non_utf8_charset_and_rejects_invalid_utf8_bytes():
    # A server sending charset=utf-16 with invalid UTF-8 bytes must yield protocol, not 500.
    bad_bytes = b"\xff\xfe" + f"data: {json.dumps(ANSWER)}\n\n".encode("utf-16-le")

    def reply():
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream; charset=utf-16"},
            content=bad_bytes,
        )

    with pytest.raises(StructuredCallError) as err:
        await _mock_call(_handler(reply))
    assert err.value.reason == "protocol"


async def test_sse_strips_a_leading_utf8_bom():
    payload = b"\xef\xbb\xbf" + f"data: {json.dumps(ANSWER)}\n\n".encode()

    def reply():
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream; charset=utf-16"},
            content=payload,
        )

    got = await _mock_call(_handler(reply))
    assert got == "42"
