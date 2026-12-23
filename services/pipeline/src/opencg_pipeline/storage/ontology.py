"""Postgres access for concept kinds, typed links and lineage (add-domain-ontology).

A mixin on `GraphStore`, so routes keep one store. Every state change writes a
`graph_audit_log` row (`target_kind` `kind` or `link`) and an `edit` (or
`merge`) lineage row in the same transaction. Reads return raw rows;
`graph/entitlement.py` decides what each caller sees of them.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import asyncpg

from opencg_pipeline.graph.lineage import principal_agent, ref, write_provenance

_KIND_COLUMNS = """
k.kind_id::text, k.tenant, k.dedupe_key, k.parent_kind_id::text, k.iri, k.origin,
k.state, k.created_at, k.updated_at, k.tombstoned_at
"""

_LABEL_COLUMNS = """
l.label_id::text, l.kind_id::text, l.field, l.value, l.dedupe_key, l.state, l.origin,
l.provenance_id, l.created_at
"""

_LINK_COLUMNS = """
cl.link_id::text, cl.tenant, cl.concept_id::text, cl.link_type, cl.entity_id::text,
cl.target_iri, cl.label, cl.origin, cl.state, cl.confidence, cl.created_at,
cl.updated_at, cl.tombstoned_at
"""

_MERGE_FOLLOW_DEPTH = 3


def _uuid(value: Any) -> bool:
    try:
        uuid.UUID(str(value))
    except ValueError:
        return False
    return True


def _key(name: str) -> str:
    from opencg_pipeline.graph.entitlement import normalise_name

    return normalise_name(name)


async def _audit(conn: Any, **kwargs: Any) -> None:
    from opencg_pipeline.storage.graph import _write_audit

    await _write_audit(conn, **kwargs)


async def _edit(
    conn: Any,
    *,
    tenant: str,
    actor: str,
    target_kind: str,
    target_id: str,
    detail: dict[str, Any],
    activity: str = "edit",
    activity_id: str | None = None,
) -> int:
    return await write_provenance(
        conn,
        tenant=tenant,
        target_kind=target_kind,
        target_id=target_id,
        activity=activity,
        agent=principal_agent(actor),
        activity_id=activity_id,
        detail=detail,
    )


class OntologyStoreMixin:
    """Kinds, labels, links and lineage. Requires `_require_pool()`."""

    def _require_pool(self) -> asyncpg.Pool:  # pragma: no cover - provided by GraphStore
        raise NotImplementedError

    # --- Reads ----------------------------------------------------------------

    async def list_kinds(
        self, *, tenant: str, states: list[str], scan_limit: int
    ) -> list[dict[str, Any]]:
        async with self._require_pool().acquire() as conn:
            rows = await conn.fetch(
                f"""
                SELECT {_KIND_COLUMNS}
                FROM opencg.concept_kind k
                WHERE k.tenant = $1 AND k.state = ANY($2::text[])
                ORDER BY k.origin = 'code', k.created_at, k.kind_id
                LIMIT $3
                """,
                tenant,
                states,
                scan_limit,
            )
        return [dict(r) for r in rows]

    async def get_kind_row(self, *, tenant: str, kind_id: str) -> dict[str, Any] | None:
        if not _uuid(kind_id):
            return None
        async with self._require_pool().acquire() as conn:
            row = await conn.fetchrow(
                f"SELECT {_KIND_COLUMNS} FROM opencg.concept_kind k "
                "WHERE k.tenant = $1 AND k.kind_id = $2",
                tenant,
                kind_id,
            )
        return dict(row) if row else None

    async def get_label_kind(self, *, tenant: str, label_id: str) -> str | None:
        if not _uuid(label_id):
            return None
        async with self._require_pool().acquire() as conn:
            kind_id = await conn.fetchval(
                "SELECT kind_id::text FROM opencg.kind_label WHERE tenant = $1 AND label_id = $2",
                tenant,
                label_id,
            )
        return str(kind_id) if kind_id else None

    async def get_link_row(self, *, tenant: str, link_id: str) -> dict[str, Any] | None:
        if not _uuid(link_id):
            return None
        async with self._require_pool().acquire() as conn:
            row = await conn.fetchrow(
                f"SELECT {_LINK_COLUMNS} FROM opencg.concept_link cl "
                "WHERE cl.tenant = $1 AND cl.link_id = $2",
                tenant,
                link_id,
            )
        return dict(row) if row else None

    async def list_concept_links(
        self, *, tenant: str, concept_id: str, include_tombstoned: bool = False
    ) -> list[dict[str, Any]]:
        if not _uuid(concept_id):
            return []
        async with self._require_pool().acquire() as conn:
            rows = await conn.fetch(
                f"""
                SELECT {_LINK_COLUMNS} FROM opencg.concept_link cl
                WHERE cl.tenant = $1 AND cl.concept_id = $2
                  AND ($3 OR cl.state <> 'tombstoned')
                ORDER BY cl.state = 'confirmed' DESC, cl.created_at, cl.link_id
                """,
                tenant,
                concept_id,
                include_tombstoned,
            )
        return [dict(r) for r in rows]

    async def list_link_vocab(self) -> list[dict[str, Any]]:
        async with self._require_pool().acquire() as conn:
            rows = await conn.fetch(
                "SELECT name, description, deprecated_at FROM opencg.concept_link_vocab "
                "ORDER BY name"
            )
        return [dict(r) for r in rows]

    async def lineage_rows(
        self, *, tenant: str, target_kind: str, target_id: str, limit: int
    ) -> list[dict[str, Any]]:
        """The target's rows, newest first, then the rows of what merged into it.

        Each row has `via` = None, or the merge row id and absorbed element it
        was reached through.
        """
        out: list[dict[str, Any]] = []
        seen: set[int] = set()
        frontier: list[tuple[str, str, dict[str, Any] | None]] = [(target_kind, target_id, None)]
        async with self._require_pool().acquire() as conn:
            for _ in range(_MERGE_FOLLOW_DEPTH + 1):
                next_frontier: list[tuple[str, str, dict[str, Any] | None]] = []
                for kind, element_id, via in frontier:
                    rows = await conn.fetch(
                        """
                        SELECT provenance_id, target_kind, target_id, activity,
                               activity_id::text, agent, detail, at
                        FROM opencg.graph_provenance
                        WHERE tenant = $1 AND target_kind = $2 AND target_id = $3
                        ORDER BY at DESC, provenance_id DESC
                        LIMIT $4
                        """,
                        tenant,
                        kind,
                        element_id,
                        limit,
                    )
                    for row in rows:
                        data = dict(row)
                        if data["provenance_id"] in seen:
                            continue
                        seen.add(data["provenance_id"])
                        detail = data.get("detail")
                        data["detail"] = (
                            json.loads(detail) if isinstance(detail, str) else (detail or {})
                        )
                        data["via"] = via
                        out.append(data)
                        if data["activity"] == "merge":
                            for absorbed in data["detail"].get("merged_ids") or []:
                                next_frontier.append(
                                    (
                                        kind,
                                        str(absorbed),
                                        {"element_kind": kind, "element_id": str(absorbed)},
                                    )
                                )
                if not next_frontier or len(out) >= limit:
                    break
                frontier = next_frontier
        return out[:limit]

    async def load_ontology_inputs(
        self,
        *,
        tenant: str,
        kind_ids: list[str],
        link_ids: list[str],
        provenance_ids: list[int],
        entity_ids: list[str],
        merged_concept_ids: list[str],
    ) -> dict[str, Any]:
        """Everything `GraphView` needs for kinds, links and lineage, on one connection.

        Returns `kinds` (id -> row), `labels` (kind id -> label rows, including
        labels a merge moved off a tombstoned kind), `links` (id -> row),
        `link_evidence` (rows with the entity's current binding), `inputs`
        (provenance id -> input rows with snapshot and current entity columns),
        `entities` (id -> current entity) and `merges` (absorbed concept id ->
        its merge rows' ids).
        """
        kind_ids = list(dict.fromkeys(k for k in kind_ids if k and _uuid(k)))
        link_ids = list(dict.fromkeys(i for i in link_ids if i and _uuid(i)))
        entity_ids = list(dict.fromkeys(e for e in entity_ids if e and _uuid(e)))
        merged_concept_ids = list(dict.fromkeys(c for c in merged_concept_ids if _uuid(c)))
        pids = {int(p) for p in provenance_ids if p is not None}
        out: dict[str, Any] = {
            "kinds": {},
            "labels": {},
            "links": {},
            "link_evidence": [],
            "inputs": {},
            "entities": {},
            "merges": {},
        }
        if not (kind_ids or link_ids or pids or entity_ids or merged_concept_ids):
            return out
        async with self._require_pool().acquire() as conn:
            if link_ids:
                rows = await conn.fetch(
                    f"SELECT {_LINK_COLUMNS} FROM opencg.concept_link cl "
                    "WHERE cl.tenant = $1 AND cl.link_id = ANY($2::uuid[])",
                    tenant,
                    link_ids,
                )
                out["links"] = {r["link_id"]: dict(r) for r in rows}
                evidence = await conn.fetch(
                    """
                    SELECT ev.link_id::text, ev.entity_id::text, ev.entity_content_hash,
                           ev.entity_classification, ev.created_at,
                           e.content_hash, e.classification, e.source, e.source_uri,
                           e.tenant AS entity_tenant
                    FROM opencg.concept_link_evidence ev
                    JOIN opencg.entity e ON e.entity_id = ev.entity_id
                    WHERE e.tenant = $1 AND ev.link_id = ANY($2::uuid[])
                    """,
                    tenant,
                    list(out["links"]),
                )
                out["link_evidence"] = [dict(r) for r in evidence]
                entity_ids.extend(
                    str(r["entity_id"]) for r in out["links"].values() if r.get("entity_id")
                )
            if merged_concept_ids:
                rows = await conn.fetch(
                    """
                    SELECT target_id, provenance_id FROM opencg.graph_provenance
                    WHERE tenant = $1 AND target_kind = 'concept' AND activity = 'merge'
                      AND target_id = ANY($2::text[])
                    """,
                    tenant,
                    merged_concept_ids,
                )
                for r in rows:
                    out["merges"].setdefault(r["target_id"], []).append(r["provenance_id"])
                    pids.add(int(r["provenance_id"]))
            if kind_ids:
                await self._load_kinds(conn, tenant, kind_ids, out)
                parents = [
                    r["parent_kind_id"]
                    for r in out["kinds"].values()
                    if r.get("parent_kind_id") and r["parent_kind_id"] not in out["kinds"]
                ]
                if parents:
                    await self._load_kinds(conn, tenant, parents, out)
                for labels in out["labels"].values():
                    pids.update(int(lb["provenance_id"]) for lb in labels if lb["provenance_id"])
            if pids:
                rows = await conn.fetch(
                    """
                    SELECT i.provenance_id, i.role, i.entity_id::text, i.source, i.source_uri,
                           i.source_revision, i.content_hash, i.classification, i.title,
                           i.parent_entity_id::text, i.element_kind, i.element_id,
                           e.entity_id IS NOT NULL AS entity_exists,
                           e.classification AS current_classification,
                           e.source AS current_source, e.source_uri AS current_source_uri,
                           e.tenant AS current_tenant, p.tenant AS tenant
                    FROM opencg.graph_provenance_input i
                    JOIN opencg.graph_provenance p ON p.provenance_id = i.provenance_id
                    LEFT JOIN opencg.entity e ON e.entity_id = i.entity_id
                    WHERE p.tenant = $1 AND i.provenance_id = ANY($2::bigint[])
                    ORDER BY i.provenance_id, i.input_id
                    """,
                    tenant,
                    sorted(pids),
                )
                out["inputs"] = {p: [] for p in pids}
                for r in rows:
                    out["inputs"].setdefault(r["provenance_id"], []).append(dict(r))
            if entity_ids:
                rows = await conn.fetch(
                    """
                    SELECT entity_id::text, tenant, classification, source, source_uri, title,
                           tombstoned_at, content_hash
                    FROM opencg.entity WHERE tenant = $1 AND entity_id = ANY($2::uuid[])
                    """,
                    tenant,
                    list(dict.fromkeys(entity_ids)),
                )
                out["entities"] = {r["entity_id"]: dict(r) for r in rows}
        return out

    async def _load_kinds(
        self, conn: Any, tenant: str, kind_ids: list[str], out: dict[str, Any]
    ) -> None:
        rows = await conn.fetch(
            f"SELECT {_KIND_COLUMNS} FROM opencg.concept_kind k "
            "WHERE k.tenant = $1 AND k.kind_id = ANY($2::uuid[])",
            tenant,
            kind_ids,
        )
        for r in rows:
            out["kinds"][r["kind_id"]] = dict(r)
        labels = await conn.fetch(
            f"""
            SELECT {_LABEL_COLUMNS} FROM opencg.kind_label l
            WHERE l.tenant = $1 AND l.kind_id = ANY($2::uuid[])
            ORDER BY l.created_at, l.label_id
            """,
            tenant,
            [k for k in kind_ids if k in out["kinds"]],
        )
        for r in labels:
            out["labels"].setdefault(r["kind_id"], []).append(dict(r))
        tombstoned = [k for k, r in out["kinds"].items() if r["state"] == "tombstoned"]
        if not tombstoned:
            return
        moved = await conn.fetch(
            """
            SELECT p.target_id, l.label_id::text, l.kind_id::text, l.field, l.value,
                   l.dedupe_key, l.state, l.origin, l.provenance_id, l.created_at
            FROM opencg.graph_provenance p
            CROSS JOIN LATERAL jsonb_array_elements_text(
              COALESCE(p.detail->'moved_label_ids', '[]'::jsonb)) AS m(label_id)
            JOIN opencg.kind_label l ON l.label_id = m.label_id::uuid AND l.tenant = p.tenant
            WHERE p.tenant = $1 AND p.target_kind = 'kind' AND p.activity = 'merge'
              AND p.target_id = ANY($2::text[])
            """,
            tenant,
            tombstoned,
        )
        for r in moved:
            data = dict(r)
            data["kind_id"] = data.pop("target_id")
            out["labels"].setdefault(data["kind_id"], []).append(data)

    # --- Kind writes ------------------------------------------------------------

    async def create_kind(
        self,
        *,
        tenant: str,
        actor: str,
        name: str,
        definition: str | None,
        parent_kind_id: str | None,
        iri: str | None,
        state: str,
    ) -> dict[str, Any]:
        kind_id = str(uuid.uuid4())
        async with self._require_pool().acquire() as conn:
            async with conn.transaction():
                if parent_kind_id is not None:
                    await self._assert_live_kind(conn, tenant, parent_kind_id)
                stored = await conn.fetchval(
                    """
                    INSERT INTO opencg.concept_kind (
                      kind_id, tenant, dedupe_key, parent_kind_id, iri, origin, state
                    ) VALUES ($1, $2, $3, $4, $5, 'manual', $6)
                    ON CONFLICT (tenant, dedupe_key) WHERE state <> 'tombstoned' DO NOTHING
                    RETURNING kind_id::text
                    """,
                    kind_id,
                    tenant,
                    _key(name),
                    parent_kind_id,
                    iri,
                    state,
                )
                if stored is None:
                    raise ValueError("kind_name_in_use")
                await self._insert_label(conn, tenant, kind_id, "name", name, "confirmed")
                if definition:
                    await self._insert_label(
                        conn, tenant, kind_id, "definition", definition, "confirmed"
                    )
                after = await self._kind_row(conn, tenant, kind_id)
                await _audit(
                    conn,
                    actor=actor,
                    tenant=tenant,
                    target_kind="kind",
                    target_id=kind_id,
                    from_state=None,
                    to_state=state,
                    reason="kind created",
                    before=None,
                    after=after,
                )
                await _edit(
                    conn,
                    tenant=tenant,
                    actor=actor,
                    target_kind="kind",
                    target_id=kind_id,
                    detail={"created": True},
                )
                return after

    async def patch_kind(
        self,
        *,
        tenant: str,
        kind_id: str,
        actor: str,
        reason: str | None,
        changes: dict[str, Any],
    ) -> dict[str, Any] | None:
        async with self._require_pool().acquire() as conn:
            async with conn.transaction():
                before = await self._kind_row(conn, tenant, kind_id, lock=True)
                if before is None or before["state"] == "tombstoned":
                    return None
                if "parent_kind_id" in changes:
                    parent = changes["parent_kind_id"]
                    if parent is not None:
                        if parent == kind_id:
                            raise ValueError("a kind can't be its own parent")
                        await self._assert_live_kind(conn, tenant, parent)
                    await conn.execute(
                        "UPDATE opencg.concept_kind SET parent_kind_id = $2, updated_at = now() "
                        "WHERE kind_id = $1",
                        kind_id,
                        parent,
                    )
                if "iri" in changes:
                    await conn.execute(
                        "UPDATE opencg.concept_kind SET iri = $2, updated_at = now() "
                        "WHERE kind_id = $1",
                        kind_id,
                        changes["iri"],
                    )
                if changes.get("name"):
                    await self._rename_kind(conn, tenant, kind_id, changes["name"])
                if "definition" in changes:
                    await conn.execute(
                        """
                        UPDATE opencg.kind_label SET state = 'rejected', updated_at = now()
                        WHERE kind_id = $1 AND field = 'definition' AND state <> 'rejected'
                        """,
                        kind_id,
                    )
                    if changes["definition"]:
                        await self._insert_label(
                            conn, tenant, kind_id, "definition", changes["definition"], "confirmed"
                        )
                after = await self._kind_row(conn, tenant, kind_id)
                await _audit(
                    conn,
                    actor=actor,
                    tenant=tenant,
                    target_kind="kind",
                    target_id=kind_id,
                    from_state=before["state"],
                    to_state=after["state"],
                    reason=reason or "kind patched",
                    before=before,
                    after=after,
                )
                parent = changes.get("parent_kind_id")
                await _edit(
                    conn,
                    tenant=tenant,
                    actor=actor,
                    target_kind="kind",
                    target_id=kind_id,
                    detail={
                        "fields": sorted(changes),
                        "refs": [ref("kind", parent)] if parent else [],
                    },
                )
                return after

    async def _rename_kind(self, conn: Any, tenant: str, kind_id: str, name: str) -> None:
        key = _key(name)
        clash = await conn.fetchval(
            """
            SELECT true FROM opencg.concept_kind
            WHERE tenant = $1 AND dedupe_key = $2 AND state <> 'tombstoned' AND kind_id <> $3
            """,
            tenant,
            key,
            kind_id,
        )
        if clash:
            raise ValueError("kind_name_in_use")
        # The old name stays on as an alias, keeping its lineage row (D14).
        await conn.execute(
            """
            UPDATE opencg.kind_label SET field = 'alias', updated_at = now()
            WHERE kind_id = $1 AND field = 'name' AND state <> 'rejected'
            """,
            kind_id,
        )
        await conn.execute(
            "UPDATE opencg.concept_kind SET dedupe_key = $2, updated_at = now() WHERE kind_id = $1",
            kind_id,
            key,
        )
        await self._insert_label(conn, tenant, kind_id, "name", name, "confirmed")

    async def transition_kind(
        self, *, tenant: str, kind_id: str, state: str, actor: str, reason: str | None
    ) -> dict[str, Any] | None:
        async with self._require_pool().acquire() as conn:
            async with conn.transaction():
                before = await self._kind_row(conn, tenant, kind_id, lock=True)
                if before is None:
                    return None
                if before["state"] == state:
                    return before
                if before["state"] == "tombstoned":
                    clash = await conn.fetchval(
                        """
                        SELECT true FROM opencg.concept_kind
                        WHERE tenant = $1 AND dedupe_key = $2 AND state <> 'tombstoned'
                        """,
                        tenant,
                        before["dedupe_key"],
                    )
                    if clash:
                        raise ValueError("kind_name_in_use")
                await conn.execute(
                    """
                    UPDATE opencg.concept_kind
                    SET state = $2,
                        tombstoned_at = CASE WHEN $2 = 'tombstoned'
                                        THEN COALESCE(tombstoned_at, now()) END,
                        updated_at = now()
                    WHERE kind_id = $1
                    """,
                    kind_id,
                    state,
                )
                if state == "confirmed":
                    # The kind's own name and definition, not its candidate aliases (D15).
                    await conn.execute(
                        """
                        UPDATE opencg.kind_label SET state = 'confirmed', updated_at = now()
                        WHERE kind_id = $1 AND field IN ('name', 'definition')
                          AND state = 'candidate'
                        """,
                        kind_id,
                    )
                after = await self._kind_row(conn, tenant, kind_id)
                await _audit(
                    conn,
                    actor=actor,
                    tenant=tenant,
                    target_kind="kind",
                    target_id=kind_id,
                    from_state=before["state"],
                    to_state=state,
                    reason=reason,
                    before=before,
                    after=after,
                )
                await _edit(
                    conn,
                    tenant=tenant,
                    actor=actor,
                    target_kind="kind",
                    target_id=kind_id,
                    detail={"from_state": before["state"], "to_state": state},
                )
                return after

    async def review_alias(
        self,
        *,
        tenant: str,
        kind_id: str,
        label_id: str,
        state: str,
        actor: str,
        reason: str | None,
    ) -> dict[str, Any] | None:
        """Promote (`confirmed`) or reject (`rejected`) a candidate alias (D15)."""
        if not _uuid(label_id):
            return None
        async with self._require_pool().acquire() as conn:
            async with conn.transaction():
                kind = await self._kind_row(conn, tenant, kind_id, lock=True)
                if kind is None or kind["state"] == "tombstoned":
                    return None
                label = await conn.fetchrow(
                    f"""
                    SELECT {_LABEL_COLUMNS} FROM opencg.kind_label l
                    WHERE l.kind_id = $1 AND l.label_id = $2 AND l.field = 'alias'
                    FOR UPDATE
                    """,
                    kind_id,
                    label_id,
                )
                if label is None:
                    return None
                before = dict(label)
                if before["state"] != state:
                    await conn.execute(
                        "UPDATE opencg.kind_label SET state = $2, updated_at = now() "
                        "WHERE label_id = $1",
                        label_id,
                        state,
                    )
                after = {**before, "state": state}
                await _audit(
                    conn,
                    actor=actor,
                    tenant=tenant,
                    target_kind="kind",
                    target_id=kind_id,
                    from_state=kind["state"],
                    to_state=kind["state"],
                    reason=reason or f"alias {state}",
                    before={"label": before},
                    after={"label": after},
                )
                await _edit(
                    conn,
                    tenant=tenant,
                    actor=actor,
                    target_kind="kind_label",
                    target_id=label_id,
                    detail={
                        "kind_id": kind_id,
                        "from_state": before["state"],
                        "to_state": state,
                        "refs": [ref("kind", kind_id)],
                    },
                )
                return after

    async def merge_kinds(
        self,
        *,
        tenant: str,
        into_id: str,
        from_ids: list[str],
        actor: str,
        reason: str | None,
    ) -> dict[str, Any] | None:
        """Move `from_ids`' concepts and labels onto `into_id` and tombstone them."""
        async with self._require_pool().acquire() as conn:
            async with conn.transaction():
                into = await self._kind_row(conn, tenant, into_id, lock=True)
                if into is None or into["state"] == "tombstoned":
                    return None
                activity_id = str(uuid.uuid4())
                into_keys = {
                    r["dedupe_key"]
                    for r in await conn.fetch(
                        "SELECT dedupe_key FROM opencg.kind_label "
                        "WHERE kind_id = $1 AND dedupe_key IS NOT NULL AND state <> 'rejected'",
                        into_id,
                    )
                }
                moved_all: list[str] = []
                for from_id in from_ids:
                    before = await self._kind_row(conn, tenant, from_id, lock=True)
                    if before is None or before["state"] == "tombstoned":
                        raise ValueError("one or more merge source kinds were not found")
                    labels = await conn.fetch(
                        """
                        SELECT label_id::text, dedupe_key FROM opencg.kind_label
                        WHERE kind_id = $1 AND field IN ('name', 'alias') AND state <> 'rejected'
                        ORDER BY created_at
                        """,
                        from_id,
                    )
                    moved = []
                    for label in labels:
                        if label["dedupe_key"] in into_keys:
                            continue
                        into_keys.add(label["dedupe_key"])
                        moved.append(label["label_id"])
                    if moved:
                        await conn.execute(
                            """
                            UPDATE opencg.kind_label
                            SET kind_id = $1, field = 'alias', state = 'confirmed',
                                updated_at = now()
                            WHERE label_id = ANY($2::uuid[])
                            """,
                            into_id,
                            moved,
                        )
                    await conn.execute(
                        "UPDATE opencg.concept SET kind_id = $1 WHERE kind_id = $2",
                        into_id,
                        from_id,
                    )
                    await conn.execute(
                        """
                        UPDATE opencg.concept_kind SET parent_kind_id = $1, updated_at = now()
                        WHERE parent_kind_id = $2 AND kind_id <> $1
                        """,
                        into_id,
                        from_id,
                    )
                    await conn.execute(
                        """
                        UPDATE opencg.concept_kind
                        SET state = 'tombstoned', tombstoned_at = now(), updated_at = now()
                        WHERE kind_id = $1
                        """,
                        from_id,
                    )
                    after = await self._kind_row(conn, tenant, from_id)
                    await _audit(
                        conn,
                        actor=actor,
                        tenant=tenant,
                        target_kind="kind",
                        target_id=from_id,
                        from_state=before["state"],
                        to_state="tombstoned",
                        reason=reason or f"merged into {into_id}",
                        before=before,
                        after=after,
                    )
                    await _edit(
                        conn,
                        tenant=tenant,
                        actor=actor,
                        target_kind="kind",
                        target_id=from_id,
                        activity="merge",
                        activity_id=activity_id,
                        detail={
                            "into_id": into_id,
                            "moved_label_ids": moved,
                            "refs": [ref("kind", into_id)],
                        },
                    )
                    moved_all.extend(moved)
                after_into = await self._kind_row(conn, tenant, into_id)
                await _audit(
                    conn,
                    actor=actor,
                    tenant=tenant,
                    target_kind="kind",
                    target_id=into_id,
                    from_state=into["state"],
                    to_state=after_into["state"],
                    reason=reason or "kind merge target updated",
                    before=into,
                    after=after_into,
                )
                await _edit(
                    conn,
                    tenant=tenant,
                    actor=actor,
                    target_kind="kind",
                    target_id=into_id,
                    activity="merge",
                    activity_id=activity_id,
                    detail={
                        "merged_ids": list(from_ids),
                        "moved_label_ids": moved_all,
                        "refs": [ref("kind", k) for k in from_ids],
                    },
                )
                return after_into

    async def _kind_row(
        self, conn: Any, tenant: str, kind_id: str, *, lock: bool = False
    ) -> dict[str, Any] | None:
        if not _uuid(kind_id):
            return None
        row = await conn.fetchrow(
            f"SELECT {_KIND_COLUMNS} FROM opencg.concept_kind k "
            "WHERE k.tenant = $1 AND k.kind_id = $2" + (" FOR UPDATE" if lock else ""),
            tenant,
            kind_id,
        )
        return dict(row) if row else None

    async def _assert_live_kind(self, conn: Any, tenant: str, kind_id: str) -> None:
        if not _uuid(kind_id) or not await conn.fetchval(
            "SELECT true FROM opencg.concept_kind "
            "WHERE tenant = $1 AND kind_id = $2 AND state <> 'tombstoned'",
            tenant,
            kind_id,
        ):
            raise ValueError("parent kind not found")

    async def _insert_label(
        self, conn: Any, tenant: str, kind_id: str, field: str, value: str, state: str
    ) -> str:
        label_id = str(uuid.uuid4())
        await conn.execute(
            """
            INSERT INTO opencg.kind_label (
              label_id, tenant, kind_id, field, value, dedupe_key, state, origin
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, 'manual')
            """,
            label_id,
            tenant,
            kind_id,
            field,
            value,
            _key(value) if field != "definition" else None,
            state,
        )
        return label_id

    # --- Link writes --------------------------------------------------------------

    async def create_link(
        self,
        *,
        tenant: str,
        concept_id: str,
        actor: str,
        link_type: str,
        entity_id: str | None,
        target_iri: str | None,
        label: str | None,
        state: str,
    ) -> dict[str, Any]:
        link_id = str(uuid.uuid4())
        async with self._require_pool().acquire() as conn:
            async with conn.transaction():
                await _assert_link_type(conn, link_type)
                stored = await conn.fetchval(
                    """
                    INSERT INTO opencg.concept_link (
                      link_id, tenant, concept_id, link_type, entity_id, target_iri, label,
                      origin, state
                    ) VALUES ($1, $2, $3, $4, $5, $6, $7, 'manual', $8)
                    ON CONFLICT (tenant, concept_id, link_type,
                                 (COALESCE(entity_id::text, target_iri)))
                    DO NOTHING
                    RETURNING link_id::text
                    """,
                    link_id,
                    tenant,
                    concept_id,
                    link_type,
                    entity_id,
                    target_iri,
                    label,
                    state,
                )
                if stored is None:
                    raise ValueError("link_exists")
                after = await self._link_row(conn, tenant, link_id)
                await _audit(
                    conn,
                    actor=actor,
                    tenant=tenant,
                    target_kind="link",
                    target_id=link_id,
                    from_state=None,
                    to_state=state,
                    reason="link created",
                    before=None,
                    after=after,
                )
                await _edit(
                    conn,
                    tenant=tenant,
                    actor=actor,
                    target_kind="link",
                    target_id=link_id,
                    detail={"created": True, "refs": [ref("concept", concept_id)]},
                )
                return after

    async def patch_link(
        self,
        *,
        tenant: str,
        link_id: str,
        actor: str,
        reason: str | None,
        changes: dict[str, Any],
    ) -> dict[str, Any] | None:
        async with self._require_pool().acquire() as conn:
            async with conn.transaction():
                before = await self._link_row(conn, tenant, link_id, lock=True)
                if before is None:
                    return None
                link_type = changes.get("link_type", before["link_type"])
                if "link_type" in changes:
                    await _assert_link_type(conn, link_type)
                retarget = "entity_id" in changes or "target_iri" in changes
                entity_id = changes.get("entity_id") if retarget else before["entity_id"]
                target_iri = changes.get("target_iri") if retarget else before["target_iri"]
                try:
                    await conn.execute(
                        """
                        UPDATE opencg.concept_link
                        SET link_type = $2, entity_id = $3, target_iri = $4, label = $5,
                            origin = CASE WHEN $6 THEN 'manual' ELSE origin END,
                            updated_at = now()
                        WHERE link_id = $1
                        """,
                        link_id,
                        link_type,
                        entity_id,
                        target_iri,
                        changes.get("label", before["label"]),
                        retarget,
                    )
                except asyncpg.UniqueViolationError as exc:
                    raise ValueError("link_exists") from exc
                if retarget:
                    # The evidence supported the old target; an owner's target has none.
                    await conn.execute(
                        "DELETE FROM opencg.concept_link_evidence WHERE link_id = $1", link_id
                    )
                after = await self._link_row(conn, tenant, link_id)
                await _audit(
                    conn,
                    actor=actor,
                    tenant=tenant,
                    target_kind="link",
                    target_id=link_id,
                    from_state=before["state"],
                    to_state=after["state"],
                    reason=reason or "link patched",
                    before=before,
                    after=after,
                )
                await _edit(
                    conn,
                    tenant=tenant,
                    actor=actor,
                    target_kind="link",
                    target_id=link_id,
                    detail={"fields": sorted(changes)},
                )
                return after

    async def transition_link(
        self, *, tenant: str, link_id: str, state: str, actor: str, reason: str | None
    ) -> dict[str, Any] | None:
        async with self._require_pool().acquire() as conn:
            async with conn.transaction():
                before = await self._link_row(conn, tenant, link_id, lock=True)
                if before is None:
                    return None
                if before["state"] == state:
                    return before
                await conn.execute(
                    """
                    UPDATE opencg.concept_link
                    SET state = $2,
                        tombstoned_at = CASE WHEN $2 = 'tombstoned'
                                        THEN COALESCE(tombstoned_at, now()) END,
                        updated_at = now()
                    WHERE link_id = $1
                    """,
                    link_id,
                    state,
                )
                after = await self._link_row(conn, tenant, link_id)
                await _audit(
                    conn,
                    actor=actor,
                    tenant=tenant,
                    target_kind="link",
                    target_id=link_id,
                    from_state=before["state"],
                    to_state=state,
                    reason=reason,
                    before=before,
                    after=after,
                )
                await _edit(
                    conn,
                    tenant=tenant,
                    actor=actor,
                    target_kind="link",
                    target_id=link_id,
                    detail={"from_state": before["state"], "to_state": state},
                )
                return after

    async def create_link_vocab(
        self, *, tenant: str, actor: str, name: str, description: str
    ) -> dict[str, Any]:
        from opencg_pipeline.storage.graph import _validated_relation

        name = _validated_relation(name)
        async with self._require_pool().acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(
                    """
                    INSERT INTO opencg.concept_link_vocab (name, description) VALUES ($1, $2)
                    ON CONFLICT (name) DO NOTHING
                    RETURNING name, description, deprecated_at
                    """,
                    name,
                    description,
                )
                if row is None:
                    raise ValueError("link_type_in_use")
                after = dict(row)
                await _audit(
                    conn,
                    actor=actor,
                    tenant=tenant,
                    target_kind="vocab",
                    target_id=f"link:{name}",
                    from_state=None,
                    to_state="active",
                    reason="link type created",
                    before=None,
                    after=after,
                )
                return after

    async def _link_row(
        self, conn: Any, tenant: str, link_id: str, *, lock: bool = False
    ) -> dict[str, Any] | None:
        if not _uuid(link_id):
            return None
        row = await conn.fetchrow(
            f"SELECT {_LINK_COLUMNS} FROM opencg.concept_link cl "
            "WHERE cl.tenant = $1 AND cl.link_id = $2" + (" FOR UPDATE" if lock else ""),
            tenant,
            link_id,
        )
        return dict(row) if row else None


async def _assert_link_type(conn: Any, name: str) -> None:
    if not await conn.fetchval(
        "SELECT true FROM opencg.concept_link_vocab WHERE name = $1 AND deprecated_at IS NULL",
        name,
    ):
        raise ValueError("link_type_deprecated_or_unknown")
