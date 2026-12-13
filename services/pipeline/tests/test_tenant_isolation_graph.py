"""Graph routes act for the caller's tenant (add-multi-tenancy-foundations, D1, D3).

An `acme` caller on a deployment whose own tenant is `default`: every store
call the graph, ontology, lookup and OSSIE routes make carries `acme`.
"""

from __future__ import annotations

import functools
import inspect

import pytest
from authfakes import guarded_app
from fastapi.testclient import TestClient
from graphfakes import FakeGraphStore
from opencg_pipeline.graph import lookup_routes, ontology_routes, ossie_routes, routes
from opencg_shared import openCGConfig
from test_tenant_isolation_catalog import _AcmeAuth


class _Recording(FakeGraphStore):
    """Records the `tenant` of every store call."""

    def __init__(self) -> None:
        super().__init__()
        self.tenants: list[tuple[str, str]] = []

    def __getattribute__(self, name):
        attr = super().__getattribute__(name)
        if name.startswith("_") or name == "tenants" or not inspect.iscoroutinefunction(attr):
            return attr

        @functools.wraps(attr)
        async def wrapper(*args, **kwargs):
            if "tenant" in kwargs:
                self.tenants.append((name, kwargs["tenant"]))
            return await attr(*args, **kwargs)

        return wrapper


def _client() -> tuple[TestClient, _Recording]:
    app = guarded_app(auth=_AcmeAuth())  # type: ignore[arg-type]
    for module in (routes, ontology_routes, lookup_routes, ossie_routes):
        app.include_router(module.router)
    app.state.cfg = openCGConfig(tenancy={"tenants": ["default", "acme"]})
    store = _Recording()
    store.add_entity("pub")
    store.add_concept("c1", "Payments API", source_entity_id="pub")
    store.add_source("c1", "pub")
    store.add_concept("c2", "Ledger", source_entity_id="pub")
    store.add_source("c2", "pub")
    store.add_edge("e1", "c1", "c2", evidence=[("pub", 0.6)], state="confirmed")
    app.state.graph = store
    return TestClient(app), store


READS = [
    "/graph/concepts",
    "/graph/concepts/c1",
    "/graph/edges",
    "/graph/traverse?concept_id=c1",
]


@pytest.mark.parametrize("path", READS)
def test_graph_reads_use_the_callers_tenant(path):
    client, store = _client()
    client.get(path, headers={"Authorization": "Bearer t"})
    assert store.tenants, path
    assert {t for _, t in store.tenants} == {"acme"}


def test_graph_writes_use_the_callers_tenant():
    client, store = _client()
    headers = {"Authorization": "Bearer t"}
    client.post("/graph/concepts/c1/tombstone", json={}, headers=headers)
    client.patch("/graph/concepts/c1", json={"description": "x"}, headers=headers)
    client.post(
        "/graph/concepts/merge", json={"into_id": "c1", "from_ids": ["c2"]}, headers=headers
    )
    client.post("/graph/edges/e1/tombstone", json={}, headers=headers)
    assert store.tenants
    assert {t for _, t in store.tenants} == {"acme"}


def test_no_graph_route_module_reads_the_deployment_tenant():
    for module in (routes, ontology_routes, lookup_routes, ossie_routes):
        assert "cfg.tenant" not in inspect.getsource(module), module.__name__
