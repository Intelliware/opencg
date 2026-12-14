"""The usage-score schedule (add-usage-feedback). Fake asyncpg pool recording SQL."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from opencg_ingestion.enrichment import usage_score as us
from opencg_shared.config import UsageScoreCfg

NOW = datetime(2026, 12, 13, tzinfo=UTC)
E1, E2, E3 = (f"{n}" * 8 + "-0000-0000-0000-000000000000" for n in "123")
CFG = UsageScoreCfg()  # window 90 days, min_raters 3


class _Tx:
    def __init__(self, conn: _Conn) -> None:
        self.conn = conn

    async def __aenter__(self) -> None:
        self.conn.log.append(("begin", "", ()))

    async def __aexit__(self, exc_type: Any, *rest: object) -> None:
        self.conn.log.append(("rollback" if exc_type else "commit", "", ()))


class _Conn:
    def __init__(self, tenants: list[str], ratings: dict[str, list[dict]], fail_insert=False):
        self.log: list[tuple[str, str, Any]] = []
        self.tenants, self.ratings, self.fail_insert = tenants, ratings, fail_insert

    async def fetch(self, sql: str, *args: Any):
        self.log.append(("fetch", sql, args))
        if sql == us.TENANTS_SQL:
            return [{"tenant": t} for t in self.tenants]
        return self.ratings.get(args[0], [])

    async def execute(self, sql: str, *args: Any):
        self.log.append(("execute", sql, args))

    async def executemany(self, sql: str, rows: list):
        self.log.append(("executemany", sql, rows))
        if self.fail_insert:
            raise RuntimeError("insert failed")

    def transaction(self) -> _Tx:
        return _Tx(self)


class _Pool:
    def __init__(self, conn: _Conn) -> None:
        self.conn = conn

    def acquire(self):
        conn = self.conn

        class _A:
            async def __aenter__(self_i):
                return conn

            async def __aexit__(self_i, *exc: object):
                return None

        return _A()


def _r(entity, principal, rating, *, age_days=1, hash="h", current="h", tomb=False, id=1):
    return {
        "entity_id": entity,
        "principal": principal,
        "rating": rating,
        "content_hash": hash,
        "current_hash": current,
        "tombstoned": tomb,
        "created_at": NOW - timedelta(days=age_days),
        "id": id,
    }


def test_three_useful_raters_score_0_6875():
    scores = us.compute([_r(E1, p, "useful") for p in "abc"], min_raters=3)
    assert scores == {E1: (pytest.approx(0.6875), 3)}


def test_three_not_useful_raters_score_0_3125():
    scores = us.compute([_r(E1, p, "not_useful") for p in "abc"], min_raters=3)
    assert scores[E1][0] == pytest.approx(0.3125)


def test_latest_rating_per_principal_counts_once():
    rows = [
        _r(E1, "a", "not_useful", age_days=5, id=1),
        _r(E1, "a", "useful", age_days=1, id=2),  # a changed their mind
        _r(E1, "a", "useful", age_days=2, id=3),
        _r(E1, "b", "useful"),
        _r(E1, "c", "partially_useful"),
    ]
    assert us.compute(rows, min_raters=3) == {E1: (pytest.approx((1 + 1 + 0.5 + 2.5) / 8), 3)}


def test_spam_from_one_principal_does_not_pass_the_floor():
    rows = [_r(E1, "a", "useful", id=i) for i in range(20)]
    assert us.compute(rows, min_raters=3) == {}


def test_two_raters_get_no_row():
    assert us.compute([_r(E1, "a", "useful"), _r(E1, "b", "useful")], min_raters=3) == {}


def test_a_rating_at_an_old_content_hash_is_ignored():
    rows = [_r(E1, p, "useful", hash="old", current="new") for p in "abc"]
    assert us.compute(rows, min_raters=3) == {}
    rows += [_r(E1, p, "useful", hash="new", current="new", id=9, age_days=0) for p in "abc"]
    assert us.compute(rows, min_raters=3)[E1][1] == 3


def test_tombstoned_entities_get_no_row():
    assert us.compute([_r(E1, p, "useful", tomb=True) for p in "abc"], min_raters=3) == {}


@pytest.mark.asyncio
async def test_job_replaces_the_tenants_rows_in_one_transaction():
    rows = [_r(E1, p, "useful") for p in "abc"] + [_r(E2, "a", "useful")]
    conn = _Conn(["t1"], {"t1": rows})
    written = await us.usage_score(_Pool(conn), score=CFG, now=NOW)
    assert written == 1
    kinds = [k for k, _, _ in conn.log]
    assert kinds == ["fetch", "begin", "fetch", "execute", "executemany", "commit"]
    window = conn.log[2][2]
    assert window == ("t1", NOW - timedelta(days=90))
    delete = conn.log[3]
    assert delete[1] == us.DELETE_SQL and delete[2] == ("t1",)
    assert conn.log[4][2] == [("t1", E1, pytest.approx(0.6875), 3, NOW)]


@pytest.mark.asyncio
async def test_a_tenant_whose_ratings_all_aged_out_loses_its_rows():
    # Its usage_score rows keep it in the tenant list; the window query returns nothing.
    conn = _Conn(["t1"], {"t1": []})
    assert await us.usage_score(_Pool(conn), score=CFG, now=NOW) == 0
    kinds = [k for k, _, _ in conn.log]
    assert kinds == ["fetch", "begin", "fetch", "execute", "commit"]  # delete, no insert


@pytest.mark.asyncio
async def test_error_rolls_back_and_raises():
    rows = [_r(E1, p, "useful") for p in "abc"]
    conn = _Conn(["t1"], {"t1": rows}, fail_insert=True)
    with pytest.raises(RuntimeError, match="insert failed"):
        await us.usage_score(_Pool(conn), score=CFG, now=NOW)
    assert conn.log[-1][0] == "rollback"


@pytest.mark.asyncio
async def test_every_tenant_is_processed_separately():
    conn = _Conn(["b", "a"], {"a": [], "b": []})
    await us.usage_score(_Pool(conn), score=CFG, now=NOW)
    deletes = [a[0] for k, s, a in conn.log if k == "execute"]
    assert deletes == ["a", "b"]
