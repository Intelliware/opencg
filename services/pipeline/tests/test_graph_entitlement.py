"""graph/entitlement.py: visibility and projection of concepts and edges (design D3 to D5, D10)."""

from __future__ import annotations

import pytest
from authfakes import FakeOpa, guarded_app
from fastapi import Request
from fastapi.testclient import TestClient
from graphfakes import FakeGraphStore
from opencg_pipeline.graph.entitlement import GraphView, entitle_graph
from opencg_pipeline.policy import Entitlement
from opencg_shared import openCGConfig
from opencg_shared.authz import PolicyUnavailable

READER = {"public", "internal"}
LEGAL = READER | {"confidential:legal"}


async def _view(store: FakeGraphStore, allowed: set[str], concept_ids=(), edge_ids=()) -> GraphView:
    edges = [store.edges[e] for e in edge_ids]
    ids = [*concept_ids, *(e[k] for e in edges for k in ("from_concept_id", "to_concept_id"))]
    heads, sources, evidence = await store.load_entitlement_inputs(
        tenant="default", concept_ids=list(dict.fromkeys(ids)), edge_ids=list(edge_ids)
    )
    entitled = frozenset(eid for eid, e in store.entities.items() if e["classification"] in allowed)
    return GraphView(
        heads=heads, sources=sources, evidence=evidence, entitlement=Entitlement(entitled)
    )


def _payments() -> FakeGraphStore:
    """A concept with a public source and a later confidential:legal source."""
    store = FakeGraphStore()
    store.add_entity("pub")
    store.add_entity("legal", "confidential:legal")
    store.add_concept("payments", "Payments API", source_entity_id="pub", description="merged")
    store.add_source(
        "payments",
        "pub",
        description="Public REST API for payments",
        aliases=["payments rest"],
    )
    store.add_source(
        "payments",
        "legal",
        description="Subject to the pending settlement",
        aliases=["settlement api"],
    )
    return store


@pytest.mark.asyncio
async def test_one_public_source_is_visible_to_a_reader():
    store = FakeGraphStore()
    store.add_entity("pub")
    store.add_concept("c", "Ledger", source_entity_id="pub")
    store.add_source("c", "pub", description="Double-entry ledger")

    view = await _view(store, READER, ["c"])
    projected = view.project_concept(store.concepts["c"])

    assert projected["name"] == "Ledger"
    assert projected["description"] == "Double-entry ledger"
    assert projected["source_entity_id"] == "pub"
    assert "owner_name" not in projected


@pytest.mark.asyncio
async def test_mixed_sources_reader_sees_only_the_public_contribution():
    store = _payments()
    reader = (await _view(store, READER, ["payments"])).project_concept(store.concepts["payments"])
    assert reader["description"] == "Public REST API for payments"
    assert reader["aliases"] == ["payments rest"]
    assert not {"withheld", "sources_withheld", "partial"} & set(reader)

    legal = (await _view(store, LEGAL, ["payments"])).project_concept(store.concepts["payments"])
    assert legal["description"] == "Subject to the pending settlement"
    assert set(legal["aliases"]) == {"payments rest", "settlement api"}


@pytest.mark.asyncio
async def test_concept_only_in_confidential_content_is_hidden_from_a_reader():
    store = FakeGraphStore()
    store.add_entity("legal", "confidential:legal")
    store.add_concept("falcon", "Project Falcon", source_entity_id="legal")
    store.add_source("falcon", "legal")

    reader = await _view(store, READER, ["falcon"])
    assert not reader.concept_visible("falcon")
    assert reader.project_concept(store.concepts["falcon"]) is None
    assert reader.concept_exists("falcon")
    assert (await _view(store, LEGAL, ["falcon"])).concept_visible("falcon")


@pytest.mark.asyncio
async def test_merged_name_is_not_exposed_to_a_reader():
    # "Payments API" (public) merged into "Project Falcon" (legal only).
    store = FakeGraphStore()
    store.add_entity("pub")
    store.add_entity("legal", "confidential:legal")
    store.add_concept("falcon", "Project Falcon", source_entity_id="legal")
    store.add_source("falcon", "legal")
    store.add_source("falcon", "pub", name="Payments API")

    reader = (await _view(store, READER, ["falcon"])).project_concept(store.concepts["falcon"])
    assert reader["name"] == "Payments API"
    assert reader["dedupe_key"] == "payments api"
    assert reader["source_entity_id"] is None
    legal = (await _view(store, LEGAL, ["falcon"])).project_concept(store.concepts["falcon"])
    assert legal["name"] == "Project Falcon"


@pytest.mark.asyncio
async def test_symbol_from_a_confidential_file_is_withheld():
    store = FakeGraphStore()
    store.add_entity("doc")
    store.add_entity("code", "confidential:legal")
    store.add_concept("c", "settle()", symbol_id="legal.settle", symbol_kind="function")
    store.add_source("c", "code", symbol_id="legal.settle", symbol_kind="function")
    store.add_source("c", "doc")

    reader = (await _view(store, READER, ["c"])).project_concept(store.concepts["c"])
    assert reader["symbol_id"] is None and reader["symbol_kind"] is None
    legal = (await _view(store, LEGAL, ["c"])).project_concept(store.concepts["c"])
    assert legal["symbol_id"] == "legal.settle"


@pytest.mark.asyncio
async def test_tombstoned_sources_are_judged_by_classification():
    store = FakeGraphStore()
    store.add_entity("old-legal", "confidential:legal", tombstoned=True)
    store.add_entity("old-pub", tombstoned=True)
    store.add_concept("a", "Alpha")
    store.add_source("a", "old-legal")
    store.add_concept("b", "Beta")
    store.add_source("b", "old-pub")

    reader = await _view(store, READER, ["a", "b"])
    assert not reader.concept_visible("a")
    assert reader.concept_visible("b")
    assert (await _view(store, LEGAL, ["a"])).concept_visible("a")


@pytest.mark.asyncio
async def test_confirmed_code_concept_without_an_entitled_source_is_hidden():
    store = FakeGraphStore()
    store.add_entity("file", "confidential:legal", tombstoned=True)
    store.add_concept("c", "settle()", state="confirmed", symbol_id="s", symbol_kind="function")
    store.add_source("c", "file", symbol_id="s", symbol_kind="function")

    assert not (await _view(store, READER, ["c"])).concept_visible("c")
    assert (await _view(store, LEGAL, ["c"])).concept_visible("c")


@pytest.mark.asyncio
async def test_concept_with_no_current_source_is_hidden_from_everyone():
    store = FakeGraphStore()
    store.add_entity("pub")
    store.add_concept("legacy", "Legacy", state="confirmed")
    store.add_concept("unbound", "Unbound")
    store.add_source("unbound", "pub", bound=False)

    view = await _view(store, LEGAL, ["legacy", "unbound"])
    assert not view.concept_visible("legacy")
    assert not view.concept_visible("unbound")


@pytest.mark.asyncio
async def test_stale_rows_are_ignored_after_reclassification():
    # A legal chunk that contributed "Project Falcon" is re-ingested as public;
    # its row is still bound to the old classification.
    store = FakeGraphStore()
    store.add_entity("chunk", "confidential:legal")
    store.add_concept("falcon", "Project Falcon")
    store.add_source("falcon", "chunk", description="settlement codename")
    store.entities["chunk"]["classification"] = "public"

    view = await _view(store, READER, ["falcon"])
    assert not view.concept_visible("falcon")


@pytest.mark.asyncio
async def test_stale_row_after_a_content_change_is_ignored():
    store = _payments()
    store.entities["legal"]["content_hash"] = "h2"

    legal = (await _view(store, LEGAL, ["payments"])).project_concept(store.concepts["payments"])
    assert legal["description"] == "Public REST API for payments"
    assert legal["aliases"] == ["payments rest"]


@pytest.mark.asyncio
async def test_owner_set_fields_reach_partial_viewers():
    store = _payments()
    store.concepts["payments"].update(
        owner_description="Payments platform API", owner_aliases=["payments platform"]
    )

    reader = (await _view(store, READER, ["payments"])).project_concept(store.concepts["payments"])
    assert reader["description"] == "Payments platform API"
    assert reader["aliases"] == ["payments platform", "payments rest"]
    store.concepts["payments"]["owner_name"] = "Payments"
    renamed = (await _view(store, READER, ["payments"])).project_concept(store.concepts["payments"])
    assert renamed["name"] == "Payments"


@pytest.mark.asyncio
async def test_merge_target_projection_includes_moved_sources():
    store = FakeGraphStore()
    store.add_entity("pub")
    store.add_entity("legal", "confidential:legal")
    store.add_concept("falcon", "Project Falcon")
    store.add_source("falcon", "legal")
    store.add_concept("payments", "Payments API")
    store.add_source("payments", "pub")

    view = await _view(store, READER, ["falcon", "payments"])
    projected = view.project_concept(store.concepts["falcon"], source_concepts=["payments"])
    assert projected["name"] == "Payments API"


@pytest.mark.asyncio
async def test_edge_evidence_and_confidence_are_filtered():
    store = _payments()
    store.add_entity("ledger-doc")
    store.add_concept("ledger", "Ledger")
    store.add_source("ledger", "ledger-doc")
    store.add_edge("e", "payments", "ledger", evidence=[("pub", 0.6), ("legal", 0.9)])

    reader = (await _view(store, READER, edge_ids=["e"])).project_edge(store.edges["e"])
    assert reader["evidence_entity_ids"] == ["pub"]
    assert reader["confidence"] == 0.6
    assert reader["extractor_version"] == "ev-pub"
    legal = (await _view(store, LEGAL, edge_ids=["e"])).project_edge(store.edges["e"])
    assert set(legal["evidence_entity_ids"]) == {"pub", "legal"}
    assert legal["confidence"] == 0.9


@pytest.mark.asyncio
async def test_edge_evidenced_only_by_confidential_content_is_hidden():
    store = _payments()
    store.add_entity("ledger-doc")
    store.add_concept("ledger", "Ledger")
    store.add_source("ledger", "ledger-doc")
    store.add_edge("e", "payments", "ledger", evidence=[("legal", 0.9)])

    assert not (await _view(store, READER, edge_ids=["e"])).edge_visible(store.edges["e"])
    assert (await _view(store, LEGAL, edge_ids=["e"])).edge_visible(store.edges["e"])


@pytest.mark.asyncio
async def test_edge_with_no_current_evidence_is_hidden_from_everyone():
    store = _payments()
    store.add_entity("ledger-doc")
    store.add_concept("ledger", "Ledger")
    store.add_source("ledger", "ledger-doc")
    store.add_edge("e", "payments", "ledger", evidence=[("pub", 0.6)], bound=False)

    assert not (await _view(store, LEGAL, edge_ids=["e"])).edge_visible(store.edges["e"])


@pytest.mark.asyncio
async def test_edge_to_a_hidden_concept_is_hidden():
    store = _payments()
    store.add_concept("falcon", "Project Falcon")
    store.add_source("falcon", "legal")
    store.add_edge("e", "payments", "falcon", evidence=[("pub", 0.6)])

    assert not (await _view(store, READER, edge_ids=["e"])).edge_visible(store.edges["e"])


# --- entitle_graph: one OPA call, fail closed ---------------------------------


def _app(store: FakeGraphStore, opa: FakeOpa) -> TestClient:
    app = guarded_app(opa=opa)
    app.state.cfg = openCGConfig()
    app.state.graph = store

    @app.get("/graph/traverse")
    async def probe(request: Request) -> dict:
        view = await entitle_graph(
            request,
            tool="graph.traverse",
            concept_ids=list(store.concepts),
            edges=list(store.edges.values()),
        )
        return {"visible": sorted(c for c in store.concepts if view.concept_visible(c))}

    return TestClient(app)


def _forty_entity_graph() -> FakeGraphStore:
    store = FakeGraphStore()
    store.add_concept("hub", "Hub")
    for i in range(40):
        store.add_entity(f"e{i}", "confidential:legal" if i % 2 else "public")
        store.add_concept(f"c{i}", f"Concept {i}")
        store.add_source(f"c{i}", f"e{i}")
        store.add_source("hub", f"e{i}")
    return store


def test_exactly_one_opa_call_lists_every_entity():
    opa = FakeOpa(deny_classifications={"confidential:legal"})
    resp = _app(_forty_entity_graph(), opa).get("/graph/traverse")

    assert resp.status_code == 200
    assert len(opa.entitle_calls) == 1
    assert len({c["entity_id"] for c in opa.entitle_calls[0]["candidates"]}) == 40
    assert "c1" not in resp.json()["visible"] and "c0" in resp.json()["visible"]


def test_tool_name_is_sent_to_opa():
    seen: list[str] = []

    class _Recording(FakeOpa):
        async def entitle(self, *, identity, auth_method, request, candidates):
            seen.append(request["tool"])
            return await super().entitle(
                identity=identity, auth_method=auth_method, request=request, candidates=candidates
            )

    _app(_forty_entity_graph(), _Recording()).get("/graph/traverse")
    assert seen == ["graph.traverse"]


def test_opa_unavailable_gives_the_generic_503():
    resp = _app(_forty_entity_graph(), FakeOpa(entitle_unavailable=True)).get("/graph/traverse")
    assert resp.status_code == 503
    assert resp.json()["detail"] == {
        "code": "policy_unavailable",
        "message": "access policy unavailable",
    }


def test_partial_decision_gives_a_503_that_names_no_entity():
    class _Partial(FakeOpa):
        async def entitle(self, *, identity, auth_method, request, candidates):
            cands = list(candidates)
            raise PolicyUnavailable(f"OPA gave no decision for candidate {cands[-1]['entity_id']}")

    store = _forty_entity_graph()
    resp = _app(store, _Partial()).get("/graph/traverse")
    assert resp.status_code == 503
    assert not any(eid in resp.text for eid in store.entities)


@pytest.mark.asyncio
async def test_unknown_tool_is_refused():
    with pytest.raises(ValueError):
        await entitle_graph(None, tool="graph.everything")  # type: ignore[arg-type]


def test_graph_entitle_span_carries_the_entity_count_and_decision_latency():
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    client = _app(_forty_entity_graph(), FakeOpa())
    client.app.state.tracer = provider.get_tracer("test")

    assert client.get("/graph/traverse").status_code == 200
    [span] = [s for s in exporter.get_finished_spans() if s.name == "pipeline.graph_entitle"]
    assert span.attributes["tool"] == "graph.traverse"
    assert span.attributes["entities"] == 40
    assert span.attributes["decision_latency_ms"] >= 0


def test_entity_revision_reads_loaded_entities_and_treats_null_classification_as_empty():
    view = GraphView(
        heads={},
        sources=[],
        evidence=[],
        entitlement=Entitlement(frozenset({"e1"})),
        ontology={
            "entities": {
                "e1": {"content_hash": "h1", "classification": "internal"},
                "e2": {"content_hash": "h2", "classification": None},
            }
        },
    )
    assert view.entity_allowed("e1") and not view.entity_allowed("e2")
    assert view.entity_revision("e1") == ("h1", "internal")
    assert view.entity_revision("e2") == ("h2", "")
    assert view.entity_revision("gone") is None
