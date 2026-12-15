"""Usage feedback storage (add-usage-feedback, design D1-D3).

`find_retrieval` looks up the caller's own retrieval audit row; `insert` writes one
append-only row per rated entity in one transaction. Nothing here reads feedback
back out to a caller.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

# The retrieval a rating describes: the caller's own (tenant AND principal), a
# successful one, and recent. Another caller's, an unknown and an expired
# correlation ID are indistinguishable (all no row).
FIND_RETRIEVAL_SQL = """
SELECT id, created_at, final_entity_ids::text[] AS final_entity_ids
FROM opencg.audit_log
WHERE correlation_id = $1 AND tenant = $2 AND principal = $3
  AND outcome = 'ok' AND created_at >= now() - make_interval(hours => $4)
ORDER BY created_at DESC LIMIT 1
"""

CONTENT_HASH_SQL = """
SELECT entity_id::text AS entity_id, content_hash
FROM opencg.entity WHERE tenant = $1 AND entity_id = ANY($2::uuid[])
"""

INSERT_SQL = """
INSERT INTO opencg.usage_feedback (
  feedback_id, tenant, principal, correlation_id, audit_id, audit_created_at,
  entity_id, content_hash, rating, notes, channel
) VALUES ($1, $2, $3, $4, $5, $6, $7::uuid, $8, $9, $10, $11)
"""

SCORES_SQL = """
SELECT entity_id::text AS entity_id, score FROM opencg.usage_score
WHERE tenant = $1 AND entity_id = ANY($2::uuid[])
"""


@dataclass(frozen=True)
class Retrieval:
    audit_id: int
    created_at: datetime
    final_entity_ids: frozenset[str]


async def find_retrieval(
    pool: Any, *, correlation_id: str, tenant: str, principal: str, max_age_hours: int
) -> Retrieval | None:
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            FIND_RETRIEVAL_SQL, correlation_id, tenant, principal, max_age_hours
        )
    if row is None:
        return None
    return Retrieval(
        audit_id=row["id"],
        created_at=row["created_at"],
        final_entity_ids=frozenset(str(e) for e in row["final_entity_ids"] or []),
    )


async def insert(
    pool: Any,
    *,
    tenant: str,
    principal: str,
    correlation_id: str,
    retrieval: Retrieval,
    entity_ids: list[str],
    rating: str,
    notes: str | None,
    channel: str,
) -> str:
    """One row per entity, in one transaction; returns the shared feedback_id."""
    feedback_id = str(uuid.uuid4())
    async with pool.acquire() as conn:
        async with conn.transaction():
            hashes = {
                r["entity_id"]: r["content_hash"]
                for r in await conn.fetch(CONTENT_HASH_SQL, tenant, entity_ids)
            }
            for entity_id in entity_ids:
                await conn.execute(
                    INSERT_SQL,
                    uuid.UUID(feedback_id),
                    tenant,
                    principal,
                    correlation_id,
                    retrieval.audit_id,
                    retrieval.created_at,
                    entity_id,
                    hashes.get(entity_id),
                    rating,
                    notes,
                    channel,
                )
    return feedback_id


async def read_scores(pool: Any, *, tenant: str, entity_ids: list[str]) -> dict[str, float]:
    """Usage scores for the given (already entitled) entities; absent means unscored."""
    if not entity_ids:
        return {}
    async with pool.acquire() as conn:
        rows = await conn.fetch(SCORES_SQL, tenant, entity_ids)
    return {r["entity_id"]: float(r["score"]) for r in rows}
