"""Ingestion run history in Postgres (`opencg.ingestion_run`).

One row per run, inserted when the run is queued and updated in place as it
moves through its statuses (add-durable-ingestion-runs, design D2-D6). Every
statement filters on the tenant. Methods raise on a database error; the server
decides which failures refuse a run and which are only logged and counted.
"""

from __future__ import annotations

import base64
from datetime import UTC, datetime
from typing import Any, get_args
from uuid import UUID, uuid4

from opencg_shared import IngestionRun, IngestionRunStatus, IngestionRunTrigger

MAX_ERROR_CHARS = 2000
RECENT_LIMIT = 100
STATUSES: tuple[str, ...] = get_args(IngestionRunStatus)
INTERRUPTED_ERROR = (
    "no terminal status was recorded before the ingestion service stopped; "
    "the run may have finished"
)

_COLUMNS = """
  run_id, connector, source, repo, trigger, status, classification, requested_by,
  started_at, finished_at, parents, chunks, tombstoned, embed_errors,
  kinds_created, kinds_reused, concepts_kinded, error
"""


class InvalidCursor(ValueError):
    """The `before` cursor of a history page is malformed."""


def encode_cursor(started_at: datetime, run_id: str) -> str:
    raw = f"{started_at.isoformat()}|{run_id}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        stamp, run_id = base64.urlsafe_b64decode(padded.encode()).decode().split("|")
        started_at = datetime.fromisoformat(stamp)
        if started_at.tzinfo is None:
            raise ValueError("no timezone")
        return started_at, UUID(run_id)
    except (ValueError, UnicodeDecodeError) as exc:
        raise InvalidCursor("before is not a cursor returned by this API") from exc


def _run(row: Any) -> IngestionRun:
    data = {key: row[key] for key in IngestionRun.model_fields if key in row.keys()}
    data["run_id"] = str(row["run_id"])
    return IngestionRun(**data)


class RunStore:
    def __init__(self, pool: Any, tenant: str, *, retention_days: int = 90) -> None:
        self._pool = pool
        self._tenant = tenant
        self._retention_days = retention_days

    async def add(
        self,
        *,
        connector: str,
        repo: str | None,
        classification: str = "internal",
        requested_by: str | None = None,
        source: str | None = None,
        trigger: IngestionRunTrigger = "manual",
        tenant: str | None = None,
    ) -> IngestionRun:
        sql = f"""
        INSERT INTO opencg.ingestion_run (
          run_id, tenant, connector, source, repo, trigger, status, classification,
          requested_by, started_at
        ) VALUES ($1, $2, $3, $4, $5, $6, 'queued', $7, $8, $9)
        RETURNING {_COLUMNS}
        """
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                sql,
                uuid4(),
                tenant or self._tenant,
                connector,
                source,
                repo,
                trigger,
                classification,
                requested_by,
                datetime.now(tz=UTC),
            )
        return _run(row)

    async def update(
        self,
        run_id: str,
        *,
        status: IngestionRunStatus | None = None,
        parents: int | None = None,
        chunks: int | None = None,
        tombstoned: int | None = None,
        error: str | None = None,
        embed_errors: int | None = None,
        finished: bool = False,
        kinds_created: int | None = None,
        kinds_reused: int | None = None,
        concepts_kinded: int | None = None,
        tenant: str | None = None,
    ) -> IngestionRun | None:
        sql = f"""
        UPDATE opencg.ingestion_run SET
          status = COALESCE($3, status),
          parents = COALESCE($4, parents),
          chunks = COALESCE($5, chunks),
          tombstoned = COALESCE($6, tombstoned),
          error = COALESCE($7, error),
          embed_errors = COALESCE($8, embed_errors),
          kinds_created = COALESCE($9, kinds_created),
          kinds_reused = COALESCE($10, kinds_reused),
          concepts_kinded = COALESCE($11, concepts_kinded),
          finished_at = CASE WHEN $12 THEN now() ELSE finished_at END,
          updated_at = now()
        WHERE tenant = $1 AND run_id = $2
        RETURNING {_COLUMNS}
        """
        try:
            key = UUID(run_id)
        except ValueError:
            return None
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                sql,
                tenant or self._tenant,
                key,
                status,
                parents,
                chunks,
                tombstoned,
                error[:MAX_ERROR_CHARS] if error is not None else None,
                embed_errors,
                kinds_created,
                kinds_reused,
                concepts_kinded,
                finished,
            )
        return _run(row) if row is not None else None

    async def list_page(
        self,
        *,
        limit: int = 50,
        before: str | None = None,
        source: str | None = None,
        status: str | None = None,
        tenant: str | None = None,
    ) -> tuple[list[IngestionRun], str | None]:
        """Newest first by (started_at, run_id); the second value is the next cursor."""
        clauses = ["tenant = $1"]
        args: list[Any] = [tenant or self._tenant]
        if before is not None:
            stamp, last_id = decode_cursor(before)
            args += [stamp, last_id]
            clauses.append(f"(started_at, run_id) < (${len(args) - 1}, ${len(args)})")
        if source is not None:
            args.append(source)
            clauses.append(f"source = ${len(args)}")
        if status is not None:
            args.append(status)
            clauses.append(f"status = ${len(args)}")
        args.append(limit + 1)
        sql = (
            f"SELECT {_COLUMNS} FROM opencg.ingestion_run WHERE {' AND '.join(clauses)} "
            f"ORDER BY started_at DESC, run_id DESC LIMIT ${len(args)}"
        )
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(sql, *args)
        runs = [_run(row) for row in rows[:limit]]
        more = len(rows) > limit
        return runs, encode_cursor(runs[-1].started_at, runs[-1].run_id) if more else None

    async def list_recent(self, tenant: str | None = None) -> list[IngestionRun]:
        runs, _ = await self.list_page(limit=RECENT_LIMIT, tenant=tenant)
        return runs

    async def recover_interrupted(self, tenant: str | None = None) -> list[str]:
        """Mark this tenant's queued and running rows `interrupted`; the connector of each."""
        sql = """
        UPDATE opencg.ingestion_run
           SET status = 'interrupted', finished_at = now(), updated_at = now(), error = $2
         WHERE tenant = $1 AND status IN ('queued', 'running')
        RETURNING connector
        """
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(sql, tenant or self._tenant, INTERRUPTED_ERROR)
        return [row["connector"] for row in rows]

    async def prune(self, tenant: str | None = None) -> int:
        """Delete finished rows older than the retention; active runs are never deleted."""
        sql = """
        DELETE FROM opencg.ingestion_run
         WHERE tenant = $1
           AND started_at < now() - make_interval(days => $2)
           AND status NOT IN ('queued', 'running')
        """
        async with self._pool.acquire() as conn:
            result = await conn.execute(sql, tenant or self._tenant, self._retention_days)
        try:
            return int(str(result).rsplit(" ", 1)[-1])
        except ValueError:
            return 0
