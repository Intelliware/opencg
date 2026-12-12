"""`opencg.connector_state` reads and upserts, checked against the SQL sent."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from opencg_ingestion.source_state import SourceState, SourceStateStore

pytestmark = pytest.mark.asyncio


class _Conn:
    def __init__(self, rows: list[dict[str, Any]] | None = None) -> None:
        self.rows = rows or []
        self.calls: list[tuple[str, str, tuple[Any, ...]]] = []

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        self.calls.append(("fetch", sql, args))
        return self.rows

    async def fetchrow(self, sql: str, *args: Any) -> dict[str, Any] | None:
        self.calls.append(("fetchrow", sql, args))
        return self.rows[0] if self.rows else None

    async def execute(self, sql: str, *args: Any) -> None:
        self.calls.append(("execute", sql, args))


class _Acquire:
    def __init__(self, conn: _Conn) -> None:
        self._conn = conn

    async def __aenter__(self) -> _Conn:
        return self._conn

    async def __aexit__(self, *exc: object) -> None:
        return None


class _Pool:
    def __init__(self, conn: _Conn) -> None:
        self._conn = conn

    def acquire(self) -> _Acquire:
        return _Acquire(self._conn)


NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
ROW = {
    "source_name": "handbook",
    "connector": "git",
    "cursor": "abc",
    "settings_fingerprint": "fp",
    "last_run_at": NOW,
    "last_status": "succeeded",
    "last_error": None,
    "last_success_at": NOW,
    "last_embed_errors": 0,
    "consecutive_failures": 0,
}


async def test_load_all_is_scoped_to_the_tenant():
    conn = _Conn([ROW])
    states = await SourceStateStore(_Pool(conn)).load_all("default")
    assert states == {"handbook": SourceState(**ROW)}
    ((kind, sql, args),) = conn.calls
    assert kind == "fetch" and "FROM opencg.connector_state WHERE tenant = $1" in sql
    assert args == ("default",)


async def test_load_one_and_missing():
    conn = _Conn([ROW])
    assert await SourceStateStore(_Pool(conn)).load("default", "handbook") == SourceState(**ROW)
    assert conn.calls[0][2] == ("default", "handbook")
    assert await SourceStateStore(_Pool(_Conn())).load("default", "nope") is None


async def test_save_upserts_every_field():
    conn = _Conn()
    state = SourceState(
        **{**ROW, "last_status": "failed", "last_error": "boom", "consecutive_failures": 2}
    )
    await SourceStateStore(_Pool(conn)).save("default", state)
    ((kind, sql, args),) = conn.calls
    assert kind == "execute"
    assert "INSERT INTO opencg.connector_state" in sql
    assert "ON CONFLICT (tenant, source_name) DO UPDATE" in sql
    assert args == (
        "default",
        "handbook",
        "git",
        "abc",
        "fp",
        NOW,
        "failed",
        "boom",
        NOW,
        0,
        2,
    )
