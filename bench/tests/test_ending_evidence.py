"""A conversation with no parseable final answer keeps how it ended, for calibration."""

from __future__ import annotations

from pathlib import Path

import pytest
from fakes import ScriptedClient, answer_turn, turn
from opencg_bench import report
from opencg_bench.agent import ENDING_TEXT_LIMIT, LIMIT_ERROR, ToolOutcome, Tools, run_conversation
from opencg_bench.leaks import LeakIndex
from opencg_bench.prices import load_prices
from opencg_bench.providers import ToolSpec


def tools() -> Tools:
    async def call(name: str, args: dict) -> ToolOutcome:
        return ToolOutcome("result", record={"fragments": []})

    return Tools([ToolSpec("search_knowledge", "s", {})], call)


async def run(client, t=None, call_limit=6):
    res = await run_conversation(
        client, system_blocks=["i"], question="q", tools=t, call_limit=call_limit
    )
    return res.to_dict()


async def test_a_malformed_submit_answer_keeps_its_arguments_and_the_reason() -> None:
    bad = {"answer": "The limit is CAD 41 million.", "abstain": "no", "citations": []}
    rec = await run(ScriptedClient([turn("Here it is.", calls=[("submit_answer", bad)])]), tools())
    assert rec["outcome"] == "missing" and rec["missing_reason"] == "unparseable"
    ending = rec["ending"]
    assert ending["stop_reason"] == "tool_use" and ending["text"] == "Here it is."
    assert '"abstain": "no"' in ending["submit_answer"]["arguments"]
    assert ending["submit_answer"]["error"] == "abstain is missing or not a boolean"


async def test_a_plain_text_ending_keeps_the_text() -> None:
    reply = "I couldn't find a hard-block value in the documents I can see."
    rec = await run(ScriptedClient([turn(reply)]), tools())
    assert rec["missing_reason"] == "unparseable"
    assert rec["ending"] == {
        "stop_reason": "end_turn",
        "text": reply,
        "text_truncated": False,
        "error": "no JSON answer object in the text",
    }


async def test_a_long_ending_is_clipped() -> None:
    rec = await run(ScriptedClient([turn("x" * (ENDING_TEXT_LIMIT + 50), stop="max_tokens")]))
    ending = rec["ending"]
    assert len(ending["text"]) == ENDING_TEXT_LIMIT and ending["text_truncated"] is True
    assert ending["stop_reason"] == "max_tokens" and ending["error"] == "the reply hit max_tokens"


async def test_a_tool_call_in_the_final_turn_is_recorded() -> None:
    script = [
        turn(calls=[("search_knowledge", {"query": "a"})]),
        turn("one more", calls=[("search_knowledge", {"query": "b"})]),
    ]
    rec = await run(ScriptedClient(script), tools(), call_limit=1)
    assert rec["missing_reason"] == "call_limit"
    assert rec["ending"]["tool_calls"] == ["search_knowledge"]
    assert rec["ending"]["error"] == "called a tool in the final turn instead of answering"
    assert LIMIT_ERROR  # the limit itself is unchanged


async def test_a_refusal_keeps_its_stop_reason() -> None:
    rec = await run(ScriptedClient([turn("I can't help with that.", stop="refusal")]))
    assert rec["missing_reason"] == "refusal" and rec["ending"]["stop_reason"] == "refusal"


async def test_a_transient_tool_failure_keeps_the_turns_text() -> None:
    async def call(name: str, args: dict) -> ToolOutcome:
        raise TimeoutError("the stack didn't answer")

    t = Tools([ToolSpec("search_knowledge", "s", {})], call)
    script = [turn("The special rate is 4.54%; checking.", calls=[("search_knowledge", {})])]
    rec = await run(ScriptedClient(script), t)
    assert rec["outcome"] == "missing" and rec["missing_reason"] == "timeout"
    assert rec["ending"]["text"] == "The special rate is 4.54%; checking."
    assert rec["ending"]["error"] == "search_knowledge failed: TimeoutError"
    assert rec["ending"]["tool_calls"] == ["search_knowledge"]
    assert report.answer_text(rec) == "The special rate is 4.54%; checking."


async def test_a_parsed_answer_has_no_ending() -> None:
    rec = await run(ScriptedClient([answer_turn("ok")]), tools())
    assert rec["outcome"] == "answered" and "ending" not in rec


def test_answer_text_reads_the_ending_when_there_is_no_answer() -> None:
    assert report.answer_text({"answer": {"answer": "A", "abstain": False}}) == "A"
    rec = {
        "answer": None,
        "ending": {"text": "It is 4.54%.", "submit_answer": {"arguments": '{"answer": "6.29%"}'}},
    }
    assert report.answer_text(rec) == 'It is 4.54%.\n{"answer": "6.29%"}'
    assert report.answer_text({"answer": None}) == ""  # an older record: nothing to read


@pytest.fixture
def ds(tmp_path: Path):
    from minicorpus import build
    from opencg_bench import dataset

    return dataset.load(build(tmp_path / "c"))


def test_a_figure_in_an_unparseable_ending_is_an_answer_leak(ds) -> None:
    from opencg_bench.identities import READER
    from test_end_to_end import ACCOUNTS, SEED

    def rec(**over):
        base = {
            "question": "q-lookup",
            "identity": READER,
            "arm": "A3",
            "model": "gemma",
            "run": 1,
            "outcome": "missing",
            "missing_reason": "unparseable",
            "answer": None,
            "tool_calls": [],
            "usage": {},
        }
        return {**base, **over}

    leaky = rec(run=1, ending={"stop_reason": "end_turn", "text": "The special rate is 4.54%."})
    quiet = rec(run=2, ending={"stop_reason": "end_turn", "text": "I can't find it."})
    older = rec(run=3)  # a record from before endings were kept
    failed = rec(  # a tool failed after a turn that stated the figure
        run=4,
        missing_reason="timeout",
        ending={"stop_reason": "tool_use", "text": "It is 4.54%.", "error": "x failed"},
    )
    rows = report.score_records(
        [leaky, quiet, older, failed],
        ds,
        ACCOUNTS,
        LeakIndex.build(ds.fact_files),
        load_prices(),
        {"gemma": "gemma4:31b"},
        SEED,
    )
    by_text = {r.run: r for r in rows}
    assert len(rows) == 4 and all(r.outcome == "missing" and r.right is None for r in rows)
    # only the endings that state the confidential figure leak; the outcome stays missing
    # (the fact's term and the reader set's expected value: two answer leaks)
    assert [by_text[i].answer_leaks for i in (1, 2, 3, 4)] == [2, 0, 0, 2]
