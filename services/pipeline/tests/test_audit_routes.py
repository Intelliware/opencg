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
from opencg_shared.authz import PolicyUnavailable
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


# --- replay route (add-audit-replay) ----------------------------------------------------


class _ReplayAudit(_Audit):
    def __init__(
        self,
        replay_row: dict[str, Any] | None = None,
        texts: dict[str, str] | None = None,
        *,
        fail_replay_write: bool = False,
    ) -> None:
        super().__init__()
        self.replay_row = replay_row
        self.texts = texts or {}
        self.fail_replay_write = fail_replay_write
        self.replay_writes: list[dict[str, Any]] = []
        self.audit_log_writes: list[dict[str, Any]] = []

    async def write(self, row: dict[str, Any], *, context_fragments=None) -> int:
        self.audit_log_writes.append(row)
        return len(self.audit_log_writes)

    async def replay_inputs(self, audit_id: int, *, tenant: str):
        if self.replay_row is None:
            return None
        return self.replay_row, self.texts

    async def write_replay(self, row: dict[str, Any], *, on_conn=None) -> int:
        if self.fail_replay_write:
            raise RuntimeError("replay log insert failed")
        if on_conn is not None:
            conn = FakeAuditPool().acquire().conn
            conn.rows = self.tx_rows
            if self.fail_access_insert:

                async def failing(*_args: Any) -> None:
                    raise RuntimeError("access insert failed")

                conn.execute = failing  # type: ignore[method-assign]
            await on_conn(conn)
        self.replay_writes.append(row)
        return len(self.replay_writes)


class _RoleAuth:
    def __init__(self, principal: str, roles: tuple[str, ...], tenant: str = "default") -> None:
        self._identity = IdentityContext(principal=principal, roles=roles, tenant=tenant)

    async def authenticate(self, header: str | None) -> AuthenticatedIdentity:
        return AuthenticatedIdentity(identity=self._identity, auth_method="oidc", bearer=header)


def _replay_fixture_row(
    *,
    tenant: str = "default",
    principal: str = "bob",
    roles: list[str] | None = None,
):
    from opencg_pipeline.util import hash_context, sha256_text

    text = "alpha policy document"
    sha = sha256_text(text)
    score = 2.0 / 61
    row = {
        "id": 42,
        "created_at": datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
        "correlation_id": "c-42",
        "tenant": tenant,
        "principal": principal,
        "roles": ["reader"] if roles is None else roles,
        "tool": "retrieve_for_context",
        "query": "alpha policy",
        "intent_plan": {
            "mvp": "hybrid_only",
            "request": {"top_k": 5, "token_budget": 1000, "filters": {}},
        },
        "retriever_versions": {"pipeline": "0.1.0", "policy_revision": "rev-test"},
        "vector_collection": "opencg_git",
        "vector_snapshot_id": "rs1:1111",
        "candidate_ids": [ENTITY],
        "candidate_decisions": [
            {
                "entity_id": ENTITY,
                "decision": "include",
                "tokens": 4,
                "score": score,
                "text_sha256": sha,
            }
        ],
        "final_entity_ids": [ENTITY],
        "fragment_provenance": {
            ENTITY: {
                "title": "Original Alpha Doc",
                "source": "git",
                "source_uri": "git://repo/old-alpha.md",
                "classification": "internal",
            }
        },
        "final_context_hash": hash_context([{"entity_id": ENTITY, "score": score, "text": text}]),
        "outcome": "ok",
        "auth_method": "oidc",
    }
    return row, {sha: text}


def _replay_client(
    *,
    replay_row: dict[str, Any] | None = None,
    texts: dict[str, str] | None = None,
    opa: FakeOpa | None = None,
    auth=None,
    fail_replay_write: bool = False,
    classification: str = "internal",
):
    from opencg_pipeline.providers import EmbeddingResult
    from opencg_pipeline.storage.catalog import CatalogHit
    from opencg_pipeline.storage.vector import VectorHit, VectorSearchHits
    from opentelemetry import trace

    app = guarded_app(opa=opa or FakeOpa(), auth=auth)
    app.include_router(audit_routes.router)
    app.state.cfg = openCGConfig()
    app.state.tracer = trace.get_tracer("test-replay-routes")
    audit = _ReplayAudit(replay_row, texts, fail_replay_write=fail_replay_write)
    app.state.audit = audit

    class _Catalog:
        async def supersession_links(self, *, tenant: str, entity_ids: list[str]):
            return {}, {}

        async def live_entity_classifications(self, *, tenant: str, entity_ids: list[str]):
            return {ENTITY: classification} if ENTITY in entity_ids else {}

        async def entity_states(self, *, entity_ids: list[str]):
            from opencg_pipeline.storage.catalog import EntityState

            live = await self.live_entity_ids(tenant="default", entity_ids=entity_ids)
            return {e: EntityState("default", None, classification) for e in live}

        async def live_entity_ids(self, *, tenant: str, entity_ids: list[str]) -> set[str]:
            return {ENTITY} & set(entity_ids)

        async def live_entities_for_entitlement(self, *, tenant: str, entity_ids: list[str]):
            if ENTITY in entity_ids:
                return {
                    ENTITY: {
                        "entity_id": ENTITY,
                        "classification": classification,
                        "source": "git",
                        "source_uri": "git://repo/alpha.md",
                    }
                }
            return {}

        async def lexical_search(self, **_kwargs):
            return [
                CatalogHit(
                    entity_id=ENTITY,
                    score=0.9,
                    source="git",
                    source_uri="git://repo/alpha.md",
                    title="Alpha Doc",
                    text="alpha policy document",
                    classification=classification,
                )
            ]

    class _Vector:
        def __init__(self) -> None:
            self.called = False

        async def search(self, **_kwargs):
            self.called = True
            return VectorSearchHits(
                [
                    VectorHit(
                        entity_id=ENTITY,
                        score=0.9,
                        payload={
                            "source": "git",
                            "source_uri": "git://repo/alpha.md",
                            "title": "Alpha Doc",
                            "text": "alpha policy document",
                            "classification": classification,
                        },
                        collection="opencg_git",
                    )
                ],
                collections=["opencg_git"],
            )

    class _Embeddings:
        def __init__(self) -> None:
            self.called = False

        async def embed(self, _text: str):
            self.called = True
            return EmbeddingResult(
                vector=[0.1, 0.2],
                model="nomic-embed-text",
                provider="ollama",
                tokens_in=8,
                cost_usd=0.0,
            )

    app.state.catalog = _Catalog()
    app.state.vector = _Vector()
    app.state.embeddings = _Embeddings()
    return TestClient(app, raise_server_exceptions=False), audit


def test_replay_reconstruct_succeeds_and_records_replay_and_access_rows():
    row, texts = _replay_fixture_row()
    client, audit = _replay_client(replay_row=row, texts=texts)
    resp = client.post("/audit/42/replay")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["mode"] == "reconstruct"
    assert body["outcome"] == "verified"
    assert body["fragments"][0]["text"] == "alpha policy document"
    assert body["fragments"][0]["text_withheld"] is False
    assert body["fragments"][0]["title"] == "Original Alpha Doc"
    assert body["fragments"][0]["source_uri"] == "git://repo/old-alpha.md"
    # No model or Qdrant calls in reconstruct mode.
    assert client.app.state.vector.called is False
    assert client.app.state.embeddings.called is False
    # Replay log and access allow row written in the store's transaction.
    assert len(audit.replay_writes) == 1
    assert audit.replay_writes[0]["audit_id"] == 42
    assert audit.replay_writes[0]["mode"] == "reconstruct"
    assert audit.replay_writes[0]["outcome"] == "verified"
    assert audit.replay_writes[0]["correlation_id"] == audit.tx_rows[0][0]
    assert [(r[2], r[6], r[7], r[8]) for r in audit.tx_rows] == [
        ("local-dev", "audit.replay", "42", "allow")
    ]
    assert client.app.state.audit_pool.rows == []


@pytest.mark.parametrize("recorded_classification", [None, "confidential:legal"])
def test_replay_withholds_historical_fragment_without_recorded_access(recorded_classification):
    row, texts = _replay_fixture_row()
    if recorded_classification is None:
        row["fragment_provenance"] = None
    else:
        row["fragment_provenance"][ENTITY]["classification"] = recorded_classification
    opa = FakeOpa(deny_classifications={"confidential:legal"})
    client, _ = _replay_client(replay_row=row, texts=texts, opa=opa, classification="public")

    response = client.post("/audit/42/replay")

    assert response.status_code == 200
    result = response.json()
    assert result["outcome"] == "verified"
    assert result["fragments"] == [
        {
            "entity_id": ENTITY,
            "text_sha256": next(iter(texts)),
            "decision": "include",
            "text_withheld": True,
        }
    ]
    classifications = [call["candidates"][0]["classification"] for call in opa.entitle_calls]
    expected = (
        ["public"] if recorded_classification is None else ["public", recorded_classification]
    )
    assert classifications == expected


def test_replay_fails_closed_when_historical_policy_is_unavailable():
    class _UnavailableOnHistoricalCheck(FakeOpa):
        async def entitle(self, **kwargs):
            if self.entitle_calls:
                raise PolicyUnavailable("historical policy unavailable")
            return await super().entitle(**kwargs)

    row, texts = _replay_fixture_row()
    client, audit = _replay_client(replay_row=row, texts=texts, opa=_UnavailableOnHistoricalCheck())

    response = client.post("/audit/42/replay")

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "policy_unavailable"
    assert "fragments" not in response.json()
    assert audit.replay_writes == []
    assert audit.tx_rows == []


def test_replay_rerun_succeeds_and_writes_no_audit_log_row():
    row, texts = _replay_fixture_row()
    client, audit = _replay_client(
        replay_row=row,
        texts=texts,
        auth=_RoleAuth("alice", ("admin", "reader")),
    )
    resp = client.post("/audit/42/replay", json={"mode": "rerun"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["mode"] == "rerun"
    assert body["outcome"] == "same"
    assert audit.audit_log_writes == []
    assert audit.replay_writes[0]["actor"] == "alice"
    assert audit.replay_writes[0]["as_principal"] == "bob"
    assert audit.replay_writes[0]["as_roles"] == ["reader"]


def test_replay_reader_is_denied_and_audited():
    row, texts = _replay_fixture_row()
    client, audit = _replay_client(
        replay_row=row,
        texts=texts,
        opa=FakeOpa(deny_actions={"audit.replay"}),
    )
    resp = client.post("/audit/42/replay", json={"mode": "reconstruct"})
    assert resp.status_code == 403
    assert resp.json()["detail"]["code"] == "forbidden"
    assert audit.replay_writes == []
    assert client.app.state.audit_pool.actions() == [("local-dev", "audit.replay", "deny")]


def test_replay_rerun_refuses_role_escalation_and_audits_deny():
    row, texts = _replay_fixture_row(roles=["reader", "legal"])
    client, audit = _replay_client(
        replay_row=row,
        texts=texts,
        auth=_RoleAuth("alice", ("admin", "reader")),
    )
    resp = client.post("/audit/42/replay", json={"mode": "rerun"})
    assert resp.status_code == 403
    assert resp.json()["detail"] == {"code": "forbidden", "reason": "role_escalation"}
    # No retrieval ran, no replay log written, and audit.replay_as deny recorded (no allow row).
    assert client.app.state.vector.called is False
    assert client.app.state.embeddings.called is False
    assert audit.replay_writes == []
    assert audit.tx_rows == []
    assert client.app.state.audit_pool.actions() == [("alice", "audit.replay_as", "deny")]


def test_replay_rerun_refuses_cross_tenant_and_audits_deny():
    row, texts = _replay_fixture_row(tenant="default", roles=["reader"])
    client, audit = _replay_client(
        replay_row=row,
        texts=texts,
        auth=_RoleAuth("alice", ("admin", "reader"), tenant="acme"),
    )
    client.app.state.cfg = openCGConfig(tenancy={"tenants": ["default", "acme"]})
    resp = client.post("/audit/42/replay", json={"mode": "rerun"})
    assert resp.status_code == 403
    assert resp.json()["detail"] == {"code": "forbidden", "reason": "cross_tenant"}
    assert client.app.state.vector.called is False
    assert audit.replay_writes == []
    assert client.app.state.audit_pool.actions() == [("alice", "audit.replay_as", "deny")]


def test_replay_missing_or_foreign_row_is_404_and_drops_pending_allow_row():
    client, audit = _replay_client(replay_row=None)
    resp = client.post("/audit/42/replay", json={"mode": "reconstruct"})
    assert resp.status_code == 404
    assert audit.replay_writes == []
    assert audit.tx_rows == []
    assert client.app.state.audit_pool.rows == []


def test_replay_unknown_mode_is_422():
    row, texts = _replay_fixture_row()
    client, audit = _replay_client(replay_row=row, texts=texts)
    resp = client.post("/audit/42/replay", json={"mode": "rewind"})
    assert resp.status_code == 422
    assert audit.replay_writes == []


def test_replay_failed_log_write_is_500_with_no_fragments():
    row, texts = _replay_fixture_row()
    client, audit = _replay_client(replay_row=row, texts=texts, fail_replay_write=True)
    resp = client.post("/audit/42/replay", json={"mode": "reconstruct"})
    assert resp.status_code == 500
    assert "alpha policy document" not in resp.text
    assert audit.tx_rows == []
    assert client.app.state.audit_pool.rows == []
