"""The in-process retrieval explanation (add-answer-sandbox tasks 9.1 to 9.5)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from authfakes import FakeOpa, install
from fastapi.testclient import TestClient
from opencg_pipeline import app as app_module
from opencg_pipeline.providers import EmbeddingResult, RerankResult
from opencg_pipeline.stages import hybrid_retrieval
from opencg_pipeline.storage.catalog import CatalogHit
from opencg_pipeline.storage.vector import VectorHit
from opencg_shared import RetrievalRequest, openCGConfig
from opencg_shared.auth import AuthenticatedIdentity
from opencg_shared.types import IdentityContext
from opentelemetry.sdk.trace import TracerProvider

TRACER = TracerProvider().get_tracer("test")
CONF = "confidential:legal"


def _text(eid: str) -> str:
    return f"passage {eid} " + "y" * 40


def _lex(eid: str, score: float, classification: str = "internal") -> CatalogHit:
    return CatalogHit(
        entity_id=eid,
        source="git",
        source_uri=f"git://{eid}",
        title=f"Title {eid}",
        text=_text(eid),
        score=score,
        classification=classification,
    )


def _dense(eid: str, score: float, classification: str = "internal") -> VectorHit:
    return VectorHit(
        entity_id=eid,
        score=score,
        payload={
            "source": "git",
            "source_uri": f"git://{eid}",
            "title": f"Title {eid}",
            "text": _text(eid),
            "classification": classification,
        },
    )


class _Catalog:
    def __init__(self, lexical: list[CatalogHit], links: tuple[dict, dict] | None = None) -> None:
        self.lexical = lexical
        self.links = links or ({}, {})

    async def lexical_search(self, *, limit: int, **_kwargs):
        return self.lexical[:limit]

    async def live_entity_ids(self, *, tenant: str, entity_ids: list[str]) -> set[str]:
        return set(entity_ids)

    async def entity_states(self, *, entity_ids: list[str]):
        from opencg_pipeline.storage.catalog import EntityState

        live = await self.live_entity_ids(tenant="default", entity_ids=entity_ids)
        return {e: EntityState("default", None, "internal") for e in live}

    async def supersession_links(self, *, tenant: str, entity_ids: list[str]):
        return self.links


class _Vector:
    def __init__(self, hits: list[VectorHit]) -> None:
        self.hits = hits

    async def search(self, *, limit: int, **_kwargs):
        return self.hits[:limit]


class _Embeddings:
    async def embed(self, text: str) -> EmbeddingResult:
        return EmbeddingResult(vector=[0.1], tokens_in=3, model="m", provider="ollama")


class _Audit:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    async def write(self, row: dict[str, Any], **_: Any) -> int:
        self.rows.append(row)
        return len(self.rows)


class _Reranker:
    model = "fake-reranker"
    provider = "fake"

    def __init__(self, scores: list[float]) -> None:
        self.scores = scores

    async def rerank(self, query: str, documents: list[str]) -> RerankResult:
        return RerankResult(self.scores[: len(documents)], 10, self.model, self.provider, 0.0)

    async def close(self) -> None:
        return None


def _setup(
    *,
    dense: list[VectorHit],
    lexical: list[CatalogHit],
    opa: FakeOpa | None = None,
    reranker: _Reranker | None = None,
    links: tuple[dict, dict] | None = None,
) -> FakeOpa:
    app = app_module.app
    app.state.cfg = openCGConfig()
    app.state.tracer = TRACER
    app.state.catalog = _Catalog(lexical, links)
    app.state.vector = _Vector(dense)
    app.state.embeddings = _Embeddings()
    app.state.audit = _Audit()
    app.state.reranker = reranker
    install(app, opa=opa)
    return app.state.opa


@pytest.fixture(autouse=True)
def _no_reranker():
    yield
    app_module.app.state.reranker = None


def _req(top_k: int = 10, budget: int = 4000) -> RetrievalRequest:
    return RetrievalRequest(
        correlation_id="c-ex",
        identity=IdentityContext(principal="p", roles=["reader"], tenant="default"),
        tool="sandbox",
        query="amber",
        top_k=top_k,
        token_budget=budget,
    )


async def _retrieve(*, explain: bool, req: RetrievalRequest | None = None):
    auth = AuthenticatedIdentity(
        identity=IdentityContext(principal="p", roles=["reader"], tenant="default"),
        auth_method="none",
    )
    request = SimpleNamespace(
        state=SimpleNamespace(auth=auth), headers={}, app=SimpleNamespace(state=SimpleNamespace())
    )
    return await app_module.retrieve_audited(req or _req(), request, {}, explain=explain)  # type: ignore[arg-type]


def _ids(response) -> list[str]:
    return [f.entity_id for f in response.fragments]


def _summary(response) -> list[tuple[str, float, str]]:
    return [(f.entity_id, f.score, f.text) for f in response.fragments]


# --- 9.1: the recorded ranks are the legs' orders ---------------------------------------


@pytest.mark.asyncio
async def test_candidates_record_each_legs_rank_and_score():
    dense = [_dense("A", 0.9), _dense("B", 0.8), _dense("C", 0.7)]
    lexical = [_lex("B", 2.0), _lex("A", 1.0), _lex("D", 0.5)]
    candidates, _ = await hybrid_retrieval.run(
        tenant="default",
        query="q",
        top_k=10,
        catalog=_Catalog(lexical),  # type: ignore[arg-type]
        vector=_Vector(dense),  # type: ignore[arg-type]
        embeddings=_Embeddings(),  # type: ignore[arg-type]
    )
    by_id = {c.entity_id: c for c in candidates}
    dense_order = sorted((c for c in candidates if c.dense_rank), key=lambda c: c.dense_rank or 0)
    lexical_order = sorted(
        (c for c in candidates if c.lexical_rank), key=lambda c: c.lexical_rank or 0
    )
    assert [c.entity_id for c in dense_order] == ["A", "B", "C"]
    assert [c.entity_id for c in lexical_order] == ["B", "A", "D"]
    assert (by_id["A"].dense_rank, by_id["A"].lexical_rank) == (1, 2)
    assert (by_id["B"].dense_score, by_id["B"].lexical_score) == (0.8, 2.0)
    assert (by_id["C"].lexical_rank, by_id["C"].lexical_score) == (None, None)
    assert (by_id["D"].dense_rank, by_id["D"].dense_score) == (None, None)


# --- 9.2: per-fragment explanation and funnel -------------------------------------------


@pytest.mark.asyncio
async def test_both_legs_and_one_leg_only():
    _setup(
        dense=[_dense("A", 0.9), _dense("B", 0.8), _dense("C", 0.7)],
        lexical=[_lex("B", 2.0), _lex("A", 1.0), _lex("D", 0.5)],
    )
    response, _audit_id, explanation = await _retrieve(explain=True)
    assert explanation is not None
    by_id = {f.entity_id: f for f in explanation.fragments}

    # A is the 1st dense hit and the 2nd keyword hit; B the reverse.
    assert (by_id["A"].dense_rank, by_id["A"].dense_score) == (1, 0.9)
    assert (by_id["A"].lexical_rank, by_id["A"].lexical_score) == (2, 1.0)
    assert (by_id["B"].dense_rank, by_id["B"].lexical_rank) == (2, 1)
    # C came from the dense leg only; D from the keyword leg only.
    assert (by_id["C"].dense_rank, by_id["C"].lexical_rank, by_id["C"].lexical_score) == (
        3,
        None,
        None,
    )
    assert (by_id["D"].dense_rank, by_id["D"].dense_score, by_id["D"].lexical_rank) == (
        None,
        None,
        3,
    )
    assert all(f.rerank_score is None and f.replaced_superseded is False for f in by_id.values())

    # Final ranks run 1 to n in result order and match the response.
    assert [f.entity_id for f in explanation.fragments] == _ids(response)
    assert [f.final_rank for f in explanation.fragments] == [1, 2, 3, 4]
    assert [f.fused_score for f in explanation.fragments] == [f.score for f in response.fragments]
    assert [f.tokens for f in explanation.fragments] == [f.tokens for f in response.fragments]
    assert all(f.label == "" for f in explanation.fragments)

    funnel = explanation.funnel
    assert (funnel.dense, funnel.lexical, funnel.fused, funnel.returned) == (3, 3, 4, 4)
    assert (funnel.superseded_removed, funnel.beyond_top_k, funnel.rerank_cut) == (0, 0, 0)
    assert (funnel.budget_cut, funnel.budget_cut_titles) == (0, [])


@pytest.mark.asyncio
async def test_budget_cuts_are_counted_and_named():
    _setup(dense=[], lexical=[_lex(f"E{i}", 1.0) for i in range(4)])
    # Each passage is about 12 tokens, so a budget of 30 keeps two and cuts two.
    response, _, explanation = await _retrieve(explain=True, req=_req(budget=30))
    assert explanation is not None
    assert _ids(response) == ["E0", "E1"]
    assert explanation.funnel.returned == 2
    assert explanation.funnel.budget_cut == 2
    assert explanation.funnel.budget_cut_titles == ["Title E2", "Title E3"]
    assert [f.entity_id for f in explanation.fragments] == ["E0", "E1"]


@pytest.mark.asyncio
async def test_rerank_score_and_cuts_are_reported():
    reranker = _Reranker([0.1, 0.9, 0.5, 0.2])
    _setup(dense=[], lexical=[_lex(f"E{i}", 1.0) for i in range(4)], reranker=reranker)
    response, _, explanation = await _retrieve(explain=True, req=_req(top_k=2))
    assert explanation is not None
    assert _ids(response) == ["E1", "E2"]
    assert [(f.entity_id, f.rerank_score, f.final_rank) for f in explanation.fragments] == [
        ("E1", 0.9, 1),
        ("E2", 0.5, 2),
    ]
    assert explanation.funnel.rerank_cut == 2
    assert explanation.funnel.fused == 4


@pytest.mark.asyncio
async def test_beyond_top_k_is_counted():
    _setup(dense=[], lexical=[_lex(f"E{i}", 1.0) for i in range(5)])
    _, _, explanation = await _retrieve(explain=True, req=_req(top_k=3))
    assert explanation is not None
    assert (explanation.funnel.fused, explanation.funnel.beyond_top_k) == (5, 2)
    assert explanation.funnel.returned == 3


@pytest.mark.asyncio
async def test_a_version_that_replaced_an_older_one_says_so():
    documents = {
        "N": {"document": "doc-n", "doc_id": "new", "version": "2", "supersedes": ["old"]},
        "O": {"document": "doc-o", "doc_id": "old", "version": "1", "superseded_by": ["new"]},
    }
    _setup(
        dense=[],
        lexical=[_lex("O", 2.0), _lex("N", 1.0), _lex("X", 0.5)],
        links=(documents, {"doc-o": ["doc-n"]}),
    )
    response, _, explanation = await _retrieve(explain=True)
    assert explanation is not None
    assert _ids(response) == ["N", "X"]
    assert {f.entity_id: f.replaced_superseded for f in explanation.fragments} == {
        "N": True,
        "X": False,
    }
    assert explanation.funnel.superseded_removed == 1
    assert explanation.funnel.fused == 3


# --- 9.3: nothing depends on hidden rows ------------------------------------------------


def _reader_opa() -> FakeOpa:
    return FakeOpa(deny_classifications={CONF}, deny_actions={"audit.search"})


@pytest.mark.asyncio
async def test_a_hidden_first_dense_hit_leaves_the_first_visible_hit_at_rank_one():
    with_hidden_dense = [_dense("S", 0.99, CONF), _dense("A", 0.8), _dense("B", 0.7)]
    with_hidden_lexical = [_lex("S", 3.0, CONF), _lex("B", 2.0), _lex("A", 1.0)]
    _setup(dense=with_hidden_dense, lexical=with_hidden_lexical, opa=_reader_opa())
    response, _, explanation = await _retrieve(explain=True)
    assert explanation is not None
    assert _ids(response) == ["A", "B"]
    by_id = {f.entity_id: f for f in explanation.fragments}
    assert (by_id["A"].dense_rank, by_id["A"].lexical_rank) == (1, 2)
    assert (by_id["B"].dense_rank, by_id["B"].lexical_rank) == (2, 1)

    # The same catalogue without the confidential chunk gives the same ranks and counts.
    _setup(
        dense=[h for h in with_hidden_dense if h.entity_id != "S"],
        lexical=[h for h in with_hidden_lexical if h.entity_id != "S"],
        opa=_reader_opa(),
    )
    _, _, without = await _retrieve(explain=True)
    assert without is not None
    assert [
        (f.entity_id, f.final_rank, f.dense_rank, f.lexical_rank) for f in explanation.fragments
    ] == [(f.entity_id, f.final_rank, f.dense_rank, f.lexical_rank) for f in without.fragments]
    assert explanation.funnel == without.funnel
    assert (explanation.funnel.dense, explanation.funnel.lexical, explanation.funnel.fused) == (
        2,
        2,
        2,
    )


@pytest.mark.asyncio
async def test_hidden_candidates_are_not_counted_in_any_leg():
    _setup(
        dense=[_dense("S1", 0.99, CONF), _dense("A", 0.8)],
        lexical=[_lex("S2", 3.0, CONF), _lex("S3", 2.5, CONF), _lex("B", 1.0)],
        opa=_reader_opa(),
    )
    _, _, explanation = await _retrieve(explain=True)
    assert explanation is not None
    assert (explanation.funnel.dense, explanation.funnel.lexical) == (1, 1)
    assert explanation.funnel.fused == 2


@pytest.mark.asyncio
async def test_only_a_caller_allowed_audit_search_gets_the_entitlement_count():
    hits = dict(
        dense=[_dense("S", 0.99, CONF), _dense("A", 0.8)],
        lexical=[_lex("T", 3.0, CONF), _lex("U", 2.0, CONF), _lex("A", 1.0)],
    )
    admin_opa = _setup(**hits, opa=FakeOpa(deny_classifications={CONF}))
    _, _, admin = await _retrieve(explain=True)
    assert admin is not None and admin.funnel.entitlement_removed == 3
    assert {"principal": "p", "action": "audit.search", "resource": None} in admin_opa.decide_calls

    _setup(**hits, opa=_reader_opa())
    _, _, reader = await _retrieve(explain=True)
    assert reader is not None and reader.funnel.entitlement_removed is None
    # The reader's funnel is the admin's minus the entitlement step.
    assert reader.funnel == admin.funnel.model_copy(update={"entitlement_removed": None})


@pytest.mark.asyncio
async def test_entitlement_count_stays_hidden_when_the_audit_search_check_fails():
    _setup(dense=[], lexical=[_lex("A", 1.0)])
    app_module.app.state.opa.unavailable = False

    async def down(**_kwargs):
        from opencg_shared.authz import PolicyUnavailable

        raise PolicyUnavailable("down")

    app_module.app.state.opa.decide = down
    _, _, explanation = await _retrieve(explain=True)
    assert explanation is not None and explanation.funnel.entitlement_removed is None


# --- 9.4: explaining never changes the result -------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("rerank", [False, True])
async def test_explaining_never_changes_the_result(rerank: bool):
    def setup() -> None:
        _setup(
            dense=[_dense("S", 0.99, CONF), _dense("A", 0.9), _dense("B", 0.8), _dense("C", 0.7)],
            lexical=[_lex("B", 2.0), _lex("A", 1.0), _lex("D", 0.5), _lex("S", 0.4, CONF)],
            opa=FakeOpa(deny_classifications={CONF}),
            reranker=_Reranker([0.2, 0.9, 0.5, 0.1]) if rerank else None,
        )

    setup()
    plain, _, none = await _retrieve(explain=False, req=_req(top_k=3))
    assert none is None
    setup()
    explained, _, explanation = await _retrieve(explain=True, req=_req(top_k=3))
    assert explanation is not None
    assert _summary(plain) == _summary(explained)
    assert plain.final_context_hash == explained.final_context_hash
    assert [f.entity_id for f in explanation.fragments] == _ids(plain)
    assert [f.final_rank for f in explanation.fragments] == list(range(1, len(plain.fragments) + 1))
    if rerank:
        assert explanation.funnel.rerank_cut == 1


# --- 9.5: not exposed to clients --------------------------------------------------------


def test_post_retrieve_has_no_explanation_and_does_not_ask_for_one(monkeypatch):
    _setup(dense=[_dense("A", 0.9)], lexical=[_lex("A", 1.0)])
    requested: list[bool] = []
    real = app_module.retrieve_audited

    async def spy(req, request, filters, *, explain=False):
        requested.append(explain)
        return await real(req, request, filters, explain=explain)

    monkeypatch.setattr(app_module, "retrieve_audited", spy)
    client = TestClient(app_module.app, raise_server_exceptions=False)
    resp = client.post(
        "/retrieve",
        json={
            "correlation_id": "c1",
            "identity": {"principal": "p", "roles": ["reader"], "tenant": "default"},
            "tool": "retrieve_for_context",
            "query": "amber",
        },
    )
    assert resp.status_code == 200
    assert requested == [False]
    assert "explanation" not in resp.json()
    assert "explanation" not in RetrievalRequest.model_fields
