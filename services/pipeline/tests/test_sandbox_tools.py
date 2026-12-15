"""The sandbox offers exactly the MCP server's implemented tools (add-answer-sandbox D2)."""

from __future__ import annotations

import json

from opencg_pipeline.sandbox import tools
from opencg_pipeline.sandbox.citations import cited_labels


def test_offers_exactly_the_implemented_mcp_tools_with_their_definitions():
    doc = json.loads(tools.tools_file().read_text())
    by_name = {t["name"]: t for t in doc["tools"]}
    offered = tools.offered_tools()
    assert [t.name for t in offered] == [
        "retrieve_for_context",
        "traverse_graph",
        "lookup_graph",
    ]
    for spec in offered:
        assert spec.description == by_name[spec.name]["description"]
        assert spec.input_schema == by_name[spec.name]["inputSchema"]
        assert spec.ollama()["function"]["parameters"] == spec.input_schema
        assert by_name[spec.name]["mcp_name"] == f"opencg/{spec.name}"


def test_does_not_offer_implemented_tools_it_cannot_run(monkeypatch):
    doc = json.loads(tools.tools_file().read_text())
    # Every implemented tool is either runnable or deliberately not offered, so a newly
    # implemented MCP tool fails here until someone decides.
    assert set(tools.TOOL_ACTIONS) | tools.NOT_OFFERED == set(doc["implemented"])
    assert not set(tools.TOOL_ACTIONS) & tools.NOT_OFFERED
    assert "submit_feedback" not in [t.name for t in tools.offered_tools()]
    monkeypatch.delitem(tools.TOOL_ACTIONS, "lookup_graph")
    tools.offered_tools.cache_clear()
    try:
        assert "lookup_graph" not in [t.name for t in tools.offered_tools()]
    finally:
        tools.offered_tools.cache_clear()


def test_lookup_graph_runs_under_the_graph_read_action():
    assert tools.TOOL_ACTIONS["lookup_graph"] == "graph.read"


def test_tools_file_override(tmp_path, monkeypatch):
    f = tmp_path / "t.json"
    f.write_text("{}")
    monkeypatch.setenv(tools.TOOLS_FILE_ENV, str(f))
    assert tools.tools_file() == f


def test_cited_labels_reads_grouped_brackets():
    assert cited_labels("A [F1]. B [F3, F2]; C [ F1 ] [F10]") == ["F1", "F3", "F2", "F10"]
    assert cited_labels("no citations, F1 alone") == []
