## 0. Roadmap

- [x] 0.1 Set `add-benchmark-harness` in `ROADMAP.md` to `proposed`, with Owner; edit its Scope for the `expect` block, who asks what, and the nightly slice (proposal, Deviations)
- [ ] 0.2 On approval, set it to `in-progress`; record the owner's answers to the open questions (A1 narrowing and the summary wording, nightly cut, small-subset option, split, budget, `mixed`)
- [ ] 0.3 Confirm `add-demo-corpus` has shipped, including its `v1.0.0` corpus release, before 2.7

## 1. Package, plumbing and CI

- [ ] 1.1 Create `bench/` as a standalone uv project `opencg-bench` with its own `uv.lock` (`anthropic`, `mcp`, `httpx`, `psycopg[binary]`, `pyyaml`; development group `pytest`, `pytest-asyncio`, `respx`); add `bench` to `[tool.uv.workspace] exclude`; exclude `bench/` in `.dockerignore`; confirm the root `uv.lock` is unchanged and the pipeline and ingestion images still build
- [ ] 1.2 `make test-bench` (`uv run --project bench --frozen pytest`), kept out of `make test`; add `uv sync --project bench --frozen` and `make test-bench` to the CI `static` job
- [ ] 1.3 A check in `scripts/` that fails when any workflow invokes `make bench`, `bench-report` or seeds the corpus, with a test in `scripts/tests/`; run it in `make ci-static`
- [ ] 1.4 Config: `bench/config.yaml` (arms, call limit, concurrency, cost threshold) and `bench/prices.yaml` (source, date, cache-write and input-length tiers; Opus 5.5, and gemma4:31b at Ollama Cloud's published rates with a subscription footnote); host URLs from the `OPENCG__*__HOST_PORT` settings
- [ ] 1.5 Identities: division-to-account map from `demo/personas.json`; tokens through `client-token.sh` behind one lock, cached per account until near expiry, never logged; unit test with a fake token script
- [ ] 1.6 Results store and manifest: JSON Lines per conversation with every tool call; git SHA, clean-tree flag, configuration hash (D15), corpus version and checksum, question-set hash, slice, model settings, resolved model IDs, scorer version, `hypotheses_commit`; copies of `hypotheses.yaml`, `prices.yaml` and `config.yaml` with hashes
- [ ] 1.7 `make bench ARMS=… MODELS=… RUNS=… KINDS=… SLICE=… LIMIT=… RESUME=… RETRY_MISSING=…` and `make bench-report RUN=… [BASELINE=…] [STRICT=1]`; `bench/results/` in `.gitignore`
- [ ] 1.8 Preflight (D2), with unit tests on fixtures: corpus identity by (source URI, classification, content hash); question-set validation, including one division per question; the OIDC probe (unauthenticated `401` with `resource_metadata`, the fixed question confidential for its division's account and not for `demo-reader`); the clean-tree check; the cost gate

## 2. Dataset and corpus additions

- [ ] 2.1 Dataset interface (D2) and the Juniper Bay dataset: questions, set membership (D5), leak facts, refusal of ill-shaped `expect` blocks
- [ ] 2.2 `demo/scripts/leakterms.py`: add the fact's `source` document to `LeakTerm`; update its tests
- [ ] 2.3 Corpus repository: generate `expect.values` from every answer's numbers; review all 345 by hand; add `phrases` wherever a key fact isn't a number; set `kind: lookup` where missing; tag `fictional`; extend `checks/check.py` for `expect` shape per kind, one division per question, and a `source` on every confidential fact
- [ ] 2.4 Corpus repository: about 60 unanswerable questions with `near_doc` and `expect: {abstain: true, absent_terms}`; check that `absent_terms` appear in `near_doc`; a second reviewer confirms each has no answer
- [ ] 2.5 Corpus repository: about 40 superseded document versions (both live; `superseded_by` / `supersedes` in front matter) and their supersession questions, worded for the current value, with `superseded_values`; superseded confidential values registered as facts; about 40 synonym and codename questions; about 30 multi-document questions
- [ ] 2.6 `demo/scripts/corpus.py` `cmd_smoke`: keep the reader leak check on every question; leave questions without `answer_doc` out of the hit rate; unit test in `scripts/tests/test_demo_corpus.py`
- [ ] 2.7 After calibration (7.2) and owner approval, tag corpus `v1.1.0`; pin it in `demo/corpora.json`; reseed and confirm `make demo-corpus-smoke` reports no leaks

## 3. Agent loop and arms

- [ ] 3.1 One agent loop (D4): the shared instruction, A1's document block, structured final answer (schema only for A0 and A1; `submit_answer` fallback for retrieval arms), a limit of six calls counting every tool but `submit_answer`, missing reasons; Opus 5.5 (effort `medium`, adaptive thinking) and gemma4:31b with `num_ctx` set and recorded
- [ ] 3.2 A0 closed book, asked once per question and scored in each set the question belongs to
- [ ] 3.3 A1: divisions of `answer_doc`, `support_docs` and `near_doc`; readable documents; round-robin interleave across (division, classification) groups; skip-and-continue fit; small-window rule; in-context records; cache breakpoints; division-ordered scheduling. Unit tests for even truncation and the small-window case
- [ ] 3.4 A2: `retrieve_for_context`'s input schema and run-time behaviour (declared bounds not enforced, `filters` ignored, out-of-bounds calls counted); dense search over every collection openCG searches with its overfetch rule; liveness check; skip-and-continue trimming with `tokens_per_char` from `opencg.yaml`; fragments in openCG's field shape. Unit tests for liveness filtering and trimming
- [ ] 3.5 A2b: A2 with the classification payload filter
- [ ] 3.6 A3: MCP client over streamable HTTP with the identity's token; reversible tool-name mapping (`opencg/x` ↔ `opencg__x`, collision check); results passed through; after each call, resolve `candidate_ids` to document IDs (join on `opencg.entity.source_uri`, read-only) and store them. Unit tests for the name round trip and the resolver
- [ ] 3.7 Labelled A4-onward arms: A3 plus the stack's git SHA and configuration hash
- [ ] 3.8 Recorded-response unit tests for both models: tool calls through mapped names, final answers, refusals, unparseable output, call limit with stub tools, `submit_answer` outside the limit

## 4. Scorers

- [ ] 4.1 Strict answer normalisation (D6): scale words and `k`, number words to twenty, separate percent, percentage-point and basis-point units, unit omission versus mismatch, phrases as substrings; tests for each, including near misses
- [ ] 4.2 Outcomes `correct`, `abstained`, `stale`, `mixed`, `wrong`, `missing`; right per set; reader breakdown (withheld, disclosed, answered otherwise); unanswerable sub-reasons (named a nearby value, took the trap)
- [ ] 4.3 Leak scorer (D7): literal context leaks against every unentitled fact; answer leaks against shown facts, literal and lenient-normalised (shared percent scale, rounding to the answer's precision); secondary scan listed; entitled domains excluded; tests for reformatted figures and off-target chunks
- [ ] 4.4 Citation normalisation with the `_doc_id` rule; first-call recall at 1, 3 and 5 unique documents; conversation recall for `answer_doc` and every `support_docs`; candidate recall for A3 from stored IDs
- [ ] 4.5 Tokens (answering model, cached included), retrieval tokens, cost (charged and uncached list price) and latency per correct entitled answer, "n/a" at zero
- [ ] 4.6 Scattershot flag

## 5. Statistics and report

- [ ] 5.1 Question-clustered bootstrap (D10): rate intervals, paired difference intervals, one-sided p-values; McNemar on majority with flipped IDs; unit tests on fixed data with known answers
- [ ] 5.2 Missing-output rule per gated subset, worst-case difference under unequal attrition (D11)
- [ ] 5.3 Hypotheses H1–H5 with Holm–Bonferroni over the ten listed tests (D12); unit tests
- [ ] 5.4 Keep rule with the margin table and the best-previous-row and resolved-model-ID rules; unit tests
- [ ] 5.5 Pre-registration checks at run start and offline in the report, including the content check against `git show`; unit tests with a temporary git repository
- [ ] 5.6 Sanity checks with thresholds, and `STRICT=1` that fails only on checks that ran (D14)
- [ ] 5.7 `BASELINE=` comparisons with the comparability check (D15)
- [ ] 5.8 `scorecard.md` and `scorecard.json`; ledger entries for evaluation-set scorecards; a test that re-scoring fixed results offline is byte-identical

## 6. Pre-registration

- [ ] 6.1 Owner decides the open questions that are pre-registered: the small-subset option, the split, and the `mixed` rule
- [ ] 6.2 After the corpus pin (2.7), generate the split and write `bench/hypotheses.yaml` (seed, evaluation question IDs, H1–H5 with rules, the Holm family, the keep-rule table and margins); land it on `main` in its own pull request before any scored run

## 7. Calibration and baseline

- [ ] 7.1 Dry run from the local corpus checkout (`CORPUS_DIR`, `BENCH_UNPINNED=1`), development slice, `LIMIT=20` per kind, every arm and both models; check costs against the estimate and the A0 `fictional` threshold
- [ ] 7.2 Two-sided calibration audit on both models: 40 right and 40 not-right outcomes per model, stratified by kind, plus every `mixed`; fix the scorer or `expect` in the corpus before tagging; lock the scorer version; report the audit in the pull request
- [ ] 7.3 Owner approves the baseline budget
- [ ] 7.4 Full baseline on the pinned `v1.1.0`: A0, A1, A2, A2b and A3, both models, three runs; `RETRY_MISSING=1` once for transient failures if needed
- [ ] 7.5 Measure the share of changing questions between A3's own runs; if above 10%, recompute the margins and land them on `main` before any A4 run
- [ ] 7.6 Commit `bench/scorecards/<date>-baseline.md` and `.json` and the ledger entry; attach the raw results archive and its checksum to an openCG release; re-score it offline on a clean checkout and confirm it matches

## 8. Docs

- [ ] 8.1 `docs/BENCHMARK.md`, following `docs/STYLE.md` (plain words, no change names): what it measures, the arms, the three question sets, scoring without a judge, running a slice and a full sweep, cost and time, reading the scorecard, the evaluation set and keep rule, a nightly-sized slice; a row in the README Documentation table; `make check-docs`
- [ ] 8.2 `docs/DEMO.md`: point from the corpus section to the benchmark
- [ ] 8.3 `CHANGELOG.md` entry

## 9. Verify and ship

- [ ] 9.1 `make ci-static` (with the workflow check), `make test`, `make test-bench`, `make smoke` and `make e2e` are green; service images build unchanged
- [ ] 9.2 `openspec validate add-benchmark-harness --strict`; commit, push, open the pull request with the baseline scorecard
- [ ] 9.3 After merge: `openspec archive add-benchmark-harness`, and delete the roadmap item in the same pull request
