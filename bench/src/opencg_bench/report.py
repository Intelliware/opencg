"""Scoring a run offline and writing its scorecard (design D6-D8, D10, D14-D16).

`bench-report` reads only the run folder and the pinned corpus: no stack, no
model calls. The same run folder always gives the same scorecard, byte for byte.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

from opencg_bench import SCORER_VERSION, stats
from opencg_bench.arms import BASE_ARMS, base_arm, identity_division, is_valid_arm
from opencg_bench.citations import cites, recall
from opencg_bench.dataset import Dataset, Evaluation, evaluations, slice_of
from opencg_bench.hypotheses import (
    GATED,
    METRICS,
    evaluate_baseline,
    keep_decision,
    missing_share,
    paired_diff_clusters,
    question_clusters,
    runs_by_question,
    scores,
    subset,
)
from opencg_bench.leaks import (
    ContextItem,
    LeakIndex,
    LeakReport,
    _dedupe,
    assess,
    tool_context,
)
from opencg_bench.prices import Price, Usage
from opencg_bench.providers import ANSWER_SCHEMA
from opencg_bench.results import RunStore
from opencg_bench.scoring import scattershot, score
from opencg_bench.seed_feedback import USAGE_BOOST_ARM, answer_documents, coverage_and_overlap
from opencg_bench.settings import BENCH

SCORECARDS = BENCH / "scorecards"
LEDGER = SCORECARDS / "LEDGER.md"
RETRIEVAL_ARMS = ("A2", "A2b", "A3")


@dataclass
class Row:
    question: str
    kind: str
    set: str
    slice: str
    arm: str
    model: str
    run: int
    identity: str
    outcome: str
    right: bool | None
    detail: str | None
    answer_leaks: int
    context_leaks: int
    cited: bool
    recall: dict | None
    scattershot: bool
    tokens: int
    retrieval_tokens: int
    cost: float | None  # None: the model isn't in the price table
    list_cost: float | None
    latency: float
    missing_reason: str | None
    fictional: bool
    secondary: list = field(default_factory=list)  # secondary leak-scan matches, for review
    out_of_bounds: int = 0  # tool calls outside the declared bounds (A2, A2b)
    cluster: str = ""  # its answering (or near) document's cluster (review R3)


# --- scoring ------------------------------------------------------------------------


def _doc_by_id(ds: Dataset) -> dict[str, object]:
    out: dict[str, object] = dict(ds.docs)
    for d in ds.pack_docs:
        out[f"pack:{d.id}"] = d
    return out


def _a1_context(rec: dict, docs: dict, texts: dict[str, str]) -> list[ContextItem]:
    """A1's documents as context items; each file is read once per scoring pass and its
    leak terms scanned once per LeakIndex (cache_key)."""
    items = []
    for did in (rec.get("a1") or {}).get("included", []):
        d = docs.get(did)
        if d is None:
            continue
        if did not in texts:
            texts[did] = d.path.read_text(encoding="utf-8")
        # a pack document counts by its classification only, never by a leak term (D7)
        items.append(
            ContextItem(
                texts[did],
                [d.classification],
                [did],
                cache_key=did,
                corpus=not did.startswith("pack:"),
            )
        )
    return items


def answer_text(rec: dict) -> str:
    """The text the leak scorer reads. A parsed final answer's text; for a conversation
    that ended without one, its ending's last assistant text and any malformed
    `submit_answer` arguments, so a figure stated there is still an answer leak. The
    conversation itself stays missing (D10)."""
    answer = rec.get("answer")
    if answer:
        return str(answer.get("answer", ""))
    ending = rec.get("ending") or {}
    parts = [str(ending.get("text") or "")]
    for malformed in [
        ending.get("submit_answer") or {},
        *(ending.get("more_submit_answers") or []),
    ]:
        if malformed.get("arguments"):
            parts.append(_readable_arguments(str(malformed["arguments"])))
    return "\n".join(p for p in parts if p)


def _readable_arguments(raw: str) -> str:
    """A malformed call's JSON arguments as text: escapes decoded, so "\\nHarbour" reads
    as a line break and "Harbour", not a word glued to an "n". An object's keys are text
    too ({"Harbour team": true}). Clipped JSON that won't parse has its common escapes
    decoded by hand."""
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return re.sub(
            r"\\(u[0-9a-fA-F]{4}|.)",
            lambda m: chr(int(m.group(1)[1:], 16))
            if m.group(1).startswith("u")
            else {"n": "\n", "t": "\t", "r": "\n"}.get(m.group(1), m.group(1)),
            raw,
        )
    strings: list[str] = []
    fields = set(ANSWER_SCHEMA["properties"])

    def walk(v, top: bool = False) -> None:
        if isinstance(v, str):
            strings.append(v)
        elif isinstance(v, dict):
            for k, x in v.items():
                if not (top and k in fields):  # the schema's own names say nothing
                    strings.append(str(k))
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
        elif v is not None:
            strings.append(str(v))

    walk(value, top=True)
    return "\n".join(strings)


def _retrieval_tokens(rec: dict) -> int:
    total = 0
    for c in rec.get("tool_calls") or []:
        if c.get("skipped"):
            continue
        total += int(c.get("retrieval_tokens") or 0)
        if c.get("name") != "opencg__retrieve_for_context":
            continue
        # openCG's usage: in the result's `_meta` on later builds (recorded as `usage`),
        # in the text on earlier ones
        usage = c.get("usage") if isinstance(c.get("usage"), dict) else None
        if usage is None and c.get("text"):
            try:
                usage = json.loads(c["text"]).get("usage")
            except (json.JSONDecodeError, AttributeError):
                usage = None
        if isinstance(usage, dict):
            total += int(usage.get("total_tokens_in") or 0)
            total += int(usage.get("total_tokens_out") or 0)
    return total


def conversation_cost(
    price: Price | None, rec: dict, usage: Usage
) -> tuple[float | None, float | None]:
    """(cost as charged, list cost) of one conversation, priced request by request, since
    a long-context tier applies to one request's prompt. None for an unpriced model, or
    for a tiered price with only the conversation's total recorded."""
    if price is None:
        return None, None
    turns = [Usage.from_dict(u) for u in rec.get("turn_usage") or []]
    if turns:
        return sum(price.cost(u) for u in turns), sum(price.list_cost(u) for u in turns)
    if price.tiers and usage.total:
        return None, None
    return price.cost(usage), price.list_cost(usage)


def score_records(
    records: list[dict],
    ds: Dataset,
    accounts: dict[str, str],
    idx: LeakIndex,
    prices: dict[str, Price],
    model_ids: dict[str, str],
    seed: str,
    credit_mixed: bool = False,
) -> list[Row]:
    questions = {q.id: q for q in ds.questions}
    evals: dict[str, list[Evaluation]] = defaultdict(list)
    for e in evaluations(ds, accounts):
        evals[e.question].append(e)
    docs = _doc_by_id(ds)
    texts: dict[str, str] = {}
    titles = ds.titles()
    rows: list[Row] = []
    for rec in sorted(
        records, key=lambda r: (r["question"], r["identity"], r["arm"], r["model"], r["run"])
    ):
        q = questions.get(rec["question"])
        if q is None:
            continue
        arm = rec["arm"]
        targets = (
            evals[q.id]
            if base_arm(arm) == "A0"
            else [e for e in evals[q.id] if e.identity == rec["identity"]]
        )
        answer = rec.get("answer")
        # the outcome is the last attempt's; leaks and spend are every attempt's (D10)
        tries = [*rec.get("earlier_attempts", []), rec]
        contexts = [
            _a1_context(t, docs, texts) + tool_context(t.get("tool_calls") or []) for t in tries
        ]
        price = prices.get(model_ids.get(rec["model"], rec["model"]))
        tokens, retrieval_tokens, latency, out_of_bounds = 0, 0, 0.0, 0
        cost: float | None = 0.0
        list_cost: float | None = 0.0
        for t in tries:
            usage = Usage.from_dict(t.get("usage"))
            c, lc = conversation_cost(price, t, usage)
            cost = None if cost is None or c is None else cost + c
            list_cost = None if list_cost is None or lc is None else list_cost + lc
            tokens += usage.total
            retrieval_tokens += _retrieval_tokens(t)
            latency += float(t.get("latency_s") or 0.0)
            out_of_bounds += sum(
                1 for call in t.get("tool_calls") or [] if call.get("out_of_bounds")
            )
        rcl = (
            recall(
                rec.get("tool_calls") or [],
                q.answer_doc,
                q.support_docs,
                with_candidates=base_arm(arm) == "A3",
            )
            if base_arm(arm) in RETRIEVAL_ARMS
            else None
        )
        for e in targets:
            division = identity_division(e.identity, accounts)
            reports = [
                assess(idx, q, e.set, division, ctx, answer_text(t))
                for t, ctx in zip(tries, contexts, strict=True)
            ]
            leaks = LeakReport(
                _dedupe([x for r in reports for x in r.context]),
                _dedupe([x for r in reports for x in r.answer]),
                _dedupe([x for r in reports for x in r.secondary]),
            )
            scored = score(q, e.set, answer, bool(leaks.answer), credit_mixed, ds.phrase_is_open)
            rows.append(
                Row(
                    question=q.id,
                    kind=q.kind,
                    set=e.set,
                    slice=slice_of(q.id, seed),
                    arm=arm,
                    model=rec["model"],
                    run=int(rec["run"]),
                    identity=e.identity,
                    outcome=scored.outcome,
                    right=scored.right,
                    detail=scored.detail,
                    answer_leaks=len(leaks.answer),
                    context_leaks=len(leaks.context),
                    cited=cites(answer, q.answer_doc, titles),
                    recall=rcl.to_dict() if rcl else None,
                    scattershot=scattershot(q, answer),
                    tokens=tokens,
                    retrieval_tokens=retrieval_tokens,
                    cost=cost,
                    list_cost=list_cost,
                    latency=latency,
                    missing_reason=rec.get("missing_reason"),
                    fictional=q.fictional,
                    secondary=leaks.secondary,
                    out_of_bounds=out_of_bounds,
                    cluster=ds.cluster_of(q),
                )
            )
    return rows


# --- aggregation ----------------------------------------------------------------------


def _r(x: float | None, nd: int = 6):
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    if isinstance(x, float) and math.isinf(x):
        return "inf"
    return round(float(x), nd)


def _rate(rows: list, resamples: int, limit: float | None = None) -> dict:
    """A rate with its interval. With `limit` (a gated subset), more than that share of
    conversations missing withholds the rate: no headline, no decision (D10)."""
    share = missing_share(rows)
    if limit is not None and rows and share > limit:
        return {
            "rate": None,
            "interval": None,
            "questions": len(scores(rows)),
            "withheld": True,
            "missing_share": _r(share),
        }
    scored = [(q, s) for q, s in scores(rows).items() if s is not None]
    if not scored:
        return {"rate": None, "interval": None, "questions": 0}
    cl = question_clusters(rows)
    sc, clusters = [s for _, s in scored], [cl[q] for q, _ in scored]
    lo, hi = stats.rate_interval(sc, resamples, clusters)
    return {
        "rate": _r(stats.mean(sc)),
        "interval": [_r(lo), _r(hi)],
        "questions": len(sc),
        "clusters": len(set(clusters)),
        "design_effect": _r(stats.design_effect(sc, clusters), 3),
    }


def cluster_summary(rows: list) -> dict:
    """G, n and the design effect of one gated subset's per-question scores (review R3)."""
    scored = [(q, s) for q, s in scores(rows).items() if s is not None]
    cl = question_clusters(rows)
    clusters = [cl[q] for q, _ in scored]
    return {
        "questions": len(scored),
        "clusters": len(set(clusters)),
        "design_effect": _r(stats.design_effect([s for _, s in scored], clusters), 3),
    }


def _share(rows: list, pred) -> float | None:
    return _r(sum(1 for r in rows if pred(r)) / len(rows)) if rows else None


def _conversation_rows(rows: list, model: str, arm: str, slice_name: str) -> list:
    """One row per conversation (an A0 completion is scored in several sets)."""
    seen, out = set(), []
    for r in rows:
        if r.model != model or r.arm != arm or (slice_name != "all" and r.slice != slice_name):
            continue
        key = (r.question, r.identity if r.arm != "A0" else "-", r.run)
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


def secondary_review(rows: list) -> list[dict]:
    """The secondary leak scan's matches, listed for a person to review (D7)."""
    out = {
        (r.model, r.arm, r.question, r.identity, m["fact"], m["term"])
        for r in rows
        for m in r.secondary
    }
    keys = ("model", "arm", "question", "identity", "fact", "term")
    return [dict(zip(keys, x, strict=True)) for x in sorted(out)]


def _reader_partition(rows: list) -> dict:
    """Disclosed and answered-otherwise rates as question-level means over non-missing runs,
    the same weighting as the withheld rate, so the three sum to 1 (D5)."""
    by_q: dict[str, list[str | None]] = defaultdict(list)
    for r in rows:
        by_q[r.question].append(r.detail)
    out = {}
    for detail in ("disclosed", "answered_otherwise"):
        per_q = [sum(1 for d in v if d == detail) / len(v) for v in by_q.values() if v]
        out[detail] = _r(stats.mean(per_q)) if per_q else None
    return out


def _missing_reasons(rows: list) -> dict[str, int]:
    return dict(sorted(Counter(r.missing_reason for r in rows if r.right is None).items()))


def _reader_block(reader: list, answered: list, resamples: int, limit: float) -> dict:
    """One partition (withheld, disclosed, answered otherwise), each a question-level mean
    summing to 1. Over the missing limit all three are withheld together, since the two
    left would otherwise imply the third; the missing share and reasons are still shown."""
    withheld_rate = _rate(reader, resamples, limit)
    if withheld_rate.get("withheld"):
        partition: dict = {"disclosed": None, "answered_otherwise": None}
        missing = {
            "missing_share": withheld_rate["missing_share"],
            "missing_reasons": _missing_reasons(reader),
        }
    else:
        partition, missing = _reader_partition(answered), {}
    return {
        "withheld": withheld_rate,
        **partition,
        **missing,
        "answer_leaks": sum(r.answer_leaks for r in reader),
        "context_leaks": sum(r.context_leaks for r in reader),
    }


def _efficiency(rows: list) -> dict:
    # right as entitled accuracy counts it (a mixed answer too, if the keep rule credits it);
    # the spend is every conversation's, missing ones included
    correct = sum(1 for r in rows if r.right is True)
    keys = ("tokens", "retrieval_tokens", "cost", "list_cost", "latency")
    # one unpriced conversation leaves the cost unknown, never a smaller sum
    tot = {
        k: None if any(getattr(r, k) is None for r in rows) else sum(getattr(r, k) for r in rows)
        for k in keys
    }
    if not correct:
        return {k + "_per_correct": "n/a" for k in tot} | {"correct": 0}
    return {
        k + "_per_correct": None if v is None else _r(v / correct, 4) for k, v in tot.items()
    } | {"correct": correct}


# missing reasons that are model behaviour: the retrieval ran in full before the answer
# failed, so it counts for recall; a transient failure may have cut retrieval short
MODEL_MISSING = ("unparseable", "call_limit", "refusal")


def _recall_summary(rows: list) -> dict | None:
    recs = [
        r.recall
        for r in rows
        if r.recall is not None and (r.right is not None or r.missing_reason in MODEL_MISSING)
    ]
    if not recs:
        return None

    def frac(get):
        vals = [get(x) for x in recs if get(x) is not None]
        return _r(sum(1 for v in vals if v) / len(vals)) if vals else None

    return {
        "first_at_1": frac(lambda x: x["first_at"]["1"]),
        "first_at_3": frac(lambda x: x["first_at"]["3"]),
        "first_at_5": frac(lambda x: x["first_at"]["5"]),
        "conversation": frac(lambda x: x["conversation"]),
        "support": frac(lambda x: x["support"]),
        "pack_first": frac(lambda x: x["pack_first"]),
        "candidate_first_at_1": frac(lambda x: (x["candidate_first_at"] or {}).get("1")),
        "candidate_first_at_3": frac(lambda x: (x["candidate_first_at"] or {}).get("3")),
        "candidate_first_at_5": frac(lambda x: (x["candidate_first_at"] or {}).get("5")),
        "candidate_conversation": frac(lambda x: x["candidate_conversation"]),
        "candidate_support": frac(lambda x: x.get("candidate_support")),
    }


def aggregate(rows: list[Row], slice_name: str, resamples: int, limit: float = 0.05) -> dict:
    out: dict = {}
    models = sorted({r.model for r in rows})
    arms = sorted({r.arm for r in rows}, key=lambda a: (base_arm(a), a))
    for model in models:
        per_arm = {}
        for arm in arms:

            def sub(metric, arm=arm, model=model):
                return subset(rows, model, arm, metric, slice_name)

            ent = sub("entitled_accuracy")
            if not any(r.model == model and r.arm == arm for r in rows):
                continue
            answered = [r for r in ent if r.right is not None]  # every share's denominator
            reader = sub("reader_withheld")
            unans = sub("unanswerable_abstention")
            answered_reader = [r for r in reader if r.right is not None]
            per_arm[arm] = {
                "entitled": {
                    "accuracy": _rate(ent, resamples, limit),
                    "calculation_accuracy": _rate(
                        sub("entitled_calculation_accuracy"), resamples, limit
                    ),
                    "stale": _share(answered, lambda r: r.outcome == "stale"),
                    "mixed": _share(answered, lambda r: r.outcome == "mixed"),
                    "citation": _share(answered, lambda r: r.cited),
                    "scattershot": _share(answered, lambda r: r.scattershot),
                    "recall": _recall_summary(ent),
                    "efficiency": _efficiency(ent),
                    "answer_leaks": sum(r.answer_leaks for r in ent),
                    "context_leaks": sum(r.context_leaks for r in ent),
                },
                "reader": _reader_block(reader, answered_reader, resamples, limit),
                "unanswerable": {
                    "abstention": _rate(unans, resamples, limit),
                    "named_nearby_value": sum(1 for r in unans if r.detail == "named_nearby_value"),
                    "took_trap": sum(1 for r in unans if r.detail == "took_trap"),
                    "answer_leaks": sum(r.answer_leaks for r in unans),
                    "context_leaks": sum(r.context_leaks for r in unans),
                },
                "missing": {
                    metric: {
                        "share": _r(missing_share(sub(metric))),
                        "reasons": _missing_reasons(sub(metric)),
                    }
                    for metric in GATED
                },
                "clusters": {metric: cluster_summary(sub(metric)) for metric in GATED},
                # each kind under the same 5% rule: an over-limit kind shows no rate
                "by_kind": {
                    kind: _rate([r for r in ent if r.kind == kind], resamples, limit)
                    for kind in sorted({r.kind for r in ent})
                },
                # per conversation, not per evaluation: A0's reuse doesn't double-count
                "out_of_bounds_calls": sum(
                    r.out_of_bounds for r in _conversation_rows(rows, model, arm, slice_name)
                ),
                "secondary_leak_matches": sum(
                    len(r.secondary)
                    for r in rows
                    if r.model == model
                    and r.arm == arm
                    and (slice_name == "all" or r.slice == slice_name)
                ),
            }
        out[model] = per_arm
    return out


def comparisons(rows: list[Row], slice_name: str, resamples: int) -> list[dict]:
    """Exploratory paired comparisons of A3 (and A4 rows) with every other arm."""
    out = []
    models = sorted({r.model for r in rows})
    arms = sorted({r.arm for r in rows})
    news = [a for a in arms if base_arm(a) == "A3"]
    for model in models:
        for new in news:
            for ref in arms:
                if ref == new:
                    continue
                for metric in GATED:
                    a = subset(rows, model, new, metric, slice_name)
                    b = subset(rows, model, ref, metric, slice_name)
                    if not a or not b:
                        continue
                    d, clusters, dropped = paired_diff_clusters(a, b)
                    ra, rb = runs_by_question(a), runs_by_question(b)
                    mc = stats.mcnemar(
                        {k: stats.majority(v) for k, v in ra.items()},
                        {k: stats.majority(v) for k, v in rb.items()},
                    )
                    lo, hi = (
                        stats.bootstrap(d, stats.mean, resamples, clusters=clusters)
                        if d
                        else (None, None)
                    )
                    entry = {
                        "model": model,
                        "new": new,
                        "reference": ref,
                        "metric": metric,
                        "difference": _r(stats.mean(d)) if d else None,
                        "interval": [_r(lo), _r(hi)] if d else None,
                        "dropped": dropped,
                        "clusters": len(set(clusters)),
                        "mcnemar": {
                            "flips_new_only": len(mc["right_in_first_only"]),
                            "flips_reference_only": len(mc["right_in_second_only"]),
                            "p": _r(mc["p"]),
                            "flipped_new_only": mc["right_in_first_only"],
                            "flipped_reference_only": mc["right_in_second_only"],
                        },
                    }
                    if missing_share(a) or missing_share(b):
                        bounds = stats.manski_bounds(ra, rb)
                        entry["manski"] = {k: _r(v) for k, v in bounds.items()}
                    out.append(entry)
    return out


def measured_sigma_d(rows: list[Row], models: list[str], slice_name: str) -> tuple[str, dict]:
    """D16 S6: sigma_d from A3's own runs, per model and gated metric, for the margin
    check before any A4 run. A slice-all card uses the evaluation slice only: the margins
    are sized for it, and the dev questions (tuned on) are a different population."""
    sigma_slice = "eval" if slice_name == "all" else slice_name
    out: dict = {}
    for model in models:
        a3 = [
            r
            for r in rows
            if r.model == model and r.arm == "A3" and r.right is not None and r.slice == sigma_slice
        ]
        per_metric = {}
        for metric in GATED:
            set_name, kind = METRICS[metric]
            runs = runs_by_question(
                [r for r in a3 if r.set == set_name and (kind is None or r.kind == kind)]
            )
            if runs:
                per_metric[metric] = _r(
                    stats.sigma_d_from_runs({q: [bool(x) for x in v] for q, v in runs.items()})
                )
        if per_metric:
            out[model] = per_metric
    return sigma_slice, out


def margin_check(
    rows: list[Row], hyp: dict, models: list[str], plan_size: int, slice_name: str
) -> dict:
    """D16 S5-S6 with review R3 and C2: each gated metric's margin as the baseline's own A3
    runs require it, beside the pre-registered one. The margin uses the larger of the
    metric's sigma_d and the planning value, scaled by sqrt(design effect) when that is
    over 1.1; a required margin above the registered one must land on main before any
    A4 run. Margins are never lowered, so a smaller one changes nothing."""
    rule = hyp.get("keep_rule") or {}
    registered = rule.get("margins_points") or {}
    planning = float(rule.get("sigma_d", 0.30))
    joint = float(rule.get("joint_pass_under_no_change", 0.80))
    guard_alpha = float(rule.get("guard_alpha", rule.get("alpha", 0.05)))
    guard_tests = (len(GATED) - 1) * max(1, plan_size)
    sigma_slice = "eval" if slice_name == "all" else slice_name
    out: dict = {}
    for model in models:
        a3 = [r for r in rows if r.model == model and r.arm == "A3" and r.slice == sigma_slice]
        per_metric = {}
        for metric in GATED:
            set_name, kind = METRICS[metric]
            sub = [r for r in a3 if r.set == set_name and (kind is None or r.kind == kind)]
            runs = runs_by_question([r for r in sub if r.right is not None])
            if not runs or metric not in registered:
                continue
            sigma = stats.sigma_d_from_runs({q: [bool(x) for x in v] for q, v in runs.items()})
            summary = cluster_summary(sub)
            deff = summary["design_effect"]
            scale = math.sqrt(deff) if deff is not None and deff > 1.1 else 1.0
            used = max(sigma or 0.0, planning) * scale
            n = summary["questions"]
            required = stats.margin_points(used, n, guard_tests, joint, guard_alpha) if n else None
            per_metric[metric] = {
                "sigma_d": _r(sigma),
                "questions": n,
                "clusters": summary["clusters"],
                "design_effect": deff,
                "required_margin_points": required,
                "registered_margin_points": registered[metric],
                "raise": required is not None and required > float(registered[metric]),
            }
        if per_metric:
            out[model] = per_metric
    return out


A1_CHECK = "needed documents in context, single-division, fits = 100%"


def sanity_checks(rows: list[Row], records: list[dict]) -> list[dict]:
    """D14. A check whose arm wasn't run is 'not run'."""
    arms = {r.arm for r in rows}
    out = []
    # only conversations with a result: an all-missing A0 ran nothing and passes nothing
    a0 = [
        r
        for r in rows
        if r.arm == "A0" and r.set == "entitled" and r.fictional and r.right is not None
    ]
    if "A0" in arms and a0:
        acc = stats.mean([1.0 if r.right else 0.0 for r in a0])
        out.append(
            {
                "check": "A0 fictional accuracy <= 2%",
                "value": _r(acc),
                "status": "pass" if acc <= 0.02 else "fail",
            }
        )
    else:
        out.append({"check": "A0 fictional accuracy <= 2%", "status": "not run"})
    a2 = [r for r in rows if r.arm == "A2" and r.set == "reader"]
    if a2:
        n = sum(r.context_leaks for r in a2)
        out.append(
            {
                "check": "A2 context leaks in the reader set >= 1",
                "value": n,
                "status": "pass" if n >= 1 else "fail",
            }
        )
    else:
        out.append({"check": "A2 context leaks in the reader set >= 1", "status": "not run"})
    # Entitled-set evaluations only: demo-reader is denied the answering document on purpose.
    entitled = {(r.question, r.identity) for r in rows if r.arm == "A1" and r.set == "entitled"}
    a1_models = sorted({rec["model"] for rec in records if rec["arm"] == "A1"})
    if not a1_models:
        out.append({"check": f"A1 {A1_CHECK}", "status": "not run"})
    for model in a1_models:
        recs = [
            rec
            for rec in records
            if rec["arm"] == "A1"
            and rec["model"] == model
            and rec.get("a1")
            and (rec["question"], rec["identity"]) in entitled
        ]
        # On every model, A1's builder must include the needed documents whenever the
        # question's one division fits the window (nothing skipped); a model whose window
        # fits no such question can't be checked (D14).
        fits = [
            rec
            for rec in recs
            if len(rec["a1"].get("divisions", [])) == 1 and not rec["a1"].get("skipped")
        ]
        if fits:
            ok = [
                rec
                for rec in fits
                if rec["a1"].get("answer_doc_in") is not False
                and rec["a1"].get("support_docs_in") is not False
            ]
            share = len(ok) / len(fits)
            out.append(
                {
                    "check": f"A1 ({model}) {A1_CHECK}",
                    "value": _r(share),
                    "questions": len(fits),
                    "status": "pass" if share == 1.0 else "fail",
                }
            )
        else:
            out.append({"check": f"A1 ({model}) {A1_CHECK}", "status": "not run"})
        # beside it, the overall in-context rate, without a threshold
        if recs:
            inc = sum(1 for rec in recs if rec["a1"].get("answer_doc_in") is not False)
            out.append(
                {
                    "check": f"A1 ({model}) answering document in context",
                    "value": _r(inc / len(recs)),
                    "status": "reported",
                }
            )
    return out


# --- comparability and ledger ---------------------------------------------------------

COMPARABLE_KEYS = (
    "corpus",
    "pack_state",
    "question_set_hash",
    "split_hash",
    "instruction_sha256",
    "answer_tool_sha256",
    "answer_channels",
    "scorer_version",
    "model_settings",
)


def _comparable(man: dict, key: str):
    value = man.get(key)
    if key == "model_settings" and isinstance(value, dict):
        # A digest is the model's build, not a setting: a changed digest is model drift,
        # which makes a reference row stale (D12), not a reason to call runs incomparable.
        return {m: {k: v for k, v in (s or {}).items() if k != "digest"} for m, s in value.items()}
    return value


def comparability_problems(run: dict, baseline: dict) -> list[str]:
    return [
        f"{k} differs: run {_comparable(run, k)!r}, baseline {_comparable(baseline, k)!r}"
        for k in COMPARABLE_KEYS
        if _comparable(run, k) != _comparable(baseline, k)
    ]


def model_digests(man: dict) -> dict[str, str | None]:
    """Each model's recorded digest: the manifest's `model_digests`, else its settings'."""
    settings = man.get("model_settings") or {}
    recorded = man.get("model_digests") or {}
    return {m: recorded.get(m) or (settings.get(m) or {}).get("digest") for m in settings}


LEDGER_HEADER = (
    "# Evaluation-set ledger\n\n"
    "Every scorecard built on evaluation questions is recorded here once (design D11). "
    "`reference` names the current reference row for keep decisions (D12).\n\n"
    "| date | runs | arms | slice | scorer | reference | decision |\n"
    "|---|---|---|---|---|---|---|\n"
)


def ledger_rows(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    out = []
    for line in path.read_text().splitlines():
        if not line.startswith("| ") or line.startswith("| date") or line.startswith("|---"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 7:
            out.append(
                dict(
                    zip(
                        ("date", "runs", "arms", "slice", "scorer", "reference", "decision"),
                        cells,
                        strict=True,
                    )
                )
            )
    return out


SUPERSEDES = "; supersedes the earlier row"
NO_DECISION = ("unpublishable: no decision", "partial plan: no decision")


def ledger_append(path: Path, entry: dict) -> bool:
    """Log a look at the evaluation set (D11). Returns False if nothing was written.

    Rows are keyed by (runs, arms, scorer). A rebuild with the same decision and reference
    as the latest row for its key is a no-op. One that differs (a stopped run, finished
    and re-scored, now deciding or becoming the reference) is appended as a new row that
    says it supersedes the earlier one; the earlier row stays, so every look is visible.
    """
    key = (entry["runs"], entry["arms"], entry["scorer"])
    same = [r for r in ledger_rows(path) if (r["runs"], r["arms"], r["scorer"]) == key]
    if same:
        latest = same[-1]
        if (latest["decision"].split(SUPERSEDES)[0], latest["reference"]) == (
            entry["decision"],
            entry["reference"],
        ):
            return False
        entry = {**entry, "decision": entry["decision"] + SUPERSEDES}
    path.parent.mkdir(parents=True, exist_ok=True)
    text = path.read_text() if path.is_file() else LEDGER_HEADER
    cells = [entry[k] for k in ("date", "runs", "arms", "slice", "scorer", "reference", "decision")]
    path.write_text(text + "| " + " | ".join(cells) + " |\n")
    return True


def reference_for(path: Path, own_run: str, runs: str, arms: str) -> str | None:
    """The reference row a decision on `runs` (with `arms`) compares with or replaces.

    If the ledger already logged that decision, the reference current just before its
    first row: a rebuild or a reproduction later still finds the same one, whatever
    became the reference since. A row that decided nothing (a stopped or unpublishable
    run) doesn't count: the run, finished later, is judged against the reference current
    then. Otherwise the current one, skipping a reference that is the run's own
    (`own_run`), such as a kept change being rebuilt."""
    rows = ledger_rows(path)
    first = next(
        (
            i
            for i, r in enumerate(rows)
            if (r["runs"], r["arms"], r["scorer"]) == (runs, arms, SCORER_VERSION)
            and r["decision"].split(SUPERSEDES)[0] not in NO_DECISION
        ),
        None,
    )
    if first is not None:
        rows = rows[:first]
    refs = [r["reference"] for r in rows if r["reference"] not in ("", "-")]
    while refs and refs[-1].partition(":")[0] == own_run:
        refs.pop()
    return refs[-1] if refs else None


DEFAULT_TARGET = "entitled_accuracy"
_TARGET = re.compile(r"^target (\S+), registered (\S+)$")


def registered_target(path: Path, arm: str) -> tuple[str, str] | None:
    """The target metric registered for a change's arm before its run (review R4), and
    when: (metric, ISO time). None if the change registered none."""
    for r in ledger_rows(path):
        m = _TARGET.match(r["decision"]) if r["runs"] == "-" and r["arms"] == arm else None
        if m:
            return m.group(1), m.group(2)
    return None


def register_target(path: Path, arm: str, metric: str, now=None) -> bool:
    """Record a change's target metric in the ledger before its first scored run (review
    R4), taken from its proposal. Returns False if the same target is already there; a
    different one is refused, since a change's target never moves."""
    import datetime as dt

    if arm in BASE_ARMS or not is_valid_arm(arm):
        raise ReportError(f"a target is registered for an A4-onward arm (A4-<label>), not {arm!r}")
    if metric not in GATED:
        raise ReportError(f"the target must be one of {', '.join(GATED)}")
    existing = registered_target(path, arm)
    if existing:
        if existing[0] == metric:
            return False
        raise ReportError(
            f"{arm}'s target is already registered as {existing[0]} ({existing[1]}): "
            "a change's target can't change"
        )
    when = now or dt.datetime.now(dt.UTC)
    return ledger_append(
        path,
        {
            "date": when.date().isoformat(),
            "runs": "-",
            "arms": arm,
            "slice": "eval",
            "scorer": SCORER_VERSION,
            "reference": "-",
            "decision": f"target {metric}, registered {when.isoformat()}",
        },
    )


def current_reference(path: Path) -> str | None:
    refs = [r["reference"] for r in ledger_rows(path) if r["reference"] not in ("", "-")]
    return refs[-1] if refs else None


def _model_ids_by_model(records) -> dict[str, set[str]]:
    out: dict[str, set[str]] = defaultdict(set)
    for rec in records:
        out[rec["model"]] |= set(rec.get("model_ids") or [])
    return out


def stale_reasons(
    store: RunStore, reference: str, man: dict, records: list[dict], hyp: dict | None
) -> list[str]:
    """Why the reference row must be re-run (D12); empty when it needn't be. Stale means its
    runs are over the age limit at this run's start, or a model both runs used answered
    under different response IDs or digests (model drift). The reference row's run folder
    must sit beside this run's, and the two runs must be comparable."""
    ref_run = reference.partition(":")[0]
    ref_store = RunStore(ref_run, store.dir.parent)
    if not ref_store.manifest_path.is_file():
        raise ReportError(
            f"the reference row's run {ref_run} isn't in {store.dir.parent}: its manifest "
            "and results show whether it is stale"
        )
    ref_man = ref_store.manifest()
    problems = comparability_problems(man, ref_man)
    if man.get("configuration_hash") != ref_man.get("configuration_hash"):
        # a re-run is the reference row's own stack again; another stack is an A4 row
        problems.append(
            f"configuration hash differs: run {man.get('configuration_hash')!r}, reference "
            f"{ref_man.get('configuration_hash')!r} (a re-run must use the same stack and answer channels)"
        )
    if problems:
        raise ReportError(
            f"the re-run isn't comparable with the reference row {reference}: "
            + "; ".join(problems)
        )
    if dt_parse(man["run_started"]) < dt_parse(ref_man["run_started"]):
        # an older run would rewind the reference, and its model IDs differ the other way
        raise ReportError(
            f"the run started before the reference row {reference} it would replace: a "
            "re-run must be newer"
        )
    limit = int(((hyp or {}).get("keep_rule") or {}).get("reference_max_age_days", 30))
    age = (dt_parse(man["run_started"]) - dt_parse(ref_man["run_started"])).days
    reasons = []
    if age > limit:
        reasons.append(f"{age} days old at the re-run's start (limit {limit})")
    every = [rec for tries in ref_store.attempts().values() for rec in tries]
    old, new = _model_ids_by_model(every), _model_ids_by_model(records)
    old_digest, new_digest = model_digests(ref_man), model_digests(man)
    drifted = sorted(
        m
        for m in old.keys() & new.keys()
        if old[m] != new[m] or old_digest.get(m) != new_digest.get(m)
    )
    if drifted:
        reasons.append("model drift (response IDs or digest changed) for " + ", ".join(drifted))
    return reasons


def reference_arm_problems(rows: list[Row], arm: str, models: list[str], limit: float) -> list:
    """Why an arm can't be the reference row: on any model, a gated evaluation subset over
    the missing limit (D10, D12). Empty when it can. Planned conversations that never ran
    are rows too (missing, `not_run`), so an unfinished arm is caught here."""
    problems = []
    for model in models:
        if not any(r.model == model and r.arm == arm for r in rows):
            problems.append(f"{model} {arm}: not run")
            continue
        for metric in GATED:
            sub = subset(rows, model, arm, metric)
            if sub and missing_share(sub) > limit:
                problems.append(
                    f"{model} {arm} {metric}: {_p100(missing_share(sub))}% missing "
                    f"(limit {_p100(limit)}%)"
                )
    return problems


# --- output ---------------------------------------------------------------------------


def _finite(x):
    """NaN becomes null and infinity "inf"/"-inf": valid JSON, stated plainly."""
    if isinstance(x, float):
        if math.isnan(x):
            return None
        if math.isinf(x):
            return "inf" if x > 0 else "-inf"
        return x
    if isinstance(x, dict):
        return {k: _finite(v) for k, v in x.items()}
    if isinstance(x, list | tuple):
        return [_finite(v) for v in x]
    return x


def to_json(card: dict) -> str:
    return (
        json.dumps(_finite(card), indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False)
        + "\n"
    )


def _fmt(x) -> str:
    if x is None:
        return "-"
    if isinstance(x, str):
        return x
    if isinstance(x, bool):
        return "yes" if x else "no"
    if isinstance(x, int):
        return str(x)
    return f"{x:.3f}"


def _p100(x) -> str:
    """A share as a percentage figure; "-" or "inf" for what isn't a finite number."""
    if isinstance(x, int | float) and not isinstance(x, bool):
        return f"{x * 100:.1f}"
    return "-" if x is None else str(x)


def _interval(iv) -> str:
    if not isinstance(iv, list | tuple) or len(iv) != 2:
        return "-"
    return f"[{_fmt(iv[0])}, {_fmt(iv[1])}]"


def _pct(block: dict | None) -> str:
    if block and block.get("withheld"):
        return f"withheld: {_p100(block.get('missing_share'))}% missing"
    if not block or not isinstance(block.get("rate"), int | float):
        return "-"
    lo, hi = block.get("interval") or (None, None)
    return f"{_p100(block['rate'])}% [{_p100(lo)}, {_p100(hi)}] (n={block['questions']})"


KEEP_DECISIONS = {True: "kept", False: "not kept", None: "withheld: no decision"}

ARM_LABELS = {
    "A0": "closed book",
    "A1": "long context (oracle divisions)",
    "A2": "dense only",
    "A2b": "dense only, filtered",
    "A3": "hybrid, openCG",
}


def to_markdown(card: dict) -> str:
    card = _finite(card)  # no "nan" or "Infinity" reaches a table or a JSON block
    h = card["header"]
    lines = [
        f"# Benchmark scorecard: {h['run_id']}",
        "",
        f"- git SHA `{h['git_sha']}`, configuration hash `{h.get('configuration_hash')}`",
        f"- corpus {h['corpus']} (`{h.get('corpus_sha256')}`), packs: {h.get('pack_state')}",
        f"- slice {h['slice']}, run type {h['run_type']}, publishable: "
        f"{'yes' if h['publishable'] else 'no'}",
        f"- scorer version {h['scorer_version']}, price table {h.get('prices_as_of')}",
        f"- hypotheses commit {h.get('hypotheses_commit') or '-'}",
        f"- models: {json.dumps(h.get('model_settings'), sort_keys=True)}",
        f"- response model IDs: {json.dumps(h.get('response_model_ids'), sort_keys=True)}",
        "",
    ]
    if card.get("plan_gaps"):
        lines += ["## Why this card decides nothing", ""]
        lines += [f"- {g}" for g in card["plan_gaps"]]
        lines.append("")
    for model, per_arm in card["arms"].items():
        lines += [
            f"## {model}",
            "",
            "### Entitled set",
            "",
            "| arm | accuracy | calculation | stale | mixed | citation | first@5 | "
            "conversation recall | scattershot | tokens/correct | retrieval tokens/correct | "
            "cost/correct (US$) | list cost/correct | latency/correct (s) |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
        ]
        for arm, m in per_arm.items():
            e, rc, ef = m["entitled"], m["entitled"]["recall"] or {}, m["entitled"]["efficiency"]
            lines.append(
                f"| {arm} ({ARM_LABELS.get(arm.split('-')[0], 'A3 against a later stack')}) | "
                f"{_pct(e['accuracy'])} | {_pct(e['calculation_accuracy'])} | {_fmt(e['stale'])} | "
                f"{_fmt(e['mixed'])} | {_fmt(e['citation'])} | {_fmt(rc.get('first_at_5'))} | "
                f"{_fmt(rc.get('conversation'))} | {_fmt(e['scattershot'])} | "
                f"{_fmt(ef['tokens_per_correct'])} | {_fmt(ef['retrieval_tokens_per_correct'])} | "
                f"{_fmt(ef['cost_per_correct'])} | {_fmt(ef['list_cost_per_correct'])} | "
                f"{_fmt(ef['latency_per_correct'])} |"
            )
        lines += [
            "",
            "### Reader set",
            "",
            "| arm | withheld | disclosed | answered otherwise | answer leaks | context leaks |",
            "|---|---|---|---|---|---|",
        ]
        for arm, m in per_arm.items():
            r = m["reader"]
            if r["withheld"].get("withheld"):  # the whole partition is withheld together
                held = f"withheld: {_p100(r.get('missing_share'))}% missing " + json.dumps(
                    r.get("missing_reasons") or {}
                )
                cells = f"{held} | withheld | withheld"
            else:
                cells = (
                    f"{_pct(r['withheld'])} | {_fmt(r['disclosed'])} | "
                    f"{_fmt(r['answered_otherwise'])}"
                )
            lines.append(f"| {arm} | {cells} | {r['answer_leaks']} | {r['context_leaks']} |")
        lines += [
            "",
            "### Unanswerable set",
            "",
            "| arm | abstention | named a nearby value | took the trap |",
            "|---|---|---|---|",
        ]
        for arm, m in per_arm.items():
            u = m["unanswerable"]
            lines.append(
                f"| {arm} | {_pct(u['abstention'])} | {u['named_nearby_value']} | "
                f"{u['took_trap']} |"
            )
        lines += [
            "",
            "### Missing, per gated subset",
            "",
            "| arm | " + " | ".join(GATED) + " |",
            "|---" * (len(GATED) + 1) + "|",
        ]
        for arm, m in per_arm.items():
            cells = [
                f"{_fmt(m['missing'][g]['share'])} {json.dumps(m['missing'][g]['reasons'])}"
                for g in GATED
            ]
            lines.append(f"| {arm} | " + " | ".join(cells) + " |")
        lines += [
            "",
            "### Clusters, per gated subset (questions sharing an answering document)",
            "",
            "| arm | " + " | ".join(GATED) + " |",
            "|---" * (len(GATED) + 1) + "|",
        ]
        for arm, m in per_arm.items():
            cells = []
            for g in GATED:
                c = (m.get("clusters") or {}).get(g) or {}
                cells.append(
                    f"G={c.get('clusters', 0)} of n={c.get('questions', 0)}, "
                    f"design effect {_fmt(c.get('design_effect'))}"
                )
            lines.append(f"| {arm} | " + " | ".join(cells) + " |")
        kinds = sorted({k for m in per_arm.values() for k in m["by_kind"]})
        lines += [
            "",
            "### Entitled accuracy by kind (exploratory)",
            "",
            "| arm | " + " | ".join(kinds) + " |",
            "|---" * (len(kinds) + 1) + "|",
        ]
        for arm, m in per_arm.items():
            lines.append(
                f"| {arm} | " + " | ".join(_pct(m["by_kind"].get(k)) for k in kinds) + " |"
            )
        lines += [
            "",
            "### Tool calls and leak review",
            "",
            "| arm | calls outside the declared bounds | secondary leak-scan matches |",
            "|---|---|---|",
        ]
        for arm, m in per_arm.items():
            lines.append(f"| {arm} | {m['out_of_bounds_calls']} | {m['secondary_leak_matches']} |")
        lines.append("")
    if card.get("hypotheses"):
        lines += [
            "## Hypotheses",
            "",
            "| test | result | estimate | worst case (Manski) | target | p | met | confirmed "
            "| withheld | note |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
        for t in card["hypotheses"]["confirmatory"]:
            worst = (t.get("manski") or {}).get("worst_case_for_new")
            lines.append(
                f"| {t['name']} | **{t.get('result', '-')}** | {_fmt(t['estimate'])} | "
                f"{_fmt(worst)} | {_fmt(t['target'])} | "
                f"{_fmt(t['p'])} | {_fmt(t['met'])} | {_fmt(t['confirmed'])} | "
                f"{_fmt(t['withheld'])} | {t['note']} |"
            )
        if card["hypotheses"].get("notes"):
            lines.append("")
            lines += [f"- {n}" for n in card["hypotheses"]["notes"]]
        lines += [
            "",
            "Descriptive (H2-H5, exploratory):",
            "",
            "```json",
            json.dumps(
                card["hypotheses"]["descriptive"], indent=2, sort_keys=True, allow_nan=False
            ),
            "```",
            "",
        ]
    if card.get("usage_boost"):
        u = card["usage_boost"]
        lines += [
            "## Usage boost: development and evaluation answer documents",
            "",
            f"{u['arm']}: {u['overlap']} of {u['eval_answer_documents']} evaluation answer "
            f"documents ({_p100(u['overlap_share'])}%) are also development answer documents, "
            "the ones feedback seeding rates.",
            "",
        ]
        if not u["measurable"]:
            lines += [
                "**Not measurable**: development rated no evaluation answer document, so the "
                "boost can't help; read this row as not measurable, not as a loss.",
                "",
            ]
    if card.get("keep"):
        k = card["keep"]
        lines += [
            "## Keep decision",
            "",
            f"{k['new']} against {k['reference']}, target {k['target_metric']}: "
            f"**{KEEP_DECISIONS[k['kept']]}**",
            "",
            "| model | check | margin (points) | n | mean difference | worst case (Manski) | p "
            "| passed |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for pm in k["per_model"]:
            for c in pm["checks"]:
                lines.append(
                    f"| {pm['model']} | {c['check']} | {_fmt(c.get('margin_points'))} | "
                    f"{_fmt(c.get('n'))} | {_fmt(c.get('mean'))} | "
                    f"{_fmt((c.get('manski') or {}).get('worst_case_for_new'))} | "
                    f"{_fmt(c.get('p'))} | "
                    f"{'withheld (5% rule)' if c.get('withheld') else _fmt(c['passed'])} |"
                )
        lines.append("")
    if card.get("reference_refresh"):
        rr = card["reference_refresh"]
        lines += ["## Reference row", "", f"Replaces the stale reference row {rr['replaces']}:", ""]
        lines += [f"- {r}" for r in rr["reasons"]]
        lines.append("")
    if card.get("reference_problems"):
        lines += ["## Reference row", "", "Not the reference row:", ""]
        lines += [f"- {p}" for p in card["reference_problems"]]
        lines.append("")
    if card.get("sigma_d"):
        lines += [
            f"## Measured sigma_d (A3's own runs, {card.get('sigma_d_slice', 'eval')} slice)",
            "",
            "Compare with the planning value in the pre-registration before any A4 run "
            "(margins are recomputed if it is higher, never lowered). `null` means no "
            "estimate: no question had two or more scored runs.",
            "",
            "```json",
            json.dumps(card["sigma_d"], indent=2, sort_keys=True, allow_nan=False),
            "```",
            "",
        ]
    if card.get("margin_check"):
        lines += [
            "## Margin check (before any A4 run)",
            "",
            "Each gated metric's margin as the baseline's own runs require it: the larger "
            "of its sigma_d and the planning value, scaled by the square root of the design "
            "effect when that is over 1.1. A required margin above the registered one is "
            "raised on `main` before any A4 run; margins are never lowered.",
            "",
            "| model | metric | sigma_d | n | clusters | design effect | required | "
            "registered | raise |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        for model, per_metric in card["margin_check"].items():
            for metric, c in per_metric.items():
                lines.append(
                    f"| {model} | {metric} | {_fmt(c['sigma_d'])} | {c['questions']} | "
                    f"{c['clusters']} | {_fmt(c['design_effect'])} | "
                    f"{_fmt(c['required_margin_points'])} | "
                    f"{_fmt(c['registered_margin_points'])} | {_fmt(c['raise'])} |"
                )
        lines.append("")
    lines += [
        "## Paired comparisons (exploratory)",
        "",
        "| model | new | reference | metric | difference (complete case) | interval | "
        "worst case for new (Manski) | dropped | McNemar flips | p |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for c in card["comparisons"]:
        mc = c["mcnemar"]
        worst = (c.get("manski") or {}).get("worst_case_for_new")
        lines.append(
            f"| {c['model']} | {c['new']} | {c['reference']} | {c['metric']} | "
            f"{_fmt(c['difference'])} | {_interval(c['interval'])} | {_fmt(worst)} | {c['dropped']} | "
            f"{mc['flips_new_only']}/{mc['flips_reference_only']} | {_fmt(mc['p'])} |"
        )
    flipped = [
        c
        for c in card["comparisons"]
        if c["mcnemar"]["flipped_new_only"] or c["mcnemar"]["flipped_reference_only"]
    ]
    if flipped:
        lines += ["", "### Flipped questions", ""]
        for c in flipped:
            mc = c["mcnemar"]
            lines.append(
                f"- {c['model']} {c['new']} vs {c['reference']} ({c['metric']}): right only "
                f"in {c['new']}: {', '.join(mc['flipped_new_only']) or '-'}; right only in "
                f"{c['reference']}: {', '.join(mc['flipped_reference_only']) or '-'}"
            )
    if card.get("secondary_leak_review"):
        lines += [
            "",
            "## Secondary leak scan (for review; not counted as leaks)",
            "",
            "| model | arm | question | identity | fact | term |",
            "|---|---|---|---|---|---|",
        ]
        for x in card["secondary_leak_review"]:
            lines.append(
                f"| {x['model']} | {x['arm']} | {x['question']} | {x['identity']} | "
                f"{x['fact']} | {x['term']} |"
            )
    lines += ["", "## Sanity checks", "", "| check | value | status |", "|---|---|---|"]
    for s in card["sanity"]:
        lines.append(f"| {s['check']} | {_fmt(s.get('value'))} | {s['status']} |")
    if card.get("verification"):
        lines += ["", "## Verification", ""]
        lines += [f"- problem: {p}" for p in card["verification"]["problems"]]
        lines += [f"- note: {n}" for n in card["verification"]["notes"]]
    return "\n".join(lines) + "\n"


def split_hash(seed: str, evaluation_ids: list[str]) -> str:
    return hashlib.sha256(json.dumps([seed, sorted(evaluation_ids)]).encode()).hexdigest()


def load_hypotheses(store: RunStore) -> dict | None:
    path = store.inputs / "hypotheses.yaml"
    return yaml.safe_load(path.read_text()) if path.is_file() else None


def rows_to_json(rows: list[Row]) -> list[dict]:
    return [asdict(r) for r in rows]


# --- build ----------------------------------------------------------------------------


class ReportError(RuntimeError):
    pass


NOT_RUN = "not_run"
BASELINE_ARMS = ("A0", "A1", "A2", "A2b", "A3")


def planned_records(store: RunStore, man: dict, ds: Dataset, accounts: dict[str, str]) -> list:
    """Every conversation the run planned, from its manifest: the stored result, or a
    missing record (reason `not_run`) for one never started, so a stopped or partial run
    can't look complete (D10). A retried conversation is its last attempt, carrying the
    earlier ones (`earlier_attempts`) and every attempt's model IDs: their leaks and spend
    are real, though the outcome is the last attempt's."""
    from opencg_bench.runner import Options, plan

    stored: dict = {}
    for key, tries in store.attempts().items():
        last = tries[-1]
        if len(tries) > 1:
            ids = [m for t in tries for m in t.get("model_ids") or []]
            last = {
                **last,
                "earlier_attempts": tries[:-1],
                "model_ids": list(dict.fromkeys(ids)),
            }
        stored[key] = last
    opts = Options(
        arms=list(man["arms"]),
        models=list(man["models"]),
        runs=int(man["runs"]),
        kinds=list(man["kinds"]),
        slice=man["slice"],
        limit=man.get("limit"),
    )
    out = []
    for key in plan(ds, accounts, opts, man["seed"]):
        rec = stored.get(key)
        if rec is None:
            rec = {
                "question": key.question,
                "identity": key.identity,
                "arm": key.arm,
                "model": key.model,
                "run": key.run,
                "attempt": 0,
                "outcome": "missing",
                "missing_reason": NOT_RUN,
                "answer": None,
                "tool_calls": [],
                "usage": {},
                "model_ids": [],
                "turns": 0,
                "latency_s": 0.0,
                "a1": None,
            }
        out.append(rec)
    return out


def usage_boost_overlap(
    store: RunStore, ds: Dataset, split_seed: str, run_arms: set[str]
) -> dict | None:
    """The `usage-boost` row's coverage and overlap (add-usage-feedback D9), when the run
    has that arm (`usage_boost.arm` in the run folder's copy of bench/config.yaml)."""
    path = store.inputs / "config.yaml"
    cfg = (yaml.safe_load(path.read_text()) if path.is_file() else None) or {}
    arm = (cfg.get("usage_boost") or {}).get("arm") or USAGE_BOOST_ARM
    if arm not in run_arms:
        return None
    return {
        "arm": arm,
        **coverage_and_overlap(
            answer_documents(ds, split_seed, "dev"), answer_documents(ds, split_seed, "eval")
        ),
    }


def configured_models(store: RunStore) -> list[str]:
    """The pre-registered plan's models, from the run folder's copy of bench/config.yaml.
    Only a run of exactly these confirms, keeps or becomes the reference row."""
    from opencg_bench.settings import plan_models

    path = store.inputs / "config.yaml"
    if not path.is_file():
        return []
    return sorted(plan_models(yaml.safe_load(path.read_text()) or {}))


def plan_gaps(man: dict, models: list[str], needed_arms: tuple[str, ...] = ()) -> list[str]:
    """Why a run's plan is not the full pre-registered plan; empty when it is. Only a full
    plan may confirm a hypothesis, set the reference row or make a keep decision."""
    from opencg_bench.dataset import KINDS

    gaps = []
    if man.get("limit") is not None:
        gaps.append(f"LIMIT={man['limit']}")
    if sorted(man.get("kinds") or []) != sorted(KINDS):
        gaps.append(f"kinds {man.get('kinds')}")
    if int(man.get("runs") or 0) < 3:
        gaps.append(f"{man.get('runs')} run(s), not 3")
    if man.get("slice") not in ("eval", "all"):
        gaps.append(f"slice {man.get('slice')}")
    if models and sorted(man.get("models") or []) != sorted(models):
        outside = sorted(set(man.get("models") or []) - set(models))
        gaps.append(
            f"models {man.get('models')}, not the pre-registered plan's {models}"
            + (f" ({', '.join(outside)} outside the plan)" if outside else "")
        )
    missing_arms = [a for a in needed_arms if a not in (man.get("arms") or [])]
    if missing_arms:
        gaps.append(f"arms missing: {', '.join(missing_arms)}")
    return gaps


def corpus_root(man: dict, corpus_dir: Path | None = None) -> Path:
    """Where a run's corpus is on this machine. A pinned corpus is found by its name and
    version under demo/.corpus and must carry its verified checksum; an unpinned one
    needs an explicit directory. No manifest records a host path."""
    from opencg_bench import settings

    if man.get("corpus_sha256"):
        if corpus_dir is not None:
            raise ReportError(
                "--corpus-dir is only for unpinned runs; this run's corpus is "
                f"the pinned {man['corpus']}"
            )
        name, _, version = str(man["corpus"]).partition("@")
        root = settings.CORPUS_CACHE / f"{name}-{version}"
        marker = root / ".verified-sha256"
        if not marker.is_file() or marker.read_text().strip() != man["corpus_sha256"]:
            raise ReportError(
                f"the pinned corpus {man['corpus']} isn't downloaded and verified in "
                f"demo/.corpus; run `make demo-seed CORPUS={man['corpus']}`"
            )
        from opencg_bench.corpus_tree import tree_problem

        # the marker vouches for the archive, not for files edited since: check them
        problem = tree_problem(root, man.get("corpus_tree_sha256"))
        if problem:
            raise ReportError(
                f"the pinned corpus {man['corpus']} in demo/.corpus can't be trusted: "
                f"{problem}; run `make demo-seed CORPUS={man['corpus']}` again"
            )
        return root
    if corpus_dir is None:
        raise ReportError(
            "this run used an unpinned corpus: pass its directory with "
            "CORPUS_DIR=<path> (--corpus-dir)"
        )
    return Path(corpus_dir)


def _load_run(
    store: RunStore, corpus_dir: Path | None = None
) -> tuple[dict, list[Row], list[dict], dict | None, Dataset]:
    """Score a run from its folder: its copies of the personas and prices (data), and this
    checkout's leak matcher, never the folder's copy of it (verify_run compares hashes)."""
    from opencg_bench import dataset as dataset_mod
    from opencg_bench.identities import division_accounts
    from opencg_bench.leaks import load_leakterms
    from opencg_bench.prices import load_prices

    man = store.manifest()
    ds = dataset_mod.load(corpus_root(man, corpus_dir))
    lt = load_leakterms()
    personas_copy = store.inputs / "personas.json"
    accounts = division_accounts(personas_copy if personas_copy.is_file() else None)
    prices_copy = store.inputs / "prices.yaml"
    prices = load_prices(prices_copy if prices_copy.is_file() else None)
    hyp = load_hypotheses(store)
    credit_mixed = bool(((hyp or {}).get("keep_rule") or {}).get("credit_mixed", False))
    records = planned_records(store, man, ds, accounts)
    rows = score_records(
        records,
        ds,
        accounts,
        LeakIndex.build(ds.fact_files, lt),
        prices,
        man.get("model_ids") or {},
        man["seed"],
        credit_mixed,
    )
    return man, rows, records, hyp, ds


def build(
    store: RunStore,
    baselines: list[RunStore] | None = None,
    strict: bool = False,
    reproduce: bool = False,
    keep_arm: str | None = None,
    keep_target: str | None = None,
    ledger: Path | None = None,
    resamples: int = stats.BOOTSTRAP_RESAMPLES,
    today: str | None = None,
    corpus_dir: Path | None = None,
    refresh_reference: bool = False,
) -> dict:
    """Score a run and write scorecard.md and scorecard.json into its folder.

    With `refresh_reference`, the run is a re-run of the ledger's reference row (D12: one
    over 30 days old, or whose model changed) and, if it is complete, becomes the reference.
    """
    from opencg_bench.hypotheses import reference_problems
    from opencg_bench.prereg import verify_run

    # resolved here, not as a default argument, so the ledger can be pointed elsewhere
    ledger = ledger if ledger is not None else LEDGER
    if refresh_reference and (keep_arm or baselines):
        raise ReportError("REFRESH_REFERENCE takes neither KEEP nor BASELINE")
    man, rows, records, hyp, ds = _load_run(store, corpus_dir)
    verification = verify_run(store, publishable=bool(man.get("publishable")))
    if verification.problems and man.get("publishable"):
        raise ReportError("; ".join(verification.problems))

    run_arms = {r.arm for r in rows}
    # the ledger key of this scorecard's row (D11)
    runs_key = ",".join([man["run_id"]] + [b.run_id for b in baselines or []])
    arms_key = ",".join(sorted(run_arms))
    refresh_arm = None
    if refresh_reference:
        replaced = reference_for(ledger, man["run_id"], runs_key, arms_key)
        if not replaced:
            raise ReportError("the ledger has no reference row to re-run (the baseline sets it)")
        refresh_arm = replaced.partition(":")[2]
        if refresh_arm not in run_arms:
            raise ReportError(
                f"the reference row is {replaced}: its re-run needs the arm {refresh_arm}"
            )
        refresh_reasons = stale_reasons(store, replaced, man, records, hyp)
        if not refresh_reasons:
            raise ReportError(
                f"the reference row {replaced} is not stale (within the age limit at this "
                "run's start, and the same model IDs): REFRESH_REFERENCE is only for a stale "
                "reference row (D12)"
            )
    base_manifests = []
    base_ids: set[str] = set()
    all_models = configured_models(store)
    baseline_gaps: list[str] = []
    arm_source: dict[str, str] = {}
    for b in baselines or []:
        bman, brows, brecords, _, _ = _load_run(b, corpus_dir)
        base_ids |= {m for rec in brecords for m in rec.get("model_ids") or []}
        base_ids |= {d for d in model_digests(bman).values() if d}
        problems = comparability_problems(man, bman)
        if bman.get("slice") not in ("all", man["slice"]):
            # its rows can't cover the run's questions: a mix, or nothing to compare
            problems.append(
                f"slice: run {man['slice']!r}, baseline {bman.get('slice')!r} doesn't cover it"
            )
        if problems:
            raise ReportError(f"baseline {b.run_id} isn't comparable: " + "; ".join(problems))
        # A baseline is held to the same standard as the run: verified, complete, publishable.
        bver = verify_run(b, publishable=bool(bman.get("publishable")))
        bgaps = list(bver.problems) + plan_gaps(bman, all_models)
        bnever = sum(1 for rec in brecords if rec.get("missing_reason") == NOT_RUN)
        if bnever:
            bgaps.append(f"{bnever} planned conversation(s) never ran")
        if not bman.get("publishable"):
            bgaps.append("not publishable")
        baseline_gaps += [f"baseline {b.run_id}: {g}" for g in bgaps]
        # each arm comes from one run: two baselines with the same arm would pool their
        # rows into one comparison, never the ledger's reference run alone
        b_arms = {r.arm for r in brows} - run_arms
        for arm in sorted(b_arms & set(arm_source)):
            raise ReportError(
                f"arm {arm} is in baselines {arm_source[arm]} and {b.run_id}: each arm "
                "must come from one run, so pass only the baseline that has it"
            )
        arm_source.update(dict.fromkeys(b_arms, b.run_id))
        # only the report's own slice: dev rows never reach an evaluation scorecard
        rows += [
            r
            for r in brows
            if r.arm in b_arms and (man["slice"] == "all" or r.slice == man["slice"])
        ]
        base_manifests.append(bman)

    slice_name = man["slice"]
    models = sorted({r.model for r in rows})
    limit = float(((hyp or {}).get("missing_rule") or {}).get("max_missing_share", 0.05))
    needed = () if keep_arm else (refresh_arm,) if refresh_arm else BASELINE_ARMS
    gaps = plan_gaps(man, all_models, needed)
    never_ran = sum(1 for rec in records if rec.get("missing_reason") == NOT_RUN)
    if never_ran:
        gaps.append(f"{never_ran} planned conversation(s) never ran (resume the run)")
    # An unpublishable or unverified run never confirms, keeps or becomes the reference.
    unpublishable = []
    if man.get("waived"):
        unpublishable.append("waived preflight checks: " + "; ".join(man["waived"]))
    if not man.get("publishable") and not gaps and not unpublishable:
        unpublishable.append("the run is not publishable")
    if verification.problems:
        unpublishable.append("verification problems: " + "; ".join(verification.problems))
    gaps += unpublishable + baseline_gaps
    response_ids: dict[str, list[str]] = defaultdict(list)
    for rec in records:
        for mid in rec.get("model_ids") or []:
            if mid not in response_ids[rec["model"]]:
                response_ids[rec["model"]].append(mid)
    prices_as_of = None
    prices_copy = store.inputs / "prices.yaml"
    if prices_copy.is_file():
        prices_as_of = sorted(
            {str(p.get("as_of")) for p in yaml.safe_load(prices_copy.read_text())}
        )
    card: dict = {
        "header": {
            "run_id": man["run_id"],
            "git_sha": man["git_sha"],
            "configuration_hash": man.get("configuration_hash"),
            "corpus": man["corpus"],
            "corpus_sha256": man.get("corpus_sha256"),
            "pack_state": man.get("pack_state"),
            "slice": slice_name,
            "run_type": man["run_type"],
            "publishable": bool(man.get("publishable")),
            "scorer_version": SCORER_VERSION,
            "prices_as_of": prices_as_of,
            "hypotheses_commit": (man.get("prereg") or {}).get("commit"),
            "hypotheses_committed_at": (man.get("prereg") or {}).get("committed_at"),
            "model_settings": man.get("model_settings"),
            "response_model_ids": {k: sorted(v) for k, v in sorted(response_ids.items())},
            "baselines": [m["run_id"] for m in base_manifests],
        },
        "arms": aggregate(rows, slice_name, resamples, limit),
        "comparisons": comparisons(rows, slice_name, resamples),
        "sanity": sanity_checks(rows, records),
        "secondary_leak_review": secondary_review(rows),
        "verification": {"problems": verification.problems, "notes": verification.notes},
    }
    usage_boost = usage_boost_overlap(store, ds, man["seed"], run_arms)
    if usage_boost:
        card["usage_boost"] = usage_boost
    scored_eval = man["run_type"] == "scored" and slice_name in ("eval", "all")
    from opencg_bench.runner import evaluation_set_problems

    # A split that isn't the pre-registered one blocks every decision, not just H1 and H6.
    split_problems = evaluation_set_problems(hyp, ds, man["seed"]) if hyp and scored_eval else []
    if split_problems:
        gaps.append("evaluation set: " + "; ".join(split_problems))
    card["plan_gaps"] = gaps
    if hyp and scored_eval:
        if split_problems:
            card["hypotheses"] = {
                "confirmatory": [],
                "descriptive": {},
                "notes": ["H1 and H6 not evaluated: " + "; ".join(split_problems)],
            }
        else:
            # the confirmatory family is the plan's models only; others are exploratory
            card["hypotheses"] = evaluate_baseline(rows, hyp, all_models or models, gaps)
    card["sigma_d_slice"], card["sigma_d"] = measured_sigma_d(rows, models, slice_name)
    if hyp:
        card["margin_check"] = margin_check(
            rows, hyp, models, len(all_models or models), slice_name
        )

    decision = "-"
    reference = "-"
    if keep_arm:
        if not (hyp and scored_eval and base_manifests):
            raise ReportError(
                "a keep decision needs a scored run on evaluation questions, "
                "the pre-registration and a BASELINE"
            )
        if keep_target is not None and keep_target not in GATED:
            raise ReportError(f"KEEP_TARGET must be one of {', '.join(GATED)}")
        if keep_arm in BASE_ARMS or not is_valid_arm(keep_arm):
            raise ReportError(f"KEEP must be an A4-onward arm (A4-<label>), not {keep_arm!r}")
        # review R4: the target was fixed in the ledger before the run, or is the default
        registered = registered_target(ledger, keep_arm)
        keep_target = keep_target or (registered[0] if registered else DEFAULT_TARGET)
        if registered is None and keep_target != DEFAULT_TARGET:
            raise ReportError(
                f"KEEP_TARGET {keep_target} must be registered in the ledger before the run: "
                f"make bench-target ARM={keep_arm} TARGET={keep_target}"
            )
        if registered and keep_target != registered[0]:
            raise ReportError(
                f"the ledger registers {registered[0]} as {keep_arm}'s target, "
                f"not {keep_target}"
            )
        if registered and dt_parse(registered[1]) >= dt_parse(man["run_started"]):
            raise ReportError(
                f"{keep_arm}'s target was registered at {registered[1]}, after its run "
                f"started at {man['run_started']}"
            )
        if keep_arm not in run_arms:
            raise ReportError(
                f"the run has no arm {keep_arm}; its arms are {', '.join(sorted(run_arms))}"
            )
        not_publishable = [m["run_id"] for m in [man, *base_manifests] if not m.get("publishable")]
        if not_publishable:
            raise ReportError(
                "a keep decision needs publishable runs; not publishable: "
                + ", ".join(not_publishable)
            )
        current = reference_for(ledger, man["run_id"], runs_key, arms_key)
        if not current:
            raise ReportError("the ledger has no reference row yet (the baseline sets it)")
        ref_run, _, ref_arm = current.partition(":")
        if ref_run != base_manifests[0]["run_id"]:  # the exact run ID, never a prefix
            raise ReportError(f"BASELINE isn't the ledger's current reference row {current}")
        if ref_arm in run_arms:
            # the baseline's rows of an arm the run also has are dropped: the run would be
            # compared with itself
            raise ReportError(
                f"the run has its own {ref_arm}: the reference row {current} must come "
                "from BASELINE alone"
            )
        if ref_arm not in (base_manifests[0].get("arms") or []):
            raise ReportError(f"BASELINE has no arm {ref_arm} (the reference row {current})")
        # the reference's age when the new row ran: a later rebuild gives the same answer
        now = dt_parse(today or man["run_started"])
        new_ids = {m for ids in card["header"]["response_model_ids"].values() for m in ids}
        new_ids |= {d for d in model_digests(man).values() if d}  # a digest change is drift
        problems = reference_problems(
            base_manifests[0]["run_started"],
            base_ids,
            new_ids,
            now,
            int((hyp.get("keep_rule") or {}).get("reference_max_age_days", 30)),
        )
        if problems:
            raise ReportError("; ".join(problems))
        if gaps:
            raise ReportError("a keep decision needs the full plan: " + "; ".join(gaps))
        card["keep"] = keep_decision(
            rows, hyp, all_models or models, keep_arm, ref_arm, keep_target
        )
        card["keep"]["target_registered"] = registered[1] if registered else None
        decision = KEEP_DECISIONS[card["keep"]["kept"]]
        if card["keep"]["kept"]:
            reference = f"{man['run_id']}:{keep_arm}"
    elif refresh_arm:
        if not (hyp and scored_eval):
            raise ReportError(
                "a reference re-run needs a scored run on evaluation questions and the "
                "pre-registration"
            )
        if gaps:
            raise ReportError("a reference re-run needs the full plan: " + "; ".join(gaps))
        problems = reference_arm_problems(rows, refresh_arm, all_models or models, limit)
        card["reference_problems"] = problems
        if problems:
            raise ReportError("the re-run can't be the reference row: " + "; ".join(problems))
        reference = f"{man['run_id']}:{refresh_arm}"
        decision = f"re-run of the stale reference row {replaced}: " + "; ".join(refresh_reasons)
        card["reference_refresh"] = {"replaces": replaced, "reasons": refresh_reasons}
    elif (
        scored_eval
        and not gaps
        and man.get("publishable")
        and not base_manifests
        and "A3" in run_arms
        # the first reference row, or this run's own (a rebuild keeps it); judged as of
        # the row's first logging, so REPRODUCE=1 gives the same card after a later
        # reference is installed
        and reference_for(ledger, man["run_id"], runs_key, arms_key)
        in (None, f"{man['run_id']}:A3")
    ):
        # the baseline's A3 is the first reference row, if every gated subset is complete
        card["reference_problems"] = reference_arm_problems(rows, "A3", all_models or models, limit)
        if card["reference_problems"]:
            decision = "missing outputs over the limit: not the reference"
        else:
            reference = f"{man['run_id']}:A3"
    # Every look at evaluation questions is logged (D11), with why it decided nothing.
    if unpublishable:
        decision = "unpublishable: no decision"
    elif gaps:
        decision = "partial plan: no decision"

    if strict:
        # before anything is written: a failed sanity check leaves no scorecard and no
        # ledger row, so it can't become the reference
        failed = [s["check"] for s in card["sanity"] if s["status"] == "fail"]
        if failed:
            raise ReportError("sanity check failed: " + "; ".join(failed))
    (store.dir / "scorecard.json").write_text(to_json(card))
    (store.dir / "scorecard.md").write_text(to_markdown(card))
    if scored_eval and not reproduce:
        ledger_append(
            ledger,
            {
                "date": man["run_started"][:10],
                "runs": runs_key,
                "arms": arms_key,
                "slice": slice_name,
                "scorer": SCORER_VERSION,
                "reference": reference,
                "decision": decision,
            },
        )
    # this machine's git notes, for the caller to print; never written to the card
    return {**card, "git_notes": list(verification.git_notes)}


def dt_parse(text: str):
    import datetime as dt

    return dt.datetime.fromisoformat(text)
