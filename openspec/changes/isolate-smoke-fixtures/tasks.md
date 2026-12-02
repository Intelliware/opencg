## 0. Roadmap

- [x] 0.1 Set `isolate-smoke-fixtures` in `ROADMAP.md` to `proposed`, with Owner `emphilip`
- [ ] 0.2 On approval, set it to `in-progress`

## 1. Reproduce

- [ ] 1.1 On a local stack, build a backlog of at least 30 leftover smoke runs with repeated `make smoke`. Run `make smoke` five more times and `make e2e` once, and record which current-run lookups fail and at which stage. If none fails, stop and report to the owner before phase 3 (design, Measurement)

## 2. Token

- [ ] 2.1 `tests/smoke/lib.sh`: `fixture_token ID` prints `smk` + the ID's lowercase letters and digits
- [ ] 2.2 Fixture: put a `SMOKE_RUN_TOKEN` placeholder in every README paragraph and in the docstring of each function in `context_tools.py` (not the module docstring, which no chunk keeps); `fixture_create` replaces it with the copy's token; `fixture_add_phrase` writes the legal copy's token instead of a separate phrase
- [ ] 2.3 Unit test (ingestion tests): stamp the fixture as `fixture_create` does and run `chunk_text` and `chunk_code_by_symbols` over it; assert fewer than 20 chunks, at least one with symbol metadata, every chunk containing the token and none containing another copy's
- [ ] 2.4 Unit test (`services/pipeline/tests/test_smoke_script_config.py` or a new `scripts/tests/` test): `fixture_token` for a smoke ID, a `-legal` ID and an `e2e-…-ui` ID
- [ ] 2.5 `tests/smoke/run.sh`: append the main copy's token to `/retrieve`, `/search/vector`, the post-tombstone check, the MCP call and the `smoke-obs` traced call; replace `LEGAL_PHRASE` with the legal copy's token in the four legal-copy queries

## 3. Prune

- [ ] 3.1 Move `PIPELINE_URL`, `QDRANT_URL` and `psql_value` from `run.sh` into `lib.sh`
- [ ] 3.2 `run_timed`: cap each stage's deadline at the overall budget left, and accept an optional resume hint printed on failure
- [ ] 3.3 `lib.sh` `fixture_prune [KEEP_ID…]`: read tenant and collection prefix from `load_config()` in the pipeline container; select prefixes per design D2 step 2 (tenant-scoped, still has work, directory missing or `max(updated_at)` older than `SMOKE_PRUNE_MAX_AGE_SECONDS`)
- [ ] 3.4 `tests/smoke/prune.py` (standard library): one kept-alive HTTP connection per service, a timeout on every request, fed one batch of up to 200 IDs and a fresh header file per call
- [ ] 3.5 Graph: tombstone the stub edges ending at, then the stub concepts named after, each selected prefix (`Smoke catalogue <id>`, `Context windows <id>`), with reason `smoke: prune earlier runs`
- [ ] 3.6 Qdrant: 404 on the collection means zero points; otherwise look up the selected prefixes' chunk IDs, then delete the existing ones with `points/delete?wait=true` in batches of 500
- [ ] 3.7 Entities: tombstone the selected prefixes' live entities; then `fixture_remove` any selected prefix whose directory still exists
- [ ] 3.8 Print counts (prefixes, entities, concepts, edges, points); exit non-zero on any failed call
- [ ] 3.9 `run.sh`: a `Prune earlier smoke runs` stage under `run_timed` with `SMOKE_PRUNE_TIMEOUT_SECONDS` (default 120) and the resume hint, after the Qdrant version check and before `fixture_create`, keeping the current run's IDs
- [ ] 3.10 `fixture.sh prune [KEEP_ID…]`: `auth_init`, `trap auth_cleanup EXIT`, no deadline; update the usage block
- [ ] 3.11 `services/admin-ui/e2e/global-setup.ts`: run `fixture("prune")` before `fixture("create", runId)`

## 4. Docs and static checks

- [ ] 4.1 Where `docs/OPERATIONS.md` and `CONTRIBUTING.md` explain smoke and e2e, add one line each on the prune, `fixture.sh prune`, and not running smoke and e2e at the same time. Run `make check-docs`
- [ ] 4.2 `bash -n` and `shellcheck` on the changed scripts; `make lint typecheck test`

## 5. Verify

- [ ] 5.1 On the backlog stack from 1.1: the first `make smoke` prunes the backlog within its deadline (or after one `fixture.sh prune`) and passes; then 10 consecutive `make smoke` runs pass, each pruning exactly the previous run's prefixes (two in `oidc` mode); then `make e2e` passes
- [ ] 5.2 Idempotence: `tests/smoke/fixture.sh prune` twice in a row; the second selects nothing and exits zero
- [ ] 5.3 Isolation: with the demo packs seeded, run `make smoke`; confirm no `git://opencg-demo-` or `git://opencg-corpus-` entity changed and `make demo-smoke` still passes
- [ ] 5.4 Directory guard: `fixture.sh create` + `ingest` a copy and leave its directory in place, without recreating ingestion; run `fixture.sh prune` and confirm the copy is untouched; set `SMOKE_PRUNE_MAX_AGE_SECONDS=1` and confirm it is pruned and its directory removed
- [ ] 5.5 Shared graph: after a prune and a new smoke run, the Graphifyy concepts for the fixture's file and functions are not tombstoned, and the code-graph assertions pass
- [ ] 5.6 Failure path: stop the pipeline during the prune stage; the smoke exits non-zero naming the stage and `fixture.sh prune`; the next run finishes the prune
- [ ] 5.7 `OPENCG_TEST_AUTH_MODE=none make smoke`, `make smoke && make e2e` (oidc) and `make smoke-obs` pass
- [ ] 5.8 `openspec validate isolate-smoke-fixtures --strict`, `make check-roadmap`, `make check-docs`, `make check-agent-guides`

## 6. Ship

- [ ] 6.1 Add a CHANGELOG entry, commit and open the pull request
- [ ] 6.2 After merge, `openspec archive isolate-smoke-fixtures` and delete its `ROADMAP.md` item in the same pull request
