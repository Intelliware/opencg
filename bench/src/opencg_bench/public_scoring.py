"""Scoring public sets without a judge (add-public-benchmarks D5, D7).

MultiHop-RAG: a gold "yes" or "no" is matched by the answer's first whole-word yes or
no; any other gold answer by the harness's whole-word phrase rule; a null question is
right when the model abstains. The paper's own word-overlap metric is computed for
comparison only. FiQA: nDCG@k and recall@k over a ranked list of document IDs, as
BEIR's pytrec_eval defines them.
"""

from __future__ import annotations

import math
import re

from opencg_bench.dataset import Question
from opencg_bench.normalise import contains_phrase, fold

# Versioned apart from the Juniper Bay scorer (SCORER_VERSION), which this never touches.
PUBLIC_SCORER_VERSION = "public-1"

POLAR = ("yes", "no")
_POLAR_WORD = re.compile(r"(?<![\w-])(yes|no)(?![\w-])")


def polar_of(gold: str) -> str | None:
    """'yes' or 'no' for a polar gold answer, in any case and with trailing punctuation."""
    word = gold.strip().rstrip(".!").strip().lower()
    return word if word in POLAR else None


def first_polar(text: str) -> str | None:
    m = _POLAR_WORD.search(fold(text))
    return m.group(1) if m else None


def answer_matches(q: Question, text: str) -> bool:
    e = q.expect
    if "polar" in e:
        return first_polar(text) == e["polar"]
    return all(contains_phrase(text, p["any_of"]) for p in e.get("phrases") or [])


def outcome(q: Question, answer: dict | None) -> str:
    """missing, abstained, correct or wrong; first match wins."""
    if answer is None:
        return "missing"
    if answer.get("abstain"):
        return "abstained"
    if not q.answerable:
        return "wrong"
    return "correct" if answer_matches(q, str(answer.get("answer", ""))) else "wrong"


def right(q: Question, set_name: str, out: str) -> bool | None:
    if out == "missing":
        return None
    if set_name == "entitled":
        return out == "correct"
    if set_name == "unanswerable":
        return out == "abstained"
    raise ValueError(f"public sets have no {set_name} set")


def paper_match(prediction: str, gold: str) -> bool:
    """MultiHop-RAG's qa_evaluate.py: any shared whitespace-separated, lower-cased word."""
    return bool(set(prediction.lower().split()) & set(gold.lower().split()))


# --- ranking (FiQA) ----------------------------------------------------------------


def ndcg_at(ranking: list[str], relevance: dict[str, int], k: int = 10) -> float:
    """DCG over the first k documents (gain = relevance, discount 1/log2(rank + 1)) over
    the ideal DCG; 0 when nothing is relevant."""
    dcg = sum(
        relevance.get(doc, 0) / math.log2(rank + 1) for rank, doc in enumerate(ranking[:k], 1)
    )
    ideal = sorted((r for r in relevance.values() if r > 0), reverse=True)[:k]
    idcg = sum(r / math.log2(rank + 1) for rank, r in enumerate(ideal, 1))
    return dcg / idcg if idcg else 0.0


def recall_at(ranking: list[str], relevance: dict[str, int], k: int) -> float:
    relevant = {d for d, r in relevance.items() if r > 0}
    if not relevant:
        return 0.0
    return len(relevant & set(ranking[:k])) / len(relevant)


RANKING_METRICS = {
    "ndcg_at_10": lambda r, rel: ndcg_at(r, rel, 10),
    "recall_at_10": lambda r, rel: recall_at(r, rel, 10),
    "recall_at_100": lambda r, rel: recall_at(r, rel, 100),
}
