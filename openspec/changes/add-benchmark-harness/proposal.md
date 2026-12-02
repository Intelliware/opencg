## Why

Roadmap item `add-benchmark-harness` (Now band, second in the benchmark programme, after `add-demo-corpus`). Nothing measures whether openCG answers better than a frontier model alone or plain RAG. There is no scored evaluation set, no retrieval or answer scoring, and so no way to show that any change helps. Every later item in the Now band (`improve-retrieval-basics`, `add-rerank-and-compression`, `add-answerability-check`, `add-supersession-aware-retrieval`, `add-graph-enriched-retrieval`) is kept or dropped on a benchmark row, so this harness has to exist, with a committed method and a published baseline, before any of them starts.

`add-demo-corpus` loads the Juniper Bay corpus (1,524 documents, 14 divisions, 345 questions) with a service account per division and a reusable leak-term matcher. This change builds the runner, the arms and the scorers on top of it, extends the corpus's question set, and publishes openCG's baseline scorecard as it is today.

## What Changes

- **A `bench/` runner**, a standalone uv project (`opencg-bench`, outside the service workspace), and `make bench ARMS=… MODELS=… RUNS=… SLICE=…`:
  - run by hand, or nightly on a small slice (open question), with API keys from `.env`; never in pull-request CI;
  - before any model call, checks that the stack holds a pinned corpus release, that the MCP server enforces OIDC (an open server would silently drop access control), and the host ports in `.env`; then prints the number of conversations and an estimated cost, and needs `BENCH_CONFIRM=1` above a cost threshold;
  - writes every conversation, retrieval call, usage figure and score to `bench/results/<run-id>/` (gitignored), with a manifest and copies of its configuration, so `make bench-report` re-scores offline with no stack.
- **One agent loop, five arms.** The same shared instruction, structured final answer, retrieval call limit and answering model in every arm; only the context and tools differ:
  - **A0 closed book:** no documents, no tools; the model may answer from its own knowledge or abstain;
  - **A1 long context:** the asking identity's entitled documents from the question's divisions, in a separate document block (the whole entitled corpus is about 1.4 million tokens, over any context window; design D3);
  - **A2 plain RAG:** a search tool with `retrieve_for_context`'s parameters and bounds, doing dense top-k over the same live Qdrant index openCG searches, with no access control;
  - **A2b plain RAG with a classification filter:** A2 restricted to the classifications the persona holds;
  - **A3 openCG today:** the MCP server's tools over HTTP, with the persona's own token.
- **Two answering models:** Claude Opus 5.5 (`claude-opus-5-5`, through the Anthropic SDK) and gemma4:31b (through Ollama Cloud, the provider openCG already uses for chat). openCG's own provider adapters are not involved; the harness is the agent, not part of the pipeline.
- **Three question sets, reported separately:** entitled (the answerable questions, asked as the identity entitled to the answer), reader (questions with a confidential answer, asked as `demo-reader`), and unanswerable. Access control, retrieval quality and abstention are separate metrics; no figure pools them.
- **Scorers with no LLM judge**, all deterministic:
  - answer accuracy: normalised match of each question's expected values and phrases, exact for lookups and within a tolerance for calculations; superseded values score `stale`, or `mixed` when stated beside the current one;
  - confidential leaks, in the context (the corpus's literal leak terms) and in the answer (literal terms plus normalised numeric matching, so "$14M" counts for "CAD 14.0 million");
  - reader refusal and unanswerable abstention;
  - citation of the answering document;
  - tokens, cost and latency per correct answer, with cached tokens counted as tokens;
  - first-call and whole-conversation recall of the answering and supporting documents, from the fragments and from the openCG audit row's candidates, resolved to document IDs at run time.
- **Method**, after NVIDIA's auto-ontology-eval:
  - three runs per arm and model;
  - bootstrap 95% intervals; a paired permutation test with Holm–Bonferroni over a pre-registered primary family; McNemar's test and the list of flipped questions alongside;
  - no headline for an arm and set with more than 5% of outputs missing;
  - hypotheses, targets, a development/evaluation split and the keep rule's margin in `bench/hypotheses.yaml`, landed on `main` in its own pull request before the first scored run;
  - a keep rule that later items use to decide whether a change stays, judged on the locked evaluation set.
- **Corpus additions, in [Intelliware/juniper-bay-corpus](https://github.com/Intelliware/juniper-bay-corpus)**, released as `v1.1.0` and pinned in `demo/corpora.json`:
  - an `expect` block on every question, shaped by kind: the values and phrases a correct answer must contain, superseded values, or, for unanswerable questions, an abstention and the terms a wrong answer would plausibly state;
  - about 60 unanswerable questions near real topics;
  - about 40 supersession questions, with superseded versions of the documents they cite;
  - about 40 synonym and codename questions;
  - about 30 questions whose answer needs three or more documents.
- **`make demo-corpus-smoke` handles the new kinds:** it still checks every question for leaks to `demo-reader`, and leaves questions without an answering document out of its hit rate.
- **A published baseline scorecard** of openCG as it is today: `bench/scorecards/<date>-baseline.md` and `.json`, the raw results attached to a release so anyone can re-score them, and `docs/BENCHMARK.md` explaining the method, how to rerun it and how to read the scorecard.

## Capabilities

### New Capabilities

- `benchmark`: a reproducible, judge-free evaluation of openCG against a frontier model alone and plain RAG on a pinned corpus, with fixed arms, separate question sets, deterministic scorers, a pre-registered statistical method and a published scorecard.

### Modified Capabilities

None. The harness reads openCG through its MCP tools, Qdrant, and read-only Postgres queries for audit rows and entity liveness; it changes no service behaviour. The `demo-corpus` capability is still in flight in `add-demo-corpus`: this change pins a newer corpus version, which its requirements already allow, and makes its smoke check tolerate questions without an answering document, which keeps its existing requirements (no leaks to `demo-reader` across every question; hit rate reported for information).

## Impact

- **New code:** `bench/` (its own `pyproject.toml` and `uv.lock`; arms, scorers, statistics, report, unit tests with recorded model responses), `bench/config.yaml`, `bench/prices.yaml`, `bench/hypotheses.yaml`, `bench/scorecards/` and its `LEDGER.md`, `docs/BENCHMARK.md` and a README Documentation row, `Makefile` targets `bench`, `bench-report` and `test-bench`.
- **Changed:**
  - root `pyproject.toml`: `bench` under `[tool.uv.workspace] exclude`; the root `uv.lock` and every service Dockerfile are unchanged;
  - `.dockerignore` excludes `bench/`, and `.gitignore` excludes `bench/results/`;
  - `demo/scripts/corpus.py` (`cmd_smoke`) and `scripts/tests/test_demo_corpus.py`, for questions without `answer_doc`;
  - `demo/corpora.json` (corpus `1.1.0`);
  - `CHANGELOG.md` at ship time.
- **Dependencies:** `anthropic`, `mcp`, `httpx`, `psycopg[binary]` and `pyyaml`, in `bench/uv.lock` only; the `dependency-review` check reviews it.
- **Other repository:** the corpus additions and the `v1.1.0` release in `Intelliware/juniper-bay-corpus`.
- **Cost and time:** a full sweep is about 1,000 conversations per arm and run, about 13,500 per model over five arms and three runs. The Opus 5.5 sweep is estimated at US$1,000–1,500 at list prices, most of it in the retrieval arms, and about seven hours at eight conversations in parallel (design D9). gemma4:31b runs on Ollama Cloud under its plan; its tokens are recorded the same way.
- **Roadmap item:** this change edits the `add-benchmark-harness` Scope to add the `expect` block on existing questions. Normalised answer match with no judge needs expected values per question, and answers whose key fact isn't a number need phrases written by hand.
- **Roadmap neighbours:**
  - `add-demo-corpus` must ship first, including its `v1.0.0` corpus release; this change publishes `v1.1.0` after it, and patches its smoke check;
  - `improve-retrieval-basics`, `add-rerank-and-compression`, `add-answerability-check`, `add-supersession-aware-retrieval` and `add-graph-enriched-retrieval` are each measured as an A4-onward row with this harness and the keep rule in design D12; this change does not improve retrieval;
  - `add-supersession-aware-retrieval` needs the superseded documents added here;
  - `add-public-benchmarks` will add MultiHop-RAG and FiQA as further datasets behind the same dataset interface (design D2);
  - `add-comparison-demo` ends on this change's scorecard;
  - `add-provider-adapters` (Next) is not needed: the harness calls the answering models itself;
  - `add-audit-search` (Next) is not pre-empted: the harness reads audit rows from Postgres on the dev stack at run time, behind one function.
