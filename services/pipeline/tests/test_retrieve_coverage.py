"""/retrieve with the answerability coverage switch (add-answerability-check)."""

from __future__ import annotations

import re
from typing import Any

from authfakes import FakeOpa, install
from fastapi.testclient import TestClient
from opencg_pipeline import app as app_module
from opencg_pipeline.providers import EmbeddingResult
from opencg_pipeline.storage.catalog import EntityState
from opencg_pipeline.storage.vector import VectorHit
from opencg_shared import openCGConfig
from opentelemetry import trace

PUBLIC_FEE = "The NSF fee for a returned cheque is $45. " * 4
SECRET_KESTREL = "Project Kestrel fee schedule, confidential. " * 4


class _Embeddings:
    def __init__(self) -> None:
        self.calls = 0

    async def embed(self, text: str) -> EmbeddingResult:
        self.calls += 1
        return EmbeddingResult(
            vector=[0.1, 0.2], tokens_in=7, model="nomic-embed-text", provider="ollama"
        )


class _Vector:
    def __init__(self, hits: list[VectorHit]) -> None:
        self.hits = hits

    async def search(self, *, sources: Any, vector: list[float], limit: int, **_kwargs):
        return self.hits[:limit]


class _Catalog:
    """Keyword leg returns nothing; term support counts words the way a test can check."""

    async def supersession_links(self, *, tenant: str, entity_ids: list[str]):
        return {}, {}

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.term_calls: list[dict[str, Any]] = []

    async def lexical_search(self, **_kwargs):
        return []

    async def entity_states(self, *, entity_ids: list[str]) -> dict[str, EntityState]:
        return {eid: EntityState("default", None, "internal") for eid in entity_ids}

    async def query_term_support(self, *, query: str, texts: list[str], max_terms: int):
        self.term_calls.append({"query": query, "texts": texts, "max_terms": max_terms})
        if self.fail:
            raise RuntimeError("pool closed")
        stop = {"what", "is", "the"}
        words = [w for w in re.findall(r"[A-Za-z]+", query) if w.lower() not in stop]
        return [(w, sum(w.lower() in t.lower() for t in texts)) for w in words][:max_terms]


class _Audit:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    async def write(self, row: dict[str, Any], *, context_fragments=None) -> int:
        self.rows.append(row)
        return len(self.rows)


def _hit(eid: str, text: str, classification: str, score: float) -> VectorHit:
    return VectorHit(
        entity_id=eid,
        score=score,
        payload={
            "source": "git",
            "source_uri": f"{eid}.md",
            "title": None,
            "text": text,
            "classification": classification,
        },
    )


HITS = [
    _hit("pub", PUBLIC_FEE, "public", 0.74),
    _hit("sec", SECRET_KESTREL, "confidential:payments", 0.81),
]


def _client(
    *,
    enabled: bool,
    hits: list[VectorHit] | None = None,
    opa: FakeOpa | None = None,
    catalog: _Catalog | None = None,
):
    cat = catalog or _Catalog()
    audit = _Audit()
    embeddings = _Embeddings()
    app = app_module.app
    app.state.cfg = openCGConfig(retrieval={"coverage": {"enabled": enabled}})
    app.state.tracer = trace.get_tracer("test-retrieve-coverage")
    app.state.catalog = cat
    app.state.vector = _Vector(HITS if hits is None else hits)
    app.state.embeddings = embeddings
    app.state.audit = audit
    install(app, opa=opa)
    return TestClient(app, raise_server_exceptions=False), cat, audit, embeddings


def _post(client: TestClient, query: str = "What is the Kestrel fee?", **extra: Any):
    body = {
        "correlation_id": "c-cov",
        "identity": {"principal": "p", "roles": ["reader"], "tenant": "default"},
        "tool": "retrieve_for_context",
        "query": query,
        **extra,
    }
    resp = client.post("/retrieve", json=body)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _stages(body: dict) -> list[str]:
    return [s["stage"] for s in body["usage"]["by_stage"]]


def test_off_by_default_runs_no_query_and_returns_null():
    client, catalog, _, _ = _client(enabled=False)
    body = _post(client)
    assert body["coverage"] is None
    assert catalog.term_calls == []
    assert "coverage" not in _stages(body)


def test_on_reports_terms_from_the_returned_fragments_only():
    deny = FakeOpa(deny_classifications={"confidential:payments"})
    client, catalog, _, _ = _client(enabled=True, opa=deny)
    body = _post(client)
    assert [f["entity_id"] for f in body["fragments"]] == ["pub"]
    # The denied candidate's text never reaches the coverage query.
    assert catalog.term_calls[0]["texts"] == [PUBLIC_FEE]
    cov = body["coverage"]
    assert cov["terms"] == [{"term": "Kestrel", "fragments": 0}, {"term": "fee", "fragments": 1}]
    assert cov["term_coverage"] == 0.5
    assert cov["top_dense_score"] == 0.74
    assert cov["level"] == "partial"
    assert '"Kestrel"' in cov["note"]
    assert "Project" not in cov["note"]


def test_budget_dropped_candidates_do_not_count():
    client, catalog, _, _ = _client(enabled=True)
    # Each fragment is about 44 tokens; the budget fits only the first-ranked, "pub".
    body = _post(client, token_budget=60)
    assert [f["entity_id"] for f in body["fragments"]] == ["pub"]
    assert catalog.term_calls[0]["texts"] == [PUBLIC_FEE]
    assert body["coverage"]["terms"][0] == {"term": "Kestrel", "fragments": 0}


def test_same_none_note_whether_nothing_matched_or_everything_was_denied():
    empty_client, empty_catalog, _, _ = _client(enabled=True, hits=[])
    nothing = _post(empty_client)["coverage"]
    deny_all = FakeOpa(deny_classifications={"public", "confidential:payments"})
    denied_client, denied_catalog, _, _ = _client(enabled=True, opa=deny_all)
    denied = _post(denied_client)["coverage"]
    assert nothing == denied
    assert nothing["level"] == "none"
    assert nothing["terms"] == [] and nothing["term_coverage"] is None
    assert empty_catalog.term_calls == [] and denied_catalog.term_calls == []


def test_on_makes_the_same_model_calls_and_writes_the_same_audit_row():
    off_client, _, off_audit, off_embed = _client(enabled=False)
    off = _post(off_client)
    on_client, _, on_audit, on_embed = _client(enabled=True)
    on = _post(on_client)
    assert off_embed.calls == on_embed.calls == 1
    stage = next(s for s in on["usage"]["by_stage"] if s["stage"] == "coverage")
    assert (stage["model"], stage["provider"], stage["tokens_in"], stage["tokens_out"]) == (
        None,
        None,
        0,
        0,
    )
    assert on["usage"]["by_provider"] == off["usage"]["by_provider"]
    off_row, on_row = off_audit.rows[-1], on_audit.rows[-1]
    assert set(on_row) == set(off_row)
    for key in ("candidate_ids", "final_entity_ids", "final_context_hash", "outcome"):
        assert on_row[key] == off_row[key]


def test_failing_coverage_query_still_returns_fragments():
    client, _, audit, _ = _client(enabled=True, catalog=_Catalog(fail=True))
    body = _post(client)
    assert body["coverage"] is None
    assert len(body["fragments"]) == 2
    assert "coverage" in _stages(body)
    assert audit.rows[-1]["outcome"] == "ok"
