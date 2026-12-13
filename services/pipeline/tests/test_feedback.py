"""POST /feedback and the usage boost (add-usage-feedback). Fake asyncpg pool."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opencg_pipeline import feedback_routes
from opencg_pipeline.stages import usage_boost
from opencg_pipeline.stages.hybrid_retrieval import Candidate
from opencg_shared import IdentityContext, metrics, openCGConfig

E1 = "11111111-1111-1111-1111-111111111111"
E2 = "22222222-2222-2222-2222-222222222222"
HIDDEN = "99999999-9999-9999-9999-999999999999"
WHEN = datetime(2026, 12, 1, tzinfo=UTC)


class _Tx:
    def __init__(self, conn: _Conn) -> None:
        self.conn = conn

    async def __aenter__(self) -> None:
        self.conn.tx_open = True

    async def __aexit__(self, exc_type: Any, *rest: object) -> None:
        self.conn.tx_open = False
        if exc_type is not None:
            self.conn.rolled_back = True


class _Conn:
    def __init__(self, audit_row: dict | None, scores: list | None = None, fail: bool = False):
        self.calls: list[tuple[str, str, tuple]] = []
        self.audit_row = audit_row
        self.scores = scores or []
        self.fail = fail
        self.tx_open = False
        self.rolled_back = False

    async def fetchrow(self, sql: str, *args: Any):
        self.calls.append(("fetchrow", sql, args))
        return self.audit_row

    async def fetch(self, sql: str, *args: Any):
        self.calls.append(("fetch", sql, args))
        if self.fail:
            raise RuntimeError("db down")
        if "usage_score" in sql:
            return self.scores
        return [{"entity_id": E1, "content_hash": "h1"}, {"entity_id": E2, "content_hash": "h2"}]

    async def execute(self, sql: str, *args: Any):
        self.calls.append(("execute", sql, args))
        assert self.tx_open
        if self.fail:
            raise RuntimeError("db down")

    def transaction(self) -> _Tx:
        return _Tx(self)


class _Pool:
    def __init__(self, conn: _Conn) -> None:
        self.conn = conn

    def acquire(self):
        conn = self.conn

        class _A:
            async def __aenter__(self_inner):
                return conn

            async def __aexit__(self_inner, *exc: object):
                return None

        return _A()


def _row(final=(E1, E2)):
    return {"id": 7, "created_at": WHEN, "final_entity_ids": list(final)}


def _client(conn: _Conn, principal: str = "alice", tenant: str = "default") -> TestClient:
    app = FastAPI()
    app.include_router(feedback_routes.router)
    app.state.cfg = openCGConfig()
    app.state.audit_pool = _Pool(conn)

    @app.middleware("http")
    async def _auth(request, call_next):
        request.state.auth = SimpleNamespace(
            auth_method="oidc",
            identity=IdentityContext(principal=principal, tenant=tenant, roles=["reader"]),
        )
        return await call_next(request)

    return TestClient(app, raise_server_exceptions=False)


def _body(**over: Any) -> dict:
    body = {
        "correlation_id": "c-1",
        "identity": {"principal": "ignored", "tenant": "ignored", "roles": []},
        "rating": "useful",
    }
    body.update(over)
    return body


def _fb(rating: str, outcome: str) -> float:
    return (
        metrics.REGISTRY.get_sample_value(
            "opencg_feedback_total", {"rating": rating, "outcome": outcome}
        )
        or 0.0
    )


def _inserts(conn: _Conn):
    return [c for c in conn.calls if c[0] == "execute"]


def test_own_retrieval_rates_every_returned_fragment():
    conn = _Conn(_row())
    res = _client(conn).post("/feedback", json=_body(notes=" good "))
    assert res.status_code == 200
    out = res.json()
    assert sorted(out["rated_entity_ids"]) == [E1, E2]
    rows = _inserts(conn)
    assert len(rows) == 2 and conn.rolled_back is False
    # (feedback_id, tenant, principal, correlation, audit_id, audit_created_at, entity, hash, rating, notes, channel)
    assert rows[0][2][1:6] == ("default", "alice", "c-1", 7, WHEN)
    assert rows[0][2][8:] == ("useful", "good", "mcp")
    assert {r[2][7] for r in rows} == {"h1", "h2"}
    # the lookup binds tenant AND principal from the token, not the body
    assert conn.calls[0][2][:3] == ("c-1", "default", "alice")


def test_subset_and_duplicates_collapse():
    conn = _Conn(_row())
    res = _client(conn).post("/feedback", json=_body(entity_ids=[E2, E2]))
    assert res.json()["rated_entity_ids"] == [E2]
    assert len(_inserts(conn)) == 1


def test_no_matching_audit_row_is_404_and_writes_nothing():
    """Another principal's, another tenant's, expired and unknown IDs all find no row."""
    conn = _Conn(None)
    res = _client(conn, principal="mallory", tenant="other").post("/feedback", json=_body())
    assert res.status_code == 404
    assert res.json()["detail"]["code"] == "retrieval_not_found"
    assert conn.calls[0][2][:3] == ("c-1", "other", "mallory")
    assert _inserts(conn) == []


def test_a_dropped_candidate_is_422_and_nothing_is_written():
    conn = _Conn(_row())
    res = _client(conn).post("/feedback", json=_body(entity_ids=[E1, HIDDEN]))
    assert res.status_code == 422
    assert res.json()["detail"]["code"] == "entity_not_in_retrieval"
    assert _inserts(conn) == []


def test_empty_retrieval_has_nothing_to_rate():
    conn = _Conn(_row(final=()))
    res = _client(conn).post("/feedback", json=_body())
    assert res.status_code == 422 and _inserts(conn) == []


def test_invalid_body_is_422_before_any_query():
    conn = _Conn(_row())
    c = _client(conn)
    assert c.post("/feedback", json=_body(rating="great")).status_code == 422
    assert c.post("/feedback", json=_body(notes="x" * 1001)).status_code == 422
    assert c.post("/feedback", json=_body(entity_ids=[])).status_code == 422
    assert conn.calls == []


def test_a_write_failure_is_a_500_with_the_transaction_rolled_back():
    conn = _Conn(_row(), fail=True)
    res = _client(conn).post("/feedback", json=_body())
    assert res.status_code == 500 and conn.rolled_back is True


def test_the_age_limit_comes_from_config():
    conn = _Conn(_row())
    _client(conn).post("/feedback", json=_body())
    assert conn.calls[0][2][3] == 168


def _cand(eid: str, score: float) -> Candidate:
    return Candidate(eid, score, "git", f"u/{eid}", None, "t", "public", [])


@pytest.mark.asyncio
async def test_boost_reorders_and_leaves_unscored_alone():
    conn = _Conn(None, scores=[{"entity_id": E2, "score": 1.0}, {"entity_id": E1, "score": 0.0}])
    pool = _Pool(conn)
    out = await usage_boost.run(
        pool=pool,
        tenant="default",
        candidates=[_cand(E1, 1.0), _cand(E2, 0.9), _cand("c3", 0.5)],
        weight=0.2,
    )
    assert [c.entity_id for c in out.candidates] == [E2, E1, "c3"]
    assert out.candidates[0].score == pytest.approx(0.9 * 1.2)
    assert out.candidates[1].score == pytest.approx(0.8)
    assert (out.boosted, out.unscored, out.error) == (2, 1, False)
    # only the entitled candidate ids are queried
    assert conn.calls[0][2] == ("default", [E1, E2, "c3"])


@pytest.mark.asyncio
async def test_boost_reorder_scenario_from_the_spec():
    # 0.925 (three not_useful) against about 1.021 (three useful scored 0.6875 on 0.85)
    conn = _Conn(
        None, scores=[{"entity_id": E1, "score": 0.3125}, {"entity_id": E2, "score": 0.6875}]
    )
    out = await usage_boost.run(
        pool=_Pool(conn), tenant="t", candidates=[_cand(E1, 1.0), _cand(E2, 0.95)], weight=0.2
    )
    assert out.candidates[0].entity_id == E2
    assert out.candidates[1].score == pytest.approx(0.925)


@pytest.mark.asyncio
async def test_boost_error_leaves_order_unchanged():
    conn = _Conn(None, fail=True)
    cands = [_cand(E1, 1.0), _cand(E2, 0.9)]
    out = await usage_boost.run(pool=_Pool(conn), tenant="t", candidates=cands, weight=0.2)
    assert out.candidates == cands and out.error is True


@pytest.mark.asyncio
async def test_boost_with_no_candidates_reads_nothing():
    conn = _Conn(None)
    out = await usage_boost.run(pool=_Pool(conn), tenant="t", candidates=[], weight=0.2)
    assert out.candidates == [] and conn.calls == []


def test_route_has_an_action_and_the_grant():
    import json
    from pathlib import Path

    from opencg_pipeline.security import ROUTE_ACTIONS, STATE_CHANGING

    assert ROUTE_ACTIONS[("POST", "/feedback")] == "feedback.submit"
    assert "feedback.submit" not in STATE_CHANGING
    data = json.loads(
        (Path(__file__).resolve().parents[3] / "infra/opa/data/opencg.json").read_text()
    )
    assert data["actions"]["feedback.submit"] == ["reader", "admin"]


def test_feedback_metric_outcomes():
    ok0, nf0, nr0, err0, inv0 = (
        _fb("useful", "ok"),
        _fb("useful", "not_found"),
        _fb("useful", "not_in_retrieval"),
        _fb("useful", "error"),
        _fb("useful", "invalid"),
    )
    _client(_Conn(_row())).post("/feedback", json=_body())
    _client(_Conn(None)).post("/feedback", json=_body())
    _client(_Conn(_row())).post("/feedback", json=_body(entity_ids=[E1, HIDDEN]))
    _client(_Conn(_row(), fail=True)).post("/feedback", json=_body())
    _client(_Conn(_row(final=()))).post("/feedback", json=_body())
    assert _fb("useful", "ok") - ok0 == 1
    assert _fb("useful", "not_found") - nf0 == 1
    assert _fb("useful", "not_in_retrieval") - nr0 == 1
    assert _fb("useful", "error") - err0 == 1
    assert _fb("useful", "invalid") - inv0 == 1
