"""Keep decisions against the ledger's reference row (D12, D16 S5)."""

from __future__ import annotations

from pathlib import Path

import pytest
from opencg_bench import report
from opencg_bench.hypotheses import keep_decision
from opencg_bench.runner import Options, plan, start
from test_end_to_end import ACCOUNTS, OPTS, SEED, hypotheses_file, inputs, make_runner
from test_hypotheses import HYP, keep_rows


@pytest.fixture
def ds(tmp_path: Path):
    from minicorpus import build
    from opencg_bench import dataset

    return dataset.load(build(tmp_path / "c"))


async def _baseline(tmp_path, ds, run_id="base"):
    runner = make_runner(tmp_path, ds, run_id=run_id)
    opts = Options(**OPTS, slice="all")
    await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    await runner.execute(plan(ds, ACCOUNTS, opts, SEED), False)
    return runner


async def _a4(tmp_path, ds, run_id="new", **over):
    runner = make_runner(tmp_path, ds, run_id=run_id)
    kw = dict(arms=["A4-x"], models=["gemma", "opus"], runs=3, confirmed=True, slice="eval")
    kw.update(over)
    opts = Options(**kw)
    await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    await runner.execute(plan(ds, ACCOUNTS, opts, SEED), False)
    return runner


async def test_keep_decision_on_an_eval_run_against_an_all_slice_baseline(tmp_path, ds) -> None:
    ledger = tmp_path / "LEDGER.md"
    base = await _baseline(tmp_path, ds)
    report.build(base.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    assert report.current_reference(ledger) == "base:A3"
    new = await _a4(tmp_path, ds)
    card = report.build(
        new.store,
        [base.store],
        ledger=ledger,
        resamples=50,
        corpus_dir=ds.root,
        keep_arm="A4-x",
        strict=True,
    )
    assert card["keep"]["reference"] == "A3"
    assert {m["model"] for m in card["keep"]["per_model"]} == {"gemma", "opus"}
    # the baseline's arms join, filtered to the evaluation slice
    assert set(card["arms"]["opus"]) >= {"A3", "A4-x"}
    rows = report.ledger_rows(ledger)
    assert rows[-1]["decision"] in ("kept", "not kept")


async def test_keep_target_is_passed_through(tmp_path, ds) -> None:
    ledger = tmp_path / "LEDGER.md"
    base = await _baseline(tmp_path, ds)
    report.build(base.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    new = await _a4(tmp_path, ds)
    card = report.build(
        new.store,
        [base.store],
        ledger=ledger,
        resamples=50,
        corpus_dir=ds.root,
        keep_arm="A4-x",
        keep_target="unanswerable_abstention",
    )
    assert card["keep"]["target_metric"] == "unanswerable_abstention"
    with pytest.raises(report.ReportError, match="KEEP_TARGET"):
        report.build(
            new.store,
            [base.store],
            ledger=ledger,
            resamples=50,
            corpus_dir=ds.root,
            keep_arm="A4-x",
            keep_target="accuracy",
        )


async def test_reference_is_matched_by_exact_run_id(tmp_path, ds) -> None:
    ledger = tmp_path / "LEDGER.md"
    base = await _baseline(tmp_path, ds, run_id="r1")
    report.ledger_append(
        ledger,
        {
            "date": "2026-12-01",
            "runs": "r10",
            "arms": "A3",
            "slice": "all",
            "scorer": "1",
            "reference": "r10:A3",
            "decision": "-",
        },
    )
    new = await _a4(tmp_path, ds)
    with pytest.raises(report.ReportError, match="isn't the ledger's current reference row r10"):
        report.build(
            new.store,
            [base.store],
            ledger=ledger,
            resamples=50,
            corpus_dir=ds.root,
            keep_arm="A4-x",
        )


async def test_partial_or_unpublishable_runs_never_keep(tmp_path, ds) -> None:
    ledger = tmp_path / "LEDGER.md"
    base = await _baseline(tmp_path, ds)
    report.build(base.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    new = await _a4(tmp_path, ds, limit=1)
    with pytest.raises(report.ReportError, match="publishable"):
        report.build(
            new.store,
            [base.store],
            ledger=ledger,
            resamples=50,
            corpus_dir=ds.root,
            keep_arm="A4-x",
        )


def test_one_model_cannot_keep_a_change_alone() -> None:
    rows = [r for r in keep_rows(0.7, 0.7) if r.model == "opus"]
    res = keep_decision(rows, HYP, ["gemma", "opus"], "A4-x", "A3")
    assert res["kept"] is False
    gemma = next(m for m in res["per_model"] if m["model"] == "gemma")
    assert gemma["checks"] == [{"check": "model run", "passed": False}]


async def test_a_baseline_is_filtered_to_the_reports_slice(tmp_path, ds, monkeypatch) -> None:
    ledger = tmp_path / "LEDGER.md"
    base = await _baseline(tmp_path, ds)
    report.build(base.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    new = await _a4(tmp_path, ds)
    seen = []
    real = report.sanity_checks

    def capture(rows, opus_key, records):
        seen.extend(rows)
        return real(rows, opus_key, records)

    monkeypatch.setattr(report, "sanity_checks", capture)
    report.build(
        new.store, [base.store], ledger=ledger, resamples=50, corpus_dir=ds.root, keep_arm="A4-x"
    )
    baseline_rows = [r for r in seen if r.arm != "A4-x"]
    assert baseline_rows and all(r.slice == "eval" for r in baseline_rows)


async def test_an_incomplete_baseline_cannot_support_a_keep(tmp_path, ds) -> None:
    ledger = tmp_path / "LEDGER.md"
    runner = make_runner(tmp_path, ds, run_id="base")
    opts = Options(**OPTS, slice="all")
    await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    keys = plan(ds, ACCOUNTS, opts, SEED)
    await runner.execute(keys, False)
    report.build(runner.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    # drop half the baseline's results: its planned conversations no longer all ran
    lines = runner.store.conversations.read_text().splitlines()
    runner.store.conversations.write_text("\n".join(lines[: len(lines) // 2]) + "\n")
    new = await _a4(tmp_path, ds)
    with pytest.raises(report.ReportError, match="baseline base: .*never ran"):
        report.build(
            new.store,
            [runner.store],
            ledger=ledger,
            resamples=50,
            corpus_dir=ds.root,
            keep_arm="A4-x",
        )


async def test_a_split_problem_blocks_keep_and_reference(tmp_path, ds, monkeypatch) -> None:
    from opencg_bench import runner as runner_mod

    ledger = tmp_path / "LEDGER.md"
    base = await _baseline(tmp_path, ds)
    monkeypatch.setattr(
        runner_mod,
        "evaluation_set_problems",
        lambda hyp, ds_, seed: ["the live evaluation set isn't the registered one"],
    )
    card = report.build(base.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    assert any(g.startswith("evaluation set:") for g in card["plan_gaps"])
    assert report.current_reference(ledger) is None


def test_a_kept_change_compares_with_the_reference_before_it(tmp_path) -> None:
    ledger = tmp_path / "LEDGER.md"
    row = {"date": "2026-12-02", "slice": "all", "scorer": "1"}
    report.ledger_append(
        ledger, {**row, "runs": "base", "arms": "A3", "reference": "base:A3", "decision": "-"}
    )
    report.ledger_append(
        ledger,
        {**row, "runs": "new,base", "arms": "A4-x", "reference": "new:A4-x", "decision": "kept"},
    )
    assert report.current_reference(ledger) == "new:A4-x"
    assert report.reference_before(ledger, "new:A4-x") == "base:A3"  # a rebuild of "new"
    assert report.reference_before(ledger, "other:A4-y") == "new:A4-x"  # the next change


async def test_keep_arm_and_reference_arm_are_validated(tmp_path, ds) -> None:
    ledger = tmp_path / "LEDGER.md"
    base = await _baseline(tmp_path, ds)
    report.build(base.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    new = await _a4(tmp_path, ds)

    def keep(store, arm):
        return report.build(
            store, [base.store], ledger=ledger, resamples=50, corpus_dir=ds.root, keep_arm=arm
        )

    with pytest.raises(report.ReportError, match="A4-onward arm"):
        keep(new.store, "A1")  # a baseline arm can never be kept
    with pytest.raises(report.ReportError, match="no arm A4-typo"):
        keep(new.store, "A4-typo")
    rows_before = report.ledger_rows(ledger)
    both = await _a4(tmp_path, ds, run_id="both", arms=["A3", "A4-x"])
    with pytest.raises(report.ReportError, match="the run has its own A3"):
        keep(both.store, "A4-x")  # it would be compared with its own A3, not the baseline's
    row = {"date": "2026-12-02", "slice": "all", "scorer": "1", "decision": "-"}
    report.ledger_append(ledger, {**row, "runs": "x", "arms": "A4-z", "reference": "base:A4-z"})
    with pytest.raises(report.ReportError, match="BASELINE has no arm A4-z"):
        keep(new.store, "A4-x")
    assert report.ledger_rows(ledger)[: len(rows_before)] == rows_before
    assert len(report.ledger_rows(ledger)) == len(rows_before) + 1  # only the row added here
