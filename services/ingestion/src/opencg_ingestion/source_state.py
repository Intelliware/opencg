"""`opencg.connector_state`: one row per configured source (design D4)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

_COLUMNS = """
  source_name, connector, cursor, settings_fingerprint, last_run_at, last_status,
  last_error, last_success_at, last_embed_errors, consecutive_failures
"""


@dataclass(frozen=True)
class SourceState:
    source_name: str
    connector: str
    cursor: str | None = None
    settings_fingerprint: str | None = None
    last_run_at: datetime | None = None
    last_status: Literal["succeeded", "failed"] | None = None
    last_error: str | None = None
    last_success_at: datetime | None = None
    last_embed_errors: int = 0
    consecutive_failures: int = 0


def _state(row: Any) -> SourceState:
    return SourceState(**{key: row[key] for key in SourceState.__dataclass_fields__})


class SourceStateStore:
    def __init__(self, pool: Any) -> None:
        self._pool = pool

    async def load_all(self, tenant: str) -> dict[str, SourceState]:
        sql = f"SELECT {_COLUMNS} FROM opencg.connector_state WHERE tenant = $1"
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(sql, tenant)
        return {row["source_name"]: _state(row) for row in rows}

    async def load(self, tenant: str, source_name: str) -> SourceState | None:
        sql = (
            f"SELECT {_COLUMNS} FROM opencg.connector_state "
            "WHERE tenant = $1 AND source_name = $2"
        )
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(sql, tenant, source_name)
        return _state(row) if row is not None else None

    async def save(self, tenant: str, state: SourceState) -> None:
        sql = """
        INSERT INTO opencg.connector_state (
          tenant, source_name, connector, cursor, settings_fingerprint, last_run_at,
          last_status, last_error, last_success_at, last_embed_errors, consecutive_failures
        ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
        ON CONFLICT (tenant, source_name) DO UPDATE SET
          connector = EXCLUDED.connector,
          cursor = EXCLUDED.cursor,
          settings_fingerprint = EXCLUDED.settings_fingerprint,
          last_run_at = EXCLUDED.last_run_at,
          last_status = EXCLUDED.last_status,
          last_error = EXCLUDED.last_error,
          last_success_at = EXCLUDED.last_success_at,
          last_embed_errors = EXCLUDED.last_embed_errors,
          consecutive_failures = EXCLUDED.consecutive_failures,
          updated_at = now()
        """
        async with self._pool.acquire() as conn:
            await conn.execute(
                sql,
                tenant,
                state.source_name,
                state.connector,
                state.cursor,
                state.settings_fingerprint,
                state.last_run_at,
                state.last_status,
                state.last_error,
                state.last_success_at,
                state.last_embed_errors,
                state.consecutive_failures,
            )
