from __future__ import annotations

from typing import Any

import pytest
from opencg_ingestion.communities import graph_input
from opencg_ingestion.communities.detect import detect
from opencg_ingestion.communities.ids import match_ids


class _Conn:
    def __init__(self, concepts: list[str], edges: list[tuple[str, str]]) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self._concepts = [{"concept_id": c} for c in concepts]
        self._edges = [{"a": a, "b": b} for a, b in edges]

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        self.calls.append((sql, args))
        return (
            self._concepts
            if "FROM opencg.concept" in sql and "relationship" not in sql
            else self._edges
        )


@pytest.mark.asyncio
async def test_input_is_sorted_undirected_and_deduplicated():
    conn = _Conn(["c", "b", "a", "z"], [("b", "a"), ("a", "b"), ("b", "c"), ("c", "c")])
    out = await graph_input.read_graph_input(conn, "default")
    assert out.edges == (("a", "b"), ("b", "c"))
    assert out.concepts == ("a", "b", "c")  # z has no edge, the self-loop is dropped


@pytest.mark.asyncio
async def test_edges_to_unconfirmed_concepts_are_dropped():
    conn = _Conn(["a", "b"], [("a", "b"), ("a", "candidate-only")])
    out = await graph_input.read_graph_input(conn, "default")
    assert out.edges == (("a", "b"),)


def test_sql_excludes_candidates_tombstones_and_stale_evidence():
    sql = graph_input._EDGES_SQL
    assert "ed.state = 'confirmed'" in sql
    assert "tombstoned_at IS NULL" in sql
    assert "ca.state = 'confirmed'" in sql and "cb.state = 'confirmed'" in sql
    assert "ev.entity_content_hash = en.content_hash" in sql
    assert "ev.entity_classification IS NOT DISTINCT FROM en.classification" in sql
    assert "state = 'confirmed' AND tombstoned_at IS NULL" in graph_input._CONCEPTS_SQL


@pytest.mark.asyncio
async def test_fingerprint_changes_with_the_graph_only():
    a = await graph_input.read_graph_input(_Conn(["a", "b"], [("a", "b")]), "t")
    same = await graph_input.read_graph_input(_Conn(["b", "a"], [("b", "a")]), "t")
    more = await graph_input.read_graph_input(_Conn(["a", "b", "c"], [("a", "b"), ("b", "c")]), "t")
    assert a.fingerprint == same.fingerprint != more.fingerprint


def _two_cliques(prefix_a="a", prefix_b="b", size=5):
    a = [f"{prefix_a}{i}" for i in range(size)]
    b = [f"{prefix_b}{i}" for i in range(size)]
    edges = [(x, y) for g in (a, b) for i, x in enumerate(g) for y in g[i + 1 :]]
    edges.append((a[0], b[0]))
    return a + b, edges


def test_detect_is_deterministic_and_order_independent():
    nodes, edges = _two_cliques()
    first, _ = detect(nodes, edges)
    again, _ = detect(list(reversed(nodes)), list(reversed(edges)))
    assert first == again
    assert sorted(sorted(c) for c in first) == [
        ["a0", "a1", "a2", "a3", "a4"],
        ["b0", "b1", "b2", "b3", "b4"],
    ]


def test_detect_drops_communities_below_min_size():
    nodes, edges = _two_cliques(size=2)  # two pairs joined by a bridge
    out, _ = detect(nodes, edges, min_size=3)
    assert all(len(c) >= 3 for c in out)
    pairs, _ = detect(["a", "b"], [("a", "b")], min_size=3)
    assert pairs == []


def test_detect_without_edges_gives_nothing():
    assert detect([], []) == ([], None)


def test_size_cap_holds_for_a_chain_of_cliques():
    nodes, edges = _two_cliques(size=6)
    out, _ = detect(nodes, edges, max_members=4, min_size=2)
    assert out and max(len(c) for c in out) <= 4
    assert set().union(*out) <= set(nodes)


def test_a_clique_above_the_cap_terminates_in_sorted_chunks():
    nodes = [f"n{i:02d}" for i in range(10)]
    edges = [(x, y) for i, x in enumerate(nodes) for y in nodes[i + 1 :]]
    out, _ = detect(nodes, edges, max_members=4, min_size=1)
    assert [sorted(c) for c in out] == [nodes[0:4], nodes[4:8], nodes[8:10]]


def test_ids_gain_one_member_keeps_the_id():
    old = {"id1": frozenset("abcd")}
    new = [frozenset("abcde")]
    assert match_ids(new, old, new_id=lambda: "fresh") == ["id1"]


def test_ids_split_keeps_the_id_on_the_larger_piece_only():
    old = {"id1": frozenset("abcdef")}
    new = [frozenset("abcd"), frozenset("ef")]
    assert match_ids(new, old, new_id=lambda: "fresh") == ["id1", "fresh"]


def test_ids_each_old_id_is_used_once_and_low_overlap_is_fresh():
    old = {"id1": frozenset("abcd")}
    new = [frozenset("abcd"), frozenset("abcd")]
    assert sorted(match_ids(new, old, new_id=lambda: "fresh")) == ["fresh", "id1"]
    assert match_ids([frozenset("wxyz")], old, new_id=lambda: "fresh") == ["fresh"]
