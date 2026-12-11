## Context

The Now band's programme is a public, reproducible benchmark on gemma4:31b, in which openCG must beat closed book, long context and plain RAG. `add-benchmark-harness` built the instrument on Juniper Bay, our own synthetic bank corpus. This item (`add-public-benchmarks`, Now, depends on `add-benchmark-harness`) adds public datasets that others already trust, "MultiHop-RAG for multi-hop answers and null (unanswerable) questions across all arms, and a BEIR finance set (FiQA) for retrieval-only scores (nDCG@10, recall@k) against the plain-RAG baseline. Scripts download them; nothing is vendored. Text-to-SQL sets stay out."

What this change builds on, as the code stands on this branch:

- **The harness** (`bench/`, its own uv project): `Runner` (`runner.py`) runs (question, identity, arm, model, run) conversations through one agent loop (`agent.py`) with the shared instruction `SHARED_INSTRUCTION`, which names Juniper Bay; arms in `arms.py` (A1's context from `build_a1_context`, A2's `DenseSearch` over openCG's own Qdrant index, A3 over the MCP server); a results store (`results.py`); a cost gate (`prices.py`); and a scorecard (`report.py`) whose `aggregate` and `comparisons` work on `Row` objects with a cluster bootstrap, McNemar flips and the 5% missing rule.
- **Juniper-specific parts:** `dataset.Dataset` is loaded from the corpus release; the preflight (`preflight.py`) requires the live documents to be exactly the corpus and the packs; the access-control probe needs a confidential question; pre-registration (`prereg.py`) and the ledger are built for the Juniper evaluation set; recall counts only `git://opencg-corpus-` fragments (`citations.fragment_doc`).
- **Seeding** (`demo/scripts/seed.sh`): Keycloak personas and service accounts, then each pack folder and corpus folder copied into the ingestion container's `/tmp`, committed as a git repository and ingested with a classification. The git connector names each document `git://<repository folder>/<path>` and caps files at 1 MB (`connectors/git.py`). `demo/.corpus/` is mounted read-only into ingestion.
- **openCG's retrieval surface:** `retrieve_for_context` takes `top_k` from 1 to 200 (enforced by the MCP tool and the pipeline's request model) and a `token_budget` of at least 100 with no upper bound (`services/mcp-server/src/tools.ts`, `packages/shared-py/src/opencg_shared/types.py`); the pipeline fuses at most 200 candidates.
- **The model:** gemma4:31b on Ollama Cloud, 262,144-token window (harness task 3.1), ignores `format`, so A0 and A1 answers are unparseable until the harness's open question 2 is decided.

## Goals / Non-Goals

**Goals:**
- Run openCG's answering arms on MultiHop-RAG, and its retrieval on FiQA, with the same model, tools and judge-free scoring style as Juniper Bay, from data downloaded and verified by script.
- Make each public result reproducible from a pinned download and a run folder, and impossible to mix up with a Juniper Bay run or another public set.
- Keep the Juniper Bay pre-registration, scorer and keep rule exactly as they are.

**Non-Goals:**
- Running the arms (a paid, live task for the owner) or publishing a public scorecard in this change.
- New confirmatory hypotheses, a change to the Holm family or the keep rule, or ledger entries for public sets (D8).
- Text-to-SQL sets (auto-ontology's lane), other BEIR sets, or MultiHop-RAG's retrieval-only protocol (its own `retrieval_evaluate.py`).
- An LLM judge, in any form.
- Changing any openCG service.

## Decisions

### D1. The two datasets, and their licences

Both licences were checked on 2026-12-10 at the sources below, and are recorded in `demo/public-sets.json` beside each pin.

| | MultiHop-RAG | FiQA-2018 (BEIR) |
|---|---|---|
| What | 609 news articles (September to December 2023) and 2,556 questions: 816 inference, 856 comparison, 583 temporal and 301 null; evidence spans two to four articles | 57,638 financial forum passages (StackExchange, Reddit, StockTwits) and 648 test queries with 1,706 relevance judgements |
| Used for | every answering arm (D4–D6) | retrieval only, A2 and A3 (D7) |
| Source pinned | Hugging Face `yixuantt/MultiHopRAG` at revision `71ac0d0bd1f951d2d6b70311f7d2ae404e1ffa82` (2024-01-30): `MultiHopRAG.json` (SHA-256 `03cfb492…5bff`) and `corpus.json` (`20b61b5a…d28f`) | BEIR's `fiqa.zip` from `public.ukp.informatik.tu-darmstadt.de` (SHA-256 `32c7df99…ad02`; MD5 `17918ed2…d9d9`, the one BEIR publishes) |
| Licence | **ODC-BY 1.0** (Open Data Commons Attribution), stated in the GitHub README ([yixuantt/MultiHop-RAG](https://github.com/yixuantt/MultiHop-RAG)) and the dataset card ([huggingface.co/datasets/yixuantt/MultiHopRAG](https://huggingface.co/datasets/yixuantt/MultiHopRAG)); [licence text](https://opendatacommons.org/licenses/by/1-0/) | **Non-commercial use only**, per the organisers ([sites.google.com/view/fiqa](https://sites.google.com/view/fiqa/home): "The training data is available only for non-commercial use", and the same for the test data). BEIR's card ([huggingface.co/datasets/BeIR/fiqa](https://huggingface.co/datasets/BeIR/fiqa)) labels it `cc-by-sa-4.0`, but BEIR's README disclaims any licence grant ([beir-cellar/beir](https://github.com/beir-cellar/beir), "Disclaimer"), and an open question on that card asks about the conflict |
| Attribution | Tang and Yang, *MultiHop-RAG: Benchmarking Retrieval-Augmented Generation for Multi-Hop Queries*, COLM 2024 (arXiv 2401.15391). The articles' text belongs to their publishers | Maia et al., *WWW'18 Open Challenge: Financial Opinion Mining and Question Answering*; Thakur et al., *BEIR*, NeurIPS 2021 Datasets and Benchmarks |

- **Nothing is vendored or redistributed.** The repository holds only the pins; the data is downloaded into the gitignored `demo/.corpus/public/`. Test fixtures are a handful of records written for the tests in the datasets' shapes, not copies of them (D10).
- **FiQA is gated (conservative default).** `prepare` refuses FiQA unless `BENCH_ACCEPT_LICENCE=fiqa` is set, after printing the organisers' terms, so nobody downloads it without having seen them. Whether Intelliware may publish FiQA scores under "non-commercial use" is an owner decision (Open questions 1); until then a FiQA scorecard carries the licence note and is not committed.
- *Alternative considered:* swapping FiQA for a finance retrieval set with a plainly permissive licence. None is in BEIR, the roadmap names FiQA, and swapping silently would change the item's Scope, so the conflict goes to the owner instead.

### D2. Pins, download, verification and conversion

`demo/public-sets.json` mirrors `demo/corpora.json`: per set, a `latest` version, and per version the files with URL and SHA-256, plus `licence`, `licence_url`, `source`, `attribution` and, for FiQA, `acknowledge: "non-commercial"`. Version labels are the source's date (`multihop-rag@2024-01-30`, `fiqa@2021-02-11`).

`demo/scripts/public_sets.py` (standard library only, so `seed.sh` and the harness can both run it) has three commands:

- **`prepare <name>[@<version>]`:** under the same exclusive lock on `demo/.corpus/` that `corpus.py` uses, download each file, refuse on any SHA-256 mismatch (deleting the download), convert, write `.verified-sha256` (SHA-256 over the sorted `name sha256` lines of the source files) and `.tree-sha256` (the harness's `corpus_tree.tree_sha256`), and publish the tree in one rename as `demo/.corpus/public/<name>-<version>/`. A verified, intact tree is reused; an edited one is rebuilt. It prints shell assignments for `seed.sh`.
- **`count <name>[@<version>]`:** the number of documents the prepared tree holds, for the seed's count check.
- **`check <name>[@<version>]`:** exit non-zero if the prepared tree is missing, unverified or edited.

**Conversion is deterministic** (sorted keys, fixed formatting, UTF-8, `\n`), so the same pinned download always gives the same tree hash, and so the same expected universe (D3).

- **MultiHop-RAG documents:** `docs/mhr-NNNN.md`, numbered in `corpus.json` order (`mhr-0001` to `mhr-0609`). Each starts with `# <title>`, then a bullet list of the article's metadata (source, author, published date, category, URL), then the body. Temporal and comparison questions depend on the source and date ("as reported by The Verge"), so the metadata must be in the text that is embedded and shown. The pipeline takes the title from the first heading.
- **MultiHop-RAG questions:** `questions.json`, one entry per question in `MultiHopRAG.json` order (`mhr-q0001` to `mhr-q2556`), with the question, the gold answer, its type, and its evidence mapped to document IDs by URL (every evidence URL is in the corpus; repeated evidence documents are listed once).
- **FiQA documents:** `docs/<_id>.md` holding the passage text exactly as BEIR gives it (BEIR's titles are empty). The file name is the document ID, so `citations.doc_id` maps a fragment straight to it.
- **FiQA questions:** `questions.json` with the 648 test queries and their judgements (`qrels/test.tsv`). The train and dev splits are not used.

*Why convert, not ingest JSON:* the git connector ingests files, and one file per document makes the source URI the document ID, as for Juniper Bay.

### D3. Seeding, and one public set per stack

`make demo-seed PUBLIC_SET=<name>[@<version>]` runs `seed.sh` with a public set:

1. It refuses `PUBLIC_SET` together with `CORPUS` or `CORPUS_DIR`, and a `PACK` other than the default.
2. It prepares the set (D2) before changing anything, so a bad version or checksum stops the seed.
3. It sets up the demo roles, personas and service accounts as usual (the harness asks as `opencg-demo-reader`).
4. It ingests no showcase pack and restores no concept.
5. It copies `docs/` to `/tmp/opencg-public-<name>`, commits it, and ingests it once with classification `public` and **knowledge-graph text extraction forced off** (`OPENCG__PROVIDERS__EXTRACTION__ENABLED=false`, no opt-in): extraction would call the chat model on every chunk, a paid call per FiQA passage.
6. It checks that the live document count under `git://opencg-public-<name>/` equals `count`.

**One public set per stack.** Before any model call or retrieval, a public run checks the live documents (D9):

- the live documents under `git://opencg-public-<name>/` must equal the set computed from the prepared tree, by (source URI, `public`, SHA-256 of the file);
- the showcase packs must be all present or all absent (as Juniper Bay's `pack_state`), and are recorded;
- nothing else may be live: no Juniper Bay corpus, no other public set, no stray document.

A failure stops the run, unless `BENCH_UNPINNED=1`, which makes it unpublishable. The Juniper Bay preflight already refuses any document outside the corpus and pack prefixes, so a Juniper Bay run refuses a stack holding a public set.

*Why exclusive:* A2 and A3 search every live document, so whatever else is loaded changes their results, while A1 and the scorer assume only the set. Thousands of bank documents in a news benchmark, or 57,638 forum passages beside 609 articles, would make the numbers depend on stack history. *Cost:* switching between Juniper Bay and a public set means a fresh stack (`make down-v`, `make demo-up`, then seed), so the owner re-seeds Juniper Bay afterwards (12–14 minutes). *Alternative:* allowing a set beside Juniper Bay, recorded in the manifest. It would need the harness's universe check and comparability rules changed for every Juniper Bay run, and the results would still be distractor-dependent.

### D4. MultiHop-RAG: arms, identity and instruction

- **Arms:** A0, A1, A2 and A3 by default, and A4 onward as for Juniper Bay. A2b is A2 with a classification filter; on an all-public set it changes nothing, so it isn't run by default (it can be named with `ARMS=`).
- **Identity:** every question is asked as `opencg-demo-reader`. All documents are public, so the harness's entitled-account rule (D5 of the harness) gives `demo-reader` for every answerable question and for every null question.
- **Question sets:** the answerable questions are the **entitled** set (right means `correct`); the null questions are the **unanswerable** set (right means `abstain` is true). There is no reader set.
- **A1, long context:** the harness's `build_a1_context`, unchanged, with each article's division set to its category (technology, sports, entertainment, business, science, health). An answerable question's divisions are its evidence articles' categories: oracle routing, as for Juniper Bay. A null question has no evidence, so its divisions are all six categories; that is the one case where a question names its A1 divisions itself (a new optional field, unused by Juniper Bay). Four of the six categories exceed gemma's window (sports about 630,000 tokens, technology 580,000, entertainment 350,000, business 220,000; science and health fit), so A1 is often truncated. The A1 record already says whether the answering and supporting documents made it in, and the public scorecard reports that rate beside A1's accuracy.
- **Instruction:** the harness's shared instruction without its first sentence (which names Juniper Bay), plus one: "Keep the answer short: a name, a few words, or yes or no." It is identical in every arm of a MultiHop-RAG run, recorded by hash in the manifest, and set through a new `Runner.instruction` field whose default is today's `SHARED_INSTRUCTION`, so Juniper Bay runs are byte for byte unchanged. *Why the extra sentence:* MultiHop-RAG's answers are a name or a yes or no, and its paper's prompts ask for that form; a short answer also keeps the polar rule (D5) reliable.

### D5. MultiHop-RAG scoring, without a judge

Each question carries an `expect` built from its gold answer at conversion time:

| Gold answer | `expect` | Right when |
|---|---|---|
| "Yes" or "No", in any case (1,343 of 2,255 answerable) | `{polar: "yes"}` or `{polar: "no"}` | the first whole word "yes" or "no" in the answer is the expected one |
| Anything else: a name ("Sam Bankman-Fried"), or a word such as "Consistent" or "True" (912) | `{phrases: [{any_of: [<gold>]}]}` | the gold answer appears on word boundaries after the harness's text folding (`normalise.contains_phrase`) |
| "Insufficient information." (the 301 null questions) | `{abstain: true}` | `abstain` is true |

Outcomes follow the harness's order: `missing`, `abstained`, `correct`, `wrong`. There is no `stale` or `mixed`, since MultiHop-RAG has no superseded values.

- **Why the first polar word:** "Yes. There is no inconsistency" is a yes, so "contains yes and not no" would be wrong; and a gold "yes" found anywhere ("no, … yes") would credit hedging.
- **Accepted misses**, as for Juniper Bay: negation ("not consistent" matches "Consistent"), and aliases or inflections that the gold string doesn't list ("SBF", "sportsbook"). Gold strings are used as given; none is edited.
- **The paper's metric, for comparison only:** the MultiHop-RAG repository's `qa_evaluate.py` counts an answer right when it shares any whitespace-separated word with the gold answer, lower-cased. It is very lenient (any shared word, so a "no" anywhere matches a gold "no"), and is reported beside the strict accuracy so readers can compare with published numbers. It never heads a table.
- **Public scorer version:** these rules are versioned on their own, `PUBLIC_SCORER_VERSION = "public-1"`, recorded in each public manifest and scorecard. The Juniper Bay scorer (2.6) and `SCORER_VERSION` are not touched, so no Juniper Bay row is re-scored.
- **Citations:** whether the answer cites any of the question's evidence articles. **Recall:** the harness's `citations.recall`, with the set's own prefix (`git://opencg-public-multihop-rag/`) in place of the corpus's, so first-call recall@1/3/5 is about the first evidence article and conversation recall about all of them. The prefix becomes a parameter whose default is the corpus's.
- **Leaks:** the set has no confidential facts. Context leaks are counted by classification only (a confidential pack fragment shown to `demo-reader`, possible only when packs are live), reusing the harness's leak scorer with no facts.

### D6. MultiHop-RAG sample and runs

- **Default sample: 100 questions of each type** (inference, comparison, temporal and null; 400 in all), chosen per type by ranking SHA-256 of `<sample seed>:<question ID>`. `SAMPLE=<n>` takes `n` per type; `SAMPLE=all` takes every question.
- **The sample seed** is `public.sample_seed` in `bench/config.yaml`, committed in this change before any public run. The manifest records the seed, the per-type size and a hash of the sampled IDs, so a different seed or size is a different, non-comparable question set.
- **Three runs per arm**, as for Juniper Bay. A run with fewer runs, a `LIMIT`, a non-default sample or a model outside `plan_models` is unpublishable.
- *Why 400:* stratifying gives every type, nulls included, the same count, and 400 keeps a full run near US$50 (D11). At 100 per type a rate's 95% interval is about ±10 points, before clustering; the scorecard reports the design effect (D8). `SAMPLE=all` costs about six times as much and is the owner's choice for any published figure (Open questions 5).

### D7. FiQA: retrieval only

- **Arms:** A2 (openCG's index, dense only, no access control) and A3 (`retrieve_for_context` through the MCP server, as `demo-reader`), and A4 onward. No answering model is called; nothing is spent but local embedding.
- **The request:** `top_k` 200 (the most openCG allows) and `token_budget` 1,000,000, the same for both arms, so the assembler never drops a fragment and both return their full ranked lists. A2's `DenseSearch.run` and A3's MCP call are the harness's own, unchanged.
- **Ranking:** fragments are mapped to document IDs (`citations.doc_id`) and deduplicated in order of first appearance, so a passage split into chunks counts once, at its best rank. Documents from outside the set (a pack) keep their ranks and are never relevant.
- **Metrics** per query, as BEIR's `pytrec_eval` defines them, with FiQA's binary judgements:
  - nDCG@10: DCG over the first ten documents, gain = relevance, discount 1 / log₂(rank + 1), over the ideal DCG;
  - recall@10 and recall@100: relevant documents in the first 10 or 100, over all relevant documents.
  The scorecard reports each arm's mean with a 95% bootstrap interval over queries, and A3 − A2 with a paired bootstrap interval.
- **One run by default.** Both arms are deterministic for a fixed index, so repeat runs add nothing; `RUNS` can raise it, and each query's metric is then the mean over its runs.
- **Missing:** a query whose call failed for a passing reason (an outage, as the harness's `tool_outage` defines it, or a connection error) is missing, retried once with `RETRY_MISSING=1`, and the harness's 5% rule withholds a metric when more than 5% of an arm's queries are missing. A tool error that isn't an outage (a rejected request) scores zero for that query.
- **Audit rows:** each A3 query writes one openCG audit row, as every retrieval does.

### D8. Statistics and pre-registration: descriptive only

The harness's pre-registration covers the Juniper Bay evaluation set: H1 and H6 under Holm with m = 3, descriptive H2–H5, and the keep rule. This change **adds no hypothesis and changes none of them.**

- **Public results are descriptive.** Each public scorecard shows rates with 95% cluster-bootstrap intervals (the harness's `stats.bootstrap`), paired differences with intervals, McNemar flip counts with the flipped IDs, and Manski bounds when any conversation is missing. No public figure is called "confirmed", and no public row is a keep decision or enters `bench/scorecards/LEDGER.md`.
- **Clusters for MultiHop-RAG:** the harness's rule, applied as is: a question's cluster is its answering document, here its first evidence article; a null question is its own cluster. MultiHop-RAG reuses articles heavily: over all 2,255 answerable questions, 399 distinct first-evidence articles, one of them first for 175 questions (Σm²/n ≈ 30), so intervals will be wide and the design effect large. The scorecard reports G and the design effect per set.
- **FiQA:** queries are independent; the bootstrap resamples queries.
- **Held for the statistician** (task 8.2), not decided here:
  1. whether any public-set comparison should become confirmatory, in its own pre-registered file and Holm family, and with what targets. Candidates: P1, A3 − A2 strict accuracy on MultiHop-RAG answerable questions; P2, A3 abstention on MultiHop-RAG null questions; P3, A3 − A2 nDCG@10 on FiQA;
  2. whether the keep rule should gain a public-set non-inferiority guard, which would add guard tests and change the margins' joint pass rate (harness D16 S5);
  3. whether first-evidence clustering is adequate given MultiHop-RAG's reuse, or a coarser cluster (the gold answer, or connected evidence components, of which there are 91, the largest holding 1,895 questions) is needed;
  4. whether 100 per type is enough for the claims the owner wants to make.
  Until then, nothing public is a decision, so nothing in the Juniper Bay plan moves silently.

### D9. Runs, preflight, manifest and comparing runs

- **Commands:** `make bench-public SET=<name>[@<version>] [ARMS=…] [MODELS=…] [RUNS=…] [SAMPLE=…] [LIMIT=…] [RESUME=…] [RETRY_MISSING=1]` and `make bench-public-report RUN=<id> [BASELINE=<id>]`, through new `public-run` and `public-report` subcommands.
- **Order at start**, as for Juniper Bay: plan, cost gate (MultiHop-RAG only; FiQA spends nothing), model setup and the one-time secret read (only `demo-reader`'s), then the preflight, then the manifest.
- **Preflight checks**, each naming its first failure:
  1. the prepared tree is verified and intact (D2);
  2. the live universe (D3), waivable with `BENCH_UNPINNED=1`;
  3. sign-in is on: an unauthenticated MCP request gets `401` with a `resource_metadata` challenge (the harness's first access-control check, split out so both preflights share it);
  4. retrieval works: one fixed question from the sample, asked as `demo-reader` through `retrieve_for_context`, returns at least one fragment from the set; a tool error fails the check, naming it;
  5. a clean tree, waivable as for Juniper Bay.
  There is no confidential positive control: the set has no confidential document.
- **Manifest:** run ID, start time, git SHA and bench tree, `run_type: public`, the set's label, source checksum and tree hash, licence, sample seed, size and hash, arms, models and settings, runs, the instruction's hash, `PUBLIC_SCORER_VERSION`, configuration hash, embedding digest, pack state, the live `retrieve_for_context` schema, windows, estimate, and `publishable`. A resumed run must match it, as the harness requires.
- **Publishable** means: pinned and verified, the exact universe, a clean tree, the plan's models only, the default sample, no `LIMIT`, and three runs (MultiHop-RAG) or at least one (FiQA). It says only that the run is fit to report; publishing a FiQA result also waits for the owner (D1).
- **Comparing runs:** `BASELINE=<id>` adds a baseline run's arms that the run lacks, so an A4 row can be read against an earlier A3 on the same set. The report refuses unless both runs have the same set label and tree hash, sample hash, instruction, models and settings, public scorer version and pack state, and names the difference.

### D10. What is reused and what changes in the harness

Reused without change: the agent loop, `Runner.execute` and `plan`, the arms, `DenseSearch`, `mcp_tools`, `tool_outage`, the token cache, `RunStore`, `estimate` and the cost gate, `report.aggregate` and `report.comparisons`, `stats`, `normalise.contains_phrase`, the leak scorer, `corpus_tree`.

Changed, each with a default that leaves Juniper Bay runs unchanged:

| Where | Change |
|---|---|
| `runner.py` | `Runner.instruction`, default `SHARED_INSTRUCTION` |
| `dataset.py`, `arms.py` | `Question.a1_divisions` (default empty); `question_divisions` uses it when set |
| `citations.py` | `fragment_doc`, `unique_docs` and `recall` take the prefix that counts as the dataset's own, default the corpus's |
| `preflight.py`, `stack.py` | the unauthenticated check as `check_oidc` and `probe_oidc`, which `check_access_control` and `probe_access_control` call |

New: `public.py`, `public_scoring.py`, `public_run.py`, `public_report.py`, the `public:` section of `bench/config.yaml`, and the CLI subcommands.

**Tests** run offline on small fixtures under `bench/tests/fixtures/public/` and `scripts/tests/fixtures/public/`: a few articles, questions and passages written for the tests in each source's JSON shape, a tiny zip built in the test. They cover conversion and its determinism, checksum refusal, the FiQA acknowledgement, sampling, the polar and phrase rules, the paper metric, nDCG and recall against hand-computed values, the universe preflight, the instruction default, and a full MultiHop-RAG and FiQA run against the harness's fake stack and models, scored into a scorecard. No test downloads anything.

### D11. Cost, time and the CI guard

| | MultiHop-RAG, default sample, 3 runs | FiQA, 1 run |
|---|---|---|
| Conversations or queries | about 4,800 (400 × 4 arms × 3) | 1,296 (648 × 2 arms) |
| Model cost | about US$50: A1 about US$42 (about 246,000 input tokens each, the window less the 16,000-token reserve), A2 and A3 about US$4 each, A0 under US$1 | none |
| Time at 8 in parallel | about 3–4 hours (the harness's planning values) | minutes |
| Seeding | about 1.6 million tokens, so 12–15 minutes | about 48 MB of text, so roughly one to three hours on the CPU (unmeasured) |

- The estimate uses the harness's planning values, with A1's input raised to 246,000 tokens for MultiHop-RAG in `bench/config.yaml`'s `public` section, since its categories fill the window. A full run's estimate is about the default cap of US$50, so it runs with `BENCH_MAX_USD=75`.
- `scripts/check-bench-workflows.py` also fails a workflow that runs `bench-public` or `bench-public-report`, `demo/scripts/public_sets.py`, or `demo-seed` with `PUBLIC_SET` (or sets `PUBLIC_SET` in an `env:` block, with `export` or through `$GITHUB_ENV`). Pull-request CI never downloads a public set or calls a model.

## Risks / Trade-offs

- **FiQA's licence.** The organisers say non-commercial use; BEIR's card says CC BY-SA 4.0. → Gated download, recorded licence, no committed FiQA scorecard until the owner decides (Open questions 1).
- **News text in raw results.** A MultiHop-RAG run folder holds fragments of copyrighted articles (and FiQA's, forum posts). → Run folders stay local; this change publishes no raw public results (Open questions 2).
- **Heavy clustering in MultiHop-RAG.** → Wide intervals, stated, with the design effect; descriptive only (D8).
- **A1 truncation.** Most categories exceed the window, so A1 often lacks the evidence. → Reported beside A1's accuracy; A1 remains the harness's definition, oracle categories and all.
- **Contamination.** gemma4:31b may have seen MultiHop-RAG's late-2023 news or FiQA's forum posts in training. → A0, closed book, measures what the model knows unaided; the scorecard says so.
- **Strict scoring undercounts.** Aliases and inflections the gold string doesn't list are wrong. → The same for every arm; the paper's lenient metric is shown beside it.
- **gemma ignores `format`.** A0 and A1 answers are unparseable until the harness's open question 2 is decided. → The same gate as Juniper Bay: the full run waits for it (task 8.3).
- **FiQA's seed time.** Embedding 57,638 passages on the CPU may take hours. → Seed once, on its own stack; the time is measured in task 8.5 and written into the docs.
- **Exclusive stacks.** Switching sets means re-seeding. → Stated in the docs; the harness refuses a mixed stack, so a mistake costs time, not a wrong number.

## Open questions

1. **FiQA's licence (owner).** May Intelliware publish FiQA retrieval scores under the organisers' "non-commercial use" terms? *Default taken:* FiQA is supported and gated by an acknowledgement; no FiQA scorecard is committed or published until the owner decides. If the answer is no, a later change replaces FiQA with a permissively licensed finance retrieval set.
2. **Raw public results (owner).** Should public run folders be attached to a release, as Juniper Bay's are, given they quote articles and posts? *Default taken:* no; public scorecards hold only aggregates, IDs and flips.
3. **Confirmatory public hypotheses and a keep-rule guard (statistician).** D8's four questions. *Default taken:* none; public results are descriptive.
4. **The public instruction (owner).** The public instruction drops "You are an assistant to staff at Juniper Bay Financial Group" and adds "Keep the answer short: a name, a few words, or yes or no." *Default taken:* as written; it applies to every arm of a public run alike.
5. **Sample size for a published MultiHop-RAG figure (owner and statistician).** *Default taken:* 100 per type (about US$50); `SAMPLE=all` is about US$300.
