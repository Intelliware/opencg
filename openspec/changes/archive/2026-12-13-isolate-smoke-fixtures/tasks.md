## 0. Roadmap

- [x] 0.1 Set `isolate-smoke-fixtures` in `ROADMAP.md` to `proposed`, with Owner `emphilip`
- [x] 0.2 On approval, set it to `in-progress`, with Size `M` (owner decision 6), and add the follow-up item `fix-concept-tombstone-consistency` (owner decisions 4 and 5)

## 1. Reproduce

- [x] 1.1 On a local stack, build a backlog of at least 50 copies with a `fixture.sh create` + `ingest` loop, plus a few real `make smoke` runs. Run `make smoke` five times and `make e2e` once, and record which current-run lookups fail and at which stage. If none fails, stop and report to the owner before phase 3 (design, Measurement). **Result:** Reproduced on the shared stack (73 leftover copies, plus 50 built; 85 unpromoted 0.99 candidates). Pre-change code (cf1fd2a): 3 of 5 `make smoke` runs failed at "Retrieve current-run context" (every fragment from older copies); `make e2e` failed `graph.spec.ts` "promote one run candidate and reject the other" (reject row pushed off the 50-row candidate tab)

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
- [x] 3.4 `tests/smoke/prune.py` (standard library): one kept-alive HTTP connection per service, a timeout on every request, one reconnect-and-retry on `RemoteDisconnected`, `ConnectionResetError` or `BrokenPipeError`, and a `SIGTERM` handler that raises `SystemExit(143)` at once; fed one batch of up to 200 calls (and, in `oidc` mode, a fresh header file) per invocation; the calls follow design D2 step 3 (rounds of up to 25 copies, each step for the whole round)
- [x] 3.5 `scripts/tests/test_smoke_prune.py` (run by `make test-scripts`), with `prune.py` against a local `ThreadingHTTPServer` stub: Qdrant collection 404 (zero points, exit zero), filtering to existing points and the counts, 500-ID batching of both Qdrant calls, a non-2xx response (exit non-zero), a request timeout, one reconnect after the server closes an idle socket (both the reset and the broken-pipe case), and exit 143 on `SIGTERM` during a slow request with no further request. Also `scripts/tests/test_smoke_prune_selection.py`: `fixture_prune` against a fake `docker` and an HTTP stub, covering selection (directory, age, kept IDs), per-copy step order, a failed directory listing, open mode sending no token, and a bad kept ID
- [x] 3.6 Per prefix, in order: tombstone the edges with either endpoint at its stub concepts (`Smoke catalogue <id>`, `Context windows <id>`), then those concepts, with reason `smoke: prune earlier runs`; delete its existing chunk points (`points` lookup then `points/delete?wait=true`, 500 IDs a batch; 404 means none); remove its directory if it was age-pruned (failing the prune if that fails); tombstone its live entities last. In rounds of up to 25 copies (design D2 step 3)
- [x] 3.7 Print counts (prefixes, entities, concepts, edges, points); exit non-zero on any failed call
- [x] 3.8 `run.sh`: a `Prune earlier smoke runs` stage under `run_timed` with `SMOKE_PRUNE_TIMEOUT_SECONDS` (default 120) and the resume hint, after the Qdrant version check and before `fixture_create`, keeping the current run's IDs
- [x] 3.9 `fixture.sh prune [KEEP_ID…]`: `auth_init`, `trap auth_cleanup EXIT`, no deadline; update the usage block
- [x] 3.10 `services/admin-ui/e2e/global-setup.ts`: run `fixture("prune")` before `fixture("create", runId)` and `console.log` its output

## 4. Docs and static checks

- [x] 4.1 Where `docs/OPERATIONS.md` and `CONTRIBUTING.md` explain smoke and e2e, add one line each on the prune, clearing an old backlog with `fixture.sh prune` first, and not running smoke and e2e at the same time. Run `make check-docs`
- [x] 4.2 `bash -n` and `shellcheck` on the changed scripts; `make lint typecheck test`

## 5. Verify

- [x] 5.1 On the backlog stack from 1.1: the first `make smoke` prunes the backlog within its deadline (or after one `fixture.sh prune`) and passes; then 10 consecutive `make smoke` runs pass, each pruning exactly the previous run's prefixes (two in `oidc` mode); then `make e2e` passes, and its setup log shows the last smoke run's two prefixes pruned before its fixture was created. **Result:** First run pruned 132 copies (602 entities, 264 concepts, 247 edges, 396 points) in 8 s and passed; then 10 consecutive passes, each pruning exactly 2 copies; then `make e2e` passed (23 passed, 1 skipped), its setup log showing the last smoke's 2 copies pruned
- [x] 5.2 Audit and vectors: after a prune in `oidc` mode, check that `access_audit_log` has an `entity.tombstone` allow row with principal `service-account-opencg-smoke` for each pruned entity, `graph_audit_log` has a tombstone row for each pruned concept and edge, and Qdrant holds no point for any pruned chunk ID. **Result:** All 602 pruned entities have an `entity.tombstone` allow row by `service-account-opencg-smoke`; 264 concept and 247 edge tombstone rows with the prune reason, same actor; Qdrant kept fixture points only for the current run's two copies
- [x] 5.3 Lexical isolation: with two live copies ingested by `fixture.sh` (no prune between), run the lexical leg's full-text condition (`plainto_tsquery('simple', …)` as in `catalog.lexical_search`) through `fixture.sh sql` with one copy's token query, and confirm every entity ranked above zero is from that copy; then confirm `/retrieve` with that query returns a fragment from that copy. **Result:** Full-text condition with `smklexa`: only `lexa` ranks above zero (both copies do without the token); `/retrieve` returns a `lexa` fragment first
- [x] 5.4 Idempotence and open mode: right after `make e2e` (whose teardown returns the stack to `none` mode and stops Keycloak), run `tests/smoke/fixture.sh prune` twice with `OPENCG_TEST_AUTH_MODE` unset; both exit zero without requesting a token, and the second selects nothing. **Result:** Stack left in `none` mode with Keycloak stopped: first prune removed the e2e run's 2 copies as `local-dev` with no token request; second selected nothing; both exit 0
- [x] 5.5 Data outside the prune: with the demo packs seeded, and one copy created with `fixture.sh create`, ingested with the ingestion CLI under `OPENCG__TENANT=prune-check`, and its directory removed, run `make smoke`; confirm no `git://opencg-demo-` or `git://opencg-corpus-` entity and nothing in the `prune-check` tenant changed, and `make demo-smoke` still passes. **Result:** Demo packs and corpus were already loaded, so `make demo-seed` was not run. A copy in tenant `prune-check` (5 entities, 5 concepts, 3 points) was untouched. `make demo-smoke` was not run: it calls `demo/scripts/reset.sh all`, which tombstones the owner's demo packs. Instead, live non-fixture entities per source prefix (5,899 across 51 demo and corpus prefixes) and non-fixture Qdrant points (4,390) were identical before the first prune and after the last
- [x] 5.6 Directory guard and kept IDs: `fixture.sh create` + `ingest` two copies; leave the first copy's directory in place, without recreating ingestion, and remove the second's. Run `fixture.sh prune <second-id>`: neither copy changes. Run `fixture.sh prune`: only the second is pruned. Then set `SMOKE_PRUNE_MAX_AGE_SECONDS=1`: the first is pruned and its directory removed. **Result:** Kept ID: nothing pruned; no keep: only the copy without a directory; `SMOKE_PRUNE_MAX_AGE_SECONDS=1`: the copy with a directory pruned and its directory removed
- [x] 5.7 Left-over edge: ingest a copy, remove its directory, tombstone its entities and both stub concepts through the API but not its edges; `fixture.sh prune` selects it and tombstones those edges. **Result:** Entities and stub concepts tombstoned through the API, 2 edges left live; the prune selected the copy and tombstoned both edges (and 3 leftover points)
- [x] 5.8 Shared graph: after a prune and a new smoke run, the Graphifyy concepts `context_tools.py`, `select_context()` and `assemble_context()` are not tombstoned, and the code-graph assertions pass. **Result:** `context_tools.py`, `select_context()` and `assemble_context()` stay `confirmed`; the code-graph assertion passed
- [x] 5.9 Stage failure, deterministically: on a backlog, run `make smoke` with `SMOKE_PRUNE_TIMEOUT_SECONDS=1`; it exits non-zero naming the prune stage and `fixture.sh prune`, `pgrep -f tests/smoke/prune.py` finds nothing once it exits, and the next run finishes the prune. Run `fixture.sh prune` with `PIPELINE_URL` pointing at an unused port; it exits non-zero having tombstoned nothing. Stop the ingestion container and run `fixture.sh prune`; the directory listing fails, it exits non-zero, and no entity, concept, edge or point changed. **Result:** 1 s deadline: stage failed (exit 143) with the resume hint, no `prune.py` left, next smoke pruned all 42 copies and passed. 2 s deadline interrupted a prune mid-round; the next smoke finished it (38 copies, graph objects for only the 17 not yet done) and passed. Unreachable `PIPELINE_URL` and a stopped ingestion container each exit 1 with nothing changed
- [x] 5.10 `OPENCG_TEST_AUTH_MODE=none make smoke`, `make smoke && make e2e` (oidc) and `make smoke-obs` pass. **Result:** All four passed: open-mode smoke, `oidc` smoke, `make e2e` (23 passed, 1 skipped) and `make smoke-obs`; the observability containers were removed afterwards and the collector put back on its base config
- [x] 5.11 `openspec validate isolate-smoke-fixtures --strict`, `make check-roadmap`, `make check-docs`, `make check-agent-guides`

## 6. Review follow-ups

- [x] 6.1 `fixture_token` appends the first 10 hex digits of the ID's SHA-256, so IDs that fold alike (`AB`, `A-B`, `ab`) get distinct tokens; unit test in `scripts/tests/test_smoke_lib.py`
- [x] 6.2 Ownership (design D7): stub concepts linked by any edge, live or tombstoned, to evidence from a non-fixture entity are not owned; each round reselects its prefixes and lists directories again; each batch is selected again after the previous one; the entity tombstone compares the reply's `updated_at` with the one checked and stops on a mismatch; the Qdrant delete is a filter on point ID, chunk text and tenant. Tests in `test_smoke_prune.py`, `test_smoke_prune_selection.py` and `test_smoke_prune_ownership.py`
- [x] 6.3 Order per round: Qdrant points, edges, concepts, aged directories, entities (design D2 step 3)
- [x] 6.4 Qdrant URL read as `qdrant-client` reads it (no scheme is http, missing port is 6333, path ignored); a non-http(s) scheme is refused without printing the URL
- [x] 6.5 Each prune tags its helper with its own tag, and stops only that helper
- [x] 6.6 `fixture.sh adopt [--yes]` (design D8): lists unrecorded copies that match the fixture exactly and records them only after confirmation; documented in `docs/OPERATIONS.md`
- [x] 6.7 `global-setup.ts`: a failure after the overlays are applied removes the run's copies and restores the overlays (unless `E2E_KEEP_OVERLAY=1`), then rethrows
- [x] 6.8 `test_smoke_prune.py`: the malformed-response server is stopped and joined
- [x] 6.9 Rerun `make smoke` (both auth modes) and `make e2e` on the live stack with these changes (Done: covered by the combined `development` stack, which includes this change. `make smoke` and `make e2e` passed in `oidc` and `none` modes (`add-mcp-connect-page` task 4.3, 2026-12-13), and smoke, e2e and smoke again passed after `make down-v` (`fix-legal-fixture-prune` task 3.3, 2026-12-12).)

## 7. Ship

- [x] 7.1 Add a CHANGELOG entry, commit and open the pull request (Done: the CHANGELOG entry is in place, and the change merged as #15 with `static`, `stack`, `observability` and `dependency-review` green.)
- [x] 7.2 After merge, `openspec archive isolate-smoke-fixtures` and delete its `ROADMAP.md` item in the same pull request (Done: archived on 2026-12-13.)

## Disposition at archive (2026-12-13)

| Task | Disposition |
|---|---|
| 6.9 Smoke (both auth modes) and e2e | Covered by the combined `development` stack runs (smoke and e2e, both auth modes) |
| 7.1 CHANGELOG, commit, pull request | Done: merged as #15 |
| 7.2 Archive | Done |
