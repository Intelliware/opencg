"""The graph involved in a sandbox question, as `graph_context` events (add-answer-sandbox D15).

Independent of FastAPI, like the loop: the route supplies `LinkLookup`, which
returns only what the caller may see on `/graph`. Traversal results arrive
already entitled, from the same entitled traversal the `traverse_graph` tool runs.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from opencg_shared.types import (
    GraphContextEdge,
    GraphContextNode,
    SandboxFragment,
    SandboxGraphContextEvent,
)

log = logging.getLogger(__name__)

MAX_NODES = 40
MAX_EDGES = 80


@dataclass(frozen=True)
class TraversalResult:
    """A `traverse_graph` result: the start concept and depth asked for, and what came back."""

    start_concept_id: str
    depth: int
    nodes: list[dict[str, Any]]  # concept_id, name, symbol_kind
    edges: list[dict[str, Any]]  # edge_id, from_concept_id, to_concept_id, type, state


@dataclass(frozen=True)
class LinkedConcept:
    concept_id: str
    name: str
    kind: str | None
    entity_ids: list[str]  # the fragments' entities among its evidence


@dataclass(frozen=True)
class LinkedEdge:
    edge_id: str
    source: str
    target: str
    type: str


@dataclass(frozen=True)
class Linked:
    concepts: list[LinkedConcept] = field(default_factory=list)
    edges: list[LinkedEdge] = field(default_factory=list)  # confirmed only


# (fragment entity IDs, concept IDs already in the event) -> what the caller may see
LinkLookup = Callable[[list[str], list[str]], Awaitable[Linked]]


class GraphContext:
    """Cumulative graph context for one question."""

    def __init__(self, lookup: LinkLookup | None = None) -> None:
        self._lookup = lookup
        self._labels: dict[str, str] = {}  # fragment entity ID -> label
        self._used: dict[str, GraphContextNode] = {}
        self._used_edges: dict[str, GraphContextEdge] = {}
        self._linked = Linked()

    async def add(
        self,
        *,
        call_id: str,
        fragments: list[SandboxFragment],
        traversal: TraversalResult | None,
    ) -> SandboxGraphContextEvent:
        """Fold one tool call's fragments and traversal in; the event for the question so far."""
        for frag in fragments:
            self._labels.setdefault(frag.entity_id, frag.label)
        if traversal is not None:
            for node in traversal.nodes:
                self._used.setdefault(
                    node["concept_id"],
                    GraphContextNode(
                        concept_id=node["concept_id"],
                        name=node["name"],
                        kind=node.get("symbol_kind"),
                        role="used",
                        call_id=call_id,
                        start_concept_id=traversal.start_concept_id,
                        depth=traversal.depth,
                    ),
                )
            for edge in traversal.edges:
                self._used_edges.setdefault(
                    edge["edge_id"],
                    GraphContextEdge(
                        edge_id=edge["edge_id"],
                        source=edge["from_concept_id"],
                        target=edge["to_concept_id"],
                        type=edge["type"],
                        role="used",
                        confirmed=edge["state"] == "confirmed",
                    ),
                )
        if self._lookup is not None and self._labels:
            try:
                self._linked = await self._lookup(list(self._labels), list(self._used))
            except Exception as exc:
                # A graph read must not end a question; keep what the last call found.
                log.warning("sandbox graph context lookup failed: %s", type(exc).__name__)
        return self._event()

    def _event(self) -> SandboxGraphContextEvent:
        # One role per node: used, then retrieval (none yet), then linked.
        linked = [
            GraphContextNode(
                concept_id=c.concept_id,
                name=c.name,
                kind=c.kind,
                role="linked",
                fragments=sorted(
                    {self._labels[e] for e in c.entity_ids if e in self._labels},
                    key=lambda label: int(label[1:]),
                ),
            )
            for c in self._linked.concepts
            if c.concept_id not in self._used
        ]
        everything = [*self._used.values(), *linked]
        nodes = everything[:MAX_NODES]
        shown = {n.concept_id for n in nodes}
        known = {n.concept_id for n in everything}

        candidates = list(self._used_edges.values())
        candidates += [
            GraphContextEdge(
                edge_id=e.edge_id,
                source=e.source,
                target=e.target,
                type=e.type,
                role="linked",
                confirmed=True,
            )
            for e in self._linked.edges
            if e.edge_id not in self._used_edges
        ]
        eligible = [e for e in candidates if e.source in known and e.target in known]
        visible = [e for e in eligible if e.source in shown and e.target in shown][:MAX_EDGES]
        return SandboxGraphContextEvent(
            nodes=nodes,
            edges=visible,
            omitted_nodes=len(everything) - len(nodes),
            omitted_edges=len(eligible) - len(visible),
        )
