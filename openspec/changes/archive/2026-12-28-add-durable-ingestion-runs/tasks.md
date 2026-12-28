## 0. Stack on add-connector-framework

- [x] 0.1 Confirm `add-connector-framework` (PR #46) is merged to `main`, or base this branch on `origin/add-connector-framework`; rebase onto `main` once #46 merges. Don't start Phase 1 on a base without #46's `IngestionRun.source`, `trigger`, `tombstoned` and `embed_errors`.
- [x] 0.2 Set the roadmap item to `in-progress`.

## 1. Schema and shared types

- [x] 1.1 Add `infra/postgres/init/125_ingestion_runs.sql` (design D2): table, three indexes, grants, re-runnable header comment with the `make db-apply` line.
- [x] 1.2 `services/pipeline/src/opencg_pipeline/storage/schema.py`: add `("opencg", "ingestion_run", None): "125_ingestion_runs.sql"`; extend `services/pipeline/tests/test_schema.py`.
- [x] 1.3 `packages/shared-py/src/opencg_shared/types.py`: add `interrupted` to `IngestionRunStatus`; add `IngestionRunPage {runs, next_before}`; export both from `__init__.py`.
- [x] 1.4 `packages/shared/src/index.ts`: mirror the status value and `IngestionRunPage`.
- [x] 1.5 `packages/shared-py/src/opencg_shared/config.py`: `IngestionRunsCfg(retention_days: int = 90, 1..3650)` under `IngestionCfg.runs`; tests in `packages/shared-py/tests/test_config.py` (default, bounds error names the field). Add the commented default to `opencg.yaml`.
- [x] 1.6 `packages/shared-py/src/opencg_shared/metrics.py`: counter `opencg_ingestion_run_record_errors_total{op}`; update the module docstring; test in `test_observability.py`.
- [x] 1.7 `make test-shared` and `make test-pipeline` pass.

## 2. Postgres RunStore

- [x] 2.1 Rewrite `services/ingestion/src/opencg_ingestion/runs.py` as `RunStore(pool, tenant, *, retention_days)` with `add`, `update`, `list_recent`, `list_page(limit, before, source, status)`, `recover_interrupted()` and `prune()` (design D3–D6). Cursor encode/decode helpers; `error` cut to 2,000 characters.
- [x] 2.2 `services/ingestion/tests/test_runs.py`: fake `_Pool` / `_Conn` asserting SQL and arguments for every method, tenant filter on every statement, `COALESCE` update, `finished_at` on finish, prune never touching active statuses, cursor round-trip and malformed cursor.
- [x] 2.3 Add a new in-memory double, `MemoryRunStore`, to `services/ingestion/tests/conftest.py` implementing the Postgres `RunStore` interface (`add`, `update`, `list_recent`, `list_page`, `recover_interrupted`, `prune`) with injectable per-method failures; point `test_server.py` at it instead of the deque `RunStore(cap=10)`. The scheduler tests stub `run_one` and stay as they are.
- [x] 2.4 `make test-ingestion` passes.

## 3. Service wiring and routes

- [x] 3.1 `services/ingestion/src/opencg_ingestion/server.py` lifespan: build `RunStore` on the catalogue pool and `cfg.tenant`; attempt `recover_interrupted()` then `prune()` before the scheduler starts; log and count (`recover`, `prune`) failures without stopping startup, leaving rows unchanged; `recover_interrupted()` uses `UPDATE ... RETURNING connector` and increments `opencg_ingestion_runs_total{connector, status="interrupted"}` once per returned row; the `error` says no terminal status was recorded.
- [x] 3.2 `POST /run/git`: return `503` and count `op="add"` when `add` fails; in the background task, wrap `update` calls so a failure logs the run ID and counts `op="update"`; call `prune()` after the finishing update.
- [x] 3.3 #46's `run_configured` and scheduler: skip the tick (log, count `op="add"`) when `add` fails; same best-effort `update`.
- [x] 3.4 Add `GET /runs` (query validation → `400`, `ingestion.read` in `oidc` mode); `GET /runs/recent` reads `list_recent()` (100).
- [x] 3.5 `services/ingestion/tests/test_server.py`: history survives a new app instance on the same fake pool; interrupted recovery at startup leaves `connector_state` untouched; `503` on add failure with nothing started and `op="add"` counted; update failure keeps the ingest; a failed update to `succeeded` then a new app instance gives `interrupted` with the no-terminal-status error and `connector_state` unchanged; failed recovery is counted `op="recover"`, startup continues and rows stay `running`; recovery counts `interrupted` per connector; `/runs` paging (120 → 50/50/20), filters, bad cursor/status/limit; `ingestion.read` on `/runs` in `oidc` mode.
- [x] 3.6 `make test-ingestion` and `make lint typecheck` pass.

## 4. Pipeline proxy

- [x] 4.1 `services/pipeline/src/opencg_pipeline/admin_routes.py`: `GET /ingestion/runs` proxying to `/runs` with the query string; `POST /ingestion/git/run` forwards an upstream `503` (and its body) instead of `_proxy`'s `502`.
- [x] 4.2 `services/pipeline/src/opencg_pipeline/security.py`: `("GET", "/ingestion/runs"): "ingestion.read"` in `ROUTE_ACTIONS`; the route-coverage unit test passes. No OPA policy change (the action exists); run `make opa-test`.
- [x] 4.3 `services/pipeline/tests/test_admin_routes.py`: an upstream `503` on `POST /ingestion/git/run` reaches the client as `503`, other `5xx` still `502`; proxy passes `limit`, `before`, `source`, `status` through; `403` and audit row without `ingestion.read`.
- [x] 4.4 `make test-pipeline` passes.

## 5. Admin UI

- [x] 5.1 `services/admin-ui/src/lib/api.ts`: `listRuns({before, source, status, limit})` returning `IngestionRunPage` (empty page on a non-OK answer, as the other list reads do today).
- [x] 5.2 `services/admin-ui/src/app/ingestion/page.tsx`: read `searchParams`; "Run history" section from `listRuns`; source and status `GET` form; "Older runs" and "Newest" links; remove the in-memory notice; connector-card summaries keep using `listRecentRuns()`.
- [x] 5.3 `services/admin-ui/src/components/IngestionRunRow.tsx`: `interrupted` badge with the error tooltip; add the `Interrupted` story to `IngestionRunRow.stories.tsx` and a case to `IngestionRunRow.test.tsx`.
- [x] 5.4 If `redesign-admin-data-pages` (PR #36) has merged, apply 5.2–5.3 to its `DataTable` layout instead and keep its polling on `runs/recent`. (Not merged on `development`, so nothing to port.)
- [x] 5.5 Playwright: extend the ingestion spec in `services/admin-ui/e2e/` for paging links and the filter URL (spec added and typechecked; run with `make e2e`).
- [x] 5.6 `make test-ui`, `make typecheck` and Storybook build pass.

## 6. Docs

- [x] 6.1 `docs/API.md`: `GET /runs` and `GET /ingestion/runs`; `/runs/recent` no longer "in-memory".
- [x] 6.2 `docs/OPERATIONS.md`: `make db-apply SQL=125_ingestion_runs.sql` on existing volumes, `ingestion.runs.retention_days`, the `interrupted` status and what to do about it, the single-replica constraint.
- [x] 6.3 `CHANGELOG.md` `[Unreleased]`: run history is durable in Postgres (`opencg.ingestion_run`, `GET /runs`, `GET /ingestion/runs`), the new `interrupted` status, `ingestion.runs.retention_days`, and existing volumes need `make db-apply SQL=125_ingestion_runs.sql`.
- [x] 6.4 `make check-docs` and `make check-agent-guides` pass.

## 7. Live-stack verification

- [x] 7.1 `tests/smoke/run.sh`: after the existing git run succeeds, restart the ingestion container, wait for `readyz`, and assert `GET /ingestion/runs/recent` still lists the run with its counts; assert `GET /ingestion/runs?limit=1` returns one run and a `next_before`. (Done: three "Durable run history" steps start two runs with `POST /ingestion/git/run` (a registered fixture copy under `/tmp`, polled to `succeeded`, and a missing path that fails at the clone, so a one-run page has a `next_before` on a fresh volume) with ingestion on the e2e chat-stub overlay, force-recreate ingestion on the smoke configuration, wait for `/readyz`, require both runs to read the same, page with `limit=1` and `before`, and delete the two run rows. They sit after the `/metrics` checks, because recreating ingestion empties its multiprocess counters. Passed in CI run https://github.com/Intelliware/opencg/actions/runs/49665242028.)
- [x] 7.2 On an existing volume, `make db-apply SQL=125_ingestion_runs.sql`, then `make up-d`, `make smoke` and `make e2e` pass. (CI run https://github.com/Intelliware/opencg/actions/runs/49665242028 proves the fresh-volume path, where the init script creates the table and `make smoke` and `make e2e` pass. Done locally on 2026-12-28 at `development` `035834da`, on a copy of a development volume created on 2026-12-12, before `125_ingestion_runs.sql` existed: the script re-ran cleanly with the table present, and again after `DROP TABLE opencg.ingestion_run`, recreating the table, its indexes and grant; `make smoke` then passed (78 checks). `make e2e` passed 137 of 141 on that volume; the 4 failures come from its accumulated data, not the migration, and all 141 passed on a fresh volume the same day. The 4: two graph tests expect the chat stub's candidates to be new, but the volume already holds those edges; a keyboard test clicks the entity source filter while the page with 4,139 entities is still rendering its loading copy; and an agent test's `/confidential/i` check matches a reader-visible concept named "Confidential data" from an internal source, not a leak.)
- [x] 7.3 Manual check: start a run, restart the ingestion container mid-run, confirm the run shows `interrupted` on `/ingestion`. (Done locally on 2026-12-28: `POST /run/git` for a 432-document repository; with the run `running`, `docker compose restart ingestion`; once `/healthz` answered, `GET /runs/recent` and the `/ingestion` page showed the run `interrupted` with "no terminal status was recorded before the ingestion service stopped; the run may have finished", and the git connector card read "last run: interrupted". Runs started with the `ingest-git` CLI are not recorded, a design non-goal.)
- [x] 7.4 `openspec validate add-durable-ingestion-runs --strict` passes offline; `make ci-static` was not run (CI runs it).

## 8. Ship

- [x] 8.1 Commit and push; open the PR (after #46 is merged or with #46 as its base). (Done: #72 merged into `development` on 2026-12-14, after #46.)
- [x] 8.2 After #46 is archived, `openspec archive add-durable-ingestion-runs` and delete its `ROADMAP.md` item in the same PR. (Done: `add-connector-framework` (#46) was archived on 2026-12-13; this change was archived on 2026-12-28.)

## Disposition at archive (2026-12-28)

| Task | Disposition |
|---|---|
| 7.2 Existing-volume `db-apply`, smoke and e2e | Done locally on 2026-12-28; 4 data-dependent e2e failures on the old volume, all green on a fresh one |
| 7.3 Restart mid-run shows `interrupted` | Done locally on 2026-12-28 |
| 8.2 Archive | Done |
