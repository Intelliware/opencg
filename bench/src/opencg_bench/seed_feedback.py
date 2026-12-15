"""Seed development-set feedback for the `usage-boost` row (add-usage-feedback, design D9).

For each development question, every persona entitled to its answer document asks it
through `retrieve_for_context`, then rates the result with `submit_feedback`: `useful`
for fragments of the answer document, `not_useful` for the rest. Unanswerable questions
rate nothing. These are simulated, perfectly accurate raters, so the row measures the
best case; `flip_rate` flips a share of ratings for the sensitivity seeding.

`ask` and `rate` are injected, so the module needs no stack to test.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from opencg_bench.dataset import Dataset, Question, slice_of
from opencg_bench.identities import READER

# bench/config.yaml `usage_boost.arm`, for a run folder without its copy of the config
USAGE_BOOST_ARM = "A4-usage-boost"

# (identity, question text) -> the retrieve_for_context result as JSON text
Ask = Callable[[str, str], Awaitable[str]]
# (identity, submit_feedback arguments) -> the result text
Rate = Callable[[str, dict], Awaitable[str]]


def entitled_personas(ds: Dataset, q: Question, accounts: dict[str, str]) -> list[str]:
    """Every persona that may read all of the question's documents."""
    divisions = {d.division for d in ds.confidential_docs(q)}
    if not divisions:
        return sorted({READER, *accounts.values()})
    if len(divisions) > 1:
        return []
    return [accounts[d] for d in divisions if d in accounts]


def flipped(seed: str, identity: str, question: str, entity: str, flip_rate: float) -> bool:
    """Deterministic: the same seed flips the same ratings."""
    if flip_rate <= 0:
        return False
    digest = hashlib.sha256(f"{seed}:{identity}:{question}:{entity}".encode()).digest()
    return int.from_bytes(digest, "big") / 2**256 < flip_rate


_OPPOSITE = {"useful": "not_useful", "not_useful": "useful"}


@dataclass
class SeedReport:
    questions: int = 0
    skipped_unanswerable: int = 0
    ratings: int = 0
    answer_docs: set[str] = field(default_factory=set)
    errors: list[str] = field(default_factory=list)


async def seed(
    ds: Dataset,
    accounts: dict[str, str],
    split_seed: str,
    ask: Ask,
    rate: Rate,
    *,
    flip_rate: float = 0.0,
    flip_seed: str = "usage-boost-sensitivity",
) -> SeedReport:
    report = SeedReport()
    for q in ds.questions:
        if slice_of(q.id, split_seed) != "dev":
            continue
        if not q.answerable or not q.answer_doc:
            report.skipped_unanswerable += 1
            continue
        answer = ds.docs.get(q.answer_doc)
        if answer is None:
            report.errors.append(f"{q.id}: answer document {q.answer_doc} is not in the corpus")
            continue
        report.questions += 1
        report.answer_docs.add(q.answer_doc)
        for identity in entitled_personas(ds, q, accounts):
            try:
                result = json.loads(await ask(identity, q.question))
            except ValueError:
                report.errors.append(f"{q.id}/{identity}: unreadable retrieval result")
                continue
            by_rating: dict[str, list[str]] = {"useful": [], "not_useful": []}
            for fragment in result.get("fragments", []):
                rating = (
                    "useful" if fragment.get("source_uri") == answer.source_uri else "not_useful"
                )
                if flipped(flip_seed, identity, q.id, fragment["entity_id"], flip_rate):
                    rating = _OPPOSITE[rating]
                by_rating[rating].append(fragment["entity_id"])
            for rating, entity_ids in by_rating.items():
                if not entity_ids:
                    continue
                out = await rate(
                    identity,
                    {
                        "correlation_id": result["correlation_id"],
                        "rating": rating,
                        "entity_ids": entity_ids,
                    },
                )
                if '"feedback_id"' in out:
                    report.ratings += len(entity_ids)
                else:
                    report.errors.append(f"{q.id}/{identity}: {out[:120]}")
    return report


def answer_documents(ds: Dataset, split_seed: str, slice_name: str) -> set[str]:
    """The corpus answer documents of a slice's answerable questions: for `dev`, the
    documents `seed` rates."""
    return {
        q.answer_doc
        for q in ds.questions
        if slice_of(q.id, split_seed) == slice_name
        and q.answerable
        and q.answer_doc
        and q.answer_doc in ds.docs
    }


def coverage_and_overlap(
    dev_answer_docs: set[str], eval_answer_docs: set[str]
) -> dict[str, float | int]:
    """What the report prints: how many evaluation answer documents were also rated in
    development (the overlap through which the boost can help). With none, the row is
    not measurable rather than a loss."""
    overlap = dev_answer_docs & eval_answer_docs
    total = len(eval_answer_docs)
    return {
        "eval_answer_documents": total,
        "overlap": len(overlap),
        "overlap_share": (len(overlap) / total) if total else 0.0,
        "measurable": bool(overlap),
    }
