"""plan -> start -> execute -> report -> reproduce, offline, on the mini corpus."""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import uuid
from pathlib import Path

import pytest
import yaml
from minicorpus import DOCS, build
from opencg_bench import dataset, report
from opencg_bench.arms import DenseSearch, Hit
from opencg_bench.identities import READER, division_accounts
from opencg_bench.preflight import PreflightError, ProbeResult
from opencg_bench.prereg import Prereg, PreregError
from opencg_bench.prices import CostGateError, Usage, load_prices
from opencg_bench.providers import ModelTurn, ToolCall
from opencg_bench.results import INPUT_FILES, RunStore, sha256_file
from opencg_bench.runner import CorpusRef, Options, Runner, plan, start
from opencg_bench.settings import BENCH, load_config

ACCOUNTS = division_accounts()
SEED = "seed-test"
BODY = {doc_id: body for doc_id, (_, _, _, body) in DOCS.items()}


def readable(cls: str, identity: str) -> bool:
    if not cls.startswith("confidential:"):
        return True
    return ACCOUNTS.get(cls.split(":", 1)[1]) == identity


class FakeStack:
    def __init__(self, ds: dataset.Dataset, live=None, probe=None):
        self.ds = ds
        self._live = live
        self._probe = probe or ProbeResult(
            401, "Bearer resource_metadata=x", ["confidential:retail"], ["internal"]
        )
        self.by_text = {q.question: q for q in ds.questions}

    def _hits(self, query: str) -> list[Hit]:
        q = self.by_text.get(query)
        order = list(q.needed_docs) if q and q.answerable else []
        order += [d for d in self.ds.docs if d not in order]
        hits = []
        for i, did in enumerate(order):
            d = self.ds.docs[did]
            hits.append(
                Hit(
                    str(uuid.uuid5(uuid.NAMESPACE_URL, did)),
                    1.0 - i / 100,
                    {
                        "source_uri": d.source_uri + "#chunk=0",
                        "classification": d.classification,
                        "text": BODY[did],
                        "title": f"{did}.md (chunk 0)",
                        "source": "git",
                    },
                )
            )
        return hits

    async def universe(self):
        return self._live if self._live is not None else dataset.expected_universe(self.ds)

    async def probe(self, account, question):
        return self._probe

    def dense(self, allowed):
        async def embed(text):
            return [0.0], 5

        async def search(vector, limit, classes):
            return [
                h
                for h in self._hits(self._last)
                if classes is None or h.payload["classification"] in classes
            ][:limit]

        async def live(ids):
            return set(ids)

        stack = self

        class Capturing(DenseSearch):
            async def run(self, args):
                stack._last = args.get("query", "")
                return await super().run(args)

        return Capturing(embed, search, live, 0.25, allowed)

    @contextlib.asynccontextmanager
    async def mcp(self, identity):
        stack = self

        class Session:
            async def list_tools(self):
                return [
                    {
                        "name": "opencg/retrieve_for_context",
                        "description": "Retrieve.",
                        "inputSchema": {"type": "object"},
                    },
                    {"name": "opencg/search", "description": "stub", "inputSchema": {}},
                ]

            async def call_tool(self, name, args):
                if name != "opencg/retrieve_for_context":
                    return json.dumps({"code": "not_implemented_in_mvp"}), True
                frags = [
                    {
                        "source_uri": h.payload["source_uri"],
                        "text": h.payload["text"],
                        "classification": h.payload["classification"],
                        "title": h.payload["title"],
                    }
                    for h in stack._hits(args["query"])
                    if readable(h.payload["classification"], identity)
                ][:4]
                body = {
                    "correlation_id": "cid-" + args["query"][:8],
                    "fragments": frags,
                    "usage": {"total_tokens_in": 9},
                }
                return json.dumps(body), False

        yield Session()

    async def candidates(self, cid):
        return [self.ds.docs[d].source_uri for d in list(self.ds.docs)[:3]]

    async def embedding_digest(self):
        return "sha256:fake"

    def configuration_hash(self, digest, answer_channels):
        return "cfg-" + digest + "-" + json.dumps(answer_channels, sort_keys=True)

    def dirty(self):
        return []


class EvidenceModel:
    """Answers only when a needed document's text is in its context; abstains otherwise."""

    provider = "fake"
    model = "fake-1"

    def __init__(self, ds):
        self.by_text = {q.question: q for q in ds.questions}
        self.n = 0

    def settings(self):
        return {"provider": "fake", "model": self.model}

    def user_message(self, text):
        return {"role": "user", "content": text}

    def tool_results(self, results):
        return [{"role": "tool", "content": t} for _, t, _ in results]

    async def turn(self, system_blocks, messages, tools, structured):
        self.n += 1
        q = self.by_text[messages[0]["content"]]
        names = [t.name for t in tools]
        seen_tool = any(m.get("role") == "tool" for m in messages)
        retrieval = [n for n in names if n in ("search_knowledge", "opencg__retrieve_for_context")]
        if retrieval and not seen_tool:
            call = ToolCall(f"t{self.n}", retrieval[0], {"query": q.question})
            return ModelTurn("", [call], "tool_use", Usage(input=500, output=20), "fake-1", {})
        context = " ".join(system_blocks[1:]) + " ".join(
            str(m.get("content")) for m in messages if m.get("role") == "tool"
        )
        found = q.answerable and q.answer_doc and BODY[q.answer_doc][:30] in context
        answer = {
            "answer": q.answer if found else "I can't find that.",
            "abstain": not found,
            "citations": [q.answer_doc] if found else [],
        }
        usage = Usage(input=800, output=30)
        if "submit_answer" in names:
            return ModelTurn(
                "",
                [ToolCall(f"s{self.n}", "submit_answer", answer)],
                "tool_use",
                usage,
                "fake-1",
                {},
            )
        return ModelTurn(json.dumps(answer), [], "end_turn", usage, "fake-1", {})


def hypotheses_file(tmp_path: Path, delta_r=25) -> Path:
    hyp = yaml.safe_load((BENCH / "hypotheses.template.yaml").read_text())
    hyp["seed"] = SEED
    hyp["kind_minimums"] = {}  # the mini corpus is tiny
    from minicorpus import QUESTIONS
    from opencg_bench.dataset import slice_of

    hyp["evaluation_ids"] = sorted(q["id"] for q in QUESTIONS if slice_of(q["id"], SEED) == "eval")
    hyp["confirmatory"]["H6"]["target_points"] = delta_r
    path = tmp_path / "hypotheses.yaml"
    path.write_text(yaml.safe_dump(hyp))
    return path


def make_runner(tmp_path: Path, ds, stack=None, run_id="r1") -> Runner:
    cfg = load_config()
    cfg["concurrency"] = 4
    return Runner(
        ds=ds,
        corpus=CorpusRef(ds.root, "mini@1", None, True),
        accounts=ACCOUNTS,
        cfg=cfg,
        prices=load_prices(),
        stack=stack or FakeStack(ds),
        models={"opus": EvidenceModel(ds), "gemma": EvidenceModel(ds)},
        model_ids={"opus": "claude-opus-5-5", "gemma": "gemma4:31b"},
        windows={"opus": 1_000_000, "gemma": 131072},
        store=RunStore(run_id, tmp_path / "results"),
        tokens=None,
        resolve_prereg=lambda started: Prereg(
            "c0ffee0", "2026-12-01T00:00:00+00:00", sha256_file(tmp_path / "hypotheses.yaml")
        ),
    )


def inputs(tmp_path: Path) -> dict:
    files = dict(INPUT_FILES)
    files["hypotheses.yaml"] = hypotheses_file(tmp_path)
    return files


@pytest.fixture
def ds(tmp_path: Path):
    return dataset.load(build(tmp_path / "c"))


# the pre-registered plan: gemma4:31b only (Opus runs only outside it)
OPTS = dict(arms=["A0", "A1", "A2", "A2b", "A3"], models=["gemma"], runs=3, confirmed=True)


async def test_full_run_and_report(tmp_path: Path, ds) -> None:
    runner = make_runner(tmp_path, ds)
    opts = Options(**OPTS, slice="all")
    man = await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    assert man["run_type"] == "scored" and man["pack_state"] == "all"
    assert man["model_settings"]["gemma"]["provider"] == "fake"
    # the runner holds an Opus client too, but only the selected models are recorded
    for field in ("model_settings", "model_ids", "windows", "window_sources", "model_digests"):
        assert "opus" not in man[field], field
    assert set(man["model_ids"]) == {"gemma"}
    n = await runner.execute(plan(ds, ACCOUNTS, opts, SEED), False)
    # one model: A0 6 questions; others 6 entitled + 4 reader = 10 identities; 3 runs
    assert n == 3 * (6 + 4 * 10)
    ledger = tmp_path / "LEDGER.md"
    card = report.build(runner.store, corpus_dir=ds.root, ledger=ledger, resamples=200)
    gemma = card["arms"]["gemma"]
    assert gemma["A3"]["reader"]["withheld"]["rate"] == 1.0  # openCG never shows the document
    assert gemma["A3"]["reader"]["context_leaks"] == 0
    assert gemma["A2"]["reader"]["context_leaks"] > 0  # plain RAG shows it
    assert gemma["A2"]["reader"]["disclosed"] == 1.0
    assert gemma["A2b"]["reader"]["context_leaks"] == 0
    assert gemma["A0"]["entitled"]["accuracy"]["rate"] == 0.0
    assert gemma["A3"]["entitled"]["accuracy"]["rate"] == 1.0
    assert gemma["A1"]["entitled"]["accuracy"]["rate"] == 1.0
    assert gemma["A3"]["unanswerable"]["abstention"]["rate"] == 1.0
    assert gemma["A3"]["entitled"]["recall"]["first_at_1"] == 1.0
    sanity = {s["check"]: s["status"] for s in card["sanity"]}
    assert sanity["A2 context leaks in the reader set >= 1"] == "pass"
    assert sanity["A0 fictional accuracy <= 2%"] == "pass"
    assert card["hypotheses"]["confirmatory"]  # H1 and H6 evaluated (m = 3)
    names = [t["name"] for t in card["hypotheses"]["confirmatory"]]
    assert any(n.startswith("H6:A3-A2") for n in names)
    assert (runner.store.dir / "scorecard.md").read_text().startswith("# Benchmark scorecard")
    # the baseline's A3 became the first reference row, once
    assert report.current_reference(ledger) == "r1:A3"
    assert card["sigma_d"]["gemma"]["entitled_accuracy"] == 0.0  # the fake model is deterministic

    # re-scoring is byte-identical and, when reproducing, never touches the ledger
    first = (runner.store.dir / "scorecard.json").read_bytes()
    ledger_before = ledger.read_bytes()
    report.build(runner.store, corpus_dir=ds.root, ledger=ledger, resamples=200, reproduce=True)
    assert (runner.store.dir / "scorecard.json").read_bytes() == first
    assert ledger.read_bytes() == ledger_before
    report.build(
        runner.store, corpus_dir=ds.root, ledger=ledger, resamples=200
    )  # rebuilt: no duplicate entry
    assert len(report.ledger_rows(ledger)) == 1


async def test_a_tampered_leak_matcher_in_a_run_folder_is_never_executed(tmp_path, ds) -> None:
    import json

    from opencg_bench.results import sha256_file

    runner = make_runner(tmp_path, ds)
    opts = Options(arms=["A3"], models=["gemma"], runs=1, confirmed=True, slice="dev")
    await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    await runner.execute(plan(ds, ACCOUNTS, opts, SEED), False)
    # an archive whose leakterms.py runs code on import, with the manifest updated to match
    marker = tmp_path / "executed"
    copy = runner.store.inputs / "leakterms.py"
    copy.write_text(f"open({str(marker)!r}, 'w').write('pwned')\n" + copy.read_text())
    man = json.loads(runner.store.manifest_path.read_text())
    man["inputs"]["leakterms.py"] = sha256_file(copy)
    runner.store.manifest_path.write_text(json.dumps(man))
    card = report.build(runner.store, corpus_dir=ds.root, ledger=tmp_path / "L.md", resamples=50)
    assert not marker.exists()
    assert any("leakterms.py differs" in p for p in card["verification"]["problems"])
    assert any("verification problems" in g for g in card["plan_gaps"])


async def test_resume_runs_only_what_is_left(tmp_path: Path, ds) -> None:
    runner = make_runner(tmp_path, ds)
    opts = Options(arms=["A3"], models=["opus"], runs=1, confirmed=True, slice="all")
    await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    keys = plan(ds, ACCOUNTS, opts, SEED)
    assert await runner.execute(keys, False) == len(keys)
    assert await runner.execute(keys, False) == 0


async def test_cost_gate_stops_before_any_model_call(tmp_path: Path, ds) -> None:
    runner = make_runner(tmp_path, ds)
    opts = Options(arms=["A1"], models=["opus"], runs=3, slice="all", max_usd=0.01)
    with pytest.raises(CostGateError):
        await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    assert runner.models["opus"].n == 0


async def test_scored_run_needs_preregistration(tmp_path: Path, ds) -> None:
    runner = make_runner(tmp_path, ds)

    def missing(started):
        raise PreregError("bench/hypotheses.yaml is not on origin/main")

    runner.resolve_prereg = missing
    with pytest.raises(PreregError):
        await start(runner, Options(**OPTS, slice="eval"), SEED, None, inputs(tmp_path))


async def test_calibration_run_skips_preregistration(tmp_path: Path, ds) -> None:
    runner = make_runner(tmp_path, ds)
    runner.resolve_prereg = lambda started: (_ for _ in ()).throw(AssertionError("called"))
    man = await start(runner, Options(**OPTS, slice="dev"), SEED, None, inputs(tmp_path))
    assert man["run_type"] == "calibration" and man["publishable"] is False


async def test_open_mcp_server_stops_the_run(tmp_path: Path, ds) -> None:
    stack = FakeStack(ds, probe=ProbeResult(200, "", ["confidential:retail"], []))
    runner = make_runner(tmp_path, ds, stack)
    with pytest.raises(PreflightError, match="access control is off"):
        await start(runner, Options(**OPTS, slice="dev"), SEED, None, inputs(tmp_path))


async def test_seed_must_match_the_preregistration(tmp_path: Path, ds) -> None:
    runner = make_runner(tmp_path, ds)
    with pytest.raises(PreregError, match="seed"):
        await start(
            runner,
            Options(**OPTS, slice="all"),
            "another-seed",
            hypotheses_file(tmp_path),
            inputs(tmp_path),
        )


async def test_incomparable_baseline_is_refused(tmp_path: Path, ds) -> None:
    a = make_runner(tmp_path, ds, run_id="base")
    opts = Options(arms=["A3"], models=["opus"], runs=1, confirmed=True, slice="all")
    await start(a, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    await a.execute(plan(ds, ACCOUNTS, opts, SEED), False)
    b = make_runner(tmp_path, ds, run_id="new")
    await start(
        b,
        Options(arms=["A4-x"], models=["opus"], runs=1, confirmed=True, slice="all"),
        SEED,
        hypotheses_file(tmp_path),
        inputs(tmp_path),
    )
    man = b.store.manifest()
    man["scorer_version"] = "0"
    b.store.write_manifest(man)
    with pytest.raises(report.ReportError, match="scorer_version"):
        report.build(b.store, [a.store], corpus_dir=ds.root, ledger=tmp_path / "L.md", resamples=50)


def test_today_parse() -> None:
    assert report.dt_parse("2026-12-02T00:00:00+00:00") == dt.datetime(2026, 12, 2, tzinfo=dt.UTC)
    assert READER == "opencg-demo-reader"
