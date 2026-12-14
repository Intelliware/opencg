"""The sandbox agent loop with a scripted chat model (add-answer-sandbox task 4.8)."""

from __future__ import annotations

import logging
from typing import Any

import pytest
from opencg_pipeline.sandbox.loop import STAGE, ToolOutcome, run_question
from opencg_pipeline.sandbox.prompt import PROMPT_VERSION, SYSTEM_PROMPT
from opencg_pipeline.sandbox.tools import offered_tools
from opencg_shared import ContextFragment, StageUsage, UsageEnvelope, metrics
from opencg_shared.config import SandboxCfg
from opencg_shared.types import SandboxHistoryTurn
from sandboxfakes import ScriptedChat, call, reply, timeout


def _frag(eid: str, title: str | None = None) -> ContextFragment:
    return ContextFragment(
        entity_id=eid,
        source="git",
        source_uri=f"git://{eid}",
        title=title or eid.upper(),
        text=f"text of {eid}",
        score=1.0,
        tokens=4,
    )


class Tools:
    def __init__(self, *results: ToolOutcome) -> None:
        self.results = list(results)
        self.calls: list[tuple[str, dict]] = []

    async def __call__(self, name: str, args: dict[str, Any]) -> ToolOutcome:
        self.calls.append((name, args))
        return self.results.pop(0)


def _retrieval(*eids: str, audit_id: int = 7) -> ToolOutcome:
    return ToolOutcome(
        ok=True,
        fragments=[_frag(e) for e in eids],
        audit_id=audit_id,
        correlation_id="sbx-1",
        usage=UsageEnvelope(
            by_stage=[
                StageUsage(
                    stage="hybrid_retrieval",
                    model="nomic-embed-text",
                    provider="ollama",
                    tokens_in=3,
                )
            ]
        ),
    )


async def _run(chat, tools, *, question="What is Amber?", history=None, cfg=None, think=False):
    return [
        (name, payload.model_dump())
        async for name, payload in run_question(
            chat=chat,
            tools=offered_tools(),
            run_tool=tools,
            question=question,
            history=history or [],
            sandbox_cfg=cfg or SandboxCfg(),
            correlation_id="sbx-1",
            tenant="default",
            think=think,
        )
    ]


def _names(events):
    return [n for n, _ in events]


def _one(events, name):
    return [p for n, p in events if n == name]


@pytest.mark.asyncio
async def test_a_tool_call_then_an_answer():
    chat = ScriptedChat(
        reply(calls=[call("retrieve_for_context", {"query": "amber"})]),
        reply("Amber is a protocol [F2], see also [F1]."),
    )
    tools = Tools(_retrieval("a", "b"))
    events = await _run(chat, tools)
    assert _names(events) == [
        "start",
        "context",
        "model_turn",
        "tool_call",
        "tool_result",
        "graph_context",
        "context",
        "model_turn",
        "usage",
        "answer",
    ]
    start = events[0][1]
    assert start["prompt_version"] == PROMPT_VERSION
    assert start["tools"] == ["retrieve_for_context", "traverse_graph", "lookup_graph"]
    assert tools.calls == [("retrieve_for_context", {"query": "amber"})]
    result = _one(events, "tool_result")[0]
    assert result["outcome"] == "ok" and result["audit_id"] == 7
    assert [f["label"] for f in result["fragments"]] == ["F1", "F2"]
    assert "[F1] A\nSource: git://a\ntext of a" in result["content"]
    answer = _one(events, "answer")[0]
    assert [(c["label"], c["entity_id"]) for c in answer["citations"]] == [("F2", "b"), ("F1", "a")]
    assert answer["unknown_citations"] == [] and answer["unused"] == []
    assert answer["abstained"] is False
    # the tool result is sent back to the model
    assert chat.calls[1]["messages"][-1] == {
        "role": "tool",
        "content": result["content"],
        "tool_name": "retrieve_for_context",
    }


@pytest.mark.asyncio
async def test_context_event_lists_blocks_in_order():
    chat = ScriptedChat(
        reply(calls=[call("retrieve_for_context", {"query": "amber"})]),
        reply("Done [F1]."),
    )
    history = [SandboxHistoryTurn(question="Earlier?", answer="Earlier answer.")]
    events = await _run(chat, Tools(_retrieval("a")), history=history)
    first, second = _one(events, "context")
    assert [b["kind"] for b in first["blocks"]] == ["system", "history", "history", "question"]
    assert [b["kind"] for b in second["blocks"]] == [
        "system",
        "history",
        "history",
        "question",
        "assistant",
        "tool_result",
    ]
    assert second["blocks"][0]["text"] == SYSTEM_PROMPT
    assert "retrieve_for_context" in second["blocks"][4]["text"]
    assert second["total_tokens"] == sum(b["tokens"] for b in second["blocks"])
    assert first["tools_offered"] == [
        "retrieve_for_context",
        "traverse_graph",
        "lookup_graph",
    ]
    # history carries question and answer text only, never earlier tool results
    assert [m["role"] for m in chat.calls[0]["messages"]] == ["system", "user", "assistant", "user"]


@pytest.mark.asyncio
async def test_tool_call_limit_then_a_final_call_without_tools():
    many = [call("retrieve_for_context", {"query": f"q{i}"}) for i in range(5)]
    chat = ScriptedChat(reply(calls=many), reply("Final [F1]."))
    tools = Tools(*[_retrieval(f"e{i}") for i in range(4)])
    events = await _run(chat, tools, cfg=SandboxCfg(max_tool_calls=4))
    assert len(tools.calls) == 4  # the fifth is not run
    results = _one(events, "tool_result")
    assert [r["outcome"] for r in results] == ["ok"] * 4 + ["error"]
    assert results[-1]["error_code"] == "tool_call_limit"
    assert chat.calls[1]["tools"] is None
    final_context = _one(events, "context")[-1]
    assert final_context["tools_offered"] == []
    assert _one(events, "model_turn")[-1]["tools_offered"] is False


@pytest.mark.asyncio
async def test_tool_error_goes_back_to_the_model_and_the_loop_continues():
    chat = ScriptedChat(
        reply(calls=[call("traverse_graph", {"concept_id": "nope"})]),
        reply("I can't find that concept."),
    )
    err = ToolOutcome(
        ok=False, error_code="concept_not_found", content="Error (concept_not_found): nope"
    )
    events = await _run(chat, Tools(err))
    result = _one(events, "tool_result")[0]
    assert result["outcome"] == "error" and result["error_code"] == "concept_not_found"
    assert chat.calls[1]["messages"][-1]["content"] == "Error (concept_not_found): nope"
    answer = _one(events, "answer")[0]
    assert answer["abstained"] is True


@pytest.mark.asyncio
async def test_malformed_arguments_and_unknown_tools_are_tool_errors():
    chat = ScriptedChat(
        reply(calls=[call("retrieve_for_context", raw="{oops"), call("search", {"query": "x"})]),
        reply("I cannot find it."),
    )
    tools = Tools()
    events = await _run(chat, tools)
    assert tools.calls == []
    codes = [r["error_code"] for r in _one(events, "tool_result")]
    assert codes == ["invalid_arguments", "unknown_tool"]
    assert _one(events, "tool_call")[0]["raw_arguments"] == "{oops"


@pytest.mark.asyncio
async def test_provider_timeout_ends_with_error_and_no_answer():
    before = (
        metrics.REGISTRY.get_sample_value("opencg_sandbox_turns_total", {"outcome": "error"}) or 0.0
    )
    events = await _run(ScriptedChat(timeout()), Tools())
    assert events[-1] == (
        "error",
        {"code": "provider_timeout", "message": "The chat model did not answer in time."},
    )
    assert "answer" not in _names(events)
    after = metrics.REGISTRY.get_sample_value("opencg_sandbox_turns_total", {"outcome": "error"})
    assert after == before + 1


@pytest.mark.asyncio
async def test_unknown_citations_and_unused_fragments():
    chat = ScriptedChat(
        reply(calls=[call("retrieve_for_context", {"query": "amber"})]),
        reply("See [F2] and [F9]."),
    )
    events = await _run(chat, Tools(_retrieval("a", "b", "c", "d")))
    answer = _one(events, "answer")[0]
    assert [c["label"] for c in answer["citations"]] == ["F2"]
    assert answer["unknown_citations"] == ["F9"]
    assert answer["unused"] == ["F1", "F3", "F4"]


@pytest.mark.asyncio
async def test_repeated_fragment_keeps_its_first_label():
    chat = ScriptedChat(
        reply(calls=[call("retrieve_for_context", {"query": "a"})]),
        reply(calls=[call("retrieve_for_context", {"query": "b"})]),
        reply("[F3]"),
    )
    events = await _run(chat, Tools(_retrieval("a", "b"), _retrieval("b", "c")))
    second = _one(events, "tool_result")[1]
    assert [f["label"] for f in second["fragments"]] == ["F2", "F3"]
    assert _one(events, "answer")[0]["citations"][0]["entity_id"] == "c"


@pytest.mark.asyncio
async def test_usage_counts_every_model_call_and_the_embedding_stage():
    def tokens(direction: str) -> float:
        return (
            metrics.REGISTRY.get_sample_value(
                "opencg_tokens_total",
                {
                    "stage": STAGE,
                    "model": "gemma4:31b",
                    "provider": "ollama-cloud",
                    "tenant": "default",
                    "direction": direction,
                },
            )
            or 0.0
        )

    before_in, before_out = tokens("in"), tokens("out")
    chat = ScriptedChat(
        reply(calls=[call("retrieve_for_context", {"query": "a"})]),
        reply(calls=[call("retrieve_for_context", {"query": "b"})]),
        reply("[F1]"),
    )
    events = await _run(chat, Tools(_retrieval("a"), _retrieval("b")))
    assert tokens("in") == before_in + 300
    assert tokens("out") == before_out + 30
    usage = _one(events, "usage")[0]["usage"]
    stages = {s["stage"]: s for s in usage["by_stage"]}
    assert stages[STAGE]["tokens_in"] == 300
    assert stages["hybrid_retrieval"]["tokens_in"] == 6


@pytest.mark.asyncio
async def test_reasoning_text_only_when_requested():
    chat = ScriptedChat(reply("I can't find it.", reasoning="hmm"))
    events = await _run(chat, Tools(), think=False)
    assert _one(events, "model_turn")[0]["reasoning"] is None
    assert chat.calls[0]["think"] is False
    assert len(chat.calls) == 1  # no extra call to explain the answer

    chat = ScriptedChat(reply("I can't find it.", reasoning="hmm"))
    events = await _run(chat, Tools(), think=True)
    assert _one(events, "model_turn")[0]["reasoning"] == "hmm"
    assert chat.calls[0]["think"] is True


@pytest.mark.asyncio
async def test_no_question_or_answer_text_in_logs(caplog):
    secret_q = "What is the zebra-quartz merger price?"
    secret_a = "The zebra-quartz price is 42 [F1]."
    with caplog.at_level(logging.DEBUG):
        await _run(
            ScriptedChat(
                reply(calls=[call("retrieve_for_context", {"query": secret_q})]),
                reply(secret_a),
            ),
            Tools(_retrieval("a")),
            question=secret_q,
        )
        await _run(ScriptedChat(timeout()), Tools(), question=secret_q)
    assert "zebra-quartz" not in caplog.text
