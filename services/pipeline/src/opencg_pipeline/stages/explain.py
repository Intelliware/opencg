"""Retrieval explanation (add-answer-sandbox, design D17, D18).

Built from what the stages already computed, only when an in-process caller asks:
the explanation never feeds back into the result. Every rank and count is taken
over the candidates the caller may read, so a candidate entitlement denied
shifts nothing; `entitlement_removed` is filled only by the caller that may read
the audit log.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from opencg_shared.types import FragmentExplanation, RetrievalExplanation, RetrievalFunnel

from opencg_pipeline.stages import supersession
from opencg_pipeline.stages.hybrid_retrieval import Candidate
from opencg_pipeline.util import estimate_tokens


def _renumber(
    readable: list[Candidate], rank_of: Callable[[Candidate], int | None]
) -> dict[str, int]:
    """1-based positions in a leg's own order among the readable candidates in it."""
    in_leg = [c for c in readable if rank_of(c) is not None]
    in_leg.sort(key=lambda c: rank_of(c))  # type: ignore[arg-type,return-value]
    return {c.entity_id: i for i, c in enumerate(in_leg, start=1)}


def build(
    *,
    candidates: list[Candidate],
    denied: Iterable[dict],
    decisions: Iterable[dict],
    kept: list[Candidate],
    rerank_scores: dict[str, float],
    sup: supersession.SupersessionOutcome | None,
    tokens_per_char: float,
    entitlement_removed: int | None,
) -> RetrievalExplanation:
    """`decisions` holds each candidate's final decision; `denied` the policy denials."""
    denied_ids = {d["entity_id"] for d in denied}
    readable = [c for c in candidates if c.entity_id not in denied_ids]
    dense_pos = _renumber(readable, lambda c: c.dense_rank)
    lexical_pos = _renumber(readable, lambda c: c.lexical_rank)

    dropped: dict[str, list[dict]] = {}
    for d in decisions:
        if d["decision"] == "drop" and d["entity_id"] not in denied_ids:
            dropped.setdefault(d["reason"], []).append(d)
    by_id = {c.entity_id: c for c in readable}
    cut_titles = [
        (by_id[d["entity_id"]].title or by_id[d["entity_id"]].source_uri)
        for d in dropped.get("budget_exhausted", [])
        if d["entity_id"] in by_id
    ]

    replacers: set[str] = set()
    if sup is not None:
        for d in dropped.get("superseded", []):
            replacers.update(d.get("superseded_by", []))

    fragments = [
        FragmentExplanation(
            label="",
            entity_id=c.entity_id,
            final_rank=rank,
            dense_rank=dense_pos.get(c.entity_id),
            dense_score=c.dense_score if c.entity_id in dense_pos else None,
            lexical_rank=lexical_pos.get(c.entity_id),
            lexical_score=c.lexical_score if c.entity_id in lexical_pos else None,
            fused_score=c.score,
            rerank_score=rerank_scores.get(c.entity_id),
            replaced_superseded=sup is not None and sup.document_of.get(c.entity_id) in replacers,
            tokens=estimate_tokens(c.text, tokens_per_char=tokens_per_char),
        )
        for rank, c in enumerate(kept, start=1)
    ]
    funnel = RetrievalFunnel(
        dense=len(dense_pos),
        lexical=len(lexical_pos),
        fused=len(readable),
        entitlement_removed=entitlement_removed,
        superseded_removed=len(dropped.get("superseded", [])),
        beyond_top_k=len(dropped.get("beyond_top_k", [])),
        rerank_cut=len(dropped.get("rerank_cut", [])),
        duplicate_removed=len(dropped.get("duplicate", [])),
        budget_cut=len(cut_titles),
        budget_cut_titles=cut_titles,
        returned=len(kept),
    )
    return RetrievalExplanation(fragments=fragments, funnel=funnel)
