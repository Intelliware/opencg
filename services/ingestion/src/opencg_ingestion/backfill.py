"""Backfill entity descriptions from stored bodies (add-entity-descriptions, design D11).

Recomputes description, `description_source`, `description_derived`,
`front_matter` and owner for every row of the tenant, tombstoned rows included,
with the same functions ingestion uses, so a backfilled row matches a
re-ingested one. A row is updated only when one of those values differs, and
nothing else on it changes: not `updated_at`, `content_hash`, `title`, `body`,
`classification` or `tombstoned_at`. A second run changes nothing.

An admin-edited description (`description_source = 'edited'`) is kept; only
`description_derived` and `description_derived_source` are refreshed (D16).
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from opencg_pipeline.storage import schema

from opencg_ingestion.describe import (
    chunk_fields,
    document_fields,
    front_matter_fields,
)
from opencg_ingestion.markdown import parse_front_matter

SCRIPT = "096_entity_description.sql"

_BATCH_SQL = """
SELECT e.entity_id::text, e.parent_entity_id::text, e.body, e.metadata,
       e.description, e.owner, p.body AS parent_body
FROM opencg.entity e
LEFT JOIN opencg.entity p ON p.entity_id = e.parent_entity_id
WHERE e.tenant = $1 AND ($2::uuid IS NULL OR e.entity_id > $2::uuid)
ORDER BY e.entity_id
LIMIT $3
"""

_UPDATE_SQL = """
UPDATE opencg.entity
SET description = $3, owner = $4, metadata = $5::jsonb
WHERE tenant = $1 AND entity_id = $2
"""


class MissingDescriptionColumn(RuntimeError):
    """The catalogue lacks what 096_entity_description.sql adds."""


@dataclass
class BackfillSummary:
    read: int = 0
    changed: int = 0
    by_source: Counter[str] = field(default_factory=Counter)

    def report(self, *, dry_run: bool) -> str:
        sources = " ".join(f"{k}={v}" for k, v in sorted(self.by_source.items()))
        verb = "would change" if dry_run else "changed"
        return f"Backfill descriptions: read={self.read} {verb}={self.changed} by_source: {sources}"


def _metadata(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return {}
    return dict(value) if isinstance(value, dict) else {}


def recompute(
    row: dict[str, Any], *, parent_owner: str | None = None
) -> tuple[str | None, str | None, dict[str, Any]]:
    """(description, owner, metadata) a fresh ingest would give this row."""
    meta = _metadata(row.get("metadata"))
    path = str(meta.get("path") or "")
    body = row.get("body") or ""
    is_document = row.get("parent_entity_id") is None
    if is_document:
        fields = document_fields(body, path, source_uri=str(row.get("entity_id")))
        derived, source = fields.description, fields.source
        fm, owner = fields.front_matter, fields.owner
    else:
        derived, source = chunk_fields(body, path, source_uri=str(row.get("entity_id")))
        fm, owner = None, parent_owner

    new = dict(meta)
    new["description_derived"] = derived
    if meta.get("description_source") == "edited":
        new["description_derived_source"] = source
        description = row.get("description")
    else:
        if source is not None:
            new["description_source"] = source
        else:
            new.pop("description_source", None)
        description = derived
    if fm:
        new["front_matter"] = fm
    else:
        new.pop("front_matter", None)
    return description, owner, new


def _owner_of(body: str | None) -> str | None:
    try:
        return front_matter_fields(parse_front_matter(body or ""))[1]
    except Exception:
        return None


async def backfill_descriptions(
    pool: Any, *, tenant: str, dry_run: bool = False, batch_size: int = 500
) -> BackfillSummary:
    """Recompute and store descriptions for every row of `tenant`, in keyset batches."""
    async with pool.acquire() as conn:
        missing = await schema.missing_schema(conn)
    if SCRIPT in missing:
        raise MissingDescriptionColumn(
            f"{', '.join(missing[SCRIPT])} missing; apply infra/postgres/init/{SCRIPT} "
            f"(make db-apply SQL={SCRIPT})"
        )
    summary = BackfillSummary()
    owners: dict[str, str | None] = {}
    after: str | None = None
    while True:
        async with pool.acquire() as conn:
            rows = [dict(r) for r in await conn.fetch(_BATCH_SQL, tenant, after, batch_size)]
            for row in rows:
                summary.read += 1
                parent_id = row.get("parent_entity_id")
                parent_owner = None
                if parent_id is not None:
                    if parent_id not in owners:
                        owners[parent_id] = _owner_of(row.get("parent_body"))
                    parent_owner = owners[parent_id]
                description, owner, metadata = recompute(row, parent_owner=parent_owner)
                summary.by_source[metadata.get("description_source") or "null"] += 1
                if (
                    description == row.get("description")
                    and owner == row.get("owner")
                    and metadata == _metadata(row.get("metadata"))
                ):
                    continue
                summary.changed += 1
                if not dry_run:
                    await conn.execute(
                        _UPDATE_SQL,
                        tenant,
                        row["entity_id"],
                        description,
                        owner,
                        json.dumps(metadata),
                    )
        if len(rows) < batch_size:
            return summary
        after = rows[-1]["entity_id"]
