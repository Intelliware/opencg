"""Answerability coverage: how well the returned fragments support the query.

Computed only from the query and the fragments the caller receives (after
entitlement and the token budget), with no model call. Off unless
`retrieval.coverage.enabled` (add-answerability-check).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from opencg_shared import Coverage, CoverageTerm, StageUsage, stage_span
from opencg_shared.config import RetrievalCoverageCfg
from opencg_shared.metrics import observe_stage, record_coverage
from opentelemetry import trace

from opencg_pipeline.stages.hybrid_retrieval import Candidate
from opencg_pipeline.storage.catalog import CatalogStore

__all__ = ["TermSupport", "assess", "note_for", "stage"]

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class TermSupport:
    """One query term as the caller typed it, and how many returned fragments contain it."""

    term: str
    fragments: int


NONE_NOTE = "No fragments were returned for this question. Say you cannot find the answer rather than guess."


def _quoted(terms: list[str]) -> str:
    return ", ".join(f'"{t}"' for t in terms)


def note_for(level: str, missing: list[str]) -> str | None:
    """The sentence for the model: null when strong; never quotes fragment text."""
    if level == "strong":
        return None
    if level == "none":
        return NONE_NOTE
    if level == "weak":
        lead = "The fragments match this question only weakly"
        if missing:
            lead += f"; none mentions {_quoted(missing)}"
        return (
            f"{lead}. Unless a fragment states the answer, say you cannot find it "
            "rather than give a nearby value."
        )
    return (
        f"No fragment mentions {_quoted(missing)}. If the answer depends on them, "
        "say you cannot find it rather than give a nearby value."
    )


def assess(
    terms: list[TermSupport],
    *,
    fragments: int,
    top_dense_score: float | None,
    settings: RetrievalCoverageCfg,
) -> Coverage:
    """The level, term coverage and note for the returned fragments (design D3, D4)."""
    if fragments == 0:
        return Coverage(
            level="none", terms=[], term_coverage=None, top_dense_score=None, note=NONE_NOTE
        )
    missing = [t.term for t in terms if t.fragments == 0]
    # Rounded before the tests, so the level always agrees with the reported numbers.
    term_coverage = round((len(terms) - len(missing)) / len(terms), 3) if terms else None
    if top_dense_score is not None:
        top_dense_score = round(top_dense_score, 3)
    term_test = term_coverage is not None
    dense_test = top_dense_score is not None and settings.min_dense_score is not None
    weak = (
        not (term_test or dense_test)
        or (term_test and term_coverage < settings.min_term_coverage)
        or (dense_test and top_dense_score < settings.min_dense_score)
    )
    if weak:
        level = "weak"
    elif missing:
        level = "partial"
    else:
        level = "strong"
    return Coverage(
        level=level,
        terms=[CoverageTerm(term=t.term, fragments=t.fragments) for t in terms],
        term_coverage=term_coverage,
        top_dense_score=top_dense_score,
        note=note_for(level, missing),
    )


def _fragment_text(c: Candidate) -> str:
    # The newline keeps a title's last word and the text's first apart.
    return f"{c.title}\n{c.text}" if c.title else c.text


async def stage(
    *,
    tracer: trace.Tracer,
    correlation_id: str,
    catalog: CatalogStore,
    tenant: str,
    query: str,
    kept: list[Candidate],
    settings: RetrievalCoverageCfg,
) -> tuple[Coverage | None, StageUsage]:
    """Run coverage as a pipeline stage. Best effort (design D9): a failed query
    gives None, counted as `unavailable`, and never fails the request."""
    t0 = time.perf_counter()
    result: Coverage | None = None
    with stage_span(tracer, "pipeline.coverage", correlation_id) as span:
        try:
            rows = (
                await catalog.query_term_support(
                    query=query,
                    texts=[_fragment_text(c) for c in kept],
                    max_terms=settings.max_terms,
                )
                if kept
                else []
            )
            dense = [c.dense_score for c in kept if c.dense_score is not None]
            result = assess(
                [TermSupport(term, n) for term, n in rows],
                fragments=len(kept),
                top_dense_score=max(dense) if dense else None,
                settings=settings,
            )
        except Exception as exc:
            # The query text stays out of the log: it can carry what the caller asked.
            log.warning("coverage unavailable: %s", type(exc).__name__)
            span.set_attribute("error.reason", type(exc).__name__)
        level = result.level if result else "unavailable"
        span.set_attribute("level", level)
        if result is not None:
            span.set_attribute("terms", len(result.terms))
            span.set_attribute("supported_terms", sum(1 for t in result.terms if t.fragments))
            if result.top_dense_score is not None:
                span.set_attribute("top_dense_score", result.top_dense_score)
    elapsed = time.perf_counter() - t0
    observe_stage("coverage", elapsed)
    record_coverage(tenant, level)
    return result, StageUsage(stage="coverage", latency_ms=int(elapsed * 1000))
