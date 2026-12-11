## 0. Roadmap

- [x] 0.1 Set `add-answerability-check` in `ROADMAP.md` to `proposed`. Edit its Scope to move graph matches to `add-graph-enriched-retrieval`, and add that sentence and `Depends on: add-answerability-check` to `add-graph-enriched-retrieval` (proposal, Deviations; design D7)
- [ ] 0.2 On approval, set it to `in-progress`

## 1. Configuration and wire types

- [ ] 1.1 `opencg_shared/config.py`: `RetrievalCoverageCfg` (`enabled` false, `min_term_coverage` 0.5 in [0, 1], `min_dense_score` 0.5 in [-1, 1], `max_terms` 32 in [1, 64]) under `retrieval.coverage`; the same block, switched off, in `opencg.yaml`. Tests for the defaults, the bounds and the `OPENCG__RETRIEVAL__COVERAGE__*` overrides
- [ ] 1.2 `opencg_shared/types.py`: `CoverageTerm`, `Coverage` (`level` a literal of `strong`, `partial`, `weak`, `none`), and `RetrievalResponse.coverage: Coverage | None = None`, exported from `opencg_shared`. The TypeScript mirrors in `packages/shared/src/index.ts` (`coverage?: Coverage | null`)
- [ ] 1.3 `opencg_shared/metrics.py`: `opencg_retrieval_coverage_total{tenant,level}` and `record_coverage(tenant, level)`. A test that the family is registered

## 2. Pipeline coverage stage (D1–D4, D9, D11)

- [ ] 2.1 `stages/hybrid_retrieval.py`: `Candidate.dense_score: float | None = None`, set from the Qdrant score in the dense loop; keyword-only candidates keep `None`. A test that a dense hit carries its cosine score and a keyword-only one doesn't
- [ ] 2.2 `CatalogStore.query_term_support(query, texts, max_terms)`: the SQL in design D2, after `live_entity_ids`. Fake-pool tests record the SQL and arguments (the `english` configuration, the hyphenated-word filter, the limit) and map rows to `(token, fragments)`
- [ ] 2.3 Run the D2 query against a throwaway PostgreSQL 16 container (never the shared stack) and record the results here: stems, stop words, hyphenated parts, case kept, and a stop-word-only query giving no rows
- [ ] 2.4 `stages/coverage.py` `assess`: the level rules, `term_coverage`, `top_dense_score` and the note for each level. Table tests for every scenario in the spec, including a `null` term coverage, keyword-only fragments, and the same `none` note with and without denials
- [ ] 2.5 `stages/coverage.py` `stage`: skip the query when no fragment is kept; build each text from the title and the text; emit the `pipeline.coverage` span and the stage latency; count the level; on an exception, log without the query, set `error.reason`, count `unavailable` and return `None`. Tests for each path
- [ ] 2.6 `app.py`: when `retrieval.coverage.enabled`, run the stage after assembly on the kept fragments, append its `by_stage` entry, and pass `coverage=` to the response. Endpoint tests (the `test_retrieve_observability.py` fakes): off gives `coverage: null`, no query and no `coverage` stage; on gives the object, the same single embedding call, and an audit row unchanged; a denied candidate's text never counts; a failing query still returns 200

## 3. MCP server (D5)

- [ ] 3.1 `server.ts` `toolResult`: add `coverage` to the text JSON when the pipeline returns a non-null one; leave it out otherwise. Tests for both, and that `_meta` is unchanged
- [ ] 3.2 Check that the harness's A3 parser (`bench/src/opencg_bench/arms.py`, `parse_retrieval_result`), `tests/smoke` and `demo/scripts` tolerate the extra key. Record what each reads

## 4. Documentation

- [ ] 4.1 `docs/MCP.md` ("What `retrieve_for_context` returns": coverage, its levels and the note), `docs/API.md` (`/retrieve`'s `coverage`), `docs/OPERATIONS.md` (the `OPENCG__RETRIEVAL__COVERAGE__*` settings, the counter, rollback), `docs/ARCHITECTURE.md` (the stage table). Run `make check-docs`
- [ ] 4.2 `CHANGELOG.md` entry under Unreleased, Added

## 5. Offline checks

- [ ] 5.1 `make lint typecheck test-pipeline test-shared test-mcp test-bench check-agent-guides check-docs check-dashboards check-roadmap check-bench-workflows`, and `openspec validate add-answerability-check --strict`

## 6. Live stack and benchmark (owner)

- [ ] 6.1 On the live stack with the switch on (`OPENCG__RETRIEVAL__COVERAGE__ENABLED=true` in `.env`, then `make up-d`), run `make smoke` and `make e2e` (both must pass), and confirm that a `retrieve_for_context` call shows `coverage` in its text and that `opencg_retrieval_coverage_total` increments on the pipeline's `/metrics`. Then turn the switch off again and confirm the text has no `coverage` key
- [ ] 6.2 Development-slice calibration (paid, gemma4:31b only). With the switch off, run `make bench ARMS=A3 MODELS=gemma SLICE=dev RUNS=1`. With it on, run `make bench ARMS=A4-coverage MODELS=gemma SLICE=dev RUNS=1`. From each run's `retrieve_for_context` records (the `text` field's `coverage.level`), tabulate the level by question kind. Compare unanswerable abstention, entitled accuracy (especially `synonym` and `supersession`) and leaks between the two runs. Adjust `min_term_coverage` and `min_dense_score` if `weak` or `partial` lands on answerable questions, and record the values and the table here
- [ ] 6.3 Commit the calibrated thresholds in `opencg.yaml`'s comments and this file, then fix the target before the scored run: `make bench-target ARM=A4-coverage TARGET=unanswerable_abstention`
- [ ] 6.4 Evaluation-set row, with the switch on and the calibrated thresholds: `make bench ARMS=A4-coverage SLICE=eval`, then `make bench-report RUN=<new-run-id> BASELINE=<reference-run-id> KEEP=A4-coverage`, where `<reference-run-id>` is the reference row in `bench/scorecards/LEDGER.md`. Kept only if unanswerable abstention gains significantly, leaks stay at zero, and entitled accuracy and the reader set stay within their margins. Record the scorecard and the ledger entry
- [ ] 6.5 If not kept, leave the switch off and bring the scorecard to the owner before any further change

## 7. Archive

- [ ] 7.1 Archive only after `improve-retrieval-basics` is archived, because this change modifies a requirement it adds
- [ ] 7.2 If 6.4 kept the row, set `retrieval.coverage.enabled` to `true` in `opencg.yaml` and in `RetrievalCoverageCfg`, update the "Off by default" scenario and `docs/OPERATIONS.md`, and add a CHANGELOG line
- [ ] 7.3 `openspec archive add-answerability-check`, and delete its item from `ROADMAP.md` in the same pull request
