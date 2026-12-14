"""The rerank stage, with a fake Reranker (any object implementing the protocol)."""

from __future__ import annotations

import httpx
import pytest
from opencg_pipeline.providers import RerankResponseError, RerankResult
from opencg_pipeline.stages import rerank
from opencg_pipeline.stages.hybrid_retrieval import Candidate


def _c(eid: str, text: str | None = None, score: float = 0.0) -> Candidate:
    return Candidate(
        entity_id=eid,
        score=score,
        source="git",
        source_uri=f"git://r/{eid}.md",
        title=eid,
        text=text if text is not None else f"text of {eid}",
        classification="internal",
        via=["dense"],
    )


class FakeReranker:
    """Not a RerankApiClient: the stage depends only on the protocol."""

    model = "fake-reranker"
    provider = "fake"

    def __init__(self, scores=None, error: BaseException | None = None, tokens: int = 42):
        self.scores = scores
        self.error = error
        self.tokens = tokens
        self.calls: list[tuple[str, list[str]]] = []

    async def rerank(self, query: str, documents: list[str]) -> RerankResult:
        self.calls.append((query, documents))
        if self.error is not None:
            raise self.error
        return RerankResult(list(self.scores), self.tokens, self.model, self.provider, 0.0)

    async def close(self) -> None:
        return None


async def _run(reranker, candidates, top_k=2, max_chars=2000, query="q"):
    return await rerank.run(
        reranker=reranker, query=query, candidates=candidates, top_k=top_k, max_chars=max_chars
    )


@pytest.mark.parametrize(
    ("top_k", "candidates", "expected"), [(5, 20, 20), (20, 20, 20), (30, 20, 30), (150, 300, 200)]
)
def test_pool_size(top_k, candidates, expected):
    assert rerank.pool_size(top_k, candidates) == expected


@pytest.mark.asyncio
async def test_orders_by_score_and_cuts_to_top_k():
    a, b, c = _c("A", score=0.3), _c("B", score=0.2), _c("C", score=0.1)
    fake = FakeReranker([0.1, 0.9, 0.5])
    out = await _run(fake, [a, b, c], top_k=2)
    assert [x.entity_id for x in out.kept] == ["B", "C"]
    assert out.decisions == [
        {"entity_id": "A", "decision": "drop", "reason": "rerank_cut", "rerank_score": 0.1}
    ]
    assert out.scores == {"A": 0.1, "B": 0.9, "C": 0.5}
    assert out.called and not out.fallback
    assert (out.tokens_in, out.candidates_in) == (42, 3)
    assert len(fake.calls) == 1
    # The fused score is left alone.
    assert [x.score for x in out.kept] == [0.2, 0.1]


@pytest.mark.asyncio
async def test_a_candidate_from_deep_in_the_pool_can_come_first():
    pool = [_c(f"E{i}") for i in range(20)]
    scores = [0.0] * 20
    scores[14] = 5.0
    out = await _run(FakeReranker(scores), pool, top_k=5)
    assert out.kept[0].entity_id == "E14"
    assert len(out.kept) == 5
    assert len([d for d in out.decisions if d["reason"] == "rerank_cut"]) == 15


@pytest.mark.asyncio
async def test_ties_keep_fused_order():
    out = await _run(FakeReranker([1.0, 1.0, 1.0]), [_c("A"), _c("B"), _c("C")], top_k=3)
    assert [x.entity_id for x in out.kept] == ["A", "B", "C"]


@pytest.mark.asyncio
async def test_scoring_text_and_query_are_cut_but_fragments_are_not():
    long_text = "x" * 300
    fake = FakeReranker([0.2, 0.1])
    out = await _run(fake, [_c("A", long_text), _c("B")], max_chars=100, query="q" * 1500)
    query, documents = fake.calls[0]
    assert query == "q" * 1000
    assert documents[0] == "x" * 100
    assert out.kept[0].text == long_text


@pytest.mark.asyncio
@pytest.mark.parametrize("n", [0, 1])
async def test_fewer_than_two_candidates_skip_the_call(n):
    fake = FakeReranker([1.0])
    cands = [_c("A")][:n]
    out = await _run(fake, cands)
    assert fake.calls == []
    assert out.kept == cands
    assert not out.called and not out.fallback
    assert out.decisions == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (httpx.ConnectError("refused"), "transport"),
        (httpx.ReadTimeout("slow"), "timeout"),
        (
            httpx.HTTPStatusError(
                "500",
                request=httpx.Request("POST", "http://r/v1/rerank"),
                response=httpx.Response(500),
            ),
            "500",
        ),
        (RerankResponseError("index missing"), "invalid_response"),
        (RuntimeError("bug"), "RuntimeError"),
    ],
)
async def test_any_reranker_error_falls_back_to_fused_order(error, reason):
    cands = [_c("A"), _c("B"), _c("C")]
    out = await _run(FakeReranker(error=error), cands, top_k=2)
    assert [x.entity_id for x in out.kept] == ["A", "B"]
    assert out.decisions == [{"entity_id": "C", "decision": "drop", "reason": "beyond_top_k"}]
    assert out.fallback_reason == reason
    assert not out.called
    assert out.scores == {}


@pytest.mark.asyncio
async def test_a_score_count_mismatch_falls_back():
    out = await _run(FakeReranker([0.5]), [_c("A"), _c("B")], top_k=1)
    assert out.fallback_reason == "invalid_response"
    assert [x.entity_id for x in out.kept] == ["A"]


@pytest.mark.asyncio
async def test_span_attributes_per_path():
    fake = FakeReranker([0.1, 0.9])
    scored = await _run(fake, [_c("A"), _c("B")], top_k=1)
    attrs = rerank.span_attributes(scored, fake, cost_usd=0.0)
    assert attrs == {
        "candidates_in": 2,
        "kept": 1,
        "cut": 1,
        "model": "fake-reranker",
        "provider": "fake",
        "fallback": False,
        "tokens_in": 42,
        "cost_usd": 0.0,
        "cost_priced": True,
    }
    unpriced = rerank.span_attributes(scored, fake, cost_usd=None)
    assert unpriced["cost_usd"] == -1.0
    assert unpriced["cost_priced"] is False

    skipped = await _run(fake, [_c("A")])
    attrs = rerank.span_attributes(skipped, fake, cost_usd=None)
    assert attrs["tokens_in"] == 0 and attrs["fallback"] is False
    assert "cost_usd" not in attrs

    failed = await _run(FakeReranker(error=httpx.ConnectError("x")), [_c("A"), _c("B")])
    attrs = rerank.span_attributes(failed, fake, cost_usd=None)
    assert attrs["fallback"] is True and attrs["fallback_reason"] == "transport"
    assert attrs["tokens_in"] == 0 and "cost_usd" not in attrs


@pytest.mark.asyncio
async def test_stage_usage_counts_only_a_scored_call():
    fake = FakeReranker([0.1, 0.9], tokens=3400)
    scored = await _run(fake, [_c("A"), _c("B")])
    usage = rerank.stage_usage(scored, fake, tenant="t", latency_ms=5)
    assert (usage.stage, usage.model, usage.provider, usage.tokens_in) == (
        "rerank",
        "fake-reranker",
        "fake",
        3400,
    )
    failed = await _run(FakeReranker(error=httpx.ConnectError("x")), [_c("A"), _c("B")])
    usage = rerank.stage_usage(failed, fake, tenant="t", latency_ms=5)
    assert (usage.model, usage.provider, usage.tokens_in, usage.cost_usd) == (None, None, 0, None)
