## 0. Roadmap

- [x] 0.1 Set `add-benchmark-harness` in `ROADMAP.md` to `proposed`, with Owner, and add the `expect` block on existing questions to its Scope (proposal, Impact)
- [ ] 0.2 On approval, set it to `in-progress`
- [ ] 0.3 Confirm `add-demo-corpus` has shipped, including its `v1.0.0` corpus release, before 2.6

## 1. Package and plumbing

- [ ] 1.1 Create `bench/` as a standalone uv project `opencg-bench` with its own `uv.lock` (`anthropic`, `mcp`, `httpx`, `psycopg[binary]`, `pyyaml`); add `bench` to `[tool.uv.workspace] exclude` in the root `pyproject.toml`; exclude `bench/` in `.dockerignore`; confirm the root `uv.lock` is unchanged and `docker compose build` still succeeds for pipeline and ingestion
- [ ] 1.2 Config: `bench/config.yaml` (arms, retrieval call limit, concurrency, cost threshold) and `bench/prices.yaml` (source, date and input-length tier per row); host URLs from the `OPENCG__*__HOST_PORT` settings in `.env`
- [ ] 1.3 Identities: map each division to its service account from `demo/personas.json` (reader plus exactly one division role, as `_persona_clients()` does); fetch tokens through `client-token.sh` behind one process-wide lock, cached per account until near expiry, never logged
- [ ] 1.4 Results store: JSON Lines per conversation keyed by (question, identity, arm, model, run), with every retrieval call; run manifest with git SHA, configuration hash (D15), corpus version and checksum, question-set hash, slice, model settings, scorer version, `hypotheses_commit`; copies of `hypotheses.yaml`, `prices.yaml` and `config.yaml` with hashes
- [ ] 1.5 `make bench ARMS=… MODELS=… RUNS=… KINDS=… SLICE=… LIMIT=… RESUME=… RETRY_MISSING=…` and `make bench-report RUN=… [BASELINE=…] [STRICT=1]`; add `bench/results/` to `.gitignore`; `make test-bench`, joined to `make test`
- [ ] 1.6 Preflight (D2): pinned corpus version and counts; question-set validation; OIDC probe (unauthenticated `/mcp` gets `401` with `resource_metadata`, `demo-reader` opens a session, a fixed confidential question returns no confidential fragment); cost estimate and gate

## 2. Dataset and corpus additions

- [ ] 2.1 Dataset interface (D2) and the Juniper Bay dataset: questions, set membership (D5), leak facts, the seeded development/evaluation split, refusal of incomplete or ill-shaped `expect` blocks
- [ ] 2.2 Corpus repository: generate `expect.values` from every answer's numbers; review all 345 by hand; add `phrases` wherever a key fact isn't a number, including mixed answers; set `kind: lookup` where missing; extend `checks/check.py` to check `expect` shape per kind
- [ ] 2.3 Corpus repository: about 60 unanswerable questions with `near_doc` and `expect: {abstain: true, absent_terms}`; check that `absent_terms` appear in `near_doc`; a second reviewer confirms each has no answer in the corpus
- [ ] 2.4 Corpus repository: about 40 superseded document versions (`superseded_by` / `supersedes`), their supersession questions with `superseded_values`, and superseded confidential values registered as facts; about 40 synonym and codename questions; about 30 multi-document questions with three or more `support_docs`
- [ ] 2.5 `demo/scripts/corpus.py` `cmd_smoke`: keep the reader leak check on every question; leave questions without `answer_doc` out of the hit rate; unit test in `scripts/tests/test_demo_corpus.py`
- [ ] 2.6 Tag corpus `v1.1.0` after owner approval; pin it in `demo/corpora.json`; reseed and confirm `make demo-corpus-smoke` reports no leaks

## 3. Agent loop and arms

- [ ] 3.1 One agent loop (D4): the shared instruction, A1's separate document block, the structured final answer (schema only for A0 and A1; `submit_answer` fallback for retrieval arms, outside the call limit), missing reasons; Opus 5.5 through the Anthropic SDK (effort `medium`, adaptive thinking) and gemma4:31b through Ollama Cloud with `num_ctx` set and recorded
- [ ] 3.2 A0 closed book, asked once per question and scored in each set the question belongs to
- [ ] 3.3 A1 long context: entitled documents of the question's divisions, interleaved across (division, classification) groups, whole-document fit to the context window, in-context records, cache breakpoints and division-ordered scheduling
- [ ] 3.4 A2 plain RAG: `search_knowledge` with `retrieve_for_context`'s parameters, defaults and bounds; Ollama query embedding; the same Qdrant collection; liveness check against the catalogue with overfetch; openCG's token-budget trimming; fragments with title, `source_uri`, classification and text
- [ ] 3.5 A2b: A2 with the classification payload filter for the identity
- [ ] 3.6 A3: MCP client over streamable HTTP with the identity's token, tool list and results passed through; after each call, resolve the audit row's `candidate_ids` to document IDs (join on `opencg.entity.source_uri`, read-only) and store them with the call
- [ ] 3.7 Labelled A4-onward arms: A3 plus the stack's git SHA and configuration hash
- [ ] 3.8 Recorded-response unit tests for both models: tool calls, final answers, refusals, unparseable output, turn limit, `submit_answer` outside the limit

## 4. Scorers

- [ ] 4.1 Answer normalisation and value extraction, with tests for unit variants, near misses, ranges, abstentions and mixed numeric and phrase answers (D6)
- [ ] 4.2 Outcomes `correct`, `abstained`, `stale`, `mixed`, `wrong`, `missing`; "right" per question set (D5)
- [ ] 4.3 Leak scorer (D7): literal context leaks; answer leaks by literal terms and by normalised numeric matching against the facts of `answer_doc` and `support_docs` and, in the reader set, `expect.values`; the broader secondary scan listed for review; entitled domains excluded; tests for reformatted figures
- [ ] 4.4 Citations; first-call recall at 1, 3 and 5 unique documents; conversation recall for `answer_doc` and every `support_docs`; candidate recall for A3 from stored document IDs (D8)
- [ ] 4.5 Tokens (all processed, cached included), cost (tiered prices, and uncached list price beside it) and latency per conversation and per correct entitled answer, "n/a" at zero (D9)
- [ ] 4.6 Scattershot flag: lookups stating more than three numbers not in `expect`

## 5. Statistics and report

- [ ] 5.1 Per-question means over non-missing runs; bootstrap intervals; paired permutation test and paired bootstrap interval; Holm–Bonferroni over the primary family; McNemar run by run and by majority; flipped questions (D10)
- [ ] 5.2 Missing-output rule per set (D11)
- [ ] 5.3 Hypotheses check from the run folder's records, offline; evaluation-set ledger; keep rule for A4-onward rows (D12)
- [ ] 5.4 Sanity checks with their thresholds, and `STRICT=1` that fails only on checks that ran (D14)
- [ ] 5.5 `BASELINE=` comparisons with the comparability check (D15)
- [ ] 5.6 `scorecard.md` and `scorecard.json` (D15); a test that re-scoring fixed results offline is byte-identical

## 6. Pre-registration

- [ ] 6.1 Owner confirms the split ratio and the non-inferiority margin (open question)
- [ ] 6.2 Write `bench/hypotheses.yaml` (primary family H1–H5, exploratory directions, split seed and ratio, keep-rule margin) and land it on `main` in its own pull request, before any scored run

## 7. Baseline

- [ ] 7.1 Dry run on `LIMIT=20` per kind, development slice, every arm and both models; check costs against the estimate
- [ ] 7.2 Two-sided calibration audit on the dry run, both models: 40 `correct` and 40 non-`correct` outcomes per model, stratified by kind; fix the scorer or `expect` (a corpus patch release if needed); re-score; lock the scorer version; report the audit in the pull request
- [ ] 7.3 Owner approves the baseline budget
- [ ] 7.4 Full baseline: A0, A1, A2, A2b and A3, both models, three runs; `RETRY_MISSING=1` once if needed
- [ ] 7.5 Commit `bench/scorecards/<date>-baseline.md` and `.json` and the ledger entry; attach the raw results archive (with manifest and copied configuration) and its checksum to an openCG release; re-score the archive offline on a clean checkout and confirm it matches

## 8. Docs

- [ ] 8.1 `docs/BENCHMARK.md`: what it measures, the arms, the three question sets, how scoring works without a judge, how to run a slice and a full sweep, cost and time, how to read the scorecard, the evaluation set and the keep rule for later changes, a nightly-sized slice; a row in the README Documentation table; `make check-docs`
- [ ] 8.2 `docs/DEMO.md`: point from the corpus section to the benchmark
- [ ] 8.3 `CHANGELOG.md` entry

## 9. Verify and ship

- [ ] 9.1 `make ci-static`, `make test`, `make smoke` and `make e2e` are green; service images build unchanged; no CI job runs the benchmark
- [ ] 9.2 `openspec validate add-benchmark-harness --strict`; commit, push, open the pull request with the baseline scorecard
- [ ] 9.3 After merge: `openspec archive add-benchmark-harness`, and delete the roadmap item in the same pull request
