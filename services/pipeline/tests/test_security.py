"""Pipeline authentication, authorization and entitlement (add-identity-and-opa, task 4.9)."""

from __future__ import annotations

import json
from typing import Any, ClassVar

import httpx
import pytest
from authfakes import FakeOpa, authenticator, guarded_app, install
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from graphfakes import FakeGraphStore
from opencg_pipeline import app as app_module
from opencg_pipeline import security
from opencg_pipeline.graph import routes as graph_routes
from opencg_pipeline.providers import EmbeddingResult
from opencg_pipeline.storage.catalog import CatalogHit, EntityState
from opencg_shared import openCGConfig
from opencg_shared.auth import hash_api_key
from opentelemetry.sdk.trace import TracerProvider

TRACER = TracerProvider().get_tracer("test")


# --- route coverage ---------------------------------------------------------------------


def _all_routes(routes, prefix: str = ""):
    """Every APIRoute, including those inside included routers (FastAPI 0.16x nests them)."""
    for route in routes:
        if isinstance(route, APIRoute):
            yield prefix + route.path, route
        elif hasattr(route, "original_router"):
            inner_prefix = prefix + getattr(route.include_context, "prefix", "")
            yield from _all_routes(route.original_router.routes, inner_prefix)


def _live_pairs() -> set[tuple[str, str]]:
    return {(m, p) for p, r in _all_routes(app_module.app.routes) for m in r.methods}


def test_every_route_has_an_action():
    missing = sorted(
        f"{m} {p}"
        for m, p in _live_pairs()
        if p not in security.OPEN_PATHS and (m, p) not in security.ROUTE_ACTIONS
    )
    assert missing == [], f"routes without an action in security.ROUTE_ACTIONS: {missing}"


def test_route_walk_sees_included_routers():
    assert ("POST", "/graph/edges/{edge_id}/promote") in _live_pairs()
    assert ("DELETE", "/entities/{entity_id}") in _live_pairs()


def test_action_table_has_no_stale_entries():
    assert set(security.ROUTE_ACTIONS) - _live_pairs() == set()


# --- retrieval ---------------------------------------------------------------------------


def _hit(eid: str, classification: str, chars: int = 400, score: float = 1.0) -> CatalogHit:
    return CatalogHit(
        entity_id=eid,
        source="git",
        source_uri=f"git://{eid}",
        title=eid,
        text="x" * chars,
        score=score,
        classification=classification,
    )


class _Catalog:
    def __init__(self, hits: list[CatalogHit]) -> None:
        self.hits = hits

    async def lexical_search(self, *, tenant: str, query: str, limit: int, **_kwargs):
        return self.hits

    async def entity_states(self, *, entity_ids: list[str]) -> dict[str, EntityState]:
        by_id = {h.entity_id: h.classification for h in self.hits}
        return {eid: EntityState("default", None, by_id.get(eid, "internal")) for eid in entity_ids}

    async def supersession_links(self, *, tenant: str, entity_ids: list[str]):
        return {}, {}


class _Vector:
    async def search(self, **_kwargs):
        return []


class _Embeddings:
    async def embed(self, text: str) -> EmbeddingResult:
        return EmbeddingResult(vector=[0.1], tokens_in=3, model="m", provider="ollama")


class _Audit:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []
        self.context_fragments: list[Any] = []

    async def write(self, row: dict[str, Any], *, context_fragments=None) -> int:
        self.rows.append(row)
        self.context_fragments.append(context_fragments)
        return len(self.rows)


def _retrieval_client(*, hits, opa: FakeOpa, auth=None) -> tuple[TestClient, _Audit]:
    app = app_module.app
    audit = _Audit()
    app.state.cfg = openCGConfig()
    app.state.tracer = TRACER
    app.state.catalog = _Catalog(hits)
    app.state.vector = _Vector()
    app.state.embeddings = _Embeddings()
    app.state.audit = audit
    install(app, opa=opa, auth=auth)
    return TestClient(app, raise_server_exceptions=False), audit


def _body(principal="alice", roles=("admin", "legal"), budget=4000) -> dict[str, Any]:
    return {
        "correlation_id": "c-sec",
        "identity": {"principal": principal, "roles": list(roles), "tenant": "default"},
        "tool": "retrieve_for_context",
        "query": "q",
        "token_budget": budget,
    }


@pytest.fixture
def bob_key(tmp_path):
    raw = "ock_bob-key"
    f = tmp_path / "keys.json"
    f.write_text(
        json.dumps(
            [
                {
                    "name": "bob",
                    "key_sha256": hash_api_key(raw),
                    "principal": "bob",
                    "roles": ["reader"],
                }
            ]
        )
    )
    auth = authenticator(
        OPENCG__AUTH__MODE="oidc",
        OPENCG__AUTH__OIDC__ISSUER="http://idp/realms/opencg",
        OPENCG__AUTH__API_KEYS_FILE=str(f),
    )
    return auth, {"Authorization": f"Bearer {raw}"}


def test_token_identity_beats_body_identity(bob_key):
    auth, headers = bob_key
    opa = FakeOpa()
    client, audit = _retrieval_client(hits=[_hit("e1", "internal")], opa=opa, auth=auth)
    resp = client.post("/retrieve", json=_body(principal="alice", roles=["admin"]), headers=headers)
    assert resp.status_code == 200
    assert opa.entitle_calls[0]["principal"] == "bob"
    row = audit.rows[-1]
    assert row["principal"] == "bob"
    assert row["roles"] == ["reader"]
    assert row["auth_method"] == "api_key"


def test_missing_token_in_oidc_mode_is_401_without_audit():
    auth = authenticator(
        OPENCG__AUTH__MODE="oidc", OPENCG__AUTH__OIDC__ISSUER="http://idp/realms/opencg"
    )
    client, audit = _retrieval_client(hits=[], opa=FakeOpa(), auth=auth)
    resp = client.post("/retrieve", json=_body())
    assert resp.status_code == 401
    assert resp.json()["detail"]["code"] == "token_missing"
    assert audit.rows == []
    assert client.get("/healthz").status_code == 200


def test_none_mode_uses_body_identity_and_audits_none():
    client, audit = _retrieval_client(hits=[_hit("e1", "internal")], opa=FakeOpa())
    assert client.post("/retrieve", json=_body(principal="carol")).status_code == 200
    assert audit.rows[-1]["principal"] == "carol"
    assert audit.rows[-1]["auth_method"] == "none"


def test_denied_candidates_do_not_use_budget_and_one_policy_call():
    hits = [
        _hit("secret", "confidential:legal", chars=4000, score=3.0),  # ~1000 tokens, denied
        _hit("a", "internal", chars=2000, score=2.0),  # ~500
        _hit("b", "internal", chars=2000, score=1.0),  # ~500
    ]
    opa = FakeOpa(deny_classifications={"confidential:legal"})
    client, audit = _retrieval_client(hits=hits, opa=opa)
    resp = client.post("/retrieve", json=_body(budget=1000))
    assert resp.status_code == 200
    assert {f["entity_id"] for f in resp.json()["fragments"]} == {"a", "b"}
    assert len(opa.entitle_calls) == 1
    decisions = {d["entity_id"]: d for d in audit.rows[-1]["candidate_decisions"]}
    assert decisions["secret"]["decision"] == "deny"
    assert decisions["secret"]["policy_revision"] == "rev-test"
    assert decisions["secret"]["policy_package"] == "opencg.entitlement"
    assert decisions["a"]["decision"] == "include"


def _body_k(top_k: int, **kwargs: Any) -> dict[str, Any]:
    return {**_body(**kwargs), "top_k": top_k}


def test_denied_candidates_are_backfilled_with_one_policy_call():
    # top_k = 2; the two best candidates are denied, three allowed ones follow.
    hits = [
        _hit("s1", "confidential:legal", score=5.0),
        _hit("s2", "confidential:legal", score=4.0),
        _hit("a", "internal", score=3.0),
        _hit("b", "internal", score=2.0),
        _hit("c", "internal", score=1.0),
    ]
    opa = FakeOpa(deny_classifications={"confidential:legal"})
    client, audit = _retrieval_client(hits=hits, opa=opa)
    resp = client.post("/retrieve", json=_body_k(2))
    assert resp.status_code == 200
    assert [f["entity_id"] for f in resp.json()["fragments"]] == ["a", "b"]
    assert len(opa.entitle_calls) == 1
    decisions = {d["entity_id"]: d for d in audit.rows[-1]["candidate_decisions"]}
    assert decisions["s1"]["decision"] == "deny"
    assert decisions["c"]["decision"] == "drop"
    assert decisions["c"]["reason"] == "beyond_top_k"
    assert isinstance(decisions["c"]["score"], float)
    assert audit.rows[-1]["candidate_ids"] == ["s1", "s2", "a", "b", "c"]


def test_backfill_off_keeps_the_old_cut():
    hits = [
        _hit("s1", "confidential:legal", score=5.0),
        _hit("s2", "confidential:legal", score=4.0),
        _hit("a", "internal", score=3.0),
    ]
    client, audit = _retrieval_client(
        hits=hits, opa=FakeOpa(deny_classifications={"confidential:legal"})
    )
    client.app.state.cfg.retrieval.basics.entitle_backfill = False
    resp = client.post("/retrieve", json=_body_k(2))
    # The lexical fake ignores the limit, so the fused cut to top_k = 2 is what drops "a".
    assert resp.json()["fragments"] == []
    assert audit.rows[-1]["candidate_ids"] == ["s1", "s2"]


@pytest.mark.parametrize("filters", [{"owner": "x"}, {"source": 3}])
def test_bad_filters_are_rejected_before_retrieval(filters):
    opa = FakeOpa()
    client, audit = _retrieval_client(hits=[_hit("a", "internal")], opa=opa)
    resp = client.post("/retrieve", json={**_body(), "filters": filters})
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "invalid_arguments"
    assert audit.rows == []
    assert opa.entitle_calls == []


def test_budget_drop_and_deny_are_distinguishable():
    hits = [
        _hit("d", "confidential:legal", score=3.0),
        _hit("i", "internal", chars=2000, score=2.0),
        _hit("x", "internal", chars=4000, score=1.0),
    ]
    client, audit = _retrieval_client(
        hits=hits, opa=FakeOpa(deny_classifications={"confidential:legal"})
    )
    client.post("/retrieve", json=_body(budget=600))
    kinds = {d["entity_id"]: d["decision"] for d in audit.rows[-1]["candidate_decisions"]}
    assert kinds == {"d": "deny", "i": "include", "x": "drop"}


@pytest.mark.parametrize("where", ["guard", "entitle"])
def test_policy_unavailable_fails_closed_with_error_audit_row(where):
    opa = FakeOpa(unavailable=where == "guard", entitle_unavailable=where == "entitle")
    client, audit = _retrieval_client(hits=[_hit("e1", "internal")], opa=opa)
    resp = client.post("/retrieve", json=_body())
    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "policy_unavailable"
    assert "fragments" not in resp.json()
    assert audit.rows[-1]["outcome"] == "error"
    assert audit.rows[-1]["error_code"] == "policy_unavailable"


def test_reader_forbidden_from_retrieve_is_audited():
    opa = FakeOpa(deny_actions={"retrieve"})
    client, audit = _retrieval_client(hits=[], opa=opa)
    resp = client.post("/retrieve", json=_body())
    assert resp.status_code == 403
    assert resp.json()["detail"]["code"] == "forbidden"
    assert audit.rows == []
    assert client.app.state.audit_pool.actions() == [("local-dev", "retrieve", "deny")]


# --- graph writes and access audit --------------------------------------------------------


class _Graph(FakeGraphStore):
    """Two public concepts joined by edge e1; records each transition's arguments."""

    def __init__(self) -> None:
        super().__init__()
        self.add_entity("doc")
        for concept_id in ("c1", "c2"):
            self.add_concept(concept_id, concept_id.upper())
            self.add_source(concept_id, "doc")
        self.add_edge("e1", "c1", "c2", evidence=[("doc", 0.9)])
        self.transitions: list[dict[str, Any]] = []

    async def transition_edge(self, **kwargs):
        self.transitions.append(kwargs)
        return await super().transition_edge(**kwargs)


def _graph_client(opa: FakeOpa) -> tuple[TestClient, _Graph]:
    app = guarded_app(opa=opa)
    app.include_router(graph_routes.router)
    app.state.cfg = openCGConfig()
    graph = _Graph()
    app.state.graph = graph
    return TestClient(app), graph


def test_reader_cannot_promote_edge():
    client, graph = _graph_client(FakeOpa(deny_actions={"graph.write"}))
    resp = client.post("/graph/edges/e1/promote", json={})
    assert resp.status_code == 403
    assert resp.json()["detail"] == {"code": "forbidden", "reason": "forbidden"}
    assert graph.transitions == []  # no change, so no graph_audit_log row
    assert client.app.state.audit_pool.actions() == [("local-dev", "graph.write", "deny")]


def test_allowed_write_records_the_real_actor():
    client, graph = _graph_client(FakeOpa())
    resp = client.post("/graph/edges/e1/promote", json={})
    assert resp.status_code == 200, resp.text
    assert graph.transitions[0]["actor"] == "local-dev"
    # The fake graph store does not claim the pending row, so the guard writes it.
    assert client.app.state.audit_pool.actions() == [("local-dev", "graph.write", "allow")]


def test_reads_are_not_access_audited():
    client, _ = _graph_client(FakeOpa())
    assert client.get("/graph/edges").status_code == 200
    assert client.app.state.audit_pool.rows == []


@pytest.mark.asyncio
async def test_pending_row_is_written_in_the_callers_transaction():
    rows: list = []

    class Conn:
        async def execute(self, sql, *args):
            rows.append((sql, args))

    token = security._pending.set(
        {
            **dict.fromkeys(
                [
                    "correlation_id",
                    "service",
                    "principal",
                    "roles",
                    "tenant",
                    "auth_method",
                    "action",
                    "resource",
                    "decision",
                    "reason",
                    "policy_package",
                    "policy_revision",
                ],
                "x",
            )
        }
    )
    try:
        await security.insert_pending_access_row(Conn())
        assert security.take_pending_access_row() is None  # claimed exactly once
    finally:
        security._pending.reset(token)
    assert "access_audit_log" in rows[0][0]


# --- vector search and ingestion proxy ------------------------------------------------------


def test_vector_search_drops_unentitled_hits():
    """Qdrant filters on the entitled set; the catalogue catches a stale payload."""
    from authfakes import guarded_app as _g  # noqa: F401
    from opencg_pipeline import admin_routes
    from opencg_pipeline.storage.vector import VectorHit

    seen: dict = {}

    class Vector:
        async def search_all(self, *, vector, limit, tenant, filters=None, classifications=None):
            seen["classifications"] = classifications
            points = [
                VectorHit(
                    entity_id="ok",
                    score=0.9,
                    collection="c",
                    payload={"classification": "internal", "source": "git"},
                ),
                # Stale: the payload says internal, the catalogue says legal.
                VectorHit(
                    entity_id="legal",
                    score=0.8,
                    collection="c",
                    payload={"classification": "internal", "source": "git"},
                ),
                VectorHit(
                    entity_id="filtered",
                    score=0.7,
                    collection="c",
                    payload={"classification": "confidential:legal", "source": "git"},
                ),
            ]
            return [p for p in points if p.payload["classification"] in classifications]

    class Tracer:
        attributes: ClassVar[dict] = {}

        def start_as_current_span(self, name, **_kw):
            outer = self

            class S:
                def __enter__(self):
                    return self

                def __exit__(self, *e):
                    return None

                def set_attribute(self, k, v):
                    outer.attributes[k] = v

            return S()

    app = guarded_app(opa=FakeOpa(deny_classifications={"confidential:legal"}))
    app.include_router(admin_routes.router)
    app.state.cfg = openCGConfig()
    app.state.tracer = Tracer()
    app.state.vector = Vector()
    app.state.embeddings = _Embeddings()
    app.state.catalog = _Catalog(
        [
            _hit("ok", "internal"),
            _hit("legal", "confidential:legal"),
            _hit("filtered", "confidential:legal"),
        ]
    )
    resp = TestClient(app).post("/search/vector", json={"query": "q", "top_k": 5})
    assert resp.status_code == 200, resp.text
    assert [h["entity_id"] for h in resp.json()["hits"]] == ["ok"]
    assert "confidential:legal" not in seen["classifications"]
    assert Tracer.attributes["entitlement_filtered"] == 1


def test_ingestion_proxy_forwards_the_callers_token(bob_key):
    from opencg_pipeline import admin_routes

    auth, headers = bob_key
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(request.headers)
        return httpx.Response(403, json={"detail": {"code": "forbidden"}})

    app = guarded_app(auth=auth)
    app.include_router(admin_routes.router)
    app.state.cfg = openCGConfig()
    app.state.ingestion_client = httpx.AsyncClient(
        base_url="http://ingestion", transport=httpx.MockTransport(handler)
    )
    resp = TestClient(app).get("/ingestion/connectors", headers=headers)
    assert seen["authorization"] == headers["Authorization"]
    assert resp.status_code == 403  # upstream 403 passes through


# --- review fixes (PR #6) ----------------------------------------------------------------


class _TenantAuth:
    """An authenticator whose caller belongs to tenant `acme`."""

    def __init__(self) -> None:
        self.settings = authenticator().settings

    async def authenticate(self, header):
        from opencg_shared import IdentityContext
        from opencg_shared.auth import AuthenticatedIdentity

        return AuthenticatedIdentity(
            identity=IdentityContext(principal="ann", roles=("admin",), tenant="acme"),
            auth_method="oidc",
            bearer=header,
        )


class _AuditReads:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []

    async def list_recent(self, tenant: str, limit: int = 50):
        self.calls.append(("list_recent", tenant))
        return []

    async def get(self, audit_id: int, *, tenant: str):
        self.calls.append(("get", tenant))
        return None  # another tenant's row is simply not found


def test_audit_routes_are_scoped_to_the_callers_tenant():
    app = app_module.app
    app.state.cfg = openCGConfig(
        tenancy={"tenants": ["default", "acme"]}
    )  # deployment tenant: default
    reads = _AuditReads()
    app.state.audit = reads
    install(app, auth=_TenantAuth())
    client = TestClient(app, raise_server_exceptions=False)
    assert client.get("/audit/recent").status_code == 200
    assert client.get("/audit/7").status_code == 404
    assert reads.calls == [("list_recent", "acme"), ("get", "acme")]


def test_failed_fallback_access_audit_write_is_a_500_not_a_200():
    class _FailingPool:
        def acquire(self):
            raise RuntimeError("postgres down")

    app = guarded_app()

    @app.post("/graph/vocab")
    async def add_vocab() -> dict:  # state-changing, writes no audit row itself
        return {"ok": True}

    app.state.audit_pool = _FailingPool()
    resp = TestClient(app, raise_server_exceptions=False).post("/graph/vocab")
    assert resp.status_code == 500


@pytest.mark.asyncio
async def test_entitle_missing_decision_fails_closed():
    from opencg_pipeline.stages import entitle
    from opencg_shared.authz import Decision, EntitlementResult, PolicyUnavailable

    class _PartialOpa:
        async def entitle(self, **_kwargs):
            return EntitlementResult(
                decisions={"e1": Decision(allow=True, reason="")}, package="p", revision="r"
            )

    with pytest.raises(PolicyUnavailable):
        await entitle.run(
            opa=_PartialOpa(),
            identity=None,
            auth_method="oidc",
            tool="retrieve_for_context",
            correlation_id="c",
            candidates=[_hit("e1", "internal"), _hit("e2", "internal")],
        )


def test_production_app_runs_the_guard_before_the_response():
    (dep,) = app_module.app.router.dependencies
    assert dep.dependency is security.guard
    assert dep.scope == "function"


@pytest.mark.asyncio
async def test_entitle_skips_opa_when_there_are_no_candidates():
    from opencg_pipeline.stages import entitle

    opa = FakeOpa(entitle_unavailable=True)
    out = await entitle.run(
        opa=opa,
        identity=None,
        auth_method="oidc",
        tool="retrieve_for_context",
        correlation_id="c",
        candidates=[],
    )
    assert out.allowed == [] and out.denied == []
    assert opa.entitle_calls == []


# --- tenant list (add-multi-tenancy-foundations, design D2 and D5) ----------------------------------


def _tenant_app(*, deployment: str, tenants: list[str]):
    """The guard on two routes; the `none`-mode caller's tenant is always `default`."""
    from fastapi import Depends, FastAPI

    actions = {("GET", "/read"): "graph.read", ("POST", "/vocab"): "vocab.write"}
    app = FastAPI(
        dependencies=[Depends(security.make_guard("pipeline", actions), scope="function")]
    )
    install(app)
    app.state.cfg = openCGConfig.model_validate(
        {"tenant": deployment, "tenancy": {"tenants": tenants}}
    )

    @app.get("/read")
    async def _read():
        return {"ok": True}

    @app.post("/vocab")
    async def _vocab():
        return {"ok": True}

    return app


def test_unlisted_identity_tenant_is_refused_before_opa_with_a_deny_row():
    app = _tenant_app(deployment="acme", tenants=["acme"])
    resp = TestClient(app).get("/read")
    assert resp.status_code == 403
    assert resp.json()["detail"] == {"code": "tenant_unknown"}
    assert app.state.opa.decide_calls == []
    assert app.state.audit_pool.actions() == [("local-dev", "authenticate", "deny")]


def test_listed_identity_tenant_passes():
    app = _tenant_app(deployment="default", tenants=["default", "acme"])
    assert TestClient(app).get("/read").status_code == 200
    assert app.state.audit_pool.rows == []


def _retrieve_unlisted(tenant: str):
    client, audit = _retrieval_client(hits=[_hit("e1", "internal")], opa=FakeOpa())
    app = client.app
    app.state.cfg = openCGConfig.model_validate(
        {"tenant": "default", "tenancy": {"tenants": ["default"]}}
    )
    calls: list[str] = []

    async def _spy(*_a, **_k):
        calls.append("store")
        return []

    app.state.catalog.lexical_search = _spy
    app.state.vector.search = _spy
    body = _body()
    body["identity"]["tenant"] = tenant
    return client, audit, calls, client.post("/retrieve", json=body)


def test_retrieve_in_none_mode_refuses_an_unlisted_body_tenant():
    client, audit, calls, resp = _retrieve_unlisted("globex")
    assert resp.status_code == 403
    assert resp.json()["detail"] == {"code": "tenant_unknown"}
    assert calls == [] and audit.rows == []
    pool = client.app.state.audit_pool
    assert pool.actions() == [("alice", "authenticate", "deny")]


def test_unlisted_tenant_is_truncated_to_64_chars_in_the_deny_row():
    client, _audit, calls, resp = _retrieve_unlisted("t" * 200)
    assert resp.status_code == 403 and calls == []
    row = client.app.state.audit_pool.rows[0]
    assert "t" * 64 in row
    assert not any(isinstance(v, str) and "t" * 65 in v for v in row)


def test_vocab_write_outside_the_deployment_tenant_is_refused_before_opa():
    app = _tenant_app(deployment="acme", tenants=["default", "acme"])
    resp = TestClient(app).post("/vocab")
    assert resp.status_code == 403
    assert resp.json()["detail"] == {"code": "vocab_deployment_only"}
    assert app.state.opa.decide_calls == []
    assert app.state.audit_pool.actions() == [("local-dev", "vocab.write", "deny")]
    # Reads of the shared vocabulary stay open to every listed tenant.
    assert TestClient(app).get("/read").status_code == 200


def test_vocab_write_in_the_deployment_tenant_reaches_opa():
    app = _tenant_app(deployment="default", tenants=["default", "acme"])
    assert TestClient(app).post("/vocab").status_code == 200
    assert [c["action"] for c in app.state.opa.decide_calls] == ["vocab.write"]


def test_tenant_of_prefers_the_token_and_takes_the_body_only_in_none_mode():
    from types import SimpleNamespace

    from opencg_shared import IdentityContext
    from opencg_shared.auth import AuthenticatedIdentity

    body = IdentityContext(principal="p", roles=("reader",), tenant="acme")
    token = IdentityContext(principal="t", roles=("reader",), tenant="default")

    def req(method: str):
        auth = AuthenticatedIdentity(identity=token, auth_method=method, bearer=None)
        return SimpleNamespace(state=SimpleNamespace(auth=auth))

    assert security.tenant_of(req("oidc"), body) == "default"
    assert security.tenant_of(req("none"), body) == "acme"
    assert security.tenant_of(req("none")) == "default"


# --- policy_unavailable counter -----------------------------------------------------------


def _policy_unavail_count(service: str, action: str) -> float:
    from opencg_shared.metrics import REGISTRY

    return (
        REGISTRY.get_sample_value(
            "opencg_policy_unavailable_total", {"service": service, "action": action}
        )
        or 0.0
    )


@pytest.mark.parametrize("where", ["guard", "entitle"])
def test_policy_unavailable_counter_increments_on_retrieve_branches(where):
    opa = FakeOpa(unavailable=where == "guard", entitle_unavailable=where == "entitle")
    client, _audit = _retrieval_client(hits=[_hit("e1", "internal")], opa=opa)
    before = _policy_unavail_count("pipeline", "retrieve")

    resp = client.post("/retrieve", json=_body())

    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "policy_unavailable"
    assert _policy_unavail_count("pipeline", "retrieve") == before + 1.0


def test_policy_unavailable_counter_unchanged_on_allowed_retrieve():
    client, _audit = _retrieval_client(hits=[_hit("e1", "internal")], opa=FakeOpa())
    before = _policy_unavail_count("pipeline", "retrieve")

    resp = client.post("/retrieve", json=_body())

    assert resp.status_code == 200
    assert _policy_unavail_count("pipeline", "retrieve") == before


def test_policy_unavailable_counter_increments_on_guard_admin_route():
    from authfakes import guarded_app

    app = guarded_app(opa=FakeOpa(unavailable=True))

    @app.get("/audit/recent")
    async def recent() -> dict:
        return {"items": []}

    before = _policy_unavail_count("pipeline", "audit.read")
    resp = TestClient(app).get("/audit/recent")

    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "policy_unavailable"
    assert _policy_unavail_count("pipeline", "audit.read") == before + 1.0


def test_policy_unavailable_counter_uses_route_action_on_entities_and_vector_search():
    from authfakes import guarded_app
    from opencg_pipeline import admin_routes
    from opencg_pipeline.storage.vector import VectorHit

    class _Catalog:
        async def list_entities(self, **_kwargs):
            return (
                [
                    {
                        "entity_id": "11111111-1111-4111-8111-111111111111",
                        "tenant": "default",
                        "source": "git",
                        "source_uri": "git://r/a.md",
                        "title": "A",
                        "classification": "internal",
                        "kind": "document",
                        "freshness_state": "fresh",
                        "updated_at": "2026-06-01T00:00:00Z",
                    }
                ],
                1,
            )

        async def live_entity_ids(self, *, tenant, entity_ids):
            return set(entity_ids)

        async def get_entity_with_lineage(self, **_kwargs):
            return {
                "entity_id": "11111111-1111-4111-8111-111111111111",
                "tenant": "default",
                "source": "git",
                "source_uri": "git://r/a.md",
                "title": "A",
                "body": "hello",
                "classification": "internal",
                "kind": "document",
                "freshness_state": "fresh",
                "updated_at": "2026-06-01T00:00:00Z",
            }

    class _Vector:
        async def search_all(self, *, vector, limit, filters=None):
            return [
                VectorHit(
                    entity_id="e1",
                    score=0.9,
                    collection="c",
                    payload={"classification": "internal", "source": "git"},
                )
            ]

    class _Embed:
        async def embed(self, _text):
            from types import SimpleNamespace

            return SimpleNamespace(vector=[0.1, 0.2])

    class _Tracer:
        def start_as_current_span(self, _name, **_kw):
            class _S:
                def __enter__(self):
                    return self

                def __exit__(self, *e):
                    return None

                def set_attribute(self, _k, _v):
                    return None

            return _S()

    from opencg_shared import openCGConfig

    app = guarded_app(opa=FakeOpa(entitle_unavailable=True))
    app.include_router(admin_routes.router)
    app.state.cfg = openCGConfig()
    app.state.catalog = _Catalog()
    app.state.vector = _Vector()
    app.state.embeddings = _Embed()
    app.state.tracer = _Tracer()
    client = TestClient(app)

    ent_before = _policy_unavail_count("pipeline", "entity.read")
    ent_list_before = _policy_unavail_count("pipeline", "entity.list")
    ent_get_before = _policy_unavail_count("pipeline", "entity.get")
    vec_before = _policy_unavail_count("pipeline", "search.vector")

    r_list = client.get("/entities")
    r_get = client.get("/entities/11111111-1111-4111-8111-111111111111")
    r_vec = client.post("/search/vector", json={"query": "hello", "top_k": 5})

    assert r_list.status_code == 503 and r_list.json()["detail"]["code"] == "policy_unavailable"
    assert r_get.status_code == 503 and r_get.json()["detail"]["code"] == "policy_unavailable"
    assert r_vec.status_code == 503 and r_vec.json()["detail"]["code"] == "policy_unavailable"

    assert _policy_unavail_count("pipeline", "entity.read") == ent_before + 2.0
    assert _policy_unavail_count("pipeline", "entity.list") == ent_list_before
    assert _policy_unavail_count("pipeline", "entity.get") == ent_get_before
    assert _policy_unavail_count("pipeline", "search.vector") == vec_before + 1.0
