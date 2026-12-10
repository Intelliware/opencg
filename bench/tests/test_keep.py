"""Keep decisions against the ledger's reference row (D12, D16 S5)."""

from __future__ import annotations

from pathlib import Path

import pytest
from opencg_bench import SCORER_VERSION, report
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
    kw = dict(arms=["A4-x"], models=["gemma"], runs=3, confirmed=True, slice="eval")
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
    assert {m["model"] for m in card["keep"]["per_model"]} == {"gemma"}  # the plan's model
    # the baseline's arms join, filtered to the evaluation slice
    assert set(card["arms"]["gemma"]) >= {"A3", "A4-x"}
    rows = report.ledger_rows(ledger)
    assert rows[-1]["decision"] in ("kept", "not kept")


async def test_keep_target_is_passed_through(tmp_path, ds) -> None:
    ledger = tmp_path / "LEDGER.md"
    base = await _baseline(tmp_path, ds)
    report.build(base.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    report.register_target(ledger, "A4-x", "unanswerable_abstention")  # before the run
    new = await _a4(tmp_path, ds)
    card = report.build(
        new.store, [base.store], ledger=ledger, resamples=50, corpus_dir=ds.root, keep_arm="A4-x"
    )  # the registered target, without naming it again
    assert card["keep"]["target_metric"] == "unanswerable_abstention"
    assert card["keep"]["target_registered"]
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
            "scorer": SCORER_VERSION,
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

    def capture(rows, records):
        seen.extend(rows)
        return real(rows, records)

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
    row = {"date": "2026-12-02", "slice": "all", "scorer": SCORER_VERSION}
    report.ledger_append(
        ledger, {**row, "runs": "base", "arms": "A3", "reference": "base:A3", "decision": "-"}
    )
    report.ledger_append(
        ledger,
        {**row, "runs": "new,base", "arms": "A4-x", "reference": "new:A4-x", "decision": "kept"},
    )
    assert report.current_reference(ledger) == "new:A4-x"
    assert report.reference_for(ledger, "other", "other,new", "A4-y") == "new:A4-x"  # the next
    report.ledger_append(
        ledger,
        {**row, "runs": "other,new", "arms": "A4-y", "reference": "other:A4-y", "decision": "kept"},
    )
    assert report.current_reference(ledger) == "other:A4-y"
    # a rebuild of "new" finds the reference current when its row was first logged, not
    # the later "other:A4-y"
    assert report.reference_for(ledger, "new", "new,base", "A4-x") == "base:A3"
    assert report.reference_for(ledger, "other", "other,new", "A4-y") == "new:A4-x"
    # a kept change not yet logged skips its own reference
    assert report.reference_for(ledger, "other", "other,new", "A3,A4-y") == "new:A4-x"


def test_a_row_under_another_scorer_is_not_the_logged_decision(tmp_path) -> None:
    ledger = tmp_path / "LEDGER.md"
    row = {"date": "2026-12-02", "slice": "all", "decision": "kept"}
    report.ledger_append(
        ledger,
        {**row, "scorer": SCORER_VERSION, "runs": "base", "arms": "A3", "reference": "base:A3"},
    )
    report.ledger_append(
        ledger, {**row, "scorer": "0", "runs": "new,base", "arms": "A4-x", "reference": "new:A4-x"}
    )
    report.ledger_append(
        ledger,
        {**row, "scorer": SCORER_VERSION, "runs": "z", "arms": "A4-z", "reference": "z:A4-z"},
    )
    # "new" was logged only under scorer 0, so today's rebuild takes the current reference
    assert report.reference_for(ledger, "new", "new,base", "A4-x") == "z:A4-z"


async def test_a_run_finished_after_a_later_reference_doesnt_replace_it(tmp_path, ds) -> None:
    ledger = tmp_path / "LEDGER.md"
    first = await _baseline(tmp_path, ds, run_id="first")
    # "first" was scored while stopped part-way: its row decided nothing
    report.ledger_append(
        ledger,
        {
            "date": "2026-12-01",
            "runs": "first",
            "arms": "A0,A1,A2,A2b,A3",
            "slice": "all",
            "scorer": SCORER_VERSION,
            "reference": "-",
            "decision": "partial plan: no decision",
        },
    )
    second = await _baseline(tmp_path, ds, run_id="second")
    report.build(second.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    assert report.current_reference(ledger) == "second:A3"
    # "first" resumes and completes: judged against the reference current now
    assert report.reference_for(ledger, "first", "first", "A0,A1,A2,A2b,A3") == "second:A3"
    report.build(first.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    assert report.current_reference(ledger) == "second:A3"
    first_card = (first.store.dir / "scorecard.json").read_bytes()
    report.build(first.store, ledger=ledger, resamples=50, corpus_dir=ds.root, reproduce=True)
    assert (first.store.dir / "scorecard.json").read_bytes() == first_card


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
    row = {"date": "2026-12-02", "slice": "all", "scorer": SCORER_VERSION, "decision": "-"}
    report.ledger_append(ledger, {**row, "runs": "x", "arms": "A4-z", "reference": "base:A4-z"})
    with pytest.raises(report.ReportError, match="BASELINE has no arm A4-z"):
        keep(new.store, "A4-x")
    assert report.ledger_rows(ledger)[: len(rows_before)] == rows_before
    assert len(report.ledger_rows(ledger)) == len(rows_before) + 1  # only the row added here


def _make_missing(store, arm: str, model: str) -> None:
    """Mark every stored conversation of one arm and model missing (a rate limit)."""
    import json

    lines = []
    for line in store.conversations.read_text().splitlines():
        rec = json.loads(line)
        if rec["arm"] == arm and rec["model"] == model:
            rec.update(outcome="missing", missing_reason="rate_limit", answer=None)
        lines.append(json.dumps(rec))
    store.conversations.write_text("\n".join(lines) + "\n")


async def test_a_baseline_over_the_missing_limit_is_not_the_reference(tmp_path, ds) -> None:
    ledger = tmp_path / "LEDGER.md"
    base = await _baseline(tmp_path, ds)
    _make_missing(base.store, "A3", "gemma")
    card = report.build(base.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    assert report.current_reference(ledger) is None
    assert report.ledger_rows(ledger)[-1]["decision"] == (
        "missing outputs over the limit: not the reference"
    )
    assert any(
        p.startswith("gemma A3 reader_withheld: 100.0% missing") for p in card["reference_problems"]
    )
    assert "## Reference row" in (base.store.dir / "scorecard.md").read_text()


def _started(store, day: str) -> None:
    man = store.manifest()
    man["run_started"] = day + "T00:00:00+00:00"
    store.write_manifest(man)


async def test_a_stale_reference_re_run_becomes_the_reference_row(tmp_path, ds) -> None:
    ledger = tmp_path / "LEDGER.md"
    rerun = await _a4(tmp_path, ds, run_id="rerun", arms=["A3"])
    _started(rerun.store, "2026-02-15")
    with pytest.raises(report.ReportError, match="no reference row to re-run"):
        report.build(
            rerun.store, ledger=ledger, resamples=50, corpus_dir=ds.root, refresh_reference=True
        )
    base = await _baseline(tmp_path, ds)
    _started(base.store, "2026-01-01")  # 45 days before the re-run
    report.build(base.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    assert report.current_reference(ledger) == "base:A3"
    # without the flag, a re-run is a partial plan of the baseline and changes nothing
    report.build(rerun.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    assert report.current_reference(ledger) == "base:A3"
    card = report.build(
        rerun.store, ledger=ledger, resamples=50, corpus_dir=ds.root, refresh_reference=True
    )
    assert report.current_reference(ledger) == "rerun:A3"
    # it supersedes the "partial plan" row the build without the flag logged
    assert report.ledger_rows(ledger)[-1]["decision"] == (
        "re-run of the stale reference row base:A3: 45 days old at the re-run's start "
        "(limit 30); supersedes the earlier row"
    )
    assert card["reference_refresh"]["replaces"] == "base:A3"
    assert (
        "Replaces the stale reference row base:A3" in (rerun.store.dir / "scorecard.md").read_text()
    )
    n = len(report.ledger_rows(ledger))
    report.build(
        rerun.store, ledger=ledger, resamples=50, corpus_dir=ds.root, refresh_reference=True
    )
    assert len(report.ledger_rows(ledger)) == n  # a rebuild adds nothing
    with pytest.raises(report.ReportError, match="neither KEEP nor BASELINE"):
        report.build(
            rerun.store,
            [base.store],
            ledger=ledger,
            resamples=50,
            corpus_dir=ds.root,
            refresh_reference=True,
        )


async def test_a_fresh_reference_row_is_not_re_run(tmp_path, ds) -> None:
    ledger = tmp_path / "LEDGER.md"
    base = await _baseline(tmp_path, ds)
    _started(base.store, "2026-01-01")
    report.build(base.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    rows_before = report.ledger_rows(ledger)
    rerun = await _a4(tmp_path, ds, run_id="rerun", arms=["A3"])
    _started(rerun.store, "2026-01-31")  # 30 days: within the limit, same model IDs
    with pytest.raises(report.ReportError, match="base:A3 is not stale"):
        report.build(
            rerun.store, ledger=ledger, resamples=50, corpus_dir=ds.root, refresh_reference=True
        )
    assert report.ledger_rows(ledger) == rows_before


async def test_model_drift_makes_the_reference_row_stale(tmp_path, ds) -> None:
    import json

    ledger = tmp_path / "LEDGER.md"
    base = await _baseline(tmp_path, ds)
    _started(base.store, "2026-01-01")
    report.build(base.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    rerun = await _a4(tmp_path, ds, run_id="rerun", arms=["A3"])
    _started(rerun.store, "2026-01-05")  # recent, but gemma now answers as another build
    lines = []
    for line in rerun.store.conversations.read_text().splitlines():
        rec = json.loads(line)
        if rec["model"] == "gemma":
            rec["model_ids"] = ["fake-2"]
        lines.append(json.dumps(rec))
    rerun.store.conversations.write_text("\n".join(lines) + "\n")
    report.build(
        rerun.store, ledger=ledger, resamples=50, corpus_dir=ds.root, refresh_reference=True
    )
    assert report.ledger_rows(ledger)[-1]["decision"] == (
        "re-run of the stale reference row base:A3: model drift (response IDs or digest "
        "changed) for gemma"
    )


async def test_the_reference_rows_run_must_be_present(tmp_path, ds) -> None:
    import shutil

    ledger = tmp_path / "LEDGER.md"
    base = await _baseline(tmp_path, ds)
    _started(base.store, "2026-01-01")
    report.build(base.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    rerun = await _a4(tmp_path, ds, run_id="rerun", arms=["A3"])
    shutil.rmtree(base.store.dir)
    with pytest.raises(report.ReportError, match="run base isn't in"):
        report.build(
            rerun.store, ledger=ledger, resamples=50, corpus_dir=ds.root, refresh_reference=True
        )


async def test_a_reference_re_run_must_be_complete(tmp_path, ds) -> None:
    ledger = tmp_path / "LEDGER.md"
    base = await _baseline(tmp_path, ds)
    _started(base.store, "2026-01-01")
    report.build(base.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    rows_before = report.ledger_rows(ledger)

    def refresh(store):
        return report.build(
            store, ledger=ledger, resamples=50, corpus_dir=ds.root, refresh_reference=True
        )

    other = await _a4(tmp_path, ds, run_id="other", arms=["A2"])
    with pytest.raises(report.ReportError, match="needs the arm A3"):
        refresh(other.store)
    partial = await _a4(tmp_path, ds, run_id="partial", arms=["A3"], limit=1)
    with pytest.raises(report.ReportError, match="needs the full plan"):
        refresh(partial.store)
    lossy = await _a4(tmp_path, ds, run_id="lossy", arms=["A3"])
    _make_missing(lossy.store, "A3", "gemma")
    with pytest.raises(report.ReportError, match="can't be the reference row: .*gemma A3"):
        refresh(lossy.store)
    assert report.ledger_rows(ledger) == rows_before


async def test_a_keep_decision_reproduces_later(tmp_path, ds) -> None:
    ledger = tmp_path / "LEDGER.md"
    base = await _baseline(tmp_path, ds)
    report.build(base.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    new = await _a4(tmp_path, ds)
    # runs years ago: the reference's age is judged when the new row ran, not today
    for store, started in ((base.store, "2020-01-01"), (new.store, "2020-01-10")):
        man = store.manifest()
        man["run_started"] = started + "T00:00:00+00:00"
        store.write_manifest(man)

    def keep(**kw):
        return report.build(
            new.store,
            [base.store],
            ledger=ledger,
            resamples=50,
            corpus_dir=ds.root,
            keep_arm="A4-x",
            **kw,
        )

    first = keep()
    card_bytes = (new.store.dir / "scorecard.json").read_bytes()
    # a later change becomes the reference; the old decision still reproduces against base:A3
    report.ledger_append(
        ledger,
        {
            "date": "2020-02-01",
            "runs": "later,new",
            "arms": "A4-y",
            "slice": "eval",
            "scorer": first["header"]["scorer_version"],
            "reference": "later:A4-y",
            "decision": "kept",
        },
    )
    rows = report.ledger_rows(ledger)
    again = keep(reproduce=True)
    assert again["keep"]["reference"] == "A3"
    assert (new.store.dir / "scorecard.json").read_bytes() == card_bytes
    keep()  # a rebuild finds the same reference and logs nothing new
    assert report.ledger_rows(ledger) == rows
    with pytest.raises(report.ReportError, match="45 days old"):
        keep(today="2020-02-15T00:00:00+00:00")  # an explicit date still applies the rule


@pytest.mark.parametrize(("run_slice", "base_slice"), [("all", "eval"), ("dev", "eval")])
async def test_a_baseline_must_cover_the_runs_slice(tmp_path, ds, run_slice, base_slice) -> None:
    base = make_runner(tmp_path, ds, run_id="base")
    opts = Options(**OPTS, slice=base_slice)
    await start(base, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    await base.execute(plan(ds, ACCOUNTS, opts, SEED), False)
    new = await _a4(tmp_path, ds, slice=run_slice)
    with pytest.raises(report.ReportError, match="baseline 'eval' doesn't cover it"):
        report.build(
            new.store, [base.store], ledger=tmp_path / "L.md", resamples=50, corpus_dir=ds.root
        )


async def test_a_keep_over_the_missing_limit_logs_no_decision(tmp_path, ds, monkeypatch) -> None:
    ledger = tmp_path / "LEDGER.md"
    base = await _baseline(tmp_path, ds)
    report.build(base.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    new = await _a4(tmp_path, ds)
    _make_missing(new.store, "A4-x", "gemma")

    def keep():
        return report.build(
            new.store,
            [base.store],
            ledger=ledger,
            resamples=50,
            corpus_dir=ds.root,
            keep_arm="A4-x",
        )

    card = keep()
    gemma = next(m for m in card["keep"]["per_model"] if m["model"] == "gemma")
    withheld = [c for c in gemma["checks"] if c.get("withheld")]
    assert withheld and all(c["passed"] is None for c in withheld)
    # the mini corpus has no evaluation calculation question: that guard fails outright,
    # so here the change is "not kept"; with nothing failed, the ledger records no decision
    real = report.keep_decision

    def no_failures(*args, **kw):
        res = real(*args, **kw)
        for m in res["per_model"]:
            m["checks"] = [c for c in m["checks"] if c["passed"] is not False]
        res["kept"] = None
        return res

    monkeypatch.setattr(report, "keep_decision", no_failures)
    keep()
    row = report.ledger_rows(ledger)[-1]
    assert row["decision"].startswith("withheld: no decision") and row["reference"] == "-"
    assert report.current_reference(ledger) == "base:A3"


def _set_digest(store, digest: str) -> None:
    """Ollama Cloud's only drift signal: /api/show reports another digest for the same tag."""
    man = store.manifest()
    man["model_settings"]["gemma"]["digest"] = digest
    man["model_digests"] = {"gemma": digest}
    store.write_manifest(man)


async def test_a_digest_only_change_makes_the_reference_stale_not_incomparable(tmp_path, ds):
    ledger = tmp_path / "LEDGER.md"
    base = await _baseline(tmp_path, ds)
    _started(base.store, "2026-01-01")
    _set_digest(base.store, "sha256:aaa")
    report.build(base.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    rerun = await _a4(tmp_path, ds, run_id="rerun", arms=["A3"])
    _started(rerun.store, "2026-01-05")  # recent: only the digest differs
    _set_digest(rerun.store, "sha256:bbb")
    assert report.comparability_problems(rerun.store.manifest(), base.store.manifest()) == []
    report.build(
        rerun.store, ledger=ledger, resamples=50, corpus_dir=ds.root, refresh_reference=True
    )
    assert report.current_reference(ledger) == "rerun:A3"
    assert report.ledger_rows(ledger)[-1]["decision"] == (
        "re-run of the stale reference row base:A3: model drift (response IDs or digest "
        "changed) for gemma"
    )


async def test_a_digest_only_change_asks_a_keep_to_re_run_the_reference(tmp_path, ds):
    ledger = tmp_path / "LEDGER.md"
    base = await _baseline(tmp_path, ds)
    _set_digest(base.store, "sha256:aaa")
    report.build(base.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    new = await _a4(tmp_path, ds)
    _set_digest(new.store, "sha256:bbb")
    with pytest.raises(report.ReportError, match="re-run the reference row first") as err:
        report.build(
            new.store,
            [base.store],
            ledger=ledger,
            resamples=50,
            corpus_dir=ds.root,
            keep_arm="A4-x",
        )
    assert "isn't comparable" not in str(err.value)
    # a setting other than the digest still makes the runs incomparable
    man = new.store.manifest()
    man["model_settings"]["gemma"]["num_ctx"] = 4096
    new.store.write_manifest(man)
    with pytest.raises(report.ReportError, match="isn't comparable: model_settings differs"):
        report.build(
            new.store,
            [base.store],
            ledger=ledger,
            resamples=50,
            corpus_dir=ds.root,
            keep_arm="A4-x",
        )


async def test_a_re_run_never_rewinds_the_reference_to_an_older_run(tmp_path, ds) -> None:
    ledger = tmp_path / "LEDGER.md"
    base = await _baseline(tmp_path, ds)
    _started(base.store, "2026-01-01")
    _set_digest(base.store, "sha256:aaa")
    report.build(base.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    old = await _a4(tmp_path, ds, run_id="old", arms=["A3"])
    _started(old.store, "2025-12-01")  # before the reference, under another digest
    _set_digest(old.store, "sha256:zzz")
    with pytest.raises(report.ReportError, match="started before the reference row base:A3"):
        report.build(
            old.store, ledger=ledger, resamples=50, corpus_dir=ds.root, refresh_reference=True
        )
    assert report.current_reference(ledger) == "base:A3"


@pytest.mark.parametrize(
    ("field", "value"),
    [("scorer_version", "0"), ("corpus", "mini@2"), ("instruction_sha256", "other")],
)
async def test_an_incomparable_re_run_is_refused(tmp_path, ds, field, value) -> None:
    ledger = tmp_path / "LEDGER.md"
    base = await _baseline(tmp_path, ds)
    _started(base.store, "2026-01-01")
    report.build(base.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    rows_before = report.ledger_rows(ledger)
    rerun = await _a4(tmp_path, ds, run_id="rerun", arms=["A3"])
    _started(rerun.store, "2026-02-15")  # stale by age, but not the same benchmark
    man = base.store.manifest()  # the reference row was scored or run differently
    man[field] = value
    base.store.write_manifest(man)
    with pytest.raises(report.ReportError, match=f"isn't comparable .*{field} differs"):
        report.build(
            rerun.store, ledger=ledger, resamples=50, corpus_dir=ds.root, refresh_reference=True
        )
    assert report.ledger_rows(ledger) == rows_before


async def test_an_unpublishable_or_opus_re_run_never_becomes_the_reference(tmp_path, ds):
    ledger = tmp_path / "LEDGER.md"
    base = await _baseline(tmp_path, ds)
    _started(base.store, "2026-01-01")
    report.build(base.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    rows_before = report.ledger_rows(ledger)

    def refresh(store):
        return report.build(
            store, ledger=ledger, resamples=50, corpus_dir=ds.root, refresh_reference=True
        )

    waived = await _a4(tmp_path, ds, run_id="waived", arms=["A3"])
    _started(waived.store, "2026-02-15")
    man = waived.store.manifest()
    man["publishable"], man["waived"] = False, ["dirty tree"]
    waived.store.write_manifest(man)
    with pytest.raises(report.ReportError, match="needs the full plan: .*waived preflight"):
        refresh(waived.store)
    both = await _a4(tmp_path, ds, run_id="both", arms=["A3"], models=["gemma", "opus"])
    _started(both.store, "2026-02-15")
    with pytest.raises(report.ReportError, match="isn't comparable"):
        refresh(both.store)  # Opus is outside the plan: never the reference
    assert report.ledger_rows(ledger) == rows_before
    with pytest.raises(report.ReportError, match="neither KEEP nor BASELINE"):
        report.build(
            waived.store,
            ledger=ledger,
            resamples=50,
            corpus_dir=ds.root,
            refresh_reference=True,
            keep_arm="A4-x",
        )


async def test_a_keep_target_is_fixed_in_the_ledger_before_the_run(tmp_path, ds) -> None:
    import datetime as dt

    ledger = tmp_path / "LEDGER.md"
    base = await _baseline(tmp_path, ds)
    report.build(base.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    new = await _a4(tmp_path, ds)

    def keep(target=None):
        return report.build(
            new.store,
            [base.store],
            ledger=ledger,
            resamples=50,
            corpus_dir=ds.root,
            keep_arm="A4-x",
            keep_target=target,
        )

    # nothing registered: entitled accuracy, and only that
    assert keep()["keep"]["target_metric"] == "entitled_accuracy"
    with pytest.raises(report.ReportError, match="must be registered in the ledger before"):
        keep("reader_withheld")
    # registered only after the run started: refused
    report.register_target(ledger, "A4-x", "reader_withheld")
    with pytest.raises(report.ReportError, match="after its run started"):
        keep()
    # registered before the run (here, a fresh ledger row dated 2020): it must match
    kept = [x for x in ledger.read_text().splitlines() if "| target " not in x]
    ledger.write_text("\n".join(kept) + "\n")
    early = dt.datetime(2020, 1, 1, tzinfo=dt.UTC)
    report.register_target(ledger, "A4-x", "reader_withheld", now=early)
    assert keep()["keep"]["target_metric"] == "reader_withheld"
    with pytest.raises(report.ReportError, match="registers reader_withheld as A4-x's target"):
        keep("entitled_accuracy")


def test_a_registered_target_never_changes(tmp_path) -> None:
    ledger = tmp_path / "LEDGER.md"
    assert report.register_target(ledger, "A4-x", "reader_withheld") is True
    assert report.register_target(ledger, "A4-x", "reader_withheld") is False  # no duplicate
    with pytest.raises(report.ReportError, match="already registered as reader_withheld"):
        report.register_target(ledger, "A4-x", "unanswerable_abstention")
    with pytest.raises(report.ReportError, match="A4-onward arm"):
        report.register_target(ledger, "A3", "reader_withheld")
    with pytest.raises(report.ReportError, match="must be one of"):
        report.register_target(ledger, "A4-y", "accuracy")
    (row,) = report.ledger_rows(ledger)
    assert row["runs"] == "-" and row["arms"] == "A4-x" and row["reference"] == "-"
    assert report.current_reference(ledger) is None  # a target row is never a reference
    assert report.registered_target(ledger, "A4-x")[0] == "reader_withheld"


async def test_two_baselines_with_the_same_arm_are_never_pooled(tmp_path, ds) -> None:
    ledger = tmp_path / "LEDGER.md"
    base = await _baseline(tmp_path, ds)
    report.build(base.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    other = await _baseline(tmp_path, ds, run_id="other")
    new = await _a4(tmp_path, ds)
    with pytest.raises(report.ReportError, match="arm A0 is in baselines base and other"):
        report.build(
            new.store, [base.store, other.store], ledger=ledger, resamples=50, corpus_dir=ds.root
        )
    # one baseline alone is fine
    report.build(new.store, [base.store], ledger=ledger, resamples=50, corpus_dir=ds.root)


async def test_a_re_run_on_another_stack_is_refused(tmp_path, ds) -> None:
    ledger = tmp_path / "LEDGER.md"
    base = await _baseline(tmp_path, ds)
    _started(base.store, "2026-01-01")
    report.build(base.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    rerun = await _a4(tmp_path, ds, run_id="rerun", arms=["A3"])
    _started(rerun.store, "2026-02-15")  # stale by age
    man = rerun.store.manifest()
    man["configuration_hash"] = "another-stack"
    rerun.store.write_manifest(man)
    with pytest.raises(report.ReportError, match="configuration hash differs"):
        report.build(
            rerun.store, ledger=ledger, resamples=50, corpus_dir=ds.root, refresh_reference=True
        )
    assert report.current_reference(ledger) == "base:A3"


async def test_the_baseline_reproduces_after_a_later_reference(tmp_path, ds) -> None:
    from opencg_bench import SCORER_VERSION

    ledger = tmp_path / "LEDGER.md"
    base = await _baseline(tmp_path, ds)
    card = report.build(base.store, ledger=ledger, resamples=50, corpus_dir=ds.root)
    assert "reference_problems" in card and report.current_reference(ledger) == "base:A3"
    first = (base.store.dir / "scorecard.json").read_bytes()
    report.ledger_append(
        ledger,
        {
            "date": "2026-12-20",
            "runs": "later,base",
            "arms": "A4-y",
            "slice": "eval",
            "scorer": SCORER_VERSION,
            "reference": "later:A4-y",
            "decision": "kept",
        },
    )
    report.build(base.store, ledger=ledger, resamples=50, corpus_dir=ds.root, reproduce=True)
    assert (base.store.dir / "scorecard.json").read_bytes() == first
