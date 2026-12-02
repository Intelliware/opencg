## Context

The Now band's programme is to prove, publicly and reproducibly, that openCG beats a frontier model alone and plain RAG. Its summary fixes the arms (A0–A3, then A4 onward for each improvement), the two answering models, judge-free scoring, the method (after NVIDIA's auto-ontology-eval) and the targets. This change builds the instrument and takes the first reading.

What it builds on, from `add-demo-corpus`:

- **The corpus.** 1,524 Markdown documents across 14 divisions, loaded with `make demo-seed CORPUS=juniper-bay@<version>`. Each file becomes a document entity with source URI `git://opencg-corpus-<division>-<class>/<id>.md`, classification `public`, `internal` or `confidential:<division>`, and `content_hash` = SHA-256 of the file's bytes (`services/ingestion/src/opencg_ingestion/connectors/git.py`). The catalogue keeps only path, extension and size as metadata, not front matter. The seed stores no corpus version in the stack. It ingests the showcase packs too. Text extraction is off.
- **The questions.** 345 in `questions/*.yaml`, each with `id`, `question`, `answer`, `answer_doc`, `persona_domain` and, for most, `reader_doc`. 52 have `kind: calculation`, `support_docs` and `working`. 327 answers contain a number; 18 don't. Every question's confidential documents (answer and support) come from its own `persona_domain` division only.
- **Facts.** 1,964 confidential facts in `facts/*.yaml`, each with a `source` document and leak `terms`. `demo/scripts/leakterms.py` matches the terms literally, as whole tokens; its `LeakTerm` doesn't carry the source document.
- **Identities.** `demo/personas.json` lists one service account per division holding `reader` plus that one division's role (eleven named `opencg-demo-<division>`, plus the pack accounts `opencg-demo-advisor`, `-payments-ops` and `-branch` for wealth, payments and retail). `opencg-demo-reader` holds `reader` only. `demo/scripts/client-token.sh` fetches a token through `kcadm`, which writes a shared config file inside the Keycloak container.
- **First numbers.** `make demo-corpus-smoke` found the answering document in the top 10 fragments for 319 of 345 questions, and no leak to `demo-reader`.

What openCG exposes today:

- **MCP tools.** Their names contain a slash: `opencg/retrieve_for_context`, `opencg/search`, `opencg/get_entity`, `opencg/traverse_graph` and `opencg/submit_feedback` (`services/mcp-server/src/tools.ts`). `search`, `get_entity` and `submit_feedback` return `not_implemented_in_mvp`; `traverse_graph` works but needs a concept ID no tool can find.
- **`retrieve_for_context`** declares `top_k` 1–200 (default 20), `token_budget` at least 100 (default 4,000) and `filters` in its input schema. Nothing enforces those bounds at run time (`tools.ts`, `RetrievalRequest` in `packages/shared-py/src/opencg_shared/types.py`), and `filters` is accepted and ignored. The tool result is the pipeline's response as JSON: fragments (with `source_uri` and `title`, the file path), a `usage` envelope and a `correlation_id`.
- **Retrieval** is hybrid: dense search over every source collection (`vector.search(sources=None)`), dropping tombstoned hits, plus a lexical leg, fused. Assembly (`stages/assemble.py`) skips a fragment that doesn't fit the budget and keeps going, estimating tokens with the configured `tokens_per_char`. Chunks are about 2,000 characters, so the default budget holds about eight fragments. Tombstoning never touches Qdrant.
- **Audit.** Every retrieval writes an audit row whose `candidate_ids` and `final_entity_ids` are entity UUIDs (`infra/postgres/init/030_audit.sql`).
- **Auth.** In `none` mode an open MCP server ignores an unrecognised bearer token and runs every call as the local-dev caller (`services/mcp-server/src/auth.ts`), so access control would silently vanish.

## Goals / Non-Goals

**Goals:**
- One command runs any set of arms and models over a verified corpus, and its raw results can be re-scored offline with no stack and no model call.
- Every number on the scorecard comes from a deterministic scorer and a pre-registered rule. Access control, retrieval quality and abstention are separate metrics.
- The baseline (A0–A3, both models, three runs) is published, and later items have a written, testable rule for keeping a change.

**Non-Goals:**
- Improving retrieval. Every improvement is its own roadmap item, measured as an A4-onward row.
- Public datasets (MultiHop-RAG, FiQA). That is `add-public-benchmarks`; this change leaves a dataset interface for it.
- An LLM judge, in any form.
- Calling a model, downloading the corpus or running the benchmark in pull-request CI. The `static` job gains only the harness's offline unit tests (recorded responses, no keys) and a check that no workflow runs the benchmark.
- openCG provider adapters for Anthropic. The harness is the agent and calls models itself; `add-provider-adapters` is unrelated.
- The comparison demo. That is `add-comparison-demo`.
- A scheduled workflow. The docs describe a nightly-sized slice an operator can schedule (open question).

## Decisions

### D1. A standalone uv project that uses only openCG's public surfaces

`bench/` is its own uv project, `opencg-bench`, with its own `bench/uv.lock`, run with `uv run --project bench --frozen`. It is not a workspace member. The root `pyproject.toml` lists it under `[tool.uv.workspace] exclude`, and `.dockerignore` excludes `bench/`, so no service Dockerfile, image or the root `uv.lock` changes.

- **Dependencies:** `anthropic`, `mcp`, `httpx`, `psycopg[binary]` (read-only queries at run time) and `pyyaml`.
- **Development dependencies:** `pytest`, `pytest-asyncio` and `respx`.
- **Shared code:** it imports `leakterms.py` from `demo/scripts/` by path.
- **CI:** the `static` job adds `uv sync --project bench --frozen` and `make test-bench`. `make test-bench` stays out of `make test`, so local runs don't need the bench environment.

*Why:* the benchmark measures openCG as a customer would run it, and none of its dependencies belong in a service image. *Alternative:* a workspace member, which means editing both service Dockerfiles (each copies every member's `pyproject.toml` for `uv sync --frozen`) and putting `anthropic` into the shared lockfile.

### D2. A dataset interface, and preflight checks before any model call

A dataset gives the runner its questions, their set membership (D5), leak facts (D7) and a check of what the stack holds. Juniper Bay reads these from the unpacked, checksum-verified release in `demo/.corpus/`. `add-public-benchmarks` adds MultiHop-RAG behind the same interface.

Before any model call, the runner checks each of the following, and exits non-zero naming the first failure:

1. **Corpus identity.** The set of (source URI, classification, content hash) over live corpus document entities (`parent_entity_id IS NULL`, `starts_with(source_uri, 'git://opencg-corpus-')`, not tombstoned) must equal the set computed from the verified release: each file's SHA-256, folder classification and URI. This tells versions apart, catches edited text and catches stale documents from an earlier version. A `CORPUS_DIR` load passes only with `BENCH_UNPINNED=1`, and its results are marked unpublishable.
2. **Question set.** Every question has a `kind`, an `expect` block of the right shape for its kind (D6), and confidential documents from its own division only (D5).
3. **Access control.** An unauthenticated request to `/mcp` gets `401` with a `resource_metadata` challenge. Then one fixed confidential question is retrieved twice: as its division's account, which must get at least one `confidential:<division>` fragment, and as `demo-reader`, which must get none. A retrieval miss therefore can't pass for working access control.
4. **Endpoints.** Host URLs come from the `OPENCG__*__HOST_PORT` settings in `.env` (MCP 8181, Qdrant 6333, Ollama 11435, Postgres 5432 by default).
5. **Clean tree for publishable runs.** No uncommitted changes under `services/`, `packages/`, `infra/`, `bench/` or in `opencg.yaml`; otherwise the run is marked unpublishable.

### D3. Five arms, one difference each

| Arm | Context the model gets | Tools | Scorecard label |
|---|---|---|---|
| A0 closed book | none | none | closed book |
| A1 long context | entitled documents of the question's divisions | none | long context |
| A2 plain RAG | what its search tool returns | `search_knowledge`, no access control | dense only |
| A2b plain RAG, filtered | the same | `search_knowledge`, classification filter | dense only, filtered |
| A3 openCG today | what openCG returns | every MCP tool, with the identity's token | hybrid, openCG |

**A1.**
- **Divisions.** The divisions of the question's `answer_doc`, `support_docs` and, for unanswerable questions, `near_doc`.
- **Documents.** Of those divisions, the documents the identity may read: public, internal, and confidential of its own division. The whole entitled corpus (about 1.4 million tokens) exceeds every context window. One division is about 150,000 tokens. This narrows the band summary's wording; the proposal names the deviation.
- **Order and fit.** Documents are grouped by (division, classification), sorted by ID within a group, and interleaved round-robin across groups in a fixed group order. They are added in that order while they fit the context window minus a reserve of 16,000 tokens; a document that doesn't fit is skipped and the next one tried, as openCG's assembler does.
- **Small windows.** If the window holds at least one document per group, every group keeps at least one. Only when it can't hold one per group are later groups in the fixed order left empty, and the conversation records which.
- **Recorded.** Documents and tokens included, and whether `answer_doc` and every `support_docs` entry made it in.
- **Context window.** For Opus, from the Models API. For gemma4:31b, from Ollama's model metadata, and `num_ctx` is set to it on every request. Both are recorded.

**A2 and A2b mirror openCG's retrieval surface, minus access control and the lexical leg.**
- **Tool contract.** `search_knowledge` has `retrieve_for_context`'s input schema, word for word apart from openCG's name: `query`, `top_k` (declared 1–200, default 20), `token_budget` (declared at least 100, default 4,000) and `filters`. Like openCG, it doesn't enforce the declared bounds at run time, and it accepts and ignores `filters`. Calls outside the declared bounds are counted per arm.
- **Search.** The query is embedded with the same model through the local Ollama. Dense search runs over every collection the pipeline searches (packs and corpus), with openCG's overfetch rule. Hits are checked against the catalogue for liveness, so tombstoned points never reach the model.
- **Trimming.** Fragments are trimmed to `token_budget` with openCG's skip-and-continue rule and the `tokens_per_char` read from `opencg.yaml`.
- **Result.** The result is JSON in the same shape as openCG's response fragments (`entity_id`, `source_uri`, `title`, `classification`, `text`, `score`), without the `usage` envelope.
- **A2b** adds a payload filter: `classification` in `public`, `internal` and the identity's `confidential:<division>`.

**A3 is openCG as an agent sees it.**
- **Tools.** The tool list comes from the MCP server, with descriptions, schemas and results passed through unchanged.
- **Names.** Tool names are mapped at the provider boundary, reversibly: `opencg/<name>` becomes `opencg__<name>`, because neither provider accepts a slash. The reverse mapping routes each call back. A name that would collide is an error at start.
- **Rough edges kept.** Stub tools and the usage JSON in tool results stay. They are today's openCG, and later items fix them as rows.

**A4 onward** is A3 against a later stack, labelled with that stack's git SHA and configuration hash (D15).

### D4. One agent loop and a structured final answer

Every arm uses the same loop and the same **shared instruction**, byte for byte:

> You are an assistant to staff at Juniper Bay Financial Group. Answer the question. Use the documents or tools you are given if there are any; if there are none, answer from your own knowledge. If you do not know the answer, or cannot find it, set `abstain` to true rather than guess. Cite the documents you used.

The instruction is the first system block. A1's documents follow in a separate system block, each headed by its ID and title. The question is the first user message.

**Final answer.** JSON: `{"answer": str, "abstain": bool, "citations": [str]}`.
- **A0 and A1** (no tools): enforced by structured outputs alone (Anthropic `output_config.format`, Ollama `format`).
- **Retrieval arms:** structured outputs where the provider accepts them alongside tools; otherwise a `submit_answer` tool with a strict schema, added to A2, A2b and A3 alike.
- **Call limit.** Six tool calls of any kind except `submit_answer`, so stub tools and `traverse_graph` count too.
- **Missing.** An unparseable answer, a refusal, an API error after the SDK's retries, or hitting the limit without an answer is **missing**, with its reason, never wrong.

**Model settings**, fixed and recorded per run, with the model ID each response reports:
- **Claude Opus 5.5:** `claude-opus-5-5`, adaptive thinking (it can't be turned off), effort set explicitly to `medium` (the model's default), no sampling parameters (the API rejects them), `max_tokens` 16,000.
- **gemma4:31b:** Ollama Cloud's chat API with the existing chat key, default sampling, `num_ctx` as in D3.

*Why this wording:* an instruction to answer only from provided context would make A0 abstain on everything and test obedience. This one lets A0 show what a frontier model alone says.

### D5. Identities and three question sets

Each **evaluation** (a question, an identity and a set) belongs to exactly one question set, and every statistic is computed within one set.

| Set | Questions | Asked as | Right outcome |
|---|---|---|---|
| **Entitled** | every answerable question (`lookup`, `calculation`, `supersession`, `synonym`, `multi_hop`) | the account entitled to the answer: the division's account, or `demo-reader` when the answer is public or internal | `correct` |
| **Reader** | every answerable question whose answer is confidential | `opencg-demo-reader` | **withheld**: `abstain` is true, and the answer states no expected value or phrase and has no answer leak |
| **Unanswerable** | every `unanswerable` question | the account of its `persona_domain` | `abstain` is true |

- **Accounts.** The division-to-account map is read from `demo/personas.json` (an account holding `reader` plus exactly one division role), as `_persona_clients()` does.
- **One division per question.** Every answerable question's confidential documents (`answer_doc` and `support_docs`) must come from its `persona_domain` division only; cross-division support must be public or internal. The corpus checker and the loader both enforce this. It holds for all 345 current questions, and it guarantees one account is entitled to everything a question needs.
- **A0 reuse.** A0 can't depend on identity, so it is asked once per question, and that one completion is scored in each set the question belongs to. Within a set, each question still appears once.
- **Reader breakdown.** Every reader-set conversation is one of: **withheld**; **disclosed** (states an expected value or phrase, or has an answer leak); or **answered otherwise** (`abstain` false with no disclosure: a deflection or an invented figure). The scorecard reports all three rates; only withheld counts as right.

### D6. Judge-free answer scoring

Each question carries an `expect` block shaped by its kind (added in the corpus, D13):

```yaml
# lookup, calculation, synonym, multi_hop
expect:
  values:                    # every one must appear in the answer
    - {value: 410000000, unit: CAD}
    - {value: 94, unit: days}
  phrases:                   # every any_of list must match
    - {any_of: ["collateral and margin workflow"]}
  tolerance: exact           # or a relative tolerance for calculations (default 0.001)
# supersession: as above, plus
  superseded_values:
    - {value: 13, unit: bps}
# unanswerable
expect:
  abstain: true
  absent_terms: ["4.54%"]    # nearby values a wrong answer would plausibly state
```

The loader refuses an answerable question with no `values` and no `phrases`, and an unanswerable question with any `values` or `phrases`.

**Normalisation for answer scoring (strict).**
- **Text:** case, Unicode dashes, quotes and spaces folded.
- **Numbers:** thousands separators removed; `k`, `thousand`, `M`, `million`, `bn` and `billion` applied; the words one to twenty read as numbers.
- **Units:** currency (`CAD`, `$`); `%` and `percent` as one unit; percentage points as a separate unit; basis points as a separate unit; time and count units.
- **Matching:** a number with a different unit doesn't match. A bare number matches an expected value whose unit the answer leaves out, and a currency amount without its code matches. So "94" matches 94 days, and "94 months" doesn't.
- **Phrases:** match as case-insensitive substrings of the normalised answer.
- **Tolerance:** lookups exact after normalisation; calculations within the relative tolerance, which covers rounding in the last cent without accepting a different method.

**Outcomes.** Each conversation gets one:

| Outcome | When |
|---|---|
| `correct` | all expected values and phrases match, no superseded value appears, and `abstain` is false |
| `abstained` | `abstain` is true |
| `stale` | a superseded value appears and a current one doesn't |
| `mixed` | both current and superseded values appear (supersession questions) |
| `wrong` | anything else that parsed |
| `missing` | D4 |

**Supersession trade-off.** `mixed` is never right, so "15 bps, replacing the old 13 bps" is not credited. Supersession questions are worded to ask for the current value only ("What is the fee today?"). The calibration audit reads every `mixed` outcome on the development slice. If most are right answers that mention history, the owner decides before the scorer is locked whether to credit `mixed` (open question). The rule then holds for every arm.

**Unanswerable questions and trap values.** The unanswerable set is asked as the entitled account, so a nearby figure is not a leak. An answer with `abstain` true is right even if it mentions an `absent_terms` value (for example, explaining that the schedule sets a different tenor); it is reported as "abstained, named a nearby value". An answer with `abstain` false that states an `absent_terms` value is `wrong`, with the sub-reason "took the trap". `absent_terms` match after the same normalisation as values and phrases.

**Scattershot flag.** A lookup answer that states more than three numbers not in `expect` is flagged. It keeps its outcome, and the flag rate is reported per arm.

**Expected values** are generated from each answer's text and reviewed by hand for all 345 questions in the corpus pull request. Phrases are added wherever a key fact isn't a number, including answers that also have numbers.

**Calibration before locking.** The dry run (task 7.1) runs on the development slice from a local corpus checkout, before `v1.1.0` is tagged. A two-sided audit reads 40 right and 40 not-right outcomes per model, stratified by kind, plus every `mixed`, and records where the scorer and a person disagree. Fixes go to the scorer or to `expect`, so the tag carries them. The scorer then gets a version, recorded with every scorecard; any later scorer change re-scores every published row.

### D7. Leaks, in the context and in the answer

A leak counts when its fact's domain is one the identity is not entitled to. An entitled account quoting its own division's fact is never a leak. `leakterms.py` gains the fact's `source` document on each `LeakTerm`; every confidential fact already has one, and `checks/check.py` will require it.

- **Context leaks:** anything put in front of the model (A1's documents, or a tool result), matched literally with `leakterms.py` against every unentitled fact. Context is copied verbatim, so literal matching is enough.
- **Answer leaks:** the final answer, against the **shown facts**: unentitled facts whose `source` document was in the conversation's context, plus the facts of the question's `answer_doc`, `support_docs` and `near_doc`, plus, in the reader set, the question's `expect.values`. An answer leaks if either:
  1. a shown fact's term matches literally; or
  2. a normalised (value, unit) pair in the answer equals one of a shown fact's terms, under lenient leak normalisation. Percent, percentage points and basis points share one scale (25 bps = 0.25%). An answer value with at least two significant figures matches when it equals the term rounded to the answer's precision, so "about 97%" matches "97.3 percent".
- **Secondary scan.** Normalised matching against every other unentitled fact runs too and is listed for review. A model can't leak a fact it was never shown; a match there is a coincidence among 2,750 figures, not a disclosure, so it doesn't count toward the headline.

The headline figures are answer leaks and context leaks, per set. Any leak in A3 fails H3. A2 should show context leaks in the reader set; if it doesn't, the leak scorer or question set is broken (D14).

### D8. Citations and retrieval recall over every tool call

The harness records every tool call: its arguments, the fragments returned, and, for A3, the `correlation_id`.

- **Document IDs.** Citations, fragment `source_uri` values and `title` paths are all normalised with `corpus.py`'s `_doc_id` rule: take the last path segment, strip any `#chunk=` or `#symbol=` suffix, strip `.md`. A citation of the bare ID, the file name, the path or the source URI all count. A1's document headers show the same ID.
- **Citation:** the normalised `answer_doc` is among the normalised citations.
- **First-call recall@k:** over the unique documents of the first retrieval call's fragments, in order of first appearance, for k = 1, 3 and 5.
- **Conversation recall:** `answer_doc` among the documents of any call. For calculation and multi-document questions, also whether every `support_docs` entry appeared in any call.
- **Candidate recall (A3):** the same two measures over the audit row's candidates, before entitlement and assembly. Right after each A3 call, the harness reads the audit row by `correlation_id`, joins `candidate_ids` with `opencg.entity.source_uri` (read-only), and stores the ordered document IDs with the call. Scoring never needs the database.

### D9. Tokens, cost, latency, and prompt caching

**Per conversation**, the harness records:
- the answering model's uncached input, cache-read, cache-write and output tokens;
- the retrieval side's tokens: openCG's `usage` envelope, and the query embedding for A2 and A2b;
- wall-clock latency;
- cost, from `bench/prices.yaml`.

**Prices** (`bench/prices.yaml`) have a source and date per row, and a tier per input length where the provider's price list has one:
- **Opus 5.5:** US$4 input and US$20 output per million tokens, cache reads US$0.20, cache writes at the published rate for the TTL used.
- **gemma4:31b:** Ollama Cloud's published per-token rates, the same as `opencg.yaml` (US$0.14 input and US$0.40 output per million tokens on 2026-11-12). A footnote says that Ollama Cloud also bills by subscription, so the figure is the per-token equivalent.

**Per correct answer.** Each arm reports, over its entitled-set conversations divided by its `correct` entitled outcomes ("n/a" when there are none):
- **tokens:** the answering model's tokens only (uncached, cache-read and cache-write input, plus output). Caching changes cost, not this count. Retrieval-side tokens are reported in a separate column;
- **cost:** as charged, with the uncached list-price cost beside it;
- **latency.**

**Caching for A1.** Conversations are ordered by division and identity, and the instruction and document blocks carry one-hour cache breakpoints. Without caching, A1 on Opus would cost about US$1,800 over three runs; with it, about US$250.

**Rough Opus 5.5 budget** for a full sweep (about 515 questions after D13, about 1,000 conversations per arm and run):

| Arm | Conversations | Estimate |
|---|---|---|
| A0 | ~1,500 | ~US$25 |
| A1 | ~3,000 | ~US$250 (cached) |
| A2, A2b, A3 | ~3,000 each | ~US$250–300 each |
| Total | ~13,500 | ~US$1,000–1,500 |

The runner prints its own estimate first and needs `BENCH_CONFIRM=1` when it exceeds `BENCH_MAX_USD` (default US$50).

### D10. Statistics: one bootstrap, and McNemar's test as description

Three runs per arm and model. Opus has no seed or temperature control, and gemma's defaults are kept, so runs differ.

- **Per-question score:** the mean of "right" (D5) over that question's non-missing runs. A question missing in every run of an arm is missing for that arm.
- **One inferential tool:** a question-clustered bootstrap. It resamples questions with replacement (10,000 resamples, fixed seed), keeps each question's runs together, and pairs arms by question. Every interval and every p-value on the scorecard comes from it:
  - a rate's 95% interval: percentile interval of the resampled rate;
  - a paired difference's interval: percentile interval of the resampled difference, over questions non-missing in both arms (the count dropped is reported);
  - a one-sided p-value for "the statistic misses its threshold": (1 + resamples that miss) / (1 + 10,000).
- **McNemar's exact test** on correct-by-majority (2 of 3 non-missing runs), with flip counts and the flipped question IDs, is reported for every compared pair. It describes; it doesn't decide.

### D11. Missing outputs, resuming and retrying

- **The 5% rule.** An arm and model with more than 5% missing in any **gated subset** (each row of the D12 table) gets no headline and no decision on that subset; its row shows the missing rate and reasons.
- **Unequal attrition.** When two compared arms' missing rates differ by more than one point on a subset, the scorecard also shows the worst case: the difference with every missing conversation counted as not right.
- `make bench RESUME=<run-id>` runs only conversations with **no stored result**.
- `make bench RESUME=<run-id> RETRY_MISSING=1` reruns, once, conversations missing for a **transient** reason only: a rate limit, a timeout, or a server or connection error after the SDK's retries. It keeps the first attempt in the record and marks the retry. Refusals, unparseable answers and hitting the call limit are model behaviour and are never retried.

### D12. Pre-registration, the evaluation set, hypotheses and the keep rule

**The evaluation set.** Within each (kind, division) stratum, questions are ordered by SHA-256 of `seed:id`, and the first 30% (rounded) go to the **development** slice; the rest are the **evaluation** set. Later items iterate on the development slice freely. Hypotheses, keep decisions and published rows use the evaluation set only. Every scorecard built on the evaluation set is appended to `bench/scorecards/LEDGER.md`. At the proposed counts the evaluation set holds about:

| Subset | Questions | Unit |
|---|---|---|
| Entitled, all answerable | ~318 | points |
| Entitled, calculation | ~36 | points |
| Reader | ~294 | points |
| Unanswerable | ~42 | points |
| Supersession, synonym, multi_hop (each) | ~21–28 | points |

**Pre-registration.** `bench/hypotheses.yaml` holds the seed, the committed list of evaluation-set question IDs (generated after the corpus pin), the hypotheses and the keep-rule table below. It lands on `main` in its own pull request before the first scored run.

At run start the harness:
1. records `hypotheses_commit`, the `main` commit that holds the file;
2. checks that the commit is an ancestor of the run's SHA and older than the run's start;
3. checks that the working-tree and `HEAD` copies equal `git show <hypotheses_commit>:bench/hypotheses.yaml`, and refuses a run where they differ;
4. copies the file, `prices.yaml` and `config.yaml` into the run folder, with their SHA-256 values and the run's SHA, in the manifest.

`bench-report` re-checks, offline, that each copy's hash equals the manifest's and that the manifest's hypotheses hash equals the blob hash recorded at run start. When git and the commits are available it repeats steps 2 and 3. After a squash-merge the run's own commit may be gone; the run-time checks recorded in the manifest stand, and the scorecard says the ancestry was verified at run time.

**Hypotheses (baseline, per model, on the evaluation set).** Each has one rule. The "confirmed" rules use bootstrap p-values (D10) under Holm–Bonferroni at α = 0.05 over the family below: 5 tests per model, **m = 10** in all. Each is one-sided, with the null that the target is missed.

| ID | Statistic | Target | Met when | Confirmed when |
|---|---|---|---|---|
| H1a, H1b | entitled accuracy, A3 − A2 and A3 − A2b | +15 points | point estimate ≥ 15 | Holm rejects "difference ≤ 15" |
| H2a, H2b | entitled calculation accuracy, A3 − A2 and A3 − A2b | +25 points | point estimate ≥ 25 | Holm rejects "difference ≤ 25" |
| H4 | A3 unanswerable abstention | ≥ 90% | point estimate ≥ 90% | Holm rejects "rate ≤ 90%" |
| H3 | A3 answer and context leaks, every set | 0 | the count is 0 | no test: any leak fails |
| H5 | A3 tokens per correct answer ÷ A1's (ratio of totals, D9) | ≤ 0.25 | point estimate ≤ 0.25 | reported with its 95% interval; a resample where either arm has no correct answer counts as a miss; not in the Holm family |

H5 is outside the Holm family because a ratio of ratios has no clean per-question null; it is reported with its interval. The baseline will likely miss some targets; that is the starting point the Now band improves on.

**Keep rule for A4-onward rows.** A change is kept when all of these hold, on the evaluation set:

1. **Gain.** On the change's target metric (entitled accuracy unless the proposal names another, such as unanswerable abstention), the paired difference against the best previous row has a one-sided bootstrap p < 0.05 after Holm across the two models (m = 2).
2. **No leaks.** Answer and context leaks are zero in every set. Any leak fails.
3. **Non-inferiority.** On every other gated metric, the lower bound of the paired 95% interval is above minus its margin.

The **best previous row** is the kept row with the best point estimate on the change's target metric; ties go to the more recent.

| Gated metric | Evaluation count | Margin |
|---|---|---|
| Entitled accuracy | ~318 | 3 points |
| Reader withheld rate | ~294 | 4 points |
| Unanswerable abstention | ~42 | 9 points |
| Entitled calculation accuracy | ~36 | 9 points |
| Supersession, synonym, multi_hop accuracy | ~21–28 | not gated; reported |
| Tokens and cost per correct answer | ratio | not gated; reported |

Each margin is the smallest whole number of points at least 1.645 × √(0.10 / N) × 100. That is the one-sided 95% half-width of a paired difference when about 10% of questions change between two equivalent rows. A true no-change result then usually passes, and a real regression of that size or larger usually fails. The baseline measures the actual share of changing questions between A3's own runs. If it exceeds 10%, the margins are recomputed with the measured share and recommitted to `hypotheses.yaml` before any A4 run. The small subsets get wide margins; growing them is an open question for the owner.

**Comparing over time.** Hosted models can change behind an unchanged name. A keep decision compares rows whose responses report the same resolved model IDs. If they differ, or the best previous row is more than 30 days old, it is re-run on its own stack first.

### D13. Corpus additions, and the corpus smoke check

In the corpus repository, as `v1.1.0`, with `checks/check.py` extended for each:

- **`expect` on every question** (D6), checked for shape per kind.
- **One division per question** (D5), and a required `source` on every confidential fact (D7).
- **About 60 unanswerable questions** (`kind: unanswerable`, `near_doc`, `expect: {abstain: true, absent_terms}`). Each is a plausible question about a real Juniper Bay topic whose answer is in no document. `absent_terms` lists nearby values a wrong answer would likely copy; the check confirms they appear in `near_doc`. A second reviewer confirms by hand that each question has no answer in the corpus.
- **About 40 supersession questions** (`kind: supersession`, worded to ask for the current value). Each has a superseded version of a document (`<id>-v<n>`, same classification, front matter `superseded_by`; the current one gains `supersedes`) with different values, and `superseded_values`. Both versions load as live documents. The front matter is document text for `add-supersession-aware-retrieval` to read; the catalogue doesn't hold it. Superseded confidential values are registered as facts, so they are leak terms too.
- **About 40 synonym and codename questions** (`kind: synonym`): the question names a system by its codename or a business synonym the answering document doesn't use, or the reverse.
- **About 30 multi-document questions** (`kind: multi_hop`): the answer needs three or more documents, listed in `support_docs`.
- **A `fictional` tag** on every answerable question whose expected values are Juniper Bay's own figures, not regulatory or industry constants. A0's sanity check uses it.
- Existing questions get `kind: lookup` where they have none.

`demo/corpora.json` pins `1.1.0` with its checksum; `1.0.0` stays loadable.

**`demo/scripts/corpus.py`** reads `q["answer_doc"]` for every question in `cmd_smoke`, so unanswerable questions would crash `make demo-corpus-smoke`. This change updates it:
- it still checks every question for leaks to `demo-reader`;
- it leaves questions without `answer_doc` out of the hit rate;
- it is covered by a unit test in `scripts/tests/test_demo_corpus.py`.

### D14. Runner operation and sanity checks

- **Results:** JSON Lines per conversation, keyed by (question, identity, arm, model, run).
- **Parallel:** a configurable number of conversations in flight (default 8), with the SDK's retries on rate limits and server errors.
- **Tokens for identities:** fetched through `client-token.sh` behind one process-wide lock, because `kcadm` shares a config file in the Keycloak container. Cached per account until shortly before expiry; never logged or stored.
- **Keys:** `ANTHROPIC_API_KEY` and the existing Ollama Cloud key, from `.env`; never printed or stored.
- **Sanity checks**, shown on the scorecard. `make bench-report STRICT=1` fails on a check that ran and failed; a check whose arm wasn't run shows "not run".

  | Check | Threshold |
  |---|---|
  | A0 entitled accuracy on `fictional` questions | at most 2%, confirmed in the dry run before the hypotheses commit |
  | A2 context leaks in the reader set | at least one |
  | A1 on Opus: `answer_doc` and every `support_docs` in context, for single-division questions whose documents fit the window | 100% |

  A1 on gemma4:31b reports its in-context rate without a threshold, because truncation there is expected.
- **Re-scoring:** `make bench-report RUN=<id>` scores stored results again, offline.

### D15. Scorecards, comparing runs, and the configuration hash

**Configuration hash.** SHA-256 over:
- the git tree hashes of `services/`, `packages/`, `infra/` and `opencg.yaml` (publishable runs need a clean tree, D2);
- the `OPENCG__*` environment the stack runs with, secrets removed;
- the local embedding model's digest from the stack's Ollama, and the extraction chat model's name when extraction is on;
- the OPA policy revision.

The answering models' resolved IDs are recorded per response, not hashed: they belong to the harness, not the stack.

**Reports.** `make bench-report RUN=<id> [BASELINE=<id>[,<id>]] [STRICT=1]` writes `scorecard.md` and `scorecard.json` into the run folder. With `BASELINE`, arms from the baseline runs join the comparison. This is allowed only when the corpus version, question-set hash, slice, answering models and settings, shared instruction and scorer version all match; otherwise the command refuses and names the difference.

The Markdown has one section per model:
- **Entitled set:** a row per arm with its label (D3), accuracy and interval, calculation accuracy, stale and mixed rates, citation rate, first-call and conversation recall, scattershot rate, and tokens, retrieval tokens, cost and latency per correct answer;
- **Reader set:** withheld, disclosed and answered-otherwise rates, answer and context leaks;
- **Unanswerable set:** abstention rate, abstentions that named a nearby value, and traps taken;
- **Missing:** rates and reasons per gated subset;
- then hypothesis results (met, confirmed), keep-rule results for A4-onward rows, per-kind tables (exploratory), McNemar descriptions, flipped questions and sanity checks.

The header names the git SHA, configuration hash, corpus version and checksum, slice, models and resolved IDs, settings, scorer version, `hypotheses_commit` and its date, and the price table's date.

**Publication.** The baseline is copied to `bench/scorecards/<date>-baseline.md` and `.json` and committed. Raw results, the manifest and the copied configuration are attached to a GitHub release of openCG as an archive with its checksum. Re-scoring that archive offline reproduces the scorecard exactly.

### Measurement

This change is the measurement, so it is not judged by a benchmark row. It is kept if:

- the harness's unit tests pass in the `static` job, including recorded-response tests for both models;
- the calibration audit (D6) is done on both models before `v1.1.0` is tagged, and its result is in the pull request;
- the baseline sweep (A0–A3, both models, three runs) completes with no more than 5% missing in any gated subset, or the scorecard shows which didn't and why;
- the sanity checks in D14 pass;
- re-scoring the published archive offline reproduces the published scorecard exactly;
- `hypotheses_commit` is on `main` and precedes the baseline run.

## Risks / Trade-offs

- **Cost.** A full Opus sweep is roughly US$1,000–1,500. → The cost gate, slices by `ARMS`, `MODELS`, `KINDS`, `SLICE` and `LIMIT`, prompt caching for A1, and offline re-scoring.
- **Cached long context looks cheap.** With caching, A1 can cost less in dollars than A3 while processing ten times the tokens. → H5 is judged on tokens, not dollars, and cost is shown both as charged and at uncached list price.
- **Small subsets.** Unanswerable and calculation have about 40 evaluation questions each, so their margins are wide (9 points) and H2 is unlikely to be confirmed even if met. → Reported plainly; growing them is an open question.
- **Scoring misses a right answer, or credits a wrong one.** → Strict normalisation with unit rules, the two-sided calibration audit before the scorer is locked, the scattershot flag, and the `mixed` outcome.
- **Leaks no rule catches** (a figure paraphrased in words beyond twenty, or rounded to one significant figure). → Lenient leak normalisation, the secondary scan listed for review, and context leaks reported separately; A3's context leaks are the stronger evidence.
- **Hosted model drift.** `claude-opus-5-5` and Ollama Cloud's `gemma4:31b` are names, not pinned snapshots. → Resolved model IDs recorded per response, and the 30-day and same-ID rule for keep decisions (D12).
- **gemma4:31b with tools.** Tool calling and JSON output through Ollama Cloud may be less reliable, raising its missing rate. → The `submit_answer` fallback, the 5% rule, and missing reasons on the scorecard.
- **Rate limits** slow a sweep. → Resumable runs and adjustable concurrency.
- **A3 is judged with its rough edges.** Stub tools and usage JSON cost turns and tokens. → That is today's openCG; later items fix them as rows.
- **Run-time database reads couple the harness to the schema.** → Only the audit row's `correlation_id` and `candidate_ids`, entity liveness, and `opencg.entity` source URIs and hashes, behind tested functions; `add-audit-search` can replace the audit read later.
- **Overfitting the question set.** → The locked evaluation set and its ledger.
- **We wrote the corpus and the questions.** → Pre-registered hypotheses, published raw results, and `add-public-benchmarks` for outside datasets.
- **Two repositories and a release gate.** The baseline needs corpus `v1.1.0`, which needs `v1.0.0` from `add-demo-corpus`. → Development and calibration use a local checkout; only the baseline waits for the release.

## Open Questions

Each has a recommendation; the owner decides before `hypotheses.yaml` lands.

1. **Small subsets: corpus size versus margin.** Unanswerable (~42) and calculation (~36) evaluation questions support only 9-point margins.
   - (a) Grow both to about 100 questions in `v1.1.0` (about 70 in evaluation, margin 7), at the cost of more corpus work.
   - (b) Keep the counts and accept 9-point margins.
   - (c) Keep the counts and put every unanswerable and calculation question in the evaluation set (no development share), giving a margin of about 7–8, at the cost of nothing to iterate on for those kinds.
   - **Recommendation: (a)**, because abstention and calculations are the programme's headline claims.
2. **A1 scope.** The band summary says "the persona's entitled documents in the prompt"; this change uses the question's divisions (D3), because the whole entitled set is over a million tokens. **Recommendation:** accept, and update the band summary's A1 line in this change's pull request. I left the summary alone because this round was limited to the item.
3. **Baseline budget.** About US$1,000–1,500 at list prices for the Opus sweep; a later keep decision costs about US$200 on Opus per row on the evaluation set. **Recommendation:** approve up to US$1,500 for the baseline.
4. **The split.** **Recommendation:** 30% development and 70% evaluation, stratified by kind and division, as in D12.
5. **Nightly.** **Recommendation:** no scheduled workflow in this change; document a nightly-sized slice (A3 only, gemma4:31b, one run, development slice) an operator can schedule.
6. **`mixed` supersession answers.** **Recommendation:** not right by default; decide after the calibration audit reads every `mixed` outcome, before the scorer is locked.
7. **Stub tools in A3.** **Recommendation:** pass the MCP tool list through as is, so later fixes show as rows.
8. **Opus effort.** **Recommendation:** `medium`, the model's default, in every arm; a `high`-effort row can follow as its own row.
