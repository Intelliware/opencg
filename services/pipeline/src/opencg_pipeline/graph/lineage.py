"""Writes lineage rows: one per activity on one graph element (add-domain-ontology, D7, D16).

    pid = await write_provenance(
        conn, tenant=..., target_kind="concept", target_id=concept_id,
        activity="extraction", agent=model_agent(provider, model, PROMPT_VERSION),
        entity_ids=[chunk_id], elements=[("concept", other_id)], detail={...})

Run it on the connection and inside the transaction of the graph write it
describes, so both land or neither does. Each cited entity is copied from
`opencg.entity` as it stands now (source, URI, revision, hash, classification,
title, parent): a later re-ingest overwrites the entity row in place, and lineage
must keep the revision the element was derived from. Both tables are append-only.

`detail` holds no text from a source other than the row's own inputs. Edit rows
hold references (ids), never old or new text; that stays in `graph_audit_log`.
References to other graph elements in `detail` go under `refs` as
`{"element_kind": ..., "element_id": ...}` so lineage reads can authorise them.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable, Mapping
from typing import Any

TARGET_KINDS = frozenset({"concept", "kind", "kind_label", "edge", "link"})
ACTIVITIES = frozenset(
    {
        "extraction",
        "code_extraction",
        "kind_induction",
        "classification",
        "name_match",
        "merge",
        "edit",
        "backfill",
        "import",
    }
)


def model_agent(provider: str | None, model: str | None, prompt_version: str) -> str:
    return f"model:{provider or 'n/a'}/{model or 'n/a'}@{prompt_version}"


def principal_agent(principal: str) -> str:
    return f"principal:{principal}"


def ref(element_kind: str, element_id: str) -> dict[str, str]:
    return {"element_kind": element_kind, "element_id": str(element_id)}


async def write_provenance(
    conn: Any,
    *,
    tenant: str,
    target_kind: str,
    target_id: str,
    activity: str,
    agent: str,
    activity_id: str | None = None,
    entity_ids: Iterable[str] = (),
    used_entity_ids: Iterable[str] = (),
    elements: Iterable[tuple[str, str]] = (),
    detail: Mapping[str, Any] | None = None,
) -> int:
    """Insert one lineage row and its inputs; returns its `provenance_id`.

    `entity_ids` are inputs the element was derived from (`prov:wasDerivedFrom`);
    `used_entity_ids` were read by the activity (`prov:used`, an induction
    sample). `elements` are other graph elements it was derived from.
    """
    if target_kind not in TARGET_KINDS:
        raise ValueError(f"unknown lineage target kind {target_kind!r}")
    if activity not in ACTIVITIES:
        raise ValueError(f"unknown lineage activity {activity!r}")
    provenance_id = await conn.fetchval(
        """
        INSERT INTO opencg.graph_provenance (
          tenant, target_kind, target_id, activity, activity_id, agent, detail
        ) VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb)
        RETURNING provenance_id
        """,
        tenant,
        target_kind,
        str(target_id),
        activity,
        activity_id or str(uuid.uuid4()),
        agent,
        json.dumps(dict(detail or {}), default=str),
    )
    for role, ids in (("derived_from", entity_ids), ("used", used_entity_ids)):
        id_list = list(dict.fromkeys(str(i) for i in ids if i))
        if id_list:
            await conn.execute(_SNAPSHOT_SQL, provenance_id, role, id_list)
    element_list = list(dict.fromkeys((k, str(i)) for k, i in elements))
    for kind, element_id in element_list:
        if kind not in TARGET_KINDS:
            raise ValueError(f"unknown lineage element kind {kind!r}")
        await conn.execute(
            """
            INSERT INTO opencg.graph_provenance_input (provenance_id, element_kind, element_id)
            VALUES ($1, $2, $3)
            """,
            provenance_id,
            kind,
            element_id,
        )
    return int(provenance_id)


_SNAPSHOT_SQL = """
INSERT INTO opencg.graph_provenance_input (
  provenance_id, role, entity_id, source, source_uri, source_revision,
  content_hash, classification, title, parent_entity_id
)
SELECT $1, $2, e.entity_id, e.source, e.source_uri, e.source_revision,
       e.content_hash, e.classification, e.title, e.parent_entity_id
FROM opencg.entity e
WHERE e.entity_id = ANY($3::uuid[])
"""
