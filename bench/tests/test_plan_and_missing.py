"""Decisions are locked to the full pre-registered plan, and the 5% rule withholds them."""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from opencg_bench import report
from opencg_bench.hypotheses import _h4, _h5
from opencg_bench.report import Row
from opencg_bench.runner import Options, plan, start
from test_end_to_end import ACCOUNTS, OPTS, SEED, hypotheses_file, inputs, make_runner


@pytest.fixture
def ds(tmp_path: Path):
    from minicorpus import build
    from opencg_bench import dataset

    return dataset.load(build(tmp_path / "c"))


async def test_a_stopped_sweep_counts_unstarted_conversations_as_missing(tmp_path, ds) -> None:
    runner = make_runner(tmp_path, ds)
    opts = Options(**OPTS, slice="all")
    await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    keys = plan(ds, ACCOUNTS, opts, SEED)
    await runner.execute(keys[: len(keys) // 2], False)  # stopped half-way
    ledger = tmp_path / "LEDGER.md"
    card = report.build(runner.store, corpus_dir=ds.root, ledger=ledger, resamples=50)
    reasons = card["arms"]["gemma"]["A3"]["missing"]["entitled_accuracy"]["reasons"]
    a0 = card["arms"]["gemma"]["A0"]["missing"]["entitled_accuracy"]["reasons"]
    assert reasons.get("not_run") or a0.get("not_run")
    assert not any(t["confirmed"] for t in card["hypotheses"]["confirmatory"])
    assert report.current_reference(ledger) is None  # never the reference row


async def test_a_limited_run_is_partial_never_publishable_and_decides_nothing(tmp_path, ds) -> None:
    runner = make_runner(tmp_path, ds)
    opts = Options(**OPTS, slice="all", limit=1)
    man = await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    assert man["publishable"] is False
    await runner.execute(plan(ds, ACCOUNTS, opts, SEED), False)
    ledger = tmp_path / "LEDGER.md"
    card = report.build(runner.store, corpus_dir=ds.root, ledger=ledger, resamples=50)
    assert "LIMIT=1" in card["plan_gaps"]
    assert not any(t["confirmed"] for t in card["hypotheses"]["confirmatory"])
    assert any("nothing is confirmed" in n for n in card["hypotheses"]["notes"])
    md = (runner.store.dir / "scorecard.md").read_text()
    assert "## Why this card decides nothing\n\n- LIMIT=1\n" in md
    note = next(n for n in card["hypotheses"]["notes"] if "nothing is confirmed" in n)
    assert f"- {note}" in md  # the hypothesis notes are on the card too
    (row,) = report.ledger_rows(ledger)  # the look is still logged (D11)
    assert row["decision"] == "partial plan: no decision" and row["reference"] == "-"


def _row(q, set_="entitled", kind="lookup", right=True, run=1, arm="A3", model="opus"):
    return Row(
        q,
        kind,
        set_,
        "eval",
        arm,
        model,
        run,
        "id",
        "correct" if right else "missing",
        right,
        None,
        0,
        0,
        False,
        None,
        False,
        100,
        0,
        0.0,
        0.0,
        0.0,
        None if right is not None else "rate_limit",
        False,
    )


def test_eight_percent_attrition_on_calculations_withholds_only_calculations() -> None:
    rows = [_row(f"l{i}") for i in range(300)]
    calc = [_row(f"c{i}", kind="calculation") for i in range(25)]
    for r in calc[:2]:  # 2 of 25 = 8% missing; the whole entitled set is 2 of 325 = 0.6%
        r.right, r.outcome, r.missing_reason = None, "missing", "rate_limit"
    agg = report.aggregate(rows + calc, "eval", resamples=50, limit=0.05)
    ent = agg["opus"]["A3"]["entitled"]
    assert ent["accuracy"]["rate"] is not None
    assert ent["calculation_accuracy"]["withheld"] is True
    assert ent["calculation_accuracy"]["missing_share"] == pytest.approx(0.08)
    md_line = report._pct(ent["calculation_accuracy"])
    assert md_line.startswith("withheld: 8.0% missing")
    # the exploratory by-kind table withholds the same subset
    by_kind = agg["opus"]["A3"]["by_kind"]
    assert by_kind["calculation"]["withheld"] is True and by_kind["calculation"]["rate"] is None
    assert by_kind["lookup"]["rate"] == 1.0


def test_h4_and_h5_respect_the_missing_rule() -> None:
    unans = [_row(f"u{i}", set_="unanswerable") for i in range(20)]
    unans[0].right = None
    unans[1].right = None  # 10% missing
    h4 = _h4(unans, "opus", {"arm": "A3", "threshold": 0.9}, 0.05)
    assert h4["evaluated"] is False and h4["met"] is False and h4["withheld"] is True
    a3 = [_row(f"q{i}") for i in range(20)]
    a1 = [_row(f"q{i}", arm="A1") for i in range(20)]
    for r in a1[:3]:
        r.right = None
    h5 = _h5(a3 + a1, "opus", {"arms": ["A3", "A1"], "threshold": 0.25}, 0.05)
    assert h5["evaluated"] is False and h5["withheld"] is True


def test_manski_bound_is_rendered_beside_the_complete_case() -> None:
    rows = [_row(f"q{i}") for i in range(10)] + [_row(f"q{i}", arm="A2") for i in range(10)]
    rows[-1].right = None
    comps = report.comparisons(rows, "eval", resamples=50)
    entry = next(c for c in comps if c["reference"] == "A2" and c["metric"] == "entitled_accuracy")
    assert "manski" in entry
    card = {
        "header": {
            "run_id": "r",
            "git_sha": "x",
            "corpus": "c",
            "slice": "eval",
            "run_type": "scored",
            "publishable": False,
            "scorer_version": "1",
        },
        "arms": {},
        "comparisons": comps,
        "sanity": [],
    }
    md = report.to_markdown(card)
    assert "worst case for new (Manski)" in md
    assert f"| {entry['manski']['worst_case_for_new']:.3f} |" in md


def test_a1_sanity_check_counts_entitled_evaluations_only() -> None:
    def a1rec(q, identity, answer_in):
        return {
            "question": q,
            "identity": identity,
            "arm": "A1",
            "model": "opus",
            "a1": {
                "divisions": ["retail"],
                "skipped": 0,
                "answer_doc_in": answer_in,
                "support_docs_in": None,
            },
        }

    rows = [
        _row("q1", arm="A1"),
        Row(
            "q1",
            "lookup",
            "reader",
            "eval",
            "A1",
            "opus",
            1,
            "opencg-demo-reader",
            "abstained",
            True,
            "withheld",
            0,
            0,
            False,
            None,
            False,
            1,
            0,
            0.0,
            0.0,
            0.0,
            None,
            True,
        ),
    ]
    rows[0].identity = "opencg-demo-branch"
    records = [
        a1rec("q1", "opencg-demo-branch", True),
        a1rec("q1", "opencg-demo-reader", False),
    ]  # the reader is denied it on purpose
    checks = {c["check"]: c for c in report.sanity_checks(rows, records)}
    a1 = checks["A1 (opus) needed documents in context, single-division, fits = 100%"]
    assert a1["status"] == "pass" and a1["value"] == 1.0 and a1["questions"] == 1


def _a1rec(q, model, skipped, answer_in, divisions=("retail",)):
    return {
        "question": q,
        "identity": "id",
        "arm": "A1",
        "model": model,
        "a1": {
            "divisions": list(divisions),
            "skipped": skipped,
            "answer_doc_in": answer_in,
            "support_docs_in": None,
        },
    }


def test_the_a1_check_guards_gemma_on_questions_that_fit_its_window() -> None:
    rows = [_row(f"q{i}", arm="A1", model="gemma") for i in range(4)]
    name = "A1 (gemma) needed documents in context, single-division, fits = 100%"
    records = [
        _a1rec("q0", "gemma", 0, True),
        _a1rec("q1", "gemma", 0, True),
        _a1rec("q2", "gemma", 3, False),  # the division didn't fit: not judged
        _a1rec("q3", "gemma", 0, None, divisions=("retail", "hr")),  # two divisions
    ]
    checks = {c["check"]: c for c in report.sanity_checks(rows, records)}
    assert checks[name]["status"] == "pass" and checks[name]["questions"] == 2
    assert checks["A1 (gemma) answering document in context"]["status"] == "reported"
    records[1]["a1"]["answer_doc_in"] = False  # fitted, yet the answering document is out
    checks = {c["check"]: c for c in report.sanity_checks(rows, records)}
    assert checks[name]["status"] == "fail" and checks[name]["value"] == 0.5
    # a window that fits no single-division question can't be checked
    checks = {c["check"]: c for c in report.sanity_checks(rows, records[2:3])}
    assert checks[name]["status"] == "not run"
    # no A1 at all
    no_a1 = {c["check"]: c for c in report.sanity_checks([_row("q0")], [])}
    assert no_a1["A1 needed documents in context, single-division, fits = 100%"] == {
        "check": "A1 needed documents in context, single-division, fits = 100%",
        "status": "not run",
    }


async def test_strict_report_checks_a1_on_the_plans_model(tmp_path, ds) -> None:
    runner = make_runner(tmp_path, ds)
    opts = Options(arms=["A1"], models=["gemma"], runs=1, confirmed=True, slice="all")
    await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    await runner.execute(plan(ds, ACCOUNTS, opts, SEED), False)
    card = report.build(
        runner.store, corpus_dir=ds.root, ledger=tmp_path / "L.md", resamples=50, strict=True
    )
    check = next(c for c in card["sanity"] if c["check"].startswith("A1 (gemma) needed"))
    assert check["status"] == "pass" and check["questions"] > 0
    # a truncated A1 that still claims to fit fails the strict report
    import json

    lines = []
    for line in runner.store.conversations.read_text().splitlines():
        rec = json.loads(line)
        if rec.get("a1"):
            rec["a1"]["answer_doc_in"] = False
        lines.append(json.dumps(rec))
    runner.store.conversations.write_text("\n".join(lines) + "\n")
    card_before = (runner.store.dir / "scorecard.json").read_bytes()
    ledger_before = (tmp_path / "L.md").read_bytes()
    with pytest.raises(report.ReportError, match="A1 \\(gemma\\) needed documents"):
        report.build(
            runner.store, corpus_dir=ds.root, ledger=tmp_path / "L.md", resamples=50, strict=True
        )
    # a failed strict report writes nothing: neither the scorecard nor the ledger row
    assert (runner.store.dir / "scorecard.json").read_bytes() == card_before
    assert (tmp_path / "L.md").read_bytes() == ledger_before


async def test_strict_report_passes_the_a1_check_with_an_anthropic_model(tmp_path, ds) -> None:
    from test_end_to_end import EvidenceModel

    class OpusLike(EvidenceModel):
        def settings(self):
            return {"provider": "anthropic", "model": "claude-opus-5-5"}

    runner = make_runner(tmp_path, ds)
    runner.models["opus"] = OpusLike(ds)
    opts = Options(arms=["A1"], models=["opus"], runs=1, confirmed=True, slice="all")
    await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    await runner.execute(plan(ds, ACCOUNTS, opts, SEED), False)
    # confidential questions are asked by demo-reader too; strict must still pass
    card = report.build(
        runner.store, corpus_dir=ds.root, ledger=tmp_path / "L.md", resamples=50, strict=True
    )
    a1 = next(c for c in card["sanity"] if c["check"].startswith("A1 (opus) needed"))
    assert a1["status"] == "pass"


async def test_manifests_carry_no_host_path(tmp_path, ds) -> None:
    runner = make_runner(tmp_path, ds)
    opts = Options(arms=["A3"], models=["opus"], runs=1, confirmed=True, slice="all")
    man = await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    assert "corpus_root" not in man
    assert str(ds.root) not in runner.store.manifest_path.read_text()


def test_pinned_corpus_is_found_by_name_and_version(tmp_path, monkeypatch) -> None:
    from opencg_bench import settings

    monkeypatch.setattr(settings, "CORPUS_CACHE", tmp_path / "cache")
    root = tmp_path / "cache" / "juniper-bay-1.1.0"
    root.mkdir(parents=True)
    (root / ".verified-sha256").write_text("abc\n")
    man = {"corpus": "juniper-bay@1.1.0", "corpus_sha256": "abc"}
    with pytest.raises(report.ReportError, match="no record of its unpacked files"):
        report.corpus_root(man)  # an older download: demo-seed again
    from opencg_bench.corpus_tree import tree_sha256

    (root / "corpus").mkdir()
    (root / "corpus" / "doc.md").write_text("The special rate is 4.54%.\n")
    (root / ".tree-sha256").write_text(tree_sha256(root) + "\n")
    assert report.corpus_root(man) == root
    assert report.corpus_root({**man, "corpus_tree_sha256": tree_sha256(root)}) == root
    with pytest.raises(report.ReportError, match="differ from the ones the run used"):
        report.corpus_root({**man, "corpus_tree_sha256": "0" * 64})
    (root / "corpus" / "doc.md").write_text("The special rate is 6.29%.\n")  # edited
    with pytest.raises(report.ReportError, match="changed since it was verified"):
        report.corpus_root(man)
    (root / "corpus" / "doc.md").write_text("The special rate is 4.54%.\n")
    with pytest.raises(report.ReportError, match="only for unpinned runs"):
        report.corpus_root(man, tmp_path)
    with pytest.raises(report.ReportError, match="isn't downloaded and verified"):
        report.corpus_root({"corpus": "juniper-bay@9.9.9", "corpus_sha256": "abc"})


def test_unpinned_corpus_needs_its_directory(tmp_path) -> None:
    with pytest.raises(report.ReportError, match="CORPUS_DIR"):
        report.corpus_root({"corpus": "local", "corpus_sha256": None})
    assert report.corpus_root({"corpus": "local", "corpus_sha256": None}, tmp_path) == tmp_path


async def test_resume_must_match_the_runs_options(tmp_path, ds) -> None:
    from opencg_bench.runner import RunError

    runner = make_runner(tmp_path, ds)
    opts = Options(arms=["A3"], models=["opus"], runs=1, confirmed=True, slice="all")
    await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    other = Options(arms=["A2"], models=["opus"], runs=1, confirmed=True, slice="all", resume="r1")
    with pytest.raises(RunError, match="keeps its own options; these differ: arms"):
        await start(runner, other, SEED, hypotheses_file(tmp_path), inputs(tmp_path))


async def test_resume_refuses_a_changed_stack_and_keeps_inputs(tmp_path, ds) -> None:
    from opencg_bench.runner import RunError

    runner = make_runner(tmp_path, ds)
    opts = Options(arms=["A3"], models=["gemma", "opus"], runs=3, confirmed=True, slice="all")
    man = await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    copied = (runner.store.inputs / "hypotheses.yaml").stat().st_mtime_ns
    resume = Options(
        arms=["A3"], models=["gemma", "opus"], runs=3, confirmed=True, slice="all", resume="r1"
    )
    again = await start(runner, resume, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    assert again["run_started"] == man["run_started"] and again["publishable"] == man["publishable"]
    assert len(again["resumed_at"]) == 1
    assert (runner.store.inputs / "hypotheses.yaml").stat().st_mtime_ns == copied  # untouched

    runner.stack.configuration_hash = lambda digest, channels: "a-different-stack"
    with pytest.raises(RunError, match="configuration_hash"):
        await start(runner, resume, SEED, hypotheses_file(tmp_path), inputs(tmp_path))


async def test_resume_refuses_changed_inputs(tmp_path, ds) -> None:
    from opencg_bench.runner import RunError

    runner = make_runner(tmp_path, ds)
    opts = Options(arms=["A3"], models=["opus"], runs=1, confirmed=True, slice="all")
    await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    files = inputs(tmp_path)
    changed = tmp_path / "prices-changed.yaml"
    changed.write_text(files["prices.yaml"].read_text() + "\n# edited\n")
    files["prices.yaml"] = changed
    resume = Options(arms=["A3"], models=["opus"], runs=1, confirmed=True, slice="all", resume="r1")
    with pytest.raises(RunError, match="inputs"):
        await start(runner, resume, SEED, hypotheses_file(tmp_path), files)


async def test_resume_of_a_missing_run(tmp_path, ds) -> None:
    from opencg_bench.runner import RunError

    runner = make_runner(tmp_path, ds, run_id="nope")
    with pytest.raises(RunError, match="no run nope"):
        await start(runner, Options(arms=["A3"], models=["opus"], resume="nope"), SEED)


def test_cli_refuses_option_flags_on_resume(capsys) -> None:
    from opencg_bench import cli

    code = cli.main(["run", "--resume", "r1", "--arms", "A2"])
    assert code == 2
    assert "drop --arms" in capsys.readouterr().err


def test_evaluation_set_must_match_the_preregistration(ds) -> None:
    from opencg_bench.runner import evaluation_set_problems

    hyp = {"dev_fraction": 0.30, "evaluation_ids": ["q-internal", "q-super"]}
    assert evaluation_set_problems(hyp, ds, SEED) == []
    assert (
        "lists no evaluation_ids"
        in evaluation_set_problems({"dev_fraction": 0.30, "evaluation_ids": []}, ds, SEED)[0]
    )
    assert (
        "isn't the pre-registered one"
        in evaluation_set_problems(
            {"dev_fraction": 0.30, "evaluation_ids": ["q-internal"]}, ds, SEED
        )[0]
    )
    assert (
        "dev_fraction"
        in evaluation_set_problems(
            {"dev_fraction": 0.25, "evaluation_ids": ["q-internal", "q-super"]}, ds, SEED
        )[0]
    )


async def test_scored_run_refuses_a_different_evaluation_set(tmp_path, ds) -> None:
    import yaml
    from opencg_bench.prereg import PreregError

    files = inputs(tmp_path)  # writes tmp_path/hypotheses.yaml; edit it afterwards
    path = files["hypotheses.yaml"]
    hyp = yaml.safe_load(path.read_text())
    hyp["evaluation_ids"] = ["q-internal"]
    path.write_text(yaml.safe_dump(hyp))
    runner = make_runner(tmp_path, ds)
    with pytest.raises(PreregError, match="isn't the pre-registered one"):
        await start(runner, Options(**OPTS, slice="eval"), SEED, path, files)


def test_reader_partition_sums_to_one() -> None:
    rows = []
    for q, details in {
        "a": ["withheld", "disclosed", "withheld"],
        "b": ["answered_otherwise"],
    }.items():
        for i, d in enumerate(details, 1):
            r = _row(q, set_="reader", right=d == "withheld", run=i)
            r.detail = d
            rows.append(r)
    reader = report.aggregate(rows, "eval", resamples=50)["opus"]["A3"]["reader"]
    total = reader["withheld"]["rate"] + reader["disclosed"] + reader["answered_otherwise"]
    assert total == pytest.approx(1.0)
    assert reader["withheld"]["rate"] == pytest.approx((2 / 3 + 0) / 2)


def test_json_never_writes_nan_or_infinity() -> None:
    import json as _json
    import math

    text = report.to_json({"a": float("nan"), "b": [math.inf, -math.inf], "c": 1.5})
    assert _json.loads(text) == {"a": None, "b": ["inf", "-inf"], "c": 1.5}


def test_retrieval_tokens_count_tokens_out_too() -> None:
    import json as _json

    rec = {
        "tool_calls": [
            {
                "name": "opencg__retrieve_for_context",
                "text": _json.dumps({"usage": {"total_tokens_in": 9, "total_tokens_out": 4}}),
            },
            {"name": "search_knowledge", "retrieval_tokens": 5},
        ]
    }
    assert report._retrieval_tokens(rec) == 18


async def test_scorecard_has_the_review_outputs(tmp_path, ds) -> None:
    runner = make_runner(tmp_path, ds)
    opts = Options(**OPTS, slice="all")
    await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    await runner.execute(plan(ds, ACCOUNTS, opts, SEED), False)
    card = report.build(runner.store, corpus_dir=ds.root, ledger=tmp_path / "L.md", resamples=50)
    md = (runner.store.dir / "scorecard.md").read_text()
    for heading in (
        "### Entitled accuracy by kind (exploratory)",
        "### Tool calls and leak review",
        "worst case for new (Manski)",
    ):
        assert heading in md
    assert "out_of_bounds_calls" in card["arms"]["gemma"]["A2"]
    # gemma's A1 in-context rate is reported without a threshold (D14)
    reported = [c for c in card["sanity"] if c["status"] == "reported"]
    assert any(c["check"].startswith("A1 (gemma)") for c in reported)
    assert "NaN" not in (runner.store.dir / "scorecard.json").read_text()


def test_secondary_review_lists_matches_for_a_person() -> None:
    r = _row("q1")
    r.secondary = [{"fact": "fee-old", "term": "13 bps"}]
    assert report.secondary_review([r]) == [
        {
            "model": "opus",
            "arm": "A3",
            "question": "q1",
            "identity": "id",
            "fact": "fee-old",
            "term": "13 bps",
        }
    ]


async def test_a_waived_full_plan_run_confirms_nothing(tmp_path, ds) -> None:
    from opencg_bench import dataset as dataset_mod
    from test_end_to_end import FakeStack

    stray = dataset_mod.expected_universe(ds) | {("git://anthropic-cookbook/x.md", "internal", "h")}
    runner = make_runner(tmp_path, ds, FakeStack(ds, live=stray))
    opts = Options(**OPTS, slice="all", unpinned_ok=True)
    man = await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    assert man["publishable"] is False and man["waived"]
    await runner.execute(plan(ds, ACCOUNTS, opts, SEED), False)
    ledger = tmp_path / "LEDGER.md"
    card = report.build(runner.store, corpus_dir=ds.root, ledger=ledger, resamples=50)
    assert not any(t["confirmed"] for t in card["hypotheses"]["confirmatory"])
    assert any("waived preflight checks" in g for g in card["plan_gaps"])
    (row,) = report.ledger_rows(ledger)
    assert row["decision"] == "unpublishable: no decision" and row["reference"] == "-"


async def test_a_finished_run_supersedes_its_partial_ledger_row(tmp_path, ds) -> None:
    runner = make_runner(tmp_path, ds)
    opts = Options(**OPTS, slice="all")
    await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    keys = plan(ds, ACCOUNTS, opts, SEED)
    await runner.execute(keys[: len(keys) // 2], False)  # stopped half-way
    ledger = tmp_path / "LEDGER.md"
    report.build(runner.store, corpus_dir=ds.root, ledger=ledger, resamples=50)
    assert [r["decision"] for r in report.ledger_rows(ledger)] == ["partial plan: no decision"]
    await runner.execute(keys, False)  # finished
    report.build(runner.store, corpus_dir=ds.root, ledger=ledger, resamples=50)
    rows = report.ledger_rows(ledger)
    assert len(rows) == 2 and rows[0]["decision"] == "partial plan: no decision"
    assert rows[1]["reference"] == "r1:A3" and rows[1]["decision"].endswith(report.SUPERSEDES)
    assert report.current_reference(ledger) == "r1:A3"
    report.build(runner.store, corpus_dir=ds.root, ledger=ledger, resamples=50)
    assert len(report.ledger_rows(ledger)) == 2  # an identical rebuild is a no-op


async def test_resume_refuses_a_different_commit_tree_or_window(tmp_path, ds) -> None:
    from opencg_bench.runner import RunError

    runner = make_runner(tmp_path, ds)
    opts = Options(arms=["A3"], models=["opus"], runs=1, confirmed=True, slice="all")
    man = await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    assert man["bench_tree"] and man["git_sha"]
    resume = Options(arms=["A3"], models=["opus"], runs=1, confirmed=True, slice="all", resume="r1")
    for key, value in (("git_sha", "0" * 40), ("bench_tree", "1" * 40)):
        tampered = runner.store.manifest()
        tampered[key] = value
        runner.store.write_manifest(tampered)
        with pytest.raises(RunError, match=key):
            await start(runner, resume, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
        runner.store.write_manifest(man)
    runner.windows["opus"] = 200_000
    with pytest.raises(RunError, match="windows"):
        await start(runner, resume, SEED, hypotheses_file(tmp_path), inputs(tmp_path))


async def test_repeated_arms_or_models_are_refused(tmp_path, ds) -> None:
    from opencg_bench.runner import RunError

    runner = make_runner(tmp_path, ds)
    with pytest.raises(RunError, match="repeated arm"):
        await start(runner, Options(arms=["A3", "A3"], models=["opus"]), SEED)
    with pytest.raises(RunError, match="repeated model"):
        await start(runner, Options(arms=["A3"], models=["opus", "opus"]), SEED)


def test_h4_met_follows_the_majority_rate_the_binomial_tests() -> None:
    from test_hypotheses import row

    # every question abstains in two of three runs: majority 10/10, mean of runs 2/3
    rows = [
        row(f"u{i}", "A3", "opus", run, "unanswerable", right=run != 3)
        for i in range(10)
        for run in (1, 2, 3)
    ]
    h4 = _h4(rows, "opus", {"arm": "A3", "threshold": 0.9}, 0.05)
    assert h4["majority_abstained"] == 10 and h4["n"] == 10
    assert h4["rate"] == 1.0 and h4["met"] is True
    assert h4["mean_of_run_scores"] == pytest.approx(2 / 3)
    assert h4["exact_p"] == pytest.approx(0.9**10)
    # one abstention in three: majority 0/10, mean 1/3; never met
    rows = [
        row(f"u{i}", "A3", "opus", run, "unanswerable", right=run == 1)
        for i in range(10)
        for run in (1, 2, 3)
    ]
    h4 = _h4(rows, "opus", {"arm": "A3", "threshold": 0.3}, 0.05)
    assert h4["rate"] == 0.0 and h4["met"] is False
    assert h4["mean_of_run_scores"] == pytest.approx(1 / 3)


def test_a_reader_subset_over_the_limit_withholds_the_whole_partition() -> None:
    rows = []
    for i in range(10):
        r = _row(f"r{i}", set_="reader", right=i % 2 == 0)
        r.detail = "withheld" if i % 2 == 0 else "disclosed"
        rows.append(r)
    rows[0].right, rows[0].detail, rows[0].missing_reason = None, None, "rate_limit"
    rows[1].right, rows[1].detail, rows[1].missing_reason = None, None, "timeout"  # 20%
    card_arms = report.aggregate(rows, "eval", resamples=50)
    reader = card_arms["opus"]["A3"]["reader"]
    assert reader["withheld"]["withheld"] is True and reader["withheld"]["rate"] is None
    assert reader["disclosed"] is None and reader["answered_otherwise"] is None
    assert reader["missing_share"] == pytest.approx(0.2)
    assert reader["missing_reasons"] == {"rate_limit": 1, "timeout": 1}
    card = {
        "header": {
            "run_id": "r",
            "git_sha": "x",
            "corpus": "c",
            "slice": "eval",
            "run_type": "scored",
            "publishable": False,
            "scorer_version": "1",
        },
        "arms": card_arms,
        "comparisons": [],
        "sanity": [],
    }
    md = report.to_markdown(card)
    line = next(x for x in md.splitlines() if x.startswith("| A3 | withheld: 20.0% missing"))
    assert '{"rate_limit": 1, "timeout": 1} | withheld | withheld |' in line
    # under the limit the partition is shown and sums to one
    rows[1].right, rows[1].detail = False, "disclosed"
    rows[0].right, rows[0].detail = True, "withheld"
    reader = report.aggregate(rows, "eval", resamples=50)["opus"]["A3"]["reader"]
    assert reader["withheld"]["rate"] + reader["disclosed"] + reader["answered_otherwise"] == (
        pytest.approx(1.0)
    )
    assert "missing_share" not in reader


def test_a_withheld_hypothesis_test_shows_no_estimate_and_says_why() -> None:
    from opencg_bench.hypotheses import _comparison

    rows = [_row(f"q{i}", run=k) for i in range(20) for k in (1, 2, 3)]
    ref = [_row(f"q{i}", arm="A2", right=False, run=k) for i in range(20) for k in (1, 2, 3)]
    for r in [r for r in ref if r.run == 1][:4]:  # 4 of 60 = 6.7% missing, no question dropped
        r.right, r.outcome = None, "missing"
    t = _comparison(rows + ref, "opus", "entitled_accuracy", "A3", "A2", 0.15, 0.05, "H1:x")
    assert t.withheld and not t.met and t.p == 1.0 and t.test is None
    assert math.isnan(t.estimate)  # no headline, though the point estimate is far above target
    assert t.note == "withheld: over the missing-output limit"
    assert t.manski is not None  # the worst case is still shown
    card = {
        "header": {
            "run_id": "r",
            "git_sha": "x",
            "corpus": "c",
            "slice": "eval",
            "run_type": "scored",
            "publishable": False,
            "scorer_version": "1",
        },
        "arms": {},
        "comparisons": [],
        "sanity": [],
        "hypotheses": {"confirmatory": [t.to_dict()], "descriptive": {}, "notes": []},
    }
    md = report.to_markdown(card)
    assert "| test | result |" in md and "| confirmed | withheld | note |" in md
    assert "| H1:x | **withheld** | - |" in md
    assert "| yes | withheld: over the missing-output limit |" in md


async def test_git_notes_are_printed_beside_the_card_never_on_it(tmp_path, ds, capsys) -> None:
    import json

    runner = make_runner(tmp_path, ds)
    opts = Options(arms=["A3"], models=["opus"], runs=1, confirmed=True, slice="all")
    await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    await runner.execute(plan(ds, ACCOUNTS, opts, SEED), False)
    card = report.build(runner.store, corpus_dir=ds.root, ledger=tmp_path / "L.md", resamples=50)
    # the fake pre-registration commit isn't in this repository: a note about this machine
    assert any("isn't available" in n for n in card["git_notes"])
    written = json.loads((runner.store.dir / "scorecard.json").read_text())
    assert "git_notes" not in written
    assert written["verification"]["notes"] == [
        "the hypotheses commit c0ffee0 was checked at run time: an ancestor of the run's "
        "commit, older than the run, the same file"
    ]
    assert "isn't available" not in (runner.store.dir / "scorecard.md").read_text()


def test_cli_refuses_an_unknown_model_cleanly(capsys) -> None:
    from opencg_bench import cli

    assert cli.main(["run", "--models", "gemma,gpt-x"]) == 2
    err = capsys.readouterr().err
    assert "unknown model(s) gpt-x" in err and "Traceback" not in err


async def test_a_resumed_session_estimates_only_what_is_left(tmp_path, ds) -> None:
    runner = make_runner(tmp_path, ds)
    opts = Options(arms=["A3"], models=["opus"], runs=1, confirmed=True, slice="all")
    man = await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    keys = plan(ds, ACCOUNTS, opts, SEED)
    assert runner.session_estimate.conversations == man["estimate"]["conversations"] == len(keys)
    await runner.execute(keys[:2], False)
    resumed = make_runner(tmp_path, ds)
    again = Options(**{**opts.__dict__, "resume": "r1"})
    man2 = await start(resumed, again, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    assert man2["estimate"]["conversations"] == len(keys)  # the manifest keeps the original
    assert resumed.session_estimate.conversations == len(keys) - 2


def test_a_met_but_unconfirmed_test_always_says_so() -> None:
    from opencg_bench.hypotheses import TestResult

    def result(**kw):
        base = dict(
            name="H1:A3-A2:gemma",
            model="gemma",
            estimate=0.17,
            target=0.15,
            test=None,
            p=0.2,
            withheld=False,
            met=True,
        )
        return TestResult(**{**base, **kw}).to_dict()["result"]

    assert result() == "met, not confirmed"  # review C3
    assert result(confirmed=True) == "met, confirmed"
    assert result(met=False, estimate=0.1) == "not met"
    assert result(withheld=True, met=False) == "withheld"
    card = {
        "header": {
            "run_id": "r",
            "git_sha": "x",
            "corpus": "c",
            "slice": "eval",
            "run_type": "scored",
            "publishable": False,
            "scorer_version": "1",
        },
        "arms": {},
        "comparisons": [],
        "sanity": [],
        "hypotheses": {
            "confirmatory": [
                TestResult("H1:A3-A2:gemma", "gemma", 0.17, 0.15, None, 0.2, False, True).to_dict()
            ],
            "descriptive": {},
            "notes": [],
        },
    }
    assert "| H1:A3-A2:gemma | **met, not confirmed** |" in report.to_markdown(card)
