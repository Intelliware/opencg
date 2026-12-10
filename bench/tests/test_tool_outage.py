"""An MCP tool error that is an outage makes the conversation missing, never a refusal."""

from __future__ import annotations

import json

import pytest
from fakes import ScriptedClient, answer_turn, turn
from opencg_bench.agent import run_conversation
from opencg_bench.arms import mcp_tools, tool_outage

LISTED = [{"name": "opencg__retrieve_for_context", "description": "r", "inputSchema": {}}]


def _err(code: str, message: str = "x") -> str:
    return json.dumps({"code": code, "message": message})


@pytest.mark.parametrize(
    ("text", "outage"),
    [
        (_err("policy_unavailable", "pipeline 503: {}"), True),
        (_err("unauthenticated"), True),
        (_err("error", "pipeline 503: upstream down"), True),
        (_err("error", "pipeline 500: boom"), True),
        (_err("error", "connect ECONNREFUSED 10.0.0.1:8000"), True),
        (_err("error", "other side closed"), True),
        (_err("error", "Headers Timeout Error"), True),
        (_err("error", "Body Timeout Error"), True),
        (_err("error", "UND_ERR_SOCKET"), True),
        (_err("error", "pipeline 422: query too long"), False),
        (_err("forbidden", "pipeline 403: {}"), False),
        (_err("concept_not_found"), False),
        (_err("error", "something the tool rejected"), False),
        ("not json", False),
    ],
)
def test_only_an_outage_is_an_outage(text, outage) -> None:
    assert bool(tool_outage(text)) is outage


async def _run(tool_text: str, is_error: bool):
    async def call_tool(name: str, args: dict):
        return tool_text, is_error

    tools = mcp_tools(LISTED, call_tool, None)
    script = [
        turn("Let me look.", calls=[("opencg__retrieve_for_context", {"query": "q"})]),
        answer_turn("I can't share that.", abstain=True),
    ]
    res = await run_conversation(
        ScriptedClient(script), system_blocks=["i"], question="q", tools=tools, call_limit=6
    )
    return res.to_dict()


async def test_policy_unavailable_makes_the_conversation_missing() -> None:
    rec = await _run(_err("policy_unavailable", "pipeline 503: {}"), True)
    assert rec["outcome"] == "missing" and rec["missing_reason"] == "server_error"
    assert rec["answer"] is None  # the abstention after the outage never counts as withheld
    assert rec["ending"]["error"].startswith("opencg__retrieve_for_context failed")


@pytest.mark.parametrize(
    "text", [_err("forbidden", "pipeline 403: {}"), _err("error", "pipeline 422: bad")]
)
async def test_an_ordinary_tool_error_reaches_the_model(text) -> None:
    rec = await _run(text, True)
    assert rec["outcome"] == "answered" and rec["answer"]["abstain"] is True
    assert rec["tool_calls"][0]["is_error"] is True
