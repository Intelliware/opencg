"""Stage 5a: rerank (add-rerank-and-compression, design D2, D3, D5, D6).

Runs after the entitle stage, so the reranker only reads text the caller may
read. The entitle stage keeps up to `pool_size(top_k, candidates)` allowed
candidates; this stage scores them in one call and keeps the `top_k` best.
On any reranker error it falls back to fused order: reranking only reorders
allowed candidates, so a fallback can't widen access.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from opencg_shared import StageUsage, record_stage_tokens

from opencg_pipeline.providers import Reranker, RerankResponseError, provider_error_code
from opencg_pipeline.stages.hybrid_retrieval import Candidate

log = logging.getLogger(__name__)

# Keeps each (query, passage) pair inside the reranker's per-pair context (design D9).
QUERY_MAX_CHARS = 1000
_POOL_CAP = 200


def pool_size(top_k: int, candidates: int) -> int:
    """How many allowed candidates the entitle stage keeps for the reranker."""
    return min(max(top_k, candidates), _POOL_CAP)


@dataclass
class RerankOutcome:
    kept: list[Candidate]  # at most top_k, in final order
    decisions: list[dict]  # drops: `rerank_cut` after a scored call, `beyond_top_k` on fallback
    candidates_in: int
    scores: dict[str, float] = field(default_factory=dict)  # entity_id -> score, scored calls only
    tokens_in: int = 0
    called: bool = False  # a call returned scores
    fallback_reason: str | None = None

    @property
    def fallback(self) -> bool:
        return self.fallback_reason is not None


async def run(
    *,
    reranker: Reranker,
    query: str,
    candidates: list[Candidate],
    top_k: int,
    max_chars: int,
) -> RerankOutcome:
    """Order the allowed candidates by rerank score and keep the first `top_k`."""
    if len(candidates) < 2:
        return RerankOutcome(
            kept=list(candidates[:top_k]), decisions=[], candidates_in=len(candidates)
        )
    try:
        result = await reranker.rerank(
            query[:QUERY_MAX_CHARS], [c.text[:max_chars] for c in candidates]
        )
        if len(result.scores) != len(candidates):
            raise RerankResponseError(
                f"reranker returned {len(result.scores)} scores for {len(candidates)} documents"
            )
    except Exception as exc:
        reason = provider_error_code(exc) or type(exc).__name__
        log.warning("rerank failed (%s); falling back to fused order: %s", reason, exc)
        return RerankOutcome(
            kept=candidates[:top_k],
            decisions=[
                {"entity_id": c.entity_id, "decision": "drop", "reason": "beyond_top_k"}
                for c in candidates[top_k:]
            ],
            candidates_in=len(candidates),
            fallback_reason=reason,
        )
    scores = {c.entity_id: s for c, s in zip(candidates, result.scores, strict=True)}
    # sorted() is stable, so equal scores keep fused order.
    ranked = sorted(candidates, key=lambda c: scores[c.entity_id], reverse=True)
    return RerankOutcome(
        kept=ranked[:top_k],
        decisions=[
            {
                "entity_id": c.entity_id,
                "decision": "drop",
                "reason": "rerank_cut",
                "rerank_score": scores[c.entity_id],
            }
            for c in ranked[top_k:]
        ],
        candidates_in=len(candidates),
        scores=scores,
        tokens_in=result.tokens_in,
        called=True,
    )


def span_attributes(
    outcome: RerankOutcome, reranker: Reranker, *, cost_usd: float | None
) -> dict[str, object]:
    """The `pipeline.rerank` attributes for the path taken (design D6). `cost_usd` is
    the stage's price-table cost from `stage_usage`, so the span and the envelope agree."""
    attrs: dict[str, object] = {
        "candidates_in": outcome.candidates_in,
        "kept": len(outcome.kept),
        "cut": outcome.candidates_in - len(outcome.kept),
        "model": reranker.model,
        "provider": reranker.provider,
        "fallback": outcome.fallback,
        "tokens_in": outcome.tokens_in,
    }
    if outcome.called:
        # OTel attributes can't be null: -1 marks "unpriced", as on model.* spans.
        attrs["cost_usd"] = cost_usd if cost_usd is not None else -1.0
        attrs["cost_priced"] = cost_usd is not None
    if outcome.fallback_reason:
        attrs["fallback_reason"] = outcome.fallback_reason
    return attrs


def stage_usage(
    outcome: RerankOutcome, reranker: Reranker, *, tenant: str, latency_ms: int
) -> StageUsage:
    """Count a scored call's tokens and cost; a skip or fallback reports latency only."""
    if not outcome.called:
        return StageUsage(stage="rerank", latency_ms=latency_ms)
    cost = record_stage_tokens(
        stage="rerank",
        tenant=tenant,
        tokens_in=outcome.tokens_in,
        tokens_out=0,
        model=reranker.model,
        provider=reranker.provider,
    )
    return StageUsage(
        stage="rerank",
        model=reranker.model,
        provider=reranker.provider,
        tokens_in=outcome.tokens_in,
        latency_ms=latency_ms,
        cost_usd=cost,
    )
