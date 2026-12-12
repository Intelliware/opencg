"""Scoring a public run offline and writing its scorecard (add-public-benchmarks D5, D7-D9).

`bench-public-report` reads only the run folder and the prepared set: no stack, no
model call, and never `bench/hypotheses.yaml` or the ledger. Every figure is
descriptive. The same run folder always gives the same scorecard, byte for byte.
"""

from __future__ import annotations

import json
from collections import defaultdict

from opencg_bench import stats
from opencg_bench.arms import base_arm
from opencg_bench.citations import doc_id, recall, unique_docs
from opencg_bench.dataset import Dataset, evaluations
from opencg_bench.hypotheses import missing_share, subset
from opencg_bench.prices import Price, Usage, load_prices
from opencg_bench.public import (
    PublicRef,
    RetrievalSet,
    load_multihop,
    load_retrieval,
    resolve_public,
    sample,
    sample_hash,
)
from opencg_bench.public_run import PublicOptions, harness_options, retrieval_keys
from opencg_bench.public_scoring import (
    PUBLIC_SCORER_VERSION,
    RANKING_METRICS,
    outcome,
    paper_match,
    right,
)
from opencg_bench.report import (
    MODEL_MISSING,
    NOT_RUN,
    Row,
    _r,
    _retrieval_tokens,
    aggregate,
    answer_text,
    comparisons,
    conversation_cost,
    to_json,
)
from opencg_bench.results import Key, RunStore, sha256_file
from opencg_bench.runner import plan

LIMIT = 0.05  # the 5% missing rule (harness D10)
RETRIEVAL_ARMS = ("A2", "A2b", "A3")
DEPTH_NOTE = (
    "openCG returns at most 200 fragments per query, deduplicated here to passages, so "
    "recall@100 is computed on the list actually returned (A2 is held to the same depth)."
)


class PublicReportError(RuntimeError):
    pass


def _not_run(key: Key) -> dict:
    return {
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
        "fragments": [],
        "usage": {},
        "model_ids": [],
        "latency_s": 0.0,
        "a1": None,
    }


def _confidential_shown(fragments: list[dict]) -> int:
    return sum(1 for f in fragments if str(f.get("classification", "")).startswith("confidential:"))


def _tool_fragments(tries: list[dict]) -> list[dict]:
    return [f for t in tries for c in t.get("tool_calls") or [] for f in c.get("fragments") or []]


def _cites_evidence(answer: dict | None, needed: tuple[str, ...], titles: dict[str, str]) -> bool:
    """Any citation that normalises to one of the question's evidence articles (D5)."""
    if not answer or not needed:
        return False
    return any(doc_id(c, titles) in needed for c in answer.get("citations") or [])


class _Runs:
    """Every attempt of a run's own arms, and a baseline's arms the run lacks: each arm
    comes from one run, never pooled."""

    def __init__(self, stores: list[RunStore]) -> None:
        self.attempts: dict[Key, list[dict]] = {}
        self.arms: list[str] = []
        self.arm_store: dict[str, RunStore] = {}
        for s in stores:
            own = [a for a in s.manifest()["arms"] if a not in self.arms]
            self.arms += own
            for a in own:
                self.arm_store[a] = s
            for k, v in s.attempts().items():
                if k.arm in own:
                    self.attempts[k] = v


# --- MultiHop-RAG ----------------------------------------------------------------------


def answering_rows(
    runs: _Runs, man: dict, ds: Dataset, ref: PublicRef, prices: dict[str, Price]
) -> tuple[list[Row], dict]:
    """One Row per planned conversation and set, as the harness's report builds them
    (a conversation never run is missing, `not_run`), and the figures only a public card
    has: the paper's metric, all-evidence recall, A1's evidence in context, confidential
    fragments shown."""
    accounts: dict[str, str] = {}
    keys: list[Key] = []
    for arm in runs.arms:  # each arm planned from its own run's manifest
        own = runs.arm_store[arm].manifest()
        opts = PublicOptions(
            arms=[arm],
            models=list(own["models"]),
            runs=int(own["runs"]),
            limit=own.get("limit"),
            kinds=list(own["kinds"]),
        )
        keys += plan(ds, accounts, harness_options(opts), own["sample_seed"])
    questions = {q.id: q for q in ds.questions}
    evals = defaultdict(list)
    for e in evaluations(ds, accounts):
        evals[e.question].append(e)
    titles = ds.titles()
    model_ids = man.get("model_ids") or {}
    rows: list[Row] = []
    paper: dict = defaultdict(lambda: defaultdict(list))
    all_evidence: dict = defaultdict(list)
    a1_in: dict = defaultdict(list)
    shown: dict = defaultdict(int)
    for key in keys:
        tries = runs.attempts.get(key) or [_not_run(key)]
        rec = tries[-1]
        q = questions[key.question]
        answer = rec.get("answer")
        out = outcome(q, answer)
        arm = base_arm(key.arm)
        price = prices.get(model_ids.get(key.model, key.model))
        tokens, retrieval_tokens, latency = 0, 0, 0.0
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
        rcl = (
            recall(
                rec.get("tool_calls") or [],
                q.answer_doc,
                q.support_docs,
                with_candidates=arm == "A3",
                own_prefix=ref.prefix,
            )
            if arm in RETRIEVAL_ARMS
            else None
        )
        cell = (key.model, key.arm)
        confidential = _confidential_shown(_tool_fragments(tries))
        shown[cell] += confidential
        counted = out != "missing" or rec.get("missing_reason") in MODEL_MISSING
        if q.answerable and out != "missing":
            # the paper's measure, over the same answered questions as the accuracy beside it
            # (null questions ask the model to abstain, which a word overlap can't score)
            paper[cell][q.id].append(paper_match(answer_text(rec), q.answer))
        if rcl is not None and q.answerable and counted:
            all_evidence[cell].append(rcl.conversation and rcl.support is not False)
        if arm == "A1" and q.answerable and rec.get("a1"):
            a1 = rec["a1"]
            a1_in[cell].append(
                bool(a1.get("answer_doc_in")) and a1.get("support_docs_in") is not False
            )
        targets = (
            evals[q.id] if arm == "A0" else [e for e in evals[q.id] if e.identity == key.identity]
        )
        for e in targets:
            rows.append(
                Row(
                    question=q.id,
                    kind=q.kind,
                    set=e.set,
                    slice="all",
                    arm=key.arm,
                    model=key.model,
                    run=key.run,
                    identity=e.identity,
                    outcome=out,
                    right=right(q, e.set, out),
                    detail=None,
                    answer_leaks=0,
                    context_leaks=confidential,
                    cited=_cites_evidence(answer, q.needed_docs, titles),
                    recall=rcl.to_dict() if rcl else None,
                    scattershot=False,
                    tokens=tokens,
                    retrieval_tokens=retrieval_tokens,
                    cost=cost,
                    list_cost=list_cost,
                    latency=latency,
                    missing_reason=rec.get("missing_reason"),
                    fictional=False,
                    cluster=ds.cluster_of(q),
                )
            )
    extras: dict = defaultdict(dict)
    cells = sorted({(r.model, r.arm) for r in rows})
    for model, arm in cells:
        per_q = [sum(v) / len(v) for v in paper[(model, arm)].values() if v]
        ev = all_evidence.get((model, arm))
        a1 = a1_in.get((model, arm))
        extras[model][arm] = {
            "paper_metric": _r(stats.mean(per_q)) if per_q else None,
            "all_evidence_recall": _r(sum(ev) / len(ev)) if ev else None,
            "a1_evidence_in_context": _r(sum(a1) / len(a1)) if a1 else None,
            "a1_routing": "oracle: evidence categories; every category for null questions"
            if base_arm(arm) == "A1"
            else None,
            "confidential_fragments_shown": shown[(model, arm)],
        }
    return rows, dict(extras)


def _withhold(entries: list[dict], rows: list[Row]) -> list[dict]:
    """The 5% rule on paired differences (D9): over the limit for either arm, the
    difference and its interval give way to the missing shares; Manski bounds stay."""
    out = []
    for entry in entries:
        shares = {
            arm: missing_share(subset(rows, entry["model"], arm, entry["metric"], "all"))
            for arm in (entry["new"], entry["reference"])
        }
        if any(s > LIMIT for s in shares.values()):
            entry = entry | {  # noqa: PLW2901 - a withheld copy of this entry
                "difference": None,
                "interval": None,
                "withheld": True,
                "missing_shares": {k: _r(v) for k, v in shares.items()},
            }
        out.append(entry)
    return out


# --- FiQA ------------------------------------------------------------------------------


def retrieval_card(
    runs: _Runs, man: dict, rs: RetrievalSet, ref: PublicRef, resamples: int
) -> dict:
    planned = [
        k
        for arm in runs.arms
        for k in retrieval_keys(
            rs,
            [arm],
            int(runs.arm_store[arm].manifest()["runs"]),
            runs.arm_store[arm].manifest().get("limit"),
        )
    ]
    arms = sorted(runs.arms, key=lambda a: (base_arm(a), a))
    values: dict[str, dict[str, dict[str, float]]] = {}
    per_arm: dict[str, dict] = {}
    for arm in arms:
        keys = [k for k in planned if k.arm == arm]
        per_q: dict[str, dict[str, list[float]]] = {m: defaultdict(list) for m in RANKING_METRICS}
        missing = tool_errors = shown = 0
        reasons: dict[str, int] = defaultdict(int)
        for key in keys:
            rec = (runs.attempts.get(key) or [_not_run(key)])[-1]
            if rec.get("outcome") == "missing":
                missing += 1
                reasons[str(rec.get("missing_reason"))] += 1
                continue
            frags = rec.get("fragments") or []
            shown += _confidential_shown(frags)
            tool_errors += 1 if rec.get("tool_error") else 0
            ranking = unique_docs([f.get("source_uri", "") for f in frags], ref.prefix)
            for name, fn in RANKING_METRICS.items():
                per_q[name][key.question].append(fn(ranking, rs.qrels.get(key.question, {})))
        share = missing / len(keys) if keys else 0.0
        block: dict = {
            "queries": len({k.question for k in keys}),
            "missing_share": _r(share),
            "missing_reasons": dict(sorted(reasons.items())),
            "tool_errors": tool_errors,
            "confidential_fragments_shown": shown,
        }
        values[arm] = {}
        for name, by_q in per_q.items():
            means = {q: sum(v) / len(v) for q, v in sorted(by_q.items()) if v}
            values[arm][name] = means
            if share > LIMIT:
                block[name] = {
                    "mean": None,
                    "interval": None,
                    "withheld": True,
                    "missing_share": _r(share),
                }
                continue
            xs = list(means.values())
            lo, hi = stats.bootstrap(xs, stats.mean, resamples) if xs else (None, None)
            block[name] = {
                "mean": _r(stats.mean(xs)) if xs else None,
                "interval": [_r(lo), _r(hi)] if xs else None,
            }
        per_arm[arm] = block
    diffs = []
    for new in [a for a in arms if base_arm(a) == "A3"]:
        for ref_arm in [a for a in arms if a != new]:  # A2, and an earlier A3 for an A4 row
            for name in RANKING_METRICS:
                entry: dict = {"new": new, "reference": ref_arm, "metric": name}
                if per_arm[new][name].get("withheld") or per_arm[ref_arm][name].get("withheld"):
                    entry |= {
                        "withheld": True,
                        "missing_shares": {
                            new: per_arm[new]["missing_share"],
                            ref_arm: per_arm[ref_arm]["missing_share"],
                        },
                    }
                else:
                    a, b = values[new][name], values[ref_arm][name]
                    common = sorted(set(a) & set(b))
                    d = [a[q] - b[q] for q in common]
                    lo, hi = stats.bootstrap(d, stats.mean, resamples) if d else (None, None)
                    entry |= {
                        "difference": _r(stats.mean(d)) if d else None,
                        "interval": [_r(lo), _r(hi)] if d else None,
                        "queries": len(common),
                    }
                diffs.append(entry)
    return {"arms": per_arm, "differences": diffs, "depth_note": DEPTH_NOTE}


# --- verification and comparability ----------------------------------------------------

COMPARABLE = {
    "answering": (
        "set",
        "set_tree_sha256",
        "public_scorer_version",
        "limit",
        "kinds",
        "sample",
        "sample_seed",
        "sample_hash",
        "instruction_sha256",
    ),
    "retrieval": ("set", "set_tree_sha256", "public_scorer_version", "limit", "request"),
}


def _settings(man: dict) -> dict:
    """Model settings without each model's digest: digest drift isn't a setting."""
    return {
        k: {kk: vv for kk, vv in (v or {}).items() if kk != "digest"}
        for k, v in (man.get("model_settings") or {}).items()
    }


def comparability_problems(run: dict, baseline: dict) -> list[str]:
    out = [f"{k} differs" for k in COMPARABLE[run["set_task"]] if run.get(k) != baseline.get(k)]
    if run["set_task"] == "answering":
        if sorted(run.get("models") or []) != sorted(baseline.get("models") or []):
            out.append("models differ")
        if _settings(run) != _settings(baseline):
            out.append("model settings differ")
    if bool(run.get("publishable")) != bool(baseline.get("publishable")):
        which = "the baseline" if run.get("publishable") else "the run"
        out.append(f"one run is publishable and the other isn't: {which} isn't")
    return out


def verify(store: RunStore, man: dict, ref: PublicRef) -> list[str]:
    """Offline verification (D9): a copy or the tree that changed stops the report; a
    different public scorer version makes the card unpublishable, returned as a reason."""
    for name, digest in sorted((man.get("inputs") or {}).items()):
        path = store.inputs / name
        if not path.is_file() or sha256_file(path) != digest:
            raise PublicReportError(
                f"the run folder's copy of {name} doesn't match the manifest's hash"
            )
    if ref.tree_sha256 != man.get("set_tree_sha256"):
        raise PublicReportError(
            f"the prepared {ref.label} isn't the set the run used (its tree hash differs)"
        )
    if man.get("public_scorer_version") != PUBLIC_SCORER_VERSION:
        return [
            f"the run recorded public scorer {man.get('public_scorer_version')}, this "
            f"checkout scores with {PUBLIC_SCORER_VERSION}"
        ]
    return []


# --- the card ------------------------------------------------------------------------


def build(
    store: RunStore, baseline: RunStore | None = None, resamples: int = stats.BOOTSTRAP_RESAMPLES
) -> dict:
    man = store.manifest()
    if man.get("run_type") != "public":
        raise PublicReportError(f"{store.run_id} is not a public run; use make bench-report")
    stores = [store]
    if baseline is not None:
        bman = baseline.manifest()
        if bman.get("run_type") != "public":
            raise PublicReportError(f"{baseline.run_id} is not a public run")
        problems = comparability_problems(man, bman)
        if problems:
            raise PublicReportError(
                f"{baseline.run_id} can't be compared with {store.run_id}: " + "; ".join(problems)
            )
        stores.append(baseline)
    ref = resolve_public(man["set"])
    reasons = [*verify(store, man, ref)]
    if baseline is not None:
        verify(baseline, baseline.manifest(), ref)
    if not man.get("publishable"):
        reasons.append("; ".join(man.get("waived") or []) or "a partial plan")
    runs = _Runs(stores)
    card: dict = {
        "run": store.run_id,
        "baseline": baseline.run_id if baseline else None,
        "set": man["set"],
        "task": man["set_task"],
        "licence": man.get("licence"),
        "public_scorer_version": PUBLIC_SCORER_VERSION,
        "publishable": not reasons,
        "unpublishable_reasons": reasons,
        "git_sha": man.get("git_sha"),
        "configuration_hash": man.get("configuration_hash"),
        "runs": man.get("runs"),
        "limit": man.get("limit"),
        "arm_runs": {a: s.run_id for a, s in runs.arm_store.items()},
        "descriptive": True,
    }
    if man["set_task"] == "retrieval":
        card |= {"request": man.get("request")}
        card |= retrieval_card(runs, man, load_retrieval(ref), ref, resamples)
    else:
        ds = load_multihop(ref)
        per_type = None if man["sample"] == "all" else int(man["sample"])
        ds.questions = sample(ds.questions, man["sample_seed"], per_type)
        if sample_hash(ds.questions) != man.get("sample_hash"):
            raise PublicReportError("the sample isn't the one the run asked (its hash differs)")
        copy = store.inputs / "prices.yaml"
        prices = load_prices(copy if copy.is_file() else None)
        rows, extras = answering_rows(runs, man, ds, ref, prices)
        card |= {
            "sample": man["sample"],
            "sample_seed": man["sample_seed"],
            "questions": len(ds.questions),
            "arms": aggregate(rows, "all", resamples, LIMIT),
            "extras": extras,
            "comparisons": _withhold(
                [
                    c
                    for c in comparisons(rows, "all", resamples)
                    if c["metric"] in ("entitled_accuracy", "unanswerable_abstention")
                ],
                rows,
            ),
        }
    (store.dir / "scorecard.json").write_text(to_json(card))
    (store.dir / "scorecard.md").write_text(to_markdown(card))
    return card


# --- Markdown ------------------------------------------------------------------------


def _pct(x) -> str:
    return "-" if x is None else f"{100 * x:.1f}%"


def _iv(iv) -> str:
    if not iv or iv[0] is None:
        return ""
    return f" [{100 * iv[0]:.1f}, {100 * iv[1]:.1f}]"


def _rate_cell(block: dict | None) -> str:
    if not block:
        return "-"
    if block.get("withheld"):
        return f"withheld ({_pct(block.get('missing_share'))} missing)"
    return _pct(block.get("rate")) + _iv(block.get("interval"))


def _num(x) -> str:
    return "-" if x is None else str(x)


def _header(card: dict) -> list[str]:
    lic = card.get("licence") or {}
    lines = [
        f"# Public scorecard: {card['set']}",
        "",
        f"Run `{card['run']}`"
        + (f", with arms from baseline `{card['baseline']}`" if card.get("baseline") else "")
        + f". Git `{card.get('git_sha')}`, configuration `{card.get('configuration_hash')}`, "
        f"public scorer {card['public_scorer_version']}, {card.get('runs')} run(s) per arm.",
        "",
        f"Dataset: {lic.get('title')} ({lic.get('source')}). Licence: {lic.get('licence')}. "
        f"{lic.get('licence_note')} Terms: {lic.get('licence_url')}. "
        f"Attribution: {lic.get('attribution')}.",
        "",
        "Every figure here is descriptive: no public result confirms a hypothesis or decides "
        "whether a change stays.",
        "",
    ]
    if not card["publishable"]:
        lines += ["**Not publishable:** " + "; ".join(card["unpublishable_reasons"]), ""]
    return lines


def _retrieval_md(card: dict) -> list[str]:
    lines = [
        "## Retrieval",
        "",
        card["depth_note"],
        "",
        "| Arm | nDCG@10 | Recall@10 | Recall@100 | Missing | Tool errors | Confidential shown |",
        "|---|---|---|---|---|---|---|",
    ]
    for arm, b in card["arms"].items():
        cells = [
            f"withheld ({_pct(b['missing_share'])} missing)"
            if b[m].get("withheld")
            else _pct(b[m]["mean"]) + _iv(b[m]["interval"])
            for m in RANKING_METRICS
        ]
        lines.append(
            f"| {arm} | "
            + " | ".join(cells)
            + f" | {_pct(b['missing_share'])} | {b['tool_errors']} | "
            + f"{b['confidential_fragments_shown']} |"
        )
    lines += [
        "",
        "## Paired differences",
        "",
        "| New | Reference | Metric | Difference | Queries |",
        "|---|---|---|---|---|",
    ]
    for d in card["differences"]:
        if d.get("withheld"):
            shares = ", ".join(f"{a} {_pct(s)}" for a, s in d["missing_shares"].items())
            lines.append(
                f"| {d['new']} | {d['reference']} | {d['metric']} | "
                f"withheld (missing: {shares}) | - |"
            )
        else:
            lines.append(
                f"| {d['new']} | {d['reference']} | {d['metric']} | "
                f"{_pct(d['difference'])}{_iv(d['interval'])} | {d['queries']} |"
            )
    return lines


def _answering_md(card: dict) -> list[str]:
    lines = [
        f"Sample: {card['sample']} per type (seed `{card['sample_seed']}`), "
        f"{card['questions']} questions.",
        "",
    ]
    for model, arms in card["arms"].items():
        extras = card["extras"].get(model) or {}
        kinds = sorted({k for b in arms.values() for k in b["by_kind"]})
        lines += [
            f"## {model}",
            "",
            "| Arm | Accuracy (answerable) | Paper's metric (answerable) | Null abstention | Citation "
            "| All-evidence recall | Confidential shown |",
            "|---|---|---|---|---|---|---|",
        ]
        for arm, b in arms.items():
            x = extras.get(arm) or {}
            lines.append(
                f"| {arm} | {_rate_cell(b['entitled']['accuracy'])} | "
                f"{_pct(x.get('paper_metric'))} | {_rate_cell(b['unanswerable']['abstention'])} "
                f"| {_pct(b['entitled']['citation'])} | {_pct(x.get('all_evidence_recall'))} | "
                f"{_num(x.get('confidential_fragments_shown'))} |"
            )
        lines += [
            "",
            "### Retrieval recall",
            "",
            "First evidence article in the first retrieval call's top 1, 3 and 5 documents, and "
            "in any call; every other evidence article in any call; and every evidence article.",
            "",
            "| Arm | First call @1 | @3 | @5 | First evidence | Other evidence | All evidence "
            "| Audit candidates, first evidence |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for arm, b in arms.items():
            rc = b["entitled"]["recall"]
            if not rc:
                continue
            x = extras.get(arm) or {}
            lines.append(
                f"| {arm} | {_pct(rc['first_at_1'])} | {_pct(rc['first_at_3'])} | "
                f"{_pct(rc['first_at_5'])} | {_pct(rc['conversation'])} | {_pct(rc['support'])} | "
                f"{_pct(x.get('all_evidence_recall'))} | {_pct(rc['candidate_conversation'])} |"
            )
        a1 = [(arm, extras.get(arm) or {}) for arm in arms if base_arm(arm) == "A1"]
        for arm, x in a1:
            lines += [
                "",
                f"{arm} is long context ({x.get('a1_routing')}). Its evidence was all in context "
                f"for {_pct(x.get('a1_evidence_in_context'))} of answerable questions.",
            ]
        lines += [
            "",
            "### Efficiency",
            "",
            "| Arm | Tokens per correct | Retrieval tokens per correct | Cost per correct "
            "| Latency per correct |",
            "|---|---|---|---|---|",
        ]
        for arm, b in arms.items():
            eff = b["entitled"]["efficiency"]
            lines.append(
                f"| {arm} | {_num(eff.get('tokens_per_correct'))} | "
                f"{_num(eff.get('retrieval_tokens_per_correct'))} | "
                f"{_num(eff.get('cost_per_correct'))} | {_num(eff.get('latency_per_correct'))} |"
            )
        lines += [
            "",
            "### By question type",
            "",
            "| Arm | " + " | ".join(kinds) + " |",
            "|---|" + "---|" * len(kinds),
        ]
        for arm, b in arms.items():
            lines.append(
                f"| {arm} | " + " | ".join(_rate_cell(b["by_kind"].get(k)) for k in kinds) + " |"
            )
        lines += [
            "",
            "### Missing and clusters",
            "",
            "| Arm | Set | Missing | Reasons | Clusters | Design effect |",
            "|---|---|---|---|---|---|",
        ]
        for arm, b in arms.items():
            for metric, label in (
                ("entitled_accuracy", "answerable"),
                ("unanswerable_abstention", "null"),
            ):
                m, c = b["missing"][metric], b["clusters"][metric]
                lines.append(
                    f"| {arm} | {label} | {_pct(m['share'])} | "
                    f"{json.dumps(m['reasons'], sort_keys=True)} | {c['clusters']} | "
                    f"{_num(c['design_effect'])} |"
                )
        lines.append("")
    if card["comparisons"]:
        lines += [
            "## Paired comparisons (descriptive)",
            "",
            "| Model | New | Reference | Set | Difference | Worst case | McNemar flips "
            "(new only, reference only) |",
            "|---|---|---|---|---|---|---|",
        ]
        for c in card["comparisons"]:
            label = "answerable" if c["metric"] == "entitled_accuracy" else "null"
            if c.get("withheld"):
                shares = ", ".join(f"{a} {_pct(s)}" for a, s in c["missing_shares"].items())
                diff = f"withheld (missing: {shares})"
            else:
                diff = _pct(c["difference"]) + _iv(c["interval"])
            manski = c.get("manski")
            worst = _pct(manski.get("worst_case_for_new")) if manski else "-"
            mc = c["mcnemar"]
            lines.append(
                f"| {c['model']} | {c['new']} | {c['reference']} | {label} | {diff} | {worst} | "
                f"{mc['flips_new_only']}, {mc['flips_reference_only']} |"
            )
    return lines


def to_markdown(card: dict) -> str:
    body = _retrieval_md(card) if card["task"] == "retrieval" else _answering_md(card)
    return "\n".join(_header(card) + body).rstrip() + "\n"


__all__ = ["PublicReportError", "build", "comparability_problems", "verify"]
