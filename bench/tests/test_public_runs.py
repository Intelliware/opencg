"""Public runs end to end, offline: prepare -> start -> execute -> report
(add-public-benchmarks D3-D9)."""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from opencg_bench import public, public_report
from opencg_bench.agent import SHARED_INSTRUCTION
from opencg_bench.dataset import PACK_PREFIX
from opencg_bench.preflight import PreflightError
from opencg_bench.prices import CostGateError, load_prices
from opencg_bench.public_run import (
    PUBLIC_CLEAN_PATHS,
    PUBLIC_INSTRUCTION,
    PublicOptions,
    RetrievalRun,
    public_planning,
    retrieval_keys,
    run_answering,
    start_answering,
    start_retrieval,
)
from opencg_bench.results import RunStore
from opencg_bench.runner import CorpusRef, RunError, Runner
from opencg_bench.settings import load_config
from publicfixtures import ARTICLES, QRELS, QUERIES, QUESTIONS, EvidenceModel, PublicStack, body

SEED = "public-test"


def _texts(ref) -> dict[str, str]:
    return {p.stem: p.read_text() for p in sorted((ref.root / "docs").glob("*.md"))}


def _multihop(tmp_path: Path, run_id="m1", stack=None, per_type=None, **opts):
    ref = public.resolve_public("multihop-rag")
    ds = public.load_multihop(ref)
    ds.questions = public.sample(ds.questions, SEED, per_type)
    texts = _texts(ref)
    by_text = {q.question: q for q in ds.questions}
    ranked = {q.question: list(q.needed_docs) for q in ds.questions}
    stack = stack or PublicStack(ref, texts, ranked)
    model = EvidenceModel(
        {t: (q.answer, [d for d in q.needed_docs]) for t, q in by_text.items()},
        {f"mhr-{i + 1:04d}": body(i) for i in range(len(ARTICLES))},
    )
    cfg = load_config()
    cfg["concurrency"] = 4
    cfg["planning"] = public_planning(cfg, "multihop-rag")
    runner = Runner(
        ds,
        CorpusRef(ref.root, ref.label, ref.sources_sha256, True, ref.tree_sha256),
        {},
        cfg,
        load_prices(),
        stack,
        {"gemma": model},
        {"gemma": "gemma4:31b"},
        {"gemma": 131072},
        RunStore(run_id, tmp_path / "results"),
        None,
    )

    def never(started):
        raise AssertionError("a public run must not resolve a pre-registration")

    runner.resolve_prereg = never
    o = PublicOptions(
        arms=opts.pop("arms", ["A0", "A1", "A2", "A3"]),
        models=["gemma"],
        runs=opts.pop("runs", 3),
        per_type=per_type,
        default_per_type=100,
        **({"confirmed": True} | opts),
    )
    return ref, runner, stack, model, o


async def _run_multihop(tmp_path, **kw):
    ref, runner, stack, model, opts = _multihop(tmp_path, **kw)
    man = await start_answering(runner, ref, opts, SEED)
    await run_answering(runner, opts, SEED)
    return ref, runner, stack, model, opts, man


async def test_multihop_run_and_scorecard(tmp_path: Path, prepared, monkeypatch) -> None:
    ledger = tmp_path / "LEDGER.md"
    monkeypatch.setattr("opencg_bench.report.LEDGER", ledger)
    ref, runner, stack, model, opts, man = await _run_multihop(tmp_path)
    assert man["run_type"] == "public" and man["publishable"] is True
    assert man["kinds"] == ["inference", "comparison", "temporal", "unanswerable"]
    assert man["sample"] == "all" and man["sample_seed"] == SEED
    assert "hypotheses.yaml" not in man["inputs"]
    assert set(man["inputs"]) == {"prices.yaml", "config.yaml", "personas.json", "public-sets.json"}
    assert stack.dirty_asked == [PUBLIC_CLEAN_PATHS]
    # every conversation opens with the public instruction, never the Juniper Bay one
    assert model.systems and all(s[0] == PUBLIC_INSTRUCTION for s in model.systems)
    assert "Juniper Bay" not in PUBLIC_INSTRUCTION
    assert PUBLIC_INSTRUCTION.startswith("Answer the question.")
    assert SHARED_INSTRUCTION.startswith("You are an assistant to staff at Juniper Bay")
    records = list(runner.store.records())
    assert {r["identity"] for r in records if r["arm"] == "A0"} == {"-"}
    assert {r["identity"] for r in records if r["arm"] != "A0"} == {"opencg-demo-reader"}
    assert {i for i, _ in stack.calls} == {"opencg-demo-reader"}

    card = public_report.build(runner.store, resamples=200)
    arms = card["arms"]["gemma"]
    assert arms["A3"]["entitled"]["accuracy"]["rate"] == 1.0
    assert arms["A2"]["entitled"]["accuracy"]["rate"] == 1.0
    assert arms["A0"]["entitled"]["accuracy"]["rate"] == 0.0  # closed book abstains here
    assert arms["A3"]["unanswerable"]["abstention"]["rate"] == 1.0
    assert set(arms["A3"]["by_kind"]) == {"inference", "comparison", "temporal"}
    extras = card["extras"]["gemma"]
    assert extras["A3"]["all_evidence_recall"] == 1.0
    assert extras["A3"]["paper_metric"] == 1.0  # answerable questions only
    assert extras["A0"]["paper_metric"] == 0.0
    assert extras["A3"]["confidential_fragments_shown"] == 0
    assert extras["A1"]["a1_routing"].startswith("oracle")
    assert extras["A1"]["a1_evidence_in_context"] == 1.0
    assert arms["A3"]["entitled"]["citation"] == 1.0  # cites its last evidence article
    assert card["publishable"] and card["descriptive"]
    md = (runner.store.dir / "scorecard.md").read_text()
    assert "ODC-BY-1.0" in md and "descriptive" in md and "oracle" in md
    assert "confirmed" not in md
    assert not ledger.exists()
    first = (runner.store.dir / "scorecard.json").read_text()
    public_report.build(runner.store, resamples=200)
    assert (runner.store.dir / "scorecard.json").read_text() == first  # byte for byte


async def test_null_questions_are_unanswerable_and_their_own_clusters(tmp_path, prepared):
    ref = public.resolve_public("multihop-rag")
    ds = public.load_multihop(ref)
    null = next(q for q in ds.questions if q.kind == "unanswerable")
    assert null.near_doc is None and "absent_terms" not in null.expect
    assert ds.cluster_of(null) == null.id
    assert null.a1_divisions == ("business", "sports", "technology")
    answerable = next(q for q in ds.questions if q.kind == "inference")
    assert ds.cluster_of(answerable) == answerable.answer_doc == "mhr-0002"
    assert ds.docs["mhr-0001"].division == "business" and ds.docs["mhr-0001"].origin == "corpus"


async def test_a1_reads_no_pack_and_the_planning_override(tmp_path, prepared):
    ref, runner, stack, model, opts = _multihop(tmp_path, arms=["A1"], runs=1)
    assert runner.cfg["planning"]["tokens_per_conversation"]["A1"]["input"] == 246000
    assert runner.cfg["planning"]["tokens_per_conversation"]["A2"]["input"] == 18000
    await start_answering(runner, ref, opts, SEED)
    assert runner.pack_state == "none" and runner.ds.pack_docs == []


async def test_packs_or_the_corpus_in_the_index_are_refused(tmp_path, prepared):
    ref = public.resolve_public("multihop-rag")
    extra = {(f"{PACK_PREFIX}wealth-public/a.md", "public", "x")}
    live = public.expected_universe(ref) | extra
    stack = PublicStack(ref, _texts(ref), {}, live=live)
    _, runner, _, _, opts = _multihop(tmp_path, stack=stack)
    with pytest.raises(PreflightError, match="outside multihop-rag@t1"):
        await start_answering(runner, ref, opts, SEED)
    assert not runner.store.dir.exists()


async def test_waived_universe_is_unpublishable(tmp_path, prepared):
    ref = public.resolve_public("multihop-rag")
    live = public.expected_universe(ref)
    live = {x for x in live if not x[0].endswith("mhr-0005.md")}
    stack = PublicStack(ref, _texts(ref), {}, live=live)
    _, runner, _, _, opts = _multihop(tmp_path, stack=stack, unpinned_ok=True)
    man = await start_answering(runner, ref, opts, SEED)
    assert man["publishable"] is False and "mhr-0005.md" in man["waived"][0]


async def test_open_mcp_server_and_empty_index_are_refused(tmp_path, prepared):
    ref, runner, stack, _, opts = _multihop(tmp_path)
    stack.status = (200, "")
    with pytest.raises(PreflightError, match="access control is off"):
        await start_answering(runner, ref, opts, SEED)
    ref, runner, stack, _, opts = _multihop(tmp_path, run_id="m2")
    stack.probe_fragments = False
    with pytest.raises(PreflightError, match="no fragment"):
        await start_answering(runner, ref, opts, SEED)


async def test_probe_outage_is_named(tmp_path, prepared):
    ref, runner, stack, _, opts = _multihop(tmp_path)
    first = sorted((q for q in runner.ds.questions if q.answerable), key=lambda q: q.id)[0]
    stack.outage_for.add(first.question)
    with pytest.raises(PreflightError, match="policy_unavailable"):
        await start_answering(runner, ref, opts, SEED)


async def test_cost_gate(tmp_path, prepared):
    ref, runner, stack, _, opts = _multihop(tmp_path, confirmed=False, max_usd=0.0001)
    with pytest.raises(CostGateError):
        await start_answering(runner, ref, opts, SEED)
    assert stack.calls == []  # stopped before any retrieval


async def test_publishable_samples_and_limits(tmp_path, prepared):
    ref, runner, _, _, opts = _multihop(tmp_path, per_type=1)
    man = await start_answering(runner, ref, opts, SEED)
    assert man["sample"] == "1" and man["publishable"] is False  # not the default, not all
    ref, runner, _, _, opts = _multihop(tmp_path, run_id="m2", runs=2)
    assert (await start_answering(runner, ref, opts, SEED))["publishable"] is False
    ref, runner, _, _, opts = _multihop(tmp_path, run_id="m3", limit=1)
    assert (await start_answering(runner, ref, opts, SEED))["publishable"] is False


async def test_resume_refuses_a_changed_sample(tmp_path, prepared):
    ref, runner, _, _, opts = _multihop(tmp_path)
    await start_answering(runner, ref, opts, SEED)
    ref, runner, _, _, opts = _multihop(tmp_path, per_type=1, resume="m1")
    runner.store = RunStore("m1", tmp_path / "results")
    with pytest.raises(RunError, match="sample"):
        await start_answering(runner, ref, opts, SEED)


async def test_stopped_run_counts_not_run_and_withholds(tmp_path, prepared):
    ref, runner, _, _, opts = _multihop(tmp_path, arms=["A2", "A3"], runs=1)
    await start_answering(runner, ref, opts, SEED)
    from opencg_bench.public_run import harness_options
    from opencg_bench.runner import plan

    keys = plan(runner.ds, {}, harness_options(opts), SEED)
    await runner.execute([k for k in keys if k.arm == "A2"], False)  # A3 never ran
    card = public_report.build(runner.store, resamples=50)
    a3 = card["arms"]["gemma"]["A3"]
    assert a3["entitled"]["accuracy"]["withheld"] is True
    assert a3["missing"]["entitled_accuracy"]["reasons"] == {"not_run": 3}
    diff = next(c for c in card["comparisons"] if c["new"] == "A3" and c["reference"] == "A2")
    assert diff["withheld"] is True and diff["difference"] is None
    assert diff["missing_shares"]["A3"] == 1.0
    assert "manski" in diff


async def test_offline_verification(tmp_path, prepared, monkeypatch):
    ref, runner, *_, man = await _run_multihop(tmp_path, arms=["A0"], runs=3)
    monkeypatch.setattr(public_report, "PUBLIC_SCORER_VERSION", "public-2")
    card = public_report.build(runner.store, resamples=50)
    assert card["publishable"] is False
    assert "public-1" in card["unpublishable_reasons"][0]
    assert "public-2" in card["unpublishable_reasons"][0]
    (runner.store.inputs / "prices.yaml").write_text("edited: true\n")
    with pytest.raises(public_report.PublicReportError, match="prices.yaml"):
        public_report.build(runner.store, resamples=50)


async def test_prices_come_from_the_run_folder(tmp_path, prepared, monkeypatch):
    ref, runner, *_ = await _run_multihop(tmp_path, arms=["A0", "A2"], runs=3)
    read = []
    real = public_report.load_prices

    def spy(path=None):
        read.append(path)
        return real(path)

    monkeypatch.setattr(public_report, "load_prices", spy)
    card = public_report.build(runner.store, resamples=50)
    assert read == [runner.store.inputs / "prices.yaml"]
    assert card["arms"]["gemma"]["A2"]["entitled"]["efficiency"]["cost_per_correct"] is not None


async def test_baseline_comparability(tmp_path, prepared):
    ref, a, *_ = await _run_multihop(tmp_path, run_id="a", arms=["A3"], runs=3)
    ref, b, *_ = await _run_multihop(tmp_path, run_id="b", arms=["A2"], runs=3)
    card = public_report.build(a.store, b.store, resamples=50)
    assert card["arm_runs"] == {"A3": "a", "A2": "b"}
    assert any(c["reference"] == "A2" for c in card["comparisons"])
    ref, c, *_ = await _run_multihop(tmp_path, run_id="c", arms=["A2"], runs=3, per_type=1)
    with pytest.raises(public_report.PublicReportError, match="sample"):
        public_report.build(a.store, c.store, resamples=50)
    ref, d, *_ = await _run_multihop(tmp_path, run_id="d", arms=["A2"], runs=3, unpinned_ok=True)
    man = d.store.manifest() | {"publishable": False}
    d.store.write_manifest(man)
    with pytest.raises(public_report.PublicReportError, match="the baseline isn't"):
        public_report.build(a.store, d.store, resamples=50)
    # a model's digest drifting isn't a settings difference
    man = b.store.manifest()
    man["model_settings"]["gemma"]["digest"] = "sha256:w2"
    b.store.write_manifest(man)
    assert public_report.build(a.store, b.store, resamples=50)["baseline"] == "b"


# --- FiQA ----------------------------------------------------------------------------


def _fiqa(tmp_path: Path, run_id="f1", ranked=None, **opts):
    ref = public.resolve_public("fiqa")
    rs = public.load_retrieval(ref)
    texts = _texts(ref)
    stack = PublicStack(ref, texts, ranked or {})
    run = RetrievalRun(stack, rs, RunStore(run_id, tmp_path / "results"), 4)
    o = PublicOptions(
        arms=opts.pop("arms", ["A2", "A3"]),
        models=opts.pop("models", []),
        runs=opts.pop("runs", 1),
        **opts,
    )
    return ref, rs, stack, run, o


async def test_fiqa_run_and_scorecard(tmp_path, prepared):
    # query 1: its passage first; query 2: one relevant at 1, the other at 3
    ranked = {QUERIES["1"]: ["10"], QUERIES["2"]: ["11", "10", "12"]}
    ref, rs, stack, run, opts = _fiqa(tmp_path, ranked=ranked)
    man = await start_retrieval(run, ref, opts)
    assert man["publishable"] is True and man["models"] == [] and man["request"]["top_k"] == 200
    done = await run.execute(retrieval_keys(rs, opts.arms, 1, None), False)
    assert done == 4
    assert all(a["top_k"] == 200 and a["token_budget"] == 1_000_000 for _, a in stack.calls[1:])
    records = list(run.store.records())
    assert all(r["model"] == "-" and "usage" not in r for r in records)
    card = public_report.build(run.store, resamples=50)
    a3 = card["arms"]["A3"]
    want_q2 = (1 + 1 / math.log2(4)) / (1 + 1 / math.log2(3))
    assert a3["ndcg_at_10"]["mean"] == pytest.approx((1 + want_q2) / 2, abs=1e-6)
    assert a3["recall_at_10"]["mean"] == 1.0
    assert card["differences"][0]["difference"] == 0.0
    md = (run.store.dir / "scorecard.md").read_text()
    assert "non-commercial" in md and "200 fragments" in md


async def test_fiqa_refuses_models_and_answering_arms(tmp_path, prepared):
    ref, rs, stack, run, opts = _fiqa(tmp_path, models=["gemma"])
    with pytest.raises(RunError, match="no answering model"):
        await start_retrieval(run, ref, opts)
    ref, rs, stack, run, opts = _fiqa(tmp_path, arms=["A1"])
    with pytest.raises(RunError, match="retrieval only"):
        await start_retrieval(run, ref, opts)


async def test_fiqa_outage_is_missing_and_withheld(tmp_path, prepared):
    ref, rs, stack, run, opts = _fiqa(tmp_path)
    await start_retrieval(run, ref, opts)
    stack.outage_for.add(QUERIES["2"])
    await run.execute(retrieval_keys(rs, opts.arms, 1, None), False)
    a3 = [r for r in run.store.records() if r["arm"] == "A3" and r["question"] == "2"]
    assert a3[0]["outcome"] == "missing" and a3[0]["missing_reason"] == "server_error"
    card = public_report.build(run.store, resamples=50)
    assert card["arms"]["A3"]["ndcg_at_10"]["withheld"] is True  # 1 of 2 missing
    assert "withheld (50.0% missing)" in (run.store.dir / "scorecard.md").read_text()
    assert card["differences"][0]["withheld"] is True
    stack.outage_for.clear()
    assert await run.execute(retrieval_keys(rs, opts.arms, 1, None), True) == 1
    card = public_report.build(run.store, resamples=50)
    assert "withheld" not in card["arms"]["A3"]["ndcg_at_10"]


async def test_fiqa_limit_is_unpublishable(tmp_path, prepared):
    ref, rs, stack, run, opts = _fiqa(tmp_path, limit=1)
    assert (await start_retrieval(run, ref, opts))["publishable"] is False


def test_empty_passage_judgement_kept(prepared):
    rs = public.load_retrieval(public.resolve_public("fiqa"))
    assert rs.qrels == QRELS and [q for q, _ in rs.queries] == ["1", "2"]


def test_prepared_tree_edit_is_refused(prepared):
    ref = public.resolve_public("multihop-rag")
    (ref.root / "docs" / "mhr-0001.md").write_text("edited")
    with pytest.raises(public.PublicSetError, match="changed since"):
        public.resolve_public("multihop-rag")


def test_fixture_questions_cover_every_type():
    assert {k for _, _, k, _ in QUESTIONS} == {
        "inference_query",
        "comparison_query",
        "temporal_query",
        "null_query",
    }


async def test_confidential_fragments_are_reported(tmp_path, prepared):
    ref, runner, stack, _, opts = _multihop(tmp_path, arms=["A2"], unpinned_ok=True)
    stack.extra = [
        {
            "entity_id": "00000000-0000-0000-0000-000000000001",
            "source_uri": f"{PACK_PREFIX}wealth-confidential/fees.md#chunk=0",
            "title": "fees.md (chunk 0)",
            "text": "Confidential fees.",
            "score": 2.0,
            "classification": "confidential:wealth",
        }
    ]
    await start_answering(runner, ref, opts, SEED)
    await run_answering(runner, opts, SEED)
    card = public_report.build(runner.store, resamples=50)
    shown = card["extras"]["gemma"]["A2"]["confidential_fragments_shown"]
    assert shown == 3 * len(runner.ds.questions)  # one per conversation, three runs
    assert "| A2 |" in (runner.store.dir / "scorecard.md").read_text()


async def test_a_different_tree_stops_the_report(tmp_path, prepared):
    ref, runner, *_ = await _run_multihop(tmp_path, arms=["A0"], runs=3)
    man = runner.store.manifest() | {"set_tree_sha256": "0" * 64}
    runner.store.write_manifest(man)
    with pytest.raises(public_report.PublicReportError, match="tree hash differs"):
        public_report.build(runner.store, resamples=50)


async def test_resume_refuses_changed_inputs(tmp_path, prepared, monkeypatch):
    import opencg_bench.public_run as pr

    copy = tmp_path / "public-sets.json"
    copy.write_text("{}\n")
    monkeypatch.setitem(pr.PUBLIC_INPUT_FILES, "public-sets.json", copy)
    ref, runner, _, _, opts = _multihop(tmp_path, arms=["A0"])
    await start_answering(runner, ref, opts, SEED)
    copy.write_text('{"edited": true}\n')
    ref, runner, _, _, opts = _multihop(tmp_path, arms=["A0"], resume="m1")
    with pytest.raises(RunError, match="inputs"):
        await start_answering(runner, ref, opts, SEED)


async def test_baseline_with_another_run_count(tmp_path, prepared):
    ref, a, *_ = await _run_multihop(tmp_path, run_id="a", arms=["A3"], runs=3)
    ref, b, *_ = await _run_multihop(tmp_path, run_id="b", arms=["A2"], runs=4)
    card = public_report.build(a.store, b.store, resamples=50)
    a2 = card["arms"]["gemma"]["A2"]
    assert a2["missing"]["entitled_accuracy"]["share"] == 0.0  # planned from its own 4 runs
    assert "withheld" not in a2["entitled"]["accuracy"]


async def test_fiqa_later_row_against_a_baseline_a3(tmp_path, prepared):
    ranked = {QUERIES["1"]: ["10"], QUERIES["2"]: ["11", "12"]}
    ref, rs, stack, base, opts = _fiqa(tmp_path, run_id="b", arms=["A3"], ranked=ranked)
    await start_retrieval(base, ref, opts)
    await base.execute(retrieval_keys(rs, opts.arms, 1, None), False)
    ref, rs, stack, new, opts = _fiqa(tmp_path, run_id="n", arms=["A4-x"], ranked=ranked)
    await start_retrieval(new, ref, opts)
    await new.execute(retrieval_keys(rs, opts.arms, 1, None), False)
    card = public_report.build(new.store, base.store, resamples=50)
    diff = [d for d in card["differences"] if d["new"] == "A4-x" and d["reference"] == "A3"]
    assert len(diff) == 3 and diff[0]["difference"] == 0.0


def test_sample_needs_one_per_type(prepared):
    ds = public.load_multihop(public.resolve_public("multihop-rag"))
    with pytest.raises(public.PublicSetError, match="at least one"):
        public.sample(ds.questions, SEED, 0)
    assert len(public.sample(ds.questions, SEED, 1)) == 4
