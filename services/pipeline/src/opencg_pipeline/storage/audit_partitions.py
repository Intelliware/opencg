"""Scheduled weekly partition maintenance for `opencg.audit_log`.

Each run checks out one Postgres connection, opens a transaction, takes a
transaction-scoped advisory lock (`pg_try_advisory_xact_lock`), and only when
acquired calls `opencg.ensure_audit_partitions(weeks_ahead)` in the same
transaction. Errors are logged and counted so retrieval and `/readyz` are
unaffected.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field

import asyncpg
from opencg_shared.config import AuditPartitionsCfg
from opencg_shared.metrics import AUDIT_PARTITION_ERRORS, AUDIT_PARTITIONS_CREATED

log = logging.getLogger(__name__)

# Fixed 64-bit signed advisory lock key ("OCG_APAR" in ASCII) so only one
# pipeline replica runs `ensure_audit_partitions` at a time.
ADVISORY_LOCK_KEY = 0x4F43475F41504152


@dataclass
class _LogState:
    missing_function_logged: bool = False
    skipped_partitions: set[str] = field(default_factory=set)


_LOG_STATE = _LogState()


def reset_log_state() -> None:
    """Clear once-per-process log deduplication flags (intended for tests)."""
    _LOG_STATE.missing_function_logged = False
    _LOG_STATE.skipped_partitions.clear()


def _classify_error(exc: Exception) -> str:
    sqlstate = getattr(exc, "sqlstate", None)
    if isinstance(exc, asyncpg.exceptions.UndefinedFunctionError) or sqlstate == "42883":
        return "missing_function"
    if isinstance(exc, asyncpg.exceptions.LockNotAvailableError) or sqlstate == "55P03":
        return "lock_timeout"
    return "error"


async def run_once(pool: asyncpg.Pool, weeks_ahead: int) -> list[dict[str, str]]:
    """Run one partition maintenance pass under a transaction-scoped advisory lock.

    Returns the `(partition, action)` rows from `opencg.ensure_audit_partitions`,
    or an empty list if another replica held the lock or an error occurred.
    """
    try:
        async with pool.acquire() as conn:
            async with conn.transaction():
                acquired = await conn.fetchval(
                    "SELECT pg_try_advisory_xact_lock($1)",
                    ADVISORY_LOCK_KEY,
                )
                if not acquired:
                    log.debug("audit partition maintenance skipped: advisory lock held")
                    return []
                rows = await conn.fetch(
                    "SELECT partition, action FROM opencg.ensure_audit_partitions($1)",
                    weeks_ahead,
                )
    except Exception as exc:
        reason = _classify_error(exc)
        AUDIT_PARTITION_ERRORS.labels(reason=reason).inc()
        if reason == "missing_function":
            if not _LOG_STATE.missing_function_logged:
                _LOG_STATE.missing_function_logged = True
                log.warning(
                    "audit partition maintenance skipped: opencg.ensure_audit_partitions "
                    "is missing; run `make db-apply SQL=130_audit_partitions.sql` on "
                    "existing volumes"
                )
            else:
                log.debug("audit partition maintenance skipped: missing function")
        elif reason == "lock_timeout":
            log.warning("audit partition maintenance timed out waiting for lock: %s", exc)
        else:
            log.warning("audit partition maintenance failed: %s", exc)
        return []

    _LOG_STATE.missing_function_logged = False
    results = [{"partition": str(r["partition"]), "action": str(r["action"])} for r in rows]

    created = [r["partition"] for r in results if r["action"] == "created"]
    if created:
        AUDIT_PARTITIONS_CREATED.inc(len(created))
        log.info(
            "created %d audit_log partition(s): %s",
            len(created),
            ", ".join(created),
        )

    skipped = [
        r["partition"]
        for r in results
        if r["action"] == "skipped_default_rows"
        and r["partition"] not in _LOG_STATE.skipped_partitions
    ]
    if skipped:
        _LOG_STATE.skipped_partitions.update(skipped)
        log.info(
            "skipped audit_log partition(s) %s because audit_log_default already holds "
            "rows in range (expected for the current week on existing volumes)",
            ", ".join(skipped),
        )

    return results


async def maintain(
    pool: asyncpg.Pool,
    partitions: AuditPartitionsCfg,
    *,
    interval_seconds: float | None = None,
) -> None:
    """Ensure weekly `opencg.audit_log` partitions at startup and periodically."""
    sleep_s = (
        interval_seconds
        if interval_seconds is not None
        else float(partitions.check_interval_hours) * 3600.0
    )
    while True:
        await run_once(pool, partitions.weeks_ahead)
        await asyncio.sleep(sleep_s)
