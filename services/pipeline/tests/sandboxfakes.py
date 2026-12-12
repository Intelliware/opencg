"""A scripted chat model for the answer sandbox tests."""

from __future__ import annotations

from typing import Any

import httpx
from opencg_pipeline.providers import ChatTurn, ToolCall


def call(name: str, arguments: dict[str, Any] | None = None, raw: str | None = None) -> ToolCall:
    if raw is not None:
        return ToolCall(id="", name=name, arguments=None, raw_arguments=raw, error="bad JSON")
    return ToolCall(id="", name=name, arguments=arguments or {})


def reply(text: str = "", calls: list[ToolCall] | None = None, reasoning: str | None = None):
    return ChatTurn(
        text=text,
        tool_calls=list(calls or []),
        reasoning=reasoning,
        stop_reason="stop",
        tokens_in=100,
        tokens_out=10,
        latency_ms=5,
        model="gemma4:31b",
        provider="ollama-cloud",
    )


class ScriptedChat:
    """Returns the scripted replies in order; an Exception in the script is raised."""

    model = "gemma4:31b"
    provider = "ollama-cloud"

    def __init__(self, *script: Any) -> None:
        self.script = list(script)
        self.calls: list[dict[str, Any]] = []

    async def turn(self, messages, tools=None, *, think=False) -> ChatTurn:
        self.calls.append({"messages": [dict(m) for m in messages], "tools": tools, "think": think})
        step = self.script.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step


def timeout() -> httpx.TimeoutException:
    return httpx.ReadTimeout("slow")
