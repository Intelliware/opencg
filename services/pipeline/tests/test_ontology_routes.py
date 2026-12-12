"""Kinds, links and lineage routes: entitlement per role (add-domain-ontology)."""

from __future__ import annotations

from authfakes import FakeOpa, guarded_app
from fastapi.testclient import TestClient
from graphfakes import OntologyFakeStore
from opencg_pipeline.graph import ontology_routes, routes
from opencg_shared import openCGConfig

LEGAL_DENIED = {"confidential:legal"}


def _world() -> OntologyFakeStore:
    """`payments` (public + legal chunks), `falcon` (legal only), `ledger` (public).

    Kinds: `rail` induced from public chunks, `secret` induced from legal chunks.
    """
    store = OntologyFakeStore()
    store.add_entity("pub")
    store.add_entity("pub-doc")
    store.add_entity("legal", "confidential:legal")
    store.add_entity("legal-doc", "confidential:legal")
    store.add_concept("payments", "Payments API", source_entity_id="pub")
    store.add_source("payments", "pub")
    store.add_source("payments", "legal")
    store.add_concept("falcon", "Project Falcon", source_entity_id="legal")
    store.add_source("falcon", "legal")
    store.add_concept("ledger", "Ledger", source_entity_id="pub")
    store.add_source("ledger", "pub")
    store.add_kind("rail", "Payment rail", inputs=["pub"], definition="A way money moves")
    store.add_kind("secret", "Settlement codename", inputs=["legal"], definition="Legal only")
    return store


def _client(
    store: OntologyFakeStore | None = None,
    *,
    legal: bool = False,
    opa: FakeOpa | None = None,
) -> tuple[TestClient, OntologyFakeStore, FakeOpa]:
    opa = opa or FakeOpa(deny_classifications=set() if legal else LEGAL_DENIED)
    app = guarded_app(opa=opa)
    app.include_router(routes.router)
    app.include_router(ontology_routes.router)
    app.state.cfg = openCGConfig()
    store = store or _world()
    app.state.graph = store
    return TestClient(app), store, opa


def _deny_rows(client: TestClient) -> list[tuple]:
    return [r for r in client.app.state.audit_pool.rows if r[8] == "deny"]


# --- kinds ---------------------------------------------------------------------


def test_a_kind_induced_from_confidential_content_is_hidden_and_confirming_it_does_not_publish():
    client, store, _ = _client()
    names = [k["name"] for k in client.get("/graph/kinds").json()["items"]]
    assert names == ["Payment rail"]

    legal, _, _ = _client(store, legal=True)
    assert legal.post("/graph/kinds/secret/promote").status_code == 200
    assert store.kinds["secret"]["state"] == "confirmed"
    after = [k["name"] for k in client.get("/graph/kinds").json()["items"]]
    assert after == ["Payment rail"]


def test_a_public_concept_does_not_reveal_a_confidential_kind():
    store = _world()
    store.assign_kind("ledger", "secret", inputs=["pub"])
    client, _, _ = _client(store)
    ledger = next(
        c for c in client.get("/graph/concepts").json()["items"] if c["concept_id"] == "ledger"
    )
    assert ledger["kind_id"] is None

    legal, _, _ = _client(store, legal=True)
    ledger = next(
        c for c in legal.get("/graph/concepts").json()["items"] if c["concept_id"] == "ledger"
    )
    assert ledger["kind_id"] == "secret"


def test_an_assignment_derived_from_a_confidential_chunk_is_hidden():
    store = _world()
    store.assign_kind("payments", "rail", inputs=["pub", "legal"])
    client, _, _ = _client(store)
    body = client.get("/graph/concepts", params={"unkinded": "true"}).json()
    assert "payments" in {c["concept_id"] for c in body["items"]}
    assert client.get("/graph/concepts", params={"kind_id": "rail"}).json()["total"] == 0

    legal, _, _ = _client(store, legal=True)
    kinded = legal.get("/graph/concepts", params={"kind_id": "rail"}).json()
    assert [c["concept_id"] for c in kinded["items"]] == ["payments"]


def test_a_published_public_alias_shows_the_kind_without_its_confidential_text():
    store = _world()
    alias = store.add_label("secret", "alias", "Settlement batch", inputs=["pub"])
    client, _, _ = _client(store)
    assert client.get("/graph/kinds/secret").status_code == 404

    legal, _, _ = _client(store, legal=True)
    assert legal.post(f"/graph/kinds/secret/aliases/{alias}/promote").status_code == 200
    body = client.get("/graph/kinds/secret").json()
    assert body["name"] == "Settlement batch"
    assert body["definition"] is None and body["aliases"] == []


def test_candidate_aliases_wait_for_review_and_are_for_writers_only():
    store = _world()
    store.kinds["rail"]["state"] = "confirmed"
    label = store.add_label("rail", "alias", "Payment network", inputs=["pub"])
    writer, _, _ = _client(store)
    body = writer.get("/graph/kinds/rail").json()
    assert "Payment network" not in body["aliases"]
    assert body["candidate_aliases"] == [{"label_id": label, "value": "Payment network"}]

    reader_opa = FakeOpa(deny_classifications=LEGAL_DENIED, deny_actions={"graph.write"})
    reader, _, _ = _client(store, opa=reader_opa)
    assert reader.get("/graph/kinds/rail").json()["candidate_aliases"] is None


def test_editing_a_hidden_kind_looks_like_a_missing_kind_and_changes_nothing():
    client, store, _ = _client()
    hidden = client.patch("/graph/kinds/secret", json={"name": "Renamed"})
    missing = client.patch("/graph/kinds/no-such-kind", json={"name": "Renamed"})
    assert hidden.status_code == missing.status_code == 404
    assert hidden.json() == missing.json()
    assert not [c for c in store.calls if c[0] == "patch_kind"]
    assert [r[7] for r in _deny_rows(client)] == ["secret"]


def test_assigning_a_hidden_kind_is_rejected_as_unknown():
    client, store, _ = _client()
    response = client.patch("/graph/concepts/ledger", json={"kind_id": "secret"})
    assert response.status_code == 400
    assert response.json()["detail"] == "kind not found"
    assert not [c for c in store.calls if c[0] == "patch_concept"]


def test_one_entitlement_call_per_kind_read():
    client, _, opa = _client()
    client.get("/graph/kinds")
    assert len(opa.entitle_calls) == 1


# --- links ---------------------------------------------------------------------


def test_links_to_hidden_documents_and_unsupported_extraction_links_are_hidden():
    store = _world()
    store.add_link("to-pub", "payments", entity_id="pub-doc", origin="extraction", evidence=["pub"])
    store.add_link(
        "to-legal", "payments", entity_id="legal-doc", origin="extraction", evidence=["pub"]
    )
    store.add_link(
        "legal-ev",
        "payments",
        entity_id="pub-doc",
        origin="extraction",
        evidence=["legal"],
        link_type="documented_in",
    )
    store.add_link(
        "manual", "payments", target_iri="https://svc.example/pay", link_type="implemented_by"
    )
    client, _, _ = _client(store)
    body = client.get("/graph/concepts/payments/links").json()
    assert {i["link_id"] for i in body["items"]} == {"to-pub", "manual"}
    assert body["total"] == 2
    to_pub = next(i for i in body["items"] if i["link_id"] == "to-pub")
    assert to_pub["evidence_entity_ids"] == ["pub"]

    legal, _, _ = _client(store, legal=True)
    assert legal.get("/graph/concepts/payments/links").json()["total"] == 4


def test_links_of_a_hidden_concept_look_missing():
    client, _, _ = _client()
    assert client.get("/graph/concepts/falcon/links").status_code == 404
    assert client.get("/graph/concepts/nope/links").status_code == 404


def test_a_link_needs_exactly_one_target():
    client, store, _ = _client()
    both = client.post(
        "/graph/concepts/payments/links",
        json={"link_type": "implemented_by", "entity_id": "pub-doc", "target_iri": "https://x"},
    )
    neither = client.post("/graph/concepts/payments/links", json={"link_type": "implemented_by"})
    assert both.status_code == neither.status_code == 422
    assert not store.links


def test_admin_links_a_concept_to_an_external_service():
    client, store, _ = _client()
    response = client.post(
        "/graph/concepts/payments/links",
        json={"link_type": "implemented_by", "target_iri": "https://svc.example/pay"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["state"] == "confirmed" and body["entity_id"] is None
    assert ("link", body["link_id"]) in store.audit


def test_a_link_to_a_hidden_entity_is_rejected_as_unknown_and_audited():
    client, store, _ = _client()
    response = client.post(
        "/graph/concepts/payments/links",
        json={"link_type": "documented_in", "entity_id": "legal-doc"},
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "target entity not found"
    assert not store.links
    assert [r[7] for r in _deny_rows(client)] == ["legal-doc"]


def test_a_duplicate_link_is_a_conflict():
    client, _, _ = _client()
    body = {"link_type": "implemented_by", "target_iri": "https://svc.example/pay"}
    assert client.post("/graph/concepts/payments/links", json=body).status_code == 201
    assert client.post("/graph/concepts/payments/links", json=body).status_code == 409


# --- lineage -------------------------------------------------------------------


def test_lineage_withholds_rows_citing_unentitled_sources_without_a_trace():
    store = _world()
    store.add_provenance("concept", "payments", entity_ids=["pub"])
    store.add_provenance("concept", "payments", entity_ids=["legal"])
    client, _, _ = _client(store)
    body = client.get("/graph/lineage/concept/payments").json()
    assert [i["inputs"][0]["entity_id"] for i in body["items"]] == ["pub"]
    assert body["total"] == 1
    assert set(body) == {"target_kind", "target_id", "items", "total"}
    first = body["items"][0]
    assert first["inputs"][0]["source_uri"] == "git://repo/pub"
    assert first["inputs"][0]["source_revision"] == "r1"
    assert first["agent"].startswith("model:")
    assert "entity_exists" not in first["inputs"][0]

    legal, _, _ = _client(store, legal=True)
    assert legal.get("/graph/lineage/concept/payments").json()["total"] == 2


def test_an_old_confidential_classification_still_withholds_the_row():
    store = _world()
    store.add_provenance("concept", "ledger", entity_ids=["legal"])
    store.add_source("ledger", "legal")
    store.reclassify("legal", "public")
    client, _, _ = _client(store)
    assert client.get("/graph/lineage/concept/ledger").json()["items"] == []


def test_a_merge_naming_a_hidden_concept_and_its_earlier_rows_are_withheld():
    store = _world()
    store.add_provenance("concept", "falcon", entity_ids=["legal"])
    store.concepts["falcon"]["state"] = "tombstoned"
    store.add_provenance(
        "concept",
        "payments",
        "merge",
        entity_ids=["legal"],
        detail={
            "merged_ids": ["falcon"],
            "refs": [{"element_kind": "concept", "element_id": "falcon"}],
        },
    )
    store.add_provenance(
        "concept",
        "falcon",
        "merge",
        entity_ids=["legal"],
        detail={
            "into_id": "payments",
            "refs": [{"element_kind": "concept", "element_id": "payments"}],
        },
    )
    store.add_provenance("concept", "payments", entity_ids=["pub"])
    client, _, _ = _client(store)
    items = client.get("/graph/lineage/concept/payments").json()["items"]
    assert [i["activity"] for i in items] == ["extraction"]

    legal, _, _ = _client(store, legal=True)
    activities = [
        i["activity"] for i in legal.get("/graph/lineage/concept/payments").json()["items"]
    ]
    assert activities.count("merge") == 2 and activities.count("extraction") == 2
    via = [i for i in legal.get("/graph/lineage/concept/payments").json()["items"] if i["via"]]
    assert {v["via"]["element_id"] for v in via} == {"falcon"}


def test_lineage_of_a_hidden_target_looks_missing():
    client, _, _ = _client()
    hidden = client.get("/graph/lineage/concept/falcon")
    missing = client.get("/graph/lineage/concept/no-such")
    assert hidden.status_code == missing.status_code == 404
    assert client.get("/graph/lineage/kind/secret").status_code == 404


def test_lineage_is_one_entitlement_call():
    store = _world()
    store.add_provenance("concept", "payments", entity_ids=["pub"])
    client, _, opa = _client(store)
    client.get("/graph/lineage/concept/payments")
    assert len(opa.entitle_calls) == 1


def test_lineage_detail_drops_internal_label_ids():
    store = _world()
    store.add_provenance(
        "kind", "rail", "merge", detail={"merged_ids": [], "moved_label_ids": ["x"]}
    )
    client, _, _ = _client(store)
    items = client.get("/graph/lineage/kind/rail").json()["items"]
    merge = next(i for i in items if i["activity"] == "merge")
    assert "moved_label_ids" not in merge["detail"]


# --- name-match edges ----------------------------------------------------------


def _name_match_world() -> OntologyFakeStore:
    store = _world()
    store.add_entity("code-file")
    store.add_concept("sym", "settle_batch()", symbol_id="s1")
    store.add_source("sym", "code-file")
    store.add_edge(
        "nm",
        "payments",
        "sym",
        evidence=[("code-file", 0.5), ("legal", 0.5)],
        relationship_type="implemented_by",
    )
    for row in store.evidence:
        if row["edge_id"] == "nm":
            row["role"] = "symbol" if row["entity_id"] == "code-file" else "concept"
    store.vocab.add("implemented_by")
    return store


def test_a_name_match_through_a_confidential_alias_stays_hidden():
    client, _, _ = _client(_name_match_world())
    edges = client.get("/graph/edges").json()["items"]
    assert "nm" not in {e["edge_id"] for e in edges}

    legal, _, _ = _client(_name_match_world(), legal=True)
    assert "nm" in {e["edge_id"] for e in legal.get("/graph/edges").json()["items"]}


def test_a_name_match_with_both_roles_entitled_is_shown():
    store = _name_match_world()
    for row in store.evidence:
        if row["edge_id"] == "nm" and row["role"] == "concept":
            row.update(
                entity_id="pub",
                entity_content_hash=store.entities["pub"]["content_hash"],
                entity_classification="public",
            )
    client, _, _ = _client(store)
    assert "nm" in {e["edge_id"] for e in client.get("/graph/edges").json()["items"]}
