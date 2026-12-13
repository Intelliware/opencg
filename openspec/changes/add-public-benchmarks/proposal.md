Roadmap item: [`add-public-benchmarks`](../../../ROADMAP.md#add-public-benchmarks)

Status: approved for implementation under the owner's instruction (2026-12-08) to execute the whole roadmap; the owner's final approval is the merge of this PR.

## Why

Roadmap item `add-public-benchmarks` (Now band, after `add-benchmark-harness`). openCG's benchmark runs on Juniper Bay, a synthetic corpus we wrote ourselves, with questions we wrote too. However careful the pre-registration, a result on our own ground invites the criticism that we chose it. Open-source credibility needs datasets that others already trust and can rerun.

The harness's own design names this gap twice: "We wrote the corpus and the questions" is answered by "pre-registration, published raw results, and `add-public-benchmarks`" (its Risks), and adaptive selection over a dozen keep decisions on one evaluation set is checked from outside "when `add-public-benchmarks` lands" (its D16 S8). This change provides that outside check.

## What Changes

- **Two public datasets, downloaded by script, never vendored**, each pinned by URL and SHA-256 in a new `demo/public-sets.json`, with its licence and attribution:
  - **MultiHop-RAG** (Tang and Yang, COLM 2024; ODC-BY 1.0): 609 news articles and 2,556 questions whose evidence spans two to four articles, including 301 null questions that no article answers. It runs across the answering arms (A0, A1, A2, A3 and later A4 rows) on gemma4:31b.
  - **FiQA-2018 from BEIR** (Maia et al., WWW 2018; Thakur et al., NeurIPS 2021): 57,638 financial forum passages and 648 test queries with relevance judgements. It is scored on retrieval only (nDCG@10, recall@10 and recall@100), A3 against the plain-RAG arm A2, with no answering model and no model cost. The FiQA organisers release the data "only for non-commercial use", while BEIR's card labels it CC BY-SA 4.0; the download needs an explicit acknowledgement, and whether results may be published is the owner's decision (design, Open questions).
- **Preparation and seeding:** `demo/scripts/public_sets.py prepare` downloads a pinned set, checks every file's SHA-256, converts it deterministically into one Markdown file per document plus a question file under `demo/.corpus/public/`, and records the tree's hash. `make demo-seed PUBLIC_SET=<name>` seeds the demo personas and that set only, with text extraction forced off, so seeding calls no chat model.
- **One public set per stack.** A public run's preflight requires the live documents to be exactly that set's documents, with no showcase pack and nothing else, so its retrieval arms search exactly what A1 and the scorer assume; `demo-seed PUBLIC_SET` refuses a stack that holds anything else. A Juniper Bay run already refuses a stack with any other document, so the two never mix.
- **Runner and report:** `make bench-public SET=<name> [ARMS=…] [MODELS=…] [RUNS=…] [SAMPLE=…] [RESUME=…] [RETRY_MISSING=1]` and `make bench-public-report RUN=<id> [BASELINE=<id>]`. MultiHop-RAG reuses the harness's agent loop, arms, cost gate, results store, missing-output rule and statistics; FiQA uses a small retrieval-only loop over the same A2 and A3 tool paths.
- **Judge-free MultiHop-RAG scoring:** an entity answer matches as a whole-word phrase (the harness's phrase rule); a yes-or-no answer is right when its first yes or no is the expected one; a null question is right when the model abstains. The paper's own lenient word-overlap accuracy is shown beside it for comparison with published numbers, never as a headline.
- **Descriptive results only.** Public scorecards report rates with cluster-bootstrap intervals, paired differences and McNemar flips, under the harness's 5% missing rule. They add no confirmatory hypothesis, leave the Holm family (m = 3) and the keep rule unchanged, and never enter `bench/scorecards/LEDGER.md`. Candidate public-set hypotheses are listed for the statistician to register, or not, in a later change.
- **CI:** `make check-bench-workflows` also fails a workflow that runs `bench-public`, the public-set script, or `demo-seed` with `PUBLIC_SET`.
- **Docs:** a "Public datasets" section in `docs/BENCHMARK.md`, the seeding step in `docs/DEMO.md`, the datasets and their licences in `THIRD_PARTY_NOTICES.md` (downloaded at run time, not distributed), and a CHANGELOG entry.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `benchmark` (in flight in `add-benchmark-harness`): public-set preparation, seeding, preflight, runs, scoring and scorecards, added as new requirements. Five new requirements name the harness requirements a public run follows ("Public answering runs follow the harness's agent rules", "Public runs follow the harness's run mechanics") and those that apply to Juniper Bay runs only ("Juniper Bay preflight and pre-registration only", "Juniper Bay question and scoring rules only", "Juniper Bay statistics and reporting only"). Those can't be `MODIFIED` while `benchmark` exists only in the harness's change, so a task before this change's archive re-scopes each of them to Juniper Bay runs, once the harness is archived (design D12). This delta can be archived only after `add-benchmark-harness` is archived.

No service capability changes: openCG is reached only through its MCP tools, Qdrant, the local Ollama and read-only Postgres queries, as the harness already does.

## Impact

- **New code:**
  - `demo/public-sets.json` (pins, licences, attribution);
  - `demo/scripts/public_sets.py` (standard library only: download, verify, convert, counts) and its tests in `scripts/tests/`;
  - `bench/src/opencg_bench/public.py` (loading and sampling), `public_scoring.py` (answer and ranking metrics), `public_run.py` (preflight, MultiHop-RAG and FiQA runs) and `public_report.py` (scorecards), with tests on small recorded fixtures under `bench/tests/fixtures/public/`.
- **Changed:**
  - `bench/src/opencg_bench/runner.py`: the shared instruction becomes a `Runner` field, defaulting to today's;
  - `bench/src/opencg_bench/dataset.py` and `arms.py`: an optional per-question A1 division list, used only by public null questions;
  - `bench/src/opencg_bench/citations.py`: the document-ID prefix that counts for recall becomes a parameter, defaulting to the corpus's;
  - `bench/src/opencg_bench/preflight.py` and `stack.py`: the unauthenticated OIDC check split out so public runs reuse it;
  - `bench/src/opencg_bench/cli.py`, `bench/config.yaml` (a `public:` section: sample seed and size, planning values);
  - `demo/scripts/seed.sh` (`PUBLIC_SET`), `demo/scripts/common.sh` (a helper), `Makefile` (`bench-public`, `bench-public-report`, `PUBLIC_SET` on `demo-seed`);
  - `scripts/check-bench-workflows.py` and its test;
  - `docs/BENCHMARK.md`, `docs/DEMO.md`, `THIRD_PARTY_NOTICES.md`, `CHANGELOG.md`;
  - `ROADMAP.md`: this item's Status and Capabilities (`benchmark` now exists in the in-flight harness change).
- **Unchanged:** the Juniper Bay scorer (version 2.6) and every Juniper Bay result, `bench/hypotheses.yaml`'s template, the Holm family, the keep rule, the ledger, every service, image and the root `uv.lock`. `bench/uv.lock` gains no dependency.
- **Cost and time (owner tasks, run by hand):**
  - MultiHop-RAG, default sample of 400 questions (100 per question type), arms A0, A1, A2 and A3, three runs: about 4,800 conversations, about US$50 at Ollama Cloud's published rates (about US$42 of it A1, which fills gemma's 262,144-token window), and about 3–4 hours at 8 in parallel. `SAMPLE=all` (2,556 questions) costs about six times as much.
  - FiQA: 648 queries, A2 and A3, one run: no model cost; minutes once seeded.
  - Seeding: MultiHop-RAG is about the size of Juniper Bay (about 1.6 million tokens, so 12–15 minutes). FiQA is about 48 MB of text, roughly eight times as much, so expect one to three hours of embedding on the CPU (unmeasured). Each set needs its own fresh stack.
- **Roadmap neighbours:**
  - `add-benchmark-harness` must ship first; this change builds on its interfaces and its in-flight `benchmark` spec;
  - `improve-retrieval-basics`, `add-rerank-and-compression`, `add-graph-enriched-retrieval`, `add-answerability-check` and `add-supersession-aware-retrieval` can each add a public-set row (an A4 arm); this change doesn't make that a keep condition;
  - `add-frontier-model-benchmark` (Later) may run the public sets on a second model; nothing here pre-empts its pre-registration;
  - text-to-SQL sets stay out: they are auto-ontology's lane (`add-structured-data-routing`).
