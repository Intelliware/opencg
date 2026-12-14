"""The `usage-score` schedule (add-usage-feedback, design D4, D5).

Recomputes `opencg.usage_score` from the append-only `opencg.usage_feedback` log:
each principal's latest rating per entity inside the window, kept only while it
was given at the entity's current content hash, smoothed toward neutral, and
published only for entities with enough distinct raters. Each tenant's rows are
replaced in one transaction, so a tenant whose ratings all aged out loses its
rows. Raises on error; the runtime records the failed run in `enrichment_schedule`.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from opencg_shared.config import UsageScoreCfg

log = logging.getLogger("opencg.enrichment.usage_score")

SCHEDULE_NAME = "usage-score"

VALUES = {"useful": 1.0, "partially_useful": 0.5, "not_useful": 0.0}
PRIOR = 0.5
PRIOR_WEIGHT = 5

TENANTS_SQL = """
SELECT tenant FROM opencg.usage_feedback
UNION
SELECT tenant FROM opencg.usage_score
"""

# The latest rating per (principal, entity) in the window with the entity's live hash
# and tombstone state; the hash match is applied in Python.
RATINGS_SQL = """
SELECT DISTINCT ON (f.entity_id, f.principal)
       f.entity_id::text AS entity_id, f.principal, f.rating, f.content_hash,
       f.created_at, f.id, e.content_hash AS current_hash,
       (e.tombstoned_at IS NOT NULL) AS tombstoned
FROM opencg.usage_feedback f
JOIN opencg.entity e ON e.entity_id = f.entity_id AND e.tenant = f.tenant
WHERE f.tenant = $1 AND f.created_at >= $2
ORDER BY f.entity_id, f.principal, f.created_at DESC, f.id DESC
"""

DELETE_SQL = "DELETE FROM opencg.usage_score WHERE tenant = $1"
INSERT_SQL = """
INSERT INTO opencg.usage_score (tenant, entity_id, score, raters, computed_at)
VALUES ($1, $2::uuid, $3, $4, $5)
"""


def compute(rows: list[dict[str, Any]], *, min_raters: int) -> dict[str, tuple[float, int]]:
    """entity_id -> (score, raters) from window rows; pure, so it is unit-testable."""
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        key = (row["entity_id"], row["principal"])
        best = latest.get(key)
        if best is None or (row["created_at"], row["id"]) > (best["created_at"], best["id"]):
            latest[key] = row
    values: dict[str, list[float]] = defaultdict(list)
    for row in latest.values():
        if row["tombstoned"] or row["content_hash"] != row["current_hash"]:
            continue
        values[row["entity_id"]].append(VALUES[row["rating"]])
    return {
        entity_id: ((sum(v) + PRIOR * PRIOR_WEIGHT) / (len(v) + PRIOR_WEIGHT), len(v))
        for entity_id, v in values.items()
        if len(v) >= min_raters
    }


async def usage_score(pool: Any, *, score: UsageScoreCfg, now: datetime | None = None) -> int:
    """Recompute every tenant's scores; returns the number of rows written."""
    now = now or datetime.now(UTC)
    cutoff = now - timedelta(days=score.window_days)
    written = 0
    async with pool.acquire() as conn:
        tenants = sorted(r["tenant"] for r in await conn.fetch(TENANTS_SQL))
    for tenant in tenants:
        async with pool.acquire() as conn:
            async with conn.transaction():
                rows = await conn.fetch(RATINGS_SQL, tenant, cutoff)
                scores = compute([dict(r) for r in rows], min_raters=score.min_raters)
                await conn.execute(DELETE_SQL, tenant)
                if scores:
                    await conn.executemany(
                        INSERT_SQL,
                        [(tenant, eid, s, n, now) for eid, (s, n) in sorted(scores.items())],
                    )
        written += len(scores)
    log.info("usage score: %d scores across %d tenants", written, len(tenants))
    return written
