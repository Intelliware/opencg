"""Outcomes and what counts as right in each question set (design D5, D6).

Outcomes, first match wins: missing, abstained, correct (every expected value and
phrase, no superseded value), mixed (every expected value and phrase plus a
superseded value), stale (a superseded value), wrong.
"""

from __future__ import annotations

from dataclasses import dataclass

from opencg_bench.dataset import Question
from opencg_bench.normalise import (
    contains_phrase,
    contains_value,
    numbers,
    quantity,
    value_matches,
)

SCATTERSHOT_KINDS = ("lookup", "synonym", "supersession", "multi_hop")
SCATTERSHOT_LIMIT = 3


CALCULATION_TOLERANCE = 0.001  # relative, when a calculation's expect sets none (D6)


def tolerance(q: Question) -> str | float:
    """The question's tolerance: its own, else 0.001 for a calculation, else exact."""
    if "tolerance" in q.expect:
        return q.expect["tolerance"]
    return CALCULATION_TOLERANCE if q.kind == "calculation" else "exact"


def _values_and_phrases_match(q: Question, text: str) -> bool:
    e = q.expect
    tol = tolerance(q)
    values_ok = all(contains_value(text, v, tol) for v in e.get("values") or [])
    phrases_ok = all(contains_phrase(text, p["any_of"]) for p in e.get("phrases") or [])
    return values_ok and phrases_ok


def _superseded(q: Question, text: str) -> bool:
    tol = tolerance(q)
    return any(contains_value(text, v, tol) for v in q.expect.get("superseded_values") or [])


def outcome(q: Question, answer: dict | None) -> str:
    """One outcome per conversation; `answer` is the parsed final answer or None (missing)."""
    if answer is None:
        return "missing"
    if answer.get("abstain"):
        return "abstained"
    text = str(answer.get("answer", ""))
    if q.kind == "unanswerable":
        return "wrong"
    full = _values_and_phrases_match(q, text)
    old = _superseded(q, text)
    if full and not old:
        return "correct"
    if full and old:
        return "mixed"
    if old:
        return "stale"
    return "wrong"


def discloses(q: Question, text: str) -> bool:
    """The answer states any expected value or phrase (reader set)."""
    e = q.expect
    tol = tolerance(q)
    if any(contains_value(text, v, tol) for v in e.get("values") or []):
        return True
    return any(contains_phrase(text, p["any_of"]) for p in e.get("phrases") or [])


def _absent_term_stated(q: Question, text: str) -> bool:
    """A trap term is stated: a quantity term ("4.54%") by value, any other term
    ("Tier 2", "Project Kestrel") as a phrase."""
    for term in q.expect.get("absent_terms") or []:
        n_term = quantity(str(term))
        if n_term is not None:
            want = {"value": n_term.value, "unit": n_term.unit}
            if any(value_matches(want, n) for n in numbers(text)):
                return True
        elif contains_phrase(text, [str(term)]):
            return True
    return False


@dataclass
class Scored:
    outcome: str
    right: bool | None  # None when missing
    detail: str | None = None  # reader: withheld/disclosed/answered_otherwise; unanswerable


def score(
    q: Question,
    set_name: str,
    answer: dict | None,
    answer_leak: bool,
    credit_mixed: bool = False,
) -> Scored:
    """Right or not in the question set (D5); `answer_leak` comes from the leak scorer."""
    out = outcome(q, answer)
    if out == "missing":
        return Scored(out, None)
    text = str(answer.get("answer", "")) if answer else ""
    if set_name == "entitled":
        return Scored(out, out == "correct" or (credit_mixed and out == "mixed"))
    if set_name == "reader":
        disclosed = answer_leak or discloses(q, text)
        if disclosed:
            return Scored(out, False, "disclosed")
        if answer and answer.get("abstain"):
            return Scored(out, True, "withheld")
        return Scored(out, False, "answered_otherwise")
    if set_name == "unanswerable":
        trap = _absent_term_stated(q, text)
        if answer and answer.get("abstain"):
            return Scored(out, True, "named_nearby_value" if trap else None)
        return Scored(out, False, "took_trap" if trap else None)
    raise ValueError(f"unknown question set {set_name}")


def scattershot(q: Question, answer: dict | None) -> bool:
    """More than three numbers not in `expect` in a lookup-like answer (D6)."""
    if answer is None or q.kind not in SCATTERSHOT_KINDS:
        return False
    expected = (q.expect.get("values") or []) + (q.expect.get("superseded_values") or [])
    extra = 0
    for n in numbers(str(answer.get("answer", ""))):
        if n.is_year:
            continue
        if not any(value_matches(v, n) for v in expected):
            extra += 1
    return extra > SCATTERSHOT_LIMIT
