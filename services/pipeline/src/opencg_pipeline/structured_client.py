"""Call one tool on the structured-data MCP server over Streamable HTTP.

Initialize, `notifications/initialized`, one `tools/call`, then close the session
(add-structured-data-routing, design D7). Every request carries the caller's own
`Authorization` value; redirects are never followed, so it can't reach another host, and
environment proxies are ignored, so it can't reach a third party on the way.
"""

from __future__ import annotations

import asyncio
import codecs
import contextlib
import json
import re
from typing import Any

import httpx

__all__ = [
    "MAX_BODY_BYTES",
    "PROTOCOL_VERSION",
    "SUPPORTED_VERSIONS",
    "StructuredCallError",
    "call_tool",
]

PROTOCOL_VERSION = "2025-06-18"
# Versions whose initialize, tools/call and Streamable HTTP shapes this client handles.
SUPPORTED_VERSIONS = frozenset({"2025-03-26", "2025-06-18", "2025-11-25"})
MAX_BODY_BYTES = 1 << 20
CLOSE_TIMEOUT_SECONDS = 2.0
_ACCEPT = "application/json, text/event-stream"
_HEADER_VALUE = re.compile(r"[\x20-\x7e]*")
_SESSION_ID = re.compile(r"[\x21-\x7e]+")  # visible ASCII, as the MCP transport requires
_LINE_END = re.compile(r"\r\n|\r|\n")


class StructuredCallError(Exception):
    """A failed call. `reason` is one of http_<status>, rpc_error, tool_error, timeout,
    protocol or transport, and never holds the question, the token or the response."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


async def call_tool(
    *,
    url: str,
    tool: str,
    arguments: dict[str, Any],
    authorization: str,
    correlation_id: str,
    timeout: float,
    client_version: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> str:
    """The text of `tool`'s result, its text items joined by blank lines."""
    if not _HEADER_VALUE.fullmatch(correlation_id):
        # httpx would raise on it outside the handled errors; send nothing instead.
        raise StructuredCallError("protocol")
    # An explicit transport keeps httpx from mounting HTTP(S)_PROXY from the environment;
    # the transport still honours SSL_CERT_FILE and SSL_CERT_DIR for a private CA.
    async with httpx.AsyncClient(
        transport=transport or httpx.AsyncHTTPTransport(),
        timeout=timeout,
        follow_redirects=False,
    ) as client:
        session = _Session(client, url, authorization, correlation_id)
        try:
            async with asyncio.timeout(timeout):
                await session.initialize(client_version)
                await session.notify_initialized()
                result = await session.call(tool, arguments)
        except (TimeoutError, httpx.TimeoutException):
            raise StructuredCallError("timeout") from None
        except (httpx.HTTPError, httpx.InvalidURL):
            raise StructuredCallError("transport") from None
        finally:
            await session.close()
    return _text(result)


class _Session:
    def __init__(
        self, client: httpx.AsyncClient, url: str, authorization: str, correlation_id: str
    ) -> None:
        self.client = client
        self.url = url
        self.base = {"Authorization": authorization, "x-correlation-id": correlation_id}
        self.session_id: str | None = None
        self.version: str | None = None

    def _headers(self) -> dict[str, str]:
        headers = dict(self.base)
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        if self.version:
            headers["MCP-Protocol-Version"] = self.version
        return headers

    async def initialize(self, client_version: str) -> None:
        params = {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "opencg-pipeline", "version": client_version},
        }
        result, headers = await self._request(1, "initialize", params)
        session_id = headers.get("mcp-session-id") or None
        if session_id is not None and not _SESSION_ID.fullmatch(session_id):
            # It couldn't be sent back as a header; nothing more is sent, not even DELETE.
            raise StructuredCallError("protocol")
        version = result.get("protocolVersion")
        if version not in SUPPORTED_VERSIONS:
            # A missing or unknown version is a failed handshake: send nothing further.
            raise StructuredCallError("protocol")
        self.session_id = session_id
        self.version = version

    async def notify_initialized(self) -> None:
        message = {"jsonrpc": "2.0", "method": "notifications/initialized"}
        async with self.client.stream(
            "POST", self.url, json=message, headers=self._post_headers()
        ) as resp:
            if resp.status_code not in (200, 202):
                raise StructuredCallError(f"http_{resp.status_code}")

    async def call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        result, _ = await self._request(2, "tools/call", {"name": tool, "arguments": arguments})
        return result

    async def close(self) -> None:
        if not self.session_id:
            return
        with contextlib.suppress(httpx.HTTPError, TimeoutError):
            async with (
                asyncio.timeout(CLOSE_TIMEOUT_SECONDS),
                self.client.stream("DELETE", self.url, headers=self._headers()),
            ):
                pass

    def _post_headers(self) -> dict[str, str]:
        return {
            **self._headers(),
            "Content-Type": "application/json",
            "Accept": _ACCEPT,
            # The size cap counts bytes as read; a compressed body could expand far past it.
            "Accept-Encoding": "identity",
        }

    async def _request(
        self, request_id: int, method: str, params: dict[str, Any]
    ) -> tuple[dict[str, Any], httpx.Headers]:
        message = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        async with self.client.stream(
            "POST", self.url, json=message, headers=self._post_headers()
        ) as resp:
            if resp.status_code != 200:
                raise StructuredCallError(f"http_{resp.status_code}")
            if resp.headers.get("content-encoding", "identity").strip().lower() != "identity":
                raise StructuredCallError("protocol")
            kind = resp.headers.get("content-type", "").split(";")[0].strip().lower()
            if kind == "application/json":
                try:
                    reply = _matching(json.loads(await _read_capped(resp)), request_id)
                except ValueError:
                    raise StructuredCallError("protocol") from None
            elif kind == "text/event-stream":
                reply = await _read_events(resp, request_id)
            else:
                raise StructuredCallError("protocol")
            headers = resp.headers
        if reply is None:
            raise StructuredCallError("protocol")
        if "error" in reply:
            raise StructuredCallError("rpc_error")
        result = reply.get("result")
        if not isinstance(result, dict):
            raise StructuredCallError("protocol")
        return result, headers


async def _read_capped(resp: httpx.Response) -> bytes:
    body = bytearray()
    async for chunk in resp.aiter_bytes():
        body.extend(chunk)
        if len(body) > MAX_BODY_BYTES:
            raise StructuredCallError("protocol")
    return bytes(body)


def _matching(message: Any, request_id: int) -> dict[str, Any] | None:
    """`message` when it is the JSON-RPC response to `request_id`, else None."""
    if (
        isinstance(message, dict)
        and message.get("jsonrpc") == "2.0"
        and type(message.get("id")) is int  # JSON true would otherwise equal 1
        and message["id"] == request_id
        and ("result" in message or "error" in message)
    ):
        return message
    return None


async def _read_events(resp: httpx.Response, request_id: int) -> dict[str, Any] | None:
    """Read SSE events until the response to `request_id`. The SSE `id:` line is a
    resumability marker, not the JSON-RPC ID; requests and notifications are skipped.
    Lines end in CRLF, LF or CR; an event cut off by the end of the stream is dropped."""
    decoder = codecs.getincrementaldecoder("utf-8")(errors="strict")
    pending = ""
    data: list[str] = []
    read = 0
    first_chunk = True
    try:
        async for raw in resp.aiter_bytes():
            read += len(raw)
            if read > MAX_BODY_BYTES:
                raise StructuredCallError("protocol")
            chunk = decoder.decode(raw, final=False)
            if first_chunk and chunk:
                chunk = chunk.removeprefix("\ufeff")
                first_chunk = False
            if not chunk:
                continue
            pending += chunk
            *lines, pending = _LINE_END.split(pending)
            if lines and pending == "" and chunk.endswith("\r"):
                # A CR at the end of a chunk may be the first half of a CRLF: wait for more.
                pending = lines.pop() + "\r"
            found = _feed(lines, data, request_id)
            if found is not None:
                return found
        tail = decoder.decode(b"", final=True)
    except UnicodeDecodeError:
        raise StructuredCallError("protocol") from None
    if tail:
        pending += tail
    # The stream ended: a trailing CR completes its line; any unfinished event is dropped.
    return _feed([pending[:-1]], data, request_id) if pending.endswith("\r") else None


def _feed(lines: list[str], data: list[str], request_id: int) -> dict[str, Any] | None:
    """Take complete lines into `data`; at each blank line, the event's matching response."""
    for line in lines:
        if line:
            if line.startswith("data:"):
                data.append(line[5:].removeprefix(" "))
            continue
        found = _event(data, request_id)
        data.clear()
        if found is not None:
            return found
    return None


def _event(data: list[str], request_id: int) -> dict[str, Any] | None:
    if not data:
        return None
    try:
        return _matching(json.loads("\n".join(data)), request_id)
    except ValueError:
        return None


def _text(result: dict[str, Any]) -> str:
    if result.get("isError"):
        raise StructuredCallError("tool_error")
    content = result.get("content")
    items = content if isinstance(content, list) else []
    texts = [
        item["text"]
        for item in items
        if isinstance(item, dict)
        and item.get("type") == "text"
        and isinstance(item.get("text"), str)
    ]
    if not any(t.strip() for t in texts):
        # Nothing to read: the note would tell the model to answer from an empty result.
        raise StructuredCallError("protocol")
    text = "\n\n".join(texts)
    try:
        text.encode()  # JSON can carry an unpaired surrogate, which no UTF-8 reader accepts
    except UnicodeEncodeError:
        raise StructuredCallError("protocol") from None
    return text
