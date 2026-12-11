"""Fakes for the model clients and the Anthropic SDK (no network, no keys)."""

from __future__ import annotations

import json
from pathlib import Path

import anthropic.types as at
from opencg_bench.prices import Usage
from opencg_bench.providers import ModelError, ModelTurn, ToolCall

FIXTURES = Path(__file__).parent / "fixtures"


def anthropic_message(name: str) -> at.Message:
    return at.Message.model_validate(json.loads((FIXTURES / f"{name}.json").read_text()))


def ollama_body(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text())


class FakeSdk:
    """Stands in for anthropic.AsyncAnthropic: records every create() call."""

    def __init__(self, responses: list) -> None:
        self.responses = list(responses)
        self.calls: list[dict] = []
        self.messages = self
        self.beta = _Forbidden()

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class _Forbidden:
    def __getattr__(self, name):
        raise AssertionError("the harness must never use the beta endpoint")


def turn(
    text: str = "",
    calls: list[tuple[str, dict]] | None = None,
    stop: str = "end_turn",
    model: str = "fake-model",
) -> ModelTurn:
    tcs = [ToolCall(f"c{i}", n, a) for i, (n, a) in enumerate(calls or [])]
    return ModelTurn(
        text,
        tcs,
        "tool_use" if tcs and stop == "end_turn" else stop,
        Usage(input=100, output=10),
        model,
        {"role": "assistant", "text": text},
    )


def answer_turn(answer="A", abstain=False, citations=None) -> ModelTurn:
    return turn(
        calls=[
            ("submit_answer", {"answer": answer, "abstain": abstain, "citations": citations or []})
        ]
    )


def json_turn(answer="A", abstain=False, citations=None) -> ModelTurn:
    return turn(json.dumps({"answer": answer, "abstain": abstain, "citations": citations or []}))


class ScriptedClient:
    """A ModelClient that replays scripted turns and records what it was offered."""

    provider = "fake"
    model = "fake-model"

    def __init__(self, turns: list) -> None:
        self.turns = list(turns)
        self.offered: list[list[str]] = []
        self.structured: list[bool] = []
        self.calls = 0

    def settings(self) -> dict:
        return {"provider": "fake"}

    def user_message(self, text: str) -> dict:
        return {"role": "user", "content": text}

    def tool_results(self, results):
        return [{"role": "tool", "content": t, "id": c.id} for c, t, _ in results]

    async def turn(self, system_blocks, messages, tools, structured):
        self.calls += 1
        self.offered.append([t.name for t in tools])
        self.structured.append(structured)
        item = self.turns.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


__all__ = [
    "FakeSdk",
    "ModelError",
    "ScriptedClient",
    "answer_turn",
    "anthropic_message",
    "json_turn",
    "ollama_body",
    "turn",
]
