"""`python -m opencg_bench run|report` (make bench, make bench-report).

`run` needs the live dev stack and API keys; it never prints a key or token.
`report` is offline: it reads a run folder and the pinned corpus only.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import datetime as dt
import os
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from secrets import token_hex

import httpx

from opencg_bench import dataset
from opencg_bench.identities import READER, TokenCache, division_accounts, load_secrets
from opencg_bench.manifest import dirty_paths, head_sha, stack_configuration_hash
from opencg_bench.preflight import ProbeResult
from opencg_bench.prices import load_prices
from opencg_bench.report import ReportError, build
from opencg_bench.results import RunStore
from opencg_bench.runner import Options, RunError, Runner, resolve_corpus, start
from opencg_bench.settings import (
    BENCH,
    Endpoints,
    endpoints,
    load_config,
    plan_models,
    read_env,
)
from opencg_bench.stack import (
    BearerAuth,
    Catalogue,
    OllamaEmbed,
    QdrantSearch,
    mcp_session,
    probe_access_control,
)

# Flags that fix a run's plan; a resumed run restores them from its manifest.
RUN_OPTION_FLAGS = ("arms", "models", "runs", "kinds", "slice", "limit", "corpus")
PUBLIC_OPTION_FLAGS = ("arms", "models", "runs", "sample", "limit")

# the keys, and the chat endpoint that decides where the chat key may go
KEY_NAMES = [
    "ANTHROPIC_API_KEY",
    "OPENCG__PROVIDERS__CHAT__API_KEY",
    "OPENCG__OLLAMA__API_KEY",
    "OPENCG__PROVIDERS__CHAT__BASE_URL",
]


class LiveStack:
    """The dev stack, read-only: nothing here starts, stops or changes a container."""

    def __init__(self, ep: Endpoints, http: httpx.AsyncClient, tokens: TokenCache, cfg: dict):
        self.ep, self.http, self.tokens, self.cfg = ep, http, tokens, cfg
        self.catalogue = Catalogue(ep.postgres_dsn)
        self.embed = OllamaEmbed(http, ep.ollama_url, cfg["retrieval"]["embedding_model"])
        self.search = QdrantSearch(
            http, ep.qdrant_url, cfg["retrieval"].get("collection_prefix", "default__")
        )

    async def universe(self):
        return await self.catalogue.universe()

    async def probe(self, division_account: str, question: str) -> ProbeResult:
        return await probe_access_control(
            self.http,
            self.ep.mcp_url,
            await self.tokens.header(division_account),
            await self.tokens.header(READER),
            question,
        )

    def dense(self, allowed_classes):
        from opencg_bench.arms import DenseSearch

        return DenseSearch(
            self.embed,
            self.search,
            self.catalogue.live,
            float(self.cfg["retrieval"]["tokens_per_char"]),
            allowed_classes,
            default_top_k=int(self.cfg["retrieval"]["default_top_k"]),
            default_token_budget=int(self.cfg["retrieval"]["default_token_budget"]),
        )

    @contextlib.asynccontextmanager
    async def mcp(self, identity: str) -> AsyncIterator:
        # each request gets a token with at least 30 seconds left (D14), refreshed as needed
        auth = BearerAuth(lambda: self.tokens.token(identity))
        async with mcp_session(self.ep.mcp_url, auth=auth) as session:
            yield session

    async def candidates(self, correlation_id: str):
        return await self.catalogue.candidate_uris(correlation_id)

    async def embedding_digest(self) -> str:
        return await self.embed.digest()

    def configuration_hash(self, embedding_digest: str, answer_channels: dict) -> str:
        return stack_configuration_hash(embedding_digest, answer_channels)

    def dirty(self, paths: list[str] | None = None):
        return dirty_paths(paths=paths)

    async def oidc(self) -> tuple[int, str]:
        from opencg_bench.stack import probe_oidc

        return await probe_oidc(self.http, self.ep.mcp_url)


def new_run_id(now: dt.datetime, sha: str) -> str:
    """The start time, the commit and a random suffix: two runs started in the same second
    on the same commit get different IDs (and the run folder is claimed exclusively)."""
    return f"{now.strftime('%Y%m%dT%H%M%SZ')}-{sha[:8]}-{token_hex(3)}"


def cost_gate_options() -> dict:
    """The cost gate's settings (D9): BENCH_MAX_USD moves the cap and keeps the gate on;
    BENCH_CONFIRM=1 switches the gate off for this run, whatever the cap."""
    return {
        "confirmed": os.environ.get("BENCH_CONFIRM") == "1",
        "max_usd": float(os.environ["BENCH_MAX_USD"]) if os.environ.get("BENCH_MAX_USD") else None,
    }


async def _run(args: argparse.Namespace) -> int:
    import anthropic

    from opencg_bench.models import ModelSetupError, check_keys, setup_models

    cfg = load_config()
    previous = None
    if args.resume:
        # A resumed run restores its own options; a conflicting flag is refused.
        given = [f"--{n}" for n in RUN_OPTION_FLAGS if getattr(args, n) is not None]
        if given:
            print(
                f"✗ RESUME restores the run's own options; drop {', '.join(given)}", file=sys.stderr
            )
            return 2
        resumed = RunStore(args.resume)
        if not resumed.manifest_path.is_file():
            print(f"✗ there is no run {args.resume} to resume", file=sys.stderr)
            return 2
        previous = resumed.manifest()
    seed = cfg.get("split_seed")
    if not seed:
        print("✗ bench/config.yaml has no split_seed yet (task 0.4)", file=sys.stderr)
        return 2
    if previous is not None:
        model_keys = list(previous["models"])
    else:
        # the pre-registered plan's models by default: gemma4:31b, no Anthropic key needed
        model_keys = args.models.split(",") if args.models else plan_models(cfg)
    unknown = [k for k in model_keys if k not in cfg["models"]]
    if unknown:
        print(
            f"✗ unknown model(s) {', '.join(unknown)}: bench/config.yaml has "
            f"{', '.join(cfg['models'])}",
            file=sys.stderr,
        )
        return 2
    corpus_spec = args.corpus or os.environ.get("CORPUS")
    corpus_dir = os.environ.get("CORPUS_DIR")
    if previous is not None:
        corpus_spec = previous["corpus"] if previous.get("corpus_sha256") else None
        corpus_dir = None if previous.get("corpus_sha256") else corpus_dir
    corpus = resolve_corpus(corpus_spec, corpus_dir)
    ds = dataset.load(corpus.root)
    accounts = division_accounts()
    keys = read_env(KEY_NAMES)
    ep = endpoints()
    run_id = args.resume or new_run_id(dt.datetime.now(dt.UTC), head_sha())
    try:
        check_keys(cfg, model_keys, keys)  # a missing key fails here, with no network call
    except ModelSetupError as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 2
    model_ids = {k: cfg["models"][k]["model"] for k in model_keys}
    async with httpx.AsyncClient() as http:
        secrets: dict[str, str] = {}
        tokens = TokenCache(ep.token_url, secrets, http)
        if args.concurrency:
            cfg["concurrency"] = args.concurrency
        runner = Runner(
            ds,
            corpus,
            accounts,
            cfg,
            load_prices(),
            LiveStack(ep, http, tokens, cfg),
            {},
            model_ids,
            {},
            RunStore(run_id),
            tokens,
        )

        async def prepare() -> None:
            # After the cost gate (D9, D14): model metadata, then the one-time secret reads.
            setup = await setup_models(
                cfg, model_keys, keys, http, lambda k: anthropic.AsyncAnthropic(api_key=k)
            )
            runner.models.update(setup.clients)
            runner.windows.update(setup.windows)
            runner.window_sources.update(setup.window_sources)
            runner.digests.update(setup.digests)
            secrets.update(load_secrets(set(accounts.values()) | {READER}))  # serially, kcadm

        runner.prepare = prepare
        if previous is not None:
            restored = {k: previous[k] for k in ("arms", "runs", "kinds", "slice", "limit")}
        else:
            restored = {
                "arms": args.arms.split(",") if args.arms else list(cfg["arms"]),
                "runs": args.runs if args.runs is not None else 3,
                "kinds": args.kinds.split(",") if args.kinds else list(dataset.KINDS),
                "slice": args.slice or "all",
                "limit": args.limit,
            }
        opts = Options(
            models=model_keys,
            **restored,
            resume=args.resume,
            retry_missing=args.retry_missing,
            unpinned_ok=os.environ.get("BENCH_UNPINNED") == "1",
            **cost_gate_options(),
        )
        from opencg_bench.runner import plan

        await start(runner, opts, str(seed), BENCH / "hypotheses.yaml")
        est = runner.session_estimate  # on RESUME, only what is left to run
        assert est is not None
        print(
            f"• run {run_id}: {est.conversations} conversations, about US${est.usd:.2f}, "
            f"about {est.hours:.2f} h"
        )
        done = await runner.execute(plan(ds, accounts, opts, str(seed)), opts.retry_missing)
    print(f"✓ {done} conversation(s) run; score with: make bench-report RUN={run_id}")
    return 0


def _same_set(given: str, label: str) -> bool:
    """`SET=` given with `RESUME=` names the run's set (its version optional)."""
    name, _, version = given.partition("@")
    run_name, _, run_version = label.partition("@")
    return name == run_name and (not version or version == run_version)


async def _public_run(args: argparse.Namespace) -> int:
    """`make bench-public`: a public set (add-public-benchmarks D9). A retrieval set needs
    no key and no model; an answering set runs through the harness's Runner."""
    from opencg_bench import public
    from opencg_bench import public_run as pr
    from opencg_bench.runner import CorpusRef

    cfg = load_config()
    pub = cfg.get("public") or {}
    previous = None
    if args.resume:
        given = [f"--{n}" for n in PUBLIC_OPTION_FLAGS if getattr(args, n) is not None]
        if given:
            print(
                f"✗ RESUME restores the run's own options; drop {', '.join(given)}", file=sys.stderr
            )
            return 2
        resumed = RunStore(args.resume)
        if not resumed.manifest_path.is_file():
            print(f"✗ there is no run {args.resume} to resume", file=sys.stderr)
            return 2
        previous = resumed.manifest()
        if previous.get("run_type") != "public":
            print(
                f"✗ {args.resume} is not a public run; resume it with make bench", file=sys.stderr
            )
            return 2
        if args.set and not _same_set(args.set, previous["set"]):
            print(f"✗ {args.resume} ran {previous['set']}, not {args.set}", file=sys.stderr)
            return 2
    elif not args.set:
        print("✗ name a public set: make bench-public SET=<name>", file=sys.stderr)
        return 2
    for flag in ("runs", "limit"):
        value = getattr(args, flag)
        if value is not None and value < 1:
            print(f"✗ {flag.upper()} must be at least 1, not {value}", file=sys.stderr)
            return 2
    ref = public.resolve_public(previous["set"] if previous else args.set)
    ep = endpoints()
    run_id = args.resume or new_run_id(dt.datetime.now(dt.UTC), head_sha())
    store = RunStore(run_id)
    if args.concurrency:
        cfg["concurrency"] = args.concurrency
    restored = previous or {}
    arms = restored.get("arms") or (
        args.arms.split(",") if args.arms else pr.DEFAULT_ARMS[ref.task]
    )
    limit = restored.get("limit") if previous else args.limit
    gate = cost_gate_options()
    async with httpx.AsyncClient() as http:
        secrets: dict[str, str] = {}
        tokens = TokenCache(ep.token_url, secrets, http)
        stack = LiveStack(ep, http, tokens, cfg)
        if ref.task == "retrieval":
            if args.models or args.sample:
                print(
                    f"✗ {ref.label} is scored on retrieval only: it has no answering model "
                    "and no sample; leave MODELS and SAMPLE out",
                    file=sys.stderr,
                )
                return 2
            opts = pr.PublicOptions(
                arms=arms,
                models=[],
                runs=int(restored.get("runs") or (args.runs if args.runs is not None else 1)),
                limit=limit,
                resume=args.resume,
                retry_missing=args.retry_missing,
                unpinned_ok=os.environ.get("BENCH_UNPINNED") == "1",
            )
            pr.check_retrieval_options(ref, opts)  # before any secret is read
            secrets.update(load_secrets({READER}))  # serially, kcadm
            rs = public.load_retrieval(ref)
            run = pr.RetrievalRun(stack, rs, store, int(cfg.get("concurrency", 8)))
            await pr.start_retrieval(run, ref, opts)
            keys = pr.retrieval_keys(rs, opts.arms, opts.runs, opts.limit)
            print(f"• run {run_id}: {len(keys)} retrievals, no model cost")
            done = await run.execute(keys, opts.retry_missing)
        else:
            import anthropic

            from opencg_bench.models import ModelSetupError, check_keys, setup_models

            default = int(pub.get("per_type", public.DEFAULT_PER_TYPE))
            sample_arg = restored.get("sample") if previous else (args.sample or str(default))
            if sample_arg != "all" and not (sample_arg.isdigit() and int(sample_arg) >= 1):
                print(
                    f"✗ SAMPLE must be all or a positive number, not {sample_arg}", file=sys.stderr
                )
                return 2
            per_type = None if sample_arg == "all" else int(sample_arg)
            model_keys = restored.get("models") or (
                args.models.split(",") if args.models else plan_models(cfg)
            )
            unknown = [k for k in model_keys if k not in cfg["models"]]
            if unknown:
                print(f"✗ unknown model(s) {', '.join(unknown)}", file=sys.stderr)
                return 2
            keys_env = read_env(KEY_NAMES)
            try:
                check_keys(cfg, model_keys, keys_env)
            except ModelSetupError as exc:
                print(f"✗ {exc}", file=sys.stderr)
                return 2
            seed = str(restored.get("sample_seed") or pub.get("sample_seed") or "")
            if not seed:
                print("✗ bench/config.yaml has no public.sample_seed", file=sys.stderr)
                return 2
            ds = public.load_multihop(ref)
            ds.questions = public.sample(ds.questions, seed, per_type)
            cfg["planning"] = pr.public_planning(cfg, ref.name)
            model_ids = {k: cfg["models"][k]["model"] for k in model_keys}
            runner = Runner(
                ds,
                CorpusRef(ref.root, ref.label, ref.sources_sha256, True, ref.tree_sha256),
                {},
                cfg,
                load_prices(),
                stack,
                {},
                model_ids,
                {},
                store,
                tokens,
            )

            async def prepare() -> None:
                setup = await setup_models(
                    cfg, model_keys, keys_env, http, lambda k: anthropic.AsyncAnthropic(api_key=k)
                )
                runner.models.update(setup.clients)
                runner.windows.update(setup.windows)
                runner.window_sources.update(setup.window_sources)
                runner.digests.update(setup.digests)
                secrets.update(load_secrets({READER}))  # serially, kcadm

            runner.prepare = prepare
            opts = pr.PublicOptions(
                arms=arms,
                models=model_keys,
                runs=int(restored.get("runs") or (args.runs if args.runs is not None else 3)),
                per_type=per_type,
                default_per_type=default,
                limit=limit,
                resume=args.resume,
                retry_missing=args.retry_missing,
                unpinned_ok=os.environ.get("BENCH_UNPINNED") == "1",
                **gate,
            )
            await pr.start_answering(runner, ref, opts, seed)
            est = runner.session_estimate
            assert est is not None
            print(
                f"• run {run_id}: {est.conversations} conversations, about US${est.usd:.2f}, "
                f"about {est.hours:.2f} h"
            )
            done = await pr.run_answering(runner, opts, seed)
    print(f"✓ {done} run; score with: make bench-public-report RUN={run_id}")
    return 0


def _public_report(args: argparse.Namespace) -> int:
    from opencg_bench import public_report

    store = RunStore(args.run)
    baseline = RunStore(args.baseline) if args.baseline else None
    card = public_report.build(store, baseline)
    print(f"✓ {store.dir / 'scorecard.md'}")
    if not card["publishable"]:
        print("  note: not publishable: " + "; ".join(card["unpublishable_reasons"]))
    return 0


def _report(args: argparse.Namespace) -> int:
    store = RunStore(args.run)
    baselines = [RunStore(b) for b in args.baseline.split(",")] if args.baseline else []
    corpus_dir = args.corpus_dir or os.environ.get("CORPUS_DIR") or None
    card = build(
        store,
        baselines,
        strict=args.strict,
        reproduce=args.reproduce,
        keep_arm=args.keep,
        keep_target=args.keep_target,
        corpus_dir=Path(corpus_dir) if corpus_dir else None,
        refresh_reference=args.refresh_reference,
    )
    print(f"✓ {store.dir / 'scorecard.md'}")
    for note in card.get("git_notes") or []:
        print(f"  note: {note}")
    for s in card["sanity"]:
        print(f"  {s['status']:>7}  {s['check']}")
    return 0


def _target(args: argparse.Namespace) -> int:
    from opencg_bench import report

    if report.register_target(report.LEDGER, args.arm, args.target):
        print(f"✓ {args.arm}: target {args.target} registered in {report.LEDGER}")
    else:
        print(f"• {args.arm}: target {args.target} was already registered")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="opencg_bench")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run the benchmark against the live dev stack")
    r.add_argument("--arms")
    r.add_argument("--models")
    r.add_argument("--runs", type=int)
    r.add_argument("--kinds")
    r.add_argument("--slice", choices=["dev", "eval", "all"])
    r.add_argument("--limit", type=int)
    r.add_argument("--resume")
    r.add_argument("--retry-missing", action="store_true")
    r.add_argument("--corpus")
    r.add_argument("--concurrency", type=int)
    rep = sub.add_parser("report", help="score a run offline")
    rep.add_argument("--run", required=True)
    rep.add_argument("--baseline")
    rep.add_argument("--strict", action="store_true")
    rep.add_argument("--reproduce", action="store_true")
    rep.add_argument("--keep", help="an A4-onward arm to decide on against the reference row")
    rep.add_argument("--corpus-dir", help="the corpus checkout of an unpinned run")
    rep.add_argument(
        "--refresh-reference",
        action="store_true",
        help="the run re-runs the ledger's reference row and, if complete, replaces it (D12)",
    )
    rep.add_argument(
        "--keep-target",
        default=None,
        choices=[
            "entitled_accuracy",
            "entitled_calculation_accuracy",
            "reader_withheld",
            "unanswerable_abstention",
        ],
        help="the gated metric the change targets: its registered one by default, else "
        "entitled accuracy (D16 S5)",
    )
    pr = sub.add_parser("public-run", help="run a public set against the live dev stack")
    pr.add_argument("--set", help="a set in demo/public-sets.json: <name>[@<version>]")
    pr.add_argument("--arms")
    pr.add_argument("--models")
    pr.add_argument("--runs", type=int)
    pr.add_argument("--sample", help="questions per type, or all (MultiHop-RAG only)")
    pr.add_argument("--limit", type=int)
    pr.add_argument("--resume")
    pr.add_argument("--retry-missing", action="store_true")
    pr.add_argument("--concurrency", type=int)
    prep = sub.add_parser("public-report", help="score a public run offline")
    prep.add_argument("--run", required=True)
    prep.add_argument("--baseline")
    tgt = sub.add_parser(
        "target", help="register a change's target metric in the ledger before its run"
    )
    tgt.add_argument("--arm", required=True, help="the change's A4-onward arm")
    tgt.add_argument(
        "--target",
        required=True,
        choices=[
            "entitled_accuracy",
            "entitled_calculation_accuracy",
            "reader_withheld",
            "unanswerable_abstention",
        ],
    )
    args = p.parse_args(argv)
    try:
        if args.cmd == "run":
            return asyncio.run(_run(args))
        if args.cmd == "target":
            return _target(args)
        if args.cmd == "public-run":
            return asyncio.run(_public_run(args))
        if args.cmd == "public-report":
            return _public_report(args)
        return _report(args)
    except (RunError, ReportError) as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        from opencg_bench.identities import SecretError
        from opencg_bench.models import ModelSetupError
        from opencg_bench.preflight import PreflightError
        from opencg_bench.prereg import PreregError
        from opencg_bench.prices import CostGateError
        from opencg_bench.public import PublicSetError
        from opencg_bench.public_report import PublicReportError

        if isinstance(
            exc,
            PreflightError
            | PreregError
            | CostGateError
            | ModelSetupError
            | SecretError
            | PublicSetError
            | PublicReportError,
        ):
            print(f"✗ {exc}", file=sys.stderr)
            return 1
        raise


if __name__ == "__main__":
    sys.exit(main())
