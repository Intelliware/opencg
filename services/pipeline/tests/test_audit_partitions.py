from __future__ import annotations

import asyncio
import logging
from typing import Any

import asyncpg
import pytest
from opencg_pipeline.storage import audit_partitions
from opencg_shared.config import AuditCfg, AuditPartitionsCfg, load_config
from opencg_shared.metrics import REGISTRY
from pydantic import ValidationError


def _counter(name: str, labels: dict[str, str] | None = None) -> float:
    return REGISTRY.get_sample_value(name, labels or {}) or 0.0


class _Tx:
    def __init__(self, conn: _Conn) -> None:
        self.conn = conn

    async def __aenter__(self) -> _Tx:
        self.conn.events.append("tx.begin")
        self.conn.in_tx = True
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.conn.in_tx = False
        self.conn.events.append("tx.rollback" if exc_type is not None else "tx.commit")


class _Conn:
    def __init__(
        self,
        *,
        lock_acquired: bool = True,
        rows: list[dict[str, str]] | None = None,
        fetch_error: Exception | None = None,
        conn_id: int = 1,
    ) -> None:
        self.conn_id = conn_id
        self.lock_acquired = lock_acquired
        self.rows = rows if rows is not None else []
        self.fetch_error = fetch_error
        self.in_tx = False
        self.events: list[str] = []
        self.calls: list[tuple[str, tuple[Any, ...], bool]] = []

    def transaction(self) -> _Tx:
        return _Tx(self)

    async def fetchval(self, sql: str, *args: Any) -> Any:
        self.calls.append((sql, args, self.in_tx))
        self.events.append(f"fetchval:{sql}")
        return self.lock_acquired

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, str]]:
        self.calls.append((sql, args, self.in_tx))
        self.events.append(f"fetch:{sql}")
        if self.fetch_error is not None:
            raise self.fetch_error
        return self.rows


class _Acquire:
    def __init__(self, pool: _Pool, conn: _Conn) -> None:
        self.pool = pool
        self.conn = conn

    async def __aenter__(self) -> _Conn:
        self.pool.acquired.append(self.conn)
        return self.conn

    async def __aexit__(self, *exc: object) -> None:
        return None


class _Pool:
    def __init__(self, *conns: _Conn) -> None:
        self._conns = list(conns)
        self._idx = 0
        self.acquired: list[_Conn] = []

    def acquire(self) -> _Acquire:
        conn = self._conns[min(self._idx, len(self._conns) - 1)]
        self._idx += 1
        return _Acquire(self, conn)


@pytest.fixture(autouse=True)
def _reset_log_state() -> None:
    audit_partitions.reset_log_state()


@pytest.mark.asyncio
async def test_lock_not_acquired_skips_without_calling_ensure():
    conn = _Conn(lock_acquired=False)
    pool = _Pool(conn)
    before = _counter("opencg_audit_partitions_created_total")

    result = await audit_partitions.run_once(pool, 4)  # type: ignore[arg-type]

    assert result == []
    assert len(pool.acquired) == 1
    assert len(conn.calls) == 1
    sql, args, in_tx = conn.calls[0]
    assert "pg_try_advisory_xact_lock" in sql
    assert args == (audit_partitions.ADVISORY_LOCK_KEY,)
    assert in_tx is True
    assert all("ensure_audit_partitions" not in call[0] for call in conn.calls)
    assert _counter("opencg_audit_partitions_created_total") == before


@pytest.mark.asyncio
async def test_lock_and_ensure_share_connection_and_transaction_without_session_lock():
    conn = _Conn(
        lock_acquired=True,
        rows=[
            {"partition": "audit_log_p20261207", "action": "exists"},
            {"partition": "audit_log_p20261214", "action": "created"},
            {"partition": "audit_log_p20261221", "action": "created"},
        ],
    )
    pool = _Pool(conn)
    before = _counter("opencg_audit_partitions_created_total")

    result = await audit_partitions.run_once(pool, 4)  # type: ignore[arg-type]

    assert len(result) == 3
    assert len(pool.acquired) == 1
    assert len(conn.calls) == 2

    lock_sql, lock_args, lock_in_tx = conn.calls[0]
    ensure_sql, ensure_args, ensure_in_tx = conn.calls[1]
    assert "pg_try_advisory_xact_lock" in lock_sql
    assert lock_args == (audit_partitions.ADVISORY_LOCK_KEY,)
    assert lock_in_tx is True
    assert "opencg.ensure_audit_partitions" in ensure_sql
    assert ensure_args == (4,)
    assert ensure_in_tx is True

    # Single transaction brackets both queries; no session-level advisory lock/unlock.
    assert conn.events[0] == "tx.begin"
    assert conn.events[-1] == "tx.commit"
    assert conn.events.count("tx.begin") == 1
    all_sql = " ".join(sql for sql, _, _ in conn.calls)
    assert "pg_advisory_unlock" not in all_sql
    assert "pg_try_advisory_lock(" not in all_sql

    assert _counter("opencg_audit_partitions_created_total") == before + 2


@pytest.mark.asyncio
async def test_skipped_default_rows_logged_once_at_info(caplog: pytest.LogCaptureFixture):
    rows = [
        {"partition": "audit_log_p20261207", "action": "skipped_default_rows"},
        {"partition": "audit_log_p20261214", "action": "exists"},
    ]
    pool = _Pool(_Conn(rows=rows), _Conn(rows=rows))

    with caplog.at_level(logging.INFO, logger=audit_partitions.log.name):
        await audit_partitions.run_once(pool, 1)  # type: ignore[arg-type]
        await audit_partitions.run_once(pool, 1)  # type: ignore[arg-type]

    info_msgs = [
        r.getMessage()
        for r in caplog.records
        if r.levelno == logging.INFO and "audit_log_p20261207" in r.getMessage()
    ]
    assert len(info_msgs) == 1


@pytest.mark.asyncio
async def test_undefined_function_counts_missing_function_and_logs_db_apply_once(
    caplog: pytest.LogCaptureFixture,
):
    err = asyncpg.exceptions.UndefinedFunctionError(
        "function opencg.ensure_audit_partitions(integer) does not exist"
    )
    pool = _Pool(_Conn(fetch_error=err), _Conn(fetch_error=err))
    before = _counter("opencg_audit_partition_errors_total", {"reason": "missing_function"})

    with caplog.at_level(logging.WARNING, logger=audit_partitions.log.name):
        assert await audit_partitions.run_once(pool, 4) == []  # type: ignore[arg-type]
        assert await audit_partitions.run_once(pool, 4) == []  # type: ignore[arg-type]

    assert (
        _counter("opencg_audit_partition_errors_total", {"reason": "missing_function"})
        == before + 2
    )
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "make db-apply SQL=130_audit_partitions.sql" in warnings[0]


@pytest.mark.asyncio
async def test_lock_timeout_counts_lock_timeout_reason():
    err = asyncpg.exceptions.LockNotAvailableError("canceling statement due to lock timeout")
    pool = _Pool(_Conn(fetch_error=err))
    before = _counter("opencg_audit_partition_errors_total", {"reason": "lock_timeout"})

    result = await audit_partitions.run_once(pool, 4)  # type: ignore[arg-type]

    assert result == []
    assert _counter("opencg_audit_partition_errors_total", {"reason": "lock_timeout"}) == before + 1


@pytest.mark.asyncio
async def test_other_error_counts_error_and_maintain_loop_continues():
    c1 = _Conn(fetch_error=RuntimeError("connection reset"))
    c2 = _Conn(rows=[{"partition": "audit_log_p20261228", "action": "created"}])
    pool = _Pool(c1, c2)

    err_before = _counter("opencg_audit_partition_errors_total", {"reason": "error"})
    created_before = _counter("opencg_audit_partitions_created_total")

    second_done = asyncio.Event()
    orig_run_once = audit_partitions.run_once
    runs = 0

    async def _wrapped(p: Any, weeks_ahead: int) -> list[dict[str, str]]:
        nonlocal runs
        out = await orig_run_once(p, weeks_ahead)
        runs += 1
        if runs >= 2:
            second_done.set()
        return out

    cfg = AuditPartitionsCfg(weeks_ahead=4, check_interval_hours=1)
    orig = audit_partitions.run_once
    audit_partitions.run_once = _wrapped  # type: ignore[assignment]
    try:
        task = asyncio.create_task(
            audit_partitions.maintain(pool, cfg, interval_seconds=0.01)  # type: ignore[arg-type]
        )
        await asyncio.wait_for(second_done.wait(), timeout=2.0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        audit_partitions.run_once = orig  # type: ignore[assignment]

    assert _counter("opencg_audit_partition_errors_total", {"reason": "error"}) == err_before + 1
    assert _counter("opencg_audit_partitions_created_total") >= created_before + 1


def test_audit_partitions_config_defaults_and_bounds(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENCG_CONFIG", raising=False)
    cfg = load_config()
    assert cfg.audit.retention_days == 90
    assert cfg.audit.partitions.weeks_ahead == 4
    assert cfg.audit.partitions.check_interval_hours == 24

    # Boundary values accepted
    assert AuditPartitionsCfg(weeks_ahead=0, check_interval_hours=1).weeks_ahead == 0
    assert AuditPartitionsCfg(weeks_ahead=52, check_interval_hours=1).weeks_ahead == 52
    assert AuditCfg().partitions.weeks_ahead == 4

    # Out-of-range values rejected
    with pytest.raises(ValidationError):
        AuditPartitionsCfg(weeks_ahead=-1)
    with pytest.raises(ValidationError):
        AuditPartitionsCfg(weeks_ahead=53)
    with pytest.raises(ValidationError):
        AuditPartitionsCfg(check_interval_hours=0)
