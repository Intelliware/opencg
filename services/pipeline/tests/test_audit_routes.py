"""Audit search and legal hold through the production guard (add-audit-search)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from authfakes import FakeOpa, authenticator, guarded_app, install
from fastapi.testclient import TestClient
from opencg_pipeline import app as app_module
from opencg_pipeline import audit_routes
from opencg_pipeline.storage.audit import encode_cursor
from opencg_shared import IdentityContext, openCGConfig
from opencg_shared.auth import AuthenticatedIdentity
from opencg_shared.testing import FakeAuditPool

ENTITY = "11111111-1111-4111-8111-111111111111"


class _Audit:
    def __init__(self, rows: list[dict[str, Any]] | None = None, held: bool | None = False) -> None:
        self.rows = rows or []
        self.held = held  # None: no such row in the caller's tenant
        self.search_calls: list[dict[str, Any]] = []
        self.hold_calls: list[tuple[int, str]] = []
        self.tx_rows: list[tuple] = []  # access rows inserted inside the hold's transaction
        self.fail_access_insert = False

    async def search(self, **kwargs: Any):
        self.search_calls.append(kwargs)
        return [dict(r) for r in self.rows], "next-page"

    async def place_legal_hold(self, audit_id: int, *, tenant: str, on_conn=None):
        self.hold_calls.append((audit_id, tenant))
        if self.held is None:
            return None
        conn = FakeAuditPool().acquire().conn
        conn.rows = self.tx_rows
        if self.fail_access_insert:

            async def failing(*_args: Any) -> None:
                raise RuntimeError("access insert failed")

            conn.execute = failing  # type: ignore[method-assign]
        await on_conn(conn)
        return {"id": audit_id, "legal_hold": True, "changed": not self.held}


class _AcmeAuth:
    """An authenticator whose caller belongs to tenant `acme`, not the configured `default`."""

    def __init__(self) -> None:
        self.settings = authenticator().settings

    async def authenticate(self, header):
        return AuthenticatedIdentity(
            identity=IdentityContext(principal="ann", roles=("admin",), tenant="acme"),
            auth_method="oidc",
            bearer=header,
        )


def _client(*, rows=None, held: bool | None = False, opa: FakeOpa | None = None, auth=None):
    app = guarded_app(opa=opa or FakeOpa(), auth=auth)
    app.include_router(audit_routes.router)
    app.state.cfg = openCGConfig(
        tenancy={"tenants": ["default", "acme"]}
    )  # deployment tenant: default
    app.state.audit = _Audit(rows, held)
    return TestClient(app, raise_server_exceptions=False), app.state.audit


def _row(audit_id: int) -> dict[str, Any]:
    return {
        "id": audit_id,
        "created_at": datetime(2026, 12, 1, tzinfo=UTC).isoformat(),
        "correlation_id": f"c-{audit_id}",
        "query": "what is the fee schedule",
        "candidate_ids": [ENTITY],
        "final_entity_ids": [ENTITY],
        "legal_hold": True,
    }


# --- search -----------------------------------------------------------------------------


def test_filters_reach_the_store_with_the_callers_tenant():
    client, audit = _client(rows=[_row(7)], auth=_AcmeAuth())
    resp = client.get(
        "/audit/search",
        params={
            "correlation_id": "c-1",
            "principal": "alice",
            "tool": "retrieve_for_context",
            "entity_id": ENTITY.upper(),
            "since": "2026-12-01T00:00:00Z",
            "until": "2026-12-02T00:00:00+00:00",
            "limit": 10,
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"items": [_row(7)], "next_cursor": "next-page"}
    assert audit.search_calls == [
        {
            "tenant": "acme",
            "correlation_id": "c-1",
            "principal": "alice",
            "tool": "retrieve_for_context",
            "entity_id": ENTITY,
            "since": datetime(2026, 12, 1, tzinfo=UTC),
            "until": datetime(2026, 12, 2, tzinfo=UTC),
            "before": None,
            "limit": 10,
        }
    ]


def test_defaults_are_an_unfiltered_first_page_of_fifty():
    client, audit = _client()
    assert client.get("/audit/search").status_code == 200
    call = audit.search_calls[0]
    assert call["limit"] == 50 and call["before"] is None
    assert all(
        call[k] is None
        for k in ("correlation_id", "principal", "tool", "entity_id", "since", "until")
    )


def test_cursor_is_decoded_before_the_store():
    client, audit = _client()
    stamp = datetime(2026, 12, 1, 9, 30, 15, 123456, tzinfo=UTC)
    resp = client.get("/audit/search", params={"before": encode_cursor(stamp, 41)})
    assert resp.status_code == 200
    assert audit.search_calls[0]["before"] == (stamp, 41)


@pytest.mark.parametrize(
    "params",
    [
        {"entity_id": "abc"},
        {"since": "2026-12-01T00:00:00"},
        {"until": "2026-12-01T00:00:00"},
        {"since": "1700000000"},  # pydantic alone reads a Unix timestamp as UTC
        {"until": "1700000000"},
        {"since": "0001-01-01T00:00:00+05:00"},  # before year 1 in UTC
        {"until": "9999-12-31T23:59:59-05:00"},  # after year 9999 in UTC
        {"principal": "a\x00b"},  # Postgres text can't hold NUL
        {"correlation_id": "\x00"},
        {"tool": "x\x00"},
        {"since": "2026-12-02T00:00:00Z", "until": "2026-12-01T00:00:00Z"},
        {"since": "2026-12-01T00:00:00Z", "until": "2026-12-01T00:00:00Z"},
        {"principal": ""},
        {"correlation_id": ""},
        {"tool": ""},
        {"limit": 0},
        {"limit": 201},
        {"before": "not-a-cursor"},
        {"before": encode_cursor(datetime(2026, 12, 1, tzinfo=UTC), 2**63)},
    ],
)
def test_invalid_parameters_are_422_without_a_query(params):
    client, audit = _client()
    resp = client.get("/audit/search", params=params)
    assert resp.status_code == 422, resp.text
    assert audit.search_calls == []


def test_reader_is_denied_search_and_the_denial_is_audited():
    client, audit = _client(opa=FakeOpa(deny_actions={"audit.search"}))
    resp = client.get("/audit/search")
    assert resp.status_code == 403
    assert resp.json()["detail"]["code"] == "forbidden"
    assert audit.search_calls == []
    assert client.app.state.audit_pool.actions() == [("local-dev", "audit.search", "deny")]


def test_policy_unavailable_returns_no_rows():
    client, audit = _client(rows=[_row(7)], opa=FakeOpa(unavailable=True))
    resp = client.get("/audit/search")
    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "policy_unavailable"
    assert audit.search_calls == []
    assert "fee schedule" not in resp.text


def test_allowed_search_writes_no_access_row():
    client, _ = _client(rows=[_row(7)])
    assert client.get("/audit/search").status_code == 200
    assert client.app.state.audit_pool.rows == []


# --- legal hold -------------------------------------------------------------------------


def test_hold_writes_its_access_row_inside_the_stores_transaction():
    client, audit = _client(held=False)
    resp = client.post("/audit/42/legal-hold")
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"id": 42, "legal_hold": True, "changed": True}
    assert audit.hold_calls == [(42, "default")]
    # (principal, action, resource, decision), claimed by the store's transaction.
    assert [(r[2], r[6], r[7], r[8]) for r in audit.tx_rows] == [
        ("local-dev", "audit.legal_hold", "42", "allow")
    ]
    assert client.app.state.audit_pool.rows == []


def test_hold_uses_the_callers_tenant():
    client, audit = _client(auth=_AcmeAuth())
    assert client.post("/audit/42/legal-hold").status_code == 200
    assert audit.hold_calls == [(42, "acme")]


def test_holding_a_held_row_reports_no_change_and_is_still_recorded():
    client, audit = _client(held=True)
    resp = client.post("/audit/42/legal-hold")
    assert resp.status_code == 200
    assert resp.json()["changed"] is False
    assert len(audit.tx_rows) == 1


def test_hold_on_a_missing_or_foreign_row_is_404_with_no_allow_row():
    client, audit = _client(held=None)
    resp = client.post("/audit/42/legal-hold")
    assert resp.status_code == 404
    assert audit.tx_rows == []
    assert client.app.state.audit_pool.rows == []


def test_failed_access_row_insert_fails_the_hold():
    client, audit = _client(held=False)
    audit.fail_access_insert = True
    assert client.post("/audit/42/legal-hold").status_code == 500


def test_reader_is_denied_a_hold_and_the_denial_is_audited():
    client, audit = _client(opa=FakeOpa(deny_actions={"audit.legal_hold"}))
    resp = client.post("/audit/42/legal-hold")
    assert resp.status_code == 403
    assert audit.hold_calls == []
    assert client.app.state.audit_pool.actions() == [("local-dev", "audit.legal_hold", "deny")]


def test_a_denied_hold_records_a_nul_in_its_path_as_text_postgres_can_store():
    client, audit = _client(opa=FakeOpa(deny_actions={"audit.legal_hold"}))
    assert client.post("/audit/4%002/legal-hold").status_code == 403
    rows = client.app.state.audit_pool.rows
    assert [(r[6], r[7], r[8]) for r in rows] == [("audit.legal_hold", "4\\x002", "deny")]


# Non-canonical spellings would reach OPA and the access audit row as written.
@pytest.mark.parametrize(
    "audit_id", ["0", "-1", str(2**63), "abc", "007", "+7", "1_0", "%207", "7.0"]
)
def test_hold_rejects_ids_outside_bigserial(audit_id):
    client, audit = _client()
    assert client.post(f"/audit/{audit_id}/legal-hold").status_code == 422
    assert audit.hold_calls == []
    assert client.app.state.audit_pool.rows == []


# --- production app ---------------------------------------------------------------------


def test_search_is_not_captured_by_the_audit_id_route():
    app = app_module.app
    app.state.cfg = openCGConfig(
        tenancy={"tenants": ["default", "acme"]}
    )  # deployment tenant: default
    app.state.audit = _Audit([])
    install(app, opa=FakeOpa())
    resp = TestClient(app, raise_server_exceptions=False).get("/audit/search")
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"items": [], "next_cursor": "next-page"}
    assert app.state.opa.decide_calls[-1]["action"] == "audit.search"
