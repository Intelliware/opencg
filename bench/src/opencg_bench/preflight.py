"""Checks before any model call (design D2, D9, D11).

Each check takes the data it needs (the live documents, probe responses, dirty
paths) so it can be tested offline; `stack.py` and the runner gather that data.
A failed check names its first failure. Checks 1, 2 and 6 may be waived with
BENCH_UNPINNED=1, which marks the run unpublishable.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from opencg_bench.dataset import CORPUS_PREFIX, PACK_PREFIX, Dataset, expected_universe, validate

Universe = set[tuple[str, str, str]]  # (source URI, classification, content hash)


class PreflightError(RuntimeError):
    pass


@dataclass
class PreflightResult:
    publishable: bool = True
    waived: list[str] = field(default_factory=list)
    pack_state: str = "all"  # "all" or "none"
    notes: list[str] = field(default_factory=list)


def _sample(items: Iterable[str], n: int = 10) -> str:
    items = sorted(items)
    more = f" (+{len(items) - n} more)" if len(items) > n else ""
    return ", ".join(items[:n]) + more


def check_universe(ds: Dataset, live: Universe) -> tuple[list[str], str]:
    """Checks 1 and 2. Returns (problems, pack_state)."""
    problems: list[str] = []
    live_corpus = {x for x in live if x[0].startswith(CORPUS_PREFIX)}
    live_packs = {x for x in live if x[0].startswith(PACK_PREFIX)}
    stray = {x[0] for x in live if not x[0].startswith((CORPUS_PREFIX, PACK_PREFIX))}

    want_corpus = expected_universe(ds, include_packs=False)
    if live_corpus != want_corpus:
        missing = {u for u, _, _ in want_corpus - live_corpus}
        extra = {u for u, _, _ in live_corpus - want_corpus}
        problems.append(
            "the live corpus is not the requested release: "
            + (f"missing or changed {_sample(missing)}; " if missing else "")
            + (f"not in the release {_sample(extra)}" if extra else "")
        )

    want_packs = expected_universe(ds) - want_corpus
    if not live_packs:
        pack_state = "none"
    elif live_packs == want_packs:
        pack_state = "all"
    else:
        pack_state = "partial"
        missing = {u for u, _, _ in want_packs - live_packs}
        extra = {u for u, _, _ in live_packs - want_packs}
        problems.append(
            "the live packs are not the committed packs (seed all packs, or none): "
            + (f"missing or changed {_sample(missing)}; " if missing else "")
            + (f"unexpected {_sample(extra)}" if extra else "")
        )
    if stray:
        problems.append(f"live documents outside the corpus and packs: {_sample(stray)}")
    return problems, pack_state


def check_questions(ds: Dataset, minimums: dict[str, int] | None = None) -> list[str]:
    """Check 3."""
    return validate(ds, minimums)


@dataclass
class ProbeResult:
    """What the access-control probe saw (check 4)."""

    unauthenticated_status: int
    www_authenticate: str
    entitled_classifications: list[str]
    reader_classifications: list[str]
    # why a probe call showed nothing (a tool error or an unreadable result), or None
    entitled_error: str | None = None
    reader_error: str | None = None


def check_oidc(status: int, www_authenticate: str) -> list[str]:
    """An unauthenticated MCP request gets 401 with a resource_metadata challenge."""
    if status != 401 or "resource_metadata" not in www_authenticate:
        return [
            "the MCP server accepted an unauthenticated request or gave no resource_metadata "
            "challenge: access control is off (OPENCG__AUTH__MODE must be oidc)"
        ]
    return []


def check_access_control(probe: ProbeResult, division: str) -> list[str]:
    """Check 4: OIDC on, a positive control for the entitled account, nothing for the reader."""
    problems = check_oidc(probe.unauthenticated_status, probe.www_authenticate)
    if probe.reader_error:
        problems.append(
            f"the probe question failed for demo-reader ({probe.reader_error}), so it can't "
            "show that demo-reader is being filtered"
        )
    want = f"confidential:{division}"
    if probe.entitled_error:
        problems.append(
            f"the probe question failed for its division's account ({probe.entitled_error})"
        )
    elif want not in probe.entitled_classifications:
        problems.append(
            f"the probe question returned no {want} fragment to its division's account, so it "
            "can't show that demo-reader is being filtered"
        )
    leaked = [c for c in probe.reader_classifications if c.startswith("confidential:")]
    if leaked:
        problems.append(f"demo-reader received confidential fragments: {', '.join(leaked)}")
    return problems


def check_clean_tree(dirty: list[str]) -> list[str]:
    """Check 6."""
    return [f"uncommitted changes: {_sample(dirty)}"] if dirty else []


def run_checks(
    *,
    ds: Dataset,
    live: Universe,
    probe: ProbeResult,
    probe_division: str,
    dirty: list[str],
    unpinned_ok: bool,
    corpus_pinned: bool,
    minimums: dict[str, int] | None = None,
) -> PreflightResult:
    """All preflight checks; raises PreflightError on the first hard failure."""
    result = PreflightResult()
    if not corpus_pinned:
        if not unpinned_ok:
            raise PreflightError(
                "the corpus is a local checkout, not a pinned release; "
                "set BENCH_UNPINNED=1 to run anyway (unpublishable)"
            )
        result.waived.append("corpus is not a pinned release")
    universe_problems, result.pack_state = check_universe(ds, live)
    for problems, label in (
        (universe_problems, "document universe"),
        (check_clean_tree(dirty), "clean tree"),
    ):
        if problems:
            if not unpinned_ok:
                raise PreflightError(f"{label}: {problems[0]} (BENCH_UNPINNED=1 to waive)")
            result.waived += problems
    for problems in (check_questions(ds, minimums), check_access_control(probe, probe_division)):
        if problems:
            raise PreflightError(problems[0])
    if result.waived:
        result.publishable = False
    return result


# --- run types (D11) ------------------------------------------------------------------


def run_type(slice_name: str) -> str:
    """'calibration' for development-slice-only runs; 'scored' for any run with evaluation
    questions, which needs pre-registration."""
    return "calibration" if slice_name == "dev" else "scored"
