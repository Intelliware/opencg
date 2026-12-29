"""Postgres + Apache AGE access for the knowledge graph."""

from __future__ import annotations

import contextlib
import json
import re
import uuid
from typing import Any

import asyncpg
from opencg_shared.metrics import record_audit_write

from opencg_pipeline.graph.age import (
    delete_reflected_edge,
    reflect_concept,
    reflect_edge,
)
from opencg_pipeline.graph.lineage import principal_agent, ref, write_provenance
from opencg_pipeline.storage.communities import CommunityStoreMixin
from opencg_pipeline.storage.ontology import OntologyStoreMixin
from opencg_pipeline.storage.ossie import OssieStoreMixin

_RELATION_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_AGE_SERVER_SETTINGS = {"search_path": 'ag_catalog, "$user", public'}


class GraphStore(OntologyStoreMixin, OssieStoreMixin, CommunityStoreMixin):
    def __init__(self, dsn: str) -> None:
        self._dsn = dsn
        self._pool: asyncpg.Pool | None = None

    async def connect(self) -> None:
        if self._pool is None:
            self._pool = await asyncpg.create_pool(
                self._dsn,
                min_size=1,
                max_size=8,
                server_settings=_AGE_SERVER_SETTINGS,
            )

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    def _require_pool(self) -> asyncpg.Pool:
        if self._pool is None:
            raise RuntimeError("GraphStore.connect() must be called first")
        return self._pool

    async def list_vocabulary(self) -> list[dict[str, Any]]:
        async with self._require_pool().acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT name, description, inverse, directed, deprecated_at
                FROM opencg.relationship_vocab
                ORDER BY name
                """
            )
        return [dict(row) for row in rows]

    async def list_concepts(
        self,
        *,
        tenant: str,
        states: list[str],
        search: str | None,
        include_tombstoned: bool,
        scan_limit: int,
    ) -> list[dict[str, Any]]:
        """Up to `scan_limit` matching concepts in list order, before entitlement.

        `search` matches the stored name, the owner-set name or any source's
        name, so a caller can find a concept by the name their own sources use;
        the route re-checks the match against the projected name.
        """
        clauses = ["tenant = $1"]
        params: list[Any] = [tenant]
        if states:
            params.append(states)
            clauses.append(f"state = ANY(${len(params)}::text[])")
        if not include_tombstoned:
            clauses.append("state <> 'tombstoned'")
        if search:
            params.append(f"%{search}%")
            n = len(params)
            clauses.append(
                f"(name ILIKE ${n} OR owner_name ILIKE ${n} OR EXISTS ("
                "SELECT 1 FROM opencg.concept_source cs "
                f"WHERE cs.tenant = concept.tenant AND cs.concept_id = concept.concept_id "
                f"AND cs.name ILIKE ${n}))"
            )
        where = " AND ".join(clauses)
        async with self._require_pool().acquire() as conn:
            rows = await conn.fetch(
                f"""
                SELECT concept_id::text, tenant, name, dedupe_key, state, confidence,
                       aliases, symbol_id, symbol_kind, updated_at, tombstoned_at,
                       kind_id::text
                FROM opencg.concept
                WHERE {where}
                ORDER BY updated_at DESC, concept_id
                LIMIT ${len(params) + 1}
                """,
                *params,
                scan_limit,
            )
        return [dict(row) for row in rows]

    async def get_concept(self, *, tenant: str, concept_id: str) -> dict[str, Any] | None:
        if not _is_uuid(concept_id):
            return None
        async with self._require_pool().acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT concept_id::text, tenant, name, dedupe_key, description,
                       aliases, state, confidence, extractor_version,
                       source_entity_id::text, symbol_id, symbol_kind,
                       created_at, updated_at, tombstoned_at
                FROM opencg.concept
                WHERE tenant = $1 AND concept_id = $2
                """,
                tenant,
                concept_id,
            )
            if row is None:
                return None
            neighbours = await conn.fetch(
                """
                SELECT e.edge_id::text, e.tenant, e.type,
                       e.from_concept_id::text, e.to_concept_id::text,
                       e.state, e.confidence, e.extractor_version,
                       e.created_at, e.updated_at, e.tombstoned_at,
                       peer.concept_id::text AS peer_concept_id,
                       peer.tenant AS peer_tenant, peer.name AS peer_name,
                       peer.state AS peer_state, peer.confidence AS peer_confidence,
                       peer.aliases AS peer_aliases, peer.symbol_id AS peer_symbol_id,
                       peer.symbol_kind AS peer_symbol_kind,
                       peer.updated_at AS peer_updated_at,
                       peer.tombstoned_at AS peer_tombstoned_at,
                       COALESCE(array_agg(ev.entity_id::text)
                         FILTER (WHERE ev.entity_id IS NOT NULL), '{}') AS evidence_entity_ids
                FROM opencg.relationship_edge e
                JOIN opencg.concept peer
                  ON peer.tenant = e.tenant AND peer.concept_id = CASE
                    WHEN e.from_concept_id = $2 THEN e.to_concept_id
                    ELSE e.from_concept_id
                  END
                LEFT JOIN opencg.relationship_evidence ev ON ev.edge_id = e.edge_id
                WHERE e.tenant = $1
                  AND (e.from_concept_id = $2 OR e.to_concept_id = $2)
                  AND e.state <> 'tombstoned'
                  AND peer.state <> 'tombstoned'
                GROUP BY e.edge_id, peer.concept_id
                ORDER BY e.state, e.confidence DESC
                """,
                tenant,
                concept_id,
            )
        data = dict(row)
        data["neighbours_confirmed"] = []
        data["neighbours_candidate"] = []
        for item in neighbours:
            n = dict(item)
            neighbour = {
                "edge": {
                    key: n[key]
                    for key in (
                        "edge_id",
                        "tenant",
                        "type",
                        "from_concept_id",
                        "to_concept_id",
                        "state",
                        "confidence",
                        "extractor_version",
                        "created_at",
                        "updated_at",
                        "tombstoned_at",
                    )
                },
                "peer": {
                    "concept_id": n["peer_concept_id"],
                    "tenant": n["peer_tenant"],
                    "name": n["peer_name"],
                    "state": n["peer_state"],
                    "confidence": n["peer_confidence"],
                    "aliases": n["peer_aliases"],
                    "symbol_id": n["peer_symbol_id"],
                    "symbol_kind": n["peer_symbol_kind"],
                    "updated_at": n["peer_updated_at"],
                    "tombstoned_at": n["peer_tombstoned_at"],
                },
                "evidence_entity_ids": n["evidence_entity_ids"],
            }
            data[f"neighbours_{n['state']}"].append(neighbour)
        return data

    async def list_edges(
        self,
        *,
        tenant: str,
        state: str | None,
        relationship_type: str | None,
        scan_limit: int,
        document_id: str | None = None,
        newest_first: bool = False,
    ) -> list[dict[str, Any]]:
        """Up to `scan_limit` matching edges in list order, before entitlement.

        `document_id` keeps edges with any evidence in that document (a chunk
        of it, or the document itself); the route re-checks it against the
        caller's entitled evidence. The window is the most confident edges, or
        the newest with `newest_first`.
        """
        clauses = ["e.tenant = $1", "e.state <> 'tombstoned'"]
        params: list[Any] = [tenant]
        if state:
            params.append(state)
            clauses.append(f"e.state = ${len(params)}")
        if relationship_type:
            params.append(relationship_type)
            clauses.append(f"e.type = ${len(params)}")
        if document_id is not None:
            if not _is_uuid(document_id):
                return []
            params.append(document_id)
            n = len(params)
            clauses.append(
                "EXISTS (SELECT 1 FROM opencg.relationship_evidence ev "
                "JOIN opencg.entity en ON en.entity_id = ev.entity_id AND en.tenant = e.tenant "
                f"WHERE ev.edge_id = e.edge_id "
                f"AND (en.entity_id = ${n}::uuid OR en.parent_entity_id = ${n}::uuid))"
            )
        where = " AND ".join(clauses)
        order = (
            "e.created_at DESC, e.edge_id"
            if newest_first
            else "e.confidence DESC, e.created_at DESC, e.edge_id"
        )
        async with self._require_pool().acquire() as conn:
            rows = await conn.fetch(
                f"""
                SELECT e.edge_id::text, e.tenant, e.type,
                       e.from_concept_id::text, e.to_concept_id::text,
                       e.state, e.confidence, e.extractor_version,
                       e.created_at, e.updated_at, e.tombstoned_at
                FROM opencg.relationship_edge e
                WHERE {where}
                ORDER BY {order}
                LIMIT ${len(params) + 1}
                """,
                *params,
                scan_limit,
            )
        return [dict(row) for row in rows]

    async def traverse(
        self,
        *,
        tenant: str,
        concept_id: str,
        types: list[str] | None,
        depth: int,
        limit: int,
        include_candidates: bool,
    ) -> dict[str, list[dict[str, Any]]] | None:
        """Candidate nodes and the edges among them, before entitlement; None when no start.

        `types` is validated first (ValueError), so an unknown type gives the
        same error whether or not the start exists. Reachability is computed by
        the caller over the edges it may see (`reachable_ids`).
        """
        async with self._require_pool().acquire() as conn:
            if types:
                vocab_rows = await conn.fetch(
                    """
                    SELECT name FROM opencg.relationship_vocab
                    WHERE name = ANY($1::text[])
                    """,
                    types,
                )
                valid_types = {row["name"] for row in vocab_rows}
                if valid_types != set(types):
                    raise ValueError("unknown relationship type")
                relation_pattern = ":" + "|".join(
                    sorted(_validated_relation(name) for name in valid_types)
                )
            else:
                relation_pattern = ""
            exists = await conn.fetchval(
                """
                SELECT EXISTS(
                  SELECT 1 FROM opencg.concept
                  WHERE tenant = $1 AND concept_id = $2 AND state <> 'tombstoned'
                )
                """,
                tenant,
                concept_id,
            )
            if not exists:
                return None
            states = ["confirmed", "candidate"] if include_candidates else ["confirmed"]
            params = json.dumps(
                {
                    "concept_id": concept_id,
                    "tenant": tenant,
                    "candidate_limit": min(limit * 10, 2000),
                }
            )
            peer_rows = await conn.fetch(
                f"""
                SELECT concept_id
                FROM ag_catalog.cypher(
                  'opencg',
                  $cypher$
                    MATCH (start:Concept {{concept_id: $concept_id, tenant: $tenant}})
                          -[edges{relation_pattern}*1..{depth} {{tenant: $tenant}}]-
                          (peer:Concept {{tenant: $tenant}})
                    RETURN DISTINCT peer.concept_id
                    LIMIT $candidate_limit
                  $cypher$,
                  $1::ag_catalog.agtype
                ) AS (concept_id ag_catalog.agtype)
                """,
                params,
            )
            ids = [concept_id]
            ids.extend(_agtype_text(row["concept_id"]) for row in peer_rows)
            candidate_ids = list(dict.fromkeys(ids))
            candidate_nodes = await conn.fetch(
                """
                SELECT concept_id::text, tenant, name, dedupe_key, state, confidence,
                       aliases, symbol_id, symbol_kind, updated_at, tombstoned_at
                FROM opencg.concept
                WHERE tenant = $1
                  AND concept_id = ANY($2::uuid[])
                  AND state <> 'tombstoned'
                """,
                tenant,
                candidate_ids,
            )
            active_ids = [str(row["concept_id"]) for row in candidate_nodes]
            edge_rows = await conn.fetch(
                """
                SELECT edge_id::text, tenant, type, from_concept_id::text,
                       to_concept_id::text, state, confidence, extractor_version,
                       created_at, updated_at, tombstoned_at
                FROM opencg.relationship_edge
                WHERE tenant = $1
                  AND from_concept_id = ANY($2::uuid[])
                  AND to_concept_id = ANY($2::uuid[])
                  AND state = ANY($3::text[])
                  AND ($4::text[] IS NULL OR type = ANY($4::text[]))
                ORDER BY confidence DESC
                """,
                tenant,
                active_ids,
                states,
                types,
            )
        return {
            "nodes": [dict(row) for row in candidate_nodes],
            "edges": [dict(row) for row in edge_rows],
        }

    async def load_entitlement_inputs(
        self,
        *,
        tenant: str,
        concept_ids: list[str],
        edge_ids: list[str],
        conn: Any = None,
    ) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        """What graph/entitlement.py needs, in two queries.

        Returns (concept heads by id, source rows, evidence rows); every source
        and evidence row carries its binding and its entity's current
        `content_hash`, `classification`, `source` and `source_uri`, plus the
        entity's title and its parent document's id, title and classification
        (evidence rows also the span and the chunk's heading path and position). With `conn`,
        the queries run on that connection (a caller's snapshot,
        add-document-links D7); otherwise on one from the pool.
        """
        concept_ids = [c for c in concept_ids if _is_uuid(c)]
        edge_ids = [e for e in edge_ids if _is_uuid(e)]
        heads: dict[str, dict[str, Any]] = {}
        sources: list[dict[str, Any]] = []
        evidence: list[dict[str, Any]] = []
        acquire = (
            contextlib.nullcontext(conn) if conn is not None else self._require_pool().acquire()
        )
        async with acquire as conn:
            if concept_ids:
                rows = await conn.fetch(
                    """
                    SELECT c.concept_id::text, c.name AS concept_name, c.dedupe_key,
                           c.source_entity_id::text AS concept_source_entity_id,
                           c.owner_name, c.owner_description, c.owner_aliases,
                           c.state AS concept_state, c.kind_id::text AS concept_kind_id,
                           c.kind_provenance_id AS concept_kind_provenance_id,
                           cs.entity_id::text, cs.name, cs.description, cs.aliases,
                           cs.symbol_id, cs.symbol_kind, cs.extractor_version,
                           cs.last_seen_at, cs.entity_content_hash, cs.entity_classification,
                           e.tenant AS entity_tenant,
                           e.content_hash, e.classification, e.source, e.source_uri,
                           e.title AS entity_title, e.parent_entity_id::text AS entity_parent_id,
                           p.title AS parent_title, p.classification AS parent_classification
                    FROM opencg.concept c
                    LEFT JOIN opencg.concept_source cs
                           ON cs.concept_id = c.concept_id AND cs.tenant = c.tenant
                    LEFT JOIN opencg.entity e
                           ON e.entity_id = cs.entity_id AND e.tenant = c.tenant
                    LEFT JOIN opencg.entity p
                           ON p.entity_id = e.parent_entity_id AND p.tenant = c.tenant
                    WHERE c.tenant = $1 AND c.concept_id = ANY($2::uuid[])
                    """,
                    tenant,
                    concept_ids,
                )
                for row in rows:
                    data = dict(row)
                    heads.setdefault(
                        data["concept_id"],
                        {
                            "name": data["concept_name"],
                            "dedupe_key": data["dedupe_key"],
                            "source_entity_id": data["concept_source_entity_id"],
                            "owner_name": data["owner_name"],
                            "owner_description": data["owner_description"],
                            "owner_aliases": list(data["owner_aliases"] or []),
                            "state": data.get("concept_state"),
                            "kind_id": data.get("concept_kind_id"),
                            "kind_provenance_id": data.get("concept_kind_provenance_id"),
                        },
                    )
                    if data["entity_id"] is not None:
                        sources.append(data)
            if edge_ids:
                rows = await conn.fetch(
                    """
                    SELECT ev.evidence_id, ev.edge_id::text, ev.entity_id::text,
                           ev.confidence, ev.extractor_version, ev.created_at,
                           ev.entity_content_hash, ev.entity_classification, ev.role, ev.span,
                           e.tenant AS entity_tenant,
                           e.content_hash, e.classification, e.source, e.source_uri,
                           e.title AS entity_title, e.parent_entity_id::text AS entity_parent_id,
                           e.metadata->>'heading_path' AS heading_path,
                           CASE WHEN e.metadata->>'chunk_index' ~ '^[0-9]+$'
                                THEN (e.metadata->>'chunk_index')::int END AS chunk_index,
                           p.title AS parent_title, p.classification AS parent_classification
                    FROM opencg.relationship_evidence ev
                    JOIN opencg.relationship_edge ed
                           ON ed.edge_id = ev.edge_id AND ed.tenant = $1
                    JOIN opencg.entity e
                           ON e.entity_id = ev.entity_id AND e.tenant = $1
                    LEFT JOIN opencg.entity p
                           ON p.entity_id = e.parent_entity_id AND p.tenant = $1
                    WHERE ev.edge_id = ANY($2::uuid[])
                    """,
                    tenant,
                    edge_ids,
                )
                evidence = [dict(row) for row in rows]
        return heads, sources, evidence

    async def concepts_by_evidence(
        self,
        *,
        tenant: str,
        entity_ids: list[str],
        known_concept_ids: list[str],
        concept_limit: int,
        edge_limit: int,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Concepts whose current evidence includes any of `entity_ids`, and the confirmed
        edges among those concepts and `known_concept_ids`; both before entitlement.

        One connection, two queries. Each concept row has the list shape plus
        `evidence_entity_ids` (the given entities among its current sources), and
        concepts come most-evidenced first. A source counts only while it still matches
        its entity's revision, as in graph/entitlement.py.
        """
        entity_ids = [e for e in entity_ids if _is_uuid(e)]
        if not entity_ids:
            return [], []
        async with self._require_pool().acquire() as conn:
            concept_rows = await conn.fetch(
                """
                SELECT c.concept_id::text, c.tenant, c.name, c.dedupe_key, c.state,
                       c.confidence, c.aliases, c.symbol_id, c.symbol_kind, c.updated_at,
                       c.tombstoned_at, c.kind_id::text,
                       array_agg(DISTINCT cs.entity_id::text) AS evidence_entity_ids
                FROM opencg.concept_source cs
                JOIN opencg.entity e ON e.entity_id = cs.entity_id
                JOIN opencg.concept c ON c.concept_id = cs.concept_id
                WHERE c.tenant = $1
                  AND c.state <> 'tombstoned'
                  AND cs.entity_id = ANY($2::uuid[])
                  AND cs.entity_content_hash = e.content_hash
                  AND cs.entity_classification = e.classification
                GROUP BY c.concept_id
                ORDER BY count(DISTINCT cs.entity_id) DESC, c.updated_at DESC, c.concept_id
                LIMIT $3
                """,
                tenant,
                entity_ids,
                concept_limit,
            )
            concepts = [dict(row) for row in concept_rows]
            if not concepts:
                return [], []
            ids = list(
                dict.fromkeys(
                    [c["concept_id"] for c in concepts]
                    + [c for c in known_concept_ids if _is_uuid(c)]
                )
            )
            edge_rows = await conn.fetch(
                """
                SELECT e.edge_id::text, e.tenant, e.type,
                       e.from_concept_id::text, e.to_concept_id::text,
                       e.state, e.confidence, e.extractor_version,
                       e.created_at, e.updated_at, e.tombstoned_at
                FROM opencg.relationship_edge e
                WHERE e.tenant = $1
                  AND e.state = 'confirmed'
                  AND e.from_concept_id = ANY($2::uuid[])
                  AND e.to_concept_id = ANY($2::uuid[])
                ORDER BY e.confidence DESC, e.created_at DESC, e.edge_id
                LIMIT $3
                """,
                tenant,
                ids,
                edge_limit,
            )
        return concepts, [dict(row) for row in edge_rows]

    async def get_concept_row(self, *, tenant: str, concept_id: str) -> dict[str, Any] | None:
        if not _is_uuid(concept_id):
            return None
        async with self._require_pool().acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM opencg.concept WHERE tenant = $1 AND concept_id = $2",
                tenant,
                concept_id,
            )
        return dict(row) if row else None

    async def get_edge_row(self, *, tenant: str, edge_id: str) -> dict[str, Any] | None:
        if not _is_uuid(edge_id):
            return None
        async with self._require_pool().acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM opencg.relationship_edge WHERE tenant = $1 AND edge_id = $2",
                tenant,
                edge_id,
            )
        return _edge_text_ids(dict(row)) if row else None

    async def is_active_vocab(self, name: str) -> bool:
        async with self._require_pool().acquire() as conn:
            return bool(await _active_vocab(conn, name))

    async def transition_concept(
        self,
        *,
        tenant: str,
        concept_id: str,
        state: str,
        actor: str,
        reason: str | None,
    ) -> dict[str, Any] | None:
        async with self._require_pool().acquire() as conn:
            async with conn.transaction():
                before = await conn.fetchrow(
                    "SELECT * FROM opencg.concept WHERE tenant = $1 AND concept_id = $2 FOR UPDATE",
                    tenant,
                    concept_id,
                )
                if before is None:
                    return None
                before_data = dict(before)
                if before_data["state"] == state:
                    return before_data
                row = await conn.fetchrow(
                    """
                    UPDATE opencg.concept
                    SET state = $3,
                        tombstoned_at = CASE WHEN $3 = 'tombstoned' THEN COALESCE(tombstoned_at, now()) ELSE NULL END,
                        updated_at = now()
                    WHERE tenant = $1 AND concept_id = $2
                    RETURNING *
                    """,
                    tenant,
                    concept_id,
                    state,
                )
                after = dict(row)
                await reflect_concept(
                    conn,
                    concept_id=str(after["concept_id"]),
                    tenant=tenant,
                    name=after["name"],
                    state=after["state"],
                )
                await _write_audit(
                    conn,
                    actor=actor,
                    tenant=tenant,
                    target_kind="concept",
                    target_id=concept_id,
                    from_state=before_data["state"],
                    to_state=state,
                    reason=reason,
                    before=before_data,
                    after=after,
                )
                await _edit_lineage(
                    conn,
                    tenant=tenant,
                    actor=actor,
                    target_kind="concept",
                    target_id=concept_id,
                    detail={"from_state": before_data["state"], "to_state": state},
                )
                return after

    async def patch_concept(
        self,
        *,
        tenant: str,
        concept_id: str,
        actor: str,
        reason: str | None,
        changes: dict[str, Any],
    ) -> dict[str, Any] | None:
        allowed = {
            key: value
            for key, value in changes.items()
            if key in {"name", "description", "aliases", "kind_id"}
        }
        if not allowed:
            raise ValueError("no editable concept fields supplied")
        kind_change = "kind_id" in allowed
        new_kind = allowed.pop("kind_id", None)
        async with self._require_pool().acquire() as conn:
            async with conn.transaction():
                before = await conn.fetchrow(
                    "SELECT * FROM opencg.concept WHERE tenant = $1 AND concept_id = $2 FOR UPDATE",
                    tenant,
                    concept_id,
                )
                if before is None:
                    return None
                current = dict(before)
                if kind_change and new_kind is not None:
                    live = await conn.fetchval(
                        """
                        SELECT true FROM opencg.concept_kind
                        WHERE tenant = $1 AND kind_id = $2 AND state <> 'tombstoned'
                        """,
                        tenant,
                        new_kind,
                    )
                    if not live:
                        raise ValueError("kind not found")
                name = allowed.get("name", current["name"])
                dedupe_key = _normalise_name(name)
                # Owner-set text reaches every caller who can see the concept
                # (add-graph-entitlement, design D4); the stored columns follow.
                row = await conn.fetchrow(
                    """
                    UPDATE opencg.concept
                    SET name = $3, dedupe_key = $4, description = $5,
                        aliases = $6,
                        owner_name = $7, owner_description = $8, owner_aliases = $9,
                        updated_at = now()
                    WHERE tenant = $1 AND concept_id = $2
                    RETURNING *
                    """,
                    tenant,
                    concept_id,
                    name,
                    dedupe_key,
                    allowed.get("description", current["description"]),
                    allowed.get("aliases", current["aliases"]),
                    allowed["name"] if "name" in allowed else current.get("owner_name"),
                    allowed["description"]
                    if "description" in allowed
                    else current.get("owner_description"),
                    allowed["aliases"]
                    if "aliases" in allowed
                    else list(current.get("owner_aliases") or []),
                )
                after = dict(row)
                await reflect_concept(
                    conn,
                    concept_id=str(after["concept_id"]),
                    tenant=tenant,
                    name=after["name"],
                    state=after["state"],
                )
                fields = sorted([*allowed, *(["kind_id"] if kind_change else [])])
                detail: dict[str, Any] = {"fields": fields}
                if kind_change:
                    detail["kind_id"] = new_kind
                    if new_kind:
                        detail["refs"] = [ref("kind", new_kind)]
                pid = await _edit_lineage(
                    conn,
                    tenant=tenant,
                    actor=actor,
                    target_kind="concept",
                    target_id=concept_id,
                    detail=detail,
                )
                if kind_change:
                    kinded = await conn.fetchrow(
                        """
                        UPDATE opencg.concept SET kind_id = $2, kind_provenance_id = $3
                        WHERE concept_id = $1
                        RETURNING *
                        """,
                        concept_id,
                        new_kind,
                        pid if new_kind else None,
                    )
                    if kinded is not None:
                        after = dict(kinded)
                await _write_audit(
                    conn,
                    actor=actor,
                    tenant=tenant,
                    target_kind="concept",
                    target_id=concept_id,
                    from_state=current["state"],
                    to_state=after["state"],
                    reason=reason or "concept patched",
                    before=current,
                    after=after,
                )
                return after

    async def transition_edge(
        self,
        *,
        tenant: str,
        edge_id: str,
        state: str,
        actor: str,
        reason: str | None,
    ) -> dict[str, Any] | None:
        async with self._require_pool().acquire() as conn:
            async with conn.transaction():
                before = await conn.fetchrow(
                    "SELECT * FROM opencg.relationship_edge WHERE tenant = $1 AND edge_id = $2 FOR UPDATE",
                    tenant,
                    edge_id,
                )
                if before is None:
                    return None
                before_data = dict(before)
                if before_data["state"] == state:
                    return before_data
                row = await conn.fetchrow(
                    """
                    UPDATE opencg.relationship_edge
                    SET state = $3,
                        tombstoned_at = CASE WHEN $3 = 'tombstoned' THEN COALESCE(tombstoned_at, now()) ELSE NULL END,
                        updated_at = now()
                    WHERE tenant = $1 AND edge_id = $2
                    RETURNING *
                    """,
                    tenant,
                    edge_id,
                    state,
                )
                after = dict(row)
                await reflect_edge(
                    conn,
                    edge_id=str(after["edge_id"]),
                    tenant=tenant,
                    relationship_type=after["type"],
                    from_concept_id=str(after["from_concept_id"]),
                    to_concept_id=str(after["to_concept_id"]),
                    state=after["state"],
                    confidence=float(after["confidence"]),
                )
                await _write_audit(
                    conn,
                    actor=actor,
                    tenant=tenant,
                    target_kind="edge",
                    target_id=edge_id,
                    from_state=before_data["state"],
                    to_state=state,
                    reason=reason,
                    before=before_data,
                    after=after,
                )
                await _edit_lineage(
                    conn,
                    tenant=tenant,
                    actor=actor,
                    target_kind="edge",
                    target_id=edge_id,
                    detail={"from_state": before_data["state"], "to_state": state},
                )
                return after

    async def patch_edge(
        self,
        *,
        tenant: str,
        edge_id: str,
        actor: str,
        reason: str | None,
        changes: dict[str, Any],
    ) -> dict[str, Any] | None:
        allowed = {
            key: value
            for key, value in changes.items()
            if key in {"type", "from_concept_id", "to_concept_id"}
        }
        if not allowed:
            raise ValueError("no editable edge fields supplied")
        async with self._require_pool().acquire() as conn:
            async with conn.transaction():
                before = await conn.fetchrow(
                    "SELECT * FROM opencg.relationship_edge WHERE tenant = $1 AND edge_id = $2 FOR UPDATE",
                    tenant,
                    edge_id,
                )
                if before is None:
                    return None
                current = dict(before)
                relationship_type = allowed.get("type", current["type"])
                await _assert_active_vocab(conn, relationship_type)
                row = await conn.fetchrow(
                    """
                    UPDATE opencg.relationship_edge
                    SET type = $3, from_concept_id = $4, to_concept_id = $5,
                        updated_at = now()
                    WHERE tenant = $1 AND edge_id = $2
                    RETURNING *
                    """,
                    tenant,
                    edge_id,
                    relationship_type,
                    allowed.get("from_concept_id", current["from_concept_id"]),
                    allowed.get("to_concept_id", current["to_concept_id"]),
                )
                after = dict(row)
                await delete_reflected_edge(
                    conn,
                    edge_id=edge_id,
                    relationship_type=current["type"],
                )
                await reflect_edge(
                    conn,
                    edge_id=edge_id,
                    tenant=tenant,
                    relationship_type=after["type"],
                    from_concept_id=str(after["from_concept_id"]),
                    to_concept_id=str(after["to_concept_id"]),
                    state=after["state"],
                    confidence=float(after["confidence"]),
                )
                await _write_audit(
                    conn,
                    actor=actor,
                    tenant=tenant,
                    target_kind="edge",
                    target_id=edge_id,
                    from_state=current["state"],
                    to_state=after["state"],
                    reason=reason or "edge patched",
                    before=current,
                    after=after,
                )
                refs = [
                    ref("concept", str(after[k]))
                    for k in ("from_concept_id", "to_concept_id")
                    if k in allowed
                ]
                await _edit_lineage(
                    conn,
                    tenant=tenant,
                    actor=actor,
                    target_kind="edge",
                    target_id=edge_id,
                    detail={"fields": sorted(allowed), "refs": refs},
                )
                return after

    async def create_vocabulary(
        self,
        *,
        tenant: str,
        actor: str,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        name = _validated_relation(data["name"])
        async with self._require_pool().acquire() as conn:
            async with conn.transaction():
                existing = await conn.fetchrow(
                    "SELECT * FROM opencg.relationship_vocab WHERE name = $1",
                    name,
                )
                if existing is not None:
                    raise ValueError("vocab_name_in_use")
                row = await conn.fetchrow(
                    """
                    INSERT INTO opencg.relationship_vocab
                      (name, description, inverse, directed)
                    VALUES ($1, $2, $3, $4)
                    RETURNING *
                    """,
                    name,
                    data.get("description") or "",
                    data.get("inverse"),
                    data.get("directed", True),
                )
                after = dict(row)
                await conn.execute(
                    """
                    SELECT ag_catalog.create_elabel(
                      'opencg'::cstring,
                      $1::text::cstring
                    )
                    """,
                    name,
                )
                await _write_audit(
                    conn,
                    actor=actor,
                    tenant=tenant,
                    target_kind="vocab",
                    target_id=name,
                    from_state=None,
                    to_state="active",
                    reason="vocabulary created",
                    before=None,
                    after=after,
                )
                return after

    async def patch_vocabulary(
        self,
        *,
        tenant: str,
        name: str,
        actor: str,
        changes: dict[str, Any],
    ) -> dict[str, Any] | None:
        async with self._require_pool().acquire() as conn:
            async with conn.transaction():
                before = await conn.fetchrow(
                    "SELECT * FROM opencg.relationship_vocab WHERE name = $1 FOR UPDATE",
                    name,
                )
                if before is None:
                    return None
                current = dict(before)
                row = await conn.fetchrow(
                    """
                    UPDATE opencg.relationship_vocab
                    SET description = $2, inverse = $3, directed = $4
                    WHERE name = $1
                    RETURNING *
                    """,
                    name,
                    changes.get("description", current["description"]),
                    changes.get("inverse", current["inverse"]),
                    changes.get("directed", current["directed"]),
                )
                after = dict(row)
                await _write_audit(
                    conn,
                    actor=actor,
                    tenant=tenant,
                    target_kind="vocab",
                    target_id=name,
                    from_state="active" if current["deprecated_at"] is None else "deprecated",
                    to_state="active" if after["deprecated_at"] is None else "deprecated",
                    reason="vocabulary patched",
                    before=current,
                    after=after,
                )
                return after

    async def deprecate_vocabulary(
        self, *, tenant: str, name: str, actor: str, reason: str | None
    ) -> dict[str, Any] | None:
        async with self._require_pool().acquire() as conn:
            async with conn.transaction():
                before = await conn.fetchrow(
                    "SELECT * FROM opencg.relationship_vocab WHERE name = $1 FOR UPDATE",
                    name,
                )
                if before is None:
                    return None
                current = dict(before)
                if current["deprecated_at"] is not None:
                    return current
                row = await conn.fetchrow(
                    """
                    UPDATE opencg.relationship_vocab
                    SET deprecated_at = now()
                    WHERE name = $1
                    RETURNING *
                    """,
                    name,
                )
                after = dict(row)
                await _write_audit(
                    conn,
                    actor=actor,
                    tenant=tenant,
                    target_kind="vocab",
                    target_id=name,
                    from_state="active",
                    to_state="deprecated",
                    reason=reason,
                    before=current,
                    after=after,
                )
                return after

    async def merge_concepts(
        self,
        *,
        tenant: str,
        into_id: str,
        from_ids: list[str],
        actor: str,
        reason: str | None,
    ) -> dict[str, Any] | None:
        source_ids = list(dict.fromkeys(item for item in from_ids if item != into_id))
        if not source_ids:
            raise ValueError("from_ids must contain a concept other than into_id")
        async with self._require_pool().acquire() as conn:
            async with conn.transaction():
                into_row = await conn.fetchrow(
                    "SELECT * FROM opencg.concept WHERE tenant = $1 AND concept_id = $2 FOR UPDATE",
                    tenant,
                    into_id,
                )
                if into_row is None:
                    return None
                sources = await conn.fetch(
                    """
                    SELECT * FROM opencg.concept
                    WHERE tenant = $1 AND concept_id = ANY($2::uuid[])
                    FOR UPDATE
                    """,
                    tenant,
                    source_ids,
                )
                if len(sources) != len(source_ids):
                    raise ValueError("one or more merge source concepts were not found")

                edges = await conn.fetch(
                    """
                    SELECT * FROM opencg.relationship_edge
                    WHERE tenant = $1
                      AND (from_concept_id = ANY($2::uuid[])
                        OR to_concept_id = ANY($2::uuid[]))
                    FOR UPDATE
                    """,
                    tenant,
                    source_ids,
                )
                for edge_row in edges:
                    edge = dict(edge_row)
                    edge_id = str(edge["edge_id"])
                    new_from = (
                        into_id
                        if str(edge["from_concept_id"]) in source_ids
                        else str(edge["from_concept_id"])
                    )
                    new_to = (
                        into_id
                        if str(edge["to_concept_id"]) in source_ids
                        else str(edge["to_concept_id"])
                    )
                    duplicate = await conn.fetchrow(
                        """
                        SELECT * FROM opencg.relationship_edge
                        WHERE tenant = $1 AND from_concept_id = $2
                          AND type = $3 AND to_concept_id = $4
                          AND edge_id <> $5
                        FOR UPDATE
                        """,
                        tenant,
                        new_from,
                        edge["type"],
                        new_to,
                        edge_id,
                    )
                    await delete_reflected_edge(
                        conn,
                        edge_id=edge_id,
                        relationship_type=edge["type"],
                    )
                    if duplicate is not None:
                        duplicate_id = str(duplicate["edge_id"])
                        await conn.execute(
                            """
                            UPDATE opencg.relationship_evidence ev
                            SET edge_id = $1
                            FROM opencg.entity e
                            WHERE ev.edge_id = $2
                              AND e.entity_id = ev.entity_id AND e.tenant = $3
                            """,
                            duplicate_id,
                            edge_id,
                            tenant,
                        )
                        await conn.execute(
                            "DELETE FROM opencg.relationship_edge WHERE tenant = $2 AND edge_id = $1",
                            edge_id,
                            tenant,
                        )
                        continue
                    updated = await conn.fetchrow(
                        """
                        UPDATE opencg.relationship_edge
                        SET from_concept_id = $2, to_concept_id = $3, updated_at = now()
                        WHERE tenant = $4 AND edge_id = $1
                        RETURNING *
                        """,
                        edge_id,
                        new_from,
                        new_to,
                        tenant,
                    )
                    await reflect_edge(
                        conn,
                        edge_id=edge_id,
                        tenant=tenant,
                        relationship_type=updated["type"],
                        from_concept_id=str(updated["from_concept_id"]),
                        to_concept_id=str(updated["to_concept_id"]),
                        state=updated["state"],
                        confidence=float(updated["confidence"]),
                    )

                merged_inputs = await _current_source_entities(conn, tenant, source_ids)
                await _move_concept_sources(
                    conn, tenant=tenant, into_id=into_id, from_ids=source_ids
                )

                into_before = dict(into_row)
                merged_aliases = list(into_before["aliases"] or [])
                for source in sources:
                    source_data = dict(source)
                    merged_aliases.extend(source_data["aliases"] or [])
                    merged_aliases.append(source_data["name"])
                merged_aliases = sorted(
                    {
                        alias.strip()
                        for alias in merged_aliases
                        if alias and alias.strip() and alias.strip() != into_before["name"]
                    }
                )
                into_after_row = await conn.fetchrow(
                    """
                    UPDATE opencg.concept
                    SET aliases = $3, updated_at = now()
                    WHERE tenant = $1 AND concept_id = $2
                    RETURNING *
                    """,
                    tenant,
                    into_id,
                    merged_aliases,
                )
                into_after = dict(into_after_row)
                await reflect_concept(
                    conn,
                    concept_id=into_id,
                    tenant=tenant,
                    name=into_after["name"],
                    state=into_after["state"],
                )
                await _write_audit(
                    conn,
                    actor=actor,
                    tenant=tenant,
                    target_kind="concept",
                    target_id=into_id,
                    from_state=into_before["state"],
                    to_state=into_after["state"],
                    reason=reason or "concept merge target updated",
                    before=into_before,
                    after=into_after,
                )
                agent = principal_agent(actor)
                activity_id = str(uuid.uuid4())
                await write_provenance(
                    conn,
                    tenant=tenant,
                    target_kind="concept",
                    target_id=into_id,
                    activity="merge",
                    agent=agent,
                    activity_id=activity_id,
                    entity_ids=sorted({e for ids in merged_inputs.values() for e in ids}),
                    detail={
                        "merged_ids": source_ids,
                        "refs": [ref("concept", c) for c in source_ids],
                    },
                )
                for absorbed in source_ids:
                    await write_provenance(
                        conn,
                        tenant=tenant,
                        target_kind="concept",
                        target_id=absorbed,
                        activity="merge",
                        agent=agent,
                        activity_id=activity_id,
                        entity_ids=sorted(merged_inputs.get(absorbed, ())),
                        detail={"into_id": into_id, "refs": [ref("concept", into_id)]},
                    )

                for source in sources:
                    before = dict(source)
                    source_id = str(before["concept_id"])
                    after_row = await conn.fetchrow(
                        """
                        UPDATE opencg.concept
                        SET state = 'tombstoned',
                            tombstoned_at = COALESCE(tombstoned_at, now()),
                            updated_at = now()
                        WHERE tenant = $1 AND concept_id = $2
                        RETURNING *
                        """,
                        tenant,
                        source_id,
                    )
                    after = dict(after_row)
                    await reflect_concept(
                        conn,
                        concept_id=source_id,
                        tenant=tenant,
                        name=after["name"],
                        state="tombstoned",
                    )
                    await _write_audit(
                        conn,
                        actor=actor,
                        tenant=tenant,
                        target_kind="concept",
                        target_id=source_id,
                        from_state=before["state"],
                        to_state="tombstoned",
                        reason=reason or f"merged into {into_id}",
                        before=before,
                        after=after,
                    )
                return into_after


async def _edit_lineage(
    conn: Any,
    *,
    tenant: str,
    actor: str,
    target_kind: str,
    target_id: str,
    detail: dict[str, Any],
) -> int:
    """An owner's change as an `edit` lineage row (add-domain-ontology, D7)."""
    return await write_provenance(
        conn,
        tenant=tenant,
        target_kind=target_kind,
        target_id=target_id,
        activity="edit",
        agent=principal_agent(actor),
        detail=detail,
    )


async def _current_source_entities(
    conn: Any, tenant: str, concept_ids: list[str]
) -> dict[str, list[str]]:
    """Each concept's current source entities, snapshotted by its merge lineage row."""
    rows = await conn.fetch(
        """
        SELECT cs.concept_id::text, cs.entity_id::text
        FROM opencg.concept_source cs
        JOIN opencg.entity e ON e.entity_id = cs.entity_id AND e.tenant = cs.tenant
        WHERE cs.tenant = $1 AND cs.concept_id = ANY($2::uuid[])
          AND cs.entity_content_hash = e.content_hash
          AND cs.entity_classification = e.classification
        """,
        tenant,
        concept_ids,
    )
    out: dict[str, list[str]] = {}
    for row in rows:
        out.setdefault(str(row["concept_id"]), []).append(str(row["entity_id"]))
    return out


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(str(value))
    except ValueError:
        return False
    return True


def _edge_text_ids(row: dict[str, Any]) -> dict[str, Any]:
    for key in ("edge_id", "from_concept_id", "to_concept_id"):
        if row.get(key) is not None:
            row[key] = str(row[key])
    return row


def combine_sources(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per entity from the rows of a merge's concepts (design D1).

    The base row is the entity's most recently seen current row (else its most
    recent row). Rows bound to the same revision combine into it: aliases are
    unioned, and name, description and symbol fall back to older rows. Rows bound
    to another revision are dropped, so stale text never takes a current binding.
    """
    by_entity: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_entity.setdefault(str(row["entity_id"]), []).append(row)
    combined: list[dict[str, Any]] = []
    for entity_rows in by_entity.values():
        entity_rows.sort(key=lambda r: (r.get("last_seen_at") is not None, r.get("last_seen_at")))
        entity_rows.reverse()
        current = [r for r in entity_rows if r.get("current")]
        base = dict((current or entity_rows)[0])
        binding = (base.get("entity_content_hash"), base.get("entity_classification"))
        same = [
            r
            for r in entity_rows
            if (r.get("entity_content_hash"), r.get("entity_classification")) == binding
        ]
        base["aliases"] = list(dict.fromkeys(a for r in same for a in (r.get("aliases") or [])))
        for key in ("name", "description", "extractor_version"):
            base[key] = next((r[key] for r in same if r.get(key)), None)
        symbol = next((r for r in same if r.get("symbol_id")), None)
        base["symbol_id"] = symbol["symbol_id"] if symbol else None
        base["symbol_kind"] = symbol.get("symbol_kind") if symbol else None
        base["first_seen_at"] = min(
            (r["first_seen_at"] for r in same if r.get("first_seen_at") is not None),
            default=base.get("first_seen_at"),
        )
        combined.append(base)
    return combined


async def _move_concept_sources(
    conn: Any, *, tenant: str, into_id: str, from_ids: list[str]
) -> None:
    """Attach the merged concepts' sources to the target, combining per entity."""
    ids = [into_id, *from_ids]
    rows = await conn.fetch(
        """
        SELECT cs.tenant, cs.entity_id::text, cs.name, cs.description, cs.aliases,
               cs.symbol_id, cs.symbol_kind, cs.extractor_version,
               cs.entity_content_hash, cs.entity_classification,
               cs.first_seen_at, cs.last_seen_at,
               (cs.entity_content_hash = e.content_hash
                AND cs.entity_classification = e.classification) AS current
        FROM opencg.concept_source cs
        JOIN opencg.entity e ON e.entity_id = cs.entity_id AND e.tenant = cs.tenant
        WHERE cs.tenant = $1 AND cs.concept_id = ANY($2::uuid[])
        FOR UPDATE OF cs
        """,
        tenant,
        ids,
    )
    combined = combine_sources([dict(row) for row in rows])
    await conn.execute(
        "DELETE FROM opencg.concept_source WHERE tenant = $1 AND concept_id = ANY($2::uuid[])",
        tenant,
        ids,
    )
    for row in combined:
        await conn.execute(
            """
            INSERT INTO opencg.concept_source (
              tenant, concept_id, entity_id, name, description, aliases,
              symbol_id, symbol_kind, extractor_version,
              entity_content_hash, entity_classification, first_seen_at, last_seen_at
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)
            """,
            tenant,
            into_id,
            row["entity_id"],
            row["name"],
            row["description"],
            row["aliases"],
            row["symbol_id"],
            row["symbol_kind"],
            row["extractor_version"],
            row["entity_content_hash"],
            row["entity_classification"],
            row["first_seen_at"],
            row["last_seen_at"],
        )


def _validated_relation(name: str) -> str:
    if not _RELATION_RE.fullmatch(name):
        raise ValueError(f"invalid relationship type: {name!r}")
    return name


def _agtype_text(value: Any) -> str:
    text = str(value)
    try:
        decoded = json.loads(text)
        return str(decoded)
    except json.JSONDecodeError:
        return text.strip('"')


def _normalise_name(name: str) -> str:
    return " ".join(name.strip().lower().split())


def reachable_ids(
    *,
    concept_id: str,
    edges: list[dict[str, Any]],
    depth: int,
    limit: int,
) -> list[str]:
    if limit <= 1:
        return [concept_id]

    adjacency: dict[str, set[str]] = {}
    for edge in edges:
        source = str(edge["from_concept_id"])
        target = str(edge["to_concept_id"])
        adjacency.setdefault(source, set()).add(target)
        adjacency.setdefault(target, set()).add(source)

    ordered = [concept_id]
    seen = {concept_id}
    frontier = {concept_id}
    for _ in range(depth):
        next_frontier: set[str] = set()
        for current in sorted(frontier):
            for peer in sorted(adjacency.get(current, ())):
                if peer in seen:
                    continue
                seen.add(peer)
                ordered.append(peer)
                next_frontier.add(peer)
                if len(ordered) >= limit:
                    return ordered
        if not next_frontier:
            break
        frontier = next_frontier
    return ordered


async def _active_vocab(conn: Any, name: str) -> bool:
    return await conn.fetchval(
        """
        SELECT EXISTS(
          SELECT 1 FROM opencg.relationship_vocab
          WHERE name = $1 AND deprecated_at IS NULL
        )
        """,
        name,
    )


async def _assert_active_vocab(conn: Any, name: str) -> None:
    if not await _active_vocab(conn, name):
        raise ValueError("vocab_deprecated_or_unknown")


async def _write_audit(
    conn: Any,
    *,
    actor: str,
    tenant: str,
    target_kind: str,
    target_id: str,
    from_state: str | None,
    to_state: str | None,
    reason: str | None,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
) -> None:
    # The request's pending access audit row (graph.write / vocab.write) goes in
    # the same transaction as the change it authorizes.
    from opencg_pipeline.security import insert_pending_access_row

    await insert_pending_access_row(conn)
    try:
        await _insert_graph_audit(
            conn,
            actor=actor,
            tenant=tenant,
            target_kind=target_kind,
            target_id=target_id,
            from_state=from_state,
            to_state=to_state,
            reason=reason,
            before=before,
            after=after,
        )
    except Exception:
        record_audit_write("graph", "error")
        raise
    record_audit_write("graph", "ok")


async def _insert_graph_audit(
    conn: Any,
    *,
    actor: str,
    tenant: str,
    target_kind: str,
    target_id: str,
    from_state: str | None,
    to_state: str | None,
    reason: str | None,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
) -> None:
    await conn.execute(
        """
        INSERT INTO opencg.graph_audit_log (
          actor, tenant, target_kind, target_id, from_state, to_state,
          reason, before, after
        ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8::jsonb, $9::jsonb)
        """,
        actor,
        tenant,
        target_kind,
        target_id,
        from_state,
        to_state,
        reason,
        json.dumps(before, default=str) if before is not None else None,
        json.dumps(after, default=str) if after is not None else None,
    )
