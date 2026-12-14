"""Seeded Louvain with an oversize split (design D2). Pure: plain data in, plain data out."""

from __future__ import annotations

import networkx as nx
from networkx.algorithms.community import louvain_communities, modularity


def _louvain(g: nx.Graph, resolution: float, seed: int) -> list[frozenset[str]]:
    return [frozenset(c) for c in louvain_communities(g, resolution=resolution, seed=seed)]


def _split(
    g: nx.Graph, members: frozenset[str], max_members: int, resolution: float, seed: int
) -> list[frozenset[str]]:
    """Partition `members` again while that shrinks them; chunk by sorted ID otherwise."""
    if len(members) <= max_members:
        return [members]
    parts = _louvain(g.subgraph(sorted(members)), resolution, seed)
    if len(parts) > 1 and max(len(p) for p in parts) < len(members):
        out: list[frozenset[str]] = []
        for part in sorted(parts, key=lambda p: sorted(p)[0]):
            out.extend(_split(g, part, max_members, resolution, seed))
        return out
    ordered = sorted(members)
    return [frozenset(ordered[i : i + max_members]) for i in range(0, len(ordered), max_members)]


def detect(
    concepts: tuple[str, ...] | list[str],
    edges: tuple[tuple[str, str], ...] | list[tuple[str, str]],
    *,
    resolution: float = 1.0,
    seed: int = 42,
    min_size: int = 3,
    max_members: int = 500,
) -> tuple[list[frozenset[str]], float | None]:
    """Communities (each at least `min_size`, at most `max_members`) and the modularity.

    The result depends only on the graph: nodes and edges are added in sorted order
    and communities are returned sorted by their smallest member.
    """
    g: nx.Graph = nx.Graph()
    g.add_nodes_from(sorted(concepts))
    g.add_edges_from(sorted(edges))
    if g.number_of_edges() == 0:
        return [], None
    first = _louvain(g, resolution, seed)
    modularity_value = modularity(g, first, resolution=resolution)
    final: list[frozenset[str]] = []
    for part in sorted(first, key=lambda p: sorted(p)[0]):
        final.extend(_split(g, part, max_members, resolution, seed))
    kept = [c for c in final if len(c) >= min_size]
    return sorted(kept, key=lambda c: sorted(c)[0]), modularity_value
