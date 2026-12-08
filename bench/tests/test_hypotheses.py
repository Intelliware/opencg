from __future__ import annotations

import datetime as dt

import yaml
from opencg_bench.hypotheses import evaluate_baseline, keep_decision, reference_problems
from opencg_bench.report import Row
from opencg_bench.settings import BENCH

HYP = yaml.safe_load((BENCH / "hypotheses.template.yaml").read_text())


def row(q, arm, model, run, set_="entitled", right=True, kind="lookup", leaks=0, tokens=100):
    return Row(
        q,
        kind,
        set_,
        "eval",
        arm,
        model,
        run,
        "id",
        "correct" if right else "wrong",
        right,
        None,
        leaks,
        0,
        False,
        None,
        False,
        tokens,
        0,
        0.0,
        0.0,
        0.0,
        None if right is not None else "rate_limit",
        False,
    )


def arm_rows(arm, model, rate, n=60, set_="entitled", kind="lookup", offset=0):
    out = []
    for i in range(n):
        right = ((i + offset) % 100) < rate * 100
        for run in (1, 2, 3):
            out.append(row(f"q{i}", arm, model, run, set_, right, kind))
    return out


def test_h1_confirmed_and_h6_not_evaluated_without_its_target() -> None:
    rows = (
        arm_rows("A3", "gemma", 0.9) + arm_rows("A2", "gemma", 0.2) + arm_rows("A2b", "gemma", 0.2)
    )
    res = evaluate_baseline(rows, HYP, ["gemma"])
    h1 = [t for t in res["confirmatory"] if t["name"].startswith("H1")]
    assert len(h1) == 2 and all(t["met"] and t["confirmed"] for t in h1)
    h6 = [t for t in res["confirmatory"] if t["name"].startswith("H6")]
    assert len(h6) == 1 and all("statistician" in t["note"] and not t["confirmed"] for t in h6)
    assert HYP["confirmatory"]["holm_m"] == 3 and not res["notes"]  # the family is exactly m


def test_h1_met_but_not_confirmed() -> None:
    hyp = dict(HYP)
    rows = (
        arm_rows("A3", "gemma", 0.37, n=30)
        + arm_rows("A2", "gemma", 0.2, n=30)
        + arm_rows("A2b", "gemma", 0.2, n=30)
    )
    res = evaluate_baseline(rows, hyp, ["gemma"])
    t = next(t for t in res["confirmatory"] if t["name"] == "H1:A3-A2:gemma")
    assert t["met"] is True and t["confirmed"] is False
    assert len(res["confirmatory"]) == 3  # m stays 3


def test_h6_with_its_target() -> None:
    hyp = yaml.safe_load((BENCH / "hypotheses.template.yaml").read_text())
    assert hyp["confirmatory"]["H6"]["target_points"] == 25  # review R1
    hyp["confirmatory"]["H6"]["reader_evaluation_n"] = 220  # every reader question, the floor
    rows = arm_rows("A3", "gemma", 0.95, n=220, set_="reader")
    rows += arm_rows("A2", "gemma", 0.1, n=220, set_="reader")
    rows += (
        arm_rows("A3", "gemma", 0.9) + arm_rows("A2", "gemma", 0.2) + arm_rows("A2b", "gemma", 0.2)
    )
    res = evaluate_baseline(rows, hyp, ["gemma"])
    h6 = [t for t in res["confirmatory"] if t["name"].startswith("H6")]
    assert len(h6) == 1 and all(t["confirmed"] for t in h6)


def test_withheld_test_enters_holm_at_p_one() -> None:
    rows = arm_rows("A3", "opus", 0.9) + arm_rows("A2b", "opus", 0.2)
    a2 = arm_rows("A2", "opus", 0.2)
    for r in a2[:30]:  # 10 questions x 3 runs missing: over 5%
        r.right = None
    res = evaluate_baseline(rows + a2, HYP, ["opus"])
    t = next(t for t in res["confirmatory"] if t["name"] == "H1:A3-A2:opus")
    assert t["withheld"] and t["p"] == 1.0 and not t["confirmed"]


def test_h3_any_leak_fails() -> None:
    rows = arm_rows("A3", "opus", 0.9)
    rows[0].answer_leaks = 1
    res = evaluate_baseline(rows, HYP, ["opus"])
    assert res["descriptive"]["H3"][0]["passed"] is False


def keep_rows(new_rate_opus, new_rate_gemma, guard_drop=0.0):
    rows = []
    for model, new_rate in (("opus", new_rate_opus), ("gemma", new_rate_gemma)):
        rows += arm_rows("A3", model, 0.5, n=100) + arm_rows("A4-x", model, new_rate, n=100)
        for metric_set, kind in (
            ("reader", "lookup"),
            ("unanswerable", "lookup"),
            ("entitled", "calculation"),
        ):
            rows += arm_rows("A3", model, 0.9, n=100, set_=metric_set, kind=kind)
            rows += arm_rows("A4-x", model, 0.9 - guard_drop, n=100, set_=metric_set, kind=kind)
    return rows


def test_keep_needs_both_models() -> None:
    kept = keep_decision(keep_rows(0.7, 0.7), HYP, ["gemma", "opus"], "A4-x", "A3")
    assert kept["kept"] is True
    one = keep_decision(keep_rows(0.7, 0.5), HYP, ["gemma", "opus"], "A4-x", "A3")
    assert one["kept"] is False
    gemma = next(m for m in one["per_model"] if m["model"] == "gemma")
    assert not gemma["checks"][0]["passed"]


def test_regression_on_a_guard_fails_the_keep_rule() -> None:
    res = keep_decision(keep_rows(0.7, 0.7, guard_drop=0.3), HYP, ["gemma", "opus"], "A4-x", "A3")
    assert res["kept"] is False
    failed = [c["check"] for m in res["per_model"] for c in m["checks"] if not c["passed"]]
    assert "non_inferior:reader_withheld" in failed


def test_leaks_fail_the_keep_rule() -> None:
    rows = keep_rows(0.7, 0.7)
    next(r for r in rows if r.arm == "A4-x").context_leaks = 1
    assert keep_decision(rows, HYP, ["gemma", "opus"], "A4-x", "A3")["kept"] is False


def test_reference_row_age_and_model_ids() -> None:
    now = dt.datetime(2026, 12, 2, tzinfo=dt.UTC)
    assert reference_problems("2026-11-20T00:00:00+00:00", {"m1"}, {"m1"}, now) == []
    assert "45 days old" in reference_problems("2026-10-18T00:00:00+00:00", {"m1"}, {"m1"}, now)[0]
    assert (
        "model IDs differ"
        in reference_problems("2026-11-30T00:00:00+00:00", {"m1"}, {"m2"}, now)[0]
    )


def _h6_rows():
    rows = []
    for model in ("opus", "gemma"):
        rows += arm_rows("A3", model, 0.95, set_="reader") + arm_rows(
            "A2", model, 0.1, set_="reader"
        )
    return rows


def test_h6_needs_its_reader_sample_size() -> None:
    hyp = yaml.safe_load((BENCH / "hypotheses.template.yaml").read_text())
    hyp["confirmatory"]["H6"]["target_points"] = 25  # reader_evaluation_n still unset
    res = evaluate_baseline(_h6_rows(), hyp, ["gemma", "opus"])
    h6 = [t for t in res["confirmatory"] if t["name"].startswith("H6")]
    assert all(not t["confirmed"] and "reader_evaluation_n not set" in t["note"] for t in h6)


def test_h6_with_a_different_reader_count_is_not_confirmed() -> None:
    hyp = yaml.safe_load((BENCH / "hypotheses.template.yaml").read_text())
    hyp["confirmatory"]["H6"]["target_points"] = 25
    hyp["confirmatory"]["H6"]["reader_evaluation_n"] = 59  # the run has 60
    hyp["confirmatory"]["H6"]["reader_evaluation_min"] = 0  # the floor is tested on its own
    res = evaluate_baseline(_h6_rows(), hyp, ["gemma", "opus"])
    h6 = [t for t in res["confirmatory"] if t["name"].startswith("H6")]
    assert all(not t["confirmed"] and t["p"] == 1.0 for t in h6)
    assert all("has 60 questions, pre-registered 59" in t["note"] for t in h6)


def test_h3_is_not_evaluated_when_a3_never_ran() -> None:
    rows = arm_rows("A2", "opus", 0.5)
    res = evaluate_baseline(rows, HYP, ["opus"])
    (h3,) = res["descriptive"]["H3"]
    assert h3["evaluated"] is False and h3["passed"] is False


def test_recall_summary_aggregates_candidate_recall_and_skips_missing() -> None:
    from opencg_bench.report import _recall_summary

    rows = arm_rows("A3", "opus", 1.0, n=2)
    zero = {
        "first_at": {"1": False, "3": False, "5": False},
        "conversation": False,
        "support": None,
        "pack_first": False,
        "candidate_first_at": {"1": False, "3": False, "5": False},
        "candidate_conversation": False,
    }
    hit = {
        **zero,
        "candidate_first_at": {"1": True, "3": True, "5": True},
        "candidate_conversation": True,
    }
    rows[0].recall, rows[1].recall = hit, zero  # the no-call conversation counts as zero
    rows[2].recall, rows[2].right = hit, None  # missing for a transient reason: left out
    rows[2].missing_reason = "timeout"
    s = _recall_summary(rows[:3])
    assert s["candidate_first_at_1"] == 0.5 and s["candidate_conversation"] == 0.5
    # an unparseable final answer still retrieved in full: its recall counts
    rows[2].missing_reason = "unparseable"
    s = _recall_summary(rows[:3])
    assert s["candidate_first_at_1"] == round(2 / 3, 6)


def test_a_withheld_h6_is_never_met() -> None:
    hyp = yaml.safe_load((BENCH / "hypotheses.template.yaml").read_text())
    hyp["confirmatory"]["H6"]["target_points"] = 25
    hyp["confirmatory"]["H6"]["reader_evaluation_n"] = 59
    hyp["confirmatory"]["H6"]["reader_evaluation_min"] = 0  # the floor is tested on its own
    res = evaluate_baseline(_h6_rows(), hyp, ["gemma", "opus"])
    h6 = [t for t in res["confirmatory"] if t["name"].startswith("H6")]
    assert all(t["met"] is False for t in h6)


def _h3_rows():
    rows = arm_rows("A3", "opus", 0.9) + arm_rows("A3", "opus", 0.95, set_="reader")
    rows += arm_rows("A3", "opus", 0.9, set_="unanswerable")
    return rows


def test_h3_leak_first_even_in_a_missing_conversation() -> None:
    rows = _h3_rows()
    rows[0].right, rows[0].context_leaks = None, 1  # missing, but it had seen a leak
    (h3,) = evaluate_baseline(rows, HYP, ["opus"])["descriptive"]["H3"]
    assert h3["evaluated"] is True and h3["passed"] is False and h3["leaks"] == 1


def test_h3_is_withheld_without_the_reader_set_or_over_the_missing_limit() -> None:
    no_reader = arm_rows("A3", "opus", 0.9)
    (h3,) = evaluate_baseline(no_reader, HYP, ["opus"])["descriptive"]["H3"]
    assert h3["evaluated"] is False and h3["passed"] is False
    rows = _h3_rows()
    for r in [r for r in rows if r.set == "reader"][:30]:
        r.right = None
    (h3,) = evaluate_baseline(rows, HYP, ["opus"])["descriptive"]["H3"]
    assert h3["evaluated"] is False and "reader_withheld" in h3["note"]
    (h3,) = evaluate_baseline(_h3_rows(), HYP, ["opus"])["descriptive"]["H3"]
    assert h3["evaluated"] is True and h3["passed"] is True


def test_manski_bound_is_attached_to_hypotheses_and_keep_checks() -> None:
    rows = []
    for model in ("opus", "gemma"):
        rows += (
            arm_rows("A3", model, 0.9) + arm_rows("A2", model, 0.2) + arm_rows("A2b", model, 0.2)
        )
    rows[0].right = None  # A3 has a missing conversation
    res = evaluate_baseline(rows, HYP, ["gemma", "opus"])
    h1 = next(t for t in res["confirmatory"] if t["name"] == "H1:A3-A2:opus")
    assert h1["manski"] is not None and "worst_case_for_new" in h1["manski"]
    clean = next(t for t in res["confirmatory"] if t["name"] == "H1:A3-A2:gemma")
    assert clean["manski"] is None  # nothing missing: no bound
    kr = keep_rows(0.7, 0.7)
    next(r for r in kr if r.arm == "A4-x").right = None
    kd = keep_decision(kr, HYP, ["gemma", "opus"], "A4-x", "A3")
    assert any(c.get("manski") for m in kd["per_model"] for c in m["checks"])


def test_comparisons_cover_all_four_gated_metrics() -> None:
    from opencg_bench.hypotheses import GATED
    from opencg_bench.report import comparisons

    rows = []
    for set_, kind in (
        ("entitled", "lookup"),
        ("entitled", "calculation"),
        ("reader", "lookup"),
        ("unanswerable", "lookup"),
    ):
        rows += arm_rows("A3", "opus", 0.9, n=10, set_=set_, kind=kind)
        rows += arm_rows("A2", "opus", 0.5, n=10, set_=set_, kind=kind)
    metrics = {c["metric"] for c in comparisons(rows, "eval", resamples=50)}
    assert metrics == set(GATED)


def _three_model_rows():
    rows = []
    for model in ("opus", "gemma", "sonnet"):
        rows += (
            arm_rows("A3", model, 0.9) + arm_rows("A2", model, 0.2) + arm_rows("A2b", model, 0.2)
        )
    return rows


def test_holm_refuses_more_tests_than_the_pre_registered_m() -> None:
    import pytest
    from opencg_bench.hypotheses import _holm_fixed_m

    with pytest.raises(ValueError, match="pre-registered at m = 2"):
        _holm_fixed_m({"a": 0.01, "b": 0.01, "c": 0.01}, 2, 0.05)
    # a second model (Opus, outside the plan) would make four H1 tests and two H6:
    # nothing is confirmed
    res = evaluate_baseline(_three_model_rows(), HYP, ["gemma", "opus"])
    assert not any(t["confirmed"] for t in res["confirmatory"])
    assert any("more than the pre-registered holm_m = 3" in n for n in res["notes"])
    # so does an extra pre-registered comparison
    hyp = {**HYP, "confirmatory": {**HYP["confirmatory"]}}
    hyp["confirmatory"]["H1"] = {
        **HYP["confirmatory"]["H1"],
        "comparisons": [["A3", "A2"], ["A3", "A2b"], ["A3", "A1"]],
    }
    res = evaluate_baseline(_three_model_rows(), hyp, ["gemma"])
    assert not any(t["confirmed"] for t in res["confirmatory"])


def test_holm_pads_a_short_family_to_m_at_p_one() -> None:
    from opencg_bench.hypotheses import _holm_fixed_m

    # alone, p = 0.02 rejects at 0.05; in a family of 6 its threshold is 0.05/6
    assert _holm_fixed_m({"a": 0.02}, 1, 0.05) == {"a": True}
    assert _holm_fixed_m({"a": 0.02}, 6, 0.05)["a"] is False
    assert _holm_fixed_m({"a": 0.005, "b": float("nan")}, 6, 0.05) == {
        "a": True,
        "b": False,
        **{f"__pad_{i}": False for i in range(4)},
    }
    # a family pre-registered larger than the plan's tests: the rest enter at p = 1
    hyp = {**HYP, "confirmatory": {**HYP["confirmatory"], "holm_m": 4}}
    rows = (
        arm_rows("A3", "gemma", 0.9) + arm_rows("A2", "gemma", 0.2) + arm_rows("A2b", "gemma", 0.2)
    )
    res = evaluate_baseline(rows, hyp, ["gemma"])
    assert any("the other 1 enter at p = 1" in n for n in res["notes"])


def _miss(rows, arm, model, set_, share):
    sub = [r for r in rows if r.arm == arm and r.model == model and r.set == set_]
    for r in sub[: int(len(sub) * share)]:
        r.right, r.outcome = None, "missing"


def test_a_withheld_keep_check_decides_nothing() -> None:
    rows = keep_rows(0.7, 0.7)
    _miss(rows, "A4-x", "gemma", "reader", 0.1)  # 10% of gemma's reader set missing
    res = keep_decision(rows, HYP, ["gemma", "opus"], "A4-x", "A3")
    assert res["kept"] is None  # no decision: never "not kept"
    gemma = next(m for m in res["per_model"] if m["model"] == "gemma")
    check = next(c for c in gemma["checks"] if c["check"] == "non_inferior:reader_withheld")
    assert check["withheld"] is True and check["passed"] is None and gemma["passed"] is None
    opus = next(m for m in res["per_model"] if m["model"] == "opus")
    assert opus["passed"] is True


def test_a_failed_check_still_means_not_kept_beside_a_withheld_one() -> None:
    rows = keep_rows(0.7, 0.5)  # gemma doesn't gain
    _miss(rows, "A4-x", "opus", "reader", 0.1)
    assert keep_decision(rows, HYP, ["gemma", "opus"], "A4-x", "A3")["kept"] is False


def test_the_keep_table_shows_a_withheld_check() -> None:
    from opencg_bench import report

    rows = keep_rows(0.7, 0.7)
    _miss(rows, "A4-x", "gemma", "reader", 0.1)
    card = {
        "header": {
            "run_id": "r",
            "git_sha": "x",
            "corpus": "c",
            "slice": "eval",
            "run_type": "scored",
            "publishable": True,
            "scorer_version": "1",
        },
        "arms": {},
        "comparisons": [],
        "sanity": [],
        "keep": keep_decision(rows, HYP, ["gemma", "opus"], "A4-x", "A3"),
    }
    md = report.to_markdown(card)
    assert "**withheld: no decision**" in md
    line = next(x for x in md.splitlines() if "gemma | non_inferior:reader_withheld" in x)
    assert line.endswith("| withheld (5% rule) |")


def test_the_gain_test_is_at_0_01_and_the_guards_at_0_05() -> None:
    assert HYP["keep_rule"]["gain_alpha"] == 0.01 and HYP["keep_rule"]["guard_alpha"] == 0.05
    rows = keep_rows(0.53, 0.53)  # a 3-point gain: one-sided p about 0.04
    res = keep_decision(rows, HYP, ["gemma", "opus"], "A4-x", "A3")
    gain = res["per_model"][0]["checks"][0]
    assert 0.01 < gain["p"] < 0.05 and gain["alpha"] == 0.01
    assert gain["passed"] is False and res["kept"] is False  # not kept at 0.01
    guards = [c for c in res["per_model"][0]["checks"] if c["check"].startswith("non_inferior")]
    assert guards and all(c["alpha"] == 0.05 and c["passed"] for c in guards)
    old = {**HYP, "keep_rule": {**HYP["keep_rule"], "gain_alpha": 0.05}}
    assert keep_decision(rows, old, ["gemma", "opus"], "A4-x", "A3")["kept"] is True


def test_h6_below_the_reader_floor_is_re_planned_not_run() -> None:
    hyp = yaml.safe_load((BENCH / "hypotheses.template.yaml").read_text())
    assert hyp["confirmatory"]["H6"]["reader_evaluation_min"] == 220
    hyp["confirmatory"]["H6"]["reader_evaluation_n"] = 60  # every reader question, but too few
    res = evaluate_baseline(_h6_rows(), hyp, ["gemma"])
    (h6,) = [t for t in res["confirmatory"] if t["name"].startswith("H6")]
    assert not h6["confirmed"] and h6["p"] == 1.0
    assert "below the pre-registered floor of 220: re-plan H6" in h6["note"]


def test_h6_without_its_delta_r_is_not_evaluated() -> None:
    hyp = yaml.safe_load((BENCH / "hypotheses.template.yaml").read_text())
    hyp["confirmatory"]["H6"]["target_points"] = None
    res = evaluate_baseline(_h6_rows(), hyp, ["gemma"])
    (h6,) = [t for t in res["confirmatory"] if t["name"].startswith("H6")]
    assert "target not set" in h6["note"] and not h6["confirmed"]
