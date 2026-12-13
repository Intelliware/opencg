"""GET /graph/lookup and link visibility (add-document-links, design D6, D7).

The storage functions are replaced by in-memory versions over a small fixture
(their SQL is tested against Postgres in the ingestion suite); the route, the
production guard, `entitle_graph` and the projection are real.
"""

from __future__ import annotations

import contextlib
from typing import Any

import pytest
from authfakes import FakeOpa, guarded_app
from fastapi.testclient import TestClient
from graphfakes import FakeGraphStore
from opencg_pipeline.graph import lookup_routes
from opencg_pipeline.graph.document_links import visible_links
from opencg_pipeline.storage import document_links as storage
from opencg_shared import openCGConfig

LEGAL = {"confidential:legal"}


class _Conn:
    def __init__(self) -> None:
        self.tx: dict[str, Any] | None = None

    @contextlib.asynccontextmanager
    async def transaction(self, **kwargs):
        self.tx = kwargs
        yield


class _Pool:
    def __init__(self, conn: _Conn) -> None:
        self.conn = conn
        self.acquired = 0

    @contextlib.asynccontextmanager
    async def acquire(self):
        self.acquired += 1
        yield self.conn


class LookupStore(FakeGraphStore):
    """FakeGraphStore plus documents, chunks and resolved links."""

    def __init__(self) -> None:
        super().__init__()
        self.conn = _Conn()
        self.pool = _Pool(self.conn)
        self.docs: dict[str, dict[str, Any]] = {}
        self.chunks: dict[str, str] = {}  # chunk -> document
        self.links: list[tuple[str, str, str, str]] = []  # (from, type, to, declared_in)
        self.load_conns: list[Any] = []

    def _require_pool(self) -> _Pool:
        return self.pool

    async def load_entitlement_inputs(self, *, tenant, concept_ids, edge_ids, conn=None):
        self.load_conns.append(conn)
        return await super().load_entitlement_inputs(
            tenant=tenant, concept_ids=concept_ids, edge_ids=edge_ids
        )

    def add_doc(self, eid: str, classification: str = "public", *, doc_id: str | None = None):
        self.add_entity(eid, classification)
        self.entities[eid]["source_uri"] = f"git://repo/{eid}.md"
        self.docs[eid] = {"title": eid.title(), "doc_id": doc_id}

    def add_chunk(self, eid: str, doc: str, classification: str | None = None):
        self.add_entity(eid, classification or self.entities[doc]["classification"])
        self.entities[eid]["source_uri"] = f"git://repo/{doc}.md#chunk=0"
        self.chunks[eid] = doc

    def link(self, src: str, link_type: str, dst: str, declared_in: str = "front_matter:x"):
        self.links.append((src, link_type, dst, declared_in))

    def doc_row(self, eid: str) -> dict[str, Any]:
        e = self.entities[eid]
        return {
            "entity_id": eid,
            "source": e["source"],
            "source_uri": e["source_uri"],
            "title": self.docs[eid]["title"],
            "classification": e["classification"],
            "content_hash": e["content_hash"],
            "doc_id": self.docs[eid]["doc_id"],
            "tenant": "default",
        }


@pytest.fixture
def lookup_store(monkeypatch) -> LookupStore:
    store = LookupStore()

    async def concept_candidates(conn, *, tenant, q, scan_limit):
        assert conn is store.conn
        needle = " ".join(q.lower().split())
        out = []
        for c in store.concepts.values():
            texts = [
                c["name"],
                *(s.get("name") or "" for s in store.sources if s["concept_id"] == c["concept_id"]),
            ]
            texts += [
                a for s in store.sources if s["concept_id"] == c["concept_id"] for a in s["aliases"]
            ]
            if c["state"] != "tombstoned" and any(needle in t.lower() for t in texts):
                out.append(store._list_row(c))
        return out[:scan_limit]

    async def find_documents(conn, *, tenant, q, limit):
        assert conn is store.conn
        rows = []
        for eid, d in store.docs.items():
            uri = store.entities[eid]["source_uri"]
            if q in (eid, d["doc_id"]) or ("://" in q and q.split("#")[0] == uri):
                rows.append(store.doc_row(eid) | {"via_chunk_id": None})
        if q in store.chunks:
            doc = store.chunks[q]
            e = store.entities[q]
            rows.append(
                store.doc_row(doc)
                | {
                    "via_chunk_id": q,
                    "chunk_classification": e["classification"],
                    "chunk_source": e["source"],
                    "chunk_source_uri": e["source_uri"],
                }
            )
        return sorted(rows, key=lambda r: r["source_uri"])[:limit]

    async def document_contributions(conn, *, tenant, document_ids, per_document):
        assert conn is store.conn
        out = []
        for doc in document_ids:
            members = [doc, *(c for c, d in store.chunks.items() if d == doc)]
            rows = [
                {
                    "document_id": doc,
                    "concept_id": s["concept_id"],
                    "entity_id": s["entity_id"],
                    **{
                        k: store.entities[s["entity_id"]][k]
                        for k in ("classification", "source", "source_uri")
                    },
                }
                for s in store.sources
                if s["entity_id"] in members
            ]
            out += rows[:per_document]
        return out

    async def load_document_links(conn, *, tenant, document_ids, direction, per_document):
        assert conn is store.conn
        out = []
        for doc in document_ids:
            rows = []
            for src, link_type, dst, declared_in in store.links:
                if (src if direction == "outgoing" else dst) != doc:
                    continue
                row = {
                    "document_id": doc,
                    "link_id": f"{src}>{dst}",
                    "link_type": link_type,
                    "declared_in": declared_in,
                }
                for side, eid in (("from", src), ("to", dst)):
                    doc_row = store.doc_row(eid)
                    row |= {f"{side}_{k}": doc_row[k] for k in storage._ENDPOINT}
                rows.append(row)
            out += rows[:per_document]
        return out

    for name, fn in {
        "concept_candidates": concept_candidates,
        "find_documents": find_documents,
        "document_contributions": document_contributions,
        "load_document_links": load_document_links,
    }.items():
        monkeypatch.setattr(storage, name, fn)
    return store


def _client(store: LookupStore, opa: FakeOpa) -> TestClient:
    app = guarded_app(opa=opa)
    app.state.cfg = openCGConfig()
    app.state.graph = store
    app.include_router(lookup_routes.router)
    return TestClient(app)


def _corpus(store: LookupStore) -> None:
    """An internal methodology that refers to a confidential schedule."""
    store.add_doc("method", "internal", doc_id="heloc-methodology")
    store.add_doc("schedule", "confidential:legal", doc_id="heloc-parameters")
    store.add_doc("faq", "public", doc_id="heloc-faq")
    store.add_chunk("method-c0", "method")
    store.add_chunk("schedule-c0", "schedule")
    store.link("method", "refers_to", "schedule", "front_matter:refers_to")
    store.link("method", "related_to", "faq", "front_matter:related")
    store.link("schedule", "related_to", "method", "front_matter:related")
    store.add_concept("heloc", "Home equity line")
    store.add_source("heloc", "method-c0", aliases=["HELOC"])
    store.add_concept("rate", "Prime-linked rate")
    store.add_source("rate", "schedule-c0")


# --- validation ------------------------------------------------------------------


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"q": "   "},
        {"q": "x" * 501},
        {"q": "a\x00b"},
        {"q": "a\tb"},
        {"q": "x", "limit": "0"},
        {"q": "x", "limit": "51"},
        {"q": "x", "limit": "ten"},
    ],
)
def test_bad_query_is_400_before_any_lookup(lookup_store, params):
    opa = FakeOpa()
    resp = _client(lookup_store, opa).get("/graph/lookup", params=params)
    assert resp.status_code == 400
    assert lookup_store.pool.acquired == 0
    assert opa.entitle_calls == []


# --- documents and links ---------------------------------------------------------


def _docs(resp) -> dict[str, dict]:
    assert resp.status_code == 200, resp.text
    return {d["entity_id"]: d for d in resp.json()["documents"]}


def test_reader_does_not_see_a_link_to_a_confidential_document(lookup_store):
    _corpus(lookup_store)
    reader = _client(lookup_store, FakeOpa(deny_classifications=LEGAL))
    method = _docs(reader.get("/graph/lookup", params={"q": "heloc-methodology"}))["method"]
    assert [
        (link["direction"], link["type"], link["document"]["entity_id"]) for link in method["links"]
    ] == [("outgoing", "related_to", "faq")]
    assert "schedule" not in reader.get("/graph/lookup", params={"q": "heloc-methodology"}).text
    assert (
        "heloc-parameters"
        not in reader.get("/graph/lookup", params={"q": "heloc-methodology"}).text
    )

    # Identical to the same document with that declaration removed.
    with_link = reader.get("/graph/lookup", params={"q": "heloc-methodology"}).json()
    lookup_store.links = [x for x in lookup_store.links if x[2] != "schedule"]
    without = reader.get("/graph/lookup", params={"q": "heloc-methodology"}).json()
    assert with_link == without


def test_entitled_caller_sees_both_directions_with_target_fields(lookup_store):
    _corpus(lookup_store)
    legal = _client(lookup_store, FakeOpa())
    method = _docs(legal.get("/graph/lookup", params={"q": "heloc-methodology"}))["method"]
    links = {
        (link["direction"], link["type"], link["document"]["entity_id"]): link
        for link in method["links"]
    }
    assert set(links) == {
        ("outgoing", "refers_to", "schedule"),
        ("outgoing", "related_to", "faq"),
        ("incoming", "related_to", "schedule"),
    }
    target = links[("outgoing", "refers_to", "schedule")]
    assert target["declared_in"] == "front_matter:refers_to"
    assert target["document"] == {
        "entity_id": "schedule",
        "source_uri": "git://repo/schedule.md",
        "title": "Schedule",
        "doc_id": "heloc-parameters",
    }
    assert "classification" not in method and "classification" not in target["document"]
    assert method["concepts"] == [{"concept_id": "heloc", "name": "Home equity line"}]


def test_incoming_link_from_a_hidden_document_is_absent(lookup_store):
    _corpus(lookup_store)
    reader = _client(lookup_store, FakeOpa(deny_classifications=LEGAL))

    def incoming():
        faq = _docs(reader.get("/graph/lookup", params={"q": "heloc-faq"}))["faq"]
        return [
            link["document"]["entity_id"]
            for link in faq["links"]
            if link["direction"] == "incoming"
        ]

    assert incoming() == ["method"]
    lookup_store.link("schedule", "links_to", "faq", "markdown")
    assert incoming() == ["method"]


def test_hidden_document_looks_missing(lookup_store):
    _corpus(lookup_store)
    reader = _client(lookup_store, FakeOpa(deny_classifications=LEGAL))
    hidden = reader.get("/graph/lookup", params={"q": "heloc-parameters"})
    missing = reader.get("/graph/lookup", params={"q": "no-such-id"})
    assert hidden.status_code == missing.status_code == 200
    assert hidden.json() == missing.json() == {"concepts": [], "documents": []}


def test_references_by_entity_chunk_and_uri(lookup_store):
    _corpus(lookup_store)
    client = _client(lookup_store, FakeOpa())
    for q in ("method", "method-c0", "git://repo/method.md#chunk=3"):
        assert list(_docs(client.get("/graph/lookup", params={"q": q}))) == ["method"], q


def test_hidden_chunk_under_a_visible_document_looks_missing(lookup_store):
    _corpus(lookup_store)
    lookup_store.add_chunk("method-c9", "method", "confidential:legal")
    reader = _client(lookup_store, FakeOpa(deny_classifications=LEGAL))
    hidden = reader.get("/graph/lookup", params={"q": "method-c9"}).json()
    missing = reader.get("/graph/lookup", params={"q": "nothing-c9"}).json()
    assert hidden == missing


def test_link_cap_applies_after_entitlement(lookup_store):
    lookup_store.add_doc("hub", "public", doc_id="hub")
    for i in range(30):
        lookup_store.add_doc(f"secret{i:02d}", "confidential:legal")
        lookup_store.link("hub", "related_to", f"secret{i:02d}")
    for i in range(60):
        lookup_store.add_doc(f"open{i:02d}", "public")
        lookup_store.link("hub", "related_to", f"open{i:02d}")
    reader = _client(lookup_store, FakeOpa(deny_classifications=LEGAL))
    hub = _docs(reader.get("/graph/lookup", params={"q": "hub"}))["hub"]
    targets = [link["document"]["entity_id"] for link in hub["links"]]
    assert len(targets) == lookup_routes.LINKS_PER_DIRECTION
    assert all(t.startswith("open") for t in targets)


def test_document_concepts_are_deduplicated_and_capped(lookup_store):
    lookup_store.add_doc("d", "public", doc_id="d")
    for i in range(3):
        lookup_store.add_chunk(f"d-c{i}", "d")
    for i in range(30):
        lookup_store.add_concept(f"k{i:02d}", f"Concept {i:02d}")
        for c in range(3):
            lookup_store.add_source(f"k{i:02d}", f"d-c{c}")
    client = _client(lookup_store, FakeOpa())
    concepts = _docs(client.get("/graph/lookup", params={"q": "d"}))["d"]["concepts"]
    ids = [c["concept_id"] for c in concepts]
    assert len(ids) == len(set(ids)) == lookup_routes.CONCEPTS_PER_DOCUMENT


# --- concepts --------------------------------------------------------------------


def test_name_and_alias_matches_exact_first(lookup_store):
    _corpus(lookup_store)
    lookup_store.add_concept("loc", "Line of credit")
    lookup_store.add_source("loc", "method-c0", name="Line of credit")
    lookup_store.add_concept("heloc2", "HELOC pricing")
    lookup_store.add_source("heloc2", "method-c0")
    client = _client(lookup_store, FakeOpa())
    names = [
        c["name"] for c in client.get("/graph/lookup", params={"q": "heloc"}).json()["concepts"]
    ]
    # "Home equity line" matches only through its alias HELOC, exactly, so it comes first.
    assert names == ["Home equity line", "HELOC pricing"]


def test_hidden_alias_does_not_match(lookup_store):
    lookup_store.add_entity("pub")
    lookup_store.add_entity("legal", "confidential:legal")
    lookup_store.add_concept("c", "Payments API")
    lookup_store.add_source("c", "pub")
    lookup_store.add_source("c", "legal", aliases=["Project Falcon"])
    reader = _client(lookup_store, FakeOpa(deny_classifications=LEGAL))
    assert reader.get("/graph/lookup", params={"q": "falcon"}).json() == {
        "concepts": [],
        "documents": [],
    }
    legal = _client(lookup_store, FakeOpa())
    assert [
        c["concept_id"]
        for c in legal.get("/graph/lookup", params={"q": "falcon"}).json()["concepts"]
    ] == ["c"]


def test_concept_from_confidential_content_only_is_hidden(lookup_store):
    _corpus(lookup_store)
    reader = _client(lookup_store, FakeOpa(deny_classifications=LEGAL))
    assert reader.get("/graph/lookup", params={"q": "prime-linked"}).json()["concepts"] == []


# --- one snapshot, one decision, fail closed -------------------------------------


def test_one_decision_on_one_snapshot(lookup_store):
    _corpus(lookup_store)
    opa = FakeOpa(deny_classifications=LEGAL)
    _client(lookup_store, opa).get("/graph/lookup", params={"q": "heloc-methodology"})
    assert len(opa.entitle_calls) == 1
    decided = {c["entity_id"] for c in opa.entitle_calls[0]["candidates"]}
    assert {"method", "schedule", "faq", "method-c0"} <= decided
    assert lookup_store.pool.acquired == 1
    assert lookup_store.conn.tx == {"isolation": "repeatable_read", "readonly": True}
    assert lookup_store.load_conns == [lookup_store.conn]


def test_decision_uses_the_rows_the_response_shows(lookup_store):
    """The OPA candidate for a document carries the classification read with its fields."""
    _corpus(lookup_store)
    opa = FakeOpa()
    _client(lookup_store, opa).get("/graph/lookup", params={"q": "heloc-parameters"})
    [schedule] = [c for c in opa.entitle_calls[0]["candidates"] if c["entity_id"] == "schedule"]
    assert schedule["classification"] == "confidential:legal"
    assert schedule["source_uri"] == "git://repo/schedule.md"


def test_policy_outage_is_the_generic_503(lookup_store):
    _corpus(lookup_store)
    resp = _client(lookup_store, FakeOpa(entitle_unavailable=True)).get(
        "/graph/lookup", params={"q": "heloc-methodology"}
    )
    assert resp.status_code == 503
    assert resp.json() == {
        "detail": {"code": "policy_unavailable", "message": "access policy unavailable"}
    }


# --- visible_links (design D6) -----------------------------------------------------


def test_visible_links_needs_both_endpoints():
    links = [
        {"from_entity_id": "a", "to_entity_id": "b"},
        {"from_entity_id": "a", "to_entity_id": "h"},
        {"from_entity_id": "h", "to_entity_id": "b"},
        {"from_entity_id": None, "to_entity_id": "b"},
    ]
    allowed = {"a", "b"}
    assert visible_links(links, allowed.__contains__) == [links[0]]


@pytest.mark.asyncio
async def test_store_loads_entitlement_inputs_on_the_callers_connection():
    """GraphStore.load_entitlement_inputs(conn=...) never touches the pool (design D7)."""
    from opencg_pipeline.storage.graph import GraphStore

    class Conn:
        def __init__(self) -> None:
            self.queries = 0

        async def fetch(self, sql, *args):
            self.queries += 1
            return []

    conn = Conn()
    store = GraphStore("postgresql://unused")  # not connected: no pool
    heads, sources, evidence = await store.load_entitlement_inputs(
        tenant="t",
        concept_ids=["00000000-0000-0000-0000-000000000001"],
        edge_ids=["00000000-0000-0000-0000-000000000002"],
        conn=conn,
    )
    assert (heads, sources, evidence) == ({}, [], [])
    assert conn.queries == 2


def test_lookup_sql_scopes_every_joined_table_to_the_tenant():
    assert "l.tenant = $1" in storage.OUTGOING_SQL
    assert "l.tenant = $1" in storage.INCOMING_SQL
    assert "e.tenant = $1 AND c.entity_id" in storage.FIND_BY_ID_SQL
    assert "c.tenant = $1 AND d.entity_id" in storage.DOCUMENT_CONCEPTS_SQL
    assert "cs.tenant = $1" in storage.DOCUMENT_CONCEPTS_SQL
    assert "cs.tenant = c.tenant" in storage.CONCEPT_CANDIDATES_SQL
