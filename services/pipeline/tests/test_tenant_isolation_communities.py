"""Community reads act only for the caller's tenant (add-multi-tenancy-foundations, 7.1 and 7.2).

Tenants `acme` and `default` each hold a stored community run. An `acme` caller on a
`default` deployment lists communities and asks for a concept's community. Two layers:

- Route level: a per-tenant store routed by the `tenant` keyword. The `acme` response holds
  `acme` communities and members only, and a concept only `default` holds is a `404`.
- SQL level: the real `CommunityStoreMixin` over a recording `_Pool` / `_Conn`. Every read
  names the tenant in its SQL and binds it as an argument.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from authfakes import guarded_app
from fastapi.testclient import TestClient
from graphfakes import FakeCommunityStore
from opencg_pipeline.graph import community_routes
from opencg_pipeline.storage.communities import CommunityStoreMixin
from opencg_shared import openCGConfig
from test_catalog import _Acquire, _Conn
from test_tenant_isolation_catalog import _AcmeAuth

SECRET = "DEFAULT-SECRET"


def _tenant_store(tenant: str) -> FakeCommunityStore:
    """Both tenants hold `shared`; `default` also holds a bigger community of its own."""
    store = FakeCommunityStore()
    store.add_entity("pub")
    store.add_run(f"run-{tenant}")
    store.add_concept("shared", f"{tenant} Shared", state="confirmed")
    store.add_source("shared", "pub")
    store.add_concept(f"{tenant}-peer", f"{tenant} Peer", state="confirmed")
    store.add_source(f"{tenant}-peer", "pub")
    store.add_edge(
        "e-shared", "shared", f"{tenant}-peer", evidence=[("pub", 0.9)], state="confirmed"
    )
    store.add_community(f"{tenant}-s1", ["shared", f"{tenant}-peer"])
    if tenant == "default":
        store.add_concept("d-only", f"{SECRET} Only", state="confirmed")
        store.add_source("d-only", "pub")
        store.add_concept("d-only-2", f"{SECRET} Other", state="confirmed")
        store.add_source("d-only-2", "pub")
        store.add_edge("e-d", "d-only", "d-only-2", evidence=[("pub", 0.9)], state="confirmed")
        store.add_community("d-big", ["d-only", "d-only-2"])
    return store


class TenantCommunities:
    """One store per tenant, routed by the `tenant` keyword; every call is recorded."""

    def __init__(self) -> None:
        self.stores = {t: _tenant_store(t) for t in ("default", "acme")}
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def __getattr__(self, name: str):
        if name.startswith("__") or name in {"stores", "calls"}:
            raise AttributeError(name)

        async def call(*args, **kwargs):
            self.calls.append((name, kwargs))
            return await getattr(self.stores[kwargs["tenant"]], name)(*args, **kwargs)

        return call


def _client() -> tuple[TestClient, TenantCommunities]:
    app = guarded_app(auth=_AcmeAuth())  # type: ignore[arg-type]
    app.include_router(community_routes.router)
    config = openCGConfig(tenancy={"tenants": ["default", "acme"]})
    config.graph.communities.enabled = True
    app.state.cfg = config
    graph = TenantCommunities()
    app.state.graph = graph
    return TestClient(app, raise_server_exceptions=False), graph


def test_list_returns_only_the_callers_communities_and_members():
    client, graph = _client()

    response = client.get("/graph/communities")

    assert response.status_code == 200, response.text
    assert SECRET not in response.text
    items = response.json()["items"]
    assert [sorted(item["member_ids"]) for item in items] == [["acme-peer", "shared"]]
    assert not {"d-only", "d-only-2"} & {m for item in items for m in item["member_ids"]}
    assert graph.calls, "reaches no store"
    assert all(kwargs["tenant"] == "acme" for _, kwargs in graph.calls)


def test_list_is_empty_when_the_caller_has_no_run():
    client, graph = _client()
    graph.stores["acme"].run = None  # `default` still has one

    response = client.get("/graph/communities")

    assert response.status_code == 200
    assert response.json()["items"] == []
    assert SECRET not in response.text


def test_a_shared_concept_id_gives_the_callers_community():
    client, graph = _client()

    response = client.get("/graph/concepts/shared/community")

    assert response.status_code == 200, response.text
    assert SECRET not in response.text
    community = response.json()["community"]
    assert sorted(community["member_ids"]) == ["acme-peer", "shared"]
    assert all(kwargs["tenant"] == "acme" for _, kwargs in graph.calls)


@pytest.mark.parametrize("concept_id", ["d-only", "d-only-2"])
def test_a_concept_only_the_other_tenant_holds_is_a_404(concept_id):
    client, graph = _client()
    missing = client.get("/graph/concepts/never-existed/community")

    response = client.get(f"/graph/concepts/{concept_id}/community")

    assert response.status_code == 404
    assert response.json() == missing.json() == {"detail": "concept not found"}
    assert SECRET not in response.text
    assert all(kwargs["tenant"] == "acme" for _, kwargs in graph.calls)


# --- the SQL carries the tenant ------------------------------------------------------------


class _Pool:
    def __init__(self, conn: _Conn) -> None:
        self._conn = conn

    def acquire(self) -> _Acquire:
        return _Acquire(self._conn)


class _Store(CommunityStoreMixin):
    def __init__(self, conn: _Conn) -> None:
        self._conn = conn

    def _require_pool(self) -> _Pool:
        return _Pool(self._conn)


RUN = str(uuid.uuid4())
COMMUNITY = str(uuid.uuid4())
CONCEPT = str(uuid.uuid4())


def _assert_tenant_filtered(conn: _Conn, *, only: int | None = None) -> None:
    calls = conn.calls if only is None else conn.calls[:only]
    assert calls, "no SQL sent"
    for _, sql, args in calls:
        if "community_summary_source" in sql:
            # No tenant column; scoped by the community ids the tenant-filtered reads returned.
            continue
        assert "tenant" in sql, sql
        assert "acme" in args, (sql, args)


@pytest.mark.asyncio
async def test_current_run_filters_by_tenant():
    conn = _Conn(fetchrow_rows=[None])
    await _Store(conn).current_community_run(tenant="acme")
    _assert_tenant_filtered(conn)


@pytest.mark.asyncio
async def test_window_filters_by_tenant():
    conn = _Conn()
    await _Store(conn).community_window(tenant="acme", run_id=RUN, limit=5)
    _assert_tenant_filtered(conn)


@pytest.mark.asyncio
async def test_concept_lookup_filters_by_tenant():
    conn = _Conn()
    await _Store(conn).communities_of_concepts(tenant="acme", run_id=RUN, concept_ids=[CONCEPT])
    _assert_tenant_filtered(conn)


@pytest.mark.asyncio
async def test_load_filters_every_read_by_tenant():
    conn = _Conn(
        fetch_rows=[
            [{"community_id": COMMUNITY, "size": 1}],
            [],
            [],
            [{"community_id": COMMUNITY, "summary": "s", "source_count": 0}],
            [],
        ]
    )
    out = await _Store(conn).load_communities(
        tenant="acme", run_id=RUN, community_ids=[COMMUNITY], summaries=True
    )
    assert out[COMMUNITY]["summary"]["summary"] == "s"
    assert len(conn.calls) == 5
    _assert_tenant_filtered(conn)
