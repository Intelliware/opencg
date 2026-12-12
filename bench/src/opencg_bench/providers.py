"""Answering-model clients behind one small interface (design D4).

- Claude Opus 5.5 through the Anthropic SDK's non-beta `messages.create`, with
  adaptive thinking, an explicit effort and no sampling parameters. No refusal
  fallbacks are configured: no `fallbacks` parameter, no `server-side-fallback-*`
  beta, no fallback middleware. A refusal is returned as `stop_reason="refusal"`
  and the agent records the conversation as missing; no other model is called.
- gemma4:31b through Ollama Cloud's `/api/chat`, with `num_ctx` set on every request.

`build_*_request` are pure, so tests can assert exactly what would be sent.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from opencg_bench.prices import Usage

ANSWER_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "abstain": {
            "type": "boolean",
            "description": "True if you do not know the answer or cannot find it.",
        },
        "citations": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Document IDs (or source URIs) of the documents you used, not titles.",
        },
    },
    "required": ["answer", "abstain", "citations"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict
    strict: bool = False


SUBMIT_ANSWER = ToolSpec(
    "submit_answer",
    (
        "Give your final answer. Call this once, when you are done. It only records your "
        "answer: it is not a source of documents or information. If you were given no "
        "documents or search tools, answer from your own knowledge, or set `abstain` to true."
    ),
    ANSWER_SCHEMA,
    strict=True,
)


@dataclass
class ToolCall:
    id: str
    name: str
    input: dict


@dataclass
class ModelTurn:
    text: str
    tool_calls: list[ToolCall]
    stop_reason: str  # "end_turn", "tool_use", "refusal", "max_tokens"
    usage: Usage
    model_id: str
    assistant_message: Any
    digest: str | None = None


class ModelError(RuntimeError):
    """A failed model call, with its missing reason (D10)."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason


class ModelClient(Protocol):
    provider: str
    model: str

    async def turn(
        self,
        system_blocks: list[str],
        messages: list,
        tools: list[ToolSpec],
        structured: bool,
    ) -> ModelTurn: ...

    def user_message(self, text: str) -> Any: ...

    def tool_results(self, results: list[tuple[ToolCall, str, bool]]) -> list: ...

    def settings(self) -> dict: ...


# --- Anthropic ------------------------------------------------------------------------


def build_anthropic_request(
    *,
    model: str,
    effort: str,
    max_tokens: int,
    system_blocks: list[str],
    messages: list,
    tools: list[ToolSpec],
    structured: bool,
) -> dict:
    """Keyword arguments for the non-beta `client.messages.create` (D4)."""
    output_config: dict = {"effort": effort}
    if structured:
        output_config["format"] = {"type": "json_schema", "schema": ANSWER_SCHEMA}
    req: dict = {
        "model": model,
        "max_tokens": max_tokens,
        # One-hour breakpoints on the shared instruction and on A1's documents (D9).
        "system": [
            {"type": "text", "text": text, "cache_control": {"type": "ephemeral", "ttl": "1h"}}
            for text in system_blocks
        ],
        "messages": messages,
        "thinking": {"type": "adaptive"},
        "output_config": output_config,
    }
    if tools:
        req["tools"] = [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": t.input_schema,
                **({"strict": True} if t.strict else {}),
            }
            for t in tools
        ]
    return req


def _anthropic_reason(exc: Exception) -> str:
    names = {cls.__name__ for cls in type(exc).__mro__}
    if "RateLimitError" in names:
        return "rate_limit"
    if "APITimeoutError" in names:
        return "timeout"
    if "APIConnectionError" in names:
        return "connection_error"
    status = getattr(exc, "status_code", None)
    if isinstance(status, int) and status >= 500:
        return "server_error"
    return "api_error"


class AnthropicClient:
    provider = "anthropic"

    def __init__(self, sdk_client: Any, model: str, effort: str, max_tokens: int) -> None:
        self._sdk = sdk_client  # anthropic.AsyncAnthropic(); the SDK retries 429/5xx itself
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens

    def settings(self) -> dict:
        return {
            "provider": self.provider,
            "model": self.model,
            "effort": self.effort,
            "thinking": "adaptive",
            "max_tokens": self.max_tokens,
            "sampling": "none (rejected by the API)",
            "refusal_fallbacks": "none",
        }

    def user_message(self, text: str) -> dict:
        return {"role": "user", "content": text}

    def tool_results(self, results: list[tuple[ToolCall, str, bool]]) -> list:
        return [
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": call.id,
                        "content": text,
                        **({"is_error": True} if is_error else {}),
                    }
                    for call, text, is_error in results
                ],
            }
        ]

    async def turn(
        self, system_blocks: list[str], messages: list, tools: list[ToolSpec], structured: bool
    ) -> ModelTurn:
        req = build_anthropic_request(
            model=self.model,
            effort=self.effort,
            max_tokens=self.max_tokens,
            system_blocks=system_blocks,
            messages=messages,
            tools=tools,
            structured=structured,
        )
        try:
            resp = await self._sdk.messages.create(**req)
        except Exception as exc:  # mapped to a missing reason; never retried as a fallback
            raise ModelError(_anthropic_reason(exc), type(exc).__name__) from exc
        return parse_anthropic_response(resp)


def parse_anthropic_response(resp: Any) -> ModelTurn:
    texts, calls = [], []
    for block in resp.content:
        btype = getattr(block, "type", None)
        if btype == "text":
            texts.append(block.text)
        elif btype == "tool_use":
            calls.append(ToolCall(block.id, block.name, dict(block.input or {})))
    u = resp.usage
    cache_creation = getattr(u, "cache_creation", None)
    write_5m = int(getattr(cache_creation, "ephemeral_5m_input_tokens", 0) or 0)
    write_1h = int(getattr(cache_creation, "ephemeral_1h_input_tokens", 0) or 0)
    if not cache_creation:
        # no per-TTL breakdown: every request asks for one-hour breakpoints, so bill them so
        write_1h = int(getattr(u, "cache_creation_input_tokens", 0) or 0)
    usage = Usage(
        input=int(u.input_tokens or 0),
        cache_read=int(getattr(u, "cache_read_input_tokens", 0) or 0),
        cache_write_5m=write_5m,
        cache_write_1h=write_1h,
        output=int(u.output_tokens or 0),
    )
    return ModelTurn(
        text="".join(texts),
        tool_calls=calls,
        stop_reason=str(resp.stop_reason or ""),
        usage=usage,
        model_id=str(resp.model),
        assistant_message={"role": "assistant", "content": resp.content},
    )


# --- Ollama Cloud ---------------------------------------------------------------------


def build_ollama_request(
    *,
    model: str,
    num_ctx: int | None,
    system_blocks: list[str],
    messages: list,
    tools: list[ToolSpec],
    structured: bool,
) -> dict:
    req: dict = {
        "model": model,
        "messages": [{"role": "system", "content": t} for t in system_blocks] + list(messages),
        "stream": False,
    }
    if num_ctx:
        req["options"] = {"num_ctx": int(num_ctx)}
    if tools:
        req["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.input_schema,
                },
            }
            for t in tools
        ]
    if structured:
        req["format"] = ANSWER_SCHEMA
    return req


class OllamaClient:
    provider = "ollama-cloud"

    def __init__(
        self,
        http: httpx.AsyncClient,
        base_url: str,
        api_key: str | None,
        model: str,
        num_ctx: int | None,
        retries: int = 2,
        backoff_seconds: float = 2.0,
        digest: str | None = None,
    ) -> None:
        self._http = http
        self._base = base_url.rstrip("/")
        self._key = api_key
        self.model = model
        self.num_ctx = num_ctx
        self._retries = retries
        self._backoff = backoff_seconds
        self._ids = 0
        self.digest = digest  # from /api/show; recorded on every turn (drift checks)

    def settings(self) -> dict:
        return {
            "provider": self.provider,
            "model": self.model,
            "num_ctx": self.num_ctx,
            "digest": self.digest,
            "sampling": "model defaults",
        }

    def user_message(self, text: str) -> dict:
        return {"role": "user", "content": text}

    def tool_results(self, results: list[tuple[ToolCall, str, bool]]) -> list:
        return [
            {"role": "tool", "content": text, "tool_name": call.name} for call, text, _ in results
        ]

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._key}"} if self._key else {}

    async def _post(self, body: dict) -> dict:
        reason, detail = "server_error", ""
        for attempt in range(self._retries + 1):
            try:
                resp = await self._http.post(
                    f"{self._base}/api/chat", json=body, headers=self._headers(), timeout=600
                )
            except httpx.TimeoutException as exc:
                reason, detail = "timeout", type(exc).__name__
            except httpx.TransportError as exc:
                reason, detail = "connection_error", type(exc).__name__
            else:
                if resp.status_code == 200:
                    return resp.json()
                if resp.status_code == 429:
                    reason, detail = "rate_limit", "HTTP 429"
                elif resp.status_code >= 500:
                    reason, detail = "server_error", f"HTTP {resp.status_code}"
                else:
                    raise ModelError("api_error", f"HTTP {resp.status_code}")
            if attempt < self._retries:
                await asyncio.sleep(self._backoff * (2**attempt))
        raise ModelError(reason, detail)

    async def turn(
        self, system_blocks: list[str], messages: list, tools: list[ToolSpec], structured: bool
    ) -> ModelTurn:
        body = build_ollama_request(
            model=self.model,
            num_ctx=self.num_ctx,
            system_blocks=system_blocks,
            messages=messages,
            tools=tools,
            structured=structured,
        )
        data = await self._post(body)
        msg = data.get("message") or {}
        calls = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {"_unparseable": args}
            if not isinstance(args, dict):  # a list, number or null decoded from the model
                args = {"_unparseable": json.dumps(args)}
            self._ids += 1
            calls.append(ToolCall(f"call_{self._ids}", str(fn.get("name", "")), dict(args)))
        done = data.get("done_reason") or "stop"
        stop = "max_tokens" if done == "length" else ("tool_use" if calls else "end_turn")
        return ModelTurn(
            text=str(msg.get("content") or ""),
            tool_calls=calls,
            stop_reason=stop,
            usage=Usage(
                input=int(data.get("prompt_eval_count") or 0),
                output=int(data.get("eval_count") or 0),
            ),
            model_id=str(data.get("model") or self.model),
            assistant_message={
                "role": "assistant",
                "content": msg.get("content") or "",
                **({"tool_calls": msg["tool_calls"]} if msg.get("tool_calls") else {}),
            },
            digest=self.digest,
        )


@dataclass
class ShowInfo:
    context_window: int | None
    digest: str | None
    raw_keys: list[str] = field(default_factory=list)


async def ollama_show(
    http: httpx.AsyncClient, base_url: str, api_key: str | None, model: str
) -> ShowInfo:
    """Context window and digest from `/api/show` (task 3.1 probes whether Cloud exposes them)."""
    resp = await http.post(
        f"{base_url.rstrip('/')}/api/show",
        json={"model": model},
        headers={"Authorization": f"Bearer {api_key}"} if api_key else {},
        timeout=60,
    )
    resp.raise_for_status()
    data = resp.json()
    info = data.get("model_info") or {}
    ctx = next((int(v) for k, v in info.items() if k.endswith(".context_length")), None)
    return ShowInfo(ctx, data.get("digest"), sorted(data))
