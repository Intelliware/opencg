"""Every route acts only for the caller's tenant (add-multi-tenancy, 7.1 and 7.2).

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
from graphfakes import FakeGraphStore
from opencg_pipeline import admin_routes
from opencg_pipeline.graph import lookup_routes, ontology_routes, ossie_routes, routes
from opencg_pipeline.security import ROUTE_ACTIONS
from opencg_shared import openCGConfig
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
}

# A path (ids filled in) and a JSON body for every other route.
BODIES: dict[tuple[str, str], dict | None] = {
    ("POST", "/search/vector"): {"query": "payments"},
    ("PATCH", "/entities/{entity_id}"): {"classification": "internal"},
    ("POST", "/entities/{entity_id}/understanding/rating"): {"rating": "up"},
}
FILL = re.compile(r"\{(\w+)\}")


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


def _app():
    app = guarded_app(auth=_AcmeAuth())  # type: ignore[arg-type]
    for module in (admin_routes, routes, ontology_routes, lookup_routes, ossie_routes):
        app.include_router(module.router)
    app.state.cfg = openCGConfig(tenancy={"tenants": ["default", "acme"]})
    app.state.tracer = FakeTracer()
    app.state.embeddings = FakeEmbeddings()
    graph = FakeGraphStore()
    graph.add_entity("pub")
    graph.add_concept("c1", "Payments API", source_entity_id="pub")
    app.state.graph, graph_calls = _wrap(graph)
    app.state.catalog, catalog_calls = _wrap(FakeCatalog())
    app.state.vector, vector_calls = _wrap(FakeVector(hits=[]))
    return (
        app,
        graph_calls + catalog_calls + vector_calls,
        (graph_calls, catalog_calls, vector_calls),
    )


# Cases whose request does not yet reach a store (the fakes lack the state or the body is
# incomplete), so they prove nothing yet. Phase 7 stays open until this set is empty.
UNREACHED = {
    ("DELETE", "/graph/kinds/{kind_id}"),
    ("DELETE", "/graph/kinds/{kind_id}/aliases/{label_id}"),
    ("DELETE", "/graph/links/{link_id}"),
    ("GET", "/graph/concepts/{concept_id}/links"),
    ("GET", "/graph/kinds"),
    ("GET", "/graph/kinds/{kind_id}"),
    ("GET", "/graph/lineage/{target_kind}/{target_id}"),
    ("GET", "/graph/link-vocab"),
    ("GET", "/graph/lookup"),
    ("GET", "/graph/traverse"),
    ("PATCH", "/entities/{entity_id}"),
    ("PATCH", "/graph/concepts/{concept_id}"),
    ("PATCH", "/graph/edges/{edge_id}"),
    ("PATCH", "/graph/kinds/{kind_id}"),
    ("PATCH", "/graph/links/{link_id}"),
    ("PATCH", "/graph/vocab/{name}"),
    ("POST", "/entities/{entity_id}/understanding/rating"),
    ("POST", "/graph/concepts/merge"),
    ("POST", "/graph/concepts/{concept_id}/links"),
    ("POST", "/graph/import/ossie"),
    ("POST", "/graph/kinds"),
    ("POST", "/graph/kinds/induce"),
    ("POST", "/graph/kinds/merge"),
    ("POST", "/graph/kinds/{kind_id}/aliases/{label_id}/promote"),
    ("POST", "/graph/kinds/{kind_id}/demote"),
    ("POST", "/graph/kinds/{kind_id}/promote"),
    ("POST", "/graph/link-vocab"),
    ("POST", "/graph/links/{link_id}/demote"),
    ("POST", "/graph/links/{link_id}/promote"),
    ("POST", "/graph/vocab"),
    ("POST", "/graph/vocab/{name}/deprecate"),
}

CASES = sorted(k for k in ROUTE_ACTIONS if k not in ELSEWHERE)


def _id(case):
    return f"{case[0]} {case[1]}"


@pytest.mark.parametrize("case", CASES, ids=_id)
def test_a_caller_never_reaches_another_tenants_rows(case):
    method, template = case
    app, _, logs = _app()
    path = FILL.sub("x1", template)
    client = TestClient(app, raise_server_exceptions=False)

    client.request(method, path, json=BODIES.get(case) if method != "GET" else None)

    seen = [call for log in logs for call in log]
    # An unreached case fails once it starts reaching a store, so the set can only shrink.
    assert bool(seen) != (case in UNREACHED), (case, "reaches a store" if seen else "reaches none")
    for name, args, kwargs in seen:
        assert kwargs.get("tenant", "acme") != OTHER, (case, name)
        assert OTHER not in args, (case, name)


def test_every_route_has_an_isolation_case():
    covered = set(CASES) | set(ELSEWHERE)
    assert set(ROUTE_ACTIONS) - covered == set()
    assert covered - set(ROUTE_ACTIONS) == set(), "a case names a route that no longer exists"
