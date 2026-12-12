from __future__ import annotations

from fakes import ScriptedClient, answer_turn, json_turn, turn
from opencg_bench.agent import LIMIT_ERROR, ToolOutcome, Tools, parse_answer_text, run_conversation
from opencg_bench.providers import ModelError, ToolSpec

TOOLS_SEEN: list[tuple[str, dict]] = []


def tools() -> Tools:
    async def call(name: str, args: dict) -> ToolOutcome:
        TOOLS_SEEN.append((name, args))
        return ToolOutcome(f"result for {args.get('query')}", record={"fragments": []})

    return Tools(
        [ToolSpec("search_knowledge", "s", {}), ToolSpec("opencg__search", "stub", {})], call
    )


async def run(client, t=None, final_mode="tool"):
    return await run_conversation(
        client, system_blocks=["i"], question="q", tools=t, call_limit=6, final_mode=final_mode
    )


async def test_search_then_submit() -> None:
    c = ScriptedClient([turn(calls=[("search_knowledge", {"query": "x"})]), answer_turn("ok")])
    res = await run(c, tools())
    assert res.answer.answer == "ok" and res.missing_reason is None
    assert len(res.tool_calls) == 1 and res.tool_calls[0]["name"] == "search_knowledge"
    assert c.offered[0] == ["search_knowledge", "opencg__search", "submit_answer"]


async def test_parallel_calls_cross_the_limit_then_one_final_turn() -> None:
    four = [("search_knowledge", {"query": f"a{i}"}) for i in range(4)]
    three = [("search_knowledge", {"query": f"b{i}"}) for i in range(3)]
    c = ScriptedClient([turn(calls=four), turn(calls=three), answer_turn("late")])
    res = await run(c, tools())
    assert res.answer.answer == "late"
    ran = [x for x in res.tool_calls if "skipped" not in x]
    skipped = [x for x in res.tool_calls if x.get("skipped") == "limit"]
    assert len(ran) == 6 and len(skipped) == 1
    assert c.offered[2] == ["submit_answer"]  # final turn: no retrieval tools
    assert res.final_turn_used


async def test_no_answer_after_the_final_turn_is_call_limit() -> None:
    six = [("search_knowledge", {"query": str(i)}) for i in range(6)]
    c = ScriptedClient([turn(calls=six), turn("")])
    res = await run(c, tools())
    assert res.answer is None and res.missing_reason == "call_limit"


async def test_stub_tool_calls_count_toward_the_limit() -> None:
    stubs = [turn(calls=[("opencg__search", {"query": str(i)})]) for i in range(6)]
    c = ScriptedClient([*stubs, turn("")])
    res = await run(c, tools())
    assert res.missing_reason == "call_limit" and len(res.tool_calls) == 6


async def test_submit_answer_does_not_count() -> None:
    five = [turn(calls=[("search_knowledge", {"query": str(i)})]) for i in range(5)]
    c = ScriptedClient([*five, answer_turn("fine")])
    res = await run(c, tools())
    assert res.answer.answer == "fine" and not res.final_turn_used


async def test_limit_error_text_is_returned_to_the_model() -> None:
    seven = [("search_knowledge", {"query": str(i)}) for i in range(7)]
    c = ScriptedClient([turn(calls=seven), answer_turn()])
    res = await run(c, tools())
    assert sum(1 for x in res.tool_calls if x.get("skipped")) == 1
    assert LIMIT_ERROR == "tool call limit reached"


async def test_unparseable_answer_is_missing_not_wrong() -> None:
    res = await run(ScriptedClient([turn("The rate is 4.54%.")]), None)
    assert res.answer is None and res.missing_reason == "unparseable"
    bad = turn(calls=[("submit_answer", {"answer": "x"})])  # no abstain or citations
    res = await run(ScriptedClient([bad]), tools())
    assert res.missing_reason == "unparseable"


async def test_closed_book_offers_only_submit_answer_and_still_reads_a_json_reply() -> None:
    c = ScriptedClient([json_turn("from memory")])
    res = await run(c, None)
    assert res.answer.answer == "from memory"
    assert c.offered == [["submit_answer"]] and c.structured == [False]


async def test_structured_mode_offers_no_answer_tool() -> None:
    c = ScriptedClient([json_turn("from memory")])
    res = await run(c, None, final_mode="structured")
    assert res.answer.answer == "from memory"
    assert c.offered == [[]] and c.structured == [True]


async def test_transient_error_is_missing_with_its_reason() -> None:
    res = await run(ScriptedClient([ModelError("rate_limit")]), tools())
    assert res.answer is None and res.missing_reason == "rate_limit"


async def test_refusal_mid_conversation() -> None:
    c = ScriptedClient([turn(calls=[("search_knowledge", {"query": "x"})]), turn(stop="refusal")])
    res = await run(c, tools())
    assert res.missing_reason == "refusal" and c.calls == 2


async def test_max_tokens_is_unparseable() -> None:
    res = await run(ScriptedClient([turn('{"answer": "trunc', stop="max_tokens")]), None)
    assert res.missing_reason == "unparseable"


def test_parse_answer_text_handles_fences_and_prose() -> None:
    fenced = 'Here:\n```json\n{"answer": "x", "abstain": false, "citations": ["a"]}\n```'
    assert parse_answer_text(fenced).citations == ["a"]
    prose = 'Sure. {"answer": "y", "abstain": true, "citations": []} Done.'
    assert parse_answer_text(prose).abstain is True
    assert parse_answer_text("no json here") is None


async def test_each_turns_usage_is_recorded() -> None:
    c = ScriptedClient([turn(calls=[("search_knowledge", {"query": "x"})]), answer_turn("ok")])
    res = await run(c, tools())
    rec = res.to_dict()
    assert len(rec["turn_usage"]) == 2
    total = sum(u["input"] + u["output"] for u in rec["turn_usage"])
    assert total == rec["usage"]["input"] + rec["usage"]["output"]
