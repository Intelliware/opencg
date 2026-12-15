"""Enrichment bookkeeping in Postgres (`150_enrichment.sql`).

`enrichment_job_state` makes jobs idempotent (design D6); `enrichment_schedule`
makes interval schedules survive restarts (design D4). Every function takes an
asyncpg pool (or anything with `fetchrow` and `execute`).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from opencg_shared.metrics import record_enrichment_error

ERROR_MAX_CHARS = 500


def _truncate(error: str) -> str:
    return error[:ERROR_MAX_CHARS]


async def job_is_current(
    pool: Any, *, tenant: str, entity_id: str, job: str, content_hash: str, job_version: str
) -> bool:
    """True when the job already processed this document at this hash and version."""
    row = await pool.fetchrow(
        """SELECT 1 FROM opencg.enrichment_job_state
           WHERE tenant = $1 AND entity_id = $2::uuid AND job = $3
             AND content_hash = $4 AND job_version = $5
             AND status IN ('ok', 'skipped')""",
        tenant,
        entity_id,
        job,
        content_hash,
        job_version,
    )
    return row is not None


_UPSERT_SQL = """
INSERT INTO opencg.enrichment_job_state
  (tenant, entity_id, job, content_hash, job_version, status, attempts, last_error, updated_at)
VALUES ($1, $2::uuid, $3, $4, $5, $6, $7, $8, now())
ON CONFLICT (tenant, entity_id, job) DO UPDATE SET
  content_hash = EXCLUDED.content_hash,
  job_version  = EXCLUDED.job_version,
  status       = EXCLUDED.status,
  attempts     = EXCLUDED.attempts,
  last_error   = EXCLUDED.last_error,
  updated_at   = now()
"""


async def upsert_job_state(
    pool: Any,
    *,
    tenant: str,
    entity_id: str,
    job: str,
    content_hash: str,
    job_version: str,
    status: str,
    attempts: int = 1,
    error: str | None = None,
) -> None:
    await pool.execute(
        _UPSERT_SQL,
        tenant,
        entity_id,
        job,
        content_hash,
        job_version,
        status,
        attempts,
        _truncate(error) if error else None,
    )


async def record_failure(
    pool: Any,
    *,
    job: str,
    tenant: str,
    entity_id: str,
    content_hash: str,
    job_version: str,
    attempts: int,
    error: str,
    reason: str,
) -> None:
    """The one place a failed document is recorded and counted (design D3).

    Writes `status = 'failed'` with the truncated error and increments
    `opencg_enrichment_errors_total{job,reason}` once.
    """
    await upsert_job_state(
        pool,
        tenant=tenant,
        entity_id=entity_id,
        job=job,
        content_hash=content_hash,
        job_version=job_version,
        status="failed",
        attempts=attempts,
        error=error,
    )
    record_enrichment_error(job, reason)


async def schedule_is_due(pool: Any, *, tenant: str, name: str, interval: timedelta) -> bool:
    """Due when it never ran, or its last start is at least one interval old."""
    row = await pool.fetchrow(
        """SELECT last_started_at IS NULL OR last_started_at + $3::interval <= now() AS due
           FROM opencg.enrichment_schedule WHERE tenant = $1 AND name = $2""",
        tenant,
        name,
        interval,
    )
    return True if row is None else bool(row["due"])


async def schedule_start(pool: Any, *, tenant: str, name: str) -> None:
    await pool.execute(
        """INSERT INTO opencg.enrichment_schedule
             (tenant, name, last_started_at, last_finished_at, last_status, last_error)
           VALUES ($1, $2, now(), NULL, 'running', NULL)
           ON CONFLICT (tenant, name) DO UPDATE SET
             last_started_at = now(), last_finished_at = NULL,
             last_status = 'running', last_error = NULL""",
        tenant,
        name,
    )


async def schedule_finish(
    pool: Any, *, tenant: str, name: str, status: str, error: str | None = None
) -> None:
    await pool.execute(
        """UPDATE opencg.enrichment_schedule
           SET last_finished_at = now(), last_status = $3, last_error = $4
           WHERE tenant = $1 AND name = $2""",
        tenant,
        name,
        status,
        _truncate(error) if error else None,
    )
