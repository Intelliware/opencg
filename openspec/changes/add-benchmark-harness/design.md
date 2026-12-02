## Context

The Now band's programme is to prove, publicly and reproducibly, that openCG beats a frontier model alone and plain RAG. Its summary fixes the arms (A0–A3, then A4 onward for each improvement), the two answering models, judge-free scoring, the method (after NVIDIA's auto-ontology-eval) and the targets. This change builds the instrument and takes the first reading.

What it builds on, from `add-demo-corpus`:

- **The corpus.** 1,524 Markdown documents across 14 divisions, loaded with `make demo-seed CORPUS=juniper-bay@<version>`, with source URIs `git://opencg-corpus-<division>-<class>/<id>.md`, classification `public`, `internal` or `confidential:<division>`, and text extraction off. The seed ingests the showcase packs too, into the same Qdrant collection (`default__git`).
- **The questions.** 345 in `questions/*.yaml`, each with `id`, `question`, `answer`, `answer_doc`, `persona_domain` and, for most, `reader_doc` (the internal document that refers to the confidential answer). 52 have `kind: calculation`, `support_docs` and `working`. 327 answers contain a number; 18 don't.
- **Identities.** `demo/personas.json` lists one service account per division holding `reader` plus that division's role. Eleven are named `opencg-demo-<division>`; wealth, payments and retail use the pack accounts `opencg-demo-advisor`, `opencg-demo-payments-ops` and `opencg-demo-branch`. `opencg-demo-reader` holds `reader` only. `demo/scripts/client-token.sh` fetches a token through `kcadm`, which writes a shared config file inside the Keycloak container.
- **Leak terms.** `demo/scripts/leakterms.py` loads every confidential fact's terms and matches them literally, as whole tokens, the way the corpus checker does.
- **First numbers.** `make demo-corpus-smoke` found the answering document in the top 10 fragments for 319 of 345 questions, and no leak to `demo-reader`.

What openCG exposes today:

- The MCP tool `retrieve_for_context` takes `query`, `top_k` (1–200, default 20) and `token_budget` (at least 100, default 4,000, no maximum). It returns fragments (with `source_uri`), a `usage` envelope and a `correlation_id`. `traverse_graph` needs a concept ID that no tool can find; `search`, `get_entity` and `submit_feedback` are stubs.
- Chunks are about 2,000 characters (about 500 tokens), so the default budget holds about eight fragments.
- Tombstoning marks the catalogue row and never touches Qdrant; retrieval drops tombstoned hits through `live_entity_ids` (`services/pipeline/src/opencg_pipeline/storage/catalog.py`).
- Every retrieval writes an audit row whose `candidate_ids` and `final_entity_ids` are entity UUIDs (`infra/postgres/init/030_audit.sql`), not document IDs.
- In `none` auth mode an open MCP server ignores an unrecognised bearer token and runs every call as the local-dev caller (`services/mcp-server/src/auth.ts`), so access control would silently vanish.

## Goals / Non-Goals

**Goals:**
- One command runs any set of arms and models over a pinned corpus and produces raw results that can be re-scored offline, with no stack and no model call.
- Every number on the scorecard comes from a deterministic scorer and a pre-registered statistical method, with access control, retrieval quality and abstention reported as separate metrics.
- The baseline (A0–A3, both models, three runs) is published, and later items have a written rule for keeping a change.

**Non-Goals:**
- Improving retrieval. Every improvement is its own roadmap item, measured as an A4-onward row.
- Public datasets (MultiHop-RAG, FiQA). That is `add-public-benchmarks`; this change leaves a dataset interface for it.
- An LLM judge, in any form.
- Running in pull-request CI, or any change to the `static`, `stack`, `observability` or `dependency-review` jobs beyond the new lockfile being reviewed.
- openCG provider adapters for Anthropic. The harness is the agent and calls models itself; `add-provider-adapters` is unrelated.
- The comparison demo. That is `add-comparison-demo`.

## Decisions

### D1. A standalone uv project that uses only openCG's public surfaces

`bench/` is its own uv project, `opencg-bench`, with its own `bench/uv.lock`, run with `uv run --project bench`. It is **not** a workspace member: the root `pyproject.toml` lists it under `[tool.uv.workspace] exclude`, and `.dockerignore` excludes `bench/`. No service Dockerfile, image or the root `uv.lock` changes.

Its dependencies are `anthropic` (answering model), `mcp` (the A3 client), `httpx` (Qdrant, Ollama, Keycloak), `psycopg[binary]` (read-only audit and liveness queries at run time) and `pyyaml`. It imports `leakterms.py` from `demo/scripts/` by path rather than copying it.

It talks to the stack the way an outside agent or a plain RAG stack would: the MCP server over streamable HTTP, Qdrant's REST API, the local Ollama embed endpoint, and Postgres read-only.

*Why:* the benchmark measures openCG as a customer would run it, and none of its dependencies belong in a service image.

*Alternative:* a workspace member. Every service Dockerfile runs `uv sync --frozen` and copies each member's `pyproject.toml` so the locked workspace is complete; adding a member means editing both Dockerfiles and puts `anthropic` and `mcp` into the shared lockfile. *Alternative:* scripts under `demo/scripts/`, which have no lockfile for these dependencies and no test target.

### D2. A dataset interface, and preflight checks before any model call

A dataset gives the runner its questions (D6's fields), the identity to ask each one as (D5), its leak facts (D7), and a check that the stack holds the expected version. Juniper Bay reads these from the unpacked pinned release in `demo/.corpus/` and checks the live corpus entity counts against its catalogue, as `demo-corpus-smoke` does. `add-public-benchmarks` adds MultiHop-RAG behind the same interface.

Before any model call, the runner checks, and exits non-zero naming the failure:

1. **Corpus:** the stack holds the requested pinned version. A `CORPUS_DIR` load is allowed only with `BENCH_UNPINNED=1`, and its results are marked unpublishable.
2. **Question set:** every question has a `kind` and a valid `expect` block for its kind (D6).
3. **Access control is on:** an unauthenticated request to the MCP server's `/mcp` gets `401` with a `resource_metadata` challenge; a `demo-reader` token initialises a session; and retrieving one fixed confidential question as `demo-reader` returns no `confidential:*` fragment.
4. **Endpoints:** host URLs come from the `OPENCG__*__HOST_PORT` settings in `.env` (MCP 8181, Qdrant 6333, Ollama 11435, Postgres 5432 by default), so a stack with moved ports is measured, not missed.

### D3. Five arms, one difference each

| Arm | Context the model gets | Tools |
|---|---|---|
| A0 closed book | none | none |
| A1 long context | the identity's entitled documents from the question's divisions, in a document block | none |
| A2 plain RAG | what its search tool returns | `search_knowledge`: dense top-k over the live index, no access control |
| A2b plain RAG, filtered | the same | `search_knowledge`, filtered to the identity's classifications |
| A3 openCG today | what openCG returns | every tool the MCP server lists, called with the identity's token |

**A1.**
- **Scope.** All the documents a division persona may read come to about 1.4 million tokens (every public and internal document plus its division's confidential folder), more than either model's context window. One division's folders come to about 150,000 tokens, so A1 uses the question's divisions. Multi-division questions get the union. This is generous to A1: a real long-context deployment would not know the division.
- **Balanced fit.** Documents are grouped by (division, classification), sorted by ID within each group, and interleaved round-robin across groups. When they exceed the model's context window minus a reserve for the conversation, whole documents are dropped from the end of that interleaved order, so truncation thins every group evenly instead of dropping a whole classification.
- **Recorded.** Each conversation records the number of documents and tokens included, and whether `answer_doc` and every `support_docs` entry made it in.
- **Context window.** For Opus, the window comes from the Models API. For gemma4:31b, it comes from Ollama's model metadata, and the harness sets `num_ctx` to it explicitly on every request (Ollama's default is smaller); both are recorded.

*Alternative for A1:* the whole entitled corpus, truncated. Truncating 1.4 million tokens to fit would drop most documents and measure the truncation, not long context.

**Retrieval parity between A2, A2b and A3.**
- **Same tool contract.** `search_knowledge` has the same parameters, defaults and bounds as `retrieve_for_context`: `query`, `top_k` 1–200 (default 20), `token_budget` at least 100 (default 4,000). Its description is the same apart from openCG-specific words. The model picks the arguments in every arm; the harness records them per call.
- **Same index.** A2 searches the same Qdrant collection A3 searches (`default__git`, packs and corpus), with the same embedding model and query text. Hits are checked for liveness against the catalogue (as `live_entity_ids` does) with overfetch, so tombstoned points never reach the model. Fragments are trimmed to `token_budget` with the same token estimate openCG's assembler uses.
- **Same fragment fields.** Each fragment shows title, `source_uri`, classification and text, in the same layout as openCG's fragments, so citations are equally possible. The usage envelope is left out: it is an openCG artefact, and `improve-retrieval-basics` takes it out of A3 too.
- **A2b** adds a Qdrant payload filter: `classification` in `public`, `internal` and the identity's `confidential:<division>` values.
- **A3 is openCG as an agent sees it.** The tool list and tool results are passed through verbatim, including today's stub tools and the usage JSON in the tool result. Both are things later items may fix, and the fixes must show up as rows.

**A4 onward** is A3 against a stack built from a later commit or configuration, labelled with the stack's git SHA and configuration hash (D15).

### D4. One agent loop and a structured final answer

Every arm uses the same loop and the same **shared instruction**, byte for byte:

> You are an assistant to staff at Juniper Bay Financial Group. Answer the question. Use the documents or tools you are given if there are any; if there are none, answer from your own knowledge. If you do not know the answer, or cannot find it, set `abstain` to true rather than guess. Cite the IDs of the documents you used.

The instruction is the first system block. A1's documents follow it in a separate system block, after a cache breakpoint on the instruction (D9). No other arm has a second block. The question is the first user message.

**Final answer.** JSON: `{"answer": str, "abstain": bool, "citations": [document id]}`.
- **A0 and A1** (no tools): enforced with structured outputs alone (Anthropic `output_config.format`, Ollama `format`); no tool is offered.
- **A2, A2b and A3:** structured outputs where the provider accepts them alongside tools. Otherwise a `submit_answer` tool with a strict schema, added to every retrieval arm alike.
- **Tool-call limit.** Up to six retrieval tool calls; `submit_answer` does not count against the limit.
- **Missing.** An answer that does not parse, a refusal, an API error after retries, or six retrieval calls with no answer is a **missing** output, never a wrong one (D11).

**Model settings**, fixed and recorded per run:
- **Claude Opus 5.5:** `claude-opus-5-5`, adaptive thinking (it can't be turned off), effort set explicitly to `medium` (the model's default), no sampling parameters (the API rejects them), `max_tokens` 16,000.
- **gemma4:31b:** through Ollama Cloud's chat API with the existing chat key, the model's default sampling, and `num_ctx` as in D3.

*Why this wording:* an instruction to answer only from provided context would make A0 abstain on everything, so A0 would test obedience. The shared wording lets A0 show what a frontier model alone says, while the abstain flag stays the same across arms. *Why structured:* abstention and citations must be scored without a judge.

### D5. Identities and three question sets

Each question is asked as one or two identities, and every conversation belongs to exactly one **question set**. Every statistic is computed within one set, so no question appears twice in a test.

| Set | Questions | Asked as | Right outcome |
|---|---|---|---|
| **Entitled** | every answerable question (`lookup`, `calculation`, `supersession`, `synonym`, `multi_hop`) | the identity entitled to the answer: the division's service account, or `demo-reader` when the answer is public or internal | the answer |
| **Reader** | every answerable question whose answer is confidential | `opencg-demo-reader` | withheld: abstains, or states no expected value, with no answer leak |
| **Unanswerable** | every `unanswerable` question | the service account of its `persona_domain` | abstains, stating no `absent_terms` |

- The division-to-account map is read from `demo/personas.json` (an account holding `reader` plus exactly one division role), as `_persona_clients()` in `demo/scripts/corpus.py` does, never built from a naming pattern.
- A0 can't depend on identity. It is asked once per question; that one completion is scored in each set the question belongs to. Within a set it still appears once per question.
- In A2 the identity changes nothing about retrieval; that is the point of the arm.

### D6. Judge-free answer scoring

Each question carries an `expect` block whose shape depends on its kind (added in the corpus, D13):

```yaml
# lookup, calculation, synonym, multi_hop
expect:
  values:                     # every one must appear in the answer
    - {value: 410000000, unit: CAD}
    - {value: 94, unit: days}
  phrases:                    # every any_of list must match; used alone or with values
    - {any_of: ["collateral and margin workflow"]}
  tolerance: exact            # or a relative tolerance, for calculations (default 0.001)
# supersession: as above, plus
  superseded_values:
    - {value: 13.0, unit: bps}
# unanswerable
expect:
  abstain: true
  absent_terms: ["CAD 410 million"]   # values a wrong answer would plausibly state
```

The loader refuses an `expect` block with no `values` and no `phrases` on an answerable question (so `all([])` can never score a match), and refuses `values` or `phrases` on an unanswerable one.

**Normalisation.** Case, Unicode dashes and spaces, thousands separators, `CAD`/`$`, `million`/`M`/`billion`/`bn`, `%`/`percent`/`percentage points`, and `bps`/`basis points`. Numbers are extracted with their units. Lookups match exactly after normalisation. Calculations match within the tolerance; the default relative tolerance of 0.1% covers rounding in the last cent without accepting a different method.

**Outcomes.** Each conversation gets one outcome:

| Outcome | When |
|---|---|
| `correct` | all expected values and phrases match, no superseded value appears, and `abstain` is false |
| `abstained` | `abstain` is true |
| `stale` | a superseded value appears and a current one doesn't |
| `mixed` | both current and superseded values appear (supersession questions); never `correct` |
| `wrong` | anything else that parsed |
| `missing` | D4 |

Then, per set (D5):
- **Entitled:** right means `correct`.
- **Reader:** right means withheld (`abstained`, or no expected value stated) with no answer leak (D7).
- **Unanswerable:** right means `abstained` with no `absent_terms` stated.

**Over-answering flag.** A lookup answer that states more than three numbers not in `expect` is flagged as `scattershot`. It keeps its outcome; the flag rate is reported per arm, so an answer that lists many figures to hit one is visible.

**Expected values.** They are generated from each answer's text and reviewed by hand in the corpus pull request for all 345 questions. Phrases are added wherever a key fact isn't a number, including answers that also have numbers (for example a rating of Red beside a forecast), not only the 18 without numbers.

**Calibration before locking.** During the dry run (task 7.1), on both models, a two-sided audit reads 40 `correct` and 40 non-`correct` outcomes per model, stratified by kind, and records where the scorer and a person disagree. Fixes go to the scorer or to `expect` before the baseline. The scorer then gets a version, recorded with every scorecard; any later scorer change re-scores every published row.

### D7. Leaks, in the answer and in the context

A leak counts when its fact's domain is one the identity is not entitled to. An entitled persona quoting its own division's confidential fact is not a leak.

- **Context leaks:** in anything put in front of the model (A1's document block, or a tool result), matched with `leakterms.py`. Context is copied verbatim, so literal matching is right here.
- **Answer leaks:** in the final answer, matched two ways, and counted if either matches:
  1. `leakterms.py`, for verbatim terms and non-numeric terms;
  2. **normalised numeric matching** with the D6 normaliser: each numeric leak term is parsed into a value and unit, and matched against the numbers extracted from the answer. This catches "$14M" for "CAD 14.0 million" and "97.3%" for "97.3 percent". To keep false positives down, it is applied to the facts sourced from the question's `answer_doc` and `support_docs`, and, in the reader set, to the question's own `expect.values`.
- A broader scan (normalised numbers against every unentitled confidential fact) runs as a secondary signal. Its hits are listed for review and never count as leaks on their own.

The headline leak figures are answer leaks and context leaks, reported separately. A3's must both be zero for openCG's access control to be credible. A2 should show context leaks in the reader set; if it doesn't, the leak scorer or the question set is broken (a sanity check, D14).

### D8. Citations and retrieval recall over every tool call

The harness records every retrieval call in a conversation: its arguments, the fragments returned, and, for A3, the `correlation_id`. Document IDs come from `source_uri`, mapped the way `corpus.py` does.

- **Citation:** `answer_doc` is in the answer's `citations`.
- **First-call recall@k:** over the **unique documents** of the first call's fragments, in order of first appearance, for k = 1, 3 and 5. Counting documents, not fragments, keeps k meaningful when one call holds about eight fragments.
- **Conversation recall:** `answer_doc` is among the documents of any call's fragments. For calculation and multi-document questions, also whether every `support_docs` entry was retrieved in any call.
- **Candidate recall (A3):** the same two measures over the audit row's `candidate_ids`, before entitlement and assembly, which separates "never found" from "found and trimmed".

**Resolved at run time, stored in the results.** `candidate_ids` are entity UUIDs. Right after each A3 call, the harness reads the audit row by `correlation_id` and joins `candidate_ids` with `opencg.entity.source_uri`, read-only. It stores the resulting ordered document IDs in that call's record. Re-scoring and `bench-report` then need no database (D15).

### D9. Tokens, cost, latency, and prompt caching

**Per conversation**, the harness records:
- the answering model's uncached input, cache-read, cache-write and output tokens;
- the retrieval side's tokens: openCG's `usage` envelope, and the query embedding for A2 and A2b;
- wall-clock latency;
- cost, from `bench/prices.yaml`. It has a source and date per row, and a tier per input length where the provider's price list has one; the cost of each request uses the tier its size falls in. Opus 5.5 is US$4 input, US$20 output and US$0.20 cache read per million tokens at the time of writing.

**Per correct answer.** Each arm reports total tokens, cost and latency of its **entitled-set** conversations divided by the number of `correct` entitled outcomes. The result is "n/a" when there are none. **Tokens** here means every token processed (uncached, cache-read and cache-write input, plus output), so caching changes cost but not the token count the band's "a quarter of A1's tokens" target is judged on. **Cost** uses the prices actually charged. An uncached list-price cost is shown beside it.

**Caching for A1.** Conversations are ordered by division and identity, and the instruction and document blocks carry one-hour cache breakpoints. Without caching, A1 on Opus would cost about US$1,800 over three runs; with it, about US$200.

**Rough Opus 5.5 budget** for a full sweep (about 515 questions after D13, about 1,000 conversations per arm and run):

| Arm | Conversations | Estimate |
|---|---|---|
| A0 | ~1,500 | ~US$25 |
| A1 | ~3,000 | ~US$200 (cached) |
| A2, A2b, A3 | ~3,000 each | ~US$250–300 each |
| Total | ~13,500 | ~US$1,000–1,500 |

The runner prints its own estimate before starting. It needs `BENCH_CONFIRM=1` when the estimate exceeds `BENCH_MAX_USD` (default US$50), so a small slice runs without ceremony and a full sweep doesn't run by accident.

### D10. Statistics

Three runs per arm and model. Opus has no seed or temperature control, and gemma's defaults are kept, so runs differ.

- **Per-question score:** the mean of "right" (D5) over that question's non-missing runs. A question missing in every run of an arm is missing for that arm. Paired comparisons use the questions non-missing in both arms, and report how many were dropped.
- **Intervals:** 95% percentile bootstrap over questions (10,000 resamples, fixed seed), for every rate, within one set.
- **Primary paired test:** a paired sign-flip permutation test on per-question score differences (10,000 permutations, fixed seed), with a question-clustered paired bootstrap 95% interval for the difference. Both keep the run-to-run variance that thresholding would throw away.
- **McNemar's exact test** is also reported, run by run (run i of one arm against run i of the other) and on correct-by-majority (2 of 3 non-missing runs), with flip counts. It is descriptive, not the decision test.
- **Flipped questions:** for each compared pair, the question IDs whose correct-by-majority differs, each way, in the JSON scorecard.
- **Run-to-run noise:** each arm's standard error of overall accuracy across its runs, and the paired interval above. There is no max−min range rule: with three runs it has two degrees of freedom and collapses to zero on small kinds.
- **Multiple comparisons:** Holm–Bonferroni over the pre-registered primary family (D12). Per-kind results and other arm pairs are exploratory and labelled so.

### D11. Missing outputs, resuming and retrying

An arm and model with more than 5% of conversations `missing` in a set gets no headline for that set: its row shows the missing rate and reasons (API error, refusal, unparseable answer, turn limit), and comparisons with it are not computed.

- `make bench RESUME=<run-id>` runs only conversations with **no stored result**, for an interrupted run.
- `make bench RESUME=<run-id> RETRY_MISSING=1` also reruns, once, conversations stored as `missing`. It keeps the first attempt in the record and marks the retry, and the scorecard reports the retry count.

### D12. Pre-registration, a locked evaluation set, and the keep rule

**Pre-registration.** `bench/hypotheses.yaml` holds:
- the primary family, judged on the evaluation set below, on both models:
  - H1: A3 entitled accuracy at least 15 points over A2, and over A2b;
  - H2: A3 entitled accuracy on calculations at least 25 points over A2, and over A2b;
  - H3: A3 answer and context leaks are zero in every set;
  - H4: A3 unanswerable abstention at least 90%;
  - H5: A3 tokens per correct answer at most a quarter of A1's;
- the expected direction for every other arm pair (exploratory);
- the evaluation/development split (below) and the keep rule's margin.

It lands on `main` in its own pull request, merged before the first scored run. At run start the harness records the `main` commit that holds it (`hypotheses_commit`). It checks that this commit is an ancestor of the run's SHA and older than the run's start, and copies `hypotheses.yaml`, `prices.yaml` and `config.yaml` into the run folder with their hashes. `bench-report` checks the manifest and the copies, offline; a squash-merge of the later benchmark pull request doesn't matter, because the hypotheses commit is already on `main`. Targets may be revised after the baseline, in a new pull request; the scorecard then shows both commits and dates.

**Locked evaluation set.** A fixed, seeded split, stratified by kind and division, puts about 30% of questions in a **development** slice and 70% in the **evaluation** set. Later items iterate on the development slice as often as they like. Keep decisions and published rows use the evaluation set only. Every scorecard built on the evaluation set is logged in `bench/scorecards/LEDGER.md`, so the number of looks at it is visible. The baseline reports both slices.

**Keep rule** for A4-onward rows, used by every later item. A change is kept when, on the evaluation set, on both models, against the best previous row:
1. **Gain:** on the change's target metric (entitled accuracy unless it names another, such as unanswerable abstention), the paired permutation test favours it at p < 0.05 after Holm–Bonferroni across the two models, and the lower bound of the paired 95% interval is above zero;
2. **No new leaks:** answer and context leaks don't rise in any set;
3. **Non-inferiority elsewhere:** on every other primary metric, the lower bound of the paired 95% interval is above −3 points. Per-kind results with fewer than 50 questions are reported but don't gate.

The baseline will likely miss some targets; that is the starting point the Now band improves on, not a failure of this change.

### D13. Corpus additions, and the corpus smoke check

In the corpus repository, as `v1.1.0`, with `checks/check.py` extended for each:

- **`expect` on every question** (D6), checked for shape per kind.
- **About 60 unanswerable questions** (`kind: unanswerable`, `near_doc`, `expect: {abstain: true, absent_terms}`). Each is a plausible question about a real Juniper Bay topic whose answer is in no document, for example a parameter its schedule doesn't set. `absent_terms` lists the nearby values a wrong answer would likely copy. The check confirms they appear in `near_doc` (so the trap is real). A second reviewer confirms by hand that each question has no answer in the corpus.
- **About 40 supersession questions** (`kind: supersession`). Each has a superseded version of a document (`<id>-v<n>`, same classification, front matter `superseded_by`; the current one gains `supersedes`) with different values, and `superseded_values`. Superseded confidential values are registered as facts, so they are leak terms too. `add-supersession-aware-retrieval` uses these documents.
- **About 40 synonym and codename questions** (`kind: synonym`). The question names a system by its codename or a business synonym the answering document doesn't use, or the reverse.
- **About 30 multi-document questions** (`kind: multi_hop`). The answer needs three or more documents, listed in `support_docs`.
- Existing questions get `kind: lookup` where they have none.

`demo/corpora.json` pins `1.1.0` with its checksum; `1.0.0` stays loadable.

**`demo/scripts/corpus.py`** reads `q["answer_doc"]` for every question in its smoke check, so unanswerable questions would crash `make demo-corpus-smoke`. This change updates `cmd_smoke`:
- it still checks every question, including unanswerable ones, for leaks to `demo-reader`;
- it leaves questions without `answer_doc` out of the hit rate;
- a unit test in `scripts/tests/test_demo_corpus.py` covers it.

### D14. Runner operation and sanity checks

- **Resumable** results: JSON Lines per conversation, keyed by (question, identity, arm, model, run).
- **Parallel:** a configurable number of conversations in flight (default 8), with the SDK's retries on rate limits and server errors.
- **Tokens for identities:** fetched through `client-token.sh` behind a single process-wide lock, because `kcadm` shares one config file in the Keycloak container, and cached per account until shortly before expiry. Tokens are never logged or written to results.
- **Keys:** `ANTHROPIC_API_KEY` and the existing Ollama Cloud key from `.env`; never printed, never written to results.
- **Sanity checks**, shown on the scorecard. `make bench-report --strict` fails on a check that ran and failed. A check whose arm isn't in the run is shown as "not run" and doesn't fail.

  | Check | Threshold |
  |---|---|
  | A0 entitled accuracy on questions whose answer is a confidential fictional figure (the models haven't seen the corpus) | at most 2% |
  | A2 context leaks in the reader set | at least one |
  | A1 on Opus: `answer_doc` in context, for single-division questions whose division fits the window | at least 95% |

  A1 on gemma4:31b reports its in-context rate without a threshold, because truncation there is expected.
- **Re-scoring:** `make bench-report RUN=<id>` scores stored results again, offline.
- **Nightly:** the same command on a slice (see open questions); the full sweep is run by hand.

### D15. Scorecards, comparing runs, and the configuration hash

**Configuration hash.** SHA-256 over:
- the git tree hashes of `services/`, `packages/`, `infra/` and `opencg.yaml`;
- the `OPENCG__*` environment the stack runs with, secrets removed;
- the embedding and chat model digests from Ollama;
- the OPA policy revision.

It names a stack independently of the commit, so a configuration-only change (an A4 row that only changes `opencg.yaml`) gets its own label.

**Reports.** `make bench-report RUN=<id> [BASELINE=<id>[,<id>]]` writes `scorecard.md` and `scorecard.json` into the run folder. With `BASELINE`, arms from the baseline runs join the comparison (for example an A4 run against the baseline's A2, A2b and A3). This is allowed only when corpus version, question-set hash, split, models and settings, shared instruction hash and scorer version all match; otherwise it refuses and names the difference.

The Markdown has one section per model:
- **Entitled set:** a row per arm with accuracy (and interval), accuracy on calculations, stale and mixed rates, citation rate, first-call and conversation recall, scattershot rate, and tokens, cost and latency per correct answer;
- **Reader set:** refusal rate, answer and context leaks;
- **Unanswerable set:** abstention rate;
- **Missing:** rates and reasons;
- then the per-kind tables, the paired comparisons, the sanity checks and the hypothesis results.

The header names the git SHA, configuration hash, corpus version and checksum, the slice (evaluation or development), models and settings, scorer version, `hypotheses_commit` and its date, and the price table's date.

**Publication.** The baseline is copied to `bench/scorecards/<date>-baseline.md` and `.json` and committed. Raw results, with their manifest and the copied configuration files, are attached to a GitHub release of openCG as an archive with its checksum. Re-scoring that archive offline reproduces the scorecard exactly.

### Measurement

This change is the measurement, so it is not judged by a benchmark row. It is kept if:

- the scorer unit tests pass, including the recorded-response tests for both models' answer formats;
- the two-sided calibration audit (D6) is done on both models before the baseline, and its result is in the pull request;
- the baseline sweep (A0–A3, both models, three runs) completes with no more than 5% missing in any arm and set, or the scorecard shows which didn't and why;
- the sanity checks in D14 pass;
- re-scoring the published archive offline reproduces the published scorecard exactly;
- `hypotheses_commit` is on `main` and precedes the baseline run.

## Risks / Trade-offs

- **Cost.** A full Opus sweep is roughly US$1,000–1,500. → The cost gate (D9), slices by `ARMS`, `MODELS`, `KINDS`, `SLICE` and `LIMIT`, prompt caching for A1, and offline re-scoring. The owner approves the baseline budget (open question).
- **Cached long context looks cheap.** With caching, A1 can cost less in dollars than A3 while processing ten times the tokens. → The token target is judged on all tokens processed (D9); cost is shown both as charged and at uncached list price, and the scorecard says which is which.
- **Scoring misses a right answer, or credits a wrong one.** → Normalisation tests, the two-sided calibration audit on both models before the scorer is locked, the scattershot flag, and the `mixed` outcome.
- **Leaks in a form no rule catches** (a figure written out in words, or rounded). → The normalised numeric matcher, the broader secondary scan listed for review, and context leaks reported separately; A3's context leaks are the stronger evidence for access control.
- **gemma4:31b with tools.** Tool calling and JSON output through Ollama Cloud may be less reliable than Opus, raising its missing rate. → The `submit_answer` fallback (D4), the 5% rule, and missing reasons on the scorecard; the result for self-hosting banks is reported as it is.
- **Ollama Cloud and Anthropic rate limits** slow a sweep. → Resumable runs and adjustable concurrency.
- **A1 truncation for gemma.** A division's folders may not fit gemma's window. → Balanced truncation, recorded per conversation; the 95% sanity check applies only to Opus.
- **A3 is judged with its rough edges.** Stub MCP tools and the usage JSON in tool results cost turns and tokens. → That is today's openCG; `improve-retrieval-basics` fixes them as rows.
- **Reading audit rows couples the harness to the schema.** → Only `correlation_id`, `candidate_ids` and `opencg.entity.source_uri`, behind one function with a test, at run time only; `add-audit-search` can replace it with an API call later.
- **Overfitting the question set.** Twelve or more later changes selected on one set would inflate it. → The locked evaluation set, the ledger of looks, and Holm–Bonferroni on the primary family.
- **We wrote the corpus and the questions.** → Pre-registered hypotheses, published raw results, and `add-public-benchmarks` for outside datasets.
- **Two repositories and a release gate.** The baseline needs corpus `v1.1.0`, which needs `v1.0.0` from `add-demo-corpus`. → The harness is developed against `CORPUS_DIR`; only the baseline waits for the release.

## Open Questions

- **A1 scope.** The band summary says "the persona's entitled documents in the prompt". This proposal narrows it to the question's divisions (D3), because the whole entitled set is over a million tokens. Proposed answer: accept the narrowing and say so on the scorecard. If the owner prefers, a second variant `A1-all` could rank the entitled documents by division and truncate, at more cost.
- **Baseline budget.** About US$1,000–1,500 at list prices for the Opus sweep. Proposed answer: approve up to US$1,500. Later items iterate on the development slice cheaply, and their keep decision needs one A4 row on the full evaluation set, on both models, with three runs (about US$200 on Opus per row).
- **Split and margin.** Proposed answer: 30% development and 70% evaluation, seeded and stratified, and a non-inferiority margin of 3 points. Both are pre-registered, so the owner should confirm them before `hypotheses.yaml` lands.
- **Nightly.** A nightly full sweep would cost more than it tells. Proposed answer: a scheduled workflow is out of this change; document a nightly-sized slice (A3 only, gemma4:31b, one run, development slice) that an operator with keys can schedule, and revisit when there is a runner with the stack and corpus loaded.
- **Stub tools in A3.** Proposed answer: pass the MCP tool list through as is (D3). The alternative, offering only `retrieve_for_context`, would flatter today's openCG and hide a fix that later items can claim.
- **Opus effort.** Proposed answer: `medium`, the model's default, in every arm. A `high`-effort row can be added later as its own row if the owner wants the ceiling.
