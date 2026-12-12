"""The answerability coverage stage (add-answerability-check)."""

from __future__ import annotations

from typing import Any

import pytest
from opencg_pipeline.stages import coverage
from opencg_pipeline.stages.coverage import NONE_NOTE, TermSupport, assess
from opencg_pipeline.stages.hybrid_retrieval import Candidate
from opencg_shared import metrics
from opencg_shared.config import RetrievalCoverageCfg
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

SETTINGS = RetrievalCoverageCfg(enabled=True)


def _terms(**counts: int) -> list[TermSupport]:
    return [TermSupport(term, n) for term, n in counts.items()]


# --- assess: levels, term coverage and the note -------------------------------------


def test_partial_names_the_missing_term():
    cov = assess(
        _terms(Kestrel=0, fee=2, returned=1, cheques=1),
        fragments=3,
        top_dense_score=0.71,
        settings=SETTINGS,
    )
    assert cov.level == "partial"
    assert cov.term_coverage == 0.75
    assert [(t.term, t.fragments) for t in cov.terms] == [
        ("Kestrel", 0),
        ("fee", 2),
        ("returned", 1),
        ("cheques", 1),
    ]
    assert cov.note is not None and '"Kestrel"' in cov.note
    assert '"fee"' not in cov.note


def test_strong_when_every_term_is_supported():
    cov = assess(_terms(fee=1, cheques=2), fragments=2, top_dense_score=0.8, settings=SETTINGS)
    assert cov.level == "strong"
    assert cov.term_coverage == 1.0
    assert cov.note is None


def test_weak_when_fewer_than_half_the_terms_are_supported():
    cov = assess(
        _terms(Kestrel=0, Osprey=0, fee=1), fragments=1, top_dense_score=0.9, settings=SETTINGS
    )
    assert cov.level == "weak"
    assert cov.note is not None
    assert '"Kestrel", "Osprey"' in cov.note


def test_half_the_terms_is_not_weak():
    cov = assess(_terms(Kestrel=0, fee=1), fragments=1, top_dense_score=0.9, settings=SETTINGS)
    assert cov.level == "partial"


def test_weak_dense_score_with_every_term_supported():
    cov = assess(_terms(fee=1), fragments=1, top_dense_score=0.3, settings=SETTINGS)
    assert cov.level == "weak"
    assert cov.note is not None and "weakly" in cov.note and "mentions" not in cov.note


def test_keyword_only_fragments_skip_the_dense_test():
    cov = assess(_terms(fee=1), fragments=1, top_dense_score=None, settings=SETTINGS)
    assert cov.level == "strong"
    assert cov.top_dense_score is None


def test_stop_word_only_query_depends_on_dense_alone():
    strong = assess([], fragments=2, top_dense_score=0.6, settings=SETTINGS)
    weak = assess([], fragments=2, top_dense_score=0.2, settings=SETTINGS)
    assert (strong.level, strong.term_coverage, strong.terms) == ("strong", None, [])
    assert weak.level == "weak"


def test_no_evidence_either_way_is_weak():
    cov = assess([], fragments=1, top_dense_score=None, settings=SETTINGS)
    assert (cov.level, cov.term_coverage, cov.top_dense_score) == ("weak", None, None)
    assert cov.note is not None and "mentions" not in cov.note


def test_dense_test_off():
    off = RetrievalCoverageCfg(enabled=True, min_dense_score=None)
    cov = assess(_terms(fee=1), fragments=1, top_dense_score=0.01, settings=off)
    assert cov.level == "strong"
    assert cov.top_dense_score == 0.01
    assert assess([], fragments=1, top_dense_score=0.99, settings=off).level == "weak"


def test_no_fragments_is_none_with_the_fixed_note():
    cov = assess(_terms(Kestrel=0), fragments=0, top_dense_score=None, settings=SETTINGS)
    assert cov.level == "none"
    assert cov.terms == []
    assert cov.term_coverage is None
    assert cov.note == NONE_NOTE


def test_thresholds_come_from_settings():
    lenient = RetrievalCoverageCfg(enabled=True, min_term_coverage=0.0, min_dense_score=-1.0)
    cov = assess(_terms(a=0, b=0, c=1), fragments=1, top_dense_score=0.1, settings=lenient)
    assert cov.level == "partial"


def test_scores_are_rounded():
    cov = assess(_terms(a=1, b=1, c=0), fragments=1, top_dense_score=0.712345, settings=SETTINGS)
    assert cov.term_coverage == 0.667
    assert cov.top_dense_score == 0.712


def test_level_agrees_with_the_rounded_scores():
    # 0.4996 is reported as 0.5, which is not below the 0.5 threshold.
    cov = assess(_terms(fee=1), fragments=1, top_dense_score=0.4996, settings=SETTINGS)
    assert (cov.top_dense_score, cov.level) == (0.5, "strong")
    strict = RetrievalCoverageCfg(enabled=True, min_term_coverage=0.6667)
    cov = assess(_terms(a=1, b=1, c=0), fragments=1, top_dense_score=None, settings=strict)
    assert (cov.term_coverage, cov.level) == (0.667, "partial")


# --- stage: query, span, metric and best effort -------------------------------------

_EXPORTER = InMemorySpanExporter()
_PROVIDER = TracerProvider()
_PROVIDER.add_span_processor(SimpleSpanProcessor(_EXPORTER))
_TRACER = _PROVIDER.get_tracer("test-coverage")


@pytest.fixture(autouse=True)
def _clear_spans():
    _EXPORTER.clear()


class _Catalog:
    def __init__(self, rows: list[tuple[str, int]] | None = None, fail: bool = False) -> None:
        self.rows = rows or []
        self.fail = fail
        self.calls: list[dict[str, Any]] = []

    async def query_term_support(self, **kwargs: Any) -> list[tuple[str, int]]:
        self.calls.append(kwargs)
        if self.fail:
            # The message carries the query, as a database error can.
            raise RuntimeError(f"syntax error near {kwargs['query']!r}")
        return self.rows


def _candidate(eid: str, text: str, *, title: str | None = None, dense: float | None = None):
    return Candidate(
        entity_id=eid,
        score=0.03,
        source="git",
        source_uri=f"{eid}.md",
        title=title,
        text=text,
        classification="public",
        via=["dense"] if dense is not None else ["lexical"],
        dense_score=dense,
    )


def _count(level: str, tenant: str = "default") -> float:
    return (
        metrics.REGISTRY.get_sample_value(
            "opencg_retrieval_coverage_total", {"tenant": tenant, "level": level}
        )
        or 0.0
    )


def _latency_count() -> float:
    return (
        metrics.REGISTRY.get_sample_value(
            "opencg_stage_latency_seconds_count", {"stage": "coverage"}
        )
        or 0.0
    )


async def _run(catalog: _Catalog, kept: list[Candidate], query: str = "Kestrel fee"):
    return await coverage.stage(
        tracer=_TRACER,
        correlation_id="c-cov",
        catalog=catalog,  # type: ignore[arg-type]
        tenant="default",
        query=query,
        kept=kept,
        settings=SETTINGS,
    )


@pytest.mark.asyncio
async def test_stage_sends_titles_and_texts_and_reports_partial():
    catalog = _Catalog([("Kestrel", 0), ("fee", 2)])
    kept = [
        _candidate("e1", "The NSF fee is $45.", title="Fees", dense=0.62),
        _candidate("e2", "Fees for cheques", dense=0.71),
        _candidate("e3", "fee schedule"),
    ]
    before, latency_before = _count("partial"), _latency_count()
    cov, usage = await _run(catalog, kept)
    assert catalog.calls == [
        {
            "query": "Kestrel fee",
            "texts": ["Fees\nThe NSF fee is $45.", "Fees for cheques", "fee schedule"],
            "max_terms": 32,
        }
    ]
    assert cov is not None and cov.level == "partial"
    assert cov.top_dense_score == 0.71
    assert usage.stage == "coverage"
    assert (usage.model, usage.provider, usage.tokens_in, usage.tokens_out) == (None, None, 0, 0)
    assert _count("partial") == before + 1
    assert _latency_count() == latency_before + 1
    span = next(s for s in _EXPORTER.get_finished_spans() if s.name == "pipeline.coverage")
    assert span.attributes["level"] == "partial"
    assert span.attributes["terms"] == 2
    assert span.attributes["supported_terms"] == 1
    assert span.attributes["top_dense_score"] == 0.71
    assert span.attributes["correlation_id"] == "c-cov"


@pytest.mark.asyncio
async def test_stage_with_no_fragments_runs_no_query():
    catalog = _Catalog([("Kestrel", 0)])
    before = _count("none")
    cov, _ = await _run(catalog, [])
    assert catalog.calls == []
    assert cov is not None and cov.level == "none" and cov.note == NONE_NOTE
    assert _count("none") == before + 1


@pytest.mark.asyncio
async def test_stage_failure_is_best_effort(caplog):
    before, latency_before = _count("unavailable"), _latency_count()
    with caplog.at_level("WARNING"):
        cov, usage = await _run(
            _Catalog(fail=True), [_candidate("e1", "x", dense=0.9)], query="secret codename"
        )
    assert cov is None
    assert usage.stage == "coverage"
    assert _count("unavailable") == before + 1
    assert _latency_count() == latency_before + 1
    span = next(s for s in _EXPORTER.get_finished_spans() if s.name == "pipeline.coverage")
    assert span.attributes["level"] == "unavailable"
    assert span.attributes["error.reason"] == "RuntimeError"
    for absent in ("terms", "supported_terms", "top_dense_score"):
        assert absent not in span.attributes
    # Neither the query nor the exception's message (which carries it) is logged.
    assert "secret codename" not in caplog.text
    assert "syntax error" not in caplog.text
    assert "coverage unavailable" in caplog.text
    assert all("secret codename" not in str(v) for v in span.attributes.values())
