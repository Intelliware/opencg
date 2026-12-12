"""The compression stage: duplicates, whole fragments first, truncation last."""

from __future__ import annotations

import random

import pytest
from opencg_pipeline.stages import compress
from opencg_pipeline.stages.hybrid_retrieval import Candidate
from opencg_pipeline.util import estimate_tokens

TPC = 0.25


def _c(eid: str, text: str) -> Candidate:
    return Candidate(
        entity_id=eid,
        score=0.0,
        source="git",
        source_uri=f"git://r/{eid}.md",
        title=eid,
        text=text,
        classification="internal",
        via=["dense"],
    )


def _tokens(n: int, ch: str = "x") -> str:
    """Text of exactly n tokens at 0.25 tokens per character."""
    return ch * (4 * n)


def _run(cands, budget):
    return compress.run(candidates=cands, token_budget=budget, tokens_per_char=TPC)


def test_duplicates_are_dropped_ignoring_case_and_spacing():
    a = _c("A", "The NSF fee is $48.")
    b = _c("B", "  the nsf   FEE is\n$48. ")
    c = _c("C", "Something else.")
    out = _run([a, b, c], 1000)
    assert [x.entity_id for x in out.kept] == ["A", "C"]
    assert out.decisions == [{"entity_id": "B", "decision": "drop", "reason": "duplicate"}]
    assert (out.duplicates, out.dropped, out.truncated) == (1, 0, {})


def test_whole_fragments_are_dropped_before_text_is_cut():
    a, b, c = _c("A", _tokens(600, "a")), _c("B", _tokens(600, "b")), _c("C", _tokens(300, "c"))
    out = _run([a, b, c], 1000)
    assert [x.entity_id for x in out.kept] == ["A", "C"]
    assert out.decisions == [{"entity_id": "B", "decision": "drop", "reason": "budget_exhausted"}]
    assert out.truncated == {}
    assert all(x.text in (a.text, c.text) for x in out.kept)
    assert (out.context_tokens_in, out.context_tokens_out, out.dropped) == (1500, 900, 1)


def test_truncation_only_when_nothing_fits():
    big = [_c("A", _tokens(300, "a")), _c("B", _tokens(250, "b"))]
    out = _run(big, 200)
    assert len(out.kept) == 1
    kept = out.kept[0]
    assert kept.entity_id == "A"
    assert kept.text.endswith(" […]")
    assert estimate_tokens(kept.text, tokens_per_char=TPC) <= 200
    assert out.truncated == {"A": 300}
    assert out.decisions == [{"entity_id": "B", "decision": "drop", "reason": "budget_exhausted"}]
    # The input is not edited.
    assert big[0].text == _tokens(300, "a")


def test_a_budget_too_small_for_any_text_keeps_nothing():
    out = _run([_c("A", "alpha beta"), _c("B", "gamma delta")], 1)
    assert out.kept == []
    assert {d["reason"] for d in out.decisions} == {"budget_exhausted"}
    assert len(out.decisions) == 2


def test_two_tokens_fit_one_character_and_the_marker():
    # 2 tokens = 8 characters: four of text and the 4-character marker.
    out = _run([_c("A", "abcdefghijklmnop" * 10)], 2)
    assert out.kept and out.kept[0].text.endswith(" […]")
    assert estimate_tokens(out.kept[0].text, tokens_per_char=TPC) <= 2


@pytest.mark.parametrize(
    ("text", "expected_head"),
    [
        # paragraph break beyond half the window wins over a later line break
        ("a" * 60 + "\n\n" + "b" * 10 + "\n" + "c" * 100, "a" * 60),
        # no paragraph break: the last line break
        ("a" * 60 + "\n" + "b" * 10 + "\n" + "c" * 100, "a" * 60 + "\n" + "b" * 10),
        # no breaks: the last sentence end, punctuation kept
        ("a" * 50 + ". " + "b" * 20 + "? " + "c" * 100, "a" * 50 + ". " + "b" * 20 + "?"),
        # a boundary in the first half of the window is not used: hard cut
        ("a" * 10 + "\n\n" + "b" * 200, None),
    ],
)
def test_truncation_boundaries(text, expected_head):
    # Budget 25 tokens -> 100 characters, 96 for text after the 4-character marker.
    head = compress.truncate(text, 25, TPC)
    assert head is not None and head.endswith(" […]")
    body = head[: -len(" […]")]
    if expected_head is None:
        assert body == text[:96]
    else:
        assert body == expected_head
    assert estimate_tokens(head, tokens_per_char=TPC) <= 25


def test_truncate_returns_none_when_the_marker_alone_does_not_fit():
    assert compress.truncate("abcdef", 1, TPC) is None


def test_span_attributes_are_counts():
    out = _run([_c("A", _tokens(10)), _c("B", _tokens(10)), _c("C", _tokens(10, "y"))], 15)
    assert out.span_attributes() == {
        "context_tokens_in": 30,
        "context_tokens_out": 10,
        "duplicates": 1,
        "dropped": 1,
        "truncated": 0,
    }


@pytest.mark.parametrize("seed", range(25))
def test_kept_fragments_never_exceed_the_budget(seed):
    rng = random.Random(seed)
    words = ["fee", "rate", "policy", "limit", "\n", "\n\n", ". ", "? "]
    cands = [
        _c(f"E{i}", " ".join(rng.choice(words) for _ in range(rng.randint(0, 400))))
        for i in range(rng.randint(0, 12))
    ]
    budget = rng.randint(1, 600)
    out = _run(cands, budget)
    used = sum(estimate_tokens(c.text, tokens_per_char=TPC) for c in out.kept)
    assert used <= budget
    # Every candidate is either kept or has exactly one drop decision.
    decided = {d["entity_id"] for d in out.decisions}
    assert decided.isdisjoint({c.entity_id for c in out.kept})
    assert len(decided) + len(out.kept) == len(cands)
