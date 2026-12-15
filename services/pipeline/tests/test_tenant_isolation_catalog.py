"""The catalogue and vector routes act for the caller's tenant (add-multi-tenancy-foundations, D3, D4)."""

from __future__ import annotations

from typing import Any

import pytest
from authfakes import guarded_app
from fastapi.testclient import TestClient
from opencg_pipeline import admin_routes
from opencg_pipeline.stages import hybrid_retrieval
from opencg_pipeline.storage.vector import VectorHit
from opencg_shared import IdentityContext, openCGConfig
from opencg_shared.auth import AuthenticatedIdentity
from opencg_shared.metrics import WRONG_TENANT_HITS
from opencg_shared.testing import authenticator
from test_admin_routes import FakeCatalog, FakeEmbeddings, FakeTracer, FakeVector, _row


class _AcmeAuth:
    """An authenticator whose caller belongs to tenant `acme`."""

    def __init__(self) -> None:
        self.settings = authenticator().settings

    async def authenticate(self, header):
        return AuthenticatedIdentity(
            identity=IdentityContext(principal="ann", roles=("admin",), tenant="acme"),
            auth_method="oidc",
            bearer=header,
        )


class _TenantCatalog(FakeCatalog):
    """Rows live in one tenant; any other tenant's caller finds nothing."""

    owner = "default"

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[tuple[str, str]] = []

    async def list_entities(self, **kwargs):
        self.calls.append(("list", kwargs["tenant"]))
        return ([_row()] if kwargs["tenant"] == self.owner else []), 0

    async def count_entities_by_source(self, *, tenant: str, classifications):
        self.calls.append(("sources", tenant))
        return []

    async def get_entity_with_lineage(self, *, tenant: str, entity_id: str):
        self.calls.append(("get", tenant))
        return {**_row(entity_id), "lineage": {}} if tenant == self.owner else None

    async def get_entity_access_fields(self, *, tenant: str, entity_id: str):
        self.calls.append(("access", tenant))
        if tenant != self.owner:
            return None
        return {
            "entity_id": entity_id,
            "tenant": tenant,
            "classification": "internal",
            "source": "git",
            "source_uri": f"git://x/{entity_id}",
        }

    async def tombstone(self, *, tenant: str, entity_id: str, on_conn=None, **_kwargs):
        self.calls.append(("tombstone", tenant))
        return _row(entity_id) if tenant == self.owner else None


def _client(catalog: FakeCatalog, vector: FakeVector | None = None) -> tuple[TestClient, Any]:
    app = guarded_app(auth=_AcmeAuth())  # type: ignore[arg-type]
    app.include_router(admin_routes.router)
    app.state.cfg = openCGConfig(tenancy={"tenants": ["default", "acme"]})
    app.state.tracer = FakeTracer()
    app.state.catalog = catalog
    app.state.vector = vector or FakeVector(hits=[])
    app.state.embeddings = FakeEmbeddings()
    return TestClient(app), app


def test_entity_routes_pass_the_callers_tenant_not_the_deployments():
    catalog = _TenantCatalog()
    client, _ = _client(catalog)
    assert client.get("/entities").json()["items"] == []
    assert client.get("/entities/sources").status_code == 200
    assert [t for _, t in catalog.calls] == ["acme", "acme"]
    assert catalog.owner == "default"  # the deployment tenant's rows stay invisible


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("get", "/entities/e1", None),
        ("patch", "/entities/e1", {"description": "x"}),
        ("post", "/entities/e1/understanding/rating", {"score": 4}),
    ],
)
def test_another_tenants_entity_answers_the_missing_404(method, path, body):
    catalog = _TenantCatalog()
    client, _ = _client(catalog)
    resp = getattr(client, method)(path, **({"json": body} if body else {}))
    assert resp.status_code == 404
    assert resp.json() == {"detail": "entity not found"}
    assert catalog.calls == [("get", "acme")]


def test_tombstoning_another_tenants_entity_is_a_404_with_no_audit_row():
    catalog = _TenantCatalog()
    client, app = _client(catalog)
    resp = client.delete("/entities/e1")
    assert resp.status_code == 404
    assert resp.json() == {"detail": "entity not found"}
    assert catalog.calls == [("access", "acme")]
    assert app.state.audit_pool.rows == []


def test_vector_search_is_scoped_to_the_callers_tenant():
    vector = FakeVector(hits=[])
    client, _ = _client(_TenantCatalog(), vector)
    assert client.post("/search/vector", json={"query": "q"}).status_code == 200
    assert vector.tenants == ["acme"]


def test_a_tenant_filter_on_vector_search_is_a_422():
    vector = FakeVector(hits=[])
    client, _ = _client(_TenantCatalog(), vector)
    resp = client.post("/search/vector", json={"query": "q", "filters": {"tenant": "default"}})
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "invalid_arguments"
    assert vector.tenants == []


def test_a_hit_from_another_tenants_row_is_dropped_and_counted():
    stray = VectorHit(
        entity_id="x1",
        score=0.9,
        payload={"source": "git", "tenant": "acme", "classification": "internal"},
        collection="default__git",
    )
    catalog = _TenantCatalog()
    catalog.tenant_of = {"x1": "default"}  # the catalogue disagrees with the payload
    client, app = _client(catalog, FakeVector(hits=[stray]))
    before = WRONG_TENANT_HITS.labels(stage="vector_search")._value.get()

    resp = client.post("/search/vector", json={"query": "q"})

    assert resp.status_code == 200
    assert resp.json()["hits"] == []
    assert WRONG_TENANT_HITS.labels(stage="vector_search")._value.get() == before + 1
    assert app.state.tracer.attributes["wrong_tenant"] == 1


@pytest.mark.asyncio
async def test_drop_tombstoned_splits_wrong_tenant_from_tombstoned():
    from datetime import UTC, datetime

    from opencg_pipeline.storage.catalog import EntityState

    class Catalog:
        async def entity_states(self, *, entity_ids):
            return {
                "mine": EntityState("acme", None, "internal"),
                "dead": EntityState("acme", datetime.now(UTC), "internal"),
                "theirs": EntityState("default", None, "internal"),
            }

    hits = [
        VectorHit(entity_id=e, score=1.0, payload={}) for e in ("mine", "dead", "theirs", "gone")
    ]
    kept, tombstoned, wrong = await hybrid_retrieval.drop_tombstoned(
        hits,
        catalog=Catalog(),
        tenant="acme",
        limit=10,  # type: ignore[arg-type]
    )
    assert [h.entity_id for h in kept] == ["mine"]
    assert kept[0].payload["tenant"] == "acme"
    assert (tombstoned, wrong) == (2, 1)  # tombstoned and missing, then the other tenant's
