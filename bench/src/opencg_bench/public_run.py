"""Running a public set (add-public-benchmarks D3, D4, D7, D9).

MultiHop-RAG runs through the harness's own `Runner`, with the public instruction and
a sampled `Dataset`; FiQA runs a retrieval-only loop over the same A2 and A3 tool
paths, with no model. Neither reads `bench/hypotheses.yaml` or the ledger. The stack
is injected, as for `runner.py`, so both can be exercised offline with fakes.
"""

from __future__ import annotations

import asyncio
import copy
import datetime as dt
import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field

from opencg_bench.agent import SHARED_INSTRUCTION, transient_reason
from opencg_bench.arms import (
    ToolNameCollision,
    ToolUnavailable,
    base_arm,
    is_valid_arm,
    map_tool_names,
    parse_retrieval_result,
    tool_outage,
)
from opencg_bench.identities import READER
from opencg_bench.manifest import CLEAN_PATHS
from opencg_bench.preflight import PreflightError, PreflightResult, check_clean_tree, check_oidc
from opencg_bench.prices import Estimate, check_cost_gate, estimate
from opencg_bench.public import (
    MULTIHOP_TYPES,
    PublicRef,
    RetrievalSet,
    expected_universe,
    sample_hash,
)
from opencg_bench.public_scoring import PUBLIC_SCORER_VERSION
from opencg_bench.results import Key, RunStore, sha256_file
from opencg_bench.runner import Options, RunError, Runner, bench_tree, plan, retrieval_schema
from opencg_bench.settings import BENCH, DEMO, plan_models

# The harness's shared instruction without its sentence naming Juniper Bay, plus one
# asking for MultiHop-RAG's answer form (D4).
_JUNIPER = "You are an assistant to staff at Juniper Bay Financial Group. "
PUBLIC_INSTRUCTION = (
    SHARED_INSTRUCTION.removeprefix(_JUNIPER)
    + " Keep the answer short: a name, a few words, or yes or no."
)

DEFAULT_ARMS = {"answering": ["A0", "A1", "A2", "A3"], "retrieval": ["A2", "A3"]}
# FiQA's request: openCG's largest top_k, and a budget no assembler trims (D7).
RETRIEVAL_REQUEST = {"top_k": 200, "token_budget": 1_000_000}
RETRIEVAL_TOOL = "opencg/retrieve_for_context"

# The public clean-tree paths: the harness's, plus the pins and the converter (D9).
PUBLIC_CLEAN_PATHS = [*CLEAN_PATHS, "demo/public-sets.json", "demo/scripts/public_sets.py"]

# Files every public run copies; never bench/hypotheses.yaml (D8, D9).
PUBLIC_INPUT_FILES = {
    "prices.yaml": BENCH / "prices.yaml",
    "config.yaml": BENCH / "config.yaml",
    "personas.json": DEMO / "personas.json",
    "public-sets.json": DEMO / "public-sets.json",
}


def instruction_sha256(text: str = PUBLIC_INSTRUCTION) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@dataclass
class PublicOptions:
    arms: list[str]
    models: list[str]
    runs: int
    per_type: int | None = None  # None: every question (SAMPLE=all)
    default_per_type: int | None = None
    limit: int | None = None
    resume: str | None = None
    retry_missing: bool = False
    unpinned_ok: bool = False
    confirmed: bool = False
    max_usd: float | None = None
    kinds: list[str] = field(default_factory=lambda: list(MULTIHOP_TYPES))

    @property
    def sample_label(self) -> str:
        return "all" if self.per_type is None else str(self.per_type)


# --- preflight (D3, D9) ----------------------------------------------------------------


def _sample(items, n: int = 10) -> str:
    items = sorted(items)
    more = f" (+{len(items) - n} more)" if len(items) > n else ""
    return ", ".join(items[:n]) + more


def check_public_universe(ref: PublicRef, expected: set, live: set) -> list[str]:
    """Exactly the set's documents, and nothing else live: no pack, no corpus, no other
    set (D3)."""
    problems: list[str] = []
    own = {x for x in live if x[0].startswith(ref.prefix)}
    if own != expected:
        missing = {u for u, _, _ in expected - own}
        extra = {u for u, _, _ in own - expected}
        problems.append(
            f"the live documents are not {ref.label}'s: "
            + (f"missing or changed {_sample(missing)}; " if missing else "")
            + (f"not in the set {_sample(extra)}" if extra else "")
        )
    others = {x[0] for x in live if not x[0].startswith(ref.prefix)}
    if others:
        problems.append(f"live documents outside {ref.label}: {_sample(others)}")
    return problems


async def probe_retrieval(stack, question: str, prefix: str) -> str | None:
    """One question, as demo-reader, returns a fragment from the set; a tool error or an
    unreadable result is never an empty index."""
    async with stack.mcp(READER) as session:
        text, is_error, *_ = await session.call_tool(RETRIEVAL_TOOL, {"query": question})
    if is_error:
        return f"the retrieval probe returned an error: {text[:200]}"
    try:
        body = json.loads(text)
    except json.JSONDecodeError:
        body = None
    if not isinstance(body, dict) or not isinstance(body.get("fragments"), list):
        return f"the retrieval probe's result has no fragments list: {text[:200]}"
    uris = [f["source_uri"] for f in parse_retrieval_result(text)["fragments"]]
    if not any(u.startswith(prefix) for u in uris):
        return f"the retrieval probe returned no fragment from {prefix}; is the set seeded?"
    return None


async def public_preflight(
    stack, ref: PublicRef, probe_question: str, unpinned_ok: bool
) -> PreflightResult:
    """Every public check, in order; raises PreflightError on the first hard failure."""
    result = PreflightResult(pack_state="none")
    universe = check_public_universe(ref, expected_universe(ref), await stack.universe())
    for problems, label in (
        (universe, "document universe"),
        (check_clean_tree(stack.dirty(PUBLIC_CLEAN_PATHS)), "clean tree"),
    ):
        if problems:
            if not unpinned_ok:
                raise PreflightError(f"{label}: {problems[0]} (BENCH_UNPINNED=1 to waive)")
            result.waived += problems
    status, challenge = await stack.oidc()
    for problem in check_oidc(status, challenge):
        raise PreflightError(problem)
    problem = await probe_retrieval(stack, probe_question, ref.prefix)
    if problem:
        raise PreflightError(problem)
    result.publishable = not result.waived
    return result


# --- manifest and resume ---------------------------------------------------------------

# What a resumed run must match (D9).
RESUME_KEYS = (
    "set",
    "set_sources_sha256",
    "set_tree_sha256",
    "arms",
    "models",
    "runs",
    "kinds",
    "limit",
    "sample",
    "sample_seed",
    "sample_hash",
    "instruction_sha256",
    "request",
    "public_scorer_version",
    "configuration_hash",
    "retrieval_schema",
    "bench_tree",
    "git_sha",
    "question_set_hash",
    "model_settings",
    "windows",
)


def _base_manifest(store: RunStore, ref: PublicRef, opts: PublicOptions, started) -> dict:
    from opencg_bench.manifest import head_sha

    return {
        "run_id": store.run_id,
        "run_started": started.isoformat(),
        "run_type": "public",
        "git_sha": head_sha(),
        "bench_tree": bench_tree(),
        "set": ref.label,
        "set_task": ref.task,
        "set_sources_sha256": ref.sources_sha256,
        "set_tree_sha256": ref.tree_sha256,
        "licence": ref.licence(),
        "arms": opts.arms,
        "runs": opts.runs,
        "limit": opts.limit,
        "public_scorer_version": PUBLIC_SCORER_VERSION,
    }


def _resume_or_claim(store: RunStore, manifest: dict, resume: bool) -> dict:
    if resume:
        previous = store.manifest()
        differ = [k for k in RESUME_KEYS if previous.get(k) != manifest.get(k)]
        current = {n: sha256_file(p) for n, p in PUBLIC_INPUT_FILES.items() if p.is_file()}
        if current != previous.get("inputs"):
            differ.append("inputs")
        if previous.get("publishable") and not manifest.get("publishable"):
            differ.append("publishable (the preflight now waives a check)")
        if differ:
            raise RunError(
                "can't resume: the run's options, set or stack changed: " + ", ".join(differ)
            )
        resumed = previous.get("resumed_at") or []
        previous["resumed_at"] = [*resumed, manifest["run_started"]]
        store.write_manifest(previous)
        return previous
    try:
        store.claim()
    except FileExistsError as exc:
        raise RunError(f"{exc}: another run took this run ID; start again") from exc
    manifest["inputs"] = store.copy_inputs(PUBLIC_INPUT_FILES)
    store.write_manifest(manifest)
    return manifest


def _check_arms(arms: list[str], models: list[str]) -> None:
    for label, values in (("arm", arms), ("model", models)):
        repeated = sorted({v for v in values if values.count(v) > 1})
        if repeated:
            raise RunError(f"repeated {label}(s): {', '.join(repeated)}")
    unknown = [a for a in arms if not is_valid_arm(a)]
    if unknown:
        raise RunError(
            f"unknown arm(s) {', '.join(unknown)}: use A0, A1, A2, A2b, A3, "
            "or A4 onward (A4-<label>)"
        )


def publishable(pf: PreflightResult, opts: PublicOptions, cfg: dict, ref: PublicRef) -> bool:
    """Fit to report (D9): nothing waived and no LIMIT; for MultiHop-RAG also three runs,
    the default sample or every question, and exactly the plan's models."""
    if not pf.publishable or opts.limit is not None:
        return False
    if ref.task == "retrieval":
        return opts.runs >= 1
    return (
        opts.runs >= 3
        and (opts.per_type is None or opts.per_type == opts.default_per_type)
        and sorted(opts.models) == sorted(plan_models(cfg))
    )


# --- MultiHop-RAG (answering) ----------------------------------------------------------


def harness_options(opts: PublicOptions) -> Options:
    """The harness's plan options for a public answering run: its own kinds, every
    question of the sample (slice "all"), and LIMIT per kind as the harness reads it."""
    return Options(
        arms=opts.arms,
        models=opts.models,
        runs=opts.runs,
        kinds=list(opts.kinds),
        slice="all",
        limit=opts.limit,
        resume=opts.resume,
        retry_missing=opts.retry_missing,
        unpinned_ok=opts.unpinned_ok,
        confirmed=opts.confirmed,
        max_usd=opts.max_usd,
    )


def public_planning(cfg: dict, name: str) -> dict:
    """The harness's planning values with a set's own overrides (D11): MultiHop-RAG's A1
    fills the window, where a Juniper Bay division doesn't."""
    out = copy.deepcopy(cfg["planning"])
    overrides = ((cfg.get("public") or {}).get("planning") or {}).get(name) or {}
    for section, arms in overrides.items():
        out.setdefault(section, {}).update(arms)
    return out


def public_estimate(runner: Runner, keys: list[Key]) -> Estimate:
    counts: dict[tuple[str, str], int] = {}
    for k in keys:
        counts[(k.model, base_arm(k.arm))] = counts.get((k.model, base_arm(k.arm)), 0) + 1
    return estimate(
        counts,
        runner.cfg["planning"],
        runner.prices,
        runner.model_ids,
        int(runner.cfg.get("concurrency", 8)),
    )


async def start_answering(
    runner: Runner, ref: PublicRef, opts: PublicOptions, sample_seed: str
) -> dict:
    """Plan, cost gate, model setup, preflight and manifest for an answering set. The
    runner's dataset is already the sample; its instruction becomes the public one."""
    _check_arms(opts.arms, opts.models)
    runner.instruction = PUBLIC_INSTRUCTION
    keys = plan(runner.ds, runner.accounts, harness_options(opts), sample_seed)
    pending = runner.store.todo(keys, opts.retry_missing) if opts.resume else keys
    est = public_estimate(runner, pending)
    runner.session_estimate = est
    max_usd = opts.max_usd if opts.max_usd is not None else float(runner.cfg.get("max_usd", 50))
    check_cost_gate(est, max_usd, opts.confirmed)
    if runner.prepare is not None:
        await runner.prepare()
    started = runner.now()
    answerable = sorted((q for q in runner.ds.questions if q.answerable), key=lambda q: q.id)
    if not answerable:
        raise RunError("the sample has no answerable question to probe retrieval with")
    pf = await public_preflight(runner.stack, ref, answerable[0].question, opts.unpinned_ok)
    runner.pack_state = "none"  # A1 never includes a pack (D4)
    if any(base_arm(a) in ("A2", "A2b", "A3") for a in opts.arms):
        async with runner.stack.mcp(READER) as session:
            listed = await session.list_tools()
        try:
            map_tool_names([t["name"] for t in listed])
        except ToolNameCollision as exc:
            raise RunError(f"the MCP server's tool names can't be mapped: {exc}") from exc
        runner.retrieval_schema = retrieval_schema(listed)
    digest = await runner.stack.embedding_digest()
    selected = sorted(opts.models)
    manifest = _base_manifest(runner.store, ref, opts, started) | {
        "models": opts.models,
        "kinds": list(opts.kinds),
        "sample": opts.sample_label,
        "sample_seed": sample_seed,
        "sample_hash": sample_hash(runner.ds.questions),
        "question_set_hash": runner.ds.question_set_hash(),
        "instruction_sha256": instruction_sha256(),
        "publishable": publishable(pf, opts, runner.cfg, ref),
        "waived": pf.waived,
        "configuration_hash": runner.stack.configuration_hash(digest),
        "embedding_digest": digest,
        "model_ids": {k: runner.model_ids[k] for k in selected},
        "model_settings": {k: runner.models[k].settings() for k in selected},
        "windows": {k: runner.windows[k] for k in selected if k in runner.windows},
        "model_digests": {k: runner.digests.get(k) for k in selected},
        "retrieval_schema": runner.retrieval_schema,
        "estimate": {
            "conversations": est.conversations,
            "usd": round(est.usd, 2),
            "hours": round(est.hours, 2),
        },
    }
    return _resume_or_claim(runner.store, manifest, bool(opts.resume))


async def run_answering(runner: Runner, opts: PublicOptions, sample_seed: str) -> int:
    keys = plan(runner.ds, runner.accounts, harness_options(opts), sample_seed)
    return await runner.execute(keys, opts.retry_missing)


# --- FiQA (retrieval only) -------------------------------------------------------------


def retrieval_keys(rs: RetrievalSet, arms: list[str], runs: int, limit: int | None) -> list[Key]:
    """One key per (query, arm, run), as demo-reader, with model "-": there is none."""
    queries = rs.queries[:limit] if limit is not None else rs.queries
    return [
        Key(qid, READER, arm, "-", run)
        for arm in arms
        for run in range(1, runs + 1)
        for qid, _ in queries
    ]


@dataclass
class RetrievalRun:
    stack: object
    rs: RetrievalSet
    store: RunStore
    concurrency: int = 8
    now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC)

    async def _retrieve(self, arm: str, query: str) -> tuple[list[dict], str | None]:
        """The ranked fragments' source URIs and classifications, and a tool error that
        isn't an outage (an outage raises, so the query is missing)."""
        args = {"query": query, **RETRIEVAL_REQUEST}
        if base_arm(arm) == "A2":
            out = await self.stack.dense(None).run(args)
            return list(out.record.get("fragments") or []), (
                out.text[:200] if out.is_error else None
            )
        async with self.stack.mcp(READER) as session:
            text, is_error, *_ = await session.call_tool(RETRIEVAL_TOOL, args)
        if is_error:
            if outage := tool_outage(text):
                raise ToolUnavailable(f"{RETRIEVAL_TOOL}: {outage}")
            return [], text[:200]
        return parse_retrieval_result(text)["fragments"], None

    async def one(self, key: Key, attempt: int, text: str) -> dict:
        started = self.now()
        record = {
            "question": key.question,
            "identity": key.identity,
            "arm": key.arm,
            "model": key.model,
            "run": key.run,
            "attempt": attempt,
            "started": started.isoformat(),
        }
        try:
            fragments, error = await self._retrieve(key.arm, text)
        except Exception as exc:
            reason = transient_reason(exc)
            if reason is None:
                raise  # a bug, not a passing failure: fail the run
            return record | {
                "outcome": "missing",
                "missing_reason": reason,
                "fragments": [],
                "error": type(exc).__name__,
            }
        return record | {
            "outcome": "retrieved",
            "missing_reason": None,
            "fragments": fragments,
            "tool_error": error,
            "latency_s": round((self.now() - started).total_seconds(), 3),
        }

    async def execute(self, keys: list[Key], retry_missing: bool) -> int:
        done = self.store.latest()
        todo = self.store.todo(keys, retry_missing)
        texts = dict(self.rs.queries)
        sem = asyncio.Semaphore(self.concurrency)

        async def run(k: Key) -> None:
            async with sem:
                attempt = int(done[k].get("attempt", 1)) + 1 if k in done else 1
                self.store.append(await self.one(k, attempt, texts[k.question]))

        async with asyncio.TaskGroup() as tg:
            for k in todo:
                tg.create_task(run(k))
        return len(todo)


def check_retrieval_options(ref: PublicRef, opts: PublicOptions) -> None:
    """A retrieval set's arms and models, checked before any secret is read (D7)."""
    _check_arms(opts.arms, [])
    if opts.models:
        raise RunError(f"{ref.label} has no answering model: leave MODELS out")
    wrong = [a for a in opts.arms if base_arm(a) not in ("A2", "A3")]
    if wrong:
        raise RunError(
            f"{ref.label} is scored on retrieval only: {', '.join(wrong)} isn't A2, A3 "
            "or A4 onward"
        )


async def start_retrieval(run: RetrievalRun, ref: PublicRef, opts: PublicOptions) -> dict:
    """Preflight and manifest for a retrieval set: no model, no cost gate (D7)."""
    check_retrieval_options(ref, opts)
    started = run.now()
    pf = await public_preflight(run.stack, ref, run.rs.queries[0][1], opts.unpinned_ok)
    async with run.stack.mcp(READER) as session:
        schema = retrieval_schema(await session.list_tools())
    digest = await run.stack.embedding_digest()
    manifest = _base_manifest(run.store, ref, opts, started) | {
        "models": [],
        "publishable": publishable(pf, opts, {}, ref),
        "waived": pf.waived,
        "question_set_hash": run.rs.question_set_hash(),
        "request": RETRIEVAL_REQUEST,
        "configuration_hash": run.stack.configuration_hash(digest),
        "embedding_digest": digest,
        "retrieval_schema": schema,
    }
    return _resume_or_claim(run.store, manifest, bool(opts.resume))
