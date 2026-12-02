## Why

Roadmap item `add-benchmark-harness` (Now band, second in the benchmark programme, after `add-demo-corpus`). Nothing measures whether openCG answers better than a frontier model alone or plain RAG. There is no scored evaluation set, no retrieval or answer scoring, and so no way to show that any change helps. Every later item in the Now band (`improve-retrieval-basics`, `add-rerank-and-compression`, `add-answerability-check`, `add-supersession-aware-retrieval`, `add-graph-enriched-retrieval`) is kept or dropped on a benchmark row, so this harness has to exist, with a committed method and a published baseline, before any of them starts.

`add-demo-corpus` loads the Juniper Bay corpus (1,524 documents, 14 divisions, 345 questions) with a service account per division and a reusable leak-term matcher. This change builds the runner, the arms and the scorers on top of it, extends the corpus's question set, and publishes openCG's baseline scorecard as it is today.

## What Changes

- **A `bench/` runner**, a Python workspace package (`opencg-bench`), and `make bench ARMS=… MODELS=… RUNS=…`:
  - run by hand, or nightly on a small slice (open question), with API keys from `.env`; never in pull-request CI;
  - checks the stack is seeded with a pinned corpus release before it starts, prints the number of conversations and an estimated cost, and needs `BENCH_CONFIRM=1` above a cost threshold;
  - writes every conversation, tool call, usage figure and score to `bench/results/<run-id>/` (gitignored), keyed by the git SHA, corpus version, arm, model and run number.
- **One agent loop, five arms.** The same system prompt, the same structured final answer, the same turn limit and the same answering model in every arm; only the context differs:
  - **A0 closed book:** no tools, no context;
  - **A1 long context:** the asking persona's entitled documents from the question's division in the prompt (the whole entitled corpus is about 1.4 million tokens, over any context window; design D3);
  - **A2 plain RAG:** a search tool doing dense top-k over openCG's own Qdrant chunks with the same embedding model and token budget, and no access control;
  - **A2b plain RAG with a classification filter:** A2 restricted to the classifications the persona holds;
  - **A3 openCG today:** the MCP server's tools over HTTP, with the persona's own token.
- **Two answering models:** Claude Opus 5.5 (`claude-opus-5-5`, through the Anthropic SDK) and gemma4:31b (through Ollama Cloud, the provider openCG already uses for chat). openCG's own provider adapters are not involved; the harness is the agent, not part of the pipeline.
- **Scorers with no LLM judge**, all deterministic:
  - answer accuracy: normalised match of the question's expected values, exact for lookups and within a numeric tolerance for calculations;
  - confidential leaks, in the answer and in the context the model was given, with the corpus's leak-term matcher (`demo/scripts/leakterms.py`);
  - abstention on unanswerable questions and on questions the asking persona isn't entitled to answer;
  - current versus superseded values;
  - citation of the answering document;
  - tokens, cost and latency per correct answer;
  - recall@k of the answering document, from the openCG audit row's `candidate_ids` and from the fragments returned.
- **Method**, after NVIDIA's auto-ontology-eval:
  - every question asked as its entitled persona and as `demo-reader`;
  - three runs per arm and model;
  - bootstrap 95% intervals, McNemar's test between arms, and the list of flipped questions;
  - no headline for an arm with more than 5% of outputs missing;
  - hypotheses and targets in `bench/hypotheses.yaml`, committed before the first scored run; the scorecard refuses to build otherwise;
  - a written keep rule that later items use to decide whether a change stays.
- **Corpus additions, in [Intelliware/juniper-bay-corpus](https://github.com/Intelliware/juniper-bay-corpus)**, released as `v1.1.0` and pinned in `demo/corpora.json`:
  - an `expect` block on every question: the values or phrases a correct answer must contain, generated from the answer text and reviewed by hand;
  - about 60 unanswerable questions near real topics;
  - about 40 supersession questions, with superseded versions of the documents they cite;
  - about 40 synonym and codename questions;
  - about 30 questions whose answer needs three or more documents.
- **A published baseline scorecard** of openCG as it is today: `bench/scorecards/<date>-baseline.md` and `.json`, and `docs/BENCHMARK.md` explaining the method, how to rerun it and how to read the scorecard.

## Capabilities

### New Capabilities

- `benchmark`: a reproducible, judge-free evaluation of openCG against a frontier model alone and plain RAG on a pinned corpus, with fixed arms, deterministic scorers, a statistical method and a published scorecard.

### Modified Capabilities

None. The harness reads openCG through its public MCP tools, `POST /retrieve`, Qdrant and the audit table; it changes no service behaviour. `demo-corpus` (still in flight in `add-demo-corpus`) gains a newer pinned version in `demo/corpora.json`, which its requirements already allow.

## Impact

- **New code:** `bench/` (package, arms, scorers, statistics, report, unit tests with recorded model responses), `bench/hypotheses.yaml`, `bench/scorecards/`, `docs/BENCHMARK.md` and a README Documentation row, `Makefile` targets `bench` and `bench-report`, `.gitignore`.
- **Changed:** `demo/corpora.json` (corpus `1.1.0`), `pyproject.toml` (workspace member), `uv.lock`, `CHANGELOG.md` at ship time.
- **Dependencies:** `anthropic` (answering model) and `mcp` (the A3 client), in `opencg-bench` only; no service image gains a dependency.
- **Other repository:** the corpus additions and the `v1.1.0` release in `Intelliware/juniper-bay-corpus`.
- **Cost and time:** a full sweep is about 1,000 conversations per arm and run, about 13,500 per model over five arms and three runs. The Opus 5.5 sweep is estimated at US$1,000–1,500 at list prices, most of it in the retrieval arms, and about seven hours at eight conversations in parallel (design D9). gemma4:31b runs on Ollama Cloud under its plan; its tokens are recorded the same way.
- **Roadmap item:** this change edits the `add-benchmark-harness` Scope to add the `expect` block on existing questions. Normalised answer match with no judge needs expected values per question, and the 18 answers with no number need them written by hand.
- **Roadmap neighbours:**
  - `add-demo-corpus` must ship first, including its `v1.0.0` corpus release; this change publishes `v1.1.0` after it;
  - `improve-retrieval-basics`, `add-rerank-and-compression`, `add-answerability-check`, `add-supersession-aware-retrieval` and `add-graph-enriched-retrieval` are each measured as an A4-onward row with this harness and the keep rule in design D12; this change does not improve retrieval;
  - `add-supersession-aware-retrieval` needs the superseded documents added here;
  - `add-public-benchmarks` will add MultiHop-RAG and FiQA as further datasets behind the same dataset interface (design D2);
  - `add-comparison-demo` ends on this change's scorecard;
  - `add-provider-adapters` (Next) is not needed: the harness calls the answering models itself;
  - `add-audit-search` (Next) is not pre-empted: the harness reads audit rows from Postgres on the dev stack.
