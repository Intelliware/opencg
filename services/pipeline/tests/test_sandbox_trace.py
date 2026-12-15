"""Retrieval explanations and graph context in the sandbox trace (add-answer-sandbox tasks 10.2-10.6)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from authfakes import FakeOpa
from graphfakes import FakeGraphStore
from opencg_pipeline.sandbox.graph_context import (
    MAX_EDGES,
    MAX_NODES,
    GraphContext,
    Linked,
    LinkedConcept,
    LinkedEdge,
    TraversalResult,
)
from opencg_pipeline.sandbox.loop import ToolOutcome, run_question
from opencg_pipeline.sandbox.tools import offered_tools
from opencg_shared import ContextFragment
from opencg_shared.config import SandboxCfg
from opencg_shared.types import (
    FragmentExplanation,
    RetrievalExplanation,
    RetrievalFunnel,
    SandboxFragment,
)
from sandboxfakes import ScriptedChat, call, reply
from test_sandbox_route import Setup, _hit, events

CONF = "confidential:legal"


def _of(evts, name):
    return [p for n, p in evts if n == name]


def _names(evts):
    return [n for n, _ in evts]


# --- the loop, with scripted tools ------------------------------------------------------


def _frag(eid: str) -> ContextFragment:
    return ContextFragment(
        entity_id=eid,
        source="git",
        source_uri=f"git://{eid}",
        title=eid.upper(),
        text=f"text of {eid}",
        score=1.0,
        tokens=4,
    )


def _explanation(*eids: str) -> RetrievalExplanation:
    return RetrievalExplanation(
        fragments=[
            FragmentExplanation(
                label="", entity_id=e, final_rank=i, dense_rank=i, fused_score=0.03, tokens=4
            )
            for i, e in enumerate(eids, start=1)
        ],
        funnel=RetrievalFunnel(dense=len(eids), lexical=0, fused=len(eids), returned=len(eids)),
    )


def _retrieval(*eids: str) -> ToolOutcome:
    return ToolOutcome(ok=True, fragments=[_frag(e) for e in eids], explanation=_explanation(*eids))


def _traversal(start: str, depth: int, nodes: list[str], edges=()) -> ToolOutcome:
    return ToolOutcome(
        ok=True,
        content="{}",
        traversal=TraversalResult(
            start_concept_id=start,
            depth=depth,
            nodes=[{"concept_id": n, "name": n.title(), "symbol_kind": None} for n in nodes],
            edges=[
                {
                    "edge_id": e,
                    "from_concept_id": a,
                    "to_concept_id": b,
                    "type": "depends_on",
                    "state": "confirmed",
                }
                for e, a, b in edges
            ],
        ),
    )


class Tools:
    def __init__(self, *results: ToolOutcome) -> None:
        self.results = list(results)

    async def __call__(self, name: str, args: dict[str, Any]) -> ToolOutcome:
        return self.results.pop(0)


async def _run(chat, tools, lookup=None) -> list[tuple[str, dict]]:
    return [
        (name, payload.model_dump())
        async for name, payload in run_question(
            chat=chat,
            tools=offered_tools(),
            run_tool=tools,
            question="What is Amber?",
            history=[],
            sandbox_cfg=SandboxCfg(),
            correlation_id="sbx-1",
            tenant="default",
            think=False,
            graph_lookup=lookup,
        )
    ]


def _linked(*concepts: tuple[str, list[str]], edges=()) -> Linked:
    return Linked(
        concepts=[LinkedConcept(c, c.title(), None, ents) for c, ents in concepts],
        edges=[LinkedEdge(e, a, b, "depends_on") for e, a, b in edges],
    )


@pytest.mark.asyncio
async def test_the_explanation_is_in_the_trace_by_label_and_not_in_what_the_model_sees():
    chat = ScriptedChat(
        reply(calls=[call("retrieve_for_context", {"query": "amber"})]), reply("Done [F2].")
    )
    evts = await _run(chat, Tools(_retrieval("a", "b")))
    result = _of(evts, "tool_result")[0]
    explanation = result["explanation"]
    assert [(f["label"], f["entity_id"]) for f in explanation["fragments"]] == [
        ("F1", "a"),
        ("F2", "b"),
    ]
    assert explanation["funnel"]["returned"] == 2
    assert "dense_rank" not in result["content"] and "funnel" not in result["content"]
    for context in _of(evts, "context"):
        assert "funnel" not in json.dumps(context) and "fused_score" not in json.dumps(context)
    # What the model received is the plain tool text.
    assert "funnel" not in json.dumps(chat.calls[1]["messages"])


@pytest.mark.asyncio
async def test_a_refetched_fragment_keeps_its_first_label_in_the_explanation():
    chat = ScriptedChat(
        reply(calls=[call("retrieve_for_context", {"query": "1"})]),
        reply(calls=[call("retrieve_for_context", {"query": "2"})]),
        reply("Done [F1]."),
    )
    evts = await _run(chat, Tools(_retrieval("a"), _retrieval("b", "a")))
    second = _of(evts, "tool_result")[1]["explanation"]
    assert [(f["label"], f["entity_id"]) for f in second["fragments"]] == [("F2", "b"), ("F1", "a")]


@pytest.mark.asyncio
async def test_two_tool_calls_and_an_answer_are_three_model_calls():
    chat = ScriptedChat(
        reply(calls=[call("retrieve_for_context", {"query": "amber"})]),
        reply(calls=[call("traverse_graph", {"concept_id": "fee"})]),
        reply("Done [F1]."),
    )
    lookup_calls: list[tuple[list[str], list[str]]] = []

    async def lookup(entity_ids, known):
        lookup_calls.append((entity_ids, known))
        return _linked(("wire", ["a"]))

    evts = await _run(
        chat, Tools(_retrieval("a"), _traversal("fee", 1, ["fee", "tax"])), lookup=lookup
    )
    assert len(chat.calls) == 3
    assert _of(evts, "model_turn")[-1]["tools_offered"] is True
    assert len(_of(evts, "graph_context")) == 2
    # Lookups go through the caller's entitled lookup once per tool call.
    assert lookup_calls == [(["a"], []), (["a"], ["fee", "tax"])]


@pytest.mark.asyncio
async def test_graph_context_follows_each_tool_result_and_is_cumulative():
    chat = ScriptedChat(
        reply(calls=[call("retrieve_for_context", {"query": "amber"})]),
        reply(calls=[call("traverse_graph", {"concept_id": "fee"})]),
        reply("Done [F1]."),
    )

    async def lookup(entity_ids, known):
        return _linked(("wire", ["a"]), ("tax", ["a"]), edges=[("e1", "wire", "tax")])

    evts = await _run(
        chat,
        Tools(_retrieval("a"), _traversal("fee", 2, ["fee", "tax"], edges=[("e2", "fee", "tax")])),
        lookup=lookup,
    )
    names = _names(evts)
    first, second = (i for i, n in enumerate(names) if n == "graph_context")
    assert names[first - 1] == "tool_result" and names[second - 1] == "tool_result"

    one, two = _of(evts, "graph_context")
    assert [(n["concept_id"], n["role"], n["fragments"]) for n in one["nodes"]] == [
        ("wire", "linked", ["F1"]),
        ("tax", "linked", ["F1"]),
    ]
    assert [e["edge_id"] for e in one["edges"]] == ["e1"]
    # The second event keeps the first's concepts; `tax` is now used, not linked.
    by_id = {n["concept_id"]: n for n in two["nodes"]}
    assert [n["role"] for n in two["nodes"]] == ["used", "used", "linked"]
    assert by_id["tax"]["call_id"] == "c2" and by_id["tax"]["start_concept_id"] == "fee"
    assert by_id["tax"]["depth"] == 2
    assert by_id["wire"]["fragments"] == ["F1"]
    assert {e["edge_id"]: e["role"] for e in two["edges"]} == {"e2": "used", "e1": "linked"}
    assert all(e["confirmed"] for e in two["edges"])


@pytest.mark.asyncio
async def test_no_node_has_the_retrieval_role_and_a_node_has_one_role():
    chat = ScriptedChat(
        reply(calls=[call("traverse_graph", {"concept_id": "fee"})]),
        reply(calls=[call("retrieve_for_context", {"query": "amber"})]),
        reply("Done."),
    )

    async def lookup(entity_ids, known):
        return _linked(("fee", ["a"]), ("wire", ["a"]))

    evts = await _run(chat, Tools(_traversal("fee", 1, ["fee"]), _retrieval("a")), lookup=lookup)
    for graph in _of(evts, "graph_context"):
        ids = [n["concept_id"] for n in graph["nodes"]]
        assert len(ids) == len(set(ids))
        assert "retrieval" not in {n["role"] for n in graph["nodes"]}
    last = _of(evts, "graph_context")[-1]
    assert [(n["concept_id"], n["role"]) for n in last["nodes"]] == [
        ("fee", "used"),
        ("wire", "linked"),
    ]


@pytest.mark.asyncio
async def test_no_graph_context_for_a_failed_or_empty_call():
    chat = ScriptedChat(
        reply(calls=[call("retrieve_for_context", {"query": "a"})]),
        reply(calls=[call("traverse_graph", {"concept_id": "x"})]),
        reply("Nothing."),
    )
    evts = await _run(
        chat,
        Tools(
            ToolOutcome(ok=True, fragments=[]),
            ToolOutcome(ok=False, error_code="concept_not_found", content="Error"),
        ),
    )
    assert _of(evts, "graph_context") == []


@pytest.mark.asyncio
async def test_a_failing_lookup_does_not_end_the_question():
    chat = ScriptedChat(
        reply(calls=[call("retrieve_for_context", {"query": "a"})]), reply("Done [F1].")
    )

    async def lookup(entity_ids, known):
        raise RuntimeError("db down")

    evts = await _run(chat, Tools(_retrieval("a")), lookup=lookup)
    assert _of(evts, "graph_context")[0]["nodes"] == []
    assert _names(evts)[-1] == "answer"


# --- caps -------------------------------------------------------------------------------


def _fragment(label: str, eid: str) -> SandboxFragment:
    return SandboxFragment(**_frag(eid).model_dump(), label=label)


@pytest.mark.asyncio
async def test_120_linked_concepts_are_capped_at_40_with_the_rest_counted():
    ids = [f"c{i:03d}" for i in range(120)]
    edges = [(f"e{i:03d}", ids[i], ids[i + 1]) for i in range(119)]

    async def lookup(entity_ids, known):
        return _linked(*[(c, ["a"]) for c in ids], edges=edges)

    ctx = GraphContext(lookup)
    event = await ctx.add(call_id="c1", fragments=[_fragment("F1", "a")], traversal=None)
    assert len(event.nodes) == MAX_NODES == 40
    assert event.omitted_nodes == 80
    assert [n.concept_id for n in event.nodes] == ids[:40]
    # Only edges between shown nodes are drawn; the 80 that touch a hidden node are counted.
    assert len(event.edges) == 39
    assert event.omitted_edges == 119 - 39


@pytest.mark.asyncio
async def test_used_nodes_come_first_and_edges_are_capped_at_80():
    used = [f"u{i}" for i in range(5)]
    linked = [f"l{i}" for i in range(60)]
    used_edges = [(f"ue{i}", used[i % 5], used[(i + 1) % 5]) for i in range(5)]
    linked_edges = [(f"le{i}", linked[i % 40], linked[(i + 1) % 40]) for i in range(200)]

    async def lookup(entity_ids, known):
        return _linked(*[(c, ["a"]) for c in linked], edges=linked_edges)

    ctx = GraphContext(lookup)
    traversal = TraversalResult(
        "u0",
        1,
        [{"concept_id": u, "name": u, "symbol_kind": None} for u in used],
        [
            {
                "edge_id": e,
                "from_concept_id": a,
                "to_concept_id": b,
                "type": "t",
                "state": "confirmed",
            }
            for e, a, b in used_edges
        ],
    )
    event = await ctx.add(call_id="c1", fragments=[_fragment("F1", "a")], traversal=traversal)
    assert [n.role for n in event.nodes] == ["used"] * 5 + ["linked"] * 35
    assert len(event.edges) == MAX_EDGES == 80
    assert [e.role for e in event.edges[:5]] == ["used"] * 5
    assert event.omitted_edges > 0


# --- the route, with an in-memory graph store -------------------------------------------


def _store() -> FakeGraphStore:
    """`wire` and `fee` are evidenced by public entity `a`; `vault` only by a confidential one."""
    store = FakeGraphStore()
    store.add_entity("a")
    store.add_entity("secret", CONF)
    for concept_id, name, entity in (
        ("wire", "Wire transfer", "a"),
        ("fee", "Fee schedule", "a"),
        ("vault", "Vault codes", "secret"),
    ):
        store.add_concept(concept_id, name, state="confirmed", source_entity_id=entity)
        store.add_source(concept_id, entity)
    store.add_edge("e-fee", "wire", "fee", evidence=[("a", 0.9)], state="confirmed")
    store.add_edge("e-vault", "wire", "vault", evidence=[("secret", 0.9)], state="confirmed")
    return store


def _retrieval_script():
    return (
        reply(calls=[call("retrieve_for_context", {"query": "amber"})]),
        reply(calls=[call("traverse_graph", {"concept_id": "wire", "depth": 1})]),
        reply("Wire transfers use fees [F1]."),
    )


def _setup(opa: FakeOpa | None = None) -> Setup:
    return Setup(
        *_retrieval_script(),
        hits=[_hit("a"), _hit("secret", CONF, score=9.0)],
        graph=_store(),
        opa=opa,
    )


def test_a_reader_never_gets_a_concept_or_edge_whose_only_evidence_is_confidential():
    s = _setup(FakeOpa(deny_classifications={CONF}))
    resp = s.ask()
    evts = events(resp)
    graphs = _of(evts, "graph_context")
    assert len(graphs) == 2
    for text in ("vault", "Vault codes", "e-vault", "secret"):
        assert text not in resp.text
    assert {n["concept_id"] for n in graphs[0]["nodes"]} == {"wire", "fee"}
    assert {n["role"] for n in graphs[0]["nodes"]} == {"linked"}
    assert [e["edge_id"] for e in graphs[0]["edges"]] == ["e-fee"]
    assert {n["concept_id"] for n in graphs[1]["nodes"]} == {"wire", "fee"}
    assert {n["role"] for n in graphs[1]["nodes"]} == {"used"}
    assert [e["role"] for e in graphs[1]["edges"]] == ["used"]
    assert [(n["call_id"], n["depth"], n["start_concept_id"]) for n in graphs[1]["nodes"]] == [
        ("c2", 1, "wire"),
        ("c2", 1, "wire"),
    ]


def test_a_caller_who_may_read_the_confidential_entity_sees_the_concept():
    s = _setup()
    graphs = _of(events(s.ask()), "graph_context")
    assert "vault" in {n["concept_id"] for n in graphs[0]["nodes"]}
    assert "e-vault" in {e["edge_id"] for e in graphs[0]["edges"]}


def test_the_trace_has_the_explanation_and_the_graph_in_order_with_three_model_calls():
    s = _setup(FakeOpa(deny_classifications={CONF}, deny_actions={"audit.search"}))
    evts = events(s.ask())
    assert _names(evts) == [
        "start",
        "context",
        "model_turn",
        "tool_call",
        "tool_result",
        "graph_context",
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
    assert len(s.chat.calls) == 3
    result = _of(evts, "tool_result")[0]
    (frag,) = result["explanation"]["fragments"]
    assert (frag["label"], frag["entity_id"], frag["final_rank"]) == ("F1", "a", 1)
    # A reader's funnel has no entitlement step, though a hidden candidate was removed.
    assert result["explanation"]["funnel"]["entitlement_removed"] is None
    assert result["explanation"]["funnel"]["fused"] == 1
    assert _of(evts, "tool_result")[1]["explanation"] is None
    assert "funnel" not in json.dumps(_of(evts, "context"))


def test_an_admin_trace_carries_the_entitlement_step():
    s = _setup(FakeOpa(deny_classifications={CONF}))
    explanation = _of(events(s.ask()), "tool_result")[0]["explanation"]
    assert explanation["funnel"]["entitlement_removed"] == 1


@pytest.mark.asyncio
async def test_chat_labels_nodes_and_records_a_path_without_agent_steps():
    chat = ScriptedChat(
        reply(calls=[call("traverse_graph", {"concept_id": "fee"})]),
        reply(calls=[call("retrieve_for_context", {"query": "amber"})]),
        reply("Done [F1]."),
    )
    evts = await _run(chat, Tools(_traversal("fee", 1, ["fee", "tax"]), _retrieval("a")))
    first, second = _of(evts, "graph_context")
    assert [(n["label"], n["first_step"]) for n in first["nodes"]] == [("N1", None), ("N2", None)]
    assert [(v["kind"], v["label"], v["call_id"], v["step"]) for v in second["path"]] == [
        ("node", "N1", "c1", None),
        ("node", "N2", "c1", None),
        ("fragment", "F1", "c2", None),
    ]
