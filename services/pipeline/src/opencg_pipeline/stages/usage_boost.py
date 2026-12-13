"""Stage 5c: usage boost (add-usage-feedback, design D7).

Multiplies the score of each *entitled* candidate by `1 + weight * (2 * usage - 1)`
and re-sorts (stable) on the score the current order is based on: the fused score, or
the rerank score when the reranker ordered the candidates (`base_scores`). It runs after entitlement and rerank and before compress and
assemble, and only ever sees candidates the caller may read, so a hidden document's
ratings can't influence what the caller gets. A failed read leaves the order alone.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from typing import Any

from opencg_shared.metrics import USAGE_BOOSTED

from opencg_pipeline.stages.hybrid_retrieval import Candidate
from opencg_pipeline.storage import feedback

log = logging.getLogger(__name__)


@dataclass
class BoostOutcome:
    candidates: list[Candidate]
    boosted: int
    unscored: int
    error: bool = False

    def span_attributes(self, weight: float) -> dict[str, Any]:
        return {"usage_boosted": self.boosted, "usage_boost_weight": weight}


def adjust(base: float, f: float) -> float:
    """Apply a boost factor so a higher factor always ranks higher, for any sign of `base`.

    Rerank scores can be negative (logits): a negative score is divided, so it moves
    towards zero (better) when boosted and away from it when demoted.
    """
    f = max(f, 1e-6)
    return base * f if base >= 0 else base / f


def factor(usage: float, weight: float) -> float:
    return 1 + weight * (2 * usage - 1)


async def run(
    *,
    pool: Any,
    tenant: str,
    candidates: list[Candidate],
    weight: float,
    base_scores: dict[str, float] | None = None,
) -> BoostOutcome:
    try:
        scores = await feedback.read_scores(
            pool, tenant=tenant, entity_ids=[c.entity_id for c in candidates]
        )
    except Exception:
        log.warning("usage boost: score read failed; order unchanged", exc_info=True)
        USAGE_BOOSTED.labels(outcome="error").inc()
        return BoostOutcome(candidates, boosted=0, unscored=0, error=True)
    out: list[Candidate] = []
    keys: dict[str, float] = {}
    boosted = 0
    for c in candidates:
        base = c.score if base_scores is None else base_scores.get(c.entity_id, c.score)
        usage = scores.get(c.entity_id)
        if usage is None:
            keys[c.entity_id] = base
            out.append(c)
            continue
        boosted += 1
        keys[c.entity_id] = adjust(base, factor(usage, weight))
        out.append(c if base_scores is not None else replace(c, score=keys[c.entity_id]))
    unscored = len(candidates) - boosted
    if boosted:
        USAGE_BOOSTED.labels(outcome="boosted").inc(boosted)
    if unscored:
        USAGE_BOOSTED.labels(outcome="unscored").inc(unscored)
    if boosted:  # nothing boosted: keep the incoming (fused or rerank) order untouched
        out.sort(key=lambda c: keys[c.entity_id], reverse=True)  # stable: ties keep order
    return BoostOutcome(out, boosted=boosted, unscored=unscored)
