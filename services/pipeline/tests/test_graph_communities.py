"""Community reads: the caller's connected view, view IDs, labels, summary gating,
the list window, traversal's bounded second decision, disabled reads and fail-closed
behaviour (add-graph-communities, design D5 to D7, D9, D11)."""

from __future__ import annotations

import uuid

from authfakes import FakeOpa, guarded_app
from fastapi.testclient import TestClient
from graphfakes import FakeCommunityStore
from opencg_pipeline.graph import community_routes, routes
from opencg_pipeline.graph.communities import COMMUNITY_VIEW_NAMESPACE
from opencg_shared import openCGConfig

READER = {"confidential:legal", "confidential:payments"}
LEGAL = {"confidential:payments"}  # the domain persona: holds the legal role


def _store() -> FakeCommunityStore:
    store = FakeCommunityStore()
    for e in ("pub-a", "pub-b", "pub-c", "pub-d", "pub-e"):
        store.add_entity(e)
    store.add_entity("legal", "confidential:legal")
    store.add_entity("pay", "confidential:payments")
    store.add_run()
    return store


def _concept(store: FakeCommunityStore, cid: str, name: str, *entities: str, **kw) -> None:
    store.add_concept(cid, name, state=kw.pop("state", "confirmed"), **kw)
    for e in entities:
        store.add_source(cid, e)


def _edge(store: FakeCommunityStore, eid: str, a: str, b: str, *evidence: str) -> None:
    store.add_edge(eid, a, b, evidence=[(e, 0.8) for e in evidence], state="confirmed")


def _client(store, *, deny=READER, opa=None, summaries=False, enabled=True, **cfg):
    opa = opa or FakeOpa(deny_classifications=set(deny))
    app = guarded_app(opa=opa)
    app.include_router(routes.router)
    app.include_router(community_routes.router)
    config = openCGConfig()
    config.graph.communities.enabled = enabled
    config.graph.communities.summaries.enabled = summaries
    for key, value in cfg.items():
        setattr(config.graph.communities, key, value)
    app.state.cfg = config
    app.state.graph = store
    return TestClient(app), opa


def _bridge_world() -> FakeCommunityStore:
    """A, B internal; X legal-only. Stored community S = {A, X, B}, joined A-X-B only."""
    store = _store()
    _concept(store, "a", "Alpha", "pub-a")
    _concept(store, "b", "Beta", "pub-b")
    _concept(store, "x", "Falcon", "legal")
    _edge(store, "ax", "a", "x", "legal")
    _edge(store, "xb", "x", "b", "legal")
    store.add_community("s1", ["a", "x", "b"])
    return store


# --- the connected view -------------------------------------------------------


def test_hidden_member_is_never_listed():
    store = _store()
    _concept(store, "a", "Alpha", "pub-a")
    _concept(store, "b", "Beta", "pub-b")
    _concept(store, "x", "Falcon", "legal")
    _edge(store, "ab", "a", "b", "pub-a")
    _edge(store, "bx", "b", "x", "legal")
    store.add_community("s1", ["a", "b", "x"])
    client, _ = _client(store)
    listed = client.get("/graph/communities")
    detail = client.get("/graph/concepts/a/community")
    for response in (listed, detail):
        assert response.status_code == 200
        assert '"x"' not in response.text and "Falcon" not in response.text
    assert listed.json()["items"][0]["member_ids"] == ["a", "b"]
    assert {n["concept_id"] for n in detail.json()["community"]["nodes"]} == {"a", "b"}
    assert [e["edge_id"] for e in detail.json()["community"]["edges"]] == ["ab"]


def test_concepts_joined_only_through_a_hidden_one_are_not_grouped():
    store = _bridge_world()
    reader, _ = _client(store)
    assert reader.get("/graph/communities").json()["items"] == []
    alone = reader.get("/graph/concepts/a/community")
    assert alone.status_code == 200 and alone.json() == {"community": None}
    legal, _ = _client(store, deny=LEGAL)
    items = legal.get("/graph/communities").json()["items"]
    assert [sorted(i["member_ids"]) for i in items] == [["a", "b", "x"]]


def test_non_confirmed_members_drop_out_before_components():
    store = _bridge_world()
    store.concepts["x"]["state"] = "candidate"
    legal, _ = _client(store, deny=LEGAL)
    assert legal.get("/graph/communities").json()["items"] == []


def test_view_ids_of_pieces_are_unlinkable():
    store = _store()
    for cid, name, e in [("a", "A", "pub-a"), ("b", "B", "pub-b"), ("c", "C", "pub-c")]:
        _concept(store, cid, name, e)
    _concept(store, "d", "D", "pub-d")
    _concept(store, "x", "X", "legal")
    _edge(store, "ab", "a", "b", "pub-a")
    _edge(store, "bx", "b", "x", "legal")
    _edge(store, "xc", "x", "c", "legal")
    _edge(store, "cd", "c", "d", "pub-c")
    stored_id = "3f2a9c1e-0000-4000-8000-000000000001"
    store.add_community(stored_id, ["a", "b", "x", "c", "d"])
    client, _ = _client(store)
    items = client.get("/graph/communities").json()["items"]
    ids = [i["id"] for i in items]
    assert len(ids) == 2 and ids[0] != ids[1]
    for view_id in ids:
        assert view_id != stored_id and stored_id[:8] not in view_id
    expected = str(uuid.uuid5(COMMUNITY_VIEW_NAMESPACE, f"{stored_id}|a,b"))
    assert expected in ids


def test_label_uses_the_projected_name_by_degree():
    store = _store()
    store.add_concept("m", "Secret Name", state="confirmed")
    store.add_source("m", "legal", name="Secret Name")
    store.add_source("m", "pub-a", name="Public Name")
    _concept(store, "b", "Beta", "pub-b")
    _concept(store, "c", "Gamma", "pub-c")
    _concept(store, "d", "Delta", "pub-d")
    _edge(store, "mb", "m", "b", "pub-a")
    _edge(store, "mc", "m", "c", "pub-a")
    _edge(store, "md", "m", "d", "pub-a")
    store.add_community("s1", ["m", "b", "c", "d"])
    client, _ = _client(store)
    body = client.get("/graph/communities").json()
    assert body["items"][0]["label"] == "Public Name · Beta · Delta"
    assert "Secret Name" not in client.get("/graph/concepts/m/community").text


# --- summaries ------------------------------------------------------------------


def _summary_world(**summary_kw) -> FakeCommunityStore:
    """A-B-C internal triangle-free chain; summary sources are every member's source."""
    store = _store()
    _concept(store, "a", "Alpha", "pub-a")
    _concept(store, "b", "Beta", "pub-b")
    _concept(store, "c", "Gamma", "pub-c")
    _edge(store, "ab", "a", "b", "pub-a")  # pub-a is both a contribution and evidence
    _edge(store, "bc", "b", "c", "pub-b")
    sources = summary_kw.pop("sources", ["pub-a", "pub-b", "pub-c", "pub-a", "pub-b"])
    store.add_community("s1", ["a", "b", "c"], summary="They belong together.", sources=sources)
    return store


def _summary(client) -> str | None:
    items = client.get("/graph/communities").json()["items"]
    return items[0]["summary"] if items else None


def test_summary_shown_when_every_member_and_source_is_visible():
    store = _summary_world()
    assert store.communities["s1"]["summary"]["source_count"] == 3  # deduplicated
    client, _ = _client(store, summaries=True)
    assert _summary(client) == "They belong together."
    assert client.get("/graph/concepts/a/community").json()["community"]["summary"] == (
        "They belong together."
    )


def test_summaries_disabled_hide_a_stored_summary():
    client, _ = _client(_summary_world(), summaries=False)
    assert _summary(client) is None


def test_one_hidden_source_hides_the_summary_with_no_flag():
    store = _summary_world(sources=["pub-a", "pub-b", "pub-c", "pay"])
    reader, _ = _client(store, summaries=True)
    item = reader.get("/graph/communities").json()["items"][0]
    assert item["summary"] is None and set(item) == {"id", "label", "size", "member_ids", "summary"}
    everyone, _ = _client(store, deny=set(), summaries=True)
    assert _summary(everyone) == "They belong together."


def test_a_changed_source_hash_hides_the_summary_from_everyone():
    store = _summary_world()
    store.entities["pub-c"]["content_hash"] = "h2"
    store.sources = [
        {**s, "entity_content_hash": "h2"} if s["entity_id"] == "pub-c" else s
        for s in store.sources
    ]
    client, _ = _client(store, deny=set(), summaries=True)
    assert _summary(client) is None


def test_a_null_classification_compares_as_recorded():
    store = _summary_world()
    store.entities["pub-c"]["classification"] = None
    store.communities["s1"]["summary"]["sources"][2]["entity_classification"] = ""
    store.sources = [
        {**s, "entity_classification": None} if s["entity_id"] == "pub-c" else s
        for s in store.sources
    ]
    client, _ = _client(store, deny=set(), summaries=True)
    assert _summary(client) == "They belong together."


def test_a_partial_view_hides_the_summary():
    store = _summary_world()
    _concept(store, "x", "Falcon", "legal")
    _edge(store, "cx", "c", "x", "legal")
    store.add_community(
        "s1", ["a", "b", "c", "x"], summary="All four.", sources=["pub-a", "pub-b", "pub-c"]
    )
    reader, _ = _client(store, summaries=True)
    assert _summary(reader) is None
    legal, _ = _client(store, deny=LEGAL, summaries=True)
    assert _summary(legal) == "All four."


def test_a_demoted_or_tombstoned_confidential_member_hides_the_summary():
    for state in ("candidate", "tombstoned"):
        store = _summary_world()
        _concept(store, "x", "Falcon", "legal")
        _edge(store, "cx", "c", "x", "legal")
        store.add_community(
            "s1", ["a", "b", "c", "x"], summary="All four.", sources=["pub-a", "pub-b", "legal"]
        )
        store.concepts["x"]["state"] = state
        for deny in (READER, LEGAL):
            client, _ = _client(store, deny=deny, summaries=True)
            assert _summary(client) is None, (state, deny)


def test_an_owner_set_member_with_only_hidden_sources_hides_the_summary():
    store = _summary_world()
    _concept(store, "x", "Internal", "legal", owner_name="Owner Name", owner_description="d")
    _edge(store, "cx", "c", "x", "pub-c")
    store.add_community(
        "s1",
        ["a", "b", "c", "x"],
        summary="All four.",
        sources=["pub-a", "pub-b", "pub-c", "legal"],
    )
    reader, _ = _client(store, summaries=True)
    assert _summary(reader) is None
    assert "Owner Name" not in reader.get("/graph/communities").text


def test_a_deleted_source_entity_hides_the_summary():
    store = _summary_world()
    del store.entities["pub-c"]
    store.sources = [s for s in store.sources if s["entity_id"] != "pub-c"]
    store.add_source("c", "pub-d")
    client, _ = _client(store, deny=set(), summaries=True)
    assert _summary(client) is None


def test_visible_names_over_hidden_edge_evidence_hide_the_summary():
    store = _summary_world()
    _edge(store, "ac", "a", "c", "legal")
    store.add_community(
        "s1", ["a", "b", "c"], summary="Triangle.", sources=["pub-a", "pub-b", "pub-c", "legal"]
    )
    reader, _ = _client(store, summaries=True)
    items = reader.get("/graph/communities").json()["items"]
    assert sorted(items[0]["member_ids"]) == ["a", "b", "c"] and items[0]["summary"] is None
    legal, _ = _client(store, deny=LEGAL, summaries=True)
    assert _summary(legal) == "Triangle."


# --- the list route ---------------------------------------------------------------


def _pq_world(hidden: int) -> FakeCommunityStore:
    store = _store()
    for prefix, stored in (("p", "c-p"), ("q", "c-q")):
        ids = [f"{prefix}{i}" for i in range(3)]
        for i, cid in enumerate(ids):
            _concept(store, cid, f"{prefix.upper()}{i}", "pub-a")
        _edge(store, f"{prefix}01", ids[0], ids[1], "pub-a")
        _edge(store, f"{prefix}12", ids[1], ids[2], "pub-a")
        members = list(ids)
        if prefix == "p":
            for h in range(hidden):
                _concept(store, f"ph{h}", f"Hidden {h}", "legal")
                _edge(store, f"phe{h}", "p0", f"ph{h}", "legal")
                members.append(f"ph{h}")
        store.add_community(stored, members)
    return store


def test_hidden_members_shape_neither_order_presence_nor_has_more():
    for limit in (1, 2):
        with_hidden, _ = _client(_pq_world(hidden=40))
        without, _ = _client(_pq_world(hidden=0))
        a = with_hidden.get("/graph/communities", params={"limit": limit}).json()
        b = without.get("/graph/communities", params={"limit": limit}).json()
        assert [i["id"] for i in a["items"]] == [i["id"] for i in b["items"]]
        assert a["has_more"] == b["has_more"] == (limit == 1)
        assert all(i["size"] == 3 for i in a["items"])


def test_list_has_no_totals_and_reports_the_run():
    client, _ = _client(_pq_world(hidden=0))
    body = client.get("/graph/communities").json()
    assert set(body) == {"items", "has_more", "run"}
    assert body["run"]["finished_at"].startswith("2026-12-01")


def test_list_scans_a_fixed_window_of_stored_communities():
    client, _ = _client(_pq_world(hidden=0), list_scan_communities=1)
    items = client.get("/graph/communities").json()["items"]
    assert [sorted(i["member_ids"]) for i in items] == [["p0", "p1", "p2"]]


def test_no_run_gives_an_empty_list():
    store = _pq_world(hidden=0)
    store.run = None
    client, opa = _client(store)
    assert client.get("/graph/communities").json() == {"items": [], "has_more": False, "run": None}
    assert len(opa.entitle_calls) == 1


# --- the concept-community route -----------------------------------------------


def test_hidden_or_missing_concept_gets_the_concept_detail_404():
    client, _ = _client(_bridge_world())
    hidden = client.get("/graph/concepts/x/community")
    missing = client.get("/graph/concepts/nope/community")
    detail_missing = client.get("/graph/concepts/nope")
    assert hidden.status_code == missing.status_code == 404
    assert hidden.content == missing.content == detail_missing.content


def test_concept_detail_carries_its_view_community():
    store = _pq_world(hidden=5)
    client, opa = _client(store)
    body = client.get("/graph/concepts/p1").json()
    assert body["community"]["size"] == 3 and body["community_id"] == body["community"]["id"]
    assert len(opa.entitle_calls) == 1


# --- traversal ----------------------------------------------------------------------


def test_traverse_nodes_carry_view_ids_and_one_bounded_second_decision():
    client, opa = _client(_pq_world(hidden=3))
    body = client.get("/graph/traverse", params={"concept_id": "p0"}).json()
    ids = {n["concept_id"]: n["community_id"] for n in body["nodes"]}
    assert set(ids) == {"p0", "p1", "p2"} and len(set(ids.values())) == 1
    assert body["communities"] == [
        {"id": ids["p0"], "label": body["communities"][0]["label"], "size": 3}
    ]
    assert len(opa.entitle_calls) == 2


def test_hidden_candidates_do_not_choose_traversal_communities():
    # cap 1. Returned: a, b (stored s-ab) and c (stored s-c). Hidden candidates
    # x1..x3 also sit in s-c; counted, they would pick s-c.
    store = _store()
    for cid in ("a", "b", "c", "d"):
        _concept(store, cid, cid.upper(), "pub-a")
    _edge(store, "ab", "a", "b", "pub-a")
    _edge(store, "bc", "b", "c", "pub-a")
    _edge(store, "cd", "c", "d", "pub-a")
    for i in range(3):
        _concept(store, f"x{i}", f"X{i}", "legal")
        _edge(store, f"cx{i}", "c", f"x{i}", "legal")
    store.add_community("s-ab", ["a", "b"])
    store.add_community("s-c", ["c", "d", "x0", "x1", "x2"])
    client, _ = _client(store, traverse_community_cap=1)
    body = client.get("/graph/traverse", params={"concept_id": "a", "depth": 1}).json()
    ids = {n["concept_id"]: n["community_id"] for n in body["nodes"]}
    assert set(ids) == {"a", "b"} and ids["a"] is not None
    body = client.get("/graph/traverse", params={"concept_id": "b", "depth": 2}).json()
    ids = {n["concept_id"]: n["community_id"] for n in body["nodes"]}
    assert ids["a"] is not None and ids["c"] is None and ids["d"] is None
    assert len(body["communities"]) == 1
    loaded = [c for c in store.calls if c[0] == "load_communities"]
    assert loaded[-1][1]["community_ids"] == ["s-ab"]


def test_a_community_with_many_hidden_members_does_not_evict_another():
    client, _ = _client(_pq_world(hidden=40), traverse_community_cap=2)
    store = client.app.state.graph
    _edge(store, "p2q0", "p2", "q0", "pub-a")
    body = client.get("/graph/traverse", params={"concept_id": "p1", "depth": 4}).json()
    by_id = {n["concept_id"]: n["community_id"] for n in body["nodes"]}
    assert all(by_id[c] is not None for c in ("p0", "p1", "p2", "q0", "q1", "q2"))
    assert len(body["communities"]) == 2


# --- disabled -----------------------------------------------------------------------


def test_disabled_ignores_a_stored_run_but_still_enforces_visibility():
    store = _pq_world(hidden=0)
    _concept(store, "x", "Falcon", "legal")
    client, opa = _client(store, enabled=False)
    assert client.get("/graph/communities").json() == {"items": [], "has_more": False, "run": None}
    assert client.get("/graph/concepts/p0/community").json() == {"community": None}
    assert client.get("/graph/concepts/p0").json()["community"] is None
    body = client.get("/graph/traverse", params={"concept_id": "p0"}).json()
    assert body["communities"] == [] and all(n["community_id"] is None for n in body["nodes"])
    hidden = client.get("/graph/concepts/x/community")
    assert hidden.status_code == 404 and hidden.json() == {"detail": "concept not found"}
    assert not [c for c in store.calls if c[0] in ("load_communities", "communities_of_concepts")]
    down, _ = _client(store, enabled=False, opa=FakeOpa(entitle_unavailable=True))
    assert down.get("/graph/concepts/p0/community").status_code == 503


# --- fail closed ----------------------------------------------------------------------


class _SecondCallFails(FakeOpa):
    async def entitle(self, **kwargs):
        if self.entitle_calls:
            self.entitle_unavailable = True
        return await super().entitle(**kwargs)


def test_opa_failure_gives_the_generic_503_on_every_community_read():
    client, _ = _client(_pq_world(hidden=0), opa=FakeOpa(entitle_unavailable=True))
    for path in ("/graph/communities", "/graph/concepts/p0/community"):
        response = client.get(path)
        assert response.status_code == 503
        assert "p0" not in response.text and "c-p" not in response.text
    assert client.get("/graph/traverse", params={"concept_id": "p0"}).status_code == 503


def test_traverse_fails_closed_when_only_its_second_decision_fails():
    client, opa = _client(_pq_world(hidden=0), opa=_SecondCallFails(deny_classifications=READER))
    response = client.get("/graph/traverse", params={"concept_id": "p0"})
    assert response.status_code == 503 and len(opa.entitle_calls) == 2
    assert "p1" not in response.text


def test_every_read_sends_one_decision_and_traverse_at_most_two():
    client, opa = _client(_pq_world(hidden=2))
    for path, expected in (
        ("/graph/communities", 1),
        ("/graph/concepts/p0/community", 1),
        ("/graph/concepts/p0", 1),
        ("/graph/edges", 1),
        ("/graph/concepts", 1),
    ):
        before = len(opa.entitle_calls)
        assert client.get(path).status_code == 200
        assert len(opa.entitle_calls) - before == expected, path
    before = len(opa.entitle_calls)
    client.get("/graph/traverse", params={"concept_id": "p0"})
    assert len(opa.entitle_calls) - before == 2


def test_concept_detail_does_not_load_summaries_but_the_list_does():
    store = _summary_world()
    client, _ = _client(store, summaries=True)
    assert client.get("/graph/concepts/a").status_code == 200
    loads = [c[1] for c in store.calls if c[0] == "load_communities"]
    assert loads and all(c["summaries"] is False for c in loads)
    store.calls.clear()
    client.get("/graph/communities")
    loads = [c[1] for c in store.calls if c[0] == "load_communities"]
    assert loads and all(c["summaries"] is True for c in loads)
