from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
import respx
from opencg_bench.arms import DenseSearch, Hit, base_arm, is_valid_arm
from opencg_bench.runner import Options, RunError, start
from opencg_bench.stack import QdrantSearch


@pytest.mark.parametrize("arm", ["A4", "A4-rerank", "A5-graph", "A12-x.y"])
def test_later_arms_are_a3_against_a_later_stack(arm) -> None:
    assert is_valid_arm(arm) and base_arm(arm) == "A3"


@pytest.mark.parametrize("arm", ["A9x", "B1", "A3-x", "A", "a4"])
def test_unknown_arms_are_refused(arm) -> None:
    assert not is_valid_arm(arm)
    with pytest.raises(ValueError, match="unknown arm"):
        base_arm(arm)


async def test_start_refuses_an_unknown_arm_before_anything_else(tmp_path: Path) -> None:
    from minicorpus import build
    from opencg_bench import dataset
    from test_end_to_end import SEED, make_runner

    ds = dataset.load(build(tmp_path / "c"))
    runner = make_runner(tmp_path, ds)
    with pytest.raises(RunError, match="unknown arm"):
        await start(runner, Options(arms=["A3", "Z9"], models=["opus"]), SEED)


def dense(seen: list, default_top_k=20, default_token_budget=4000):
    async def embed(text):
        return [0.0], 1

    async def search(vector, limit, classes):
        seen.append(limit)
        return [
            Hit(
                f"e{i}",
                1.0 - i / 100,
                {"text": "x" * 40, "source_uri": f"u{i}", "classification": "internal"},
            )
            for i in range(60)
        ]

    async def live(ids):
        return set(ids)

    return DenseSearch(embed, search, live, 0.25, None, default_top_k, default_token_budget)


async def test_defaults_come_from_configuration() -> None:
    seen: list = []
    out = await dense(seen, default_top_k=7, default_token_budget=50).run({"query": "q"})
    assert seen == [14]  # overfetch of the configured top_k
    assert len(json.loads(out.text)["fragments"]) == 5  # 10 tokens each into a 50 budget


async def test_zero_falls_back_to_the_default_like_opencg() -> None:
    seen: list = []
    await dense(seen).run({"query": "q", "top_k": 0, "token_budget": 0})
    assert seen == [40]


@pytest.mark.parametrize("bad", [None, "ten", 2.5, True, [3]])
async def test_null_or_non_integer_arguments_are_invalid(bad) -> None:
    out = await dense([]).run({"query": "q", "top_k": bad})
    assert out.is_error and json.loads(out.text)["code"] == "invalid_arguments"


async def test_numeric_strings_are_coerced_like_the_request_model() -> None:
    seen: list = []
    await dense(seen).run({"query": "q", "top_k": "5"})
    assert seen == [10]


@respx.mock
async def test_qdrant_search_applies_the_collection_prefix() -> None:
    respx.get("http://q.test/collections").respond(
        200,
        json={
            "result": {
                "collections": [
                    {"name": "default__git"},
                    {"name": "other_collection"},
                    {"name": "default__web"},
                ]
            }
        },
    )
    git = respx.post("http://q.test/collections/default__git/points/query").respond(
        200, json={"result": {"points": [{"id": "a", "score": 0.9, "payload": {"text": "g"}}]}}
    )
    web = respx.post("http://q.test/collections/default__web/points/query").respond(
        200, json={"result": {"points": [{"id": "b", "score": 0.95, "payload": {"text": "w"}}]}}
    )
    other = respx.post("http://q.test/collections/other_collection/points/query")
    async with httpx.AsyncClient() as http:
        hits = await QdrantSearch(http, "http://q.test", "default__")([0.1], 5, ["public"])
    assert [h.entity_id for h in hits] == ["b", "a"]
    assert git.called and web.called and not other.called
    body = json.loads(git.calls[0].request.content)
    assert body["filter"] == {"must": [{"key": "classification", "match": {"any": ["public"]}}]}
    assert body["limit"] == 5 and body["with_payload"] is True


async def test_zero_is_counted_out_of_bounds_and_then_defaulted() -> None:
    seen: list = []
    s = dense(seen)
    out = await s.run({"query": "q", "top_k": 0})
    assert out.record["out_of_bounds"] is True and s.out_of_bounds == 1
    assert seen == [40]  # the default was used for the search
    out = await s.run({"query": "q", "token_budget": 0})
    assert out.record["out_of_bounds"] is True and s.out_of_bounds == 2


async def test_a_negative_top_k_is_a_tool_error_not_a_crash() -> None:
    seen: list = []
    s = dense(seen)
    out = await s.run({"query": "q", "top_k": -5})
    assert out.is_error and json.loads(out.text)["code"] == "pipeline_error"
    assert out.record["out_of_bounds"] is True and seen == []  # Qdrant never asked


async def test_qdrant_refusing_the_query_is_a_tool_error() -> None:
    req = httpx.Request("POST", "http://q.test")

    async def embed(text):
        return [0.0], 1

    async def search(vector, limit, classes):
        raise httpx.HTTPStatusError("bad", request=req, response=httpx.Response(400, request=req))

    async def live(ids):
        return set(ids)

    out = await DenseSearch(embed, search, live, 0.25).run({"query": "q"})
    assert out.is_error and "refused: 400" in out.text


async def test_a3_records_out_of_bounds_retrieval_calls() -> None:
    from opencg_bench.arms import mcp_tools

    async def call_tool(name, args):
        return json.dumps({"fragments": [], "correlation_id": None}), False

    listed = [
        {"name": "opencg/retrieve_for_context", "description": "r", "inputSchema": {}},
        {"name": "opencg/search", "description": "stub", "inputSchema": {}},
    ]
    tools = mcp_tools(listed, call_tool, None)
    out = await tools.call("opencg__retrieve_for_context", {"query": "q", "top_k": 500})
    assert out.record["out_of_bounds"] is True
    out = await tools.call("opencg__retrieve_for_context", {"query": "q"})
    assert out.record["out_of_bounds"] is False
    out = await tools.call("opencg__search", {"query": "q", "top_k": 500})
    assert "out_of_bounds" not in out.record  # only retrieve_for_context has these bounds
