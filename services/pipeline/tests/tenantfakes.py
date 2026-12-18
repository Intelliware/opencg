"""A tenant-aware in-memory graph store (add-multi-tenancy-foundations, 7.1).

One `OntologyFakeStore` per tenant, routed by the `tenant` keyword every store
method takes. Both tenants hold the same source URI, concept name and ids, so a
route that ignores the tenant finds a row and the leak shows. `default` also
holds ids `acme` lacks, and text carrying `DEFAULT_MARKER`, which no `acme`
response may contain.
"""

from __future__ import annotations

import copy
from typing import Any

from graphfakes import FakeCommunityStore, OntologyFakeStore
from opencg_pipeline.storage.ossie import ImportOutcome

DEFAULT_MARKER = "DEFAULT-SECRET"
ONLY_DEFAULT = {  # path parameters that name a row only `default` holds
    "concept_id": "d-c1",
    "kind_id": "d-k1",
    "label_id": "d-k1-name-0",
    "link_id": "d-l1",
    "edge_id": "d-e1",
    "entity_id": "d-pub",
}
SHARED = {  # path parameters that name a row both tenants hold
    "concept_id": "c1",
    "kind_id": "k1",
    "label_id": "k1-alias-3",
    "link_id": "l1",
    "edge_id": "e1",
    "entity_id": "pub",
    "name": "depends_on",
    "target_kind": "concept",
    "target_id": "c1",
}


class TenantStore(FakeCommunityStore):
    """OntologyFakeStore plus the kind-create and OSSIE-import writes."""

    async def create_kind(self, *, tenant, actor, name, definition, parent_kind_id, iri, state):
        self.calls.append(("create_kind", {"name": name}))
        if any(k["dedupe_key"] == name.lower() for k in self.kinds.values()):
            raise ValueError("kind_name_in_use")
        kind_id = f"kind-{len(self.kinds) + 1}"
        self.add_kind(kind_id, name, state=state, origin="manual", definition=definition)
        self.kinds[kind_id]["tenant"] = tenant
        self.audit.append(("kind", kind_id))
        return dict(self.kinds[kind_id])

    async def find_ossie_entity(self, *, tenant, source_uri):
        return None

    async def import_ossie(self, *, tenant, plan, **_):
        self.calls.append(("import_ossie", {"uri": plan.source_uri}))
        self.audit.append(("ossie", plan.source_uri))
        return ImportOutcome(status="created", entity_id="ossie-1", source_revision="r1")


class FakeIngestion:
    """Records what the pipeline forwards to the ingestion service."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, tuple, dict]] = []

    async def request(self, method, path, json=None, headers=None, params=None):
        import httpx

        self.requests.append((path, (), {}))
        return httpx.Response(200, json={"status": "started"})


def patch_lookup(monkeypatch, graph: TenantGraph, sql_log: list) -> None:
    """Tenant-aware stand-ins for the lookup SQL: concepts come from the tenant's own store."""
    import contextlib

    from opencg_pipeline.graph import lookup_routes

    class _Pool:
        @contextlib.asynccontextmanager
        async def acquire(self):
            yield object()

    @contextlib.asynccontextmanager
    async def snapshot(pool):
        yield object()

    async def concept_candidates(conn, *, tenant, q, scan_limit):
        sql_log.append(("concept_candidates", (), {"tenant": tenant}))
        store = graph.stores[tenant]
        return await store.list_concepts(
            tenant=tenant,
            states=("candidate", "confirmed"),
            search=q,
            include_tombstoned=False,
            scan_limit=scan_limit,
        )

    def empty(name):
        async def fn(conn, **kwargs):
            sql_log.append((name, (), {"tenant": kwargs["tenant"]}))
            return []

        return fn

    graph._require_pool = _Pool  # type: ignore[attr-defined]
    monkeypatch.setattr(lookup_routes.store, "lookup_snapshot", snapshot)
    monkeypatch.setattr(lookup_routes.store, "concept_candidates", concept_candidates)
    for name in ("find_documents", "document_contributions", "load_document_links"):
        monkeypatch.setattr(lookup_routes.store, name, empty(name))


def _seed(store: OntologyFakeStore, tenant: str) -> None:
    note = f"{DEFAULT_MARKER} text" if tenant == "default" else f"{tenant} text"
    store.add_entity("pub")  # the same source URI in both tenants
    store.add_concept("c1", "Payments API", source_entity_id="pub", description=note)
    store.add_concept("c2", "Ledger", source_entity_id="pub")
    store.add_source("c1", "pub", description=note)
    store.add_edge("e1", "c1", "c2", evidence=[("pub", 0.9)])
    store.add_kind("k1", "Account", definition=note, inputs=["pub"])
    store.add_label("k1", "alias", "Acct")  # label_id k1-alias-3
    store.add_link("l1", "c1", entity_id="pub", evidence=["pub"])
    store.add_provenance("concept", "c1", entity_ids=["pub"])
    store.add_run(f"run-{tenant}")
    store.add_community("s1", ["c1", "c2"])
    if tenant == "default":
        store.add_entity("d-pub")
        store.add_concept("d-c1", "Default Only", source_entity_id="d-pub", description=note)
        store.add_edge("d-e1", "c1", "d-c1", evidence=[("d-pub", 0.9)])
        store.add_kind("d-k1", "Default Kind", definition=note, inputs=["d-pub"])
        store.add_link("d-l1", "d-c1", entity_id="d-pub", evidence=["d-pub"])
        store.add_community("d-s2", ["d-c1"])
    for table in (
        store.concepts,
        store.edges,
        store.kinds,
        store.links,
    ):
        for row in table.values():
            row["tenant"] = tenant
    for rows in (store.sources, store.provenance):
        for row in rows:
            row["tenant"] = tenant


class TenantGraph:
    """Delegates each call to the store of its `tenant` keyword (unknown tenant: KeyError)."""

    def __init__(self, tenants: tuple[str, ...] = ("default", "acme")) -> None:
        self.stores = {t: TenantStore() for t in tenants}
        for tenant, store in self.stores.items():
            _seed(store, tenant)
        self.home = tenants[0]

    def snapshot(self, tenant: str) -> dict[str, Any]:
        state = {k: v for k, v in vars(self.stores[tenant]).items() if k != "calls"}
        return copy.deepcopy(state)

    def __getattr__(self, name: str):
        if name.startswith("__") or name in {"stores", "home"}:
            raise AttributeError(name)
        sample = getattr(self.stores[self.home], name)
        if not callable(sample):
            return sample

        async def call(*args, **kwargs):
            store = self.stores[kwargs["tenant"]] if "tenant" in kwargs else self.stores[self.home]
            return await getattr(store, name)(*args, **kwargs)

        return call
