"""/retrieve with the rerank and compression stages (add-rerank-and-compression)."""

from __future__ import annotations

from datetime import date
from typing import Any

import httpx
import pytest
from authfakes import FakeOpa, install
from fastapi.testclient import TestClient
from opencg_pipeline import app as app_module
from opencg_pipeline.providers import EmbeddingResult, RerankResult
from opencg_pipeline.stages.hybrid_retrieval import candidate_limit
from opencg_pipeline.storage.catalog import CatalogHit, EntityState
from opencg_shared import metrics, openCGConfig, pricing
from opencg_shared.config import PriceEntry
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

_EXPORTER = InMemorySpanExporter()
_PROVIDER = TracerProvider()
_PROVIDER.add_span_processor(SimpleSpanProcessor(_EXPORTER))


def _price(provider: str, model: str) -> PriceEntry:
    return PriceEntry(
        provider=provider,
        model=model,
        input_usd_per_1k=0,
        output_usd_per_1k=0,
        source="test",
        as_of=date(2026, 12, 10),
    )


@pytest.fixture(autouse=True)
def _state():
    pricing.configure([_price("ollama", "m"), _price("fake", "fake-reranker")])
    _EXPORTER.clear()
    yield
    app_module.app.state.reranker = None
    pricing.reset()


def _hit(eid: str, classification: str = "internal", text: str | None = None) -> CatalogHit:
    return CatalogHit(
        entity_id=eid,
        source="git",
        source_uri=f"git://{eid}",
        title=eid,
        text=text if text is not None else f"passage {eid} " + "y" * 40,
        score=1.0,
        classification=classification,
    )


class _Catalog:
    async def supersession_links(self, *, tenant: str, entity_ids: list[str]):
        return {}, {}

    def __init__(self, hits: list[CatalogHit]) -> None:
        self.hits = hits
        self.limits: list[int] = []

    async def lexical_search(self, *, tenant: str, query: str, limit: int, **_kwargs):
        self.limits.append(limit)
        return self.hits[:limit]

    async def entity_states(self, *, entity_ids: list[str]) -> dict[str, EntityState]:
        return {eid: EntityState("default", None, "internal") for eid in entity_ids}


class _Vector:
    async def search(self, **_kwargs):
        return []


class _Embeddings:
    async def embed(self, text: str) -> EmbeddingResult:
        return EmbeddingResult(
            vector=[0.1], tokens_in=3, model="m", provider="ollama", cost_usd=0.0
        )


class _Audit:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    async def write(self, row: dict[str, Any], *, context_fragments=None) -> int:
        self.rows.append(row)
        return len(self.rows)


class FakeReranker:
    model = "fake-reranker"
    provider = "fake"

    def __init__(self, scores=None, error: BaseException | None = None, tokens: int = 3400):
        self.scores = scores
        self.error = error
        self.tokens = tokens
        self.calls: list[tuple[str, list[str]]] = []

    async def rerank(self, query: str, documents: list[str]) -> RerankResult:
        self.calls.append((query, documents))
        if self.error is not None:
            raise self.error
        scores = self.scores(len(documents)) if callable(self.scores) else list(self.scores)
        return RerankResult(scores, self.tokens, self.model, self.provider, 0.0)

    async def close(self) -> None:
        return None


def _client(hits, *, reranker=None, opa=None, compression=False, candidates=20):
    app = app_module.app
    cfg = openCGConfig()
    cfg.retrieval.rerank.candidates = candidates
    cfg.retrieval.compression.enabled = compression
    catalog, audit, opa = _Catalog(hits), _Audit(), opa or FakeOpa()
    app.state.cfg = cfg
    app.state.tracer = _PROVIDER.get_tracer("opencg-pipeline")
    app.state.catalog = catalog
    app.state.vector = _Vector()
    app.state.embeddings = _Embeddings()
    app.state.audit = audit
    app.state.reranker = reranker
    install(app, opa=opa)
    return TestClient(app, raise_server_exceptions=False), audit, catalog, opa


def _body(top_k: int, budget: int = 4000, query: str = "q") -> dict[str, Any]:
    return {
        "correlation_id": "c-rr",
        "identity": {"principal": "p", "roles": ["reader"], "tenant": "default"},
        "tool": "retrieve_for_context",
        "query": query,
        "top_k": top_k,
        "token_budget": budget,
    }


def _span(name: str):
    return next(s for s in _EXPORTER.get_finished_spans() if s.name == name)


def _spans(name: str):
    return [s for s in _EXPORTER.get_finished_spans() if s.name == name]


def _stage_count(stage: str) -> float:
    return (
        metrics.REGISTRY.get_sample_value("opencg_stage_latency_seconds_count", {"stage": stage})
        or 0.0
    )


def _rerank_tokens() -> float:
    return (
        metrics.REGISTRY.get_sample_value(
            "opencg_tokens_total",
            {
                "stage": "rerank",
                "model": "fake-reranker",
                "provider": "fake",
                "tenant": "default",
                "direction": "in",
            },
        )
        or 0.0
    )


def _decisions(audit) -> dict[str, dict]:
    return {d["entity_id"]: d for d in audit.rows[-1]["candidate_decisions"]}


def _fused(rank: int) -> float:
    """Reciprocal rank fusion score of a lexical-only hit at 0-based `rank`."""
    return 1.0 / (60 + rank + 1)


def test_switches_off_leave_retrieval_unchanged():
    hits = [_hit(f"E{i}") for i in range(25)]
    client, audit, catalog, opa = _client(hits)
    resp = client.post("/retrieve", json=_body(5))
    assert resp.status_code == 200
    body = resp.json()
    assert [f["entity_id"] for f in body["fragments"]] == ["E0", "E1", "E2", "E3", "E4"]
    assert [s["stage"] for s in body["usage"]["by_stage"]] == [
        "identity",
        "hybrid_retrieval",
        "supersession",
        "entitle",
        "assemble",
    ]
    assert catalog.limits == [candidate_limit(5, backfill=True, overfetch=3)]
    assert len(opa.entitle_calls[0]["candidates"]) == 15
    assert _spans("pipeline.rerank") == [] and _spans("pipeline.compress") == []
    row = audit.rows[-1]
    assert "reranker" not in row["model_versions"]
    assert row["retriever_versions"]["pipeline"] == app_module._VERSION
    assert row["retriever_versions"]["supersession"] == "exclude"
    assert "compress" not in row["retriever_versions"]


def test_rerank_pool_sizes_retrieval_and_entitlement_and_reorders():
    hits = [_hit(f"E{i}") for i in range(25)]

    def scores(n):
        s = [0.0] * n
        s[14] = 5.0
        return s

    fake = FakeReranker(scores)
    tokens_before = _rerank_tokens()
    latency_before = _stage_count("rerank")
    client, audit, catalog, opa = _client(hits, reranker=fake)
    resp = client.post("/retrieve", json=_body(5))
    assert resp.status_code == 200
    body = resp.json()

    # Pool = max(5, 20) = 20: retrieval is sized from it, entitlement keeps 20.
    assert catalog.limits == [candidate_limit(20, backfill=True, overfetch=3)]
    assert len(opa.entitle_calls) == 1
    assert len(opa.entitle_calls[0]["candidates"]) == 25
    assert len(fake.calls) == 1 and len(fake.calls[0][1]) == 20
    assert _span("pipeline.entitle").attributes["short"] == 0

    frags = body["fragments"]
    assert frags[0]["entity_id"] == "E14"
    assert len(frags) == 5
    # The fused score is unchanged.
    assert frags[0]["score"] == pytest.approx(_fused(14))

    row = audit.rows[-1]
    assert row["candidate_ids"] == [f"E{i}" for i in range(25)]
    decisions = _decisions(audit)
    assert [decisions[f"E{i}"]["reason"] for i in range(20, 25)] == ["beyond_top_k"] * 5
    cut = [d for d in decisions.values() if d.get("reason") == "rerank_cut"]
    assert len(cut) == 15 and all("rerank_score" in d for d in cut)
    assert decisions["E14"]["decision"] == "include"
    assert decisions["E14"]["rerank_score"] == 5.0
    assert all("rerank_score" not in decisions[f"E{i}"] for i in range(20, 25))
    assert len(row["candidate_decisions"]) == 25
    assert row["model_versions"]["reranker"] == "fake-reranker"

    stage = next(s for s in body["usage"]["by_stage"] if s["stage"] == "rerank")
    assert (stage["model"], stage["provider"], stage["tokens_in"], stage["cost_usd"]) == (
        "fake-reranker",
        "fake",
        3400,
        0.0,
    )
    assert body["usage"]["total_tokens_in"] == 3 + 3400
    assert body["usage"]["cost_complete"] is True
    assert {p["provider"] for p in body["usage"]["by_provider"]} == {"ollama", "fake"}
    assert row["tokens_in"] == 3 + 3400
    assert _rerank_tokens() == tokens_before + 3400

    span = _span("pipeline.rerank")
    for key in ("candidates_in", "kept", "cut", "model", "provider", "tokens_in", "cost_usd"):
        assert key in span.attributes
    assert span.attributes["fallback"] is False
    assert (span.attributes["candidates_in"], span.attributes["kept"]) == (20, 5)
    assert "latency_ms" in span.attributes
    assert (span.attributes["cost_usd"], span.attributes["cost_priced"]) == (0.0, True)
    assert _stage_count("rerank") == latency_before + 1


def test_unpriced_reranker_is_shown_as_unpriced():
    pricing.configure([_price("ollama", "m")])  # no row for the reranker
    hits = [_hit(f"E{i}") for i in range(3)]
    client, audit, _, _ = _client(hits, reranker=FakeReranker([0.1, 0.2, 0.3]))
    body = client.post("/retrieve", json=_body(2)).json()
    stage = next(s for s in body["usage"]["by_stage"] if s["stage"] == "rerank")
    assert stage["cost_usd"] is None
    assert body["usage"]["cost_complete"] is False
    span = _span("pipeline.rerank")
    assert (span.attributes["cost_usd"], span.attributes["cost_priced"]) == (-1.0, False)


def test_rerank_pool_with_backfill_off():
    hits = [_hit(f"E{i}") for i in range(25)]
    fake = FakeReranker(lambda n: [0.0] * n)
    client, _, catalog, opa = _client(hits, reranker=fake)
    client.app.state.cfg.retrieval.basics.entitle_backfill = False
    assert client.post("/retrieve", json=_body(5)).status_code == 200
    # Without backfill, retrieval asks for the pool (20) and entitle keeps every allowed one.
    assert catalog.limits == [20]
    assert len(opa.entitle_calls[0]["candidates"]) == 20
    assert len(fake.calls[0][1]) == 20
    assert _span("pipeline.entitle").attributes["short"] == 0


def test_short_with_backfill_off_and_rerank_on():
    hits = [_hit(f"A{i}") for i in range(6)]
    client, _, _, _ = _client(hits, reranker=FakeReranker(lambda n: [0.0] * n))
    client.app.state.cfg.retrieval.basics.entitle_backfill = False
    assert client.post("/retrieve", json=_body(10)).status_code == 200
    assert _span("pipeline.entitle").attributes["short"] == 4


def test_short_is_measured_against_top_k():
    hits = [_hit(f"A{i}") for i in range(6)] + [
        _hit(f"S{i}", "confidential:legal") for i in range(10)
    ]
    opa = FakeOpa(deny_classifications={"confidential:legal"})
    client, _, _, _ = _client(hits, reranker=FakeReranker(lambda n: [0.0] * n), opa=opa)
    assert client.post("/retrieve", json=_body(10)).status_code == 200
    assert _span("pipeline.entitle").attributes["short"] == 4


def test_denied_text_never_reaches_the_reranker():
    hits = [_hit("secret", "confidential:legal", text="TOP SECRET MERGER"), _hit("a"), _hit("b")]
    fake = FakeReranker(lambda n: [1.0] * n)
    opa = FakeOpa(deny_classifications={"confidential:legal"})
    client, audit, _, _ = _client(hits, reranker=fake, opa=opa)
    resp = client.post("/retrieve", json=_body(2))
    assert [f["entity_id"] for f in resp.json()["fragments"]] == ["a", "b"]
    assert all("TOP SECRET" not in doc for doc in fake.calls[0][1])
    assert _decisions(audit)["secret"]["decision"] == "deny"


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError("refused"),
        httpx.ReadTimeout("slow"),
        RuntimeError("bug"),
    ],
)
def test_rerank_failure_falls_back_to_fused_order(error):
    hits = [_hit(f"E{i}") for i in range(5)]
    before = _stage_count("rerank")
    client, audit, _, _ = _client(hits, reranker=FakeReranker(error=error))
    resp = client.post("/retrieve", json=_body(2))
    assert resp.status_code == 200
    body = resp.json()
    assert [f["entity_id"] for f in body["fragments"]] == ["E0", "E1"]
    decisions = _decisions(audit)
    assert {decisions[f"E{i}"]["reason"] for i in range(2, 5)} == {"beyond_top_k"}
    assert all("rerank_score" not in d for d in decisions.values())
    assert "reranker" not in audit.rows[-1]["model_versions"]
    stage = next(s for s in body["usage"]["by_stage"] if s["stage"] == "rerank")
    assert (stage["model"], stage["provider"], stage["tokens_in"]) == (None, None, 0)
    assert body["usage"]["cost_complete"] is True
    span = _span("pipeline.rerank")
    assert span.attributes["fallback"] is True
    assert span.attributes["fallback_reason"]
    assert span.attributes["tokens_in"] == 0 and "cost_usd" not in span.attributes
    assert _stage_count("rerank") == before + 1


def test_one_allowed_candidate_skips_the_call_and_still_names_the_reranker():
    fake = FakeReranker([1.0])
    before = _stage_count("rerank")
    client, audit, _, _ = _client([_hit("only")], reranker=fake)
    body = client.post("/retrieve", json=_body(5)).json()
    assert fake.calls == []
    assert [f["entity_id"] for f in body["fragments"]] == ["only"]
    stage = next(s for s in body["usage"]["by_stage"] if s["stage"] == "rerank")
    assert (stage["model"], stage["provider"]) == (None, None)
    assert audit.rows[-1]["model_versions"]["reranker"] == "fake-reranker"
    assert _span("pipeline.rerank").attributes["tokens_in"] == 0
    assert _stage_count("rerank") == before + 1


def test_compression_without_rerank_drops_duplicates_and_marks_the_audit_row():
    hits = [_hit("a", text="Fee is $48."), _hit("b", text="fee IS  $48."), _hit("c", text="Other.")]
    before = _stage_count("compress")
    client, audit, _, _ = _client(hits, compression=True)
    body = client.post("/retrieve", json=_body(5)).json()
    assert [f["entity_id"] for f in body["fragments"]] == ["a", "c"]
    dup = _decisions(audit)["b"]
    assert isinstance(dup.pop("score"), float)  # replay needs a score on every decision
    assert dup == {"entity_id": "b", "decision": "drop", "reason": "duplicate"}
    assert audit.rows[-1]["retriever_versions"]["compress"] == "1"
    stage = next(s for s in body["usage"]["by_stage"] if s["stage"] == "compress")
    assert (stage["model"], stage["tokens_in"]) == (None, 0)
    span = _span("pipeline.compress")
    assert span.attributes["duplicates"] == 1
    assert span.attributes["truncated"] == 0
    assert _stage_count("compress") == before + 1


def test_truncated_fragment_keeps_its_audit_fields_after_assembly():
    hits = [_hit("a", text="a" * 4000), _hit("b", text="b" * 4000)]
    client, audit, _, _ = _client(hits, compression=True)
    body = client.post("/retrieve", json=_body(5, budget=200)).json()
    frags = body["fragments"]
    assert [f["entity_id"] for f in frags] == ["a"]
    assert frags[0]["text"].endswith(" […]")
    assert frags[0]["tokens"] <= 200
    decisions = _decisions(audit)
    assert decisions["a"]["decision"] == "include"
    assert decisions["a"]["truncated"] is True
    assert decisions["a"]["original_tokens"] == 1000
    assert decisions["b"]["reason"] == "budget_exhausted"


def test_rerank_then_compression():
    hits = [_hit("a", text="same text"), _hit("b", text="Same  text"), _hit("c", text="other")]
    fake = FakeReranker([0.1, 0.9, 0.5])  # b, c, a
    client, audit, _, _ = _client(hits, reranker=fake, compression=True)
    body = client.post("/retrieve", json=_body(3)).json()
    # b ranks above a after rerank, so a is the duplicate.
    assert [f["entity_id"] for f in body["fragments"]] == ["b", "c"]
    decisions = _decisions(audit)
    assert decisions["a"]["reason"] == "duplicate"
    assert decisions["a"]["rerank_score"] == 0.1
    stages = [s["stage"] for s in body["usage"]["by_stage"]]
    assert stages.index("rerank") < stages.index("compress") < stages.index("assemble")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("allowed", "top_k", "short_of", "kept", "short"),
    [
        (6, 20, 10, 6, 4),  # rerank pool of 20, caller asked for 10
        (25, 20, 10, 20, 0),
        (6, 10, None, 6, 4),  # no short_of: measured against top_k, as before
        (0, 20, 10, 0, 10),  # no candidates, no OPA call
        (6, None, 10, 6, 4),  # rerank on, backfill off: keep all, short against top_k
        (0, None, 10, 0, 10),
        (6, None, None, 6, 0),  # rerank off, backfill off: as before
    ],
)
async def test_entitle_keeps_the_pool_and_measures_short_against_short_of(
    allowed, top_k, short_of, kept, short
):
    from opencg_pipeline.stages import entitle
    from opencg_pipeline.stages.hybrid_retrieval import Candidate
    from opencg_shared import IdentityContext

    cands = [
        Candidate(f"E{i}", 1.0, "git", f"git://E{i}", None, "t", "internal", ["dense"])
        for i in range(allowed)
    ]
    out = await entitle.run(
        opa=FakeOpa(),
        identity=IdentityContext(principal="p", roles=["reader"], tenant="default"),
        auth_method="none",
        tool="retrieve_for_context",
        correlation_id="c",
        candidates=cands,
        top_k=top_k,
        short_of=short_of,
    )
    assert (len(out.allowed), out.short) == (kept, short)


def test_history_mode_keeps_superseded_versions_last_after_rerank():
    hits = [_hit(f"E{i}") for i in range(6)]
    # History mode hands the reranker E0 last; score it highest.
    fake = FakeReranker(lambda n: [0.0] * (n - 1) + [10.0])
    client, _, catalog, _ = _client(hits, reranker=fake)

    async def links(*, tenant: str, entity_ids: list[str]):
        return {"E0": {"document": "E0", "doc_id": "fee-v1", "superseded_by": ["fee"]}}, {
            "E0": ["E1"]
        }

    catalog.supersession_links = links
    resp = client.post("/retrieve", json={**_body(3), "include_superseded": True})
    assert resp.status_code == 200
    fragments = resp.json()["fragments"]
    assert [f["entity_id"] for f in fragments] == ["E1", "E2", "E0"]
    assert fragments[-1]["version"]["status"] == "superseded"
