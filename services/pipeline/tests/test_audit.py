from __future__ import annotations

import base64
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from opencg_pipeline.storage.audit import AuditStore, decode_cursor, encode_cursor


class _Acquire:
    def __init__(self, conn: _Conn) -> None:
        self.conn = conn

    async def __aenter__(self) -> _Conn:
        return self.conn

    async def __aexit__(self, *exc: object) -> None:
        return None


class _Conn:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        self.calls.append((sql, args))
        return [
            {
                "id": 7,
                "created_at": datetime(2026, 6, 11),
                "correlation_id": "corr-7",
                "tool": "retrieve_for_context",
                "query": "prompt caching",
                "outcome": "ok",
            }
        ]


class _Pool:
    def __init__(self, conn: _Conn) -> None:
        self.conn = conn

    def acquire(self) -> _Acquire:
        return _Acquire(self.conn)


@pytest.mark.asyncio
async def test_list_for_entity_filters_final_context_and_tenant():
    conn = _Conn()
    store = AuditStore("postgresql://unused")
    store._pool = _Pool(conn)  # type: ignore[assignment]

    rows = await store.list_for_entity(
        tenant="default", entity_id="11111111-1111-4111-8111-111111111111", limit=10
    )

    assert rows[0]["id"] == 7
    sql, args = conn.calls[0]
    assert "ANY(final_entity_ids)" in sql
    assert "tenant = $1" in sql
    assert args == ("default", "11111111-1111-4111-8111-111111111111", 10)


# --- search, cursor and legal hold (add-audit-search) ------------------------------------


class _SearchConn:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        self.calls.append((sql, args))
        return self.rows


def _store(conn: Any) -> AuditStore:
    store = AuditStore("postgresql://unused")
    store._pool = _Pool(conn)  # type: ignore[assignment]
    return store


def _audit_row(audit_id: int, minute: int) -> dict[str, Any]:
    return {
        "id": audit_id,
        "created_at": datetime(2026, 12, 1, 0, minute, tzinfo=UTC),
        "estimated_cost_usd": Decimal("0.000125"),
        "usage_by_provider": '[{"provider": "ollama"}]',
        "legal_hold": False,
    }


@pytest.mark.asyncio
async def test_search_without_filters_is_scoped_to_the_tenant_and_ordered():
    conn = _SearchConn([])
    rows, cursor = await _store(conn).search(tenant="acme", limit=50)
    assert (rows, cursor) == ([], None)
    sql, args = conn.calls[0]
    assert "WHERE tenant = $1\n" in sql
    assert "ORDER BY created_at DESC, id DESC" in sql
    assert "legal_hold" in sql and "candidate_ids::text[]" in sql
    assert args == ("acme", 51)


@pytest.mark.asyncio
async def test_search_binds_every_filter_as_a_parameter():
    conn = _SearchConn([])
    since = datetime(2026, 12, 1, tzinfo=UTC)
    until = datetime(2026, 12, 2, tzinfo=UTC)
    before = (datetime(2026, 12, 1, 12, tzinfo=UTC), 41)
    await _store(conn).search(
        tenant="default",
        correlation_id="c-1",
        principal="alice'; DROP TABLE x; --",
        tool="retrieve_for_context",
        entity_id="11111111-1111-4111-8111-111111111111",
        since=since,
        until=until,
        before=before,
        limit=10,
    )
    sql, args = conn.calls[0]
    for clause in (
        "tenant = $1",
        "correlation_id = $2",
        "principal = $3",
        "tool = $4",
        "candidate_ids @> ARRAY[$5::uuid]",
        "created_at >= $6",
        "created_at < $7",
        "(created_at, id) < ($8, $9)",
        "LIMIT $10",
    ):
        assert clause in sql, clause
    assert "DROP TABLE" not in sql
    assert args == (
        "default",
        "c-1",
        "alice'; DROP TABLE x; --",
        "retrieve_for_context",
        "11111111-1111-4111-8111-111111111111",
        since,
        until,
        before[0],
        41,
        11,
    )


@pytest.mark.asyncio
async def test_search_returns_a_cursor_only_when_another_page_exists():
    rows = [_audit_row(3, 3), _audit_row(2, 2), _audit_row(1, 1)]
    page, cursor = await _store(_SearchConn(rows)).search(tenant="default", limit=2)
    assert [r["id"] for r in page] == [3, 2]
    assert decode_cursor(cursor) == (rows[1]["created_at"], 2)
    # Cost columns are normalised as in list_recent.
    assert page[0]["estimated_cost_usd"] == pytest.approx(0.000125)
    assert page[0]["usage_by_provider"] == [{"provider": "ollama"}]

    last, cursor = await _store(_SearchConn(rows[:2])).search(tenant="default", limit=2)
    assert len(last) == 2 and cursor is None


def test_cursor_round_trip_keeps_microseconds_and_offset():
    stamp = datetime(2026, 12, 1, 9, 30, 15, 123456, tzinfo=UTC)
    cursor = encode_cursor(stamp, 9_000_000_000)
    assert "=" not in cursor
    assert decode_cursor(cursor) == (stamp, 9_000_000_000)


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


@pytest.mark.parametrize(
    "cursor",
    [
        "not-a-cursor",
        "",
        _b64(b"2026-12-01T00:00:00+00:00"),  # no id
        _b64(b"2026-12-01T00:00:00|7"),  # no offset
        _b64(b"yesterday|7"),
        _b64(b"2026-12-01T00:00:00+00:00|seven"),
        _b64(b"2026-12-01T00:00:00+00:00|0"),
        _b64(b"2026-12-01T00:00:00+00:00|9223372036854775808"),  # beyond BIGINT
        _b64(b"\xff\xfe|7"),
        _b64(b"2026-12-01T00:00:00+00:00| +4_2 "),  # int() would accept this
        _b64(b"2026-12-01T00:00:00+00:00|42") + "!!!!",  # b64decode would skip the junk
        _b64(b"2026-12-01T00:00:00+00:00|42") + "==",
        _b64(b"2026-12-01T00:00:00+00:00|42").replace("-", "+") + "/",  # standard alphabet
        _b64(b"2026-12-01 00:00:00+00:00|42"),  # fromisoformat would accept the space
        _b64(b"0001-01-01T00:00:00+05:00|42"),  # before year 1 in UTC
    ],
)
def test_malformed_cursor_is_a_value_error(cursor):
    with pytest.raises(ValueError):
        decode_cursor(cursor)


class _Tx:
    def __init__(self, conn: _HoldConn) -> None:
        self.conn = conn

    async def __aenter__(self) -> None:
        self.conn.events.append("begin")

    async def __aexit__(self, exc_type, *_exc: object) -> None:
        self.conn.events.append("rollback" if exc_type else "commit")


class _HoldConn:
    CREATED = datetime(2026, 12, 1, 8, tzinfo=UTC)

    def __init__(self, held: bool | None) -> None:
        self.held = held  # None: no such row in the tenant
        self.events: list[str] = []
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    def transaction(self) -> _Tx:
        return _Tx(self)

    async def fetchrow(self, sql: str, *args: Any) -> dict[str, Any] | None:
        self.calls.append((sql, args))
        self.events.append("select")
        if self.held is None:
            return None
        return {"legal_hold": self.held, "created_at": self.CREATED}

    async def execute(self, sql: str, *args: Any) -> None:
        self.calls.append((sql, args))
        self.events.append("update")


def _recording(conn: _HoldConn, seen: list[Any]):
    async def on_conn(c: Any) -> None:
        seen.append(c)
        conn.events.append("access-row")

    return on_conn


@pytest.mark.asyncio
async def test_hold_updates_an_unheld_row_and_records_in_the_transaction():
    conn = _HoldConn(held=False)
    seen: list[Any] = []
    result = await _store(conn).place_legal_hold(
        42, tenant="default", on_conn=_recording(conn, seen)
    )
    assert result == {"id": 42, "legal_hold": True, "changed": True}
    assert conn.events == ["begin", "select", "update", "access-row", "commit"]
    assert seen == [conn]
    select_sql, select_args = conn.calls[0]
    assert "FOR UPDATE" in select_sql and "tenant = $2" in select_sql
    assert select_args == (42, "default")
    update_sql, update_args = conn.calls[1]
    assert "SET legal_hold = TRUE" in update_sql
    assert "id = $1 AND created_at = $2 AND tenant = $3" in update_sql
    assert update_args == (42, _HoldConn.CREATED, "default")


@pytest.mark.asyncio
async def test_hold_on_a_held_row_changes_nothing_but_still_records():
    conn = _HoldConn(held=True)
    seen: list[Any] = []
    result = await _store(conn).place_legal_hold(
        42, tenant="default", on_conn=_recording(conn, seen)
    )
    assert result == {"id": 42, "legal_hold": True, "changed": False}
    assert conn.events == ["begin", "select", "access-row", "commit"]


@pytest.mark.asyncio
async def test_hold_on_a_missing_row_returns_none_and_records_nothing():
    conn = _HoldConn(held=None)
    seen: list[Any] = []
    assert (
        await _store(conn).place_legal_hold(42, tenant="acme", on_conn=_recording(conn, seen))
        is None
    )
    assert conn.events == ["begin", "select", "commit"]
    assert seen == []


@pytest.mark.asyncio
async def test_failed_access_row_rolls_the_hold_back():
    conn = _HoldConn(held=False)

    async def on_conn(_c: Any) -> None:
        raise RuntimeError("insert failed")

    with pytest.raises(RuntimeError):
        await _store(conn).place_legal_hold(42, tenant="default", on_conn=on_conn)
    assert conn.events == ["begin", "select", "update", "rollback"]
