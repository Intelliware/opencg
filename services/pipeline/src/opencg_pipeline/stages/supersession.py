"""Supersession: leave superseded document versions out (add-supersession-aware-retrieval).

Documents declare versions in front matter (`supersedes`, `superseded_by`); ingestion
records them in catalogue metadata and `CatalogStore.supersession_links` resolves them
against live documents (design D3). By default this stage runs before entitle and moves
superseded candidates after every current one, so entitlement backfill fills `top_k`
with current versions while still deciding every candidate in one OPA call (D4); after
entitle, `exclude` removes the superseded ones that were allowed. For history (D5),
entitle cuts in fused order, so a relevant old version keeps its place in `top_k`, and
the kept candidates are then put current first. Fragments from versioned documents get
a `version` object (D6).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Protocol

from opencg_shared import FragmentVersion, StageUsage, stage_span
from opencg_shared.metrics import observe_stage, record_superseded
from opentelemetry import trace

from opencg_pipeline.stages.hybrid_retrieval import Candidate

EXCLUDE = "exclude"
HISTORY = "history"
OFF = "off"


def mode_of(*, enabled: bool, include_superseded: bool) -> str:
    """The audit row's `retriever_versions.supersession`: known from the switch and the
    request alone, so error rows record it even when the stage never ran."""
    if not enabled:
        return OFF
    return HISTORY if include_superseded else EXCLUDE


class VersionCatalog(Protocol):
    async def supersession_links(
        self, *, tenant: str, entity_ids: list[str]
    ) -> tuple[dict[str, dict], dict[str, list[str]]]: ...


@dataclass(frozen=True)
class SupersessionOutcome:
    mode: str  # EXCLUDE or HISTORY
    ordered: list[Candidate]  # what entitle gets: current first (exclude) or fused (history)
    superseded: dict[str, list[str]] = field(default_factory=dict)  # candidate -> successors
    versions: dict[str, FragmentVersion] = field(default_factory=dict)  # candidate -> version
    document_of: dict[str, str] = field(default_factory=dict)  # candidate -> its document's ID


def _strings(value: object) -> list[str]:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _string(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _version(declared: dict, superseded: bool) -> FragmentVersion:
    return FragmentVersion(
        document_id=_string(declared.get("doc_id")),
        version=_string(declared.get("version")),
        effective=_string(declared.get("effective")),
        status="superseded" if superseded else "current",
        supersedes=_strings(declared.get("supersedes")),
        superseded_by=_strings(declared.get("superseded_by")),
    )


async def run(
    *,
    catalog: VersionCatalog,
    tenant: str,
    candidates: list[Candidate],
    include_superseded: bool,
) -> SupersessionOutcome:
    """Find superseded candidates and rank them last; no query without candidates."""
    mode = mode_of(enabled=True, include_superseded=include_superseded)
    if not candidates:
        return SupersessionOutcome(mode=mode, ordered=[])
    documents, successors = await catalog.supersession_links(
        tenant=tenant, entity_ids=[c.entity_id for c in candidates]
    )
    superseded = {
        entity_id: successors[d["document"]]
        for entity_id, d in documents.items()
        if successors.get(d["document"])
    }
    versions = {
        entity_id: _version(d, entity_id in superseded)
        for entity_id, d in documents.items()
        if entity_id in superseded
        or _strings(d.get("supersedes"))
        or _strings(d.get("superseded_by"))
    }
    ordered = _current_first(candidates, superseded) if mode == EXCLUDE else list(candidates)
    return SupersessionOutcome(
        mode=mode,
        ordered=ordered,
        superseded=superseded,
        versions=versions,
        document_of={entity_id: d["document"] for entity_id, d in documents.items()},
    )


def _current_first(candidates: list[Candidate], superseded: dict) -> list[Candidate]:
    """Current candidates, then superseded ones, each group in the order given."""
    return [c for c in candidates if c.entity_id not in superseded] + [
        c for c in candidates if c.entity_id in superseded
    ]


def exclude(
    outcome: SupersessionOutcome, allowed: list[Candidate], overflow: list[dict]
) -> tuple[list[Candidate], list[dict], list[dict]]:
    """After entitle: drop allowed superseded candidates, or for history rank them last.

    Returns (allowed, overflow, drops). An overflow (`beyond_top_k`) entry for a
    superseded candidate becomes a `superseded` drop; denied candidates are never
    passed in, so a policy decision always stands.
    """
    if not outcome.superseded:
        return allowed, overflow, []
    if outcome.mode == HISTORY:
        return _current_first(allowed, outcome.superseded), overflow, []

    def drop(entity_id: str) -> dict:
        return {
            "entity_id": entity_id,
            "decision": "drop",
            "reason": "superseded",
            "superseded_by": outcome.superseded[entity_id],
        }

    drops = [drop(c.entity_id) for c in allowed if c.entity_id in outcome.superseded]
    drops += [drop(d["entity_id"]) for d in overflow if d["entity_id"] in outcome.superseded]
    return (
        [c for c in allowed if c.entity_id not in outcome.superseded],
        [d for d in overflow if d["entity_id"] not in outcome.superseded],
        drops,
    )


async def run_stage(
    *,
    tracer: trace.Tracer,
    correlation_id: str,
    catalog: VersionCatalog,
    tenant: str,
    candidates: list[Candidate],
    include_superseded: bool,
) -> tuple[SupersessionOutcome, StageUsage]:
    """`run` inside its `pipeline.supersession` span, with stage latency and the
    `demoted` count (history mode keeps every superseded candidate, ranked last)."""
    t0 = time.perf_counter()
    with stage_span(tracer, "pipeline.supersession", correlation_id) as span:
        outcome = await run(
            catalog=catalog,
            tenant=tenant,
            candidates=candidates,
            include_superseded=include_superseded,
        )
        demoted = len(outcome.superseded) if outcome.mode == HISTORY else 0
        latency_ms = int((time.perf_counter() - t0) * 1000)
        span.set_attribute("mode", outcome.mode)
        span.set_attribute("candidates_in", len(candidates))
        span.set_attribute("superseded", len(outcome.superseded))
        span.set_attribute("demoted", demoted)
        span.set_attribute("latency_ms", latency_ms)
    observe_stage("supersession", time.perf_counter() - t0)
    return outcome, StageUsage(stage="supersession", latency_ms=latency_ms)


def apply(
    outcome: SupersessionOutcome | None,
    allowed: list[Candidate],
    overflow: list[dict],
    *,
    tenant: str,
) -> tuple[list[Candidate], list[dict], list[dict]]:
    """After entitle succeeds: `exclude`, counted on the request span (the stage's own
    span has ended) and in `opencg_retrieval_superseded_total`, so a request that fails
    in entitle counts nothing. A no-op when the stage is off."""
    if outcome is None:
        return allowed, overflow, []
    allowed, overflow, drops = exclude(outcome, allowed, overflow)
    trace.get_current_span().set_attribute("superseded_excluded", len(drops))
    # Only allowed candidates: /metrics has no access control, so a count of denied
    # ones would tell a caller that a confidential superseded document matched.
    record_superseded(tenant, "excluded", len(drops))
    if outcome.mode == HISTORY:
        kept = sum(1 for c in allowed if c.entity_id in outcome.superseded)
        record_superseded(tenant, "demoted", kept)
    return allowed, overflow, drops
