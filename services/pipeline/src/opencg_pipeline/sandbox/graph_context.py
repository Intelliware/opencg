"""The graph involved in a sandbox question, as `graph_context` events (add-answer-sandbox D15).

Independent of FastAPI, like the loop: the route supplies `LinkLookup`, which
returns only what the caller may see on `/graph`. Traversal results arrive
already entitled, from the same entitled traversal the `traverse_graph` tool runs.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from opencg_shared.types import (
    GraphContextEdge,
    GraphContextNode,
    GraphPathVisit,
    SandboxFragment,
    SandboxGraphContextEvent,
)

log = logging.getLogger(__name__)

MAX_NODES = 40
MAX_EDGES = 80


@dataclass(frozen=True)
class TraversalResult:
    """The graph nodes a `traverse_graph` or `lookup_graph` call returned, already entitled.

    A traversal has a start concept, a depth and edges; a lookup has none of the three.
    `payload` is the tool's JSON result, which `GraphContext.render` labels for the model.
    """

    start_concept_id: str | None
    depth: int | None
    nodes: list[dict[str, Any]]  # concept_id, name, symbol_kind
    edges: list[dict[str, Any]] = field(default_factory=list)  # edge_id, from_concept_id, ...
    payload: dict[str, Any] | None = None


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
    """Cumulative graph context for one question or run.

    Nodes get labels N1, N2... the first time the run reaches them, and the path lists
    each fragment and used node once, in tool-call order.
    """

    def __init__(self, lookup: LinkLookup | None = None) -> None:
        self._lookup = lookup
        self._labels: dict[str, str] = {}  # fragment entity ID -> label
        self._used: dict[str, GraphContextNode] = {}
        self._used_edges: dict[str, GraphContextEdge] = {}
        self._linked = Linked()
        self._node_label: dict[str, str] = {}  # concept ID -> N label
        self._node_info: dict[str, tuple[str, str]] = {}  # N label -> (concept ID, name)
        self._first_step: dict[str, int | None] = {}
        self._path: list[GraphPathVisit] = []
        self._visited: set[tuple[str, str]] = set()
        self._step: int | None = None

    def node_by_label(self, label: str) -> tuple[str, str] | None:
        """(concept ID, name) of a node this run labelled."""
        return self._node_info.get(label)

    def _label_node(self, concept_id: str, name: str) -> str:
        label = self._node_label.get(concept_id)
        if label is None:
            label = f"N{len(self._node_label) + 1}"
            self._node_label[concept_id] = label
            self._node_info[label] = (concept_id, name)
            self._first_step[concept_id] = self._step
        return label

    def _visit(self, kind: str, label: str, call_id: str) -> None:
        if (kind, label) not in self._visited:
            self._visited.add((kind, label))
            self._path.append(
                GraphPathVisit(
                    order=len(self._path) + 1,
                    kind=kind,  # type: ignore[arg-type]
                    label=label,
                    call_id=call_id,
                    step=self._step,
                )
            )

    def reach(
        self,
        *,
        call_id: str,
        fragments: list[SandboxFragment],
        traversal: TraversalResult | None,
        step: int | None = None,
    ) -> None:
        """Fold one tool call's fragments and graph nodes in, labelling new nodes."""
        self._step = step
        for frag in fragments:
            self._labels.setdefault(frag.entity_id, frag.label)
            self._visit("fragment", frag.label, call_id)
        if traversal is None:
            return
        for node in traversal.nodes:
            concept_id = node["concept_id"]
            label = self._label_node(concept_id, node["name"])
            if concept_id not in self._used:
                self._used[concept_id] = GraphContextNode(
                    concept_id=concept_id,
                    name=node["name"],
                    kind=node.get("symbol_kind"),
                    role="used",
                    label=label,
                    first_step=self._first_step[concept_id],
                    call_id=call_id,
                    start_concept_id=traversal.start_concept_id,
                    depth=traversal.depth,
                )
            self._visit("node", label, call_id)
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

    def render(self, traversal: TraversalResult) -> str:
        """The tool's JSON result with each concept's label, as the model reads it."""
        payload = json.loads(json.dumps(traversal.payload or {}))

        def tag(item: dict[str, Any]) -> dict[str, Any]:
            label = self._node_label.get(str(item.get("concept_id")))
            return {"label": label, **item} if label else item

        for key in ("nodes", "concepts"):
            if key in payload:
                payload[key] = [tag(c) for c in payload[key]]
        for doc in payload.get("documents", []):
            doc["concepts"] = [tag(c) for c in doc.get("concepts", [])]
        return json.dumps(payload, indent=1)

    async def event(self) -> SandboxGraphContextEvent:
        """The event for everything reached so far, with the linked concepts refreshed."""
        if self._lookup is not None and self._labels:
            try:
                self._linked = await self._lookup(list(self._labels), list(self._used))
            except Exception as exc:
                # A graph read must not end a question; keep what the last call found.
                log.warning("sandbox graph context lookup failed: %s", type(exc).__name__)
        return self._event()

    async def add(
        self,
        *,
        call_id: str,
        fragments: list[SandboxFragment],
        traversal: TraversalResult | None,
        step: int | None = None,
    ) -> SandboxGraphContextEvent:
        """`reach` then `event`: the event for the question so far."""
        self.reach(call_id=call_id, fragments=fragments, traversal=traversal, step=step)
        return await self.event()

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
        for node in nodes:
            if node.label is None:
                node.label = self._label_node(node.concept_id, node.name)
                node.first_step = self._first_step[node.concept_id]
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
            path=list(self._path),
        )
