"""Feedback seeding for the usage-boost row (add-usage-feedback). Offline, recorded responses."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from opencg_bench import seed_feedback as sf
from opencg_bench.dataset import slice_of

SEED = "s"


def _q(qid: str, *, answer_doc="d1", answerable=True):
    return SimpleNamespace(
        id=qid, question=f"what is {qid}?", answerable=answerable, answer_doc=answer_doc
    )


def _ds(questions, confidential=None):
    docs = {
        "d1": SimpleNamespace(id="d1", source_uri="u/d1", division="retail"),
        "d2": SimpleNamespace(id="d2", source_uri="u/d2", division="retail"),
    }
    return SimpleNamespace(
        questions=questions, docs=docs, confidential_docs=lambda q: confidential or []
    )


ACCOUNTS = {"retail": "branch", "wealth": "advisor"}


def _dev_ids(n=40):
    return [f"q{i}" for i in range(n) if slice_of(f"q{i}", SEED) == "dev"]


def _ask_result(*fragments):
    async def ask(identity, question):
        return json.dumps(
            {
                "correlation_id": f"c-{identity}",
                "fragments": [{"entity_id": e, "source_uri": u} for e, u in fragments],
            }
        )

    return ask


class _Rater:
    def __init__(self):
        self.calls = []

    async def __call__(self, identity, args):
        self.calls.append((identity, args))
        return json.dumps({"feedback_id": "f", "rated_entity_ids": args["entity_ids"]})


def test_open_documents_are_rated_by_every_persona():
    ds = _ds([])
    assert sf.entitled_personas(ds, _q("a"), ACCOUNTS) == [
        "advisor",
        "branch",
        "opencg-demo-reader",
    ]


def test_a_confidential_document_is_rated_only_by_its_division():
    doc = SimpleNamespace(division="wealth")
    ds = _ds([], confidential=[doc])
    assert sf.entitled_personas(ds, _q("a"), ACCOUNTS) == ["advisor"]
    two = _ds([], confidential=[doc, SimpleNamespace(division="retail")])
    assert sf.entitled_personas(two, _q("a"), ACCOUNTS) == []


@pytest.mark.asyncio
async def test_answer_fragments_are_useful_and_the_rest_not_useful_on_dev_only():
    ids = [f"q{i}" for i in range(40)]
    dev, ev = _dev_ids(), [i for i in ids if slice_of(i, SEED) == "eval"]
    assert dev and ev
    ds = _ds([_q(i) for i in ids] + [_q("un", answerable=False, answer_doc=None)])
    rater = _Rater()
    report = await sf.seed(ds, ACCOUNTS, SEED, _ask_result(("e1", "u/d1"), ("e2", "u/d2")), rater)
    assert report.questions == len(dev)
    assert report.errors == []
    per_persona = {(i, a["rating"]): a["entity_ids"] for i, a in rater.calls[:2]}
    assert per_persona[("advisor", "useful")] == ["e1"]
    assert per_persona[("advisor", "not_useful")] == ["e2"]
    assert len(rater.calls) == len(dev) * 3 * 2
    assert all(a["correlation_id"].startswith("c-") for _, a in rater.calls)


@pytest.mark.asyncio
async def test_flip_rate_is_deterministic_and_flips_some_ratings():
    ds = _ds([_q(i) for i in _dev_ids()])
    results = []
    for _ in range(2):
        rater = _Rater()
        await sf.seed(
            ds, ACCOUNTS, SEED, _ask_result(("e1", "u/d1"), ("e2", "u/d2")), rater, flip_rate=0.5
        )
        results.append([(i, a["rating"], tuple(a["entity_ids"])) for i, a in rater.calls])
    assert results[0] == results[1]
    clean = _Rater()
    await sf.seed(ds, ACCOUNTS, SEED, _ask_result(("e1", "u/d1"), ("e2", "u/d2")), clean)
    assert results[0] != [(i, a["rating"], tuple(a["entity_ids"])) for i, a in clean.calls]


def test_overlap_reports_not_measurable_without_shared_answer_documents():
    assert sf.coverage_and_overlap({"a"}, {"b", "c"})["measurable"] is False
    out = sf.coverage_and_overlap({"a", "b"}, {"b", "c"})
    assert (out["overlap"], out["overlap_share"], out["measurable"]) == (1, 0.5, True)
