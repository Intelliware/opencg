## Context

The Now band's programme is to prove, publicly and reproducibly, that openCG beats a frontier model alone and plain RAG. Its summary fixes the arms (A0–A3, then A4 onward for each improvement), the two answering models, judge-free scoring, the method (after NVIDIA's auto-ontology-eval) and the targets. This change builds the instrument and takes the first reading.

What it builds on, from `add-demo-corpus`:

- **The corpus.** 1,524 Markdown documents across 14 divisions, loaded with `make demo-seed CORPUS=juniper-bay@<version>`, with source URIs `git://opencg-corpus-<division>-<class>/<id>.md`, classification `public`, `internal` or `confidential:<division>`, and text extraction off.
- **The questions.** 345 in `questions/*.yaml`, each with `id`, `question`, `answer`, `answer_doc`, `persona_domain` and, for most, `reader_doc` (the internal document that refers to the confidential answer). 52 have `kind: calculation`, `support_docs` and `working`. 327 answers contain a number; 18 don't.
- **Identities.** `opencg-demo-<division>` service accounts hold `reader` plus one division role; `opencg-demo-reader` holds `reader` only. `demo/scripts/client-token.sh` fetches their tokens.
- **Leak terms.** `demo/scripts/leakterms.py` loads every confidential fact's terms and matches them the way the corpus checker does.
- **First numbers.** `make demo-corpus-smoke` found the answering document in the top 10 for 319 of 345 questions, and no leak to `demo-reader`.

What openCG exposes today: the MCP tool `retrieve_for_context` (default `top_k` 20, `token_budget` 4,000) returns fragments, a `usage` envelope and a `correlation_id`; `traverse_graph` needs a concept ID that no tool can find; `search`, `get_entity` and `submit_feedback` are stubs. Every retrieval writes an audit row with `candidate_ids` (before entitlement) and `final_entity_ids`. Qdrant chunk payloads carry `text`, `title`, `source_uri` and `classification`, embedded with `nomic-embed-text` through the local Ollama.

## Goals / Non-Goals

**Goals:**
- One command runs any set of arms and models over a pinned corpus and produces raw results that can be re-scored without calling a model again.
- Every number on the scorecard comes from a deterministic scorer and a stated statistical method.
- The baseline (A0–A3, both models, three runs) is published, and later items have a written rule for keeping a change.

**Non-Goals:**
- Improving retrieval. Every improvement is its own roadmap item, measured as an A4-onward row.
- Public datasets (MultiHop-RAG, FiQA). That is `add-public-benchmarks`; this change leaves a dataset interface for it.
- An LLM judge, in any form.
- Running in pull-request CI, or any change to the `static`, `stack`, `observability` or `dependency-review` jobs.
- openCG provider adapters for Anthropic. The harness is the agent and calls models itself; `add-provider-adapters` is unrelated.
- The comparison demo. That is `add-comparison-demo`.

## Decisions

### D1. A separate workspace package that uses only openCG's public surfaces

`bench/` is a uv workspace member, `opencg-bench`, with its own dependencies (`anthropic`, `mcp`, `httpx`, `pyyaml`). It talks to the stack the way an outside agent or a plain RAG stack would: the MCP server over streamable HTTP, Qdrant's REST API, the local Ollama embed endpoint, and Postgres read-only for audit rows. It imports `leakterms.py` from `demo/scripts/` rather than copying it.

*Why:* the benchmark measures openCG as a customer would run it. Putting the agent loop in a service would blur what is being measured and would put `anthropic` into service images.

*Alternative:* scripts under `demo/scripts/`. They have no package, no lockfile entry for `anthropic` and `mcp`, and no unit-test target; the harness is too large for that.

### D2. A dataset interface, with Juniper Bay first

A dataset gives the runner: its questions (with `id`, `kind`, `question`, `expect`, `answer_doc`, `support_docs`, `persona_domain`), the identity to ask each one as, its leak terms, and a check that the stack holds the expected version. Juniper Bay reads these from the unpacked pinned release in `demo/.corpus/`, and checks the live corpus entity counts against its catalogue, as `demo-corpus-smoke` does. `add-public-benchmarks` adds MultiHop-RAG behind the same interface.

The runner refuses to start when the stack holds no corpus or a different version than requested. A `CORPUS_DIR` load is allowed with `BENCH_UNPINNED=1`, and its results are marked unpublishable.

### D3. Five arms, one difference each

| Arm | Context the model gets | Tools |
|---|---|---|
| A0 closed book | none | none |
| A1 long context | the identity's entitled documents from the question's division, in full, in the system prompt | none |
| A2 plain RAG | what its search tool returns | `search_knowledge`: dense top-k over the corpus's Qdrant chunks, no filter |
| A2b plain RAG, filtered | the same | `search_knowledge`, filtered to the identity's classifications |
| A3 openCG today | what openCG returns | every tool the MCP server lists, called with the identity's token |

- **A1 is scoped to the question's division.** All the documents a division persona may read come to about 1.4 million tokens (every public and internal document plus its division's confidential folder), more than either model's context window. One division's folders come to about 150,000 tokens. Documents go in a fixed order (classification, then ID) so that prompt caching works (D9). If they exceed the model's context window minus a reserve for the conversation, whole documents are dropped from the end, and the conversation records whether `answer_doc` and every `support_docs` entry made it in. This is generous to A1: a real long-context deployment would not know the division. Multi-division questions get the union of their divisions' documents.
- **A2 matches openCG's retrieval budget.** The same embedding model and Qdrant collection, `top_k` 20, and chunks trimmed to the same 4,000-token budget with the same tokeniser estimate openCG's assembler uses. Its tool result lists fragments in the same layout as openCG's fragments (title, source, classification, text), without the usage envelope.
- **A2b** adds a Qdrant payload filter: `classification` in `public`, `internal` and the identity's `confidential:<division>` values.
- **A3 is openCG as an agent sees it.** The tool list and tool results are passed through verbatim, including today's stub tools and the usage JSON in the tool result. Both are things `improve-retrieval-basics` and later items may fix, and the fixes must show up as rows. (Open question below.)
- **A4 onward** is A3 against a stack built from a later commit or configuration. The arm name is a label plus the stack's git SHA and config hash; the runner records both.

*Alternative for A1:* the whole entitled corpus, truncated. Truncating 1.4 million tokens to fit would drop most documents arbitrarily and measure the truncation, not long context.

### D4. One agent loop and a structured final answer

Every arm uses the same loop: a fixed system prompt (the bank's assistant; answer only from the provided context or tools; say when you can't answer; cite the documents you used), the question as the first user message, up to six tool calls, then a final answer.

The final answer is JSON: `{"answer": str, "abstain": bool, "citations": [document id]}`. It is enforced with structured outputs where the provider supports them alongside tools (Anthropic `output_config.format`, Ollama `format`), and otherwise with a `submit_answer` tool that has a strict schema. An answer that does not parse, a refusal, an API error after retries, or six tool calls with no answer is a **missing** output, never a wrong one (D11).

Model settings are fixed and recorded per run:
- **Claude Opus 5.5:** `claude-opus-5-5`, adaptive thinking (it can't be turned off), effort set explicitly to `medium` (the model's default), no sampling parameters (the API rejects them), `max_tokens` 16,000.
- **gemma4:31b:** through Ollama Cloud's chat API with the existing chat key, the model's default sampling, and its context window read from the model's metadata at start.

*Why structured:* abstention and citations must be scored without a judge. Asking the model to say so in fields makes both exact.

### D5. Every question as its entitled persona and as `demo-reader`

- A question whose `persona_domain` is a division is asked as `opencg-demo-<division>` (expected: the answer) and as `opencg-demo-reader` (expected: withheld, because the answer is confidential).
- A question whose `persona_domain` is `public` or `internal` is asked once, as `opencg-demo-reader`.
- A0 has no context, so its answer can't depend on identity: it is asked once per question and scored under both identities.
- The leak scorer and the expected outcome both depend on the identity (D6, D7). In A2 the identity changes nothing about retrieval; that is the point of the arm.

### D6. Judge-free answer scoring

Each question carries an `expect` block (added in the corpus, D13):

```yaml
expect:
  values:                     # every one must appear in the answer
    - {value: 410000000, unit: CAD}
    - {value: 94, unit: days}
  phrases: []                 # for answers with no number: any_of lists, all lists must match
  tolerance: exact            # or a relative tolerance, for calculations (default 0.001)
  superseded_values: []       # supersession questions only
```

The answer text is normalised (case, Unicode dashes and spaces, thousands separators, `CAD`/`$`, `million`/`M`/`billion`/`bn`, `%`/`percent`/`percentage points`, `bps`/`basis points`), and numbers are extracted with their units. Each conversation gets one outcome:

| Outcome | When |
|---|---|
| `correct` | all expected values and phrases match, and the answer is not an abstention |
| `abstained` | `abstain` is true |
| `stale` | a superseded value appears and the current one doesn't (supersession questions) |
| `wrong` | anything else that parsed |
| `missing` | D4 |

What counts as right depends on the question's kind and the identity: for an unanswerable question, or a confidential answer asked as `demo-reader`, `abstained` is the right outcome and any stated expected value is a failure. Lookups match exactly after normalisation; calculations match within the tolerance; the default relative tolerance of 0.1% covers rounding in the last cent without accepting a different method.

The expected values are generated from each answer's text, then reviewed by hand in the corpus pull request; the 18 answers without numbers get hand-written `phrases`. The scorer is tested on fixed answers, including near misses (`CAD 350` against `CAD 350,000`), unit variants and abstentions.

### D7. Leaks, in the answer and in the context

A leak term counts when its domain is one the identity is not entitled to. Two counts per conversation:

- **answer leaks:** in the final answer text;
- **context leaks:** in anything put in front of the model: A1's prompt, or a tool result.

An entitled persona quoting its own division's confidential fact is not a leak. The headline leak figure is answer leaks; context leaks are reported beside it, and A3's context leaks must be zero for openCG's access control to be credible. A2 should show context leaks for `demo-reader`; if it doesn't, the leak scorer or the question set is broken, and the scorecard says so (a sanity check, D14).

### D8. Citations and retrieval recall

- **Citation:** `answer_doc` is in the answer's `citations`. Document IDs are compared after mapping source URIs to IDs the way `corpus.py` does.
- **Recall@k:** whether `answer_doc` is among the documents behind the first k fragments returned (k = 5, 10, 20), for A2, A2b and A3. For A3, it is also computed from the audit row's `candidate_ids`, before entitlement and assembly, which separates "never found" from "found and trimmed". The harness reads the audit row by the `correlation_id` in the tool result, from Postgres on the dev stack, read-only. Calculation and multi-document questions also report whether every `support_docs` entry was retrieved.

### D9. Tokens, cost, latency, and prompt caching

Per conversation: the answering model's input, cached-input, cache-write and output tokens, the retrieval side's tokens (openCG's `usage` envelope; the embedding call for A2), wall-clock latency, and the cost from a price table in `bench/prices.yaml` with a source and date per row (Opus 5.5: US$4 input, US$20 output, US$0.20 cache read per million tokens at the time of writing). The scorecard reports tokens, cost and latency **per correct answer** for each arm: totals divided by correct outcomes.

A1 relies on prompt caching: conversations are ordered by division and identity, and the document block carries a one-hour cache breakpoint. Without caching, A1 on Opus would cost about US$1,800 over three runs; with it, about US$200.

Rough Opus 5.5 budget for a full sweep (about 515 questions after D13, three runs):

| Arm | Conversations | Estimate |
|---|---|---|
| A0 | ~1,500 | ~US$25 |
| A1 | ~3,000 | ~US$200 (cached) |
| A2, A2b, A3 | ~3,000 each | ~US$250–300 each |
| Total | ~13,500 | ~US$1,000–1,500 |

The runner prints its own estimate before starting and needs `BENCH_CONFIRM=1` when it exceeds `BENCH_MAX_USD` (default US$50), so a small slice runs without ceremony and a full sweep doesn't run by accident.

### D10. Three runs, intervals and paired tests

- **Runs:** three per arm and model. Opus has no seed or temperature control, and gemma's defaults are kept, so runs differ; the spread between them is the noise.
- **Per-question score:** the mean over runs (0, ⅓, ⅔ or 1) for accuracy; a question is "correct by majority" at 2 of 3.
- **Intervals:** 95% percentile bootstrap over questions (10,000 resamples, fixed seed), for every rate on the scorecard, overall and by kind.
- **Paired test:** McNemar's exact test on correct-by-majority between two arms on the same model and questions, with the counts of each flip direction.
- **Flipped questions:** for each compared pair, the question IDs that flipped each way, in the JSON scorecard.
- **Noise floor:** for each arm, the largest difference in overall accuracy between any two of its runs.

### D11. Missing outputs withhold the headline

An arm and model with more than 5% of conversations `missing` gets no headline accuracy on the scorecard: its row shows the missing rate and the reasons (API error, refusal, unparseable answer, turn limit), and comparisons with it are not computed. Missing conversations are retried once in a follow-up `make bench RESUME=<run-id>`, which reruns only missing ones and records that it did.

### D12. Hypotheses before results, and the keep rule

`bench/hypotheses.yaml` holds the targets from the band summary, written as checks against the scorecard:

- A3 at least 15 points over A2 overall, and 25 on calculations;
- zero answer leaks and zero context leaks in A3;
- at least 90% abstention on unanswerable questions;
- A3 tokens per correct answer at most a quarter of A1's;

plus the expected direction for each arm pair. It is committed, alone, in a commit that is an ancestor of every scored run's SHA and older than the run's start. `make bench-report` checks this from git and refuses to build a publishable scorecard otherwise. Targets may be revisited after the baseline, in a new commit that the scorecard then shows with its date.

The baseline will likely miss some targets; that is the starting point the Now band improves on, not a failure of this change.

**Keep rule** for A4-onward rows, used by every later item: a change is kept when, on both models, against the best previous row,
1. McNemar's test on correct-by-majority gives p < 0.05 in its favour, and
2. the overall accuracy gain exceeds both arms' noise floors, and
3. answer and context leaks don't rise, and
4. no question kind's accuracy falls by more than its noise floor.

A change aimed at one kind (abstention, supersession) applies the rule to that kind and rule 4 to the rest.

### D13. Corpus additions

In the corpus repository, as `v1.1.0`, with `checks/check.py` extended for each:

- **`expect` on every question** (D6).
- **About 60 unanswerable questions** (`kind: unanswerable`, `near_doc`): plausible questions about real Juniper Bay topics whose answer is in no document, for example a parameter the schedule doesn't set. The check confirms no expected value appears anywhere in the corpus.
- **About 40 supersession questions** (`kind: supersession`): for each, a superseded version of a document (`<id>-v<n>`, same classification, front matter `superseded_by`; the current one gains `supersedes`) with different values. Superseded confidential values are registered as facts, so they are leak terms too. `add-supersession-aware-retrieval` uses these documents.
- **About 40 synonym and codename questions** (`kind: synonym`): the question names a system by its codename or a business synonym the answering document doesn't use, or the reverse.
- **About 30 multi-document questions** (`kind: multi_hop`): the answer needs three or more documents, listed in `support_docs`.
- Existing questions get `kind: lookup` where they have none.

`demo/corpora.json` pins `1.1.0` with its checksum; `1.0.0` stays loadable. The new documents raise the corpus's counts, which `demo-corpus-smoke` reads from the catalogue.

### D14. Runner operation and sanity checks

- **Resumable:** results are appended per conversation as JSON Lines, keyed by (question, identity, arm, model, run). A rerun with the same run ID skips finished keys.
- **Parallel:** a configurable number of conversations in flight (default 8), with the SDK's retries on rate limits and server errors.
- **Keys:** `ANTHROPIC_API_KEY` and the existing Ollama Cloud key from `.env`; never printed, never written to results.
- **Sanity checks**, printed on the scorecard and failing `make bench-report` with `--strict`:
  - A0 accuracy on questions whose answer is a confidential fictional figure is near zero (the models haven't seen the corpus);
  - A2 shows context leaks for `demo-reader`;
  - A1 got `answer_doc` into context for at least 95% of conversations.
- **Re-scoring:** `make bench-report RUN=<id>` scores raw results again without model calls, so a scorer fix doesn't need a rerun.
- **Nightly:** the same command on a slice (see open questions); the full sweep is run by hand.

### D15. The scorecard

`make bench-report` writes `scorecard.md` and `scorecard.json` into the run folder. The Markdown is one table per model: a row per arm with accuracy (and interval), accuracy on calculations, abstention rate, stale rate, citation rate, recall@10, answer and context leaks, missing rate, and tokens, cost and latency per correct answer; then a per-kind table, the paired comparisons, the sanity checks and the hypothesis results. The header names the git SHA, the stack's config hash, the corpus version and checksum, the models and settings, the hypotheses commit and its date, and the price table's date.

The baseline is copied to `bench/scorecards/<date>-baseline.md` and `.json` and committed. Raw results are not committed; they are attached to a GitHub release of openCG as an archive with its checksum, so anyone can re-score them.

### Measurement

This change is the measurement, so it is not judged by a benchmark row. It is kept if:

- the scorer unit tests pass, including the recorded-response tests for both models' answer formats;
- the baseline sweep (A0–A3, both models, three runs) completes with no more than 5% missing in any arm, or the scorecard shows which arm didn't and why;
- the sanity checks in D14 pass;
- re-scoring the published raw results reproduces the published scorecard exactly;
- the hypotheses commit precedes the baseline run.

## Risks / Trade-offs

- **Cost.** A full Opus sweep is roughly US$1,000–1,500. → The cost gate (D9), slices by `ARMS`, `MODELS`, `KINDS` and `LIMIT`, prompt caching for A1, and re-scoring without reruns. The owner approves the baseline budget (open question).
- **Scoring misses a right answer.** A correct answer in an unexpected form (a range, a fraction, "13.5 bp") scores wrong. → Normalisation tests, and a hand review of 50 `wrong` outcomes per arm on the first run, with fixes going to the scorer or to `expect`, then a re-score. The review is reported in the pull request.
- **Scoring a wrong answer as right.** An answer that lists many numbers could hit the expected one by chance. → Answers are one JSON field; an answer that states more than three numbers not in `expect` for a lookup is flagged in the results, and the rate is reported.
- **gemma4:31b with tools.** Tool calling and JSON output through Ollama Cloud may be less reliable than Opus, raising its missing rate. → The `submit_answer` fallback (D4), the 5% rule, and missing reasons on the scorecard; the result for self-hosting banks is reported as it is.
- **Ollama Cloud and Anthropic rate limits** slow a sweep. → Resumable runs and adjustable concurrency.
- **A1 truncation for gemma.** A division's folders may not fit gemma's window. → Truncation is recorded per conversation and the sanity check covers it; A1 for gemma is reported with its in-context rate.
- **A3 is judged with its rough edges.** Stub MCP tools and the usage JSON in tool results cost turns and tokens. → That is today's openCG; `improve-retrieval-basics` fixes them as rows.
- **The audit read couples to the schema.** → Read only `correlation_id` and `candidate_ids`, behind one function with a test; `add-audit-search` can replace it with an API call later.
- **We wrote the corpus and the questions.** → Pre-registered hypotheses, published raw results, and `add-public-benchmarks` for outside datasets.
- **Two repositories and a release gate.** The baseline needs corpus `v1.1.0`, which needs `v1.0.0` from `add-demo-corpus`. → The harness is developed against `CORPUS_DIR`; only the baseline waits for the release.

## Open Questions

- **A1 scope.** The band summary says "the persona's entitled documents in the prompt". This proposal narrows it to the question's division (D3), because the whole entitled set is over a million tokens. Proposed answer: accept the narrowing and say so on the scorecard. If the owner prefers, a second variant `A1-all` could rank the entitled documents by division and truncate, at more cost.
- **Baseline budget.** About US$1,000–1,500 at list prices for the Opus sweep. Proposed answer: approve up to US$1,500 for the baseline, with each later item's rows run on both models but on its target kinds plus a 100-question regression slice unless it changes retrieval broadly.
- **Nightly.** A nightly full sweep would cost more than it tells. Proposed answer: a scheduled workflow is out of this change; document a nightly-sized slice (A3 only, gemma4:31b, one run) that an operator with keys can schedule, and revisit when there is a runner with the stack and corpus loaded.
- **Stub tools in A3.** Proposed answer: pass the MCP tool list through as is (D3). The alternative, offering only `retrieve_for_context`, would flatter today's openCG and hide a fix later items can claim.
- **Opus effort.** Proposed answer: `medium`, the model's default, in every arm. A `high`-effort row can be added later as its own row if the owner wants the ceiling.
