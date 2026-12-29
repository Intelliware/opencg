from __future__ import annotations

import importlib.util
import json
from pathlib import Path


def _load_stub_module():
    path = Path(__file__).parents[3] / "tests/smoke/chat_stub/server.py"
    spec = importlib.util.spec_from_file_location("smoke_chat_stub", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_smoke_chat_stub_returns_unique_schema_valid_relationships():
    module = _load_stub_module()

    content = json.loads(module.build_content("Smoke run: run-123"))

    assert [item["name"] for item in content["concepts"]] == [
        "Smoke catalogue run-123",
        "Context windows run-123",
    ]
    assert content["relations"] == [
        {
            "from": "Smoke catalogue run-123",
            "relation": "related_to",
            "to": "Context windows run-123",
            "evidence_span": "The openCG catalogue is related to context windows.",
            "confidence": 0.99,
        },
        {
            "from": "Context windows run-123",
            "relation": "derived_from",
            "to": "Smoke catalogue run-123",
            "evidence_span": "retrieval supplies only the evidence needed",
            "confidence": 0.9,
        },
    ]


def test_smoke_chat_stub_scripts_the_sandbox_exchange():
    module = _load_stub_module()
    tools = [{"type": "function", "function": {"name": "retrieve_for_context"}}]
    first = module.sandbox_message(
        {"tools": tools, "messages": [{"role": "system"}, {"role": "user", "content": "q?"}]}
    )
    assert first["tool_calls"] == [
        {"function": {"name": "retrieve_for_context", "arguments": {"query": "q?"}}}
    ]
    second = module.sandbox_message(
        {
            "tools": tools,
            "messages": [{"role": "user", "content": "q?"}, {"role": "tool", "content": "[F1]"}],
        }
    )
    assert "[F1]" in second["content"]
    # extraction requests offer no tools and keep their JSON reply
    assert module.sandbox_message({"messages": [{"role": "user", "content": "x"}]}) is None


def test_smoke_chat_stub_scripts_the_agent_run():
    module = _load_stub_module()
    tools = [
        {"type": "function", "function": {"name": "retrieve_for_context"}},
        {"type": "function", "function": {"name": "lookup_graph"}},
        {"type": "function", "function": {"name": "submit_report"}},
    ]
    goal = [{"role": "system"}, {"role": "user", "content": "Goal: Find the protocol\n\nInput..."}]

    first = module.agent_message({"tools": tools, "messages": goal})
    assert first["content"].startswith("PLAN:") and "INTENT:" in first["content"]
    assert first["tool_calls"][0]["function"]["name"] == "lookup_graph"

    second = module.agent_message(
        {"tools": tools, "messages": [*goal, {"role": "tool", "content": "{}"}]}
    )
    assert second["content"].startswith("INTENT:")
    assert second["tool_calls"] == [
        {"function": {"name": "retrieve_for_context", "arguments": {"query": "Find the protocol"}}}
    ]

    third = module.agent_message(
        {"tools": tools, "messages": [*goal, {"role": "tool"}, {"role": "tool"}]}
    )
    (simulated,) = third["tool_calls"]
    assert simulated["function"]["name"] == "simulate_action"
    assert simulated["function"]["arguments"]["agent"] == "smoke-agent"
    assert simulated["function"]["arguments"]["context"] == ["F1"]

    results = [*goal, {"role": "tool"}, {"role": "tool"}, {"role": "tool"}]
    report = module.agent_message({"tools": tools, "messages": results})
    (call,) = report["tool_calls"]
    assert call["function"]["name"] == "submit_report"
    assert call["function"]["arguments"]["findings"][0]["citations"] == ["F1"]
    assert call["function"]["arguments"]["work_items"][0]["context"] == ["F1"]
    # the final, report-only call reports at once; chat requests and extraction are not the agent's
    only = module.agent_message({"tools": tools[-1:], "messages": goal})
    assert only["tool_calls"][0]["function"]["name"] == "submit_report"
    assert module.agent_message({"tools": tools[:2], "messages": goal}) is None
    assert module.agent_message({"messages": goal}) is None


def test_smoke_chat_stub_answers_relationship_inference_with_a_new_cross_chunk_edge():
    from opencg_pipeline.graph.extract import build_prompt as build_extraction_prompt
    from opencg_pipeline.graph.extract import parse_response
    from opencg_pipeline.graph.infer import DocConcept, build_prompt, filter_relations

    module = _load_stub_module()
    vocabulary = ["depends_on", "derived_from", "related_to"]
    concepts = [
        DocConcept("c1", "Context windows run-123-enrich", None, ("ch1", "ch2"), "Smoke run"),
        DocConcept("c2", "Smoke catalogue run-123-enrich", "Private knowledge.", ("ch1", "ch2")),
    ]
    system, user = build_prompt("Smoke enrichment", concepts, vocabulary)
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    assert module.is_inference_request(messages)
    assert not module.is_understanding_request(messages)

    parsed = parse_response(module.build_inference(user))
    assert parsed is not None
    kept = filter_relations(parsed.relations, concepts, vocabulary=vocabulary, min_confidence=0.6)
    assert [(r.from_concept_id, r.relation, r.to_concept_id) for r in kept] == [
        ("c2", "depends_on", "c1")
    ]
    assert len(set(kept[0].chunk_ids)) == 2
    # Not a relation the extraction reply already wrote for the same pair.
    extracted = {r["relation"] for r in json.loads(module.build_content(user))["relations"]}
    assert "depends_on" not in extracted
    # The extractor's own prompt is not mistaken for an inference request.
    extraction_system = build_extraction_prompt("Smoke run: run-123", vocabulary)[0]
    assert not module.is_inference_request([{"role": "system", "content": extraction_system}])


def test_smoke_chat_stub_keeps_the_confidential_copy_in_its_own_kind():
    module = _load_stub_module()

    public = json.loads(module.build_content("Smoke run: run-123"))
    legal = json.loads(module.build_content("Smoke run: run-123-legal"))

    assert {item["kind"] for item in public["concepts"]} == {"Context catalogue"}
    assert {item["kind"] for item in legal["concepts"]} == {"Privileged settlement matter"}
