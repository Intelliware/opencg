"""Who may see which concepts and edges, and what each caller sees of them.

Every `/graph` route that returns a concept or an edge goes through this module
(add-graph-entitlement, design D2 to D6). The API is deliberately small:

    view = await entitle_graph(request, tool="graph.concept",
                               concept_ids=[...], edges=[edge_row, ...])
    view.project_concept(row)  # projected copy, or None when hidden
    view.project_edge(row)     # projected copy with evidence_entity_ids, or None
    view.concept_sources(id) / view.edge_evidence(row)  # entitled source/evidence refs
    view.evidence_positions(row)  # each entitled evidence row's document and chunk position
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

`add-graph-communities` adds the tool `graph.communities` and reads the
`entity_ids` rows (now with `content_hash`) through `entity_allowed` and
`entity_revision`, to gate community summaries on their recorded sources.

`add-domain-ontology` extends the same call (keyword arguments `kind_ids`,
`links`, `provenance_ids`, `entity_ids`, `merged_concept_ids`; existing callers
are unchanged). Its inputs join the one decision: link evidence and target
entities by entity id, and each lineage input twice, as the entity's current
row and as its write-time snapshot under a synthetic candidate id, so both
must allow (D17). Its rules:

- A lineage row is *entitled* when every entity input is (snapshot and, if the
  entity still exists, current row); a row with no inputs is.
- A kind label is visible unless rejected, and when written by a model only
  with an entitled lineage row (D14). A kind is visible when its name or a
  confirmed alias is; a concept's `kind_id` is shown only when its kind is
  visible and live and its assignment row is entitled.
- An edge with `role`-tagged (name-match) evidence needs an entitled untagged
  row, or an entitled `symbol` row and an entitled `concept` row (D18).
- A link is visible when its concept is, its target entity (if any) is
  entitled, and it is `manual` or has an entitled current evidence row.
- A tombstoned concept absorbed by a merge is visible through its merge rows'
  entity inputs (lineage references only).

Later graph readers should build on `entitle_graph` rather than reading
`concept_source` themselves.
"""

from __future__ import annotations

import hashlib
import re
import time
import unicodedata
import uuid
from collections.abc import Iterable, Mapping
from typing import Any

from fastapi import Request
from opencg_shared.metrics import observe_stage
from opentelemetry import trace

from opencg_pipeline import security
from opencg_pipeline.policy import Entitlement, entitle_entities

GRAPH_TOOLS = frozenset(
    {
        "graph.concepts",
        "graph.concept",
        "graph.edges",
        "graph.traverse",
        "graph.write",
        "graph.lookup",
        "graph.kinds",
        "graph.links",
        "graph.lineage",
        "graph.communities",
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


def snapshot_candidate_id(row: Mapping[str, Any]) -> str:
    """The synthetic candidate id of a lineage input's write-time snapshot."""
    key = "|".join(str(row.get(k) or "") for k in ("classification", "source", "source_uri"))
    return "snapshot:" + hashlib.sha256(key.encode()).hexdigest()[:32]


def _empty_ontology() -> dict[str, Any]:
    return {
        "kinds": {},
        "labels": {},
        "links": {},
        "link_evidence": [],
        "inputs": {},
        "entities": {},
        "merges": {},
    }


def _entity_ref(row: Mapping[str, Any]) -> dict[str, Any]:
    """An entitled entity and the document it belongs to.

    The parent document is named only when it has the entity's classification,
    so a title is never read from a document the caller wasn't decided on.
    """
    entity_id = str(row["entity_id"])
    title = row.get("entity_title")
    parent = row.get("entity_parent_id")
    if parent and row.get("parent_classification") == row.get("classification"):
        return {
            "entity_id": entity_id,
            "title": title,
            "document_id": str(parent),
            "document_title": row.get("parent_title"),
        }
    return {
        "entity_id": entity_id,
        "title": title,
        "document_id": entity_id,
        "document_title": title,
    }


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
        ontology: Mapping[str, Any] | None = None,
        links: Iterable[Mapping[str, Any]] = (),
        edges: Iterable[Mapping[str, Any]] = (),
    ) -> None:
        self._heads = dict(heads)
        self._entitlement = entitlement
        allowed = entitlement.allowed
        onto = {**_empty_ontology(), **(ontology or {})}
        self._kinds: dict[str, Mapping[str, Any]] = dict(onto["kinds"])
        self._labels: dict[str, list[Mapping[str, Any]]] = {
            k: list(v) for k, v in onto["labels"].items()
        }
        self._inputs: dict[int, list[Mapping[str, Any]]] = {
            int(k): list(v) for k, v in onto["inputs"].items()
        }
        self._entities: dict[str, Mapping[str, Any]] = dict(onto["entities"])
        self._merges: dict[str, list[int]] = {k: list(v) for k, v in onto["merges"].items()}
        self._links: dict[str, Mapping[str, Any]] = {
            **onto["links"],
            **{str(r["link_id"]): r for r in links},
        }
        self._edge_rows: dict[str, Mapping[str, Any]] = {str(e["edge_id"]): e for e in edges}
        self._link_evidence: dict[str, list[Mapping[str, Any]]] = {}
        for row in onto["link_evidence"]:
            if _is_current(row) and str(row["entity_id"]) in allowed:
                self._link_evidence.setdefault(str(row["link_id"]), []).append(row)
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

    def entity_allowed(self, entity_id: str | None) -> bool:
        """Whether the decision allowed this entity (add-graph-communities, D5)."""
        return self.entity_entitled(entity_id)

    def entity_revision(self, entity_id: str | None) -> tuple[str | None, str] | None:
        """The entity's current `(content_hash, classification)`, or None when not loaded.

        Only entities passed as `entity_ids` are loaded. A null classification
        reads as `''`, as `community_summary_source` stores it (its column is
        NOT NULL), so a recorded revision compares equal to an unchanged entity.
        """
        row = self._entities.get(str(entity_id)) if entity_id is not None else None
        if row is None:
            return None
        return (row.get("content_hash"), row.get("classification") or "")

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
        rows = self._evidence.get(str(edge["edge_id"])) or []
        roles = {r.get("role") for r in rows}
        return (
            self.concept_visible(str(edge["from_concept_id"]))
            and self.concept_visible(str(edge["to_concept_id"]))
            and (None in roles or {"symbol", "concept"} <= roles)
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

    def concept_sources(self, concept_id: str) -> list[dict[str, Any]]:
        """The concept's entitled current sources, most recent first, one per entity."""
        refs: dict[str, dict[str, Any]] = {}
        for row in self._sources.get(str(concept_id), []):
            refs.setdefault(str(row["entity_id"]), {**_entity_ref(row)})
        return list(refs.values())

    def edge_evidence(self, edge: Mapping[str, Any]) -> list[dict[str, Any]]:
        """The edge's entitled current evidence, in `evidence_entity_ids` order."""
        refs: dict[str, dict[str, Any]] = {}
        for row in self._evidence.get(str(edge["edge_id"]), []):
            refs.setdefault(
                str(row["entity_id"]),
                {
                    **_entity_ref(row),
                    "source_uri": row.get("source_uri"),
                    "heading_path": row.get("heading_path"),
                    "span": row.get("span"),
                },
            )
        return list(refs.values())

    def evidence_positions(self, edge: Mapping[str, Any]) -> list[dict[str, Any]]:
        """Where the edge's entitled current evidence sits: document and chunk position."""
        return [
            {**_entity_ref(row), "chunk_index": row.get("chunk_index")}
            for row in self._evidence.get(str(edge["edge_id"]), [])
        ]

    # --- add-domain-ontology -------------------------------------------------

    def input_entitled(self, row: Mapping[str, Any]) -> bool:
        """A lineage input: snapshot and current entity must both allow (D17)."""
        if row.get("entity_id") is None:
            kind, element_id = row.get("element_kind"), row.get("element_id")
            return bool(kind and element_id) and self.element_visible(str(kind), str(element_id))
        if snapshot_candidate_id(row) not in self._entitlement.allowed:
            return False
        return not row.get("entity_exists") or self.entity_entitled(row["entity_id"])

    def provenance_entitled(self, provenance_id: int | None) -> bool:
        """Every input of the lineage row is entitled; None (owner-made) always is."""
        if provenance_id is None:
            return True
        rows = self._inputs.get(int(provenance_id))
        if rows is None:
            return False
        return all(self.input_entitled(r) for r in rows)

    def provenance_inputs(self, provenance_id: int) -> list[Mapping[str, Any]]:
        return list(self._inputs.get(int(provenance_id), []))

    def label_visible(self, label: Mapping[str, Any]) -> bool:
        if label.get("state") == "rejected":
            return False
        return self.provenance_entitled(label.get("provenance_id"))

    def kind_exists(self, kind_id: str | None) -> bool:
        return kind_id is not None and str(kind_id) in self._kinds

    def kind_visible(self, kind_id: str | None) -> bool:
        if not self.kind_exists(kind_id):
            return False
        return self._kind_display_name(str(kind_id)) is not None

    def _kind_display_name(self, kind_id: str) -> str | None:
        labels = self._labels.get(kind_id, [])
        name = next((lb for lb in labels if lb["field"] == "name" and self.label_visible(lb)), None)
        if name is not None:
            return str(name["value"])
        alias = next(
            (
                lb
                for lb in sorted(labels, key=lambda lb: _sort_key(lb.get("created_at")))
                if lb["field"] == "alias" and lb["state"] == "confirmed" and self.label_visible(lb)
            ),
            None,
        )
        return str(alias["value"]) if alias is not None else None

    def project_kind(self, kind_id: str, *, writer: bool = False) -> dict[str, Any] | None:
        """The kind as this caller sees it (`ConceptKind`), or None when hidden."""
        kind_id = str(kind_id)
        row = self._kinds.get(kind_id)
        name = self._kind_display_name(kind_id) if row else None
        if row is None or name is None:
            return None
        labels = [lb for lb in self._labels.get(kind_id, []) if self.label_visible(lb)]
        definition = next((lb["value"] for lb in labels if lb["field"] == "definition"), None)
        aliases = list(
            dict.fromkeys(
                lb["value"]
                for lb in labels
                if lb["field"] == "alias" and lb["state"] == "confirmed" and lb["value"] != name
            )
        )
        parent = row.get("parent_kind_id")
        projected: dict[str, Any] = {
            "kind_id": kind_id,
            "tenant": row.get("tenant"),
            "name": name,
            "definition": definition,
            "aliases": aliases,
            "parent_kind_id": str(parent) if parent and self.kind_visible(parent) else None,
            "origin": row["origin"],
            "state": row["state"],
            "iri": row.get("iri"),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "tombstoned_at": row.get("tombstoned_at"),
        }
        if writer:
            projected["candidate_aliases"] = [
                {"label_id": str(lb["label_id"]), "value": lb["value"]}
                for lb in labels
                if lb["field"] == "alias" and lb["state"] == "candidate"
            ]
        return projected

    def assignment_visible(self, kind_id: str | None, provenance_id: int | None) -> bool:
        if not kind_id or not self.kind_visible(kind_id):
            return False
        if self._kinds[str(kind_id)]["state"] == "tombstoned":
            return False
        return self.provenance_entitled(provenance_id)

    def link_visible(self, link: Mapping[str, Any]) -> bool:
        if not self.concept_visible(str(link["concept_id"])):
            return False
        if link.get("entity_id") and not self.entity_entitled(str(link["entity_id"])):
            return False
        return link.get("origin") == "manual" or bool(self._link_evidence.get(str(link["link_id"])))

    def project_link(self, link: Mapping[str, Any]) -> dict[str, Any] | None:
        if not self.link_visible(link):
            return None
        projected = {k: (str(v) if isinstance(v, uuid.UUID) else v) for k, v in link.items()}
        projected["evidence_entity_ids"] = list(
            dict.fromkeys(
                str(r["entity_id"]) for r in self._link_evidence.get(str(link["link_id"]), [])
            )
        )
        return projected

    def concept_visible_or_merged(self, concept_id: str) -> bool:
        """Visible, or absorbed by a merge whose snapshotted sources are entitled."""
        if self.concept_visible(concept_id):
            return True
        return any(
            self._inputs.get(int(pid)) and self.provenance_entitled(pid)
            for pid in self._merges.get(str(concept_id), [])
        )

    def element_visible(self, element_kind: str, element_id: str) -> bool:
        """A graph element a lineage row references (D17)."""
        if element_kind == "concept":
            return self.concept_visible_or_merged(element_id)
        if element_kind == "kind":
            return self.kind_visible(element_id)
        if element_kind == "edge":
            edge = self._edge_rows.get(str(element_id))
            return edge is not None and self.edge_visible(edge)
        if element_kind == "link":
            link = self._links.get(str(element_id))
            return link is not None and self.link_visible(link)
        if element_kind == "kind_label":
            for kind_id, labels in self._labels.items():
                for label in labels:
                    if str(label["label_id"]) == str(element_id):
                        return self.kind_visible(kind_id) and self.label_visible(label)
            return False
        return False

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
        kind_id = head.get("kind_id")
        return {
            "kind_id": str(kind_id)
            if self.assignment_visible(kind_id, head.get("kind_provenance_id"))
            else None,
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
    kind_ids: Iterable[str] = (),
    links: Iterable[Mapping[str, Any]] = (),
    provenance_ids: Iterable[int] = (),
    entity_ids: Iterable[str] = (),
    merged_concept_ids: Iterable[str] = (),
    entity_rows: Iterable[Mapping[str, Any]] = (),
    conn: Any = None,
) -> GraphView:
    """Load the inputs for `concept_ids` and `edges` (and their endpoints) and decide once.

    The ontology arguments add kinds (with their parents and the kinds the
    loaded concepts are assigned), links (with their concepts), lineage rows,
    entities and merged-away concepts to the same decision.

    `entity_rows` (`entity_id`, `classification`, `source`, `source_uri`) join
    the same decision as given, for a caller that shows those rows' fields and
    must be decided on them; `conn` loads the graph inputs on the caller's
    connection, so everything comes from one snapshot (add-document-links D7).
    """
    if tool not in GRAPH_TOOLS:
        raise ValueError(f"unknown graph tool {tool!r}")
    edge_rows = list(edges)
    link_rows = list(links)
    ids = list(
        dict.fromkeys(
            [
                *(str(c) for c in concept_ids),
                *(str(e[k]) for e in edge_rows for k in ("from_concept_id", "to_concept_id")),
                *(str(link["concept_id"]) for link in link_rows),
            ]
        )
    )
    edge_ids = list(dict.fromkeys(str(e["edge_id"]) for e in edge_rows))
    graph = request.app.state.graph
    tracer = getattr(request.app.state, "tracer", None) or trace.get_tracer("opencg.pipeline")
    with tracer.start_as_current_span("pipeline.graph_entitle") as span:
        span.set_attribute("tool", tool)
        tenant = security.tenant_of(request)
        load_kwargs: dict[str, Any] = {"conn": conn} if conn is not None else {}
        heads, sources, evidence = await graph.load_entitlement_inputs(
            tenant=tenant, concept_ids=ids, edge_ids=edge_ids, **load_kwargs
        )
        kinds = [
            *(str(k) for k in kind_ids if k),
            *(str(h["kind_id"]) for h in heads.values() if h.get("kind_id")),
        ]
        pids = [
            *(int(p) for p in provenance_ids if p is not None),
            *(int(h["kind_provenance_id"]) for h in heads.values() if h.get("kind_provenance_id")),
        ]
        ontology = _empty_ontology()
        if kinds or link_rows or pids or list(entity_ids) or list(merged_concept_ids):
            ontology = await graph.load_ontology_inputs(
                tenant=tenant,
                kind_ids=kinds,
                link_ids=[str(link["link_id"]) for link in link_rows],
                provenance_ids=pids,
                entity_ids=[str(e) for e in entity_ids],
                merged_concept_ids=[str(c) for c in merged_concept_ids],
            )
        candidates: dict[str, Mapping[str, Any]] = {}
        for row in [*sources, *evidence, *ontology["link_evidence"]]:
            if _is_current(row):
                candidates.setdefault(str(row["entity_id"]), row)
        for eid, row in ontology["entities"].items():
            candidates.setdefault(str(eid), row)
        for rows in ontology["inputs"].values():
            for row in rows:
                if row.get("entity_id") is None:
                    continue
                if row.get("entity_exists"):
                    candidates.setdefault(
                        str(row["entity_id"]),
                        {
                            "classification": row.get("current_classification"),
                            "source": row.get("current_source"),
                            "source_uri": row.get("current_source_uri"),
                            "tenant": row.get("current_tenant"),
                        },
                    )
                candidates.setdefault(snapshot_candidate_id(row), row)
        for row in entity_rows:
            candidates.setdefault(str(row["entity_id"]), row)
        span.set_attribute("concepts", len(ids))
        span.set_attribute("edges", len(edge_ids))
        span.set_attribute("kinds", len(ontology["kinds"]))
        span.set_attribute("links", len(link_rows))
        span.set_attribute("lineage_rows", len(ontology["inputs"]))
        span.set_attribute("entities", len(candidates))
        t0 = time.perf_counter()
        entitlement = await entitle_entities(
            request,
            [
                {**row, "entity_id": eid, "tenant": row.get("tenant") or row.get("entity_tenant")}
                for eid, row in candidates.items()
            ],
            tool=tool,
            always=True,
        )
        elapsed = time.perf_counter() - t0
        span.set_attribute("decision_latency_ms", int(elapsed * 1000))
        span.set_attribute("entities_allowed", len(entitlement.allowed))
    observe_stage("graph_entitle", elapsed)
    return GraphView(
        heads=heads,
        sources=sources,
        evidence=evidence,
        entitlement=entitlement,
        ontology=ontology,
        links=link_rows,
        edges=edge_rows,
    )
