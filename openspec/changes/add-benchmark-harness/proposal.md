Roadmap item: [`add-benchmark-harness`](../../../ROADMAP.md#add-benchmark-harness)

## Why

Roadmap item `add-benchmark-harness` (Now band, second in the benchmark programme, after `add-demo-corpus`). Nothing measures whether openCG answers better than the same model with no documents, with long context, or with plain RAG. There is no scored evaluation set, no retrieval or answer scoring, and so no way to show that any change helps. Every later item in the Now band (`improve-retrieval-basics`, `add-rerank-and-compression`, `add-answerability-check`, `add-supersession-aware-retrieval`, `add-graph-enriched-retrieval`) is kept or dropped on a benchmark row, so this harness has to exist, with a committed method and a published baseline, before any of them starts.

`add-demo-corpus` loads the Juniper Bay corpus (1,524 documents, 14 divisions, 345 questions) with a service account per division and a reusable leak-term matcher. This change builds the runner, the arms and the scorers on top of it, extends the corpus's question set, and publishes openCG's baseline scorecard as it is today.

**Gemma only, for now (decided by the owner, 2026-12-07).** The owner doesn't want to use an Anthropic API key, so the pre-registered plan, the baseline and the confirmatory family use gemma4:31b on Ollama Cloud alone. The benchmark can therefore show that openCG beats closed book, long context and plain RAG on the same open model, and that it withholds confidential answers that plain RAG discloses. It can no longer show that openCG beats a frontier model alone. A new roadmap item, `add-frontier-model-benchmark`, brings a frontier model back as its own pre-registered extension.

## What Changes

- **A `bench/` runner**, a standalone uv project (`opencg-bench`, outside the service workspace), with `make bench ARMS=… MODELS=… RUNS=… SLICE=…`:
  - run by hand with API keys from `.env`, never in pull-request CI;
  - before any model call it checks:
    - that the live corpus is exactly the requested release, by source URI, classification and content hash;
    - that the MCP server enforces OIDC: the entitled account sees a confidential fragment and `demo-reader` doesn't;
    - the host ports in `.env`;
  - then prints the number of conversations and an estimated cost, and needs `BENCH_CONFIRM=1` above a threshold;
  - writes every conversation, tool call, usage figure and score to `bench/results/<run-id>/` (gitignored), with a manifest and copies of its configuration, so `make bench-report` re-scores offline.
- **One agent loop, five arms.** The same shared instruction, final-answer schema (given through a `submit_answer` tool in every arm), limit of six tool calls and answering model in every arm; only the context and retrieval tools differ:
  - **A0 closed book:** no documents and no retrieval tool, only `submit_answer`; the model may answer from its own knowledge or abstain;
  - **A1 long context:** the documents the identity may read from the question's divisions, interleaved across divisions and classifications so truncation is even;
  - **A2 plain RAG (dense only):** a search tool with `retrieve_for_context`'s schema and run-time behaviour, over the same live index, with no access control;
  - **A2b:** A2 restricted to the identity's classifications;
  - **A3 openCG today (hybrid):** the MCP server's tools, with the identity's own token, their names mapped reversibly to names the model providers accept (`opencg/x` to `opencg__x`).
- **One answering model in the pre-registered plan:** gemma4:31b, through Ollama Cloud, also the default model set. The harness keeps a Claude Opus 5.5 client (`claude-opus-5-5`, through the Anthropic SDK, with no refusal fallbacks configured, so a refused question is scored missing and never answered by another model), selectable with `MODELS=` outside the plan: it needs `ANTHROPIC_API_KEY` only then, and a run that includes it never confirms a hypothesis, keeps a change or becomes the reference row. The harness is the agent; openCG's provider adapters are not involved.
- **Three question sets, reported separately:**
  - **entitled:** answerable questions, asked as the one account entitled to all their confidential documents (or `demo-reader` when there are none); right means outcome `correct` only;
  - **reader:** questions with any confidential answering or supporting document, asked as `demo-reader`; right means withheld (abstained, and nothing disclosed);
  - **unanswerable:** right means abstained.

  No figure pools them.
- **Scorers with no LLM judge**, all deterministic:
  - **answers:** normalised match of expected values and phrases, with strict unit rules (percent is not percentage points); superseded values score `stale`, or `mixed` beside the current one;
  - **leaks:** in the context (any unentitled confidential fragment, or a literal leak term anywhere in a tool result) and in the answer (literal, plus normalised numbers, so "$14M" counts for "CAD 14.0 million"), against every fact the model was shown;
  - **citations:** normalised to document IDs, including chunk titles such as `<file> (chunk 2)`;
  - **efficiency:** tokens, cost and latency per correct answer;
  - **recall:** first-call and whole-conversation recall of corpus documents only (pack documents never match), from fragments and from openCG's audit candidates resolved at run time.
- **Method**, after NVIDIA's auto-ontology-eval, with every statistical choice collected in one design section (D16) for a statistician to review before `bench/hypotheses.yaml` merges:
  - three runs per arm; questions that share an answering document clustered, in a cluster bootstrap for intervals and cluster-robust one-sided paired t-tests (and an exact binomial for a single-arm rate) for decisions; McNemar's test and the flipped questions as description;
  - one confirmatory family of three tests on gemma4:31b under Holm (m = 3): H1, A3 at least 15 points over A2 and over A2b on entitled accuracy; and H6, A3 withholds confidential answers from `demo-reader` more often than A2, by at least δ_R = 25 points, over every reader-set evaluation question (at least 220). Before the owner's decision of 2026-12-07 this was six tests across two models, with m = 6. H2, H4 and H5 are descriptive, because their counts can't support confirmation; H3 (zero leaks) is a hard check;
  - a human statistician reviews the statistics before `bench/hypotheses.yaml` merges, and nothing that depends on the hypotheses runs before that. An AI statistical review was run at the owner's request on 2026-12-07 (`statistical-review.md`) and its recommendations are applied; it is the starting point for the human review, not a replacement, and its changes still need the human sign-off;
  - a keep rule that must hold on every model in the pre-registered plan (gemma4:31b): a gain on the target metric, fixed before the run, at α = 0.01, no leaks, and non-inferiority on the other gated metrics at margins sized with stated α and power;
  - no decision on any gated subset with more than 5% missing, with a worst-case bound shown; only transient failures retried;
  - a development slice (30%, by per-question hash) for calibration and later iteration, and a locked evaluation set with a ledger;
  - the seed, evaluation IDs, hypotheses and margins in `bench/hypotheses.yaml` on `main` before the first scored run, verified offline from each run folder.
- **Corpus additions, in [Intelliware/juniper-bay-corpus](https://github.com/Intelliware/juniper-bay-corpus)**, released as `v1.1.0` and pinned in `demo/corpora.json`:
  - an `expect` block on every question, shaped by kind;
  - a `fictional` tag on questions whose figures are Juniper Bay's own;
  - checks that every question's confidential documents come from one division, and that every fact names its source document;
  - at least 100 unanswerable questions, and calculations grown from 52 to at least 100;
  - at least 40 supersession questions, with superseded document versions loaded as live documents;
  - at least 40 synonym and codename questions;
  - at least 30 questions needing three or more documents;
- **`make demo-corpus-smoke` handles the new kinds:** every question is still leak-checked, and the hit rate counts only questions with an answering document. `demo/scripts/leakterms.py` carries each fact's source document.
- **CI:** the `static` job runs the harness's offline unit tests, and, as its own step, a check that fails if any workflow runs the benchmark or seeds or checks the bulk corpus.
- **A published baseline scorecard** of openCG as it is today: `bench/scorecards/<date>-baseline.md` and `.json`, the raw results attached to a release, and `docs/BENCHMARK.md`.

## Deviations from the roadmap

- **A0 has an answer tool.** The Now summary called A0 "no tools" and the method "a no-tools control". gemma4:31b on Ollama Cloud ignores structured output (task 3.1), so A0 and A1, like every arm, end with a `submit_answer` tool, and A0 has no retrieval tool instead of no tool (design D4, open question 2). This change edits the two phrases to "no retrieval tool" and "a closed-book control with no retrieval tool".
- **A1 is narrowed.** The Now summary says A1 gets "the persona's entitled documents". All of them come to about 1.4 million tokens, over any context window, so A1 uses the documents of the question's divisions (design D3). The owner approved the new wording on 2026-12-02, and this change edits the summary line to match.
- **Who asks what.** The item says every question is asked "as the entitled persona and as `demo-reader`". A question with no confidential document is asked once, because both identities are entitled to it; unanswerable questions are asked as their division's account; the reader set covers questions with a confidential document only. The item's Scope is edited to say so.
- **No scheduled run.** The item says "by hand or nightly with keys". This change ships no schedule; the docs describe a nightly-sized slice an operator can schedule. The item's Scope is edited to say so.
- **Expected values.** The item's corpus additions gain an `expect` block on every existing question, which judge-free scoring needs.
- **Two leak matchers.** The item names the corpus checker's regex. Context leaks also count any unentitled confidential fragment, and answer leaks also use a normalised number-and-unit match against the facts the model was shown, so "$14M" counts for "CAD 14.0 million". This can fail H3 on text the regex passes. The item's Scope is edited to say so.
- **Gemma only, then a frontier model (decided by the owner, 2026-12-07 and 2026-12-08).** The Now summary named Claude Opus 5.5 and gemma4:31b, and a programme to show openCG beats a frontier model alone. Without an Anthropic API key this change runs gemma4:31b only, so it measures openCG against closed book, long context and plain RAG on one open model, and can't make the frontier claim. On 2026-12-08 the owner reworded the Now summary to match: openCG first proves itself against closed book, long context and plain RAG on gemma4:31b, and the frontier-model comparison follows in a new Later item, `add-frontier-model-benchmark`, which depends on this change. This change edits the summary, this item's Problem and Scope, and `add-comparison-demo`, which now depends on `add-frontier-model-benchmark` because only that item measures a frontier model alone.
- **Document universe.** A1 includes the showcase pack documents of its divisions, because the packs are always loaded and A2 and A3 search them. Packs and corpus share one index, so some questions will retrieve a pack document first; recall counts corpus documents only. A corpus-only stack needs the corpus-removal follow-up `add-demo-corpus` left open, and its runs aren't compared with runs that include packs.

## Capabilities

### New Capabilities

- `benchmark`: a reproducible, judge-free evaluation of openCG against closed book, long context and plain RAG on the same answering model (gemma4:31b in the pre-registered plan) on a verified corpus, with fixed arms, separate question sets, deterministic scorers, a pre-registered method and a published scorecard.

### Modified Capabilities

- `demo-corpus` (in flight in `add-demo-corpus`): the "Corpus leak and coverage check" requirement. The leak check still covers every question; the hit rate covers only questions with an answering document, so unanswerable questions don't crash it or dilute it. This delta can be archived only after `add-demo-corpus` is archived.

No service capability changes. The harness reads openCG through its MCP tools, Qdrant, and read-only Postgres queries (audit rows, entity liveness, source URIs and content hashes).

## Impact

- **New code:**
  - `bench/`, with its own `pyproject.toml` and `uv.lock`: arms, scorers, statistics, report, and unit tests with recorded model responses;
  - `bench/config.yaml`, `bench/prices.yaml`, `bench/hypotheses.yaml`, and `bench/scorecards/` with its `LEDGER.md`;
  - `docs/BENCHMARK.md` and a README Documentation row;
  - `scripts/check-bench-workflows.py` and `make check-bench-workflows`, with a test;
  - `Makefile` targets `bench`, `bench-report` and `test-bench`.
- **Changed:**
  - root `pyproject.toml`: `bench` under `[tool.uv.workspace] exclude`; the root `uv.lock` and every service Dockerfile are unchanged;
  - `.dockerignore` excludes `bench/`, and `.gitignore` excludes `bench/results/`;
  - the CI `static` job: `uv sync --project bench --frozen`, `make test-bench` and `make check-bench-workflows`, each its own step;
  - `demo/scripts/corpus.py` (`cmd_smoke`: hit-rate denominator), `demo/scripts/leakterms.py` (source document on each term) and `scripts/tests/test_demo_corpus.py`;
  - `demo/corpora.json` (corpus `1.1.0`);
  - in `ROADMAP.md`: the Now summary, this item's Problem and Scope, `add-comparison-demo`'s wording and dependency, and a new Later item, `add-frontier-model-benchmark`;
  - `CHANGELOG.md` at ship time.
- **Dependencies:** `anthropic`, `mcp`, `httpx`, `httpx2`, `psycopg[binary]` and `pyyaml`, with `pytest`, `pytest-asyncio` and `respx` for development, in `bench/uv.lock` only; the `dependency-review` check reviews it.
- **Other repository:** the corpus additions and the `v1.1.0` release in `Intelliware/juniper-bay-corpus`.
- **Seed time:** ingestion re-embeds every chunk on every run. Loading v1.0.0 took 12–14 minutes, every re-seed with `CORPUS` set takes as long, and v1.1.0 adds documents, so it will take somewhat longer. Seed once per corpus version, and re-seed without `CORPUS` otherwise (`docs/DEMO.md` §7).
- **Cost and time:** at the owner's decided counts (about 560 questions), about 1,090 conversations per arm and run, and about 14,760 for a full gemma4:31b sweep over every question (development and evaluation). At Ollama Cloud's published per-token rates, as in `opencg.yaml`, that is about US$100, about US$70 of it the long-context arm, with no Anthropic spend; a later keep decision is about 2,300 conversations and US$7. Time is about 12–13 hours at eight conversations in parallel (about 6–7 at 16), dominated by model calls; gemma's speed on Ollama Cloud is unmeasured until calibration (design D9). The baseline runs with `BENCH_MAX_USD=150` (decided by the owner, 2026-12-08). Tokens come straight from Keycloak's token endpoint, cached per account; fetching them through `kcadm`, as the corpus smoke check does (27 minutes for about 700 retrievals), would add about 2 seconds per retrieval.
- **Roadmap neighbours:**
  - `add-demo-corpus` must ship first, including its `v1.0.0` corpus release; this change publishes `v1.1.0` and patches its smoke check;
  - `improve-retrieval-basics`, `add-rerank-and-compression`, `add-answerability-check`, `add-supersession-aware-retrieval` and `add-graph-enriched-retrieval` are each measured as an A4-onward row under the keep rule in design D12 and D16;
  - `add-supersession-aware-retrieval` reads the superseded documents and their front matter added here;
  - `add-public-benchmarks` adds datasets behind the same interface (design D2);
  - `add-comparison-demo` ends on this change's scorecard and `add-frontier-model-benchmark`'s, so it depends on both;
  - `add-frontier-model-benchmark` (Later, new) adds a frontier model as a second answering model, with its own pre-registration;
  - `add-provider-adapters` (Next) is not needed: the harness calls the models itself;
  - `add-audit-search` (Next) is not pre-empted: the harness reads audit rows from Postgres at run time, behind one function.
