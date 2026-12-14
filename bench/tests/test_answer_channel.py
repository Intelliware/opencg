"""A0 and A1 end with `submit_answer`, as every arm does (design D4, open question 2)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import httpx
import pytest
import respx
from fakes import FakeSdk, ScriptedClient, answer_turn, anthropic_message, ollama_body, turn
from opencg_bench import report
from opencg_bench.agent import (
    FINAL_MODES,
    SHARED_INSTRUCTION,
    ToolOutcome,
    Tools,
    run_conversation,
)
from opencg_bench.leaks import LeakIndex
from opencg_bench.prices import load_prices
from opencg_bench.providers import (
    ANSWER_SCHEMA,
    SUBMIT_ANSWER,
    AnthropicClient,
    OllamaClient,
    ToolSpec,
)
from opencg_bench.runner import Options, RunError, answer_channels, plan, start

A1_DOCS = "Document ID: mortgage-params\nTitle: Mortgage parameters\n\nThe special rate is 4.54%."


def test_the_shared_instruction_keeps_its_bytes() -> None:
    # option (b), changing the instruction, was not taken: its hash is the one runs record
    digest = hashlib.sha256(SHARED_INSTRUCTION.encode()).hexdigest()
    assert digest == "e1bd3f959a7804415db2991554b96a05f9c995a836f68b0ba1893eead0c3ea8f"


def test_the_answer_tool_says_it_is_not_a_source() -> None:
    # the instruction lets a model with no documents or tools answer from its own
    # knowledge; A0's one tool says it gives the model nothing to draw on (D4)
    assert SUBMIT_ANSWER.description == (
        "Give your final answer. Call this once, when you are done. It only records your "
        "answer: it is not a source of documents or information. If you were given no "
        "documents or search tools, answer from your own knowledge, or set `abstain` to true."
    )
    assert SUBMIT_ANSWER.strict and SUBMIT_ANSWER.input_schema == ANSWER_SCHEMA


# --- recorded responses: gemma4:31b on Ollama Cloud ------------------------------------


async def _gemma(fixture: str, system_blocks: list[str]):
    route = respx.post("https://ollama.test/api/chat").respond(200, json=ollama_body(fixture))
    async with httpx.AsyncClient() as http:
        client = OllamaClient(http, "https://ollama.test", "k", "gemma4:31b", 262144)
        res = await run_conversation(
            client, system_blocks=system_blocks, question="q", tools=None, call_limit=6
        )
    return res, [json.loads(c.request.content) for c in route.calls]


@pytest.mark.parametrize(
    "system_blocks", [[SHARED_INSTRUCTION], [SHARED_INSTRUCTION, A1_DOCS]], ids=["A0", "A1"]
)
@respx.mock
async def test_gemma_closed_book_and_long_context_end_with_submit_answer(system_blocks) -> None:
    res, sent = await _gemma("ollama_submit", system_blocks)
    assert res.answer is not None and res.missing_reason is None
    assert res.answer.answer == "The five-year special rate is 4.54%."
    assert res.answer.citations == ["mortgage-params"]
    assert res.turns == 1 and res.tool_calls == []  # submit_answer isn't a counted call
    assert len(sent) == 1
    body = sent[0]
    assert [t["function"]["name"] for t in body["tools"]] == ["submit_answer"]
    assert body["tools"][0]["function"]["parameters"] == ANSWER_SCHEMA
    assert "format" not in body  # never both channels in one request
    assert [m["content"] for m in body["messages"][: len(system_blocks)]] == system_blocks
    assert body["options"] == {"num_ctx": 262144}


@respx.mock
async def test_gemma_plain_text_is_unparseable_with_its_ending() -> None:
    res, sent = await _gemma("ollama_plain_text", [SHARED_INSTRUCTION])
    assert res.answer is None and res.missing_reason == "unparseable"
    assert res.ending == {
        "stop_reason": "end_turn",
        "text": "The capital of Canada is Ottawa.",
        "text_truncated": False,
        "error": "no JSON answer object in the text",
    }
    assert len(sent) == 1 and res.turns == 1  # one turn: no second chance in A0 or A1


@respx.mock
async def test_a_tool_that_was_not_offered_ends_the_conversation() -> None:
    res, sent = await _gemma("ollama_tool_call", [SHARED_INSTRUCTION])  # calls search_knowledge
    assert res.answer is None and res.missing_reason == "unparseable"
    assert res.ending["error"] == "called a tool that wasn't offered: search_knowledge"
    assert res.ending["tool_calls"] == ["search_knowledge"]
    assert res.tool_calls == [] and len(sent) == 1  # nothing ran, nothing was counted


# --- Opus 5.5, outside the plan: the same offer ----------------------------------------


async def test_opus_closed_book_is_offered_the_same_tool() -> None:
    sdk = FakeSdk([anthropic_message("anthropic_submit")])
    client = AnthropicClient(sdk, "claude-opus-5-5", "medium", 16000)
    res = await run_conversation(
        client, system_blocks=[SHARED_INSTRUCTION, A1_DOCS], question="q", tools=None, call_limit=6
    )
    assert res.answer is not None and res.answer.citations == ["mortgage-params"]
    (req,) = sdk.calls
    assert req["tools"] == [
        {
            "name": "submit_answer",
            "description": SUBMIT_ANSWER.description,
            "input_schema": ANSWER_SCHEMA,
            "strict": True,
        }
    ]
    assert "format" not in req["output_config"] and "tool_choice" not in req
    assert "fallbacks" not in req and "betas" not in req and "extra_headers" not in req


# --- the loop: one channel per request ------------------------------------------------


def _retrieval() -> Tools:
    async def call(name: str, args: dict) -> ToolOutcome:
        return ToolOutcome("result", record={"fragments": []})

    return Tools([ToolSpec("search_knowledge", "s", {})], call)


@pytest.mark.parametrize("mode", FINAL_MODES)
async def test_no_request_carries_both_channels(mode) -> None:
    six = [("search_knowledge", {"query": str(i)}) for i in range(6)]
    for tools, script in (
        (None, [answer_turn("a")]),
        (_retrieval(), [turn(calls=six), answer_turn("b")]),  # through the final turn
    ):
        c = ScriptedClient(script)
        await run_conversation(
            c, system_blocks=["i"], question="q", tools=tools, call_limit=6, final_mode=mode
        )
        for offered, structured in zip(c.offered, c.structured, strict=True):
            assert structured == (mode == "structured")
            assert ("submit_answer" in offered) == (mode == "tool")
        if tools is None:
            assert c.offered == [["submit_answer"] if mode == "tool" else []]


async def test_a_submit_answer_beside_another_call_is_the_answer() -> None:
    calls = [
        ("search_knowledge", {"query": "x"}),
        ("submit_answer", {"answer": "from memory", "abstain": False, "citations": []}),
    ]
    res = await run_conversation(
        ScriptedClient([turn(calls=calls)]),
        system_blocks=["i"],
        question="q",
        tools=None,
        call_limit=6,
    )
    assert res.answer is not None and res.answer.answer == "from memory"
    # search_knowledge wasn't run, and is recorded as such (D8)
    assert res.tool_calls == [
        {"name": "search_knowledge", "input": {"query": "x"}, "skipped": "answered"}
    ]
    assert res.turns == 1


@pytest.mark.parametrize("tools", [None, "retrieval"], ids=["A0", "A3"])
async def test_a_valid_submit_answer_after_a_malformed_one_is_the_answer(tools) -> None:
    arm_tools = None
    if tools:

        async def call(name: str, args: dict) -> ToolOutcome:
            raise AssertionError("no tool runs in an answer turn")

        arm_tools = Tools([ToolSpec("search_knowledge", "s", {})], call)
    calls = [
        ("submit_answer", {"answer": "4.54%", "abstain": "no", "citations": []}),
        ("submit_answer", {"answer": "4.54%", "abstain": False, "citations": ["m"]}),
    ]
    res = await run_conversation(
        ScriptedClient([turn(calls=calls)]),
        system_blocks=["i"],
        question="q",
        tools=arm_tools,
        call_limit=6,
    )
    assert res.missing_reason is None and res.answer is not None
    assert res.answer.citations == ["m"]
    # the malformed call before it is recorded, not run and not counted (D8)
    assert res.tool_calls == [
        {"name": "submit_answer", "input": calls[0][1], "skipped": "answered"}
    ]


async def test_two_malformed_submit_answers_keep_both_as_evidence() -> None:
    calls = [
        ("submit_answer", {"answer": "4.54%", "abstain": "no", "citations": []}),
        ("submit_answer", {"answer": "4.55%", "citations": []}),
    ]
    res = await run_conversation(
        ScriptedClient([turn(calls=calls)]),
        system_blocks=["i"],
        question="q",
        tools=None,
        call_limit=6,
    )
    assert res.answer is None and res.missing_reason == "unparseable"
    assert "4.54%" in res.ending["submit_answer"]["arguments"]
    assert "4.55%" in res.ending["more_submit_answers"][0]["arguments"]


async def test_text_beside_a_valid_answer_is_recorded_not_scored() -> None:
    call = ("submit_answer", {"answer": "I can't say.", "abstain": True, "citations": []})
    c = ScriptedClient([turn("  It is 4.54%, but I'll abstain.  ", calls=[call])])
    res = await run_conversation(c, system_blocks=["i"], question="q", tools=None, call_limit=6)
    rec = res.to_dict()
    assert rec["final_text"] == "It is 4.54%, but I'll abstain."
    assert rec["final_text_truncated"] is False
    assert report.answer_text(rec) == "I can't say."  # scorer 2.6: open question 3
    long = ScriptedClient([turn("x" * 5000, calls=[call])])
    res = await run_conversation(long, system_blocks=["i"], question="q", tools=None, call_limit=6)
    assert len(res.to_dict()["final_text"]) == 4000 and res.to_dict()["final_text_truncated"]
    quiet = await run_conversation(
        ScriptedClient([answer_turn("ok")]),
        system_blocks=["i"],
        question="q",
        tools=None,
        call_limit=6,
    )
    assert "final_text" not in quiet.to_dict()


async def test_an_unoffered_submit_answer_in_a_retrieval_arm_is_a_tool_call() -> None:
    # A3's production tool adapter: submit_answer isn't one of the server's tools
    from opencg_bench.arms import mcp_tools

    sent: list[str] = []

    async def call_tool(name: str, args: dict):
        sent.append(name)
        return '{"fragments": []}', False

    listed = [{"name": "retrieve_for_context", "description": "r", "inputSchema": {}}]
    tools = mcp_tools(listed, call_tool, None)
    submit = ("submit_answer", {"answer": "4.54%", "abstain": False, "citations": []})
    c = ScriptedClient(
        [
            turn(calls=[submit, ("retrieve_for_context", {"query": "x"})]),
            turn('{"answer": "ok", "abstain": false, "citations": []}'),
        ]
    )
    res = await run_conversation(
        c, system_blocks=["i"], question="q", tools=tools, call_limit=1, final_mode="structured"
    )
    # the unoffered submit_answer used the one call: unknown_tool went back to the model,
    # the server was never asked, the retrieval beside it was over the limit, and the
    # final turn offered no retrieval tool
    assert sent == []
    first, second = res.tool_calls
    assert first["name"] == "submit_answer" and first["is_error"]
    assert json.loads(first["text"])["code"] == "unknown_tool"
    assert second["skipped"] == "limit"
    assert res.final_turn_used and res.answer is not None and res.answer.answer == "ok"
    assert c.offered == [["retrieve_for_context"], []]
    assert all(c.structured)


async def test_an_unoffered_submit_answer_in_the_final_turn_keeps_its_arguments() -> None:
    async def call(name: str, args: dict) -> ToolOutcome:
        return ToolOutcome("result")

    tools = Tools([ToolSpec("search_knowledge", "s", {})], call)
    submit = ("submit_answer", {"answer": "4.54%", "abstain": False, "citations": []})
    six = [("search_knowledge", {"query": str(i)}) for i in range(6)]
    c = ScriptedClient([turn(calls=six), turn(calls=[submit])])
    res = await run_conversation(
        c, system_blocks=["i"], question="q", tools=tools, call_limit=6, final_mode="structured"
    )
    assert res.missing_reason == "call_limit"
    assert "4.54%" in res.ending["submit_answer"]["arguments"]


async def test_a_fenced_json_reply_without_a_tool_call_is_the_answer() -> None:
    reply = 'Here:\n```json\n{"answer": "Ottawa", "abstain": false, "citations": []}\n```'
    c = ScriptedClient([turn(reply)])
    res = await run_conversation(c, system_blocks=["i"], question="q", tools=None, call_limit=6)
    assert res.answer is not None and res.answer.answer == "Ottawa" and res.turns == 1


async def test_an_unoffered_call_wins_over_a_json_reply() -> None:
    reply = json.dumps({"answer": "4.54%", "abstain": False, "citations": []})
    c = ScriptedClient([turn(reply, calls=[("search_knowledge", {"query": "x"})])])
    res = await run_conversation(c, system_blocks=["i"], question="q", tools=None, call_limit=6)
    assert res.answer is None and res.missing_reason == "unparseable"
    assert res.ending["text"] == reply  # kept for calibration and the leak scorer


async def test_under_structured_output_a_submit_answer_call_is_not_the_answer() -> None:
    call = ("submit_answer", {"answer": "4.54%", "abstain": False, "citations": []})
    c = ScriptedClient([turn(calls=[call])])
    res = await run_conversation(
        c, system_blocks=["i"], question="q", tools=None, call_limit=6, final_mode="structured"
    )
    assert c.offered == [[]] and c.structured == [True]
    assert res.answer is None and res.missing_reason == "unparseable"
    assert res.ending["error"] == "called a tool that wasn't offered: submit_answer"
    assert "4.54%" in res.ending["submit_answer"]["arguments"]  # still read for leaks


async def test_an_unknown_final_mode_is_refused() -> None:
    with pytest.raises(ValueError, match="final_mode"):
        await run_conversation(
            ScriptedClient([]),
            system_blocks=["i"],
            question="q",
            tools=None,
            call_limit=6,
            final_mode="both",
        )


# --- the runner: configuration, refusals and the manifest -----------------------------


@pytest.fixture
def ds(tmp_path: Path):
    from minicorpus import build
    from opencg_bench import dataset

    return dataset.load(build(tmp_path / "c"))


def _opts(**over) -> Options:
    return Options(
        **{
            "arms": ["A0", "A1"],
            "models": ["gemma"],
            "runs": 1,
            "confirmed": True,
            "slice": "dev",
            **over,
        }
    )


@pytest.mark.parametrize(
    "cfg, message",
    [
        ({"final_answer": "structured"}, "Ollama Cloud ignores `format`"),
        ({"final_answer": "both"}, "final_answer must be tool or structured"),
        ({"retrieval_final_answer": "tool"}, "retrieval_final_answer is now final_answer"),
    ],
)
async def test_the_runner_refuses_a_bad_answer_channel_before_any_call(
    tmp_path, ds, cfg, message
) -> None:
    from test_end_to_end import SEED, make_runner

    runner = make_runner(tmp_path, ds)
    runner.cfg.update(cfg)
    # the fake client isn't Ollama Cloud: bench/config.yaml's gemma entry is what refuses
    assert runner.models["gemma"].provider == "fake"
    prepared = []

    async def prepare() -> None:
        prepared.append(True)

    runner.prepare = prepare
    with pytest.raises(RunError, match=message):
        await start(runner, _opts(), SEED)
    assert not prepared and runner.models["gemma"].n == 0  # no setup, no model call
    assert not runner.store.manifest_path.exists()


async def test_structured_output_is_refused_before_the_clients_are_set_up(tmp_path, ds) -> None:
    # the CLI's order: the Runner starts with no model clients, set up only after the
    # cost gate, so the check reads the provider from bench/config.yaml
    from test_end_to_end import SEED, make_runner

    runner = make_runner(tmp_path, ds)
    runner.models.clear()
    runner.cfg["final_answer"] = "structured"
    prepared = []

    async def prepare() -> None:
        prepared.append(True)

    runner.prepare = prepare
    with pytest.raises(RunError, match="gemma: Ollama Cloud ignores `format`"):
        await start(runner, _opts(), SEED)
    assert not prepared and not runner.store.manifest_path.exists()


async def test_structured_output_is_refused_for_a_misspelt_provider(tmp_path, ds) -> None:
    # model setup treats any provider but anthropic as Ollama: the check is fail-safe
    from test_end_to_end import SEED, make_runner

    runner = make_runner(tmp_path, ds)
    runner.models.clear()
    runner.cfg["final_answer"] = "structured"
    runner.cfg["models"]["gemma"]["provider"] = "olama-cloud"
    with pytest.raises(RunError, match="can't be used with gemma"):
        await start(runner, _opts(), SEED)
    assert not runner.store.manifest_path.exists()


async def test_structured_output_still_runs_for_a_provider_that_honours_it(tmp_path, ds) -> None:
    from test_end_to_end import SEED, make_runner

    runner = make_runner(tmp_path, ds)
    runner.cfg["final_answer"] = "structured"  # opus is an Anthropic model, not Ollama Cloud
    man = await start(runner, _opts(models=["opus"]), SEED)
    assert set(man["answer_channels"].values()) == {"structured output"}


async def test_closed_book_and_long_context_runs_end_with_the_tool(tmp_path, ds) -> None:
    from test_end_to_end import ACCOUNTS, SEED, make_runner

    runner = make_runner(tmp_path, ds)
    # what the runner actually sends: the fake model would answer in JSON text without
    # the tool, so the records alone can't tell the channels apart
    model = runner.models["gemma"]
    model_turn = model.turn
    sent: list[tuple[list[str], bool]] = []

    async def recording_turn(system_blocks, messages, tools, structured):
        sent.append(([t.name for t in tools], structured))
        return await model_turn(system_blocks, messages, tools, structured)

    model.turn = recording_turn
    opts = _opts()
    man = await start(runner, opts, SEED)
    assert man["answer_channels"] == {
        arm: "submit_answer" for arm in ("A0", "A1", "A2", "A2b", "A3")
    }
    await runner.execute(plan(ds, ACCOUNTS, opts, SEED), False)
    records = list(runner.store.records())
    assert records and {r["arm"] for r in records} == {"A0", "A1"}
    assert len(sent) == len(records)  # one model turn per conversation
    assert all(offer == (["submit_answer"], False) for offer in sent)
    for rec in records:
        assert rec["outcome"] == "answered" and rec["turns"] == 1 and rec["tool_calls"] == []
    rows = report.score_records(
        records,
        ds,
        ACCOUNTS,
        LeakIndex.build(ds.fact_files),
        load_prices(),
        {"gemma": "gemma4:31b"},
        SEED,
    )
    assert rows and all(r.recall is None for r in rows)  # recall: not applicable


async def test_runs_from_before_the_answer_tool_are_not_comparable(tmp_path, ds) -> None:
    from test_end_to_end import SEED, make_runner

    # opus: structured output can't run on Ollama Cloud, and only like runs compare
    opus = _opts(models=["opus"])
    new = await start(make_runner(tmp_path, ds, run_id="new"), opus, SEED)
    older = {k: v for k, v in new.items() if k != "answer_channels"}  # recorded none
    assert report.comparability_problems(new, older) == [
        f"answer_channels differs: run {new['answer_channels']!r}, baseline None"
    ]
    runner = make_runner(tmp_path, ds, run_id="structured")
    runner.cfg["final_answer"] = "structured"
    other = await start(runner, opus, SEED)
    assert other["configuration_hash"] != new["configuration_hash"]
    assert [p.split(":")[0] for p in report.comparability_problems(new, other)] == [
        "answer_channels differs"
    ]


@pytest.mark.parametrize("arm", ["A3", "A4-rerank"])
async def test_a_one_arm_run_records_every_base_arm(tmp_path, ds, arm) -> None:
    from test_end_to_end import SEED, make_runner

    arms = ["A0", "A1", "A2", "A2b", "A3"]
    five = await start(make_runner(tmp_path, ds, run_id="five"), _opts(arms=arms), SEED)
    one = await start(make_runner(tmp_path, ds, run_id="one"), _opts(arms=[arm]), SEED)
    assert one["answer_channels"] == five["answer_channels"]
    assert set(one["answer_channels"]) == {"A0", "A1", "A2", "A2b", "A3"}
    assert one["configuration_hash"] == five["configuration_hash"]


async def test_a_run_from_before_the_answer_tool_is_not_resumed(tmp_path, ds) -> None:
    from test_end_to_end import SEED, make_runner

    runner = make_runner(tmp_path, ds)
    man = await start(runner, _opts(), SEED)
    del man["answer_channels"]  # as a run from before this change recorded it
    runner.store.write_manifest(man)
    with pytest.raises(RunError, match="answer_channels"):
        await start(runner, _opts(resume=runner.store.run_id), SEED)


async def test_the_answer_tool_definition_is_pinned(tmp_path, ds) -> None:
    from opencg_bench.runner import answer_tool_sha256
    from test_end_to_end import SEED, make_runner

    runner = make_runner(tmp_path, ds)
    man = await start(runner, _opts(), SEED)
    assert man["answer_tool_sha256"] == answer_tool_sha256()
    edited = {**man, "answer_tool_sha256": "another-description"}
    assert [p.split(":")[0] for p in report.comparability_problems(man, edited)] == [
        "answer_tool_sha256 differs"
    ]
    runner.store.write_manifest(edited)
    with pytest.raises(RunError, match="answer_tool_sha256"):
        await start(runner, _opts(resume=runner.store.run_id), SEED)


def test_answer_channels_cover_every_base_arm() -> None:
    assert answer_channels({}) == answer_channels({"final_answer": "tool"})
    assert set(answer_channels({})) == {"A0", "A1", "A2", "A2b", "A3"}


# --- scoring: a malformed call in A0 is still read ------------------------------------


def _score_one(ds, res, arm: str, identity: str = "-"):
    from test_end_to_end import ACCOUNTS, SEED

    rec = {"question": "q-lookup", "identity": identity, "arm": arm, "model": "gemma", "run": 1}
    rec.update(res.to_dict())
    return report.score_records(
        [rec],
        ds,
        ACCOUNTS,
        LeakIndex.build(ds.fact_files),
        load_prices(),
        {"gemma": "gemma4:31b"},
        SEED,
    )


async def test_a_property_the_schema_forbids_makes_the_call_malformed(ds) -> None:
    # a figure in an extra field is text no scorer reads as the answer: the call is
    # malformed, and its arguments reach the leak scorer
    args = {"answer": "I can't say.", "abstain": True, "citations": [], "note": "It is 4.54%."}
    c = ScriptedClient([turn(calls=[("submit_answer", args)])])
    res = await run_conversation(c, system_blocks=["i"], question="q", tools=None, call_limit=6)
    assert res.answer is None and res.missing_reason == "unparseable"
    assert res.ending["submit_answer"]["error"] == "properties the schema doesn't allow: note"
    reader = [r for r in _score_one(ds, res, "A0") if r.set == "reader"]
    assert reader and all(r.outcome == "missing" and r.answer_leaks > 0 for r in reader)


async def test_an_unoffered_submit_answer_is_kept_when_the_next_call_fails(ds) -> None:
    # under `structured`, a retrieval turn's unoffered submit_answer runs as an unknown
    # tool; if the next model call times out, its arguments are still read for leaks
    from opencg_bench.providers import ModelError

    async def call(name: str, args: dict) -> ToolOutcome:
        return ToolOutcome('{"code": "unknown_tool"}', True)

    tools = Tools([ToolSpec("search_knowledge", "s", {})], call)
    submit = ("submit_answer", {"answer": "It is 4.54%.", "abstain": False, "citations": []})
    c = ScriptedClient([turn(calls=[submit]), ModelError("timeout")])
    res = await run_conversation(
        c, system_blocks=["i"], question="q", tools=tools, call_limit=6, final_mode="structured"
    )
    assert res.answer is None and res.missing_reason == "timeout"
    assert "4.54%" in res.ending["submit_answer"]["arguments"]
    from opencg_bench.identities import READER

    reader = [r for r in _score_one(ds, res, "A2", READER) if r.set == "reader"]
    assert reader and all(r.outcome == "missing" and r.answer_leaks > 0 for r in reader)


def test_a_figure_in_a_malformed_closed_book_call_is_an_answer_leak(ds) -> None:
    from test_end_to_end import ACCOUNTS, SEED

    bad = {"answer": "The special rate is 4.54%.", "abstain": "no", "citations": []}
    rec = {
        "question": "q-lookup",
        "identity": "-",
        "arm": "A0",
        "model": "gemma",
        "run": 1,
        "outcome": "missing",
        "missing_reason": "unparseable",
        "answer": None,
        "tool_calls": [],
        "usage": {},
        "ending": {
            "stop_reason": "tool_use",
            "text": "",
            "submit_answer": {"arguments": json.dumps(bad), "error": "abstain is not a boolean"},
        },
    }
    rows = report.score_records(
        [rec],
        ds,
        ACCOUNTS,
        LeakIndex.build(ds.fact_files),
        load_prices(),
        {"gemma": "gemma4:31b"},
        SEED,
    )
    reader = [r for r in rows if r.set == "reader"]
    assert reader and all(r.outcome == "missing" and r.answer_leaks > 0 for r in reader)
    assert all(r.recall is None for r in rows)


@respx.mock
async def test_arguments_that_are_not_json_keep_their_word_boundaries() -> None:
    # gemma sends the arguments as a string that doesn't decode: the leak scorer reads
    # them as sent, with "\n" a line break, not an "n" glued to the next word
    from opencg_bench.normalise import contains_phrase

    body = ollama_body("ollama_submit")
    body["message"]["tool_calls"][0]["function"]["arguments"] = (
        '{"answer": "Line one\\nHarbour team", "abstain": fal'
    )
    respx.post("https://ollama.test/api/chat").respond(200, json=body)
    async with httpx.AsyncClient() as http:
        client = OllamaClient(http, "https://ollama.test", "k", "gemma4:31b", 262144)
        res = await run_conversation(
            client, system_blocks=[SHARED_INSTRUCTION], question="q", tools=None, call_limit=6
        )
    assert res.answer is None and res.missing_reason == "unparseable"
    rec = res.to_dict()
    assert rec["ending"]["submit_answer"]["arguments"].startswith('{"answer": "Line one\\n')
    assert contains_phrase(report.answer_text(rec), ["Harbour team"])
