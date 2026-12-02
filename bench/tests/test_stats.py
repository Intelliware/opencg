"""Statistics against known values (D16)."""

from __future__ import annotations

import math

import pytest
from opencg_bench import stats


def test_t_distribution_known_values() -> None:
    # one-sided P(T > t): t=2.228, df=10 -> 0.025; t=1.645, df=1e6 -> ~0.05
    assert stats.t_sf(2.228138852, 10) == pytest.approx(0.025, abs=1e-6)
    assert stats.t_sf(1.644853627, 1_000_000) == pytest.approx(0.05, abs=1e-5)
    assert stats.t_sf(-2.0, 5) == pytest.approx(1 - stats.t_sf(2.0, 5))
    assert stats.t_sf(0.0, 7) == pytest.approx(0.5)


def test_exact_binomial_matches_the_design_numbers() -> None:
    # D16 S4: 42 of 42 at 90% gives p = 0.9^42 ~ 0.012
    assert stats.exact_binomial_rate(42, 42, 0.9) == pytest.approx(0.9**42)
    assert stats.exact_binomial_rate(42, 42, 0.9) == pytest.approx(0.0120, abs=5e-4)
    # 68 of 70 -> ~0.024; 96 of 100 -> ~0.024
    assert stats.exact_binomial_rate(68, 70, 0.9) == pytest.approx(0.0243, abs=1e-3)
    assert stats.exact_binomial_rate(96, 100, 0.9) == pytest.approx(0.0237, abs=1e-3)


def test_clopper_pearson_known_values() -> None:
    lo, hi = stats.clopper_pearson(42, 42)
    assert hi == 1.0 and lo == pytest.approx((0.025) ** (1 / 42), abs=1e-6)
    lo, hi = stats.clopper_pearson(5, 10)
    assert lo == pytest.approx(0.187086, abs=1e-5) and hi == pytest.approx(0.812914, abs=1e-5)


def test_paired_t_test_against_a_target() -> None:
    d = [0.4, 0.3, 0.5, 0.2, 0.6, 0.4, 0.3, 0.5]
    res = stats.paired_t_test(d, 0.15)
    sd = math.sqrt(sum((x - 0.4) ** 2 for x in d) / 7)
    assert res.mean == pytest.approx(0.4)
    assert res.t == pytest.approx((0.4 - 0.15) / (sd / math.sqrt(8)))
    assert res.p == pytest.approx(stats.t_sf(res.t, 7))
    assert res.p < 0.001


def test_tie_at_the_boundary_never_rejects() -> None:
    assert stats.paired_t_test([0.0] * 50, 0.0).p == 1.0
    assert stats.paired_t_test([0.15] * 50, 0.15).p == 1.0
    assert stats.paired_t_test([0.2] * 50, 0.15).p == 0.0  # strictly beyond: rejects


def test_question_scores_and_majority() -> None:
    assert stats.question_score([True, False, None]) == 0.5
    assert stats.question_score([None, None]) is None
    assert stats.majority([True, True, False]) is True
    assert stats.majority([True, False, None]) is False  # a tie is not a majority


def test_paired_drops_questions_missing_in_either_arm() -> None:
    keys, dropped = stats.paired({"a": 1.0, "b": None, "c": 0.5}, {"a": 0.0, "b": 1.0})
    assert keys == ["a"] and dropped == 2


def test_holm() -> None:
    p = {"h1": 0.001, "h2": 0.02, "h3": 0.04, "h4": 0.3}
    # thresholds 0.0125, 0.0167, 0.025, 0.05: h1 rejects, h2 (0.02 > 0.0167) stops the chain
    assert stats.holm(p) == {"h1": True, "h2": False, "h3": False, "h4": False}
    assert stats.holm({"a": 0.01, "b": 0.02}) == {"a": True, "b": True}
    assert stats.holm({"a": 1.0, "b": 0.001}, alpha=0.05)["b"] is True


def test_mcnemar() -> None:
    a = {"q1": True, "q2": True, "q3": False, "q4": True}
    b = {"q1": False, "q2": True, "q3": True, "q4": False}
    res = stats.mcnemar(a, b)
    assert res["right_in_first_only"] == ["q1", "q4"] and res["right_in_second_only"] == ["q3"]
    assert res["p"] == pytest.approx(1.0)


def test_bootstrap_is_deterministic_and_sane() -> None:
    scores = [1.0] * 70 + [0.0] * 30
    lo, hi = stats.rate_interval(scores, resamples=2000)
    assert lo < 0.7 < hi and 0.58 < lo and hi < 0.8
    assert stats.rate_interval(scores, resamples=2000) == (lo, hi)


def test_ratio_interval_with_zero_correct_resamples_goes_to_infinity() -> None:
    rows = [(100.0, 0, 1000.0, 1)] * 10
    lo, hi = stats.ratio_of_totals_interval(rows, resamples=200)
    assert math.isinf(lo) and math.isinf(hi)
    rows = [(100.0, 1, 1000.0, 1)] * 10
    assert stats.ratio_of_totals_interval(rows, resamples=200) == (0.1, 0.1)


def test_manski_worst_case_direction() -> None:
    # spec scenario: A3 (new) 1 missing, A2 (reference) missing more
    new = {"q1": [True], "q2": [None], "q3": [True], "q4": [True]}
    ref = {"q1": [True], "q2": [False], "q3": [None], "q4": [None]}
    b = stats.manski_bounds(new, ref)
    # worst case: new's missing -> not right (q2 = 0); ref's missing -> right (q3, q4 = 1)
    assert b["worst_case_for_new"] == pytest.approx(0.75 - 0.75)
    assert b["complete_case"] == pytest.approx(0.0)  # only q1 is non-missing in both


def test_margins_match_the_design_table() -> None:
    # D16 S5: sigma_d = 0.30, six guard tests, joint pass >= 80%
    assert stats.margin_points(0.30, 350) == 6
    assert stats.margin_points(0.30, 330) == 6
    assert stats.margin_points(0.30, 70) == 13
    assert stats.margin_points(0.30, 290) == 7
    assert stats.margin_points(0.30, 42) == 16
    assert stats.margin_points(0.30, 36) == 18


def test_sigma_d_from_runs() -> None:
    # every question flips 2:1 -> run variance 1/3 -> sigma_d^2 = (2/3)(1/3)
    runs = {f"q{i}": [True, True, False] for i in range(10)}
    assert stats.sigma_d_from_runs(runs) == pytest.approx(math.sqrt(2 / 9))
    assert stats.sigma_d_from_runs({"q": [True, True, True]}) == 0.0


def test_norm_ppf() -> None:
    assert stats.norm_ppf(0.95) == pytest.approx(1.644853627, abs=1e-8)
    assert stats.norm_ppf(0.5) == pytest.approx(0.0, abs=1e-12)
    assert stats.norm_ppf(0.01) == pytest.approx(-2.326347874, abs=1e-8)


def test_sigma_d_counts_only_questions_with_three_runs() -> None:
    runs = {"q1": [True, True, False], "q2": [True, False]}  # q2 lost a run
    assert stats.sigma_d_from_runs(runs) == pytest.approx(math.sqrt(2 / 9))
