"""Supersession-aware retrieval (add-supersession-aware-retrieval)."""

from __future__ import annotations

from typing import Any

import pytest
from authfakes import FakeOpa, install
from fastapi.testclient import TestClient
from opencg_pipeline import app as app_module
from opencg_pipeline.providers import EmbeddingResult
from opencg_pipeline.stages import supersession
from opencg_pipeline.stages.hybrid_retrieval import Candidate
from opencg_pipeline.storage.catalog import CatalogHit, EntityState
from opencg_shared import metrics, openCGConfig
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

EXPORTER = InMemorySpanExporter()
_PROVIDER = TracerProvider()
_PROVIDER.add_span_processor(SimpleSpanProcessor(EXPORTER))
TRACER = _PROVIDER.get_tracer("test-supersession")

# Two versions of one fee schedule, and an unrelated document.
OLD = {"document": "doc-old", "doc_id": "fee-v1", "version": "1.3", "superseded_by": ["fee"]}
NEW = {
    "document": "doc-new",
    "doc_id": "fee",
    "version": "1.5",
    "effective": "2026-09-01",
    "supersedes": ["fee-v1"],
}


def _candidate(eid: str) -> Candidate:
    return Candidate(
        entity_id=eid,
        score=1.0,
        source="git",
        source_uri=f"git://pricing/{eid}",
        title=eid,
        text="x",
        classification="internal",
        via=["lexical"],
    )


class _Links:
    def __init__(self, documents=None, successors=None, fail: bool = False) -> None:
        self.documents = documents or {}
        self.successors = successors or {}
        self.fail = fail
        self.calls: list[list[str]] = []

    async def supersession_links(self, *, tenant: str, entity_ids: list[str]):
        self.calls.append(list(entity_ids))
        if self.fail:
            raise RuntimeError("catalogue down")
        return {k: v for k, v in self.documents.items() if k in entity_ids}, self.successors


# --- the stage on its own ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_superseded_candidates_move_after_current_ones_in_fused_order():
    links = _Links({"old-0": OLD, "old-1": OLD, "new-0": NEW}, successors={"doc-old": ["doc-new"]})
    cands = [_candidate(e) for e in ("old-0", "a", "new-0", "old-1", "b")]
    out = await supersession.run(
        catalog=links, tenant="t", candidates=cands, include_superseded=False
    )
    assert [c.entity_id for c in out.ordered] == ["a", "new-0", "b", "old-0", "old-1"]
    assert out.superseded == {"old-0": ["doc-new"], "old-1": ["doc-new"]}
    assert out.mode == "exclude"


@pytest.mark.asyncio
async def test_history_keeps_fused_order_for_entitle():
    links = _Links({"old-0": OLD, "new-0": NEW}, successors={"doc-old": ["doc-new"]})
    cands = [_candidate(e) for e in ("old-0", "a", "new-0")]
    out = await supersession.run(
        catalog=links, tenant="t", candidates=cands, include_superseded=True
    )
    assert [c.entity_id for c in out.ordered] == ["old-0", "a", "new-0"]
    assert out.superseded == {"old-0": ["doc-new"]}


@pytest.mark.asyncio
async def test_a_chain_leaves_only_the_newest_current():
    v1 = {"document": "doc-v1", "doc_id": "v1", "superseded_by": ["v2"]}
    v2 = {"document": "doc-v2", "doc_id": "v2", "supersedes": ["v1"], "superseded_by": ["v3"]}
    v3 = {"document": "doc-v3", "doc_id": "v3", "supersedes": ["v2"]}
    links = _Links(
        {"c1": v1, "c2": v2, "c3": v3},
        successors={"doc-v1": ["doc-v2"], "doc-v2": ["doc-v3"]},
    )
    cands = [_candidate(e) for e in ("c1", "c2", "c3")]
    out = await supersession.run(
        catalog=links, tenant="t", candidates=cands, include_superseded=False
    )
    assert [c.entity_id for c in out.ordered] == ["c3", "c1", "c2"]
    assert {e: v.status for e, v in out.versions.items()} == {
        "c1": "superseded",
        "c2": "superseded",
        "c3": "current",
    }


@pytest.mark.asyncio
async def test_versions_come_from_the_document_with_the_resolved_status():
    links = _Links({"old-0": OLD, "new-0": NEW}, successors={"doc-old": ["doc-new"]})
    out = await supersession.run(
        catalog=links,
        tenant="t",
        candidates=[_candidate("old-0"), _candidate("new-0")],
        include_superseded=True,
    )
    assert out.mode == "history"
    assert out.versions["new-0"].model_dump() == {
        "document_id": "fee",
        "version": "1.5",
        "effective": "2026-09-01",
        "status": "current",
        "supersedes": ["fee-v1"],
        "superseded_by": [],
    }
    assert out.versions["old-0"].status == "superseded"
    assert out.versions["old-0"].superseded_by == ["fee"]
    assert out.versions["old-0"].effective is None


@pytest.mark.asyncio
async def test_a_declared_replacement_that_is_missing_leaves_the_document_current():
    links = _Links({"old-0": OLD}, successors={})
    out = await supersession.run(
        catalog=links, tenant="t", candidates=[_candidate("old-0")], include_superseded=False
    )
    assert out.superseded == {}
    assert out.versions["old-0"].status == "current"
    assert out.versions["old-0"].superseded_by == ["fee"]


@pytest.mark.asyncio
async def test_documents_with_only_an_id_get_no_version():
    links = _Links({"a": {"document": "doc-a", "doc_id": "a", "version": "2"}})
    out = await supersession.run(
        catalog=links, tenant="t", candidates=[_candidate("a")], include_superseded=False
    )
    assert out.versions == {}


@pytest.mark.asyncio
async def test_no_candidates_no_lookup():
    links = _Links()
    out = await supersession.run(catalog=links, tenant="t", candidates=[], include_superseded=False)
    assert links.calls == []
    assert out.ordered == []


def test_exclude_drops_allowed_and_overflow_superseded_candidates():
    out = supersession.SupersessionOutcome(
        mode="exclude", ordered=[], superseded={"s1": ["doc-new"], "s2": ["doc-new"]}
    )
    allowed = [_candidate("c1"), _candidate("s1")]
    overflow = [
        {"entity_id": "c2", "decision": "drop", "reason": "beyond_top_k"},
        {"entity_id": "s2", "decision": "drop", "reason": "beyond_top_k"},
    ]
    kept, rest, drops = supersession.exclude(out, allowed, overflow)
    assert [c.entity_id for c in kept] == ["c1"]
    assert rest == [overflow[0]]
    assert drops == [
        {"entity_id": e, "decision": "drop", "reason": "superseded", "superseded_by": ["doc-new"]}
        for e in ("s1", "s2")
    ]


def test_history_keeps_everything_and_ranks_superseded_last():
    out = supersession.SupersessionOutcome(mode="history", ordered=[], superseded={"s1": ["n"]})
    allowed = [_candidate("s1"), _candidate("c1")]
    overflow = [{"entity_id": "c2", "decision": "drop", "reason": "beyond_top_k"}]
    kept, rest, drops = supersession.exclude(out, allowed, overflow)
    assert [c.entity_id for c in kept] == ["c1", "s1"]
    assert (rest, drops) == (overflow, [])


# --- through /retrieve ------------------------------------------------------------------


def _hit(eid: str, classification: str = "internal") -> CatalogHit:
    return CatalogHit(
        entity_id=eid,
        source="git",
        source_uri=f"git://pricing/{eid}",
        title=eid,
        text="x" * 40,
        score=1.0,
        classification=classification,
    )


class _Catalog(_Links):
    def __init__(self, hits: list[CatalogHit], **kwargs) -> None:
        super().__init__(**kwargs)
        self.hits = hits

    async def lexical_search(self, **_kwargs):
        return self.hits

    async def entity_states(self, *, entity_ids: list[str]) -> dict[str, EntityState]:
        return {eid: EntityState("default", None, "internal") for eid in entity_ids}


class _Vector:
    async def search(self, **_kwargs):
        return []


class _Embeddings:
    async def embed(self, text: str) -> EmbeddingResult:
        return EmbeddingResult(vector=[0.1], tokens_in=3, model="m", provider="ollama")


class _Audit:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    async def write(self, row: dict[str, Any], *, context_fragments=None) -> int:
        self.rows.append(row)
        return len(self.rows)


def _client(catalog: _Catalog, opa: FakeOpa, *, enabled: bool = True):
    app = app_module.app
    audit = _Audit()
    cfg = openCGConfig()
    cfg.retrieval.supersession.enabled = enabled
    app.state.cfg = cfg
    app.state.tracer = TRACER
    app.state.catalog = catalog
    app.state.vector = _Vector()
    app.state.embeddings = _Embeddings()
    app.state.audit = audit
    install(app, opa=opa)
    EXPORTER.clear()
    return TestClient(app, raise_server_exceptions=False), audit


def _body(**extra) -> dict[str, Any]:
    return {
        "correlation_id": "c-sup",
        "identity": {"principal": "p", "roles": ["reader"], "tenant": "default"},
        "tool": "retrieve_for_context",
        "query": "fee schedule",
        **extra,
    }


def _versions_catalog(hits: list[CatalogHit]) -> _Catalog:
    return _Catalog(
        hits,
        documents={"old-0": OLD, "new-0": NEW},
        successors={"doc-old": ["doc-new"]},
    )


def _decisions(row: dict) -> dict[str, dict]:
    return {d["entity_id"]: d for d in row["candidate_decisions"]}


def _counted(action: str, tenant: str = "default") -> float:
    return (
        metrics.REGISTRY.get_sample_value(
            "opencg_retrieval_superseded_total", {"tenant": tenant, "action": action}
        )
        or 0.0
    )


def test_the_superseded_version_is_left_out_and_audited():
    opa = FakeOpa()
    catalog = _versions_catalog([_hit("old-0"), _hit("new-0"), _hit("other")])
    client, audit = _client(catalog, opa)
    before = _counted("excluded")
    latency_count = (
        metrics.REGISTRY.get_sample_value(
            "opencg_stage_latency_seconds_count", {"stage": "supersession"}
        )
        or 0.0
    )
    resp = client.post("/retrieve", json=_body())
    assert resp.status_code == 200, resp.text
    frags = resp.json()["fragments"]
    assert [f["entity_id"] for f in frags] == ["new-0", "other"]
    assert frags[0]["version"]["status"] == "current"
    assert frags[0]["version"]["supersedes"] == ["fee-v1"]
    assert "version" not in frags[1]
    # every candidate went to OPA in one call, superseded ones last
    assert len(opa.entitle_calls) == 1
    assert [c["entity_id"] for c in opa.entitle_calls[0]["candidates"]] == [
        "new-0",
        "other",
        "old-0",
    ]
    [row] = audit.rows
    assert row["candidate_ids"] == ["old-0", "new-0", "other"]  # fused order
    assert [d["entity_id"] for d in row["candidate_decisions"]] == ["old-0", "new-0", "other"]
    old = _decisions(row)["old-0"]
    assert isinstance(old.pop("score"), float)  # replay needs a score on every decision
    assert old == {
        "entity_id": "old-0",
        "decision": "drop",
        "reason": "superseded",
        "superseded_by": ["doc-new"],
    }
    assert row["retriever_versions"]["supersession"] == "exclude"
    assert _counted("excluded") == before + 1
    by_stage = resp.json()["usage"]["by_stage"]
    assert [s["stage"] for s in by_stage] == [
        "identity",
        "hybrid_retrieval",
        "supersession",
        "entitle",
        "assemble",
    ]
    [sup_usage] = [s for s in by_stage if s["stage"] == "supersession"]
    assert (sup_usage["tokens_in"], sup_usage["tokens_out"], sup_usage["model"]) == (0, 0, None)
    assert (
        metrics.REGISTRY.get_sample_value(
            "opencg_stage_latency_seconds_count", {"stage": "supersession"}
        )
        == latency_count + 1
    )
    spans = {s.name: s for s in EXPORTER.get_finished_spans()}
    sup = spans["pipeline.supersession"].attributes
    assert (sup["mode"], sup["candidates_in"], sup["superseded"], sup["demoted"]) == (
        "exclude",
        3,
        1,
        0,
    )
    assert "latency_ms" in sup
    assert spans["pipeline.retrieve"].attributes["superseded_excluded"] == 1


def test_current_versions_fill_top_k():
    hits = [_hit(e) for e in ("s1", "s2", "c1", "s3", "c2", "c3", "c4")]
    superseded = {"document": "doc-old", "doc_id": "fee-v1"}
    catalog = _Catalog(
        hits,
        documents={e: superseded for e in ("s1", "s2", "s3")},
        successors={"doc-old": ["doc-new"]},
    )
    opa = FakeOpa()
    client, audit = _client(catalog, opa)
    resp = client.post("/retrieve", json=_body(top_k=3))
    assert [f["entity_id"] for f in resp.json()["fragments"]] == ["c1", "c2", "c3"]
    assert len(opa.entitle_calls) == 1
    assert len(opa.entitle_calls[0]["candidates"]) == 7
    decisions = _decisions(audit.rows[0])
    assert {e: decisions[e]["reason"] for e in ("s1", "s2", "s3", "c4")} == {
        "s1": "superseded",
        "s2": "superseded",
        "s3": "superseded",
        "c4": "beyond_top_k",
    }


def test_history_ranks_the_old_version_after_its_replacement():
    catalog = _versions_catalog([_hit("old-0"), _hit("new-0"), _hit("other")])
    client, audit = _client(catalog, FakeOpa())
    demoted, excluded = _counted("demoted"), _counted("excluded")
    resp = client.post("/retrieve", json=_body(include_superseded=True))
    assert (_counted("demoted"), _counted("excluded")) == (demoted + 1, excluded)
    frags = resp.json()["fragments"]
    assert [f["entity_id"] for f in frags] == ["new-0", "other", "old-0"]
    assert frags[2]["version"]["status"] == "superseded"
    assert audit.rows[0]["retriever_versions"]["supersession"] == "history"
    assert _decisions(audit.rows[0])["old-0"]["decision"] == "include"
    sup = {s.name: s for s in EXPORTER.get_finished_spans()}["pipeline.supersession"]
    assert sup.attributes["demoted"] == 1


def test_history_keeps_a_relevant_old_version_within_top_k():
    hits = [_hit(e) for e in ("new-0", "old-0", "c1", "c2", "c3")]
    catalog = _versions_catalog(hits)
    opa = FakeOpa()
    client, audit = _client(catalog, opa)
    demoted = _counted("demoted")
    resp = client.post("/retrieve", json=_body(include_superseded=True, top_k=3))
    frags = resp.json()["fragments"]
    assert [f["entity_id"] for f in frags] == ["new-0", "c1", "old-0"]
    assert frags[-1]["version"]["status"] == "superseded"
    assert _counted("demoted") == demoted + 1
    assert len(opa.entitle_calls) == 1
    decisions = _decisions(audit.rows[0])
    assert [decisions[e]["reason"] for e in ("c2", "c3")] == ["beyond_top_k", "beyond_top_k"]


def test_history_counts_only_allowed_superseded_candidates():
    hits = [_hit("old-0", "confidential:payments"), _hit("old-1"), _hit("new-0")]
    catalog = _Catalog(
        hits,
        documents={"old-0": OLD, "old-1": OLD, "new-0": NEW},
        successors={"doc-old": ["doc-new"]},
    )
    client, _ = _client(catalog, FakeOpa(deny_classifications={"confidential:payments"}))
    demoted = _counted("demoted")
    resp = client.post("/retrieve", json=_body(include_superseded=True))
    assert [f["entity_id"] for f in resp.json()["fragments"]] == ["new-0", "old-1"]
    assert _counted("demoted") == demoted + 1  # old-1 only; the denied old-0 never counts
    span = {s.name: s for s in EXPORTER.get_finished_spans()}["pipeline.supersession"]
    assert span.attributes["demoted"] == 2  # the stage's pre-entitle count


def test_a_denied_superseded_candidate_stays_denied():
    catalog = _versions_catalog([_hit("old-0", "confidential:payments"), _hit("new-0")])
    client, audit = _client(catalog, FakeOpa(deny_classifications={"confidential:payments"}))
    excluded = _counted("excluded")
    resp = client.post("/retrieve", json=_body())
    assert [f["entity_id"] for f in resp.json()["fragments"]] == ["new-0"]
    assert _counted("excluded") == excluded
    old = _decisions(audit.rows[0])["old-0"]
    assert (old["decision"], old["reason"]) == ("deny", "classification_restricted")


def test_switch_off_restores_the_old_behaviour():
    catalog = _versions_catalog([_hit("old-0"), _hit("new-0")])
    opa = FakeOpa()
    client, audit = _client(catalog, opa, enabled=False)
    resp = client.post("/retrieve", json=_body(include_superseded=True))
    frags = resp.json()["fragments"]
    assert [f["entity_id"] for f in frags] == ["old-0", "new-0"]
    assert all("version" not in f for f in frags)
    assert catalog.calls == []
    assert audit.rows[0]["retriever_versions"]["supersession"] == "off"
    assert "supersession" not in [s["stage"] for s in resp.json()["usage"]["by_stage"]]
    assert "pipeline.supersession" not in {s.name for s in EXPORTER.get_finished_spans()}


def test_policy_unavailable_counts_nothing():
    catalog = _versions_catalog([_hit("old-0"), _hit("new-0")])
    client, audit = _client(catalog, FakeOpa(entitle_unavailable=True))
    before = (_counted("excluded"), _counted("demoted"))
    resp = client.post("/retrieve", json=_body())
    assert resp.status_code == 503
    assert (_counted("excluded"), _counted("demoted")) == before
    assert audit.rows[0]["outcome"] == "error"
    assert audit.rows[0]["retriever_versions"]["supersession"] == "exclude"


def test_lookup_failure_fails_the_request():
    catalog = _Catalog([_hit("a")], fail=True)
    client, audit = _client(catalog, FakeOpa())
    resp = client.post("/retrieve", json=_body())
    assert resp.status_code == 500
    assert "fragments" not in resp.text
    assert audit.rows == []


def test_no_candidates_means_no_lookup():
    catalog = _Catalog([])
    client, _ = _client(catalog, FakeOpa())
    assert client.post("/retrieve", json=_body()).status_code == 200
    assert catalog.calls == []


@pytest.mark.parametrize("value", ["yes", "true", 1, None])
def test_include_superseded_must_be_a_boolean(value):
    client, _ = _client(_Catalog([]), FakeOpa())
    assert client.post("/retrieve", json=_body(include_superseded=value)).status_code == 422
