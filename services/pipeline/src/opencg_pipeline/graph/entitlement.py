"""Who may see which concepts and edges, and what each caller sees of them.

Every `/graph` route that returns a concept or an edge goes through this module
(add-graph-entitlement, design D2 to D6). The API is deliberately small:

    view = await entitle_graph(request, tool="graph.concept",
                               concept_ids=[...], edges=[edge_row, ...])
    view.project_concept(row)  # projected copy, or None when hidden
    view.project_edge(row)     # projected copy with evidence_entity_ids, or None
    view.concept_visible(id) / view.edge_visible(row)
    view.concept_exists(id)    # known to the store, visible or not
    view.revision              # the entitlement decision's policy revision

`entitle_graph` loads, in one query each, the `concept_source` rows of the
requested concepts and of the edges' endpoints and the `relationship_evidence`
rows of the edges, joined with their entities, then asks `opencg.entitlement`
about those entities in ONE OPA call (`request.tool` = `tool`). A failure is the
generic `503 policy_unavailable` (policy.py). Decisions are not cached.

Rules:

- A source or evidence row is *current* while its `entity_content_hash` and
  `entity_classification` still match the entity; other rows are ignored.
- A concept is visible when at least one current source is entitled and a name
  can be shown (below). Tombstoned entities are judged by their classification;
  confirmation never makes a concept visible.
- A visible concept is projected from its entitled current sources plus the
  owner-set fields, never from the stored merged columns:
  `name` = owner name, else the stored name when an entitled source's name has
  the concept's `dedupe_key`, else the most recently seen entitled source's
  name; `description` = owner description, else the most recent entitled one;
  `aliases` = owner aliases plus entitled sources'; `symbol_id`/`symbol_kind`
  and `extractor_version` from the most recent entitled source that has them;
  `source_entity_id` only when that entity is an entitled current source;
  `dedupe_key` is the projected name's.
- An edge is visible when both concepts are visible and at least one current
  evidence entity is entitled. `evidence_entity_ids`, `confidence` and
  `extractor_version` come from those evidence rows only.
- Nothing in a projection says that anything was withheld.

`add-domain-ontology` and later graph readers should build on `entitle_graph`
rather than reading `concept_source` themselves.
"""

from __future__ import annotations

import re
import time
import unicodedata
from collections.abc import Iterable, Mapping
from typing import Any

from fastapi import Request
from opencg_shared.metrics import observe_stage
from opentelemetry import trace

from opencg_pipeline.policy import Entitlement, entitle_entities

GRAPH_TOOLS = frozenset(
    {
        "graph.concepts",
        "graph.concept",
        "graph.edges",
        "graph.traverse",
        "graph.write",
        "graph.lookup",
    }
)

# Stored columns a projection replaces, and owner columns it never returns.
_OWNER_FIELDS = ("owner_name", "owner_description", "owner_aliases")


def normalise_name(name: str) -> str:
    """The writers' dedupe-key normalisation (NFKC, lower case, squeezed whitespace)."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", name).strip().lower())


def _is_current(row: Mapping[str, Any]) -> bool:
    return (
        row.get("entity_content_hash") is not None
        and row.get("entity_content_hash") == row.get("content_hash")
        and row.get("entity_classification") == row.get("classification")
    )


def _sort_key(value: Any) -> Any:
    # Newest first; rows without a timestamp sort last.
    return (value is not None, value)


class GraphView:
    """Visibility and projection for one request, from loaded rows and one decision."""

    def __init__(
        self,
        *,
        heads: Mapping[str, Mapping[str, Any]],
        sources: Iterable[Mapping[str, Any]],
        evidence: Iterable[Mapping[str, Any]],
        entitlement: Entitlement,
    ) -> None:
        self._heads = dict(heads)
        self._entitlement = entitlement
        allowed = entitlement.allowed
        self._sources: dict[str, list[Mapping[str, Any]]] = {}
        for row in sources:
            if _is_current(row) and str(row["entity_id"]) in allowed:
                self._sources.setdefault(str(row["concept_id"]), []).append(row)
        for rows in self._sources.values():
            rows.sort(key=lambda r: _sort_key(r.get("last_seen_at")), reverse=True)
        self._evidence: dict[str, list[Mapping[str, Any]]] = {}
        for row in evidence:
            if _is_current(row) and str(row["entity_id"]) in allowed:
                self._evidence.setdefault(str(row["edge_id"]), []).append(row)
        for rows in self._evidence.values():
            rows.sort(
                key=lambda r: (_sort_key(r.get("created_at")), r.get("evidence_id") or 0),
                reverse=True,
            )
        self._projections: dict[str, dict[str, Any] | None] = {}

    @property
    def package(self) -> str:
        return self._entitlement.package

    @property
    def revision(self) -> str:
        return self._entitlement.revision

    def entity_entitled(self, entity_id: str | None) -> bool:
        """Whether the decision allowed this entity (add-domain-ontology's name)."""
        return entity_id is not None and str(entity_id) in self._entitlement.allowed

    def concept_exists(self, concept_id: str) -> bool:
        return str(concept_id) in self._heads

    def concept_visible(self, concept_id: str) -> bool:
        return self._fields(str(concept_id)) is not None

    def project_concept(
        self, row: Mapping[str, Any], *, source_concepts: Iterable[str] = ()
    ) -> dict[str, Any] | None:
        """`row` with every content field projected for the caller; None when hidden.

        Owner fields, `name`, `dedupe_key` and `source_entity_id` are read from
        `row` when it has them (a row just written), else from the loaded
        concept. `source_concepts` adds other concepts' sources, for a merge
        target whose merged concepts' sources have just moved onto it.
        """
        concept_id = str(row["concept_id"])
        if concept_id not in self._heads:
            return None
        extra = [str(c) for c in source_concepts if str(c) != concept_id]
        fields = self._compute(concept_id, {**self._heads[concept_id], **row}, extra)
        if fields is None:
            return None
        projected = {k: v for k, v in row.items() if k not in _OWNER_FIELDS}
        projected.update(fields)
        return projected

    def edge_visible(self, edge: Mapping[str, Any]) -> bool:
        return (
            self.concept_visible(str(edge["from_concept_id"]))
            and self.concept_visible(str(edge["to_concept_id"]))
            and bool(self._evidence.get(str(edge["edge_id"])))
        )

    def project_edge(self, edge: Mapping[str, Any]) -> dict[str, Any] | None:
        """`edge` with evidence, confidence and extractor version from entitled evidence."""
        if not self.edge_visible(edge):
            return None
        rows = self._evidence[str(edge["edge_id"])]
        confidences = [float(r["confidence"]) for r in rows if r.get("confidence") is not None]
        projected = dict(edge)
        projected["evidence_entity_ids"] = list(dict.fromkeys(str(r["entity_id"]) for r in rows))
        projected["confidence"] = max(confidences) if confidences else 0.0
        projected["extractor_version"] = rows[0].get("extractor_version")
        return projected

    def _fields(self, concept_id: str) -> dict[str, Any] | None:
        if concept_id not in self._projections:
            head = self._heads.get(concept_id)
            self._projections[concept_id] = (
                None if head is None else self._compute(concept_id, head, [])
            )
        return self._projections[concept_id]

    def _compute(
        self, concept_id: str, head: Mapping[str, Any], extra: list[str]
    ) -> dict[str, Any] | None:
        sources = list(self._sources.get(concept_id, []))
        for other in extra:
            sources.extend(self._sources.get(other, []))
        if not sources:
            return None
        sources.sort(key=lambda r: _sort_key(r.get("last_seen_at")), reverse=True)

        name = head.get("owner_name")
        if not name:
            stored, key = head.get("name"), head.get("dedupe_key")
            if stored and any(s.get("name") and normalise_name(s["name"]) == key for s in sources):
                name = stored
        if not name:
            name = next((s["name"] for s in sources if s.get("name")), None)
        if not name:
            return None

        description = head.get("owner_description") or next(
            (s["description"] for s in sources if s.get("description")), None
        )
        aliases = list(
            dict.fromkeys(
                alias
                for alias in [
                    *(head.get("owner_aliases") or []),
                    *(a for s in sources for a in (s.get("aliases") or [])),
                ]
                if alias and alias != name
            )
        )
        symbol = next((s for s in sources if s.get("symbol_id")), None)
        entity_ids = {str(s["entity_id"]) for s in sources}
        first_seen = head.get("source_entity_id")
        return {
            "name": name,
            "dedupe_key": normalise_name(name),
            "description": description,
            "aliases": aliases,
            "symbol_id": symbol["symbol_id"] if symbol else None,
            "symbol_kind": symbol.get("symbol_kind") if symbol else None,
            "source_entity_id": str(first_seen)
            if first_seen and str(first_seen) in entity_ids
            else None,
            "extractor_version": sources[0].get("extractor_version"),
        }


async def entitle_graph(
    request: Request,
    *,
    tool: str,
    concept_ids: Iterable[str] = (),
    edges: Iterable[Mapping[str, Any]] = (),
    entity_rows: Iterable[Mapping[str, Any]] = (),
    conn: Any = None,
) -> GraphView:
    """Load the inputs for `concept_ids` and `edges` (and their endpoints) and decide once.

    `entity_rows` (`entity_id`, `classification`, `source`, `source_uri`) join
    the same decision as given, for a caller that shows those rows' fields and
    must be decided on them; `conn` loads the graph inputs on the caller's
    connection, so everything comes from one snapshot (add-document-links D7).
    """
    if tool not in GRAPH_TOOLS:
        raise ValueError(f"unknown graph tool {tool!r}")
    edge_rows = list(edges)
    ids = list(
        dict.fromkeys(
            [
                *(str(c) for c in concept_ids),
                *(str(e[k]) for e in edge_rows for k in ("from_concept_id", "to_concept_id")),
            ]
        )
    )
    edge_ids = list(dict.fromkeys(str(e["edge_id"]) for e in edge_rows))
    graph = request.app.state.graph
    tracer = getattr(request.app.state, "tracer", None) or trace.get_tracer("opencg.pipeline")
    with tracer.start_as_current_span("pipeline.graph_entitle") as span:
        span.set_attribute("tool", tool)
        load_kwargs: dict[str, Any] = {"conn": conn} if conn is not None else {}
        heads, sources, evidence = await graph.load_entitlement_inputs(
            tenant=request.app.state.cfg.tenant, concept_ids=ids, edge_ids=edge_ids, **load_kwargs
        )
        candidates: dict[str, Mapping[str, Any]] = {}
        for row in [*sources, *evidence]:
            if _is_current(row):
                candidates.setdefault(str(row["entity_id"]), row)
        for row in entity_rows:
            candidates.setdefault(str(row["entity_id"]), row)
        span.set_attribute("concepts", len(ids))
        span.set_attribute("edges", len(edge_ids))
        span.set_attribute("entities", len(candidates))
        t0 = time.perf_counter()
        entitlement = await entitle_entities(
            request,
            [{**row, "entity_id": eid} for eid, row in candidates.items()],
            tool=tool,
            always=True,
        )
        elapsed = time.perf_counter() - t0
        span.set_attribute("decision_latency_ms", int(elapsed * 1000))
        span.set_attribute("entities_allowed", len(entitlement.allowed))
    observe_stage("graph_entitle", elapsed)
    return GraphView(heads=heads, sources=sources, evidence=evidence, entitlement=entitlement)
