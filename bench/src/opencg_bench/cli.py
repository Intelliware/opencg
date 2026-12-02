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

import httpx

from opencg_bench import dataset
from opencg_bench.identities import READER, TokenCache, division_accounts, load_secrets
from opencg_bench.manifest import dirty_paths, head_sha, stack_configuration_hash
from opencg_bench.preflight import ProbeResult
from opencg_bench.prices import load_prices
from opencg_bench.report import ReportError, build
from opencg_bench.results import RunStore
from opencg_bench.runner import Options, RunError, Runner, resolve_corpus, start
from opencg_bench.settings import BENCH, Endpoints, endpoints, load_config, read_env
from opencg_bench.stack import (
    Catalogue,
    OllamaEmbed,
    QdrantSearch,
    mcp_session,
    probe_access_control,
)

# Flags that fix a run's plan; a resumed run restores them from its manifest.
RUN_OPTION_FLAGS = ("arms", "models", "runs", "kinds", "slice", "limit", "corpus")

KEY_NAMES = ["ANTHROPIC_API_KEY", "OPENCG__PROVIDERS__CHAT__API_KEY", "OPENCG__OLLAMA__API_KEY"]


class LiveStack:
    """The dev stack, read-only: nothing here starts, stops or changes a container."""

    def __init__(self, ep: Endpoints, http: httpx.AsyncClient, tokens: TokenCache, cfg: dict):
        self.ep, self.http, self.tokens, self.cfg = ep, http, tokens, cfg
        self.catalogue = Catalogue(ep.postgres_dsn)
        self.embed = OllamaEmbed(http, ep.ollama_url, cfg["retrieval"]["embedding_model"])
        self.search = QdrantSearch(http, ep.qdrant_url)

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
        )

    @contextlib.asynccontextmanager
    async def mcp(self, identity: str) -> AsyncIterator:
        # a token with three minutes left outlives the conversation (D14)
        headers = await self.tokens.header(identity, min_remaining=180)
        async with mcp_session(self.ep.mcp_url, headers) as session:
            yield session

    async def candidates(self, correlation_id: str):
        return await self.catalogue.candidate_uris(correlation_id)

    async def embedding_digest(self) -> str:
        return await self.embed.digest()

    def configuration_hash(self, embedding_digest: str) -> str:
        return stack_configuration_hash(embedding_digest)

    def dirty(self):
        return dirty_paths()


async def _run(args: argparse.Namespace) -> int:
    import anthropic

    from opencg_bench.providers import AnthropicClient, OllamaClient, ollama_show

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
    if previous is not None:
        model_keys = list(previous["models"])
    else:
        model_keys = args.models.split(",") if args.models else list(cfg["models"])
    run_id = args.resume or (
        dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + head_sha()[:8]
    )
    async with httpx.AsyncClient() as http:
        clients, model_ids, windows = {}, {}, {}
        for key in model_keys:
            m = cfg["models"][key]
            model_ids[key] = m["model"]
            if m["provider"] == "anthropic":
                if "ANTHROPIC_API_KEY" not in keys:
                    print("✗ ANTHROPIC_API_KEY is not set", file=sys.stderr)
                    return 2
                sdk = anthropic.AsyncAnthropic(api_key=keys["ANTHROPIC_API_KEY"])
                clients[key] = AnthropicClient(sdk, m["model"], m["effort"], int(m["max_tokens"]))
                windows[key] = int(m.get("context_window") or 1_000_000)
            else:
                api_key = keys.get("OPENCG__PROVIDERS__CHAT__API_KEY") or keys.get(
                    "OPENCG__OLLAMA__API_KEY"
                )
                num_ctx = m.get("num_ctx")
                if not num_ctx:
                    info = await ollama_show(http, m["base_url"], api_key, m["model"])
                    num_ctx = info.context_window
                clients[key] = OllamaClient(http, m["base_url"], api_key, m["model"], num_ctx)
                windows[key] = int(num_ctx or 131072)
        needed = set(accounts.values()) | {READER}
        secrets = load_secrets(needed)  # once, serially, through kcadm (D14)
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
            clients,
            model_ids,
            windows,
            RunStore(run_id),
            tokens,
        )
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
            confirmed=os.environ.get("BENCH_CONFIRM") == "1",
            max_usd=float(os.environ["BENCH_MAX_USD"]) if os.environ.get("BENCH_MAX_USD") else None,
        )
        from opencg_bench.runner import plan

        manifest = await start(runner, opts, str(seed), BENCH / "hypotheses.yaml")
        est = manifest["estimate"]
        print(
            f"• run {run_id}: {est['conversations']} conversations, about US${est['usd']}, "
            f"about {est['hours']} h"
        )
        done = await runner.execute(plan(ds, accounts, opts, str(seed)), opts.retry_missing)
    print(f"✓ {done} conversation(s) run; score with: make bench-report RUN={run_id}")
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
        corpus_dir=Path(corpus_dir) if corpus_dir else None,
    )
    print(f"✓ {store.dir / 'scorecard.md'}")
    for s in card["sanity"]:
        print(f"  {s['status']:>7}  {s['check']}")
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
    args = p.parse_args(argv)
    try:
        if args.cmd == "run":
            return asyncio.run(_run(args))
        return _report(args)
    except (RunError, ReportError) as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        from opencg_bench.preflight import PreflightError
        from opencg_bench.prereg import PreregError
        from opencg_bench.prices import CostGateError

        if isinstance(exc, PreflightError | PreregError | CostGateError):
            print(f"✗ {exc}", file=sys.stderr)
            return 1
        raise


if __name__ == "__main__":
    sys.exit(main())
