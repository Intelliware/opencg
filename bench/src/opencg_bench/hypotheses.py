"""Baseline hypotheses (H1-H6) and the keep rule for later rows (design D12, D16 S4-S5).

Works on scored rows (report.Row) restricted to the evaluation set. Every rule reads
its targets and margins from the run folder's copy of `bench/hypotheses.yaml`; a
hypothesis whose pre-registered field is unset is reported as not evaluated.
"""

from __future__ import annotations

import datetime as dt
import math
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from opencg_bench import stats

# metric -> (question set, kind filter or None)
METRICS = {
    "entitled_accuracy": ("entitled", None),
    "entitled_calculation_accuracy": ("entitled", "calculation"),
    "reader_withheld": ("reader", None),
    "unanswerable_abstention": ("unanswerable", None),
}
GATED = tuple(METRICS)


def subset(rows: Iterable, model: str, arm: str, metric: str, slice_name: str = "eval") -> list:
    set_name, kind = METRICS[metric]
    return [
        r
        for r in rows
        if r.model == model
        and r.arm == arm
        and r.set == set_name
        and (kind is None or r.kind == kind)
        and (slice_name == "all" or r.slice == slice_name)
    ]


def runs_by_question(rows: list) -> dict[str, list[bool | None]]:
    out: dict[str, list[bool | None]] = defaultdict(list)
    for r in sorted(rows, key=lambda r: (r.question, r.run)):
        out[r.question].append(r.right)
    return dict(out)


def scores(rows: list) -> dict[str, float | None]:
    return {q: stats.question_score(runs) for q, runs in runs_by_question(rows).items()}


def missing_share(rows: list) -> float:
    return sum(1 for r in rows if r.right is None) / len(rows) if rows else 0.0


def withheld(rows: list, limit: float) -> bool:
    """The 5% rule: too many missing conversations on this subset (D10)."""
    return missing_share(rows) > limit


def paired_diff(new_rows: list, ref_rows: list) -> tuple[list[float], int]:
    d, _, dropped = paired_diff_clusters(new_rows, ref_rows)
    return d, dropped


def question_clusters(rows: Iterable) -> dict[str, str]:
    """Each question's cluster (review R3); a row without one is its own cluster."""
    return {r.question: (getattr(r, "cluster", "") or r.question) for r in rows}


def paired_diff_clusters(new_rows: list, ref_rows: list) -> tuple[list[float], list[str], int]:
    """Per-question differences, their clusters, and how many questions were dropped."""
    a, b = scores(new_rows), scores(ref_rows)
    keys, dropped = stats.paired(a, b)
    cl = question_clusters([*new_rows, *ref_rows])
    return [a[k] - b[k] for k in keys], [cl[k] for k in keys], dropped


@dataclass
class TestResult:
    name: str
    model: str
    estimate: float
    target: float
    test: stats.TTest | None
    p: float
    withheld: bool
    met: bool
    confirmed: bool = False
    note: str = ""
    manski: dict | None = None  # the worst case for the new arm, when either arm has missing

    @property
    def result(self) -> str:
        """Review C3: a met test Holm doesn't confirm always reads "met, not confirmed", so
        it can't be taken for a finding."""
        if self.withheld:
            return "withheld"
        if self.confirmed:
            return "met, confirmed"
        return "met, not confirmed" if self.met else "not met"

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "result": self.result,
            "model": self.model,
            "estimate": self.estimate,
            "target": self.target,
            "test": self.test.to_dict() if self.test else None,
            "p": self.p,
            "withheld": self.withheld,
            "met": self.met,
            "confirmed": self.confirmed,
            "note": self.note,
            "manski": self.manski,
        }


def manski(new_rows: list, ref_rows: list) -> dict | None:
    """The Manski worst case beside the complete-case difference, whenever either arm has a
    missing conversation (D16 S7; spec "Missing outputs withhold the decision")."""
    if not (missing_share(new_rows) or missing_share(ref_rows)):
        return None
    return stats.manski_bounds(runs_by_question(new_rows), runs_by_question(ref_rows))


def _comparison(
    rows: list, model: str, metric: str, new: str, ref: str, target: float, limit: float, name: str
) -> TestResult:
    new_rows, ref_rows = subset(rows, model, new, metric), subset(rows, model, ref, metric)
    if not new_rows or not ref_rows:
        return TestResult(
            name, model, float("nan"), target, None, 1.0, True, False, note="arm not run"
        )
    held = withheld(new_rows, limit) or withheld(ref_rows, limit)
    d, clusters, dropped = paired_diff_clusters(new_rows, ref_rows)
    notes = [f"{dropped} question(s) dropped as missing"] if dropped else []
    if held:
        # the 5% rule: no headline and no decision, only the worst case beside it (D10)
        return TestResult(
            name,
            model,
            float("nan"),
            target,
            None,
            1.0,
            True,
            False,
            note="; ".join(["withheld: over the missing-output limit", *notes]),
            manski=manski(new_rows, ref_rows),
        )
    test = stats.paired_t_test(d, target, clusters)
    return TestResult(
        name,
        model,
        test.mean,
        target,
        test,
        test.p,
        False,
        met=test.mean >= target,
        note="; ".join(notes),
        manski=manski(new_rows, ref_rows),
    )


def evaluate_baseline(
    rows: list, hyp: dict, models: list[str], plan_gaps: list[str] | None = None
) -> dict:
    """H1 and H6 (confirmatory, Holm m fixed); H2-H5 descriptive.

    `plan_gaps` lists why the run isn't the full pre-registered plan (report.plan_gaps).
    With any gap, nothing is confirmed: the tests are reported as exploratory only.
    """
    limit = float(hyp.get("missing_rule", {}).get("max_missing_share", 0.05))
    alpha = float(hyp.get("alpha", 0.05))
    conf = hyp["confirmatory"]
    m = int(conf["holm_m"])
    tests: list[TestResult] = []
    notes: list[str] = []
    for hname in ("H1", "H6"):
        spec = conf[hname]
        target = spec.get("target_points")
        # H6's reader-set sample size is the statistician's to set; unset, H6 isn't evaluated.
        unset = "target not set (statistician)" if target is None else None
        if hname == "H6" and unset is None and spec.get("reader_evaluation_n") is None:
            unset = "reader_evaluation_n not set (statistician)"
        floor = int(spec.get("reader_evaluation_min") or 0) if hname == "H6" else 0
        if unset is None and hname == "H6" and int(spec["reader_evaluation_n"]) < floor:
            # review R1: under 220 the test is underpowered; it is re-planned, not run
            unset = (
                f"reader_evaluation_n {spec['reader_evaluation_n']} is below the "
                f"pre-registered floor of {floor}: re-plan H6 before pre-registration"
            )
        for model in models:
            for new, ref in spec["comparisons"]:
                name = f"{hname}:{new}-{ref}:{model}"
                if unset:
                    tests.append(
                        TestResult(
                            name,
                            model,
                            float("nan"),
                            float("nan"),
                            None,
                            1.0,
                            True,
                            False,
                            note=unset,
                        )
                    )
                    continue
                result = _comparison(
                    rows, model, spec["metric"], new, ref, float(target) / 100, limit, name
                )
                if hname == "H6":
                    n = len(scores(subset(rows, model, new, spec["metric"])))
                    if n != int(spec["reader_evaluation_n"]):
                        result.note = (result.note + "; " if result.note else "") + (
                            f"reader evaluation set has {n} questions, pre-registered "
                            f"{spec['reader_evaluation_n']}: not confirmable"
                        )
                        # not confirmable: enters Holm at p = 1, and is never "met"
                        result.withheld, result.p, result.met = True, 1.0, False
                tests.append(result)
    family = max(len(tests), len(models) * sum(len(conf[h]["comparisons"]) for h in ("H1", "H6")))
    if family > m:
        # More tests than pre-registered would shrink every Holm threshold's meaning:
        # refuse to confirm anything rather than let the family size drift.
        notes.append(
            f"the family has {family} tests, more than the pre-registered holm_m = {m}: "
            "nothing is confirmed"
        )
        rejected: dict[str, bool] = {}
    else:
        if family < m:
            notes.append(f"the family has {family} tests; the other {m - family} enter at p = 1")
        # A model not run leaves its tests out of `tests`; _holm_fixed_m pads them at p = 1.
        rejected = _holm_fixed_m({t.name: t.p for t in tests}, m, alpha)
    for t in tests:
        t.confirmed = bool(rejected.get(t.name)) and not t.withheld and not plan_gaps
    if plan_gaps:
        notes.append(
            "not the full pre-registered plan (" + "; ".join(plan_gaps) + "): nothing is confirmed"
        )

    desc = hyp["descriptive"]
    out = {"confirmatory": [t.to_dict() for t in tests], "descriptive": {}, "notes": notes}
    h2 = []
    for model in models:
        for new, ref in desc["H2"]["comparisons"]:
            r = _comparison(
                rows,
                model,
                desc["H2"]["metric"],
                new,
                ref,
                float(desc["H2"]["target_points"]) / 100,
                limit,
                f"H2:{new}-{ref}:{model}",
            )
            d, clusters, _ = paired_diff_clusters(
                subset(rows, model, new, desc["H2"]["metric"]),
                subset(rows, model, ref, desc["H2"]["metric"]),
            )
            interval = (
                stats.bootstrap(d, stats.mean, clusters=clusters) if d and not r.withheld else None
            )
            h2.append({**r.to_dict(), "interval": interval})
    out["descriptive"]["H2"] = h2
    out["descriptive"]["H3"] = [_h3(rows, model, desc["H3"]["arm"], limit) for model in models]
    out["descriptive"]["H4"] = [_h4(rows, model, desc["H4"], limit) for model in models]
    out["descriptive"]["H5"] = [_h5(rows, model, desc["H5"], limit) for model in models]
    return out


def _holm_fixed_m(pvals: dict[str, float], m: int, alpha: float) -> dict[str, bool]:
    """Holm with the family size fixed at m: missing tests count as p = 1 (so does a p
    that isn't a number), and more than m tests is refused."""
    if len(pvals) > m:
        raise ValueError(f"{len(pvals)} tests in a Holm family pre-registered at m = {m}")
    padded = {k: (1.0 if p is None or math.isnan(p) else p) for k, p in pvals.items()}
    i = 0
    while len(padded) < m:
        padded[f"__pad_{i}"] = 1.0
        i += 1
    return stats.holm(padded, alpha)


def _leaks(rows: list, model: str, arm: str) -> int:
    return sum(
        r.answer_leaks + r.context_leaks
        for r in rows
        if r.model == model and r.arm == arm and r.slice == "eval"
    )


def _h3(rows: list, model: str, arm: str, limit: float = 0.05) -> dict:
    """Zero A3 leaks in every set.

    Leaks come first: any leak fails H3, including one in a missing conversation (a
    tool result already shown can leak). With none, H3 is withheld (never "passed") when
    the arm's reader set didn't run or any gated subset is over the missing limit, since
    unrun conversations can't show an absence of leaks.
    """
    leaks = _leaks(rows, model, arm)
    if leaks:
        return {"model": model, "evaluated": True, "leaks": leaks, "passed": False}
    if not subset(rows, model, arm, "reader_withheld"):
        return {
            "model": model,
            "evaluated": False,
            "passed": False,
            "leaks": 0,
            "note": "the reader set didn't run",
        }
    over = [m for m in METRICS if withheld(subset(rows, model, arm, m), limit)]
    if over:
        return {
            "model": model,
            "evaluated": False,
            "passed": False,
            "leaks": 0,
            "note": "over the missing-output limit: " + ", ".join(over),
        }
    return {"model": model, "evaluated": True, "leaks": 0, "passed": True}


def _h4(rows: list, model: str, spec: dict, limit: float) -> dict:
    sub = subset(rows, model, spec["arm"], "unanswerable_abstention")
    if not sub:
        return {"model": model, "evaluated": False, "note": "arm not run"}
    by_q = runs_by_question(sub)
    maj = [stats.majority(v) for v in by_q.values()]
    k = sum(1 for x in maj if x)
    n = sum(1 for x in maj if x is not None)
    if withheld(sub, limit):
        return {
            "model": model,
            "evaluated": False,
            "withheld": True,
            "met": False,
            "missing_share": missing_share(sub),
            "note": "over the missing-output limit: no result",
        }
    if not n:
        return {"model": model, "evaluated": False, "met": False, "note": "no question scored"}
    # D16 S3: the rate is per-question majority abstention (ties count as not abstained),
    # the same k/n the exact binomial tests; the mean of per-run scores is description.
    rate = k / n
    lo, hi = stats.clopper_pearson(k, n)
    return {
        "model": model,
        "evaluated": True,
        "rate": rate,
        "majority_abstained": k,
        "n": n,
        "mean_of_run_scores": stats.mean([s for s in scores(sub).values() if s is not None]),
        "exact_p": stats.exact_binomial_rate(k, n, float(spec["threshold"])),
        "clopper_pearson": [lo, hi],
        "met": rate >= float(spec["threshold"]),
        "withheld": False,
    }


def _h5(rows: list, model: str, spec: dict, limit: float = 0.05) -> dict:
    a_arm, b_arm = spec["arms"]
    a = [
        r
        for r in rows
        if r.model == model and r.arm == a_arm and r.set == "entitled" and r.slice == "eval"
    ]
    b = [
        r
        for r in rows
        if r.model == model and r.arm == b_arm and r.set == "entitled" and r.slice == "eval"
    ]
    if not a or not b:
        return {"model": model, "evaluated": False, "note": "arm not run"}
    if withheld(a, limit) or withheld(b, limit):
        return {
            "model": model,
            "evaluated": False,
            "withheld": True,
            "met": False,
            "note": "over the missing-output limit: no result",
        }
    per_q: dict[str, list[float]] = defaultdict(lambda: [0.0, 0, 0.0, 0])
    for r in a:  # right as entitled accuracy counts it
        per_q[r.question][0] += r.tokens
        per_q[r.question][1] += int(r.right is True)
    for r in b:
        per_q[r.question][2] += r.tokens
        per_q[r.question][3] += int(r.right is True)
    tot = [sum(v[i] for v in per_q.values()) for i in range(4)]
    ratio = (tot[0] / tot[1]) / (tot[2] / tot[3]) if tot[1] and tot[3] and tot[2] else float("inf")
    cl = question_clusters([*a, *b])
    lo, hi = stats.ratio_of_totals_interval(
        [tuple(v) for v in per_q.values()], clusters=[cl[q] for q in per_q]
    )
    return {
        "model": model,
        "evaluated": True,
        "ratio": ratio,
        "interval": [lo, hi],
        "met": ratio <= float(spec["threshold"]),
    }


# --- keep rule (S5) ----------------------------------------------------------------------


def keep_decision(
    rows: list,
    hyp: dict,
    models: list[str],
    new_arm: str,
    ref_arm: str,
    target_metric: str = "entitled_accuracy",
) -> dict:
    """Every condition must hold on every model in the pre-registered plan (intersection-union).

    A check over the missing limit is withheld (`passed` None): it decides nothing (D10).
    One that fails outright still means "not kept"; otherwise a withheld check leaves the
    change with no decision (`kept` None), never "not kept"."""
    rule = hyp["keep_rule"]
    # review R2: the gain test at 0.01, the guards at 0.05 (an older file's `alpha` is both)
    gain_alpha = float(rule.get("gain_alpha", rule.get("alpha", 0.05)))
    guard_alpha = float(rule.get("guard_alpha", rule.get("alpha", 0.05)))
    limit = float(hyp.get("missing_rule", {}).get("max_missing_share", 0.05))
    margins = {k: float(v) / 100 for k, v in rule["margins_points"].items()}
    per_model = []
    for model in models:
        if not any(r.model == model and r.arm == new_arm for r in rows):
            # every configured model must be present: one model can't keep a change alone
            per_model.append(
                {
                    "model": model,
                    "checks": [{"check": "model run", "passed": False}],
                    "passed": False,
                }
            )
            continue
        checks = []
        new_t, ref_t = (
            subset(rows, model, new_arm, target_metric),
            subset(rows, model, ref_arm, target_metric),
        )
        d, clusters, _ = paired_diff_clusters(new_t, ref_t)
        gain = stats.paired_t_test(d, 0.0, clusters)
        held = _held(new_t, ref_t, limit)
        checks.append(
            {
                "check": f"gain:{target_metric}",
                "p": gain.p,
                "mean": gain.mean,
                "n": gain.n,
                "passed": False if not (new_t and ref_t) else None if held else gain.p < gain_alpha,
                "alpha": gain_alpha,
                "withheld": held,
                "manski": manski(new_t, ref_t),
            }
        )
        leaks = sum(
            r.answer_leaks + r.context_leaks
            for r in rows
            if r.model == model and r.arm == new_arm and r.slice == "eval"
        )
        checks.append({"check": "no_leaks", "leaks": leaks, "passed": leaks == 0})
        for metric in GATED:
            if metric == target_metric:
                continue
            n_rows, r_rows = (
                subset(rows, model, new_arm, metric),
                subset(rows, model, ref_arm, metric),
            )
            d, clusters, _ = paired_diff_clusters(n_rows, r_rows)
            t = stats.paired_t_test(d, -margins[metric], clusters)
            held = _held(n_rows, r_rows, limit)
            checks.append(
                {
                    "check": f"non_inferior:{metric}",
                    "margin_points": margins[metric] * 100,
                    "p": t.p,
                    "mean": t.mean,
                    "n": t.n,
                    "passed": False
                    if not (n_rows and r_rows)
                    else None
                    if held
                    else t.p < guard_alpha,
                    "alpha": guard_alpha,
                    "withheld": held,
                    "manski": manski(n_rows, r_rows),
                }
            )
        per_model.append({"model": model, "checks": checks, "passed": _all_of(checks)})
    return {
        "new": new_arm,
        "reference": ref_arm,
        "target_metric": target_metric,
        "per_model": per_model,
        "kept": _all_of(per_model) if per_model else False,
    }


def _held(new_rows: list, ref_rows: list, limit: float) -> bool:
    """Withheld by the 5% rule; an empty subset (nothing ran) fails instead."""
    return bool(new_rows and ref_rows) and (withheld(new_rows, limit) or withheld(ref_rows, limit))


def _all_of(items: list[dict]) -> bool | None:
    """Intersection-union over `passed`: False if any failed outright, else None (no
    decision) if any was withheld by the 5% rule, else True."""
    if any(i["passed"] is False for i in items):
        return False
    if any(i["passed"] is None for i in items):
        return None
    return True


def reference_problems(
    ref_started: str,
    ref_model_ids: set[str],
    new_model_ids: set[str],
    today: dt.datetime,
    max_age_days: int = 30,
) -> list[str]:
    """D12: re-run the reference row if it is too old or its model changed."""
    problems = []
    started = dt.datetime.fromisoformat(ref_started)
    if (today - started).days > max_age_days:
        problems.append(
            f"the reference row's runs are {(today - started).days} days old "
            f"(over {max_age_days}); re-run it first"
        )
    if ref_model_ids != new_model_ids:
        problems.append(
            f"model IDs differ: reference {sorted(ref_model_ids)}, "
            f"new {sorted(new_model_ids)}; re-run the reference row first"
        )
    return problems
