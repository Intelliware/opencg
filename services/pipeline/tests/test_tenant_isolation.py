"""Every route acts only for the caller's tenant (add-multi-tenancy-foundations, 7.1 and 7.2).

An `acme` caller on a deployment whose own tenant is `default` calls each
catalogue, vector and graph route. A recording proxy sits on every store the
routes use and fails the test if any call names `default`, as a `tenant`
keyword or as a positional argument. `test_every_route_has_an_isolation_case`
fails when a route is added to `ROUTE_ACTIONS` without a case here or an
entry in `ELSEWHERE`.
"""

from __future__ import annotations

import functools
import inspect
import re

import pytest
from authfakes import guarded_app
from fastapi.testclient import TestClient
from opencg_pipeline import admin_routes
from opencg_pipeline.graph import (
    community_routes,
    lookup_routes,
    ontology_routes,
    ossie_routes,
    routes,
)
from opencg_pipeline.security import ROUTE_ACTIONS
from opencg_shared import openCGConfig
from opencg_shared.testing import authenticator
from tenantfakes import (
    DEFAULT_MARKER,
    ONLY_DEFAULT,
    SHARED,
    FakeIngestion,
    TenantGraph,
    patch_lookup,
)
from test_admin_routes import FakeCatalog, FakeEmbeddings, FakeTracer, FakeVector
from test_tenant_isolation_catalog import _AcmeAuth

OTHER = "default"

# Routes whose isolation is proved by a different suite, with the reason.
ELSEWHERE = {
    (
        "POST",
        "/retrieve",
    ): "test_retrieve_*.py and test_tenant_isolation_catalog.py (wrong-tenant hits)",
    ("GET", "/audit/recent"): "test_audit_routes.py (audit rows carry the caller's tenant)",
    ("GET", "/audit/{audit_id}"): "test_audit_routes.py",
    ("GET", "/audit/search"): "test_audit_routes.py",
    ("POST", "/audit/{audit_id}/legal-hold"): "test_audit_routes.py",
    ("GET", "/ingestion/connectors"): "ingestion/tests/test_server.py (proxied, per-tenant)",
    ("POST", "/ingestion/git/run"): "ingestion/tests/test_server.py",
    ("GET", "/ingestion/runs/recent"): "ingestion/tests/test_server.py",
    ("GET", "/ingestion/runs"): "ingestion/tests/test_server.py (proxied, per-tenant)",
    ("POST", "/audit/{audit_id}/replay"): "test_audit_routes.py, test_replay.py",
    ("POST", "/feedback"): "test_feedback.py (the rating is written for ident.tenant)",
    ("GET", "/sandbox/models"): "test_sandbox_models.py (the list is filtered by ident.tenant)",
    ("POST", "/sandbox/chat"): "test_sandbox_route.py (every call uses ident.tenant)",
    ("POST", "/sandbox/agent"): "test_sandbox_agent_route.py (every call uses ident.tenant)",
}


def _wrap(store):
    calls: list[tuple[str, tuple, dict]] = []

    class Proxy:
        def __getattr__(self, name):
            attr = getattr(store, name)
            if name.startswith("_") or not inspect.iscoroutinefunction(attr):
                return attr

            @functools.wraps(attr)
            async def wrapper(*args, **kwargs):
                calls.append((name, args, kwargs))
                return await attr(*args, **kwargs)

            return wrapper

    return Proxy(), calls


def _app(monkeypatch):
    app = guarded_app(auth=_AcmeAuth())  # type: ignore[arg-type]
    for module in (
        admin_routes,
        routes,
        community_routes,
        ontology_routes,
        lookup_routes,
        ossie_routes,
    ):
        app.include_router(module.router)
    app.state.cfg = openCGConfig(tenancy={"tenants": ["default", "acme"]})
    app.state.cfg.graph.communities.enabled = True
    app.state.tracer = FakeTracer()
    app.state.embeddings = FakeEmbeddings()
    graph = TenantGraph()
    sql: list = []
    patch_lookup(monkeypatch, graph, sql)
    app.state.ingestion_client = FakeIngestion()
    app.state.graph, graph_calls = _wrap(graph)
    app.state.catalog, catalog_calls = _wrap(FakeCatalog())
    app.state.vector, vector_calls = _wrap(FakeVector(hits=[]))
    return (
        app,
        graph,
        (graph_calls, catalog_calls, vector_calls, sql, app.state.ingestion_client.requests),
    )


# A JSON body (or query string) for every route that needs one.
OSSIE = (
    "version: 0.3.0.dev0\nname: sales\ndatasets:\n  - name: orders\n    source: s.orders\n"
    "    fields: [{name: amount, expression: {sql: amount}}]\nrelationships: []\n"
    'metrics:\n  - {name: revenue, expression: {sql: "SUM(orders.amount)"}}\n'
)
BODIES: dict[tuple[str, str], dict | None] = {
    ("POST", "/search/vector"): {"query": "payments"},
    ("POST", "/search/vector/projection"): {"query": "payments"},
    ("PATCH", "/entities/{entity_id}"): {"description": "edited"},
    ("POST", "/entities/{entity_id}/understanding/rating"): {"score": 4},
    ("PATCH", "/graph/concepts/{concept_id}"): {"description": "edited"},
    ("PATCH", "/graph/edges/{edge_id}"): {"type": "mentions"},
    ("PATCH", "/graph/kinds/{kind_id}"): {"definition": "edited"},
    ("PATCH", "/graph/links/{link_id}"): {"label": "edited"},
    ("PATCH", "/graph/vocab/{name}"): {"description": "edited"},
    ("POST", "/graph/concepts/merge"): {"into_id": "c1", "from_ids": ["c2"]},
    ("POST", "/graph/concepts/{concept_id}/links"): {
        "link_type": "mentioned_in",
        "entity_id": "pub",
    },
    ("POST", "/graph/import/ossie"): {"document": OSSIE, "classification": "public"},
    ("POST", "/graph/kinds"): {"name": "Wallet"},
    ("POST", "/graph/kinds/induce"): {"source": "git"},
    ("POST", "/graph/kinds/merge"): {"into_id": "k1", "from_ids": ["d-k1"]},
    ("POST", "/graph/link-vocab"): {"name": "x"},
    ("POST", "/graph/vocab"): {"name": "x"},
}
QUERIES = {
    ("GET", "/graph/lookup"): "q=Payments",
    ("GET", "/graph/traverse"): "concept_id=c1",
}
# Vocabulary is deployment-wide: an `acme` caller on a `default` deployment is refused outright.
REFUSED = {
    ("PATCH", "/graph/vocab/{name}"),
    ("POST", "/graph/link-vocab"),
    ("POST", "/graph/vocab"),
    ("POST", "/graph/vocab/{name}/deprecate"),
}
FILL = re.compile(r"\{(\w+)\}")

CASES = sorted(k for k in ROUTE_ACTIONS if k not in ELSEWHERE)


def _id(case):
    return f"{case[0]} {case[1]}"


def _request(app, case, params, *, body_extra=None):
    method, template = case
    path = FILL.sub(lambda m: params[m.group(1)], template)
    if case in QUERIES:
        path += "?" + QUERIES[case]
    body = BODIES.get(case)
    if body is not None and body_extra:
        body = {**body, **body_extra}
    client = TestClient(app, raise_server_exceptions=False)
    return client.request(method, path, json=body if method != "GET" else None)


def _no_leak(response):
    assert DEFAULT_MARKER not in response.text
    assert "Default Only" not in response.text


@pytest.mark.parametrize("case", CASES, ids=_id)
def test_a_caller_never_reaches_another_tenants_rows(case, monkeypatch):
    """Ids both tenants hold: the call reads and writes `acme` only."""
    app, graph, logs = _app(monkeypatch)
    default_before = graph.snapshot("default")
    acme_audit = len(graph.stores["acme"].audit)

    response = _request(app, case, SHARED)

    seen = [call for log in logs for call in log]
    if case in REFUSED:
        assert response.status_code == 403, case
        assert response.json()["detail"]["code"] == "vocab_deployment_only"
        assert seen == []
    else:
        assert seen, (case, response.status_code, response.text[:120], "reaches no store")
    for name, args, kwargs in seen:
        assert kwargs.get("tenant", "acme") != OTHER, (case, name)
        assert OTHER not in args, (case, name)
    _no_leak(response)
    assert graph.snapshot("default") == default_before, (case, "changed a default row")
    if case[0] != "GET" and response.status_code < 300 and logs[0]:
        assert len(graph.stores["acme"].audit) > acme_audit, (case, "wrote no acme audit row")


@pytest.mark.parametrize("case", [c for c in CASES if c not in REFUSED and "{" in c[1]], ids=_id)
def test_ids_only_the_other_tenant_holds_are_missing(case, monkeypatch):
    app, graph, _ = _app(monkeypatch)
    default_before = graph.snapshot("default")
    params = {**SHARED, **{k: v for k, v in ONLY_DEFAULT.items() if "{" + k + "}" in case[1]}}

    response = _request(app, case, params)

    _no_leak(response)
    assert graph.snapshot("default") == default_before
    if any("{" + k + "}" in case[1] for k in ONLY_DEFAULT):
        assert response.status_code in {404, 409, 422} or (
            response.status_code == 200 and case[0] == "GET"
        ), (case, response.status_code, response.text[:120])


@pytest.mark.parametrize("body_tenant", ["acme", "ghost"])
@pytest.mark.parametrize("case", [c for c in CASES if c not in REFUSED and c in BODIES], ids=_id)
def test_none_mode_ignores_a_body_identity_off_retrieve(case, body_tenant, monkeypatch):
    """In `none` mode only `/retrieve` takes an identity from the body; other routes act for
    the deployment's tenant even when the body names `acme` or an unlisted tenant."""
    app, graph, logs = _app(monkeypatch)
    app.state.authenticator = authenticator()  # none mode: deployment tenant `default`
    acme_before, ghost = graph.snapshot("acme"), body_tenant
    identity = {"principal": "mallory", "roles": ["admin"], "tenant": ghost}

    _request(app, case, SHARED, body_extra={"identity": identity, "tenant": ghost})

    for name, args, kwargs in (call for log in logs for call in log):
        assert kwargs.get("tenant", "default") == "default", (case, name)
        assert ghost not in args, (case, name)
    assert graph.snapshot("acme") == acme_before, (case, "wrote another tenant's rows")


def test_every_route_has_an_isolation_case():
    covered = set(CASES) | set(ELSEWHERE)
    assert set(ROUTE_ACTIONS) - covered == set()
    assert covered - set(ROUTE_ACTIONS) == set(), "a case names a route that no longer exists"
