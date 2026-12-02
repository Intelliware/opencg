## 0. Roadmap

- [x] 0.1 Set `isolate-smoke-fixtures` in `ROADMAP.md` to `proposed`, with Owner `emphilip`
- [ ] 0.2 On approval, set it to `in-progress`

## 1. Reproduce

- [ ] 1.1 On a local stack, build a backlog of at least 30 leftover smoke runs (repeated `make smoke`, or `fixture.sh create` + `ingest` in a loop) and record which current-run assertions fail across five `make smoke` runs, and at which stage. This confirms the cause before the fix (design, Measurement)

## 2. Run token

- [ ] 2.1 `tests/smoke/lib.sh`: `fixture_token RUN_ID` prints `smk` + the run ID's lowercase letters and digits
- [ ] 2.2 Fixture: add a `SMOKE_RUN_TOKEN` placeholder to the README paragraph with `amber-context protocol` and to the `context_tools.py` module docstring; `fixture_create` replaces it with the token. Keep the fixture under 20 chunks
- [ ] 2.3 `tests/smoke/run.sh`: append the token to every current-run query (`/retrieve`, `/search/vector`, the post-tombstone check, both `mcp_retrieve` calls including `smoke-obs`); the legal copy keeps `LEGAL_PHRASE` and gains its own token
- [ ] 2.4 `tests/smoke/fixture.sh`: a `token RUN_ID` command; update the usage block

## 3. Prune

- [ ] 3.1 `tests/smoke/lib.sh`: `fixture_prune [CURRENT_RUN_ID]`: list smoke run IDs from `opencg.entity` source URIs, list fixture directories in the ingestion container, and select runs to prune (not current; directory gone, or newest entity older than `SMOKE_PRUNE_MAX_AGE_SECONDS`, default 7200)
- [ ] 3.2 Tombstone the pruned runs' edges, then concepts, through `DELETE /graph/edges/{id}` and `DELETE /graph/concepts/{id}` with a reason, using the evidence rule in design D2
- [ ] 3.3 Tombstone the pruned runs' live entities through `DELETE /entities/{id}`
- [ ] 3.4 Delete the pruned runs' entity IDs (live and tombstoned) from `<OPENCG__QDRANT__COLLECTION_PREFIX>git` in batches of 500
- [ ] 3.5 Print counts (runs, entities, concepts, edges, points); exit non-zero on any failed call
- [ ] 3.6 `tests/smoke/run.sh`: a `Prune earlier smoke runs` stage under `run_timed` with `SMOKE_PRUNE_TIMEOUT_SECONDS` (default 120), after the Qdrant version check and before `fixture_create`; its failure message says how to resume
- [ ] 3.7 `tests/smoke/fixture.sh`: a `prune` command with no deadline
- [ ] 3.8 `services/admin-ui/e2e/global-setup.ts`: run `fixture("prune")` before `fixture("create", runId)`

## 4. Spec and docs

- [ ] 4.1 Check that `docs/OPERATIONS.md` and `CONTRIBUTING.md` describe smoke fixtures correctly; add one line on the prune and `fixture.sh prune` where smoke runs are explained. Run `make check-docs`
- [ ] 4.2 Run `bash -n` and `shellcheck` on the changed scripts, and `make lint typecheck` for the e2e setup

## 5. Verify

- [ ] 5.1 On the backlog stack from 1.1: the first `make smoke` prunes the backlog within its deadline and passes; then 10 consecutive `make smoke` runs pass, each pruning exactly one earlier run
- [ ] 5.2 Idempotence: `tests/smoke/fixture.sh prune` twice in a row; the second prunes nothing and exits zero
- [ ] 5.3 Isolation: with the demo packs seeded, run `make smoke` and confirm `make demo-smoke` still passes and no `git://opencg-demo-` or `git://opencg-corpus-` entity changed
- [ ] 5.4 Concurrency: start `make e2e`, then run `make smoke` while it runs; both pass, and the smoke's prune leaves the e2e run alone
- [ ] 5.5 Failure path: stop the pipeline during the prune stage; the smoke exits non-zero naming the stage, and the next run finishes the prune
- [ ] 5.6 `OPENCG_TEST_AUTH_MODE=none make smoke` and `make smoke && make e2e` (oidc) pass; `make smoke-obs` passes
- [ ] 5.7 `openspec validate isolate-smoke-fixtures --strict`, `make check-roadmap`, `make check-docs`, `make check-agent-guides`

## 6. Ship

- [ ] 6.1 Add a CHANGELOG entry, commit and open the pull request
- [ ] 6.2 After merge, `openspec archive isolate-smoke-fixtures` and delete its `ROADMAP.md` item in the same pull request
