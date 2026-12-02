## 0. Roadmap

- [x] 0.1 Set `isolate-smoke-fixtures` in `ROADMAP.md` to `proposed`, with Owner `emphilip`
- [x] 0.2 On approval, set it to `in-progress`, with Size `M` (owner decision 6), and add the follow-up item `fix-concept-tombstone-consistency` (owner decisions 4 and 5)

## 1. Reproduce

- [ ] 1.1 On a local stack, build a backlog of at least 50 copies with a `fixture.sh create` + `ingest` loop, plus a few real `make smoke` runs. Run `make smoke` five times and `make e2e` once, and record which current-run lookups fail and at which stage. If none fails, stop and report to the owner before phase 3 (design, Measurement)

## 2. Token

- [x] 2.1 `tests/smoke/lib.sh`: `fixture_token ID` folds ASCII uppercase to lowercase, drops every character that is not a letter or digit, and prefixes `smk`
- [x] 2.2 Fixture: put a `SMOKE_RUN_TOKEN` placeholder in every README paragraph and in the docstring of each function in `context_tools.py` (not the module docstring, which no chunk keeps); `fixture_create` replaces it with the copy's token; the line `fixture_add_phrase` appends to the legal copy carries the legal copy's token instead of `LEGAL_PHRASE`
- [x] 2.3 Unit test (ingestion tests): stamp the fixture as `fixture_create` does and run `chunk_text` and `chunk_code_by_symbols` over it; assert fewer than 20 chunks, at least one with symbol metadata, and, with whole-word matching (`\b<token>\b`), every chunk containing its copy's token and none containing another copy's (test with a main and a `-legal` token, where one is a prefix of the other)
- [x] 2.4 Unit test in `scripts/tests/`: `fixture_token` for a smoke ID, a `-legal` ID, an `e2e-…-ui` ID, and two mixed-case IDs that must give different tokens (`FOO`, `BAR`)
- [x] 2.5 `tests/smoke/run.sh`: append the main copy's token to `/retrieve`, `/search/vector`, the post-tombstone check, the MCP call and the `smoke-obs` traced call; use the legal copy's token in place of `$LEGAL_PHRASE` in the legal-copy queries (`run.sh:437,462,480`)

## 3. Prune

- [x] 3.1 Move `PIPELINE_URL`, `QDRANT_URL` and `psql_value` from `run.sh` into `lib.sh`
- [x] 3.2 `run_timed` and `cleanup()`: cap each stage's deadline at the overall budget left and fail at once when none is left; launch the stage with `set -m` … `&` … `set +m` and `</dev/null` so it gets its own process group; on timeout and in `cleanup()`, `kill -TERM -- -$ACTIVE_PID`, poll `kill -0 -- -$ACTIVE_PID` until it is gone, `KILL` after 5 s; keep the stage timer in a global and stop it in `cleanup()` before `auth_cleanup`; accept an optional resume hint printed on failure
- [x] 3.3 `lib.sh` `fixture_prune [KEEP_ID…]`: one `docker compose exec -T pipeline` call for the tenant and collection prefix (`load_config()`) and the auth mode (`OPENCG__AUTH__MODE`, default `none`; tokens only in `oidc`); one `docker compose exec -T ingestion` call for the directory list, failing the prune if it fails; select prefixes per design D2 step 2 (tenant-scoped; not kept; a live entity, stub concept or stub-concept edge left; directory missing or `max(updated_at)` older than `SMOKE_PRUNE_MAX_AGE_SECONDS`)
- [x] 3.4 `tests/smoke/prune.py` (standard library): one kept-alive HTTP connection per service, a timeout on every request, one reconnect-and-retry on `RemoteDisconnected`, `ConnectionResetError` or `BrokenPipeError`, and a `SIGTERM` handler that raises `SystemExit(143)` at once; fed one batch of up to 200 calls (and, in `oidc` mode, a fresh header file) per invocation, in per-prefix order
- [x] 3.5 `scripts/tests/test_smoke_prune.py` (run by `make test-scripts`), with `prune.py` against a local `ThreadingHTTPServer` stub: Qdrant collection 404 (zero points, exit zero), filtering to existing points and the counts, 500-ID batching of both Qdrant calls, a non-2xx response (exit non-zero), a request timeout, one reconnect after the server closes an idle socket (both the reset and the broken-pipe case), and exit 143 on `SIGTERM` during a slow request with no further request. Also `scripts/tests/test_smoke_prune_selection.py`: `fixture_prune` against a fake `docker` and an HTTP stub, covering selection (directory, age, kept IDs), per-copy step order, a failed directory listing, open mode sending no token, and a bad kept ID
- [x] 3.6 Per prefix, in order: tombstone the edges with either endpoint at its stub concepts (`Smoke catalogue <id>`, `Context windows <id>`), then those concepts, with reason `smoke: prune earlier runs`; delete its existing chunk points (`points` lookup then `points/delete?wait=true`, 500 IDs a batch; 404 means none); tombstone its live entities; then, if its directory still exists (age-pruned), `fixture_remove` it before the next prefix. **Deviation:** an age-pruned copy's directory is removed after its Qdrant points and *before* its entities, not after them: if the prune stops in between, the missing directory still selects the copy next time, so no directory can leak. Copies are pruned in rounds of up to 25, each step for the whole round before the next step (per-copy order is unchanged)
- [x] 3.7 Print counts (prefixes, entities, concepts, edges, points); exit non-zero on any failed call
- [x] 3.8 `run.sh`: a `Prune earlier smoke runs` stage under `run_timed` with `SMOKE_PRUNE_TIMEOUT_SECONDS` (default 120) and the resume hint, after the Qdrant version check and before `fixture_create`, keeping the current run's IDs
- [x] 3.9 `fixture.sh prune [KEEP_ID…]`: `auth_init`, `trap auth_cleanup EXIT`, no deadline; update the usage block
- [x] 3.10 `services/admin-ui/e2e/global-setup.ts`: run `fixture("prune")` before `fixture("create", runId)` and `console.log` its output

## 4. Docs and static checks

- [ ] 4.1 Where `docs/OPERATIONS.md` and `CONTRIBUTING.md` explain smoke and e2e, add one line each on the prune, clearing an old backlog with `fixture.sh prune` first, and not running smoke and e2e at the same time. Run `make check-docs`
- [ ] 4.2 `bash -n` and `shellcheck` on the changed scripts; `make lint typecheck test`

## 5. Verify

- [ ] 5.1 On the backlog stack from 1.1: the first `make smoke` prunes the backlog within its deadline (or after one `fixture.sh prune`) and passes; then 10 consecutive `make smoke` runs pass, each pruning exactly the previous run's prefixes (two in `oidc` mode); then `make e2e` passes, and its setup log shows the last smoke run's two prefixes pruned before its fixture was created
- [ ] 5.2 Audit and vectors: after a prune in `oidc` mode, check that `access_audit_log` has an `entity.tombstone` allow row with principal `service-account-opencg-smoke` for each pruned entity, `graph_audit_log` has a tombstone row for each pruned concept and edge, and Qdrant holds no point for any pruned chunk ID
- [ ] 5.3 Lexical isolation: with two live copies ingested by `fixture.sh` (no prune between), run the lexical leg's full-text condition (`plainto_tsquery('simple', …)` as in `catalog.lexical_search`) through `fixture.sh sql` with one copy's token query, and confirm every entity ranked above zero is from that copy; then confirm `/retrieve` with that query returns a fragment from that copy
- [ ] 5.4 Idempotence and open mode: right after `make e2e` (whose teardown returns the stack to `none` mode and stops Keycloak), run `tests/smoke/fixture.sh prune` twice with `OPENCG_TEST_AUTH_MODE` unset; both exit zero without requesting a token, and the second selects nothing
- [ ] 5.5 Data outside the prune: with the demo packs seeded, and one copy created with `fixture.sh create`, ingested with the ingestion CLI under `OPENCG__TENANT=prune-check`, and its directory removed, run `make smoke`; confirm no `git://opencg-demo-` or `git://opencg-corpus-` entity and nothing in the `prune-check` tenant changed, and `make demo-smoke` still passes
- [ ] 5.6 Directory guard and kept IDs: `fixture.sh create` + `ingest` two copies; leave the first copy's directory in place, without recreating ingestion, and remove the second's. Run `fixture.sh prune <second-id>`: neither copy changes. Run `fixture.sh prune`: only the second is pruned. Then set `SMOKE_PRUNE_MAX_AGE_SECONDS=1`: the first is pruned and its directory removed
- [ ] 5.7 Left-over edge: ingest a copy, remove its directory, tombstone its entities and both stub concepts through the API but not its edges; `fixture.sh prune` selects it and tombstones those edges
- [ ] 5.8 Shared graph: after a prune and a new smoke run, the Graphifyy concepts `context_tools.py`, `select_context()` and `assemble_context()` are not tombstoned, and the code-graph assertions pass
- [ ] 5.9 Stage failure, deterministically: on a backlog, run `make smoke` with `SMOKE_PRUNE_TIMEOUT_SECONDS=1`; it exits non-zero naming the prune stage and `fixture.sh prune`, `pgrep -f tests/smoke/prune.py` finds nothing once it exits, and the next run finishes the prune. Run `fixture.sh prune` with `PIPELINE_URL` pointing at an unused port; it exits non-zero having tombstoned nothing. Stop the ingestion container and run `fixture.sh prune`; the directory listing fails, it exits non-zero, and no entity, concept, edge or point changed
- [ ] 5.10 `OPENCG_TEST_AUTH_MODE=none make smoke`, `make smoke && make e2e` (oidc) and `make smoke-obs` pass
- [ ] 5.11 `openspec validate isolate-smoke-fixtures --strict`, `make check-roadmap`, `make check-docs`, `make check-agent-guides`

## 6. Ship

- [ ] 6.1 Add a CHANGELOG entry, commit and open the pull request
- [ ] 6.2 After merge, `openspec archive isolate-smoke-fixtures` and delete its `ROADMAP.md` item in the same pull request
