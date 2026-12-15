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


def test_answer_documents_are_a_slices_answerable_corpus_documents():
    ids = [f"q{i}" for i in range(40)]
    dev, ev = _dev_ids()[0], next(i for i in ids if slice_of(i, SEED) == "eval")
    gone = next(i for i in ids if slice_of(i, SEED) == "eval" and i != ev)
    ds = _ds(
        [
            _q(dev, answer_doc="d1"),
            _q(ev, answer_doc="d2"),
            _q(gone, answer_doc="not-in-corpus"),
            _q("un", answerable=False, answer_doc=None),
        ]
    )
    assert sf.answer_documents(ds, SEED, "dev") == {"d1"}
    assert sf.answer_documents(ds, SEED, "eval") == {"d2"}


def test_the_scorecard_prints_the_overlap_and_flags_a_row_without_one():
    from opencg_bench import report
    from test_report_robustness import _card

    card = _card()
    card["usage_boost"] = {"arm": "A4-usage-boost", **sf.coverage_and_overlap({"a", "b"}, {"b"})}
    md = report.to_markdown(card)
    assert "## Usage boost: development and evaluation answer documents" in md
    assert "A4-usage-boost: 1 of 1 evaluation answer documents (100.0%)" in md
    assert "Not measurable" not in md
    card["usage_boost"] = {"arm": "A4-usage-boost", **sf.coverage_and_overlap({"a"}, {"b"})}
    assert "**Not measurable**" in report.to_markdown(card)
    assert "Usage boost" not in report.to_markdown(_card())


@pytest.mark.parametrize("arm", [sf.USAGE_BOOST_ARM, "A4-x"])
async def test_the_report_carries_the_overlap_only_for_a_run_with_the_usage_boost_row(
    tmp_path, arm
):
    from minicorpus import build
    from opencg_bench import dataset, report
    from opencg_bench.runner import Options, plan, start
    from test_end_to_end import ACCOUNTS, hypotheses_file, inputs, make_runner
    from test_end_to_end import SEED as RUN_SEED

    ds = dataset.load(build(tmp_path / "c"))
    runner = make_runner(tmp_path, ds)
    opts = Options(arms=[arm], models=["gemma"], runs=1, confirmed=True, slice="all")
    await start(runner, opts, RUN_SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    await runner.execute(plan(ds, ACCOUNTS, opts, RUN_SEED), False)
    card = report.build(runner.store, corpus_dir=ds.root, ledger=tmp_path / "L.md", resamples=50)
    md = (runner.store.dir / "scorecard.md").read_text()
    if arm != sf.USAGE_BOOST_ARM:
        assert "usage_boost" not in card and "Usage boost" not in md
        return
    # the mini corpus's development questions answer from mortgage-params and hr-bands,
    # its evaluation questions from hr-policy and fee-schedule: no overlap
    assert sf.answer_documents(ds, RUN_SEED, "dev") == {"mortgage-params", "hr-bands"}
    assert card["usage_boost"] == {
        "arm": sf.USAGE_BOOST_ARM,
        "eval_answer_documents": 2,
        "overlap": 0,
        "overlap_share": 0.0,
        "measurable": False,
    }
    assert "A4-usage-boost: 0 of 2 evaluation answer documents" in md
    assert "**Not measurable**" in md
