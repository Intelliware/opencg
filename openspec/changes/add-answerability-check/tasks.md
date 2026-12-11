## 0. Roadmap

- [x] 0.1 Set `add-answerability-check` in `ROADMAP.md` to `proposed`, and add `improve-retrieval-basics` to its `Depends on`. Edit its Scope to move graph matches to `add-graph-enriched-retrieval`, and add that sentence and `Depends on: add-answerability-check` to `add-graph-enriched-retrieval` (proposal, Deviations; design D7)
- [x] 0.2 On approval, set it to `in-progress`

## 1. Configuration and wire types

- [x] 1.1 `opencg_shared/config.py`: `RetrievalCoverageCfg` (`enabled` false, `min_term_coverage` 0.5 in [0, 1], `min_dense_score` 0.5 in [-1, 1] or `null` to turn the dense test off, `max_terms` 32 in [1, 64]) under `retrieval.coverage`; the same block, switched off, in `opencg.yaml`. Environment overrides arrive as strings, so `min_dense_score` also takes an empty string, `null` or `none` (any case) as `null`. Tests for the defaults, the bounds, `null` from YAML and from the environment, and the `OPENCG__RETRIEVAL__COVERAGE__*` overrides
- [x] 1.2 `opencg_shared/types.py`: `CoverageTerm` (`term`, `fragments`), `Coverage` (`level` a literal of `strong`, `partial`, `weak`, `none`; `terms`; `term_coverage`; `top_dense_score`; `note`), and `RetrievalResponse.coverage: Coverage | None = None`, exported from `opencg_shared`. The TypeScript mirrors in `packages/shared/src/index.ts` (`coverage?: Coverage | null`)
- [x] 1.3 `opencg_shared/metrics.py`: `opencg_retrieval_coverage_total{tenant,level}` and `record_coverage(tenant, level)`. A test that the family is registered

## 2. Pipeline coverage stage (D1–D4, D9, D11)

- [x] 2.1 `stages/hybrid_retrieval.py`: `Candidate.dense_score: float | None = None`, set from the Qdrant score in the dense loop; keyword-only candidates keep `None`. A test that a dense hit carries its cosine score and a keyword-only one doesn't
- [x] 2.2 `CatalogStore.query_term_support(query, texts, max_terms)`: the SQL in design D2, after `live_entity_ids`. Fake-pool tests record the SQL and arguments (the `english` configuration, the hyphenated-word filter, the limit, the `LEFT JOIN`) and map rows to `(term, fragments)`
- [x] 2.3 Run the D2 query against a throwaway PostgreSQL 16 container (never the shared stack) and record the results here: stems, stop words, hyphenated parts, case kept, and a stop-word-only query giving no rows. **Run 2026-12-10** through `CatalogStore.query_term_support` on `apache/age:release_PG16_1.6.0`, read-only session:
  - "What is the Kestrel fee for returned cheques?" against "Fees\nThe NSF fee for a returned cheque is $45." and "Cheque holds": `Kestrel 0, fee 1, returned 1, cheques 2` (stems match "cheque"; stop words dropped; case kept);
  - "How are risk-weighted assets computed?" against "risk weighted assets are computed quarterly": `risk 1, weighted 1, assets 1, computed 1` (hyphenated parts);
  - "what is it": no rows; "Kestrel fee" with no texts: `Kestrel 0, fee 0` (the `LEFT JOIN`);
  - "fees fee FEES Fee": one entry, `fees 1`; `max_terms=2` keeps the first two terms;
  - a URL first came back three times (whole, host, path), so the query now leaves the whole URL out, like a hyphenated word (design D2): "…target for https://intranet.example/kpi?" gives `Q3 1, FY2027 0, target 1, intranet.example 1, /kpi? 0`
- [x] 2.4 `stages/coverage.py` `assess`: the level rules, `term_coverage`, `top_dense_score` and the note for each level. Table tests for every scenario in the spec, including a `null` term coverage, keyword-only fragments, both values `null`, `min_dense_score: null`, and the same `none` note with and without denials
- [x] 2.5 `stages/coverage.py` `stage`: skip the query when no fragment is kept; build each text from the title and the text; emit the `pipeline.coverage` span and the stage latency; count the level; on an exception, log without the query, set `level = "unavailable"` and `error.reason`, count `unavailable`, return `None`, and still return the `by_stage` entry. Tests for each path
- [x] 2.6 `app.py`: when `retrieval.coverage.enabled`, run the stage after assembly on the kept fragments, append its `by_stage` entry, and pass `coverage=` to the response. Endpoint tests (the `test_retrieve_observability.py` fakes): off gives `coverage: null`, no query and no `coverage` stage; on gives the object, the same single embedding call, and an audit row unchanged; a denied candidate's text never counts; a failing query still returns 200

## 3. MCP server (D5)

- [x] 3.1 `server.ts` `toolResult`: add `coverage` to the text JSON when the pipeline returns a non-null one; leave it out otherwise. Tests for both, that `_meta` is unchanged, and that `retrieve_for_context`'s listed description and input schema don't mention coverage
- [x] 3.2 Check that the harness's A3 parser (`bench/src/opencg_bench/arms.py`, `parse_retrieval_result`), `tests/smoke` and `demo/scripts` tolerate the extra key. Record what each reads. All of them pick out named keys, so an extra `coverage` key changes nothing:
  - the harness's `parse_retrieval_result` reads `correlation_id` and `fragments` with `dict.get`. Each tool call's record also keeps the raw `text`, so a run folder holds every `coverage` object for calibration (task 6.2) without a harness change;
  - `tests/smoke/run.sh` reads `fragments` from `/retrieve`, and only `correlation_id` from the MCP result (`mcp_retrieve`);
  - `demo/scripts/smoke.sh` and `demo/scripts/corpus.py` read `fragments` from `/retrieve`

## 4. Documentation

- [x] 4.1 `docs/MCP.md` ("What `retrieve_for_context` returns": coverage, its levels and the note), `docs/API.md` (`/retrieve`'s `coverage`), `docs/OPERATIONS.md` (the `OPENCG__RETRIEVAL__COVERAGE__*` settings, the counter, rollback), `docs/ARCHITECTURE.md` (the stage table). Run `make check-docs`
- [x] 4.2 `CHANGELOG.md` entry under Unreleased, Added

## 5. Offline checks

- [x] 5.1 `make lint typecheck test-pipeline test-shared test-mcp test-bench check-agent-guides check-docs check-dashboards check-roadmap check-bench-workflows`, and `openspec validate add-answerability-check --strict`. All pass (2026-12-10), with `test-ui`, `test-scripts`, `opa-test` and `openspec-validate` too: pipeline 186, shared 112, MCP 95, bench 780, UI 277, scripts 410, OPA 39/39. `make secrets-scan` can't read a worktree's history from its container, so the same gitleaks image scanned the branch's changed files and diff in no-git mode: no leaks

## 6. Live stack and benchmark (owner)

- [ ] 6.1 Rebuild the changed images from this branch (`docker compose -f infra/compose/docker-compose.yml --env-file .env --profile dev build pipeline mcp-server`), then run `make up-d`, `make smoke` and `make e2e` with the switch off (both must pass, and a `retrieve_for_context` text has no `coverage` key). Then set `OPENCG__RETRIEVAL__COVERAGE__ENABLED=true` in `.env`, run `make up-d` again, and confirm that a `retrieve_for_context` text shows `coverage` and that `opencg_retrieval_coverage_total` increments on the pipeline's `/metrics`. Unset it afterwards
- [ ] 6.2 Development-slice calibration (paid, gemma4:31b only; development runs aren't publishable, so a `.env` toggle is fine here). With the switch off and the demo stack up (`make demo-up`), run `make bench ARMS=A3 MODELS=gemma SLICE=dev RUNS=1`. Set `OPENCG__RETRIEVAL__COVERAGE__ENABLED=true` in `.env`, run `make demo-up` to recreate the pipeline, and run `make bench ARMS=A4-coverage MODELS=gemma SLICE=dev RUNS=1`. From the `A4-coverage` run's `retrieve_for_context` records (the `text` field's `coverage.level`), tabulate the level by question kind. Compare unanswerable abstention, entitled accuracy (especially `synonym` and `supersession`) and leaks between the two runs. Adjust `min_term_coverage` and `min_dense_score` if `weak` or `partial` lands on answerable questions, record the values and the table here, and unset the `.env` toggle
- [ ] 6.3 Fix the measurement stack before the scored run (design D8, "How the benchmark row names its stack"): on a measurement branch from `main` after this change merges, set `retrieval.coverage.enabled: true` and the calibrated thresholds in `opencg.yaml`; run `make bench-target ARM=A4-coverage TARGET=unanswerable_abstention`; commit `opencg.yaml` and `bench/scorecards/LEDGER.md`, so the tree is clean; rebuild the pipeline image from that commit (`docker compose -f infra/compose/docker-compose.yml --env-file .env --profile dev build pipeline`) and run `make demo-up`
- [ ] 6.4 Evaluation-set row from the measurement commit: `make bench ARMS=A4-coverage SLICE=eval`, then `make bench-report RUN=<new-run-id> BASELINE=<reference-run-id> KEEP=A4-coverage`, where `<reference-run-id>` is the reference row in `bench/scorecards/LEDGER.md`. Kept only if unanswerable abstention gains significantly, leaks stay at zero, and the other gated measures (entitled accuracy, entitled calculation accuracy and the reader set) stay within their margins. Record the scorecard and the ledger entry, and rebuild the pipeline from `main` afterwards
- [ ] 6.5 If not kept, leave the switch off and bring the scorecard to the owner before any further change

## 7. Archive

- [ ] 7.1 Archive only after `improve-retrieval-basics` is archived, because this change modifies a requirement it adds
- [ ] 7.2 If 6.4 kept the row, set `retrieval.coverage.enabled` to `true` and the calibrated thresholds in `opencg.yaml` and `RetrievalCoverageCfg`; update the "Coverage signal switch" requirement's text, its "Off by default" scenario and the threshold defaults in the spec, and `docs/OPERATIONS.md`; and add a CHANGELOG line
- [ ] 7.3 `openspec archive add-answerability-check`, and delete its item from `ROADMAP.md` in the same pull request
