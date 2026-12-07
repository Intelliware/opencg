"""Statistics for the scorecard (design D16 "For statistical review").

- S1 per-question scores: the mean of "right" over a question's non-missing runs.
- S2 intervals: a cluster percentile bootstrap: clusters (questions sharing an answering
  document, review R3) resampled with their questions and runs kept together, arms
  paired by question; for reporting only.
- S3 decisions: one-sided paired t-tests on per-question differences with a
  cluster-robust variance and G - 1 degrees of freedom (the plain test when every cluster
  has one question), and an exact binomial test for a single-arm rate; every null
  includes its boundary.
- McNemar's exact test on per-question majority outcomes, as description only.
- Holm-Bonferroni; the Manski worst-case bound.

Implemented without SciPy: the regularised incomplete beta function (continued
fraction) gives the t distribution, and the binomial is summed exactly.
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass

BOOTSTRAP_RESAMPLES = 10_000
BOOTSTRAP_SEED = 20261202

# --- special functions -----------------------------------------------------------------


def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction for the incomplete beta function (modified Lentz)."""
    tiny, eps = 1e-300, 3e-16
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 1000):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def betainc(a: float, b: float, x: float) -> float:
    """The regularised incomplete beta function I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbeta = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
    front = math.exp(lbeta + a * math.log(x) + b * math.log1p(-x))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def t_sf(t: float, df: float) -> float:
    """P(T > t) for Student's t with `df` degrees of freedom."""
    x = df / (df + t * t)
    tail = 0.5 * betainc(df / 2.0, 0.5, x)
    return tail if t > 0 else 1.0 - tail


def binom_sf(k: int, n: int, p: float) -> float:
    """P(X >= k) for X ~ Binomial(n, p), as I_p(k, n - k + 1): stable for any n (no float
    overflow from large binomial coefficients)."""
    if k <= 0:
        return 1.0
    if k > n:
        return 0.0
    return betainc(k, n - k + 1, p)


def binom_cdf(k: int, n: int, p: float) -> float:
    """P(X <= k), as I_{1-p}(n - k, k + 1): computed directly, never as 1 - sf, so a tiny
    lower tail doesn't cancel to zero."""
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    return betainc(n - k, k + 1, 1.0 - p)


def beta_ppf(q: float, a: float, b: float) -> float:
    lo, hi = 0.0, 1.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if betainc(a, b, mid) < q:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def clopper_pearson(k: int, n: int, alpha: float = 0.05) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    lo = 0.0 if k == 0 else beta_ppf(alpha / 2, k, n - k + 1)
    hi = 1.0 if k == n else beta_ppf(1 - alpha / 2, k + 1, n - k)
    return lo, hi


# --- per-question scores (S1) ----------------------------------------------------------


def question_score(runs: Sequence[bool | None]) -> float | None:
    """Mean of right over non-missing runs; None when every run is missing."""
    got = [1.0 if r else 0.0 for r in runs if r is not None]
    return sum(got) / len(got) if got else None


def majority(runs: Sequence[bool | None]) -> bool | None:
    """Right in more than half of the non-missing runs (2 of 3); a tie is not a majority."""
    got = [r for r in runs if r is not None]
    if not got:
        return None
    return sum(got) * 2 > len(got)


def paired(a: dict[str, float | None], b: dict[str, float | None]) -> tuple[list[str], int]:
    """Questions non-missing in both arms, and how many were dropped."""
    keys = sorted(set(a) | set(b))
    both = [k for k in keys if a.get(k) is not None and b.get(k) is not None]
    return both, len(keys) - len(both)


# --- decision tests (S3) ---------------------------------------------------------------


@dataclass
class TTest:
    n: int
    mean: float
    sd: float
    t: float | None
    p: float  # one-sided p for H0: mean(d) <= delta0
    clusters: int | None = None  # G
    df: int | None = None  # G - 1

    def to_dict(self) -> dict:
        return {
            "n": self.n,
            "mean": self.mean,
            "sd": self.sd,
            "t": self.t,
            "p": self.p,
            "clusters": self.clusters,
            "df": self.df,
        }


def _groups(values: Sequence, clusters: Sequence | None) -> list[list]:
    """Values grouped by cluster label, groups in label order (deterministic); each value
    is its own cluster when there are no labels."""
    if clusters is None:
        return [[v] for v in values]
    if len(clusters) != len(values):
        raise ValueError("one cluster label per value")
    out: dict[str, list] = {}
    for v, c in zip(values, clusters, strict=True):
        out.setdefault(str(c), []).append(v)
    return [out[k] for k in sorted(out)]


def cluster_variance(values: Sequence[float], clusters: Sequence | None) -> float | None:
    """The cluster-robust variance of the mean (review R3):
    G/(G - 1) * sum over clusters of (sum of x_i - mean)^2 / n^2. With one value per
    cluster it is the usual s^2/n. None with fewer than two clusters."""
    groups = _groups(values, clusters)
    g, n = len(groups), len(values)
    if g < 2:
        return None
    m = sum(values) / n
    return g / (g - 1) * sum(sum(x - m for x in grp) ** 2 for grp in groups) / n**2


def design_effect(values: Sequence[float], clusters: Sequence | None) -> float | None:
    """The cluster-robust variance of the mean over the independent one (s^2/n); 1 when
    every cluster has one value. None when either can't be estimated."""
    n = len(values)
    if n < 2:
        return None
    m = sum(values) / n
    s2 = sum((x - m) ** 2 for x in values) / (n - 1)
    vc = cluster_variance(values, clusters)
    if vc is None or s2 < 1e-15:
        return None
    return vc / (s2 / n)


def paired_t_test(d: Sequence[float], delta0: float, clusters: Sequence | None = None) -> TTest:
    """One-sided paired t-test of H0: mean(d) <= delta0 against mean(d) > delta0, with a
    cluster-robust variance and G - 1 degrees of freedom (review R3). Without cluster
    labels every question is its own cluster, which is the plain paired t-test.

    The null includes its boundary, so a tie never rejects. With zero variance (every
    d_i equal, which one difference trivially is) the test rejects only when the common
    value is strictly beyond the boundary (D16 S3). With one cluster and varying d_i
    there is no test: p = 1.
    """
    n = len(d)
    if n == 0:
        return TTest(0, 0.0, 0.0, None, 1.0)
    mean = sum(d) / n
    sd = math.sqrt(sum((x - mean) ** 2 for x in d) / (n - 1)) if n > 1 else 0.0
    g = len(_groups(d, clusters))
    if sd < 1e-15:
        return TTest(n, mean, 0.0, None, 0.0 if mean > delta0 + 1e-12 else 1.0, g, g - 1)
    var = cluster_variance(d, clusters)
    if var is None:
        return TTest(n, mean, sd, None, 1.0, g, g - 1)
    if var < 1e-30:  # within-cluster deviations cancel: the zero-variance rule
        return TTest(n, mean, sd, None, 0.0 if mean > delta0 + 1e-12 else 1.0, g, g - 1)
    t = (mean - delta0) / math.sqrt(var)
    return TTest(n, mean, sd, t, t_sf(t, g - 1), g, g - 1)


def exact_binomial_rate(k: int, n: int, threshold: float) -> float:
    """One-sided exact p for H0: rate <= threshold: P(X >= k | rate = threshold)."""
    return binom_sf(k, n, threshold) if n else 1.0


def mcnemar(a: dict[str, bool | None], b: dict[str, bool | None]) -> dict:
    """Exact two-sided McNemar on majority outcomes, with the flipped question IDs."""
    keys = [k for k in sorted(set(a) | set(b)) if a.get(k) is not None and b.get(k) is not None]
    a_only = [k for k in keys if a[k] and not b[k]]
    b_only = [k for k in keys if b[k] and not a[k]]
    n = len(a_only) + len(b_only)
    p = 1.0 if n == 0 else min(1.0, 2 * binom_cdf(min(len(a_only), len(b_only)), n, 0.5))
    return {"right_in_first_only": a_only, "right_in_second_only": b_only, "p": p}


def holm(pvalues: dict[str, float], alpha: float = 0.05) -> dict[str, bool]:
    """Holm-Bonferroni: which hypotheses are rejected at family-wise `alpha`."""
    order = sorted(pvalues, key=lambda k: (pvalues[k], k))
    m = len(order)
    out = dict.fromkeys(order, False)
    for i, key in enumerate(order):
        if pvalues[key] <= alpha / (m - i):
            out[key] = True
        else:
            break
    return out


# --- intervals (S2) --------------------------------------------------------------------


def _percentile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return float("nan")
    idx = q * (len(sorted_vals) - 1)
    lo, hi = math.floor(idx), math.ceil(idx)
    if lo == hi:
        return sorted_vals[lo]
    if math.isinf(sorted_vals[lo]) or math.isinf(sorted_vals[hi]):
        return sorted_vals[hi]
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (idx - lo)


def bootstrap(
    items: Sequence,
    statistic: Callable[[list], float],
    resamples: int = BOOTSTRAP_RESAMPLES,
    seed: int = BOOTSTRAP_SEED,
    level: float = 0.95,
    clusters: Sequence | None = None,
) -> tuple[float, float]:
    """Percentile interval of `statistic` over resamples of `items` (questions). With
    cluster labels, whole clusters are resampled with their questions kept together."""
    if not items:
        return (float("nan"), float("nan"))
    rng = random.Random(seed)
    if clusters is None:
        n, pool = len(items), list(items)
        stats = sorted(statistic(rng.choices(pool, k=n)) for _ in range(resamples))
    else:
        groups = _groups(list(items), clusters)
        g = len(groups)
        stats = sorted(
            statistic([x for grp in rng.choices(groups, k=g) for x in grp])
            for _ in range(resamples)
        )
    tail = (1 - level) / 2
    return _percentile(stats, tail), _percentile(stats, 1 - tail)


def mean(xs: Sequence[float]) -> float:
    return sum(xs) / len(xs) if xs else float("nan")


def rate_interval(
    scores: list[float], resamples: int = BOOTSTRAP_RESAMPLES, clusters: Sequence | None = None
) -> tuple[float, float]:
    return bootstrap(scores, mean, resamples, clusters=clusters)


def ratio_of_totals_interval(
    rows: list[tuple[float, int, float, int]],
    resamples: int = BOOTSTRAP_RESAMPLES,
    clusters: Sequence | None = None,
) -> tuple[float, float]:
    """H5: rows per question are (A3 tokens, A3 correct, A1 tokens, A1 correct). A resample
    in which either arm has no correct answer gives +inf, which falls in the upper tail."""

    def stat(sample: list) -> float:
        a_tok = sum(r[0] for r in sample)
        a_ok = sum(r[1] for r in sample)
        b_tok = sum(r[2] for r in sample)
        b_ok = sum(r[3] for r in sample)
        if a_ok == 0 or b_ok == 0 or b_tok == 0:
            return math.inf
        return (a_tok / a_ok) / (b_tok / b_ok)

    return bootstrap(rows, stat, resamples, clusters=clusters)


# --- missing data (S7) -----------------------------------------------------------------


def manski_bounds(
    new: dict[str, list[bool | None]], ref: dict[str, list[bool | None]]
) -> dict[str, float]:
    """Complete-case difference new - ref, and the worst case for the new arm: its missing
    runs counted as not right, the reference arm's missing runs counted as right."""

    def worst(runs: list[bool | None], fill: bool) -> float:
        vals = [(fill if r is None else r) for r in runs]
        return sum(1.0 for v in vals if v) / len(vals) if vals else 0.0

    keys = sorted(set(new) | set(ref))
    worst_new = [worst(new.get(k, [None]), False) for k in keys]
    worst_ref = [worst(ref.get(k, [None]), True) for k in keys]
    sn = {k: question_score(new.get(k, [])) for k in keys}
    sr = {k: question_score(ref.get(k, [])) for k in keys}
    both, _ = paired(sn, sr)
    complete = mean([sn[k] - sr[k] for k in both]) if both else float("nan")
    return {"complete_case": complete, "worst_case_for_new": mean(worst_new) - mean(worst_ref)}


# --- margins (S5) ----------------------------------------------------------------------


def norm_ppf(p: float) -> float:
    """Inverse standard normal (Acklam's rational approximation, |error| < 1.2e-9)."""
    a = [
        -3.969683028665376e01,
        2.209460984245205e02,
        -2.759285104469687e02,
        1.383577518672690e02,
        -3.066479806614716e01,
        2.506628277459239e00,
    ]
    b = [
        -5.447609879822406e01,
        1.615858368580409e02,
        -1.556989798598866e02,
        6.680131188771972e01,
        -1.328068155288572e01,
    ]
    c = [
        -7.784894002430293e-03,
        -3.223964580411365e-01,
        -2.400758277161838e00,
        -2.549732539343734e00,
        4.374664141464968e00,
        2.938163982698783e00,
    ]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e00, 3.754408661907416e00]
    lo = 0.02425
    if p < lo:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1
        )
    if p > 1 - lo:
        return -norm_ppf(1 - p)
    q = p - 0.5
    r = q * q
    return (
        (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5])
        * q
        / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)
    )


def margin_points(
    sigma_d: float, n: int, guard_tests: int = 6, joint_pass: float = 0.80, alpha: float = 0.05
) -> int:
    """(z_{1-alpha} + z_{per-guard power}) * sigma_d / sqrt(N), in whole points, rounded up."""
    per_guard = joint_pass ** (1.0 / guard_tests)
    z = norm_ppf(1 - alpha) + norm_ppf(per_guard)
    return math.ceil(z * sigma_d / math.sqrt(n) * 100 - 1e-9)


def sigma_d_from_runs(
    run_indicators: dict[str, list[bool]], runs_expected: int = 3
) -> float | None:
    """S6 with C1: sigma_d^2 = mean over questions of v_i * (1/r_i + 1/R).

    v_i is a question's sample variance over its r_i non-missing runs, unbiased for
    p_i(1 - p_i); a mean of r_i runs then has variance p_i(1 - p_i)/r_i, and the equivalent
    reference row's R = `runs_expected` (3). With every run present this is (2/3) mean(v_i).
    A question with fewer than two runs gives no v_i and is left out; with none at all
    there is no estimate: None, never a zero that reads as no variance."""
    terms = []
    for runs in run_indicators.values():
        vals = [1.0 if r else 0.0 for r in runs]
        r = len(vals)
        if r >= 2:
            m = mean(vals)
            v = sum((x - m) ** 2 for x in vals) / (r - 1)
            terms.append(v * (1.0 / r + 1.0 / runs_expected))
    if not terms:
        return None
    return math.sqrt(mean(terms))
