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
    ) -> None:
        self.entities[entity_id] = {
            "content_hash": content_hash,
            "classification": classification,
            "source": "git",
            "source_uri": f"git://repo/{entity_id}",
            "tombstoned_at": T0 if tombstoned else None,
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

    async def list_edges(self, *, tenant, state, relationship_type, scan_limit):
        rows = [
            dict(e)
            for e in sorted(self.edges.values(), key=lambda e: e["confidence"], reverse=True)
            if e["state"] != "tombstoned"
            and (state is None or e["state"] == state)
            and (relationship_type is None or e["type"] == relationship_type)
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

    def _entity_columns(self, entity_id: str) -> dict[str, Any]:
        entity = self.entities[entity_id]
        return {k: entity[k] for k in ("content_hash", "classification", "source", "source_uri")}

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
