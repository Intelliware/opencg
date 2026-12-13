"""`POST /graph/import/ossie`: the guard, the classification rule and the responses."""

from __future__ import annotations

import hashlib
from typing import Any

from authfakes import FakeOpa, guarded_app
from fastapi.testclient import TestClient
from opencg_pipeline.graph import ossie_routes
from opencg_pipeline.storage.ossie import ImportConflict, ImportOutcome
from opencg_shared import openCGConfig
from opencg_shared.metrics import REGISTRY

DOC = """
version: 0.3.0.dev0
name: sales
datasets:
  - name: orders
    source: s.orders
    fields: [{name: amount, expression: {sql: amount}}]
relationships: []
metrics:
  - {name: revenue, expression: {sql: "SUM(orders.amount)"}}
"""
URI = "ossie://sales"


class _Store:
    def __init__(self, existing: dict[str, Any] | None = None) -> None:
        self.existing = existing
        self.imports: list[dict[str, Any]] = []
        self.status = "imported"
        self.conflict = False

    async def find_ossie_entity(self, *, tenant: str, source_uri: str):
        assert source_uri == URI
        return self.existing

    async def import_ossie(self, **kwargs: Any) -> ImportOutcome:
        if self.conflict:
            raise ImportConflict
        self.imports.append(kwargs)
        return ImportOutcome(
            self.status,
            "entity-1",
            kwargs["source_revision"],
            {"concepts": 1, "edges": 0, "links": 1},
        )


def _client(store: _Store | None = None, opa: FakeOpa | None = None):
    opa = opa or FakeOpa(deny_classifications={"confidential:legal"})
    app = guarded_app(opa=opa)
    app.include_router(ossie_routes.router)
    app.state.cfg = openCGConfig()
    store = store or _Store()
    app.state.graph = store
    return TestClient(app), store, opa


def _rows(client: TestClient, decision: str) -> list[tuple]:
    return [r for r in client.app.state.audit_pool.rows if r[8] == decision]


def _count(outcome: str) -> float:
    return REGISTRY.get_sample_value("opencg_ossie_imports_total", {"outcome": outcome}) or 0.0


def test_an_import_returns_the_documents_counts():
    client, store, opa = _client()
    before = _count("imported")
    r = client.post("/graph/import/ossie", json={"document": DOC, "classification": "internal"})
    assert r.status_code == 200
    digest = hashlib.sha256(DOC.encode()).hexdigest()
    assert r.json() == {
        "status": "imported",
        "entity_id": "entity-1",
        "source_uri": URI,
        "source_revision": f"sha256:{digest[:12]}",
        "content_hash": digest,
        "classification": "internal",
        "model": "sales",
        "ossie_version": "0.3.0.dev0",
        "datasets": 1,
        "fields": 1,
        "metrics": 1,
        "relationships": 0,
        "removed_concepts": 1,
        "removed_edges": 0,
        "removed_links": 1,
    }
    call = store.imports[0]
    assert call["actor"] == "local-dev"
    assert call["document"] == DOC
    assert call["expected_classification"] is None
    # One entitlement call over the requested level only, when no model is stored.
    assert [c["entity_id"] for c in opa.entitle_calls[0]["candidates"]] == [
        "ossie-import:requested"
    ]
    assert _count("imported") == before + 1
    # The guard records the allowed state-changing action.
    assert [r[6] for r in _rows(client, "allow")] == ["graph.import"]


def test_the_revision_is_the_callers_when_given():
    client, store, _ = _client()
    r = client.post(
        "/graph/import/ossie",
        json={"document": DOC, "classification": "public", "source_revision": "abc123"},
    )
    assert r.json()["source_revision"] == "abc123"
    assert store.imports[0]["source_revision"] == "abc123"


def test_an_unchanged_import_says_so():
    store = _Store(
        {
            "entity_id": "entity-1",
            "classification": "internal",
            "source": "ossie",
            "source_uri": URI,
        }
    )
    store.status = "unchanged"
    client, _, opa = _client(store)
    before = _count("unchanged")
    r = client.post("/graph/import/ossie", json={"document": DOC, "classification": "internal"})
    assert r.json()["status"] == "unchanged"
    assert store.imports[0]["expected_classification"] == "internal"
    ids = [c["entity_id"] for c in opa.entitle_calls[0]["candidates"]]
    assert ids == ["ossie-import:requested", "entity-1"]
    assert _count("unchanged") == before + 1
    assert [r[6] for r in _rows(client, "allow")] == ["graph.import"]


def test_a_level_the_importer_cant_read_is_refused():
    client, store, _ = _client()
    before = _count("rejected")
    r = client.post(
        "/graph/import/ossie", json={"document": DOC, "classification": "confidential:legal"}
    )
    assert r.status_code == 403
    assert r.json()["detail"] == {"code": "forbidden", "reason": "not_entitled"}
    assert store.imports == []
    deny = _rows(client, "deny")
    assert len(deny) == 1
    assert (deny[0][6], deny[0][7], deny[0][9]) == (
        "graph.import",
        URI,
        "classification_not_entitled",
    )
    assert (deny[0][10], deny[0][11]) == ("opencg.entitlement", "rev-test")
    assert _rows(client, "allow") == []
    assert _count("rejected") == before + 1


def test_a_stored_model_the_importer_cant_read_is_refused_alike():
    # The stored model may be tombstoned: `find_ossie_entity` returns it either way
    # (test_ossie_store.py), and the route judges it by its classification alone.
    existing = {
        "entity_id": "entity-1",
        "classification": "confidential:legal",
        "source": "ossie",
        "source_uri": URI,
    }
    client, store, _ = _client(_Store(existing))
    refused = client.post("/graph/import/ossie", json={"document": DOC, "classification": "public"})
    other, _, _ = _client()
    unentitled_level = other.post(
        "/graph/import/ossie", json={"document": DOC, "classification": "confidential:legal"}
    )
    assert refused.status_code == unentitled_level.status_code == 403
    assert refused.json() == unentitled_level.json()
    assert store.imports == []
    deny = _rows(client, "deny")
    assert [(r[6], r[7], r[9]) for r in deny] == [
        ("graph.import", URI, "classification_not_entitled")
    ]
    assert _rows(client, "allow") == []


def test_a_reader_cant_import():
    client, store, _ = _client(opa=FakeOpa(deny_actions={"graph.import"}))
    r = client.post("/graph/import/ossie", json={"document": DOC, "classification": "public"})
    assert r.status_code == 403
    assert r.json()["detail"]["code"] == "forbidden"
    assert store.imports == []
    assert [(r[6], r[8]) for r in client.app.state.audit_pool.rows] == [("graph.import", "deny")]


def test_a_missing_classification_is_a_422():
    client, store, _ = _client()
    r = client.post("/graph/import/ossie", json={"document": DOC})
    assert r.status_code == 422
    assert store.imports == []


def test_an_invalid_classification_is_a_400():
    client, store, _ = _client()
    r = client.post("/graph/import/ossie", json={"document": DOC, "classification": "secret"})
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "invalid_classification"
    assert store.imports == []


def test_an_oversized_document_is_a_413(monkeypatch):
    monkeypatch.setattr(ossie_routes, "MAX_DOCUMENT_BYTES", 10)
    client, store, opa = _client()
    r = client.post("/graph/import/ossie", json={"document": DOC, "classification": "public"})
    assert r.status_code == 413
    assert r.json()["detail"]["code"] == "document_too_large"
    assert store.imports == [] and opa.entitle_calls == []


def test_an_invalid_document_lists_its_errors():
    client, store, _ = _client()
    doc = "version: 0.3.0.dev0\nname: m\ndatasets:\n  - name: a\n"
    r = client.post("/graph/import/ossie", json={"document": doc, "classification": "public"})
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert detail["code"] == "invalid_ossie_document"
    assert detail["errors"] == [
        {"path": "datasets[0].source", "message": "must be a non-empty string"}
    ]
    assert store.imports == []


def test_an_unsupported_version_is_named():
    client, _, _ = _client()
    doc = DOC.replace("0.3.0.dev0", "0.2.0.dev0")
    r = client.post("/graph/import/ossie", json={"document": doc, "classification": "public"})
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "unsupported_version"


def test_a_policy_outage_is_the_generic_503():
    client, store, _ = _client(opa=FakeOpa(entitle_unavailable=True))
    before = _count("error")
    r = client.post("/graph/import/ossie", json={"document": DOC, "classification": "public"})
    assert r.status_code == 503
    assert r.json()["detail"] == {
        "code": "policy_unavailable",
        "message": "access policy unavailable",
    }
    assert store.imports == []
    assert _count("error") == before + 1


def test_a_concurrent_change_is_a_409():
    store = _Store()
    store.conflict = True
    client, _, _ = _client(store)
    r = client.post("/graph/import/ossie", json={"document": DOC, "classification": "public"})
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "import_conflict"


# --- Imported rows under graph entitlement --------------------------------------
#
# The rows the writer lays down (sources, evidence, an `import` link, an
# `import` lineage row as the kind assignment) read through the existing graph
# routes like any other source: they follow the model's classification.


def _imported_world():
    from graphfakes import OntologyFakeStore

    store = OntologyFakeStore()
    store.add_entity("legal-model", "confidential:legal")
    store.add_entity("internal-model", "internal")
    store.add_entity("pub-doc", "public")
    for model in ("legal-model", "internal-model"):
        store.entities[model].update(source="ossie", source_uri=f"ossie://{model}")
    store.add_kind("field-kind", "Semantic field", state="confirmed", origin="ossie")

    def imported(concept_id: str, name: str, model: str, **source: Any) -> None:
        if concept_id not in store.concepts:
            store.add_concept(concept_id, name, state="confirmed", source_entity_id=model)
        store.add_source(concept_id, model, **source)
        pid = store.add_provenance(
            "concept",
            concept_id,
            "import",
            entity_ids=[model],
            detail={"element": f"datasets/{name}", "kind_id": "field-kind"},
            agent="importer:ossie-import/v1",
        )
        store.concepts[concept_id].update(kind_id="field-kind", kind_provenance_id=pid)
        store.add_link(
            f"link-{concept_id}",
            concept_id,
            entity_id=model,
            origin="import",
            evidence=[model],
            link_type="defined_in",
        )

    imported("orders", "orders", "legal-model")
    store.add_concept("customers", "customers", state="confirmed", source_entity_id="pub-doc")
    store.add_source("customers", "pub-doc", description="People who buy things")
    imported("customers", "customers", "internal-model", description="Customer master data")
    store.add_concept("invoices", "invoices", state="confirmed", source_entity_id="legal-model")
    store.add_source("invoices", "legal-model")
    store.add_edge(
        "invoices-references-orders",
        "invoices",
        "orders",
        evidence=[("legal-model", 1.0)],
        state="confirmed",
        relationship_type="references",
    )
    return store


def _graph_client(store, deny: set[str]):
    from opencg_pipeline.graph import ontology_routes, routes

    app = guarded_app(opa=FakeOpa(deny_classifications=deny))
    app.include_router(routes.router)
    app.include_router(ontology_routes.router)
    app.state.cfg = openCGConfig()
    app.state.graph = store
    return TestClient(app)


def test_a_confidential_model_is_invisible_to_a_caller_without_its_role():
    store = _imported_world()
    reader = _graph_client(store, {"confidential:legal"})
    listed = {c["concept_id"] for c in reader.get("/graph/concepts").json()["items"]}
    assert "orders" not in listed
    assert reader.get("/graph/concepts/orders").status_code == 404
    assert reader.get("/graph/concepts/orders/links").status_code == 404
    assert reader.get("/graph/lineage/concept/orders").status_code == 404
    assert reader.get("/graph/edges", params={"type": "references"}).json()["items"] == []

    legal = _graph_client(store, set())
    concept = legal.get("/graph/concepts/orders").json()
    assert concept["kind_id"] == "field-kind"
    links = legal.get("/graph/concepts/orders/links").json()["items"]
    assert [(lk["link_type"], lk["origin"], lk["entity_id"]) for lk in links] == [
        ("defined_in", "import", "legal-model")
    ]
    lineage = legal.get("/graph/lineage/concept/orders").json()["items"]
    edges = legal.get("/graph/edges", params={"type": "references"}).json()["items"]
    assert [e["edge_id"] for e in edges] == ["invoices-references-orders"]
    row = next(r for r in lineage if r["activity"] == "import")
    assert row["inputs"][0]["source"] == "ossie"
    assert row["inputs"][0]["source_uri"] == "ossie://legal-model"


def test_a_joined_concept_shows_each_caller_only_its_entitled_sources():
    store = _imported_world()
    public_only = _graph_client(store, {"internal", "confidential:legal"})
    seen = public_only.get("/graph/concepts/customers").json()
    assert seen["description"] == "People who buy things"
    assert seen["kind_id"] is None
    assert public_only.get("/graph/concepts/customers/links").json()["items"] == []

    internal = _graph_client(store, {"confidential:legal"})
    seen = internal.get("/graph/concepts/customers").json()
    assert seen["description"] == "Customer master data"
    assert seen["kind_id"] == "field-kind"
    assert len(internal.get("/graph/concepts/customers/links").json()["items"]) == 1


def test_a_bad_body_is_counted_as_rejected():
    client, store, _ = _client()
    before = _count("rejected")
    r = client.post("/graph/import/ossie", json={"document": DOC, "classification": 3})
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["classification"]
    assert client.post("/graph/import/ossie", json={"document": DOC}).status_code == 422
    assert _count("rejected") == before + 2
    assert store.imports == []


def test_text_postgres_cant_store_is_a_422():
    client, store, _ = _client()
    for body in (
        {"document": DOC + "\u0000", "classification": "internal"},
        {"document": DOC, "classification": "internal", "source_revision": "a\u0000b"},
    ):
        r = client.post("/graph/import/ossie", json=body)
        assert r.status_code == 422
        assert r.json()["detail"]["code"] == "invalid_ossie_document"
    assert store.imports == []


def test_a_blank_revision_is_a_422():
    client, store, _ = _client()
    r = client.post(
        "/graph/import/ossie",
        json={"document": DOC, "classification": "internal", "source_revision": "   "},
    )
    assert r.status_code == 422
    assert r.json()["detail"]["errors"][0]["path"] == "source_revision"
    assert store.imports == []


def test_malformed_and_non_object_bodies_are_counted_as_rejected():
    client, store, _ = _client()
    before = _count("rejected")
    bad_json = client.post(
        "/graph/import/ossie", content=b"{not json", headers={"content-type": "application/json"}
    )
    a_list = client.post("/graph/import/ossie", json=[DOC])
    assert bad_json.status_code == a_list.status_code == 422
    assert _count("rejected") == before + 2
    assert store.imports == []


def test_a_document_too_large_to_index_is_a_413():
    import asyncpg

    class _TooBig(_Store):
        async def import_ossie(self, **kwargs: Any) -> ImportOutcome:
            raise asyncpg.exceptions.ProgramLimitExceededError("string is too long for tsvector")

    client, _, _ = _client(_TooBig())
    r = client.post("/graph/import/ossie", json={"document": DOC, "classification": "internal"})
    assert r.status_code == 413
    assert r.json()["detail"]["code"] == "document_too_large"
