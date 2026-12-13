"""Running the benchmark: plan, preflight, pre-registration, conversations (D2-D5, D9-D11).

The stack and the model clients are injected, so the whole run can be exercised
offline with fakes; `cli.py` wires the live ones.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import hashlib
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from opencg_bench import SCORER_VERSION, settings
from opencg_bench.agent import (
    FINAL_MODES,
    SHARED_INSTRUCTION,
    Tools,
    run_conversation,
    transient_reason,
)
from opencg_bench.arms import (
    BASE_ARMS,
    DenseSearch,
    a2b_classes,
    base_arm,
    build_a1_context,
    dense_tools,
    identity_division,
    mcp_tools,
    question_divisions,
)
from opencg_bench.corpus_tree import tree_problem, tree_sha256
from opencg_bench.dataset import Dataset, evaluations, slice_of
from opencg_bench.preflight import PreflightError, ProbeResult, run_checks, run_type
from opencg_bench.prereg import Prereg, PreregError, resolve_at_run_start
from opencg_bench.prices import CostGateError, Estimate, check_cost_gate, estimate
from opencg_bench.providers import SUBMIT_ANSWER, ModelClient
from opencg_bench.results import Key, RunStore
from opencg_bench.settings import DEMO, load_yaml, plan_models

KINDS_ALL = ("lookup", "calculation", "unanswerable", "supersession", "synonym", "multi_hop")


class RunError(RuntimeError):
    pass


class Stack(Protocol):
    async def universe(self) -> set[tuple[str, str, str]]: ...

    async def probe(self, division_account: str, question: str) -> ProbeResult: ...

    def dense(self, allowed_classes: list[str] | None) -> DenseSearch: ...

    def mcp(self, identity: str) -> contextlib.AbstractAsyncContextManager: ...

    async def candidates(self, correlation_id: str) -> list[str]: ...

    async def embedding_digest(self) -> str: ...

    def configuration_hash(self, embedding_digest: str, answer_channels: dict) -> str: ...

    def dirty(self) -> list[str]: ...


@dataclass
class Options:
    arms: list[str]
    models: list[str]
    runs: int = 3
    kinds: list[str] = field(default_factory=lambda: list(KINDS_ALL))
    slice: str = "all"
    limit: int | None = None
    resume: str | None = None
    retry_missing: bool = False
    unpinned_ok: bool = False
    confirmed: bool = False
    max_usd: float | None = None


@dataclass
class CorpusRef:
    root: Path
    label: str
    sha256: str | None
    pinned: bool
    tree_sha256: str | None = None  # the unpacked files' hash (corpus_tree)


def resolve_corpus(spec: str | None, corpus_dir: str | None) -> CorpusRef:
    """A pinned release already downloaded and verified by `make demo-seed CORPUS=...`, or a
    local checkout (CORPUS_DIR), which is never pinned."""
    if corpus_dir:
        return CorpusRef(Path(corpus_dir).expanduser().resolve(), "local", None, False)
    manifest = json.loads((DEMO / "corpora.json").read_text())
    name, _, version = (spec or "juniper-bay").partition("@")
    if name not in manifest:
        raise RunError(f"unknown corpus {name}")
    version = version or manifest[name]["latest"]
    pinned = manifest[name]["versions"].get(version)
    if pinned is None:
        raise RunError(f"{name}@{version} is not pinned in demo/corpora.json")
    root = settings.CORPUS_CACHE / f"{name}-{version}"
    marker = root / ".verified-sha256"
    if not marker.is_file() or marker.read_text().strip() != pinned["sha256"]:
        raise RunError(
            f"{name}@{version} isn't downloaded and verified in demo/.corpus; run "
            f"`make demo-seed CORPUS={name}@{version}` first"
        )
    problem = tree_problem(root)
    if problem:
        raise RunError(
            f"{name}@{version} in demo/.corpus can't be trusted: {problem}; run "
            f"`make demo-seed CORPUS={name}@{version}` again"
        )
    return CorpusRef(root, f"{name}@{version}", pinned["sha256"], True, tree_sha256(root))


def instruction_sha256() -> str:
    return hashlib.sha256(SHARED_INSTRUCTION.encode()).hexdigest()


def answer_tool_sha256() -> str:
    """The `submit_answer` tool as every arm offers it: its description carries the
    closed-book permission, so it is pinned like the instruction (D4)."""
    tool = {
        "name": SUBMIT_ANSWER.name,
        "description": SUBMIT_ANSWER.description,
        "input_schema": SUBMIT_ANSWER.input_schema,
        "strict": SUBMIT_ANSWER.strict,
    }
    return hashlib.sha256(json.dumps(tool, sort_keys=True).encode()).hexdigest()


def final_answer_mode(cfg: dict) -> str:
    """Every arm's final-answer channel, `final_answer` in bench/config.yaml (D4)."""
    if "retrieval_final_answer" in cfg:
        raise RunError("bench/config.yaml: retrieval_final_answer is now final_answer")
    mode = str(cfg.get("final_answer", "tool"))
    if mode not in FINAL_MODES:
        raise RunError(
            f"bench/config.yaml: final_answer must be {' or '.join(FINAL_MODES)}, not {mode!r}"
        )
    return mode


def answer_channels(cfg: dict) -> dict[str, str]:
    """How each arm's final answer arrives, recorded in the manifest and covered by the
    configuration hash and the comparability check (D4, D15). A run from before A0 and
    A1 ended with `submit_answer` records none."""
    channel = "submit_answer" if final_answer_mode(cfg) == "tool" else "structured output"
    return {arm: channel for arm in BASE_ARMS}


def plan(ds: Dataset, accounts: dict[str, str], opts: Options, seed: str) -> list[Key]:
    """Conversation keys: one per (question, identity) per arm, model and run; A0 is asked
    once per question (identity "-")."""
    chosen: list[str] = []
    per_kind: dict[str, int] = {}
    for q in sorted(ds.questions, key=lambda q: q.id):
        if q.kind not in opts.kinds:
            continue
        if opts.slice != "all" and slice_of(q.id, seed) != opts.slice:
            continue
        if opts.limit is not None and per_kind.get(q.kind, 0) >= opts.limit:
            continue
        per_kind[q.kind] = per_kind.get(q.kind, 0) + 1
        chosen.append(q.id)
    keep = set(chosen)
    pairs = sorted(
        {(e.question, e.identity) for e in evaluations(ds, accounts) if e.question in keep}
    )
    keys: list[Key] = []
    for model in opts.models:
        for arm in opts.arms:
            for run in range(1, opts.runs + 1):
                if base_arm(arm) == "A0":
                    keys += [Key(q, "-", arm, model, run) for q in chosen]
                else:
                    keys += [Key(q, ident, arm, model, run) for q, ident in pairs]
    return keys


@dataclass
class Runner:
    ds: Dataset
    corpus: CorpusRef
    accounts: dict[str, str]
    cfg: dict
    prices: dict
    stack: Stack
    models: dict[str, ModelClient]  # model key -> client
    model_ids: dict[str, str]  # model key -> model ID for pricing
    windows: dict[str, int]  # model key -> context window for A1
    store: RunStore
    tokens: object  # identities.TokenCache
    now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC)
    resolve_prereg: Callable[[dt.datetime], Prereg] = resolve_at_run_start
    window_sources: dict[str, str] = field(default_factory=dict)
    digests: dict[str, str | None] = field(default_factory=dict)
    # Called after the cost gate and before the preflight: model setup (metadata calls)
    # and the one-time secret reads, which shouldn't happen for a run the gate stops.
    prepare: Callable[[], Awaitable[None]] | None = None
    # The live pack state from the preflight ("all" or "none"); A1 follows it (D2).
    pack_state: str = "all"
    # This session's estimate, set by start(): on RESUME, only the conversations left.
    session_estimate: Estimate | None = None
    # The live server's `retrieve_for_context` input schema, read at start: A2's tool
    # offers it word for word and treats `filters` as that build does (D3).
    retrieval_schema: dict | None = None
    # The first system block of every conversation; a public set sets its own
    # (add-public-benchmarks D4).
    instruction: str = SHARED_INSTRUCTION

    async def _conversation(self, key: Key, attempt: int) -> dict:
        q = next(x for x in self.ds.questions if x.id == key.question)
        client = self.models[key.model]
        arm = base_arm(key.arm)
        division = identity_division(key.identity, self.accounts)
        system = [self.instruction]
        tools: Tools | None = None
        a1_record = None
        final_mode = final_answer_mode(self.cfg)
        started = self.now().isoformat()

        async def converse() -> dict:
            res = await run_conversation(
                client,
                system_blocks=system,
                question=q.question,
                tools=tools,
                call_limit=int(self.cfg["call_limit"]),
                final_mode=final_mode,
            )
            return res.to_dict()

        body: dict | None = None
        try:
            if arm == "A1":
                ctx = build_a1_context(
                    self.ds,
                    q,
                    division,
                    self.windows[key.model],
                    int(self.cfg.get("a1_reserve_tokens", 16000)),
                    include_packs=self.pack_state != "none",
                )
                system = [self.instruction, ctx.text]
                a1_record = ctx.record()
                body = await converse()
            elif arm in ("A2", "A2b"):
                search = self.stack.dense(a2b_classes(division) if arm == "A2b" else None)
                tools = dense_tools(search, self.retrieval_schema)
                body = await converse()
            elif arm == "A3":
                async with self.stack.mcp(key.identity) as session:
                    listed = await session.list_tools()
                    tools = mcp_tools(listed, session.call_tool, self.stack.candidates)
                    body = await converse()
            else:
                body = await converse()
        except Exception as exc:
            reason = transient_reason(exc)
            if reason is None:
                raise  # a bug, not a passing failure: fail the run
            if body is None:  # e.g. the MCP session couldn't open: nothing was spent yet
                body = {
                    "outcome": "missing",
                    "missing_reason": reason,
                    "answer": None,
                    "tool_calls": [],
                    "usage": {},
                    "model_ids": [],
                    "turns": 0,
                    "latency_s": 0.0,
                    "error": type(exc).__name__,
                }
            # else: the session failed while closing; the conversation's result stands
        return {
            "question": key.question,
            "identity": key.identity,
            "arm": key.arm,
            "model": key.model,
            "run": key.run,
            "attempt": attempt,
            "started": started,
            "a1": a1_record,
            **body,
        }

    async def execute(self, keys: list[Key], retry_missing: bool) -> int:
        done = self.store.latest()
        todo = self.store.todo(keys, retry_missing)

        questions = {q.id: q for q in self.ds.questions}

        def prefix(k: Key) -> tuple:
            """The prompt-cache prefix group: A1's documents depend on the question's
            divisions and the identity, and are the same in every run."""
            return (
                k.model,
                k.arm,
                tuple(question_divisions(self.ds, questions[k.question])),
                k.identity,
            )

        # Same prefix together, runs adjacent, so the one-hour cache stays warm (D9).
        todo.sort(key=lambda k: (*prefix(k), k.run, k.question))
        sem = asyncio.Semaphore(int(self.cfg.get("concurrency", 8)))

        async def one(k: Key) -> None:
            async with sem:
                attempt = int(done[k].get("attempt", 1)) + 1 if k in done else 1
                self.store.append(await self._conversation(k, attempt))

        groups: dict[tuple, list[Key]] = {}
        others: list[Key] = []
        for k in todo:
            if base_arm(k.arm) == "A1":
                groups.setdefault(prefix(k), []).append(k)
            else:
                others.append(k)

        # Phase 1: everything but A1, in parallel. A non-transient error fails the run: the
        # task group cancels the rest.
        async with asyncio.TaskGroup() as tg:
            for k in others:
                tg.create_task(one(k))

        # Phase 2: A1, one prompt-cache prefix at a time, so no other work can push a warm
        # prefix's conversations past the cache's one-hour lifetime (D9). Each group is
        # warmed by one conversation, then drained in parallel before the next starts.
        for keys in groups.values():
            await one(keys[0])
            async with asyncio.TaskGroup() as tg:
                for k in keys[1:]:
                    tg.create_task(one(k))
        return len(todo)


def probe_question(ds: Dataset) -> tuple[str, str]:
    """The fixed access-control probe: the first answerable question with a confidential
    answering document, and that document's division."""
    for q in sorted(ds.questions, key=lambda q: q.id):
        if q.answerable and q.answer_doc in ds.docs and ds.docs[q.answer_doc].confidential:
            return q.question, ds.docs[q.answer_doc].division
    raise RunError("no question with a confidential answering document for the probe")


async def start(
    runner: Runner,
    opts: Options,
    seed: str,
    hypotheses_path: Path | None = None,
    input_files: dict[str, Path] | None = None,
) -> dict:
    """Plan, gate, preflight, pre-register, write the manifest. Returns the manifest.

    A resumed run keeps its own options, inputs, pre-registration and publishable flag:
    it must match them exactly, and the stack must be the same one (D10).
    """
    from opencg_bench.arms import is_valid_arm

    for label, values in (("arm", opts.arms), ("model", opts.models)):
        repeated = sorted({v for v in values if values.count(v) > 1})
        if repeated:
            raise RunError(f"repeated {label}(s): {', '.join(repeated)}")
    unknown = [a for a in opts.arms if not is_valid_arm(a)]
    if unknown:
        raise RunError(
            f"unknown arm(s) {', '.join(unknown)}: use A0, A1, A2, A2b, A3, "
            "or A4 onward (A4-<label>)"
        )
    # from bench/config.yaml, since the CLI sets up the model clients only after this
    # check (the cost gate comes first), and fail-safe: only an Anthropic model is known
    # to honour structured output, so a misspelt provider (set up as Ollama) is refused
    # too; a client already held is checked as well
    ignores_format = [
        m
        for m in opts.models
        if runner.cfg.get("models", {}).get(m, {}).get("provider") != "anthropic"
        or getattr(runner.models.get(m), "provider", None) == "ollama-cloud"
    ]
    if final_answer_mode(runner.cfg) == "structured" and ignores_format:
        raise RunError(
            "bench/config.yaml: final_answer: structured can't be used with "
            f"{', '.join(ignores_format)}: Ollama Cloud ignores `format` (task 3.1), and only "
            "an Anthropic model is known to honour it; use tool"
        )
    previous = None
    if opts.resume:
        if not runner.store.manifest_path.is_file():
            raise RunError(f"there is no run {runner.store.run_id} to resume")
        previous = runner.store.manifest()
        conflicts = [
            f"{k}: {getattr(opts, k)!r}, the run has {previous.get(k)!r}"
            for k in RESUME_OPTIONS
            if getattr(opts, k) != previous.get(k)
        ]
        if str(seed) != str(previous.get("seed")):
            conflicts.append(f"seed: {seed!r}, the run has {previous.get('seed')!r}")
        if conflicts:
            raise RunError(
                "a resumed run keeps its own options; these differ: " + "; ".join(conflicts)
            )
    keys = plan(runner.ds, runner.accounts, opts, seed)
    counts: dict[tuple[str, str], int] = {}
    pending = runner.store.todo(keys, opts.retry_missing) if opts.resume else keys
    for k in pending:
        counts[(k.model, base_arm(k.arm))] = counts.get((k.model, base_arm(k.arm)), 0) + 1
    est = estimate(
        counts,
        runner.cfg["planning"],
        runner.prices,
        runner.model_ids,
        int(runner.cfg.get("concurrency", 8)),
    )
    runner.session_estimate = est
    max_usd = opts.max_usd if opts.max_usd is not None else float(runner.cfg.get("max_usd", 50))
    check_cost_gate(est, max_usd, opts.confirmed)
    if runner.prepare is not None:
        await runner.prepare()

    kind = run_type(opts.slice)
    started = runner.now()
    prereg = None
    minimums: dict | None = {}  # calibration runs while the corpus is still being written
    if kind == "scored":
        if previous is None:  # a resumed run keeps the pre-registration it started with
            prereg = runner.resolve_prereg(started)
        hyp = load_yaml(hypotheses_path) if hypotheses_path and hypotheses_path.is_file() else {}
        if str(hyp.get("seed")) != str(seed):
            raise PreregError("bench/hypotheses.yaml's seed differs from config split_seed")
        minimums = hyp.get("kind_minimums")  # pre-registered; None means the dataset defaults
        problems = evaluation_set_problems(hyp, runner.ds, seed)
        if problems:
            raise PreregError("; ".join(problems))

    q_text, q_div = probe_question(runner.ds)
    probe = await runner.stack.probe(runner.accounts[q_div], q_text)
    pf = run_checks(
        ds=runner.ds,
        live=await runner.stack.universe(),
        probe=probe,
        probe_division=q_div,
        dirty=runner.stack.dirty(),
        unpinned_ok=opts.unpinned_ok,
        corpus_pinned=runner.corpus.pinned,
        minimums=minimums,
    )
    digest = await runner.stack.embedding_digest()
    if any(base_arm(a) in ("A2", "A2b", "A3") for a in opts.arms):
        # Read the MCP server's tools once, at start: a name collision fails the run here,
        # not conversation by conversation, and A2 gets retrieve_for_context's live schema.
        from opencg_bench.arms import ToolNameCollision, map_tool_names
        from opencg_bench.identities import READER

        async with runner.stack.mcp(READER) as session:
            listed = await session.list_tools()
        try:
            map_tool_names([t["name"] for t in listed])
        except ToolNameCollision as exc:
            raise RunError(f"the MCP server's tool names can't be mapped: {exc}") from exc
        runner.retrieval_schema = retrieval_schema(listed)
    if previous is not None:
        runner.pack_state = pf.pack_state
        return _resume(runner, previous, pf, digest, input_files, started)
    runner.pack_state = pf.pack_state
    try:
        runner.store.claim()
    except FileExistsError as exc:
        raise RunError(f"{exc}: another run took this run ID; start again") from exc
    inputs = runner.store.copy_inputs(input_files)
    from opencg_bench.manifest import head_sha
    from opencg_bench.report import split_hash

    eval_ids = sorted(q.id for q in runner.ds.questions if slice_of(q.id, seed) == "eval")
    channels = answer_channels(runner.cfg)
    manifest = {
        "run_id": runner.store.run_id,
        "run_started": started.isoformat(),
        "git_sha": head_sha(),
        "bench_tree": bench_tree(),
        "run_type": kind,
        # A partial plan (LIMIT, a subset of kinds, fewer than 3 runs) or a model set that
        # isn't exactly the pre-registered plan's (gemma only; Opus is outside it) is never
        # publishable.
        "publishable": pf.publishable
        and kind == "scored"
        and opts.runs >= 3
        and opts.limit is None
        and sorted(opts.kinds) == sorted(KINDS_ALL)
        and sorted(opts.models) == sorted(plan_models(runner.cfg)),
        "waived": pf.waived,
        "slice": opts.slice,
        "arms": opts.arms,
        "models": opts.models,
        "runs": opts.runs,
        "kinds": opts.kinds,
        "limit": opts.limit,
        "model_ids": _selected(runner.model_ids, opts.models),
        "model_settings": _settings(runner, opts.models),
        "corpus": runner.corpus.label,
        "corpus_sha256": runner.corpus.sha256,
        "corpus_tree_sha256": runner.corpus.tree_sha256,
        "pack_state": pf.pack_state,
        "configuration_hash": runner.stack.configuration_hash(digest, channels),
        "embedding_digest": digest,
        "question_set_hash": runner.ds.question_set_hash(),
        "seed": seed,
        "split_hash": split_hash(seed, eval_ids),
        "instruction_sha256": instruction_sha256(),
        "answer_tool_sha256": answer_tool_sha256(),
        "answer_channels": channels,
        "scorer_version": SCORER_VERSION,
        "prereg": prereg.__dict__ if prereg else None,
        "inputs": inputs,
        "estimate": {
            "conversations": est.conversations,
            "usd": round(est.usd, 2),
            "hours": round(est.hours, 2),
        },
        "windows": _selected(runner.windows, opts.models),
        "window_sources": _selected(runner.window_sources, opts.models),
        "model_digests": _selected(runner.digests, opts.models),
        "retrieval_schema": runner.retrieval_schema,
    }
    runner.store.write_manifest(manifest)
    return manifest


RESUME_OPTIONS = ("arms", "models", "runs", "kinds", "slice", "limit")


def retrieval_schema(listed: list[dict]) -> dict:
    """`retrieve_for_context`'s input schema as the live server advertises it."""
    for tool in listed:
        if str(tool.get("name", "")).endswith("retrieve_for_context"):
            schema = tool.get("inputSchema")
            if isinstance(schema, dict):
                return schema
    raise RunError("the MCP server lists no retrieve_for_context tool with an input schema")


def _selected(by_model: dict, models: list[str]) -> dict:
    """Only the run's own models: a client the runner holds but the run didn't select
    never reaches the manifest."""
    return {k: v for k, v in sorted(by_model.items()) if k in models}


def _settings(runner: Runner, models: list[str]) -> dict:
    return {k: c.settings() for k, c in sorted(runner.models.items()) if k in models}


def bench_tree() -> str:
    """The committed bench/ tree; with the git SHA it pins the harness a run used."""
    from opencg_bench.manifest import git

    return git("rev-parse", "HEAD:bench")


def evaluation_set_problems(hyp: dict, ds: Dataset, seed: str) -> list[str]:
    """The pre-registered split must be the live one exactly (D11)."""
    from opencg_bench.dataset import DEV_FRACTION

    problems = []
    if float(hyp.get("dev_fraction", -1)) != DEV_FRACTION:
        problems.append(
            f"pre-registered dev_fraction {hyp.get('dev_fraction')!r} isn't the "
            f"harness's {DEV_FRACTION}"
        )
    registered = sorted(hyp.get("evaluation_ids") or [])
    live = sorted(q.id for q in ds.questions if slice_of(q.id, seed) == "eval")
    if not registered:
        problems.append("the pre-registration lists no evaluation_ids")
    elif registered != live:
        extra = sorted(set(live) - set(registered))[:5]
        gone = sorted(set(registered) - set(live))[:5]
        problems.append(
            f"the live evaluation set isn't the pre-registered one (not registered: "
            f"{extra}; registered but not live: {gone})"
        )
    return problems


def _resume(
    runner: Runner,
    previous: dict,
    pf,
    digest: str,
    input_files: dict[str, Path] | None,
    started: dt.datetime,
) -> dict:
    """Check that a resumed run meets the same stack and inputs; touch only resumed_at."""
    from opencg_bench.manifest import head_sha
    from opencg_bench.results import INPUT_FILES, sha256_file

    files = input_files or INPUT_FILES
    current = {
        "configuration_hash": runner.stack.configuration_hash(digest, answer_channels(runner.cfg)),
        "corpus": runner.corpus.label,
        "corpus_sha256": runner.corpus.sha256,
        "corpus_tree_sha256": runner.corpus.tree_sha256,
        "pack_state": pf.pack_state,
        "model_settings": _settings(runner, previous["models"]),
        "scorer_version": SCORER_VERSION,
        "question_set_hash": runner.ds.question_set_hash(),
        "instruction_sha256": instruction_sha256(),
        "answer_tool_sha256": answer_tool_sha256(),
        "answer_channels": answer_channels(runner.cfg),
        "inputs": {name: sha256_file(p) for name, p in files.items() if p.is_file()},
        "git_sha": head_sha(),
        "bench_tree": bench_tree(),
        "windows": _selected(runner.windows, previous["models"]),
        "retrieval_schema": runner.retrieval_schema,
    }
    differ = [k for k, v in current.items() if previous.get(k) != v]
    if previous.get("publishable") and not pf.publishable:
        differ.append("publishable (the preflight now waives a check)")
    if differ:
        raise RunError(
            "can't resume: the stack or inputs changed since the run started: " + ", ".join(differ)
        )
    resumed = previous.get("resumed_at") or []
    previous["resumed_at"] = [
        *([resumed] if isinstance(resumed, str) else resumed),
        started.isoformat(),
    ]
    runner.store.write_manifest(previous)
    return previous


__all__ = [
    "CorpusRef",
    "CostGateError",
    "Options",
    "PreflightError",
    "PreregError",
    "RunError",
    "Runner",
    "Stack",
    "plan",
    "resolve_corpus",
    "start",
]
