"""A2 follows the live server's retrieve_for_context schema; A3 reads usage from _meta."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
import respx
from fakes import ScriptedClient, answer_turn, turn
from opencg_bench.agent import run_conversation
from opencg_bench.arms import (
    RETRIEVAL_INPUT_SCHEMA,
    DenseSearch,
    Hit,
    dense_tools,
    filter_keys,
    mcp_tools,
)
from opencg_bench.report import _retrieval_tokens
from opencg_bench.runner import Options, RunError, retrieval_schema, start
from opencg_bench.stack import QdrantSearch
from test_end_to_end import SEED, FakeStack, hypotheses_file, inputs, make_runner

# improve-retrieval-basics: filters is a closed object, and unknown keys are refused
CLOSED_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {"type": "string", "description": "Natural language query."},
        "top_k": {"type": "integer", "minimum": 1, "maximum": 200, "default": 20},
        "token_budget": {"type": "integer", "minimum": 100, "default": 4000},
        "filters": {
            "type": "object",
            "description": "Narrow the search. Each key takes one value or a list; access "
            "control still applies.",
            "properties": {
                "source": {
                    "oneOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]
                },
                "classification": {
                    "oneOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]
                },
            },
            "additionalProperties": False,
        },
    },
    "required": ["query"],
    "additionalProperties": False,
}


def _dense(seen: list) -> DenseSearch:
    async def embed(text):
        return [0.0], 3

    async def search(vector, limit, classes, filters=None):
        seen.append(filters)
        return [Hit("e1", 0.9, {"source_uri": "git://opencg-corpus-x/a.md", "text": "t"})]

    async def live(ids):
        return set(ids)

    return DenseSearch(embed, search, live, 0.25)


def test_filter_keys_follow_the_schema() -> None:
    assert filter_keys(RETRIEVAL_INPUT_SCHEMA) is None  # today's build: open, ignored
    assert filter_keys(CLOSED_SCHEMA) == ("classification", "source")
    assert filter_keys({"type": "object"}) is None


async def test_a2_offers_the_live_schema_word_for_word() -> None:
    tools = dense_tools(_dense([]), CLOSED_SCHEMA)
    assert tools.specs[0].name == "search_knowledge"
    assert tools.specs[0].input_schema == CLOSED_SCHEMA
    assert dense_tools(_dense([])).specs[0].input_schema == RETRIEVAL_INPUT_SCHEMA


async def test_a2_on_a_closed_schema_refuses_unknown_filters_and_applies_known_ones() -> None:
    seen: list = []
    tools = dense_tools(_dense(seen), CLOSED_SCHEMA)
    out = await tools.call("search_knowledge", {"query": "q", "filters": {"region": "west"}})
    assert out.is_error and json.loads(out.text)["code"] == "invalid_arguments"
    assert "unknown filter" in json.loads(out.text)["message"] and seen == []  # never searched
    bad = await tools.call("search_knowledge", {"query": "q", "filters": {"source": []}})
    assert bad.is_error and seen == []
    ok = await tools.call(
        "search_knowledge", {"query": "q", "filters": {"classification": "public"}}
    )
    assert not ok.is_error and seen == [{"classification": ["public"]}]
    assert ok.record["args"]["filters"] == {"classification": ["public"]}


async def test_a2_on_an_open_schema_ignores_filters() -> None:
    seen: list = []
    tools = dense_tools(_dense(seen), RETRIEVAL_INPUT_SCHEMA)
    out = await tools.call("search_knowledge", {"query": "q", "filters": {"region": "west"}})
    assert not out.is_error and seen == [None]


async def test_an_unknown_filter_is_a_tool_error_the_conversation_survives() -> None:
    tools = dense_tools(_dense([]), CLOSED_SCHEMA)
    client = ScriptedClient(
        [turn(calls=[("search_knowledge", {"query": "q", "filters": {"x": 1}})]), answer_turn("ok")]
    )
    res = await run_conversation(
        client, system_blocks=["i"], question="q", tools=tools, call_limit=6
    )
    assert res.answer.answer == "ok" and res.missing_reason is None
    assert res.tool_calls[0]["is_error"] is True


@respx.mock
async def test_qdrant_search_applies_filters_beside_a2bs_classes() -> None:
    respx.get("http://q.test/collections").respond(
        200, json={"result": {"collections": [{"name": "default__git"}]}}
    )
    route = respx.post("http://q.test/collections/default__git/points/query").respond(
        200, json={"result": {"points": []}}
    )
    async with httpx.AsyncClient() as http:
        await QdrantSearch(http, "http://q.test")(
            [0.1], 5, ["public", "internal"], {"source": ["git"]}
        )
    body = json.loads(route.calls[0].request.content)
    assert body["filter"] == {
        "must": [
            {"key": "classification", "match": {"any": ["public", "internal"]}},
            {"key": "source", "match": {"any": ["git"]}},
        ]
    }


async def test_a3_reads_usage_from_meta_and_still_from_the_text() -> None:
    usage = {"total_tokens_in": 10, "total_tokens_out": 5}
    listed = [{"name": "opencg/retrieve_for_context", "description": "r", "inputSchema": {}}]

    async def later_build(name, args):
        return json.dumps({"correlation_id": "c", "fragments": []}), False, {"opencg/usage": usage}

    async def earlier_build(name, args):
        return json.dumps({"correlation_id": "c", "fragments": [], "usage": usage}), False

    for call in (later_build, earlier_build):
        tools = mcp_tools(listed, call, None)
        out = await tools.call("opencg__retrieve_for_context", {"query": "q"})
        rec = {
            "tool_calls": [{"name": "opencg__retrieve_for_context", "text": out.text, **out.record}]
        }
        assert _retrieval_tokens(rec) == 15, call.__name__


def test_the_live_schema_must_list_retrieve_for_context() -> None:
    listed = [{"name": "opencg/retrieve_for_context", "inputSchema": CLOSED_SCHEMA}]
    assert retrieval_schema(listed) == CLOSED_SCHEMA
    with pytest.raises(RunError, match="no retrieve_for_context"):
        retrieval_schema([{"name": "opencg/search", "inputSchema": {}}])


class ClosedSchemaStack(FakeStack):
    """A stack running a later openCG build, with the closed filters schema."""

    schema = CLOSED_SCHEMA

    def mcp(self, identity):
        import contextlib

        parent = super().mcp(identity)
        schema = self.schema

        @contextlib.asynccontextmanager
        async def session():
            async with parent as s:
                real = s.list_tools

                async def list_tools():
                    tools = await real()
                    tools[0]["inputSchema"] = schema
                    return tools

                s.list_tools = list_tools
                yield s

        return session()


@pytest.fixture
def ds(tmp_path: Path):
    from minicorpus import build
    from opencg_bench import dataset

    return dataset.load(build(tmp_path / "c"))


async def test_a_run_records_the_live_schema_and_resume_refuses_a_change(tmp_path, ds) -> None:
    stack = ClosedSchemaStack(ds)
    runner = make_runner(tmp_path, ds, stack)
    opts = Options(arms=["A2"], models=["gemma"], runs=1, confirmed=True, slice="all")
    man = await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    assert man["retrieval_schema"] == CLOSED_SCHEMA and runner.retrieval_schema == CLOSED_SCHEMA
    other = ClosedSchemaStack(ds)
    other.schema = RETRIEVAL_INPUT_SCHEMA  # the stack was rebuilt from another commit
    resumed = make_runner(tmp_path, ds, other)
    again = Options(**{**opts.__dict__, "resume": "r1"})
    with pytest.raises(RunError, match="retrieval_schema"):
        await start(resumed, again, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
