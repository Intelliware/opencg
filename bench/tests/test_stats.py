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
    # C1: two runs still estimate p(1 - p), with a mean of variance p(1 - p)/2
    assert stats.sigma_d_from_runs({"q": [True, False]}) == pytest.approx(
        math.sqrt(0.5 * (1 / 2 + 1 / 3))
    )
    # no question with two or more scored runs (RUNS=1): no estimate, never a zero
    assert stats.sigma_d_from_runs({"q": [True]}) is None
    assert stats.sigma_d_from_runs({}) is None


def test_norm_ppf() -> None:
    assert stats.norm_ppf(0.95) == pytest.approx(1.644853627, abs=1e-8)
    assert stats.norm_ppf(0.5) == pytest.approx(0.0, abs=1e-12)
    assert stats.norm_ppf(0.01) == pytest.approx(-2.326347874, abs=1e-8)


def test_sigma_d_weights_a_question_that_lost_a_run() -> None:
    # C1: v_i * (1/r_i + 1/3); q2 lost a run, q3 two, and q3 is left out
    runs = {"q1": [True, True, False], "q2": [True, False], "q3": [True]}
    expected = ((1 / 3) * (2 / 3) + 0.5 * (1 / 2 + 1 / 3)) / 2
    assert stats.sigma_d_from_runs(runs) == pytest.approx(math.sqrt(expected))


def _exact_sf(k, n, p):
    return sum(math.comb(n, i) * p**i * (1 - p) ** (n - i) for i in range(k, n + 1))


@pytest.mark.parametrize(
    ("k", "n", "p"),
    [(3, 10, 0.5), (38, 42, 0.9), (68, 70, 0.9), (0, 20, 0.3), (20, 20, 0.3), (7, 40, 0.1)],
)
def test_binomial_tails_match_the_exact_sum(k, n, p) -> None:
    assert stats.binom_sf(k, n, p) == pytest.approx(_exact_sf(k, n, p), rel=1e-9, abs=1e-15)
    assert stats.binom_cdf(k, n, p) == pytest.approx(
        1 - _exact_sf(k + 1, n, p), rel=1e-9, abs=1e-15
    )


def test_mcnemar_does_not_underflow_at_large_n() -> None:
    a = {f"q{i}": True for i in range(60)}
    b = {f"q{i}": False for i in range(60)}
    res = stats.mcnemar(a, b)  # 60 flips one way, none the other
    assert res["p"] > 0 and res["p"] == pytest.approx(2 * 0.5**60, rel=1e-6)


def test_binomial_does_not_overflow_at_large_n() -> None:
    assert stats.binom_sf(515, 1030, 0.5) == pytest.approx(0.5124, abs=1e-3)
    # symmetry at p = 0.5: P(X <= k) = P(X >= n - k), both computed directly
    assert stats.binom_cdf(450, 1030, 0.5) == pytest.approx(
        stats.binom_sf(580, 1030, 0.5), rel=1e-9
    )
    assert 0.0 < stats.binom_cdf(450, 1030, 0.5) < 1e-4
    assert 0.0 <= stats.binom_sf(1800, 2000, 0.9) <= 1.0


def test_one_difference_follows_the_zero_variance_rule() -> None:
    assert stats.paired_t_test([0.3], 0.15).p == 0.0  # strictly beyond: rejects
    assert stats.paired_t_test([0.15], 0.15).p == 1.0  # on the boundary: a tie
    assert stats.paired_t_test([0.0], 0.15).p == 1.0
    assert stats.paired_t_test([], 0.0).p == 1.0
