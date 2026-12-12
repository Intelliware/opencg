"""Public-set scoring (add-public-benchmarks D5, D7): the spec's scenarios, by hand."""

from __future__ import annotations

import math

import pytest
from opencg_bench.dataset import Question
from opencg_bench.public import expect_for
from opencg_bench.public_scoring import (
    PUBLIC_SCORER_VERSION,
    first_polar,
    ndcg_at,
    outcome,
    paper_match,
    polar_of,
    recall_at,
    right,
)


def q(gold: str, kind: str = "comparison") -> Question:
    return Question(
        id="q", kind=kind, question="?", expect=expect_for(gold, kind), persona_domain=""
    )


def ans(text: str, abstain: bool = False) -> dict:
    return {"answer": text, "abstain": abstain, "citations": []}


@pytest.mark.parametrize(
    ("gold", "expected"),
    [("Yes", "yes"), ("no", "no"), ("No.", "no"), (" YES ", "yes"), ("Consistent", None)],
)
def test_polar_gold(gold: str, expected: str | None) -> None:
    assert polar_of(gold) == expected


def test_expect_blocks() -> None:
    assert expect_for("Yes", "comparison") == {"polar": "yes"}
    assert expect_for("Sam Bankman-Fried", "inference") == {
        "phrases": [{"any_of": ["Sam Bankman-Fried"]}]
    }
    assert expect_for("Insufficient information.", "unanswerable") == {"abstain": True}


def test_leading_yes() -> None:
    text = "Yes. There is no inconsistency between the reports."
    assert outcome(q("Yes"), ans(text)) == "correct"


def test_hedged_answer() -> None:
    assert outcome(q("yes"), ans("No, although one report says yes")) == "wrong"


def test_polar_words_are_whole_words() -> None:
    assert first_polar("Nobody knows; yes, it did") == "yes"
    assert first_polar("A no-show, then yes") == "yes"  # "no-show" isn't a "no"
    assert first_polar("It's unclear") is None
    assert outcome(q("no"), ans("It's unclear")) == "wrong"


def test_name_on_word_boundaries() -> None:
    assert outcome(q("Google", "inference"), ans("Googleplex staff")) == "wrong"
    assert outcome(q("Google", "inference"), ans("It was Google.")) == "correct"
    en_dash = ans("sam bankman\u2013fried")  # folds to a hyphen
    assert outcome(q("Sam Bankman-Fried", "inference"), en_dash) == "correct"


def test_outcome_order() -> None:
    assert outcome(q("Yes"), None) == "missing"
    assert outcome(q("Yes"), ans("Yes", abstain=True)) == "abstained"


def test_null_question() -> None:
    null = q("Insufficient information.", "unanswerable")
    assert outcome(null, ans("Insufficient information.")) == "wrong"
    assert right(null, "unanswerable", "wrong") is False
    assert right(null, "unanswerable", outcome(null, ans("", abstain=True))) is True
    assert right(null, "unanswerable", "missing") is None


def test_right_in_the_entitled_set() -> None:
    assert right(q("Yes"), "entitled", "correct") is True
    assert right(q("Yes"), "entitled", "abstained") is False
    with pytest.raises(ValueError):
        right(q("Yes"), "reader", "correct")


def test_the_papers_metric() -> None:
    assert outcome(q("Sam Bankman-Fried", "inference"), ans("Sam Altman")) == "wrong"
    assert paper_match("Sam Altman", "Sam Bankman-Fried") is True
    assert paper_match("Not at all", "no") is False
    assert paper_match("no idea", "No") is True  # any shared word: very lenient


def test_ndcg_and_recall_known_values() -> None:
    rel = {"a": 1, "b": 1}
    ranking = ["a", *[f"x{i}" for i in range(9)], "b"]  # a at rank 1, b at rank 11
    assert recall_at(ranking, rel, 10) == 0.5
    assert recall_at(ranking, rel, 100) == 1.0
    assert ndcg_at(ranking, rel, 10) == pytest.approx(1 / (1 + 1 / math.log2(3)))


def test_ndcg_edge_cases() -> None:
    assert ndcg_at(["a"], {"a": 1}) == 1.0
    assert ndcg_at([], {"a": 1}) == 0.0
    assert ndcg_at(["a"], {}) == 0.0
    assert recall_at(["a"], {}, 10) == 0.0
    # graded relevance, as pytrec_eval: gain is the relevance itself
    assert ndcg_at(["b", "a"], {"a": 2, "b": 1}, 10) == pytest.approx(
        (1 + 2 / math.log2(3)) / (2 + 1 / math.log2(3))
    )


def test_public_scorer_is_versioned_apart() -> None:
    from opencg_bench import SCORER_VERSION

    assert PUBLIC_SCORER_VERSION == "public-1"
    assert SCORER_VERSION == "2.7"
