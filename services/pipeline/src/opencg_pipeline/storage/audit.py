"""Audit log writer + queries."""

from __future__ import annotations

import base64
import json
import re
from datetime import datetime
from decimal import Decimal
from typing import Any

import asyncpg
from opencg_shared.metrics import record_audit_write

# audit_log.id is a BIGSERIAL.
MAX_AUDIT_ID = 2**63 - 1
_CURSOR_CHARS = re.compile(r"[A-Za-z0-9_-]+")
_ID_DIGITS = re.compile(r"[0-9]+")

# GET /audit/recent's columns, plus legal_hold.
_SEARCH_COLUMNS = """
id, created_at, correlation_id, tenant, principal, roles, tool,
query, candidate_ids::text[] AS candidate_ids,
final_entity_ids::text[] AS final_entity_ids,
final_context_hash, tokens_in, tokens_out, latency_ms,
outcome, error_code, estimated_cost_usd, usage_by_provider, auth_method,
legal_hold
"""


def _cost_fields(row: dict[str, Any]) -> dict[str, Any]:
    """Normalise the cost columns for JSON: NUMERIC -> float, JSONB text -> list."""
    cost = row.get("estimated_cost_usd")
    if isinstance(cost, Decimal):
        row["estimated_cost_usd"] = float(cost)
    usage = row.get("usage_by_provider")
    if isinstance(usage, str):
        row["usage_by_provider"] = json.loads(usage)
    return row


def encode_cursor(created_at: datetime, audit_id: int) -> str:
    """Keyset cursor: unpadded base64url of `<created_at ISO 8601>|<id>`."""
    raw = f"{created_at.isoformat()}|{audit_id}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, int]:
    """`(created_at, id)` from `encode_cursor`; ValueError when malformed."""
    # urlsafe_b64decode skips characters outside the alphabet, and int() takes
    # signs, spaces and underscores, so check both shapes strictly first.
    if not _CURSOR_CHARS.fullmatch(cursor):
        raise ValueError("malformed cursor")
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        stamp, sep, ident = raw.rpartition("|")
        created_at = datetime.fromisoformat(stamp)
    except ValueError as exc:  # binascii.Error and UnicodeDecodeError included
        raise ValueError("malformed cursor") from exc
    if not sep or created_at.tzinfo is None or not _ID_DIGITS.fullmatch(ident):
        raise ValueError("malformed cursor")
    audit_id = int(ident)
    if not 1 <= audit_id <= MAX_AUDIT_ID:
        raise ValueError("malformed cursor")
    return created_at, audit_id


class AuditStore:
    def __init__(self, dsn: str) -> None:
        self._dsn = dsn
        self._pool: asyncpg.Pool | None = None

    async def connect(self) -> None:
        if self._pool is None:
            self._pool = await asyncpg.create_pool(self._dsn, min_size=1, max_size=4)

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    def _pool_required(self) -> asyncpg.Pool:
        if self._pool is None:
            raise RuntimeError("AuditStore.connect() must be called first")
        return self._pool

    async def write(self, row: dict[str, Any]) -> int:
        pool = self._pool_required()
        sql = """
        INSERT INTO opencg.audit_log (
          correlation_id, tenant, principal, roles, tool, query,
          intent_plan, retriever_versions, model_versions,
          vector_collection, vector_snapshot_id,
          candidate_ids, candidate_decisions, final_entity_ids,
          final_context_hash, tokens_in, tokens_out, latency_ms,
          outcome, error_code, estimated_cost_usd, usage_by_provider, auth_method
        ) VALUES (
          $1,$2,$3,$4,$5,$6,
          $7,$8,$9,
          $10,$11,
          $12,$13,$14,
          $15,$16,$17,$18,
          $19,$20,$21,$22,$23
        )
        RETURNING id
        """
        usage = row.get("usage_by_provider")
        try:
            async with pool.acquire() as conn:
                audit_id = await conn.fetchval(
                    sql,
                    row["correlation_id"],
                    row["tenant"],
                    row["principal"],
                    row["roles"],
                    row["tool"],
                    row["query"],
                    json.dumps(row.get("intent_plan") or {}),
                    json.dumps(row.get("retriever_versions") or {}),
                    json.dumps(row.get("model_versions") or {}),
                    row.get("vector_collection"),
                    row.get("vector_snapshot_id"),
                    row.get("candidate_ids") or [],
                    json.dumps(row.get("candidate_decisions") or []),
                    row.get("final_entity_ids") or [],
                    row["final_context_hash"],
                    row.get("tokens_in", 0),
                    row.get("tokens_out", 0),
                    row.get("latency_ms", 0),
                    row.get("outcome", "ok"),
                    row.get("error_code"),
                    row.get("estimated_cost_usd"),
                    json.dumps(usage) if usage is not None else None,
                    row.get("auth_method"),
                )
        except Exception:
            record_audit_write("retrieval", "error")
            raise
        record_audit_write("retrieval", "ok")
        return audit_id

    async def list_recent(self, tenant: str, limit: int = 50) -> list[dict[str, Any]]:
        pool = self._pool_required()
        sql = """
        SELECT id, created_at, correlation_id, tenant, principal, roles, tool,
               query, candidate_ids::text[] AS candidate_ids,
               final_entity_ids::text[] AS final_entity_ids,
               final_context_hash, tokens_in, tokens_out, latency_ms,
               outcome, error_code, estimated_cost_usd, usage_by_provider, auth_method
        FROM opencg.audit_log
        WHERE tenant = $1
        ORDER BY created_at DESC
        LIMIT $2
        """
        async with pool.acquire() as conn:
            rows = await conn.fetch(sql, tenant, limit)
        return [_cost_fields(dict(r)) for r in rows]

    async def get(self, audit_id: int, *, tenant: str) -> dict[str, Any] | None:
        """One audit row, only if it belongs to `tenant` (another tenant's row is not found)."""
        pool = self._pool_required()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """SELECT id, created_at, correlation_id, tenant, principal,
                          roles, tool, query, intent_plan, retriever_versions,
                          model_versions, vector_collection, vector_snapshot_id,
                          candidate_ids::text[] AS candidate_ids,
                          candidate_decisions,
                          final_entity_ids::text[] AS final_entity_ids,
                          final_context_hash, tokens_in, tokens_out,
                          latency_ms, outcome, error_code, legal_hold,
                          estimated_cost_usd, usage_by_provider, auth_method
                   FROM opencg.audit_log WHERE id = $1 AND tenant = $2""",
                audit_id,
                tenant,
            )
        return _cost_fields(dict(row)) if row else None

    async def search(
        self,
        *,
        tenant: str,
        correlation_id: str | None = None,
        principal: str | None = None,
        tool: str | None = None,
        entity_id: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        before: tuple[datetime, int] | None = None,
        limit: int = 50,
    ) -> tuple[list[dict[str, Any]], str | None]:
        """One page of the tenant's audit rows, newest first, and the next page's cursor."""
        clauses = ["tenant = $1"]
        params: list[Any] = [tenant]

        def where(template: str, *values: Any) -> None:
            first = len(params) + 1
            params.extend(values)
            clauses.append(template.format(*(f"${first + i}" for i in range(len(values)))))

        if correlation_id is not None:
            where("correlation_id = {}", correlation_id)
        if principal is not None:
            where("principal = {}", principal)
        if tool is not None:
            where("tool = {}", tool)
        if entity_id is not None:
            # Containment, so the GIN index on candidate_ids (115_audit_search.sql) serves it.
            where("candidate_ids @> ARRAY[{}::uuid]", entity_id)
        if since is not None:
            where("created_at >= {}", since)
        if until is not None:
            where("created_at < {}", until)
        if before is not None:
            where("(created_at, id) < ({}, {})", *before)
        params.append(limit + 1)
        sql = f"""
        SELECT {_SEARCH_COLUMNS}
        FROM opencg.audit_log
        WHERE {" AND ".join(clauses)}
        ORDER BY created_at DESC, id DESC
        LIMIT ${len(params)}
        """
        async with self._pool_required().acquire() as conn:
            rows = [_cost_fields(dict(r)) for r in await conn.fetch(sql, *params)]
        if len(rows) <= limit:
            return rows, None
        rows = rows[:limit]
        return rows, encode_cursor(rows[-1]["created_at"], rows[-1]["id"])

    async def place_legal_hold(
        self, audit_id: int, *, tenant: str, on_conn: Any | None = None
    ) -> dict[str, Any] | None:
        """Set `legal_hold` on one of the tenant's rows; None when there is no such row.

        `on_conn(conn)` runs in the same transaction (the pipeline writes its
        access audit row there). Holding a held row changes nothing.
        """
        async with self._pool_required().acquire() as conn, conn.transaction():
            row = await conn.fetchrow(
                """SELECT legal_hold, created_at FROM opencg.audit_log
                   WHERE id = $1 AND tenant = $2 FOR UPDATE""",
                audit_id,
                tenant,
            )
            if row is None:
                return None
            if not row["legal_hold"]:
                # The one UPDATE the immutability trigger (030_audit.sql) allows. The
                # full primary key lets Postgres prune to the row's partition.
                await conn.execute(
                    """UPDATE opencg.audit_log SET legal_hold = TRUE
                       WHERE id = $1 AND created_at = $2 AND tenant = $3""",
                    audit_id,
                    row["created_at"],
                    tenant,
                )
            if on_conn is not None:
                await on_conn(conn)
        return {"id": audit_id, "legal_hold": True, "changed": not row["legal_hold"]}

    async def list_for_entity(
        self, *, tenant: str, entity_id: str, limit: int = 20
    ) -> list[dict[str, Any]]:
        """Return recent retrieval audits where the entity reached final context."""
        pool = self._pool_required()
        sql = """
        SELECT id, created_at, correlation_id, tool, query, outcome
        FROM opencg.audit_log
        WHERE tenant = $1
          AND $2::uuid = ANY(final_entity_ids)
        ORDER BY created_at DESC
        LIMIT $3
        """
        async with pool.acquire() as conn:
            rows = await conn.fetch(sql, tenant, entity_id, limit)
        return [dict(row) for row in rows]
