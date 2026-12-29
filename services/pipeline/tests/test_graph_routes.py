"""Graph routes: parameters, entitlement on every concept and edge route, and writes."""

from __future__ import annotations

from authfakes import FakeOpa, guarded_app
from fastapi.testclient import TestClient
from graphfakes import FakeGraphStore
from opencg_pipeline.graph import routes
from opencg_shared import EdgeListResponse, openCGConfig

LEGAL_DENIED = {"confidential:legal"}


def _world() -> FakeGraphStore:
    """Public "Payments API" -> "Ledger", legal-only "Project Falcon", and a legal-only edge.

    payments: public source + later legal source; ledger: public;
    falcon: legal only. Edges: e-pub (payments->ledger, public 0.6 + legal 0.9),
    e-legal (payments-mentions->ledger, legal only), e-falcon (falcon->ledger, legal).
    """
    store = FakeGraphStore()
    store.add_entity("pub")
    store.add_entity("ledger-doc")
    store.add_entity("legal", "confidential:legal")
    store.add_concept("payments", "Payments API", source_entity_id="pub")
    store.add_source("payments", "pub", description="Public REST API for payments")
    store.add_source("payments", "legal", description="Subject to the pending settlement")
    store.add_concept("ledger", "Ledger", source_entity_id="ledger-doc")
    store.add_source("ledger", "ledger-doc")
    store.add_concept("falcon", "Project Falcon", source_entity_id="legal")
    store.add_source("falcon", "legal")
    store.add_edge(
        "e-pub", "payments", "ledger", evidence=[("pub", 0.6), ("legal", 0.9)], state="confirmed"
    )
    store.add_edge(
        "e-legal",
        "payments",
        "ledger",
        evidence=[("legal", 0.8)],
        relationship_type="mentions",
        state="confirmed",
    )
    store.add_edge("e-falcon", "falcon", "ledger", evidence=[("legal", 0.7)], state="confirmed")
    return store


def _client(
    store: FakeGraphStore | None = None, *, legal: bool = False, opa: FakeOpa | None = None
) -> tuple[TestClient, FakeGraphStore, FakeOpa]:
    opa = opa or FakeOpa(deny_classifications=set() if legal else LEGAL_DENIED)
    app = guarded_app(opa=opa)
    app.include_router(routes.router)
    app.state.cfg = openCGConfig()
    store = store or _world()
    app.state.graph = store
    return TestClient(app), store, opa


def _deny_rows(client: TestClient) -> list[tuple]:
    return [r for r in client.app.state.audit_pool.rows if r[8] == "deny"]


# --- reads ---------------------------------------------------------------------


def test_list_vocabulary():
    client, _, _ = _client()
    response = client.get("/graph/vocab")
    assert response.status_code == 200
    assert response.json()["items"][0]["name"] == "depends_on"


def test_list_concepts_rejects_invalid_state():
    client, _, _ = _client()
    assert client.get("/graph/concepts", params={"state": "unknown"}).status_code == 400


def test_reader_does_not_see_legal_only_concepts():
    client, _, _ = _client()
    body = client.get("/graph/concepts").json()
    assert {item["concept_id"] for item in body["items"]} == {"payments", "ledger"}
    assert body["total"] == 2 and body["has_more"] is False

    legal, _, _ = _client(legal=True)
    assert legal.get("/graph/concepts").json()["total"] == 3


def test_admin_without_the_domain_role_gets_no_bypass():
    # The stub principal holds ["admin", "reader"]; OPA denies confidential:legal.
    client, _, opa = _client()
    names = [item["name"] for item in client.get("/graph/concepts").json()["items"]]
    assert "Project Falcon" not in names
    assert opa.entitle_calls[0]["principal"] == "local-dev"


def test_codename_search_with_only_hidden_matches_equals_no_match():
    client, _, _ = _client()
    falcon = client.get("/graph/concepts", params={"search": "falcon"})
    nothing = client.get("/graph/concepts", params={"search": "zzz-no-such-thing"})
    assert falcon.status_code == nothing.status_code == 200
    assert (
        falcon.json()
        == nothing.json()
        == {
            "items": [],
            "total": 0,
            "has_more": False,
            "limit": 50,
            "offset": 0,
        }
    )


def test_search_rechecks_the_projected_name():
    # Merged: the stored name is legal-only, the reader sees the public one.
    store = FakeGraphStore()
    store.add_entity("pub")
    store.add_entity("legal", "confidential:legal")
    store.add_concept("falcon", "Project Falcon")
    store.add_source("falcon", "legal")
    store.add_source("falcon", "pub", name="Payments API")
    client, _, _ = _client(store)

    assert client.get("/graph/concepts", params={"search": "falcon"}).json()["total"] == 0
    found = client.get("/graph/concepts", params={"search": "payments"}).json()
    assert [item["name"] for item in found["items"]] == ["Payments API"]


def test_total_counts_visible_rows_and_pages_over_them():
    store = FakeGraphStore()
    store.add_entity("pub")
    store.add_entity("legal", "confidential:legal")
    for i in range(5):
        store.add_concept(f"p{i}", f"Public {i}")
        store.add_source(f"p{i}", "pub")
        store.add_concept(f"h{i}", f"Hidden {i}")
        store.add_source(f"h{i}", "legal")
    client, _, _ = _client(store)

    first = client.get("/graph/concepts", params={"limit": 2}).json()
    assert first["total"] == 5 and first["has_more"] is True
    assert all(item["name"].startswith("Public") for item in first["items"])
    last = client.get("/graph/concepts", params={"limit": 2, "offset": 4}).json()
    assert len(last["items"]) == 1 and last["has_more"] is False


def test_list_reads_a_bounded_window(monkeypatch):
    client, store, _ = _client()
    client.app.state.cfg.graph.list_scan_limit = 1
    body = client.get("/graph/concepts").json()
    assert store.calls[0] == ("list_concepts", {"scan_limit": 1, "search": None})
    assert body["total"] <= 1


def test_concept_list_projects_each_row():
    client, _, _ = _client()
    item = next(
        i for i in client.get("/graph/concepts").json()["items"] if i["concept_id"] == "payments"
    )
    assert item["aliases"] == []
    assert "description" not in item and "owner_name" not in item


def test_detail_of_a_hidden_concept_equals_a_missing_one():
    client, _, _ = _client()
    hidden = client.get("/graph/concepts/falcon")
    missing = client.get("/graph/concepts/no-such-concept")
    assert hidden.status_code == missing.status_code == 404
    assert hidden.json() == missing.json()

    legal, _, _ = _client(legal=True)
    assert legal.get("/graph/concepts/falcon").json()["name"] == "Project Falcon"


def test_detail_projects_the_concept_and_its_neighbours():
    client, _, _ = _client()
    body = client.get("/graph/concepts/payments").json()
    assert body["description"] == "Public REST API for payments"
    neighbours = body["neighbours_confirmed"]
    assert [n["edge"]["edge_id"] for n in neighbours] == ["e-pub"]
    assert neighbours[0]["evidence_entity_ids"] == ["pub"]
    assert neighbours[0]["edge"]["confidence"] == 0.6

    ledger = client.get("/graph/concepts/ledger").json()
    peers = [n["peer"]["concept_id"] for n in ledger["neighbours_confirmed"]]
    assert peers == ["payments"]  # not falcon, not the legal-only edge


def _documented_world() -> FakeGraphStore:
    """_world() with titles, a parent document for the public chunk and spans."""
    store = FakeGraphStore()
    store.add_entity("handbook", title="Payments handbook")
    store.add_entity(
        "pub", title="Payments handbook (chunk 1)", parent="handbook", heading_path="API > Ledger"
    )
    store.add_entity("ledger-doc", title="Ledger notes")
    store.add_entity("legal", "confidential:legal", title="Settlement memo", parent="handbook")
    store.add_concept("payments", "Payments API", source_entity_id="pub")
    store.add_source("payments", "pub")
    store.add_source("payments", "legal")
    store.add_concept("ledger", "Ledger", source_entity_id="ledger-doc")
    store.add_source("ledger", "ledger-doc")
    store.add_edge(
        "e-pub",
        "payments",
        "ledger",
        evidence=[("pub", 0.6), ("legal", 0.9)],
        state="confirmed",
        spans={"pub": "posts to the ledger", "legal": "settlement terms"},
    )
    return store


def test_detail_lists_entitled_sources_with_their_documents():
    client, _, _ = _client(_documented_world())
    sources = client.get("/graph/concepts/payments").json()["sources"]
    assert sources == [
        {
            "entity_id": "pub",
            "title": "Payments handbook (chunk 1)",
            "document_id": "handbook",
            "document_title": "Payments handbook",
        }
    ]

    legal, _, _ = _client(_documented_world(), legal=True)
    ids = [s["entity_id"] for s in legal.get("/graph/concepts/payments").json()["sources"]]
    assert ids == ["legal", "pub"]  # most recent first


def test_a_parent_of_another_classification_is_not_named():
    client, _, _ = _client(_documented_world(), legal=True)
    sources = client.get("/graph/concepts/payments").json()["sources"]
    legal = next(s for s in sources if s["entity_id"] == "legal")
    # The memo's parent is public, the memo legal: the memo stands for itself.
    assert legal["document_id"] == "legal" and legal["document_title"] == "Settlement memo"


def test_neighbour_evidence_carries_entitled_spans_only():
    client, _, _ = _client(_documented_world())
    body = client.get("/graph/concepts/ledger").json()
    [neighbour] = body["neighbours_confirmed"]
    assert neighbour["evidence"] == [
        {
            "entity_id": "pub",
            "title": "Payments handbook (chunk 1)",
            "document_id": "handbook",
            "document_title": "Payments handbook",
            "source_uri": "git://repo/pub",
            "heading_path": "API > Ledger",
            "span": "posts to the ledger",
        }
    ]
    assert [e["entity_id"] for e in neighbour["evidence"]] == neighbour["evidence_entity_ids"]
    text = client.get("/graph/concepts/ledger").text
    assert "settlement terms" not in text and "Settlement memo" not in text

    legal, _, _ = _client(_documented_world(), legal=True)
    [neighbour] = legal.get("/graph/concepts/ledger").json()["neighbours_confirmed"]
    assert [e["span"] for e in neighbour["evidence"]] == ["settlement terms", "posts to the ledger"]
    assert [e["entity_id"] for e in neighbour["evidence"]] == neighbour["evidence_entity_ids"]


def test_edges_list_hides_legal_evidence_and_edges():
    client, _, _ = _client()
    body = client.get("/graph/edges").json()
    assert [item["edge_id"] for item in body["items"]] == ["e-pub"]
    assert body["items"][0]["evidence_entity_ids"] == ["pub"]
    assert body["items"][0]["confidence"] == 0.6
    assert body["total"] == 1 and body["has_more"] is False
    assert "legal" not in client.get("/graph/edges").text


def test_edges_list_rejects_invalid_state():
    client, _, _ = _client()
    assert client.get("/graph/edges", params={"state": "unknown"}).status_code == 400


def test_edges_list_rejects_an_invalid_sort_or_include():
    client, _, _ = _client()
    assert client.get("/graph/edges", params={"sort": "random"}).status_code == 400
    assert client.get("/graph/edges", params={"include": "everything"}).status_code == 400


def test_edge_items_name_and_describe_both_ends_from_entitled_sources():
    client, _, _ = _client()
    [item] = client.get("/graph/edges").json()["items"]
    assert item["from_concept_name"] == "Payments API"
    assert item["from_concept_description"] == "Public REST API for payments"
    assert item["to_concept_name"] == "Ledger"
    assert item["to_concept_description"] is None
    assert [e["entity_id"] for e in item["evidence"]] == item["evidence_entity_ids"] == ["pub"]
    assert "settlement" not in client.get("/graph/edges").text

    legal, _, _ = _client(legal=True)
    items = {i["edge_id"]: i for i in legal.get("/graph/edges").json()["items"]}
    assert items["e-falcon"]["from_concept_name"] == "Project Falcon"
    assert items["e-pub"]["from_concept_description"] == "Subject to the pending settlement"


def test_edge_items_use_the_projected_name_of_a_merged_concept():
    store = FakeGraphStore()
    store.add_entity("pub")
    store.add_entity("legal", "confidential:legal")
    store.add_concept("falcon", "Project Falcon")
    store.add_source("falcon", "legal")
    store.add_source("falcon", "pub", name="Payments API")
    store.add_concept("ledger", "Ledger")
    store.add_source("ledger", "pub")
    store.add_edge("e1", "falcon", "ledger", evidence=[("pub", 0.5)])
    client, _, _ = _client(store)

    [item] = client.get("/graph/edges").json()["items"]
    assert item["from_concept_name"] == "Payments API"
    assert "Falcon" not in client.get("/graph/edges").text


def _review_world() -> FakeGraphStore:
    """Candidates over two public documents and a legal-only one.

    Alpha guide (chunks a1, a2), Beta notes (b1), Zeta memo (z1, legal).
    e1 a2 0.9 depends_on; e2 a1 0.5 depends_on; e3 b1 0.7 + a2 0.4 mentions;
    e4 b1 0.8 mentions; e5 z1 0.95 depends_on (legal only);
    e6 b1 0.6 + z1 0.99 related_to.
    """
    store = FakeGraphStore()
    store.add_entity("alpha", title="Alpha guide")
    store.add_entity("a1", title="Alpha guide (1)", parent="alpha", chunk_index=0)
    store.add_entity("a2", title="Alpha guide (2)", parent="alpha", chunk_index=1)
    store.add_entity("beta", title="Beta notes")
    store.add_entity("b1", title="Beta notes (1)", parent="beta", chunk_index=0)
    store.add_entity("zeta", "confidential:legal", title="Zeta memo")
    store.add_entity("z1", "confidential:legal", title="Zeta memo (1)", parent="zeta")
    for concept in ("c1", "c2", "c3", "c4", "c5"):
        store.add_concept(concept, concept.upper())
        store.add_source(concept, "a1")
    store.add_edge("e1", "c1", "c2", evidence=[("a2", 0.9)])
    store.add_edge("e2", "c2", "c3", evidence=[("a1", 0.5)])
    store.add_edge(
        "e3", "c3", "c4", evidence=[("b1", 0.7), ("a2", 0.4)], relationship_type="mentions"
    )
    store.add_edge("e4", "c4", "c5", evidence=[("b1", 0.8)], relationship_type="mentions")
    store.add_edge("e5", "c1", "c5", evidence=[("z1", 0.95)])
    store.add_edge(
        "e6", "c2", "c5", evidence=[("b1", 0.6), ("z1", 0.99)], relationship_type="related_to"
    )
    return store


def _edge_ids(client: TestClient, **params: str) -> list[str]:
    return [i["edge_id"] for i in client.get("/graph/edges", params=params).json()["items"]]


def test_edges_list_sorts_by_document_then_position_then_confidence():
    client, _, _ = _client(_review_world())
    assert _edge_ids(client, sort="document") == ["e2", "e1", "e3", "e4", "e6"]
    # The default stays confidence, from entitled evidence only (e6 is 0.6, not 0.99).
    assert _edge_ids(client) == ["e1", "e4", "e3", "e6", "e2"]
    assert _edge_ids(client, sort="type") == ["e1", "e2", "e4", "e3", "e6"]

    legal, _, _ = _client(_review_world(), legal=True)
    assert _edge_ids(legal, sort="document") == ["e2", "e1", "e3", "e6", "e4", "e5"]


def test_edges_list_newest_sort_reads_the_newest_window():
    client, store, _ = _client(_review_world())
    assert _edge_ids(client, sort="newest") == ["e6", "e4", "e3", "e2", "e1"]
    assert store.calls[0][1]["newest_first"] is True


def test_edges_list_filters_by_document_type_and_extractor():
    client, store, _ = _client(_review_world())
    assert sorted(_edge_ids(client, document_id="beta")) == ["e3", "e4", "e6"]
    assert store.calls[0][1]["document_id"] == "beta"
    assert sorted(_edge_ids(client, type="mentions")) == ["e3", "e4"]
    assert sorted(_edge_ids(client, extractor_version="ev-b1")) == ["e4", "e6"]
    assert _edge_ids(client, document_id="beta", type="mentions", sort="document") == ["e3", "e4"]


def test_a_document_filter_on_a_hidden_document_equals_an_unknown_one():
    client, _, _ = _client(_review_world())
    hidden = client.get("/graph/edges", params={"document_id": "zeta", "include": "facets"})
    unknown = client.get("/graph/edges", params={"document_id": "nope", "include": "facets"})
    assert hidden.json() == unknown.json()
    assert hidden.json()["total"] == 0


def test_edge_facets_count_each_filter_over_the_others():
    client, store, _ = _client(_review_world())
    body = client.get("/graph/edges", params={"include": "facets"}).json()
    assert EdgeListResponse.model_validate(body).total == 5
    assert body["facets"] == {
        "types": [
            {"value": "depends_on", "count": 2},
            {"value": "mentions", "count": 2},
            {"value": "related_to", "count": 1},
        ],
        "documents": [
            {"value": "alpha", "title": "Alpha guide", "count": 3, "grouped": 3},
            {"value": "beta", "title": "Beta notes", "count": 3, "grouped": 2},
        ],
        "extractors": [
            {"value": "ev-a1", "count": 1},
            {"value": "ev-a2", "count": 2},
            {"value": "ev-b1", "count": 2},
        ],
        "confidence_min": 0.5,
        "confidence_max": 0.9,
    }

    filtered = client.get("/graph/edges", params={"include": "facets", "type": "mentions"}).json()
    # Facets don't narrow the window, so the type facet still lists every type.
    scans = [args for name, args in store.calls if name == "list_edges"]
    assert scans[-1]["relationship_type"] is None and scans[-1]["document_id"] is None
    assert [i["edge_id"] for i in filtered["items"]] == ["e4", "e3"]
    facets = filtered["facets"]
    assert facets["types"] == body["facets"]["types"]
    assert facets["documents"] == [
        {"value": "alpha", "title": "Alpha guide", "count": 1, "grouped": 1},
        {"value": "beta", "title": "Beta notes", "count": 2, "grouped": 1},
    ]
    assert (facets["confidence_min"], facets["confidence_max"]) == (0.7, 0.8)


def test_edge_facets_never_reveal_hidden_evidence():
    client, _, _ = _client(_review_world())
    text = client.get("/graph/edges", params={"include": "facets"}).text
    assert "Zeta" not in text and "zeta" not in text and "ev-z1" not in text and "0.99" not in text

    legal, _, _ = _client(_review_world(), legal=True)
    facets = legal.get("/graph/edges", params={"include": "facets"}).json()["facets"]
    assert facets["documents"][-1] == {
        "value": "zeta",
        "title": "Zeta memo",
        "count": 2,
        "grouped": 1,
    }
    assert facets["confidence_max"] == 0.99


def test_traverse_parameters_and_caps():
    client, _, _ = _client()
    assert client.get("/graph/traverse", params={"concept_id": "c1", "depth": 5}).status_code == 422
    assert (
        client.get("/graph/traverse", params={"concept_id": "c1", "limit": 201}).status_code == 422
    )
    missing = client.get("/graph/traverse", params={"concept_id": "missing"})
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "concept_not_found"


def test_traverse_projects_nodes_and_edges():
    client, _, _ = _client()
    body = client.get("/graph/traverse", params={"concept_id": "ledger"}).json()
    assert {n["concept_id"] for n in body["nodes"]} == {"ledger", "payments"}
    assert [e["edge_id"] for e in body["edges"]] == ["e-pub"]


def test_hidden_concept_does_not_bridge():
    store = FakeGraphStore()
    store.add_entity("pub")
    store.add_entity("legal", "confidential:legal")
    for cid, entity in (("a", "pub"), ("h", "legal"), ("b", "pub")):
        store.add_concept(cid, cid.upper())
        store.add_source(cid, entity)
    store.add_edge("ah", "a", "h", evidence=[("pub", 0.9)], state="confirmed")
    store.add_edge("hb", "h", "b", evidence=[("pub", 0.9)], state="confirmed")
    client, _, _ = _client(store)

    body = client.get("/graph/traverse", params={"concept_id": "a", "depth": 2}).json()
    assert [n["concept_id"] for n in body["nodes"]] == ["a"]
    assert body["edges"] == []


def test_traverse_from_a_hidden_concept_equals_a_missing_one():
    client, _, _ = _client()
    hidden = client.get("/graph/traverse", params={"concept_id": "falcon"})
    missing = client.get("/graph/traverse", params={"concept_id": "nope"})
    assert hidden.status_code == missing.status_code == 404
    assert hidden.json()["detail"] == {"code": "concept_not_found", "concept_id": "falcon"}
    assert missing.json()["detail"] == {"code": "concept_not_found", "concept_id": "nope"}


def test_unknown_type_gives_the_same_400_for_hidden_and_missing_starts():
    client, _, _ = _client()
    hidden = client.get("/graph/traverse", params={"concept_id": "falcon", "types": "bogus"})
    missing = client.get("/graph/traverse", params={"concept_id": "nope", "types": "bogus"})
    assert hidden.status_code == missing.status_code == 400
    assert hidden.json() == missing.json()


def test_one_opa_call_per_read():
    client, _, opa = _client()
    client.get("/graph/traverse", params={"concept_id": "ledger"})
    client.get("/graph/concepts/payments")
    client.get("/graph/edges")
    assert len(opa.entitle_calls) == 3


def test_graph_reads_fail_closed_with_the_generic_body():
    client, _, _ = _client(opa=FakeOpa(entitle_unavailable=True))
    for path, params in (
        ("/graph/concepts", {}),
        ("/graph/concepts/payments", {}),
        ("/graph/edges", {}),
        ("/graph/traverse", {"concept_id": "ledger"}),
    ):
        resp = client.get(path, params=params)
        assert resp.status_code == 503, path
        assert resp.json()["detail"] == {
            "code": "policy_unavailable",
            "message": "access policy unavailable",
        }


def test_opa_down_blocks_graph_reads_at_the_guard_with_the_generic_body():
    client, _, _ = _client(opa=FakeOpa(unavailable=True))
    resp = client.get("/graph/concepts")
    assert resp.status_code == 503
    assert resp.json()["detail"]["message"] == "access policy unavailable"


# --- writes --------------------------------------------------------------------


def test_transitions_accept_missing_body_and_return_the_projection():
    client, store, _ = _client()
    response = client.post("/graph/concepts/payments/promote")
    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "confirmed"
    # Same projection a GET by this caller returns, never the stored row.
    assert body["description"] == "Public REST API for payments"
    assert "owner_name" not in body

    response = client.post("/graph/edges/e-pub/demote")
    assert response.status_code == 200
    assert response.json()["evidence_entity_ids"] == ["pub"]
    assert response.json()["confidence"] == 0.6


def test_promoting_a_hidden_edge_looks_missing_and_is_audited():
    client, store, _ = _client()
    hidden = client.post("/graph/edges/e-legal/promote", json={"reason": "x"})
    missing = client.post("/graph/edges/no-such-edge/promote", json={"reason": "x"})

    assert hidden.status_code == missing.status_code == 404
    assert hidden.json() == missing.json()
    assert store.edges["e-legal"]["state"] == "confirmed"
    assert store.audit == [] and store.writes() == []
    deny = _deny_rows(client)
    assert len(deny) == 1
    row = deny[0]
    # (correlation_id, service, principal, roles, tenant, auth_method, action,
    #  resource, decision, reason, policy_package, policy_revision)
    assert row[2] == "local-dev"
    assert row[6:] == (
        "graph.write",
        "e-legal",
        "deny",
        "item_not_entitled",
        "opencg.entitlement",
        "rev-test",
    )
    # The guard's pending allow row is not written for the refused action.
    assert not [r for r in client.app.state.audit_pool.rows if r[8] == "allow"]


def test_hidden_concept_writes_look_missing_and_change_nothing():
    for method, path, body in (
        ("post", "/graph/concepts/{id}/promote", None),
        ("post", "/graph/concepts/{id}/demote", None),
        ("delete", "/graph/concepts/{id}", None),
        ("patch", "/graph/concepts/{id}", {"description": "leak"}),
    ):
        client, store, _ = _client()
        kwargs = {"json": body} if body else {}
        hidden = getattr(client, method)(path.format(id="falcon"), **kwargs)
        missing = getattr(client, method)(path.format(id="nope"), **kwargs)
        assert hidden.status_code == missing.status_code == 404, path
        assert hidden.json() == missing.json()
        assert store.writes() == [] and store.audit == []
        assert [r[7] for r in _deny_rows(client)] == ["falcon"]


def test_patch_validates_the_body_before_looking_up_the_target():
    client, _, _ = _client()
    hidden = client.patch("/graph/concepts/falcon", json={"reason": "only a reason"})
    missing = client.patch("/graph/concepts/nope", json={"reason": "only a reason"})
    assert hidden.status_code == missing.status_code == 400
    assert hidden.json() == missing.json()
    assert _deny_rows(client) == []


def test_owner_set_description_reaches_partial_viewers():
    admin, store, _ = _client(legal=True)
    response = admin.patch(
        "/graph/concepts/payments", json={"description": "Payments platform API"}
    )
    assert response.status_code == 200
    reader, _, _ = _client(store)
    assert reader.get("/graph/concepts/payments").json()["description"] == "Payments platform API"


def test_merge_with_a_hidden_from_id_equals_a_missing_one():
    client, store, _ = _client()
    hidden = client.post(
        "/graph/concepts/merge", json={"into_id": "payments", "from_ids": ["ledger", "falcon"]}
    )
    missing = client.post(
        "/graph/concepts/merge", json={"into_id": "payments", "from_ids": ["ledger", "nope"]}
    )
    assert hidden.status_code == missing.status_code == 400
    assert hidden.json() == missing.json()
    assert store.writes() == [] and store.concepts["ledger"]["state"] == "candidate"
    # The deny row names the hidden member, not the route's target.
    assert [r[7] for r in _deny_rows(client)] == ["falcon"]


def test_merge_into_a_hidden_target_equals_a_missing_one():
    client, store, _ = _client()
    hidden = client.post(
        "/graph/concepts/merge", json={"into_id": "falcon", "from_ids": ["ledger"]}
    )
    missing = client.post("/graph/concepts/merge", json={"into_id": "nope", "from_ids": ["ledger"]})
    assert hidden.status_code == missing.status_code == 404
    assert hidden.json() == missing.json()
    assert store.writes() == []
    assert [r[7] for r in _deny_rows(client)] == ["falcon"]


def test_merge_moves_sources_and_returns_the_projection():
    store = _world()
    store.add_entity("pub2")
    store.add_concept("pay2", "Payments")
    store.add_source("pay2", "pub2", aliases=["payments svc"])
    client, store, _ = _client(store)

    response = client.post(
        "/graph/concepts/merge", json={"into_id": "payments", "from_ids": ["pay2"]}
    )
    assert response.status_code == 200
    assert "payments svc" in response.json()["aliases"]
    assert {s["entity_id"] for s in store.sources if s["concept_id"] == "payments"} == {
        "pub",
        "legal",
        "pub2",
    }
    assert not [s for s in store.sources if s["concept_id"] == "pay2"]


def test_merge_does_not_expose_a_legal_only_targets_name():
    store = _world()
    store.add_entity("pub2")
    store.add_concept("pay2", "Payments platform")
    store.add_source("pay2", "pub2")
    admin, store, _ = _client(store, legal=True)
    assert (
        admin.post(
            "/graph/concepts/merge", json={"into_id": "falcon", "from_ids": ["pay2"]}
        ).status_code
        == 200
    )

    reader, _, _ = _client(store)
    assert reader.get("/graph/concepts/falcon").json()["name"] == "Payments platform"
    legal, _, _ = _client(store, legal=True)
    assert legal.get("/graph/concepts/falcon").json()["name"] == "Project Falcon"


def test_merge_requires_another_concept():
    client, _, _ = _client()
    response = client.post(
        "/graph/concepts/merge", json={"into_id": "payments", "from_ids": ["payments"]}
    )
    assert response.status_code == 400


def test_repointing_an_edge_at_a_hidden_concept_equals_a_missing_one():
    client, store, _ = _client()
    hidden = client.patch("/graph/edges/e-pub", json={"to_concept_id": "falcon"})
    missing = client.patch("/graph/edges/e-pub", json={"to_concept_id": "nope"})
    assert hidden.status_code == missing.status_code == 400
    assert hidden.json() == missing.json()
    assert store.edges["e-pub"]["to_concept_id"] == "ledger"
    assert store.writes() == []
    assert [r[7] for r in _deny_rows(client)] == ["falcon"]


def test_edge_patch_validates_type_before_the_target():
    client, _, _ = _client()
    hidden = client.patch("/graph/edges/e-legal", json={"type": "bogus"})
    missing = client.patch("/graph/edges/nope", json={"type": "bogus"})
    assert hidden.status_code == missing.status_code == 400
    assert hidden.json() == missing.json()


def test_edge_patch_returns_the_projection():
    client, store, _ = _client()
    response = client.patch("/graph/edges/e-pub", json={"type": "related_to"})
    assert response.status_code == 200
    assert response.json()["type"] == "related_to"
    assert response.json()["evidence_entity_ids"] == ["pub"]


def test_promoting_a_mixed_source_concept_returns_what_a_get_returns():
    client, _, _ = _client()
    promoted = client.post("/graph/concepts/payments/promote").json()
    fetched = client.get("/graph/concepts/payments").json()
    for key in ("name", "description", "aliases", "symbol_id", "source_entity_id"):
        assert promoted[key] == fetched[key]


def test_vocabulary_crud_is_not_entitled():
    client, store, opa = _client()
    response = client.post(
        "/graph/vocab", json={"name": "compatible_with", "description": "c", "directed": False}
    )
    assert response.status_code == 201
    response = client.patch("/graph/vocab/compatible_with", json={"description": "updated"})
    assert response.json()["description"] == "updated"
    response = client.post("/graph/vocab/compatible_with/deprecate", json={"reason": "unused"})
    assert response.json()["deprecated_at"] is not None
    assert opa.entitle_calls == []
