"""A fake structured-data MCP server for the routing tests (add-structured-data-routing).

An ASGI app that speaks the Streamable HTTP subset openCG's client uses: `initialize`,
`notifications/initialized`, `tools/call` and the closing `DELETE`. Like the SDK servers,
it rejects follow-up requests that lack the session or protocol-version headers. Drive it
through `httpx.ASGITransport(app=fake)`; nothing listens on a port.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse

SESSION = "sess-123"
NEGOTIATED = "2025-06-18"


@dataclass
class Recorded:
    method: str
    url: str
    headers: dict[str, str]
    body: Any


@dataclass
class FakeMcp:
    answer: str = "There were 1,204 accounts opened in Q3."
    session_id: str | None = SESSION
    stream: bool = False
    rpc_error: bool = False
    tool_error: bool = False
    no_text: bool = False
    more_text: list[str] = field(default_factory=list)  # extra text items after `answer`
    oversize: bool = False
    delay_seconds: float = 0.0  # before answering each POST
    status: dict[str, int] = field(default_factory=dict)  # method -> HTTP status
    requests: list[Recorded] = field(default_factory=list)
    # Called as each request arrives; its results land in `observed`, in request order.
    observe: Callable[[], Any] | None = None
    observed: list[Any] = field(default_factory=list)

    def methods(self) -> list[str]:
        return [
            r.body.get("method") if isinstance(r.body, dict) else r.method for r in self.requests
        ]

    async def __call__(self, scope, receive, send) -> None:
        request = Request(scope, receive)
        raw = await request.body()
        body = json.loads(raw) if raw else None
        if self.observe is not None:
            self.observed.append(self.observe())
        self.requests.append(
            Recorded(request.method, str(request.url), dict(request.headers), body)
        )
        response = await self._respond(request, body)
        await response(scope, receive, send)

    async def _respond(self, request: Request, body: Any) -> Response:
        if request.method == "DELETE":
            return Response(status_code=200 if self._has_session(request) else 400)
        if self.delay_seconds:
            await asyncio.sleep(self.delay_seconds)
        method = body.get("method") if isinstance(body, dict) else None
        if method in self.status:
            code = self.status[method]
            headers = {"location": "https://elsewhere.example/mcp"} if 300 <= code < 400 else {}
            return JSONResponse(
                {"jsonrpc": "2.0", "id": body.get("id"), "result": {}}, code, headers
            )
        if "application/json" not in request.headers.get("accept", "") or (
            "text/event-stream" not in request.headers.get("accept", "")
        ):
            return Response(status_code=406)
        if method == "initialize":
            params = body.get("params", {})
            if "capabilities" not in params or "version" not in params.get("clientInfo", {}):
                return self._error(body, -32602, "invalid initialize params")
            headers = {"mcp-session-id": self.session_id} if self.session_id else {}
            result = {
                "protocolVersion": NEGOTIATED,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "fake-structured", "version": "0.0.1"},
            }
            return JSONResponse(
                {"jsonrpc": "2.0", "id": body["id"], "result": result}, 200, headers
            )
        if not self._has_session(request):
            return Response(status_code=400)
        if method == "notifications/initialized":
            return Response(status_code=202)
        if method == "tools/call":
            return self._tool_result(body)
        return self._error(body, -32601, "method not found")

    def _has_session(self, request: Request) -> bool:
        headers = request.headers
        session_ok = self.session_id is None or headers.get("mcp-session-id") == self.session_id
        return session_ok and headers.get("mcp-protocol-version") == NEGOTIATED

    def _error(self, body: Any, code: int, message: str) -> Response:
        payload = {
            "jsonrpc": "2.0",
            "id": body.get("id"),
            "error": {"code": code, "message": message},
        }
        return JSONResponse(payload)

    def _tool_result(self, body: dict) -> Response:
        if self.rpc_error:
            return self._error(body, -32000, "query failed")
        text = "x" * (1 << 20) if self.oversize else self.answer
        content: list[dict[str, Any]] = (
            [{"type": "image", "data": "", "mimeType": "image/png"}]
            if self.no_text
            else [{"type": "text", "text": t} for t in [text, *self.more_text]]
        )
        result: dict[str, Any] = {"content": content, "isError": self.tool_error}
        message = {"jsonrpc": "2.0", "id": body["id"], "result": result}
        if not self.stream:
            return JSONResponse(message)

        async def events():
            # A notification first, with an SSE id: line, as SDK servers send.
            note = {"jsonrpc": "2.0", "method": "notifications/progress", "params": {}}
            yield f"id: ev-1\nevent: message\ndata: {json.dumps(note)}\n\n"
            yield f"id: ev-2\nevent: message\ndata: {json.dumps(message)}\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")
