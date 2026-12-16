"""An in-memory GraphStore for graph entitlement tests.

It keeps concepts, entities, concept sources, edges and evidence in dicts and
implements the store methods the graph routes and `graph/entitlement.py` call,
with the same row shapes as `storage/graph.py`.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from opencg_pipeline.storage.graph import combine_sources, reachable_ids

T0 = datetime(2026, 12, 1)


class FakeGraphStore:
    def __init__(self) -> None:
        self.entities: dict[str, dict[str, Any]] = {}
        self.concepts: dict[str, dict[str, Any]] = {}
        self.sources: list[dict[str, Any]] = []
        self.edges: dict[str, dict[str, Any]] = {}
        self.evidence: list[dict[str, Any]] = []
        self.vocab = {"depends_on", "mentions", "related_to"}
        self.audit: list[tuple[str, str]] = []  # graph_audit_log rows: (kind, id)
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._tick = 0

    # --- builders ---------------------------------------------------------

    def _next(self) -> datetime:
        self._tick += 1
        return T0 + timedelta(minutes=self._tick)

    def add_entity(
        self,
        entity_id: str,
        classification: str = "public",
        *,
        content_hash: str = "h1",
        tombstoned: bool = False,
        title: str | None = None,
        parent: str | None = None,
        heading_path: str | None = None,
        chunk_index: int | None = None,
    ) -> None:
        self.entities[entity_id] = {
            "chunk_index": chunk_index,
            "content_hash": content_hash,
            "classification": classification,
            "source": "git",
            "source_uri": f"git://repo/{entity_id}",
            "tombstoned_at": T0 if tombstoned else None,
            "title": title,
            "parent": parent,
            "heading_path": heading_path,
        }

    def add_concept(
        self,
        concept_id: str,
        name: str,
        *,
        state: str = "candidate",
        source_entity_id: str | None = None,
        **stored: Any,
    ) -> None:
        now = self._next()
        self.concepts[concept_id] = {
            "concept_id": concept_id,
            "tenant": "default",
            "name": name,
            "dedupe_key": " ".join(name.lower().split()),
            "description": stored.pop("description", None),
            "aliases": stored.pop("aliases", []),
            "state": state,
            "confidence": None,
            "extractor_version": "stored-version",
            "source_entity_id": source_entity_id,
            "symbol_id": stored.pop("symbol_id", None),
            "symbol_kind": stored.pop("symbol_kind", None),
            "created_at": now,
            "updated_at": now,
            "tombstoned_at": None,
            "owner_name": None,
            "owner_description": None,
            "owner_aliases": [],
            **stored,
        }

    def add_source(
        self, concept_id: str, entity_id: str, *, name: str | None = None, **fields: Any
    ) -> None:
        entity = self.entities[entity_id]
        bound = fields.pop("bound", True)
        self.sources.append(
            {
                "concept_id": concept_id,
                "entity_id": entity_id,
                "name": name if name is not None else self.concepts[concept_id]["name"],
                "description": fields.pop("description", None),
                "aliases": fields.pop("aliases", []),
                "symbol_id": fields.pop("symbol_id", None),
                "symbol_kind": fields.pop("symbol_kind", None),
                "extractor_version": fields.pop("extractor_version", "text-extractor/v1/x"),
                "first_seen_at": self._next(),
                "last_seen_at": fields.pop("last_seen_at", None) or self._next(),
                "entity_content_hash": entity["content_hash"] if bound else None,
                "entity_classification": entity["classification"] if bound else None,
                "tenant": "default",
                **fields,
            }
        )

    def add_edge(
        self,
        edge_id: str,
        from_id: str,
        to_id: str,
        *,
        evidence: list[tuple[str, float]],
        state: str = "candidate",
        relationship_type: str = "depends_on",
        bound: bool = True,
        spans: dict[str, str] | None = None,
    ) -> None:
        now = self._next()
        self.edges[edge_id] = {
            "edge_id": edge_id,
            "tenant": "default",
            "type": relationship_type,
            "from_concept_id": from_id,
            "to_concept_id": to_id,
            "state": state,
            "confidence": max([c for _, c in evidence], default=0.0),
            "extractor_version": "stored-version",
            "created_at": now,
            "updated_at": now,
            "tombstoned_at": None,
        }
        for entity_id, confidence in evidence:
            entity = self.entities[entity_id]
            self.evidence.append(
                {
                    "evidence_id": len(self.evidence) + 1,
                    "edge_id": edge_id,
                    "entity_id": entity_id,
                    "confidence": confidence,
                    "span": (spans or {}).get(entity_id),
                    "extractor_version": f"ev-{entity_id}",
                    "created_at": self._next(),
                    "entity_content_hash": entity["content_hash"] if bound else None,
                    "entity_classification": entity["classification"] if bound else None,
                }
            )

    # --- reads ------------------------------------------------------------

    async def list_vocabulary(self) -> list[dict[str, Any]]:
        return [
            {"name": n, "description": "", "inverse": None, "directed": True, "deprecated_at": None}
            for n in sorted(self.vocab)
        ]

    def _list_row(self, concept: dict[str, Any]) -> dict[str, Any]:
        keys = (
            "concept_id",
            "tenant",
            "name",
            "dedupe_key",
            "state",
            "confidence",
            "aliases",
            "symbol_id",
            "symbol_kind",
            "updated_at",
            "tombstoned_at",
        )
        return {k: concept[k] for k in keys}

    async def list_concepts(self, *, tenant, states, search, include_tombstoned, scan_limit):
        self.calls.append(("list_concepts", {"scan_limit": scan_limit, "search": search}))
        rows = []
        for concept in sorted(self.concepts.values(), key=lambda c: c["updated_at"], reverse=True):
            if states and concept["state"] not in states:
                continue
            if not include_tombstoned and concept["state"] == "tombstoned":
                continue
            if search:
                names = [concept["name"], concept["owner_name"] or ""] + [
                    s["name"] or ""
                    for s in self.sources
                    if s["concept_id"] == concept["concept_id"]
                ]
                if not any(search.lower() in n.lower() for n in names):
                    continue
            rows.append(self._list_row(concept))
        return rows[:scan_limit]

    async def get_concept(self, *, tenant, concept_id):
        concept = self.concepts.get(concept_id)
        if concept is None:
            return None
        data = {k: v for k, v in concept.items() if not k.startswith("owner_")}
        data["neighbours_confirmed"], data["neighbours_candidate"] = [], []
        for edge in self.edges.values():
            if concept_id not in (edge["from_concept_id"], edge["to_concept_id"]):
                continue
            if edge["state"] == "tombstoned":
                continue
            peer_id = (
                edge["to_concept_id"]
                if edge["from_concept_id"] == concept_id
                else edge["from_concept_id"]
            )
            data[f"neighbours_{edge['state']}"].append(
                {
                    "edge": dict(edge),
                    "peer": self._list_row(self.concepts[peer_id]),
                    "evidence_entity_ids": [
                        e["entity_id"] for e in self.evidence if e["edge_id"] == edge["edge_id"]
                    ],
                }
            )
        return data

    async def list_edges(
        self,
        *,
        tenant,
        state,
        relationship_type,
        scan_limit,
        document_id=None,
        newest_first=False,
    ):
        self.calls.append(
            (
                "list_edges",
                {
                    "relationship_type": relationship_type,
                    "document_id": document_id,
                    "newest_first": newest_first,
                },
            )
        )

        def in_document(edge_id: str) -> bool:
            return any(
                row["edge_id"] == edge_id
                and document_id in (row["entity_id"], self.entities[row["entity_id"]]["parent"])
                for row in self.evidence
            )

        order = (lambda e: e["created_at"]) if newest_first else (lambda e: e["confidence"])
        rows = [
            dict(e)
            for e in sorted(self.edges.values(), key=order, reverse=True)
            if e["state"] != "tombstoned"
            and (state is None or e["state"] == state)
            and (relationship_type is None or e["type"] == relationship_type)
            and (document_id is None or in_document(e["edge_id"]))
        ]
        return rows[:scan_limit]

    async def traverse(self, *, tenant, concept_id, types, depth, limit, include_candidates):
        if types and not set(types) <= self.vocab:
            raise ValueError("unknown relationship type")
        if concept_id not in self.concepts:
            return None
        states = {"confirmed", "candidate"} if include_candidates else {"confirmed"}
        edges = [
            dict(e)
            for e in self.edges.values()
            if e["state"] in states and (not types or e["type"] in types)
        ]
        # Every concept within `depth` over any edge, as the AGE candidate query does.
        ids = reachable_ids(concept_id=concept_id, edges=edges, depth=depth, limit=limit * 10)
        return {
            "nodes": [self._list_row(self.concepts[i]) for i in ids],
            "edges": [
                e for e in edges if e["from_concept_id"] in ids and e["to_concept_id"] in ids
            ],
        }

    async def current_community_run(self, *, tenant):
        # No community run stored (FakeCommunityStore adds them).
        return None

    async def load_entitlement_inputs(self, *, tenant, concept_ids, edge_ids):
        self.calls.append(
            ("load_entitlement_inputs", {"concept_ids": concept_ids, "edge_ids": edge_ids})
        )
        heads, sources, evidence = {}, [], []
        for concept_id in concept_ids:
            concept = self.concepts.get(concept_id)
            if concept is None:
                continue
            heads[concept_id] = {
                "name": concept["name"],
                "dedupe_key": concept["dedupe_key"],
                "source_entity_id": concept["source_entity_id"],
                "owner_name": concept["owner_name"],
                "owner_description": concept["owner_description"],
                "owner_aliases": list(concept["owner_aliases"]),
            }
            for row in self.sources:
                if row["concept_id"] == concept_id:
                    sources.append({**row, **self._entity_columns(row["entity_id"])})
        for row in self.evidence:
            if row["edge_id"] in edge_ids:
                evidence.append({**row, **self._entity_columns(row["entity_id"])})
        return heads, sources, evidence

    async def concepts_by_evidence(
        self, *, tenant, entity_ids, known_concept_ids, concept_limit, edge_limit
    ):
        self.calls.append(("concepts_by_evidence", {"entity_ids": list(entity_ids)}))
        found: dict[str, set[str]] = {}
        for row in self.sources:
            entity = self.entities[row["entity_id"]]
            current = (
                row["entity_content_hash"] == entity["content_hash"]
                and row["entity_classification"] == entity["classification"]
            )
            if (
                row["entity_id"] in entity_ids
                and current
                and self.concepts[row["concept_id"]]["state"] != "tombstoned"
            ):
                found.setdefault(row["concept_id"], set()).add(row["entity_id"])
        ordered = sorted(found, key=lambda c: (-len(found[c]), c))[:concept_limit]
        concepts = [
            {**self._list_row(self.concepts[c]), "evidence_entity_ids": sorted(found[c])}
            for c in ordered
        ]
        if not concepts:
            return [], []
        ids = {*ordered, *known_concept_ids}
        edges = [
            dict(e)
            for e in self.edges.values()
            if e["state"] == "confirmed"
            and e["from_concept_id"] in ids
            and e["to_concept_id"] in ids
        ]
        return concepts, edges[:edge_limit]

    def _entity_columns(self, entity_id: str) -> dict[str, Any]:
        entity = self.entities[entity_id]
        parent = self.entities.get(entity["parent"]) if entity["parent"] else None
        return {
            **{k: entity[k] for k in ("content_hash", "classification", "source", "source_uri")},
            "entity_title": entity["title"],
            "entity_parent_id": entity["parent"],
            "heading_path": entity["heading_path"],
            "chunk_index": entity["chunk_index"],
            "parent_title": parent["title"] if parent else None,
            "parent_classification": parent["classification"] if parent else None,
        }

    async def get_concept_row(self, *, tenant, concept_id):
        concept = self.concepts.get(concept_id)
        return dict(concept) if concept else None

    async def get_edge_row(self, *, tenant, edge_id):
        edge = self.edges.get(edge_id)
        return dict(edge) if edge else None

    async def is_active_vocab(self, name: str) -> bool:
        return name in self.vocab

    # --- writes -----------------------------------------------------------

    async def transition_concept(self, *, tenant, concept_id, state, actor, reason):
        self.calls.append(("transition_concept", {"concept_id": concept_id, "state": state}))
        concept = self.concepts.get(concept_id)
        if concept is None:
            return None
        concept["state"] = state
        self.audit.append(("concept", concept_id))
        return dict(concept)

    async def patch_concept(self, *, tenant, concept_id, actor, reason, changes):
        self.calls.append(("patch_concept", {"concept_id": concept_id, "changes": changes}))
        concept = self.concepts.get(concept_id)
        if concept is None:
            return None
        if "name" in changes:
            concept["name"] = concept["owner_name"] = changes["name"]
            concept["dedupe_key"] = " ".join(changes["name"].lower().split())
        if "description" in changes:
            concept["description"] = concept["owner_description"] = changes["description"]
        if "aliases" in changes:
            concept["aliases"] = concept["owner_aliases"] = list(changes["aliases"])
        self.audit.append(("concept", concept_id))
        return dict(concept)

    async def merge_concepts(self, *, tenant, into_id, from_ids, actor, reason):
        self.calls.append(("merge_concepts", {"into_id": into_id, "from_ids": from_ids}))
        ids = [into_id, *from_ids]
        moving = [
            {
                **row,
                "current": row["entity_content_hash"]
                == self.entities[row["entity_id"]]["content_hash"],
            }
            for row in self.sources
            if row["concept_id"] in ids
        ]
        self.sources = [row for row in self.sources if row["concept_id"] not in ids]
        for row in combine_sources(moving):
            row.pop("current", None)
            self.sources.append({**row, "concept_id": into_id})
        for edge in self.edges.values():
            for key in ("from_concept_id", "to_concept_id"):
                if edge[key] in from_ids:
                    edge[key] = into_id
        for concept_id in from_ids:
            self.concepts[concept_id]["state"] = "tombstoned"
            self.audit.append(("concept", concept_id))
        self.audit.append(("concept", into_id))
        return dict(self.concepts[into_id])

    async def transition_edge(self, *, tenant, edge_id, state, actor, reason):
        self.calls.append(("transition_edge", {"edge_id": edge_id, "state": state}))
        edge = self.edges.get(edge_id)
        if edge is None:
            return None
        edge["state"] = state
        self.audit.append(("edge", edge_id))
        return dict(edge)

    async def patch_edge(self, *, tenant, edge_id, actor, reason, changes):
        self.calls.append(("patch_edge", {"edge_id": edge_id, "changes": changes}))
        edge = self.edges.get(edge_id)
        if edge is None:
            return None
        edge.update({"type": changes.get("type", edge["type"]), **changes})
        self.audit.append(("edge", edge_id))
        return dict(edge)

    async def create_vocabulary(self, *, tenant, actor, data):
        self.vocab.add(data["name"])
        return {**data, "deprecated_at": None}

    async def patch_vocabulary(self, *, tenant, name, actor, changes):
        return {
            "name": name,
            "description": changes.get("description", ""),
            "inverse": None,
            "directed": True,
            "deprecated_at": None,
        }

    async def deprecate_vocabulary(self, *, tenant, name, actor, reason):
        return {
            "name": name,
            "description": "",
            "inverse": None,
            "directed": True,
            "deprecated_at": T0,
        }

    def writes(self) -> list[str]:
        return [
            name
            for name, _ in self.calls
            if name not in {"list_concepts", "load_entitlement_inputs"}
        ]


class OntologyFakeStore(FakeGraphStore):
    """FakeGraphStore plus kinds, labels, lineage and links (add-domain-ontology).

    Lineage inputs snapshot the entity when written, so a later
    `reclassify` leaves the snapshot alone, as in Postgres.
    """

    def __init__(self) -> None:
        super().__init__()
        self.kinds: dict[str, dict[str, Any]] = {}
        self.labels: list[dict[str, Any]] = []
        self.provenance: list[dict[str, Any]] = []
        self.inputs: list[dict[str, Any]] = []
        self.links: dict[str, dict[str, Any]] = {}
        self.link_evidence: list[dict[str, Any]] = []
        self.link_vocab = {"implemented_by", "documented_in", "mentioned_in"}

    # --- builders ---------------------------------------------------------

    def reclassify(self, entity_id: str, classification: str) -> None:
        self.entities[entity_id]["classification"] = classification

    def add_provenance(
        self,
        target_kind: str,
        target_id: str,
        activity: str = "extraction",
        *,
        entity_ids: list[str] = (),  # type: ignore[assignment]
        detail: dict[str, Any] | None = None,
        agent: str = "model:ollama/m@text-extractor/v2",
    ) -> int:
        pid = len(self.provenance) + 1
        self.provenance.append(
            {
                "provenance_id": pid,
                "tenant": "default",
                "target_kind": target_kind,
                "target_id": target_id,
                "activity": activity,
                "activity_id": f"00000000-0000-0000-0000-{pid:012d}",
                "agent": agent,
                "detail": dict(detail or {}),
                "at": self._next(),
            }
        )
        for entity_id in entity_ids:
            entity = self.entities[entity_id]
            self.inputs.append(
                {
                    "provenance_id": pid,
                    "role": "derived_from",
                    "entity_id": entity_id,
                    "source": entity["source"],
                    "source_uri": entity["source_uri"],
                    "source_revision": "r1",
                    "content_hash": entity["content_hash"],
                    "classification": entity["classification"],
                    "title": entity_id,
                    "parent_entity_id": None,
                    "element_kind": None,
                    "element_id": None,
                }
            )
        return pid

    def add_kind(
        self,
        kind_id: str,
        name: str,
        *,
        state: str = "candidate",
        origin: str = "induced",
        inputs: list[str] | None = None,
        definition: str | None = None,
        parent: str | None = None,
    ) -> int | None:
        """A kind whose name (and definition) cite `inputs`; None inputs = owner-written."""
        now = self._next()
        self.kinds[kind_id] = {
            "kind_id": kind_id,
            "tenant": "default",
            "dedupe_key": name.lower(),
            "parent_kind_id": parent,
            "iri": None,
            "origin": origin,
            "state": state,
            "created_at": now,
            "updated_at": now,
            "tombstoned_at": None,
        }
        pid = None
        if inputs is not None:
            pid = self.add_provenance("kind", kind_id, "kind_induction", entity_ids=inputs)
        label_state = "confirmed" if state == "confirmed" else "candidate"
        self.add_label(kind_id, "name", name, state=label_state, provenance_id=pid)
        if definition:
            self.add_label(kind_id, "definition", definition, state=label_state, provenance_id=pid)
        return pid

    def add_label(
        self,
        kind_id: str,
        field: str,
        value: str,
        *,
        state: str = "candidate",
        provenance_id: int | None = None,
        inputs: list[str] | None = None,
    ) -> str:
        if inputs is not None:
            provenance_id = self.add_provenance(
                "kind", kind_id, "kind_induction", entity_ids=inputs
            )
        label_id = f"{kind_id}-{field}-{len(self.labels)}"
        self.labels.append(
            {
                "label_id": label_id,
                "kind_id": kind_id,
                "field": field,
                "value": value,
                "dedupe_key": value.lower(),
                "state": state,
                "origin": "induced" if provenance_id else "manual",
                "provenance_id": provenance_id,
                "created_at": self._next(),
            }
        )
        return label_id

    def assign_kind(self, concept_id: str, kind_id: str, *, inputs: list[str] | None) -> None:
        pid = None
        if inputs is not None:
            pid = self.add_provenance(
                "concept",
                concept_id,
                "classification",
                entity_ids=inputs,
                detail={"kind_id": kind_id},
            )
        self.concepts[concept_id]["kind_id"] = kind_id
        self.concepts[concept_id]["kind_provenance_id"] = pid

    def add_link(
        self,
        link_id: str,
        concept_id: str,
        *,
        entity_id: str | None = None,
        target_iri: str | None = None,
        origin: str = "manual",
        evidence: list[str] = (),  # type: ignore[assignment]
        link_type: str = "mentioned_in",
    ) -> None:
        now = self._next()
        self.links[link_id] = {
            "link_id": link_id,
            "tenant": "default",
            "concept_id": concept_id,
            "link_type": link_type,
            "entity_id": entity_id,
            "target_iri": target_iri,
            "label": None,
            "origin": origin,
            "state": "candidate",
            "confidence": None,
            "created_at": now,
            "updated_at": now,
            "tombstoned_at": None,
        }
        for eid in evidence:
            entity = self.entities[eid]
            self.link_evidence.append(
                {
                    "link_id": link_id,
                    "entity_id": eid,
                    "entity_content_hash": entity["content_hash"],
                    "entity_classification": entity["classification"],
                    "created_at": now,
                }
            )

    # --- reads ------------------------------------------------------------

    def _list_row(self, concept: dict[str, Any]) -> dict[str, Any]:
        return {**super()._list_row(concept), "kind_id": concept.get("kind_id")}

    async def load_entitlement_inputs(self, *, tenant, concept_ids, edge_ids):
        heads, sources, evidence = await super().load_entitlement_inputs(
            tenant=tenant, concept_ids=concept_ids, edge_ids=edge_ids
        )
        for concept_id, head in heads.items():
            concept = self.concepts[concept_id]
            head["state"] = concept["state"]
            head["kind_id"] = concept.get("kind_id")
            head["kind_provenance_id"] = concept.get("kind_provenance_id")
        return heads, sources, evidence

    async def load_ontology_inputs(
        self, *, tenant, kind_ids, link_ids, provenance_ids, entity_ids, merged_concept_ids
    ):
        self.calls.append(("load_ontology_inputs", {"kind_ids": list(kind_ids)}))
        out: dict[str, Any] = {
            "kinds": {},
            "labels": {},
            "links": {},
            "link_evidence": [],
            "inputs": {},
            "entities": {},
            "merges": {},
        }
        pids = {int(p) for p in provenance_ids}
        wanted = set(kind_ids)
        wanted |= {self.kinds[k]["parent_kind_id"] for k in wanted if k in self.kinds} - {None}
        for kind_id in wanted:
            if kind_id in self.kinds:
                out["kinds"][kind_id] = dict(self.kinds[kind_id])
                out["labels"][kind_id] = [
                    dict(lb) for lb in self.labels if lb["kind_id"] == kind_id
                ]
                pids |= {
                    lb["provenance_id"] for lb in out["labels"][kind_id] if lb["provenance_id"]
                }
        for link_id in link_ids:
            if link_id in self.links:
                out["links"][link_id] = dict(self.links[link_id])
                if self.links[link_id]["entity_id"]:
                    entity_ids = [*entity_ids, self.links[link_id]["entity_id"]]
        out["link_evidence"] = [
            {**row, **self._entity_columns(row["entity_id"])}
            for row in self.link_evidence
            if row["link_id"] in link_ids
        ]
        for row in self.provenance:
            if (
                row["activity"] == "merge"
                and row["target_kind"] == "concept"
                and row["target_id"] in merged_concept_ids
            ):
                out["merges"].setdefault(row["target_id"], []).append(row["provenance_id"])
                pids.add(row["provenance_id"])
        for pid in pids:
            out["inputs"][pid] = []
        for row in self.inputs:
            if row["provenance_id"] in pids:
                current = self.entities.get(row["entity_id"])
                out["inputs"][row["provenance_id"]].append(
                    {
                        **row,
                        "entity_exists": current is not None,
                        "current_classification": current and current["classification"],
                        "current_source": current and current["source"],
                        "current_source_uri": current and current["source_uri"],
                    }
                )
        for eid in entity_ids:
            if eid in self.entities:
                out["entities"][eid] = {**self.entities[eid], "entity_id": eid}
        return out

    async def list_kinds(self, *, tenant, states, scan_limit):
        return [dict(k) for k in self.kinds.values() if k["state"] in states][:scan_limit]

    async def get_kind_row(self, *, tenant, kind_id):
        kind = self.kinds.get(kind_id)
        return dict(kind) if kind else None

    async def get_label_kind(self, *, tenant, label_id):
        return next((lb["kind_id"] for lb in self.labels if lb["label_id"] == label_id), None)

    async def transition_kind(self, *, tenant, kind_id, state, actor, reason):
        self.calls.append(("transition_kind", {"kind_id": kind_id, "state": state}))
        kind = self.kinds.get(kind_id)
        if kind is None:
            return None
        kind["state"] = state
        if state == "confirmed":
            for label in self.labels:
                if label["kind_id"] == kind_id and label["field"] != "alias":
                    label["state"] = "confirmed"
        self.audit.append(("kind", kind_id))
        return dict(kind)

    async def patch_kind(self, *, tenant, kind_id, actor, reason, changes):
        self.calls.append(("patch_kind", {"kind_id": kind_id, "changes": changes}))
        self.audit.append(("kind", kind_id))
        return dict(self.kinds[kind_id])

    async def review_alias(self, *, tenant, kind_id, label_id, state, actor, reason):
        self.calls.append(("review_alias", {"label_id": label_id, "state": state}))
        for label in self.labels:
            if label["label_id"] == label_id:
                label["state"] = state
                self.audit.append(("kind", kind_id))
                return dict(label)
        return None

    async def list_concept_links(self, *, tenant, concept_id, include_tombstoned=False):
        return [dict(r) for r in self.links.values() if r["concept_id"] == concept_id]

    async def get_link_row(self, *, tenant, link_id):
        link = self.links.get(link_id)
        return dict(link) if link else None

    async def create_link(
        self, *, tenant, concept_id, actor, link_type, entity_id, target_iri, label, state
    ):
        self.calls.append(("create_link", {"concept_id": concept_id}))
        if link_type not in self.link_vocab:
            raise ValueError("link_type_deprecated_or_unknown")
        for link in self.links.values():
            if (link["concept_id"], link["link_type"], link["entity_id"] or link["target_iri"]) == (
                concept_id,
                link_type,
                entity_id or target_iri,
            ):
                raise ValueError("link_exists")
        link_id = f"link-{len(self.links) + 1}"
        self.add_link(
            link_id, concept_id, entity_id=entity_id, target_iri=target_iri, link_type=link_type
        )
        self.links[link_id].update({"state": state, "label": label})
        self.audit.append(("link", link_id))
        return dict(self.links[link_id])

    async def transition_link(self, *, tenant, link_id, state, actor, reason):
        self.calls.append(("transition_link", {"link_id": link_id}))
        link = self.links.get(link_id)
        if link is None:
            return None
        link["state"] = state
        self.audit.append(("link", link_id))
        return dict(link)

    async def list_link_vocab(self):
        return [
            {"name": n, "description": "", "deprecated_at": None} for n in sorted(self.link_vocab)
        ]

    async def lineage_rows(self, *, tenant, target_kind, target_id, limit):
        out, frontier, seen = [], [(target_kind, target_id, None)], set()
        while frontier:
            kind, element_id, via = frontier.pop(0)
            for row in sorted(self.provenance, key=lambda r: r["at"], reverse=True):
                if (row["target_kind"], row["target_id"]) != (kind, element_id):
                    continue
                if row["provenance_id"] in seen:
                    continue
                seen.add(row["provenance_id"])
                out.append({**row, "detail": dict(row["detail"]), "via": via})
                for absorbed in row["detail"].get("merged_ids") or []:
                    frontier.append(
                        (kind, absorbed, {"element_kind": kind, "element_id": absorbed})
                    )
        return out[:limit]


class FakeCommunityStore(OntologyFakeStore):
    """`OntologyFakeStore` plus stored community runs, members and summaries."""

    def __init__(self) -> None:
        super().__init__()
        self.run: dict[str, Any] | None = None
        self.communities: dict[str, dict[str, Any]] = {}

    def add_run(self, run_id: str = "run-1") -> None:
        self.run = {"run_id": run_id, "finished_at": T0}

    def add_community(
        self,
        community_id: str,
        members: list[str],
        *,
        summary: str | None = None,
        sources: list[str] | None = None,
        source_count: int | None = None,
    ) -> None:
        """Store a community; `sources` are recorded at the entities' current revision."""
        stored_summary = None
        if summary is not None:
            recorded = [
                {
                    "entity_id": e,
                    "entity_content_hash": self.entities[e]["content_hash"],
                    "entity_classification": self.entities[e]["classification"] or "",
                }
                for e in dict.fromkeys(sources or [])
            ]
            stored_summary = {
                "summary": summary,
                "source_count": source_count if source_count is not None else len(recorded),
                "sources": recorded,
            }
        self.communities[community_id] = {
            "size": len(members),
            "members": list(members),
            "summary": stored_summary,
        }

    async def current_community_run(self, *, tenant):
        return dict(self.run) if self.run else None

    async def community_window(self, *, tenant, run_id, limit):
        return sorted(self.communities)[:limit]

    async def communities_of_concepts(self, *, tenant, run_id, concept_ids):
        self.calls.append(("communities_of_concepts", {"concept_ids": list(concept_ids)}))
        return {
            m: cid for cid, c in self.communities.items() for m in c["members"] if m in concept_ids
        }

    async def load_communities(self, *, tenant, run_id, community_ids, summaries):
        self.calls.append(
            ("load_communities", {"community_ids": list(community_ids), "summaries": summaries})
        )
        out = {}
        for cid in community_ids:
            c = self.communities.get(cid)
            if c is None:
                continue
            members = [m for m in c["members"] if m in self.concepts]  # deleted cascade away
            summary = None
            if summaries and c["summary"] is not None:
                summary = {
                    **c["summary"],
                    "sources": [
                        dict(s) for s in c["summary"]["sources"] if s["entity_id"] in self.entities
                    ],
                }
            out[cid] = {
                "size": c["size"],
                "members": [self._list_row(self.concepts[m]) for m in members],
                "edges": [
                    dict(e)
                    for e in self.edges.values()
                    if e["state"] == "confirmed"
                    and e["from_concept_id"] in members
                    and e["to_concept_id"] in members
                ],
                "summary": summary,
            }
        return out
