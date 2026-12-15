## 0. Roadmap and approval

- [x] 0.1 Set the `add-audit-search` item in `ROADMAP.md` to `proposed` with Owner `emphilip`. Change its Capabilities to `entitlement-audit, retrieval-pipeline` and add to its Scope that the change is API-only, because PRs #19 and #36 are rebuilding the query pages (design D9). Add to `add-audit-partitions`' Scope that dropping a partition must keep rows under legal hold (design D6). Add the Next item `filter-audit-reads-by-entitlement` (design D5). Verify with `make check-roadmap` and `openspec validate add-audit-search --strict`
- [x] 0.2 Record approval: set the item to `in-progress` and add the approval line at the top of `proposal.md`. Verify with `make check-roadmap`

## 1. Policy

- [x] 1.1 `infra/opa/data/opencg.json`: add `"audit.search": ["admin"]` and `"audit.legal_hold": ["admin"]` (design D2)
- [x] 1.2 `infra/opa/policies/admin_test.rego`: `audit.legal_hold` joins `write_actions`; `audit.search` goes in a new `admin_read_actions` list, because `read_actions` asserts that readers are allowed. Include the new list in `test_admin_gets_everything`, `test_every_configured_action_is_tested` and a new test that `reader` is denied it with `insufficient_role`; test that a principal with only `legal` is denied both actions
- [x] 1.3 `make opa-revision && make opa-test`. Verify the recorded revisions change and every policy test passes

## 2. Storage

- [x] 2.1 `infra/postgres/init/115_audit_search.sql`: a re-runnable `CREATE INDEX IF NOT EXISTS audit_log_candidate_ids_ix ON opencg.audit_log USING gin (candidate_ids)` with the `make db-apply` note in its header (design D7). Verify on a throwaway Postgres 16 container (not the shared stack) that it applies twice without error, that the partition gets the index, that `EXPLAIN` of `candidate_ids @> ARRAY[$1::uuid]` can use it, and how long a batch of single-row audit inserts takes with and without the index (design D7, Risks). Done 2026-12-10 on `apache/age:release_PG16_1.6.0`: both applies succeed, `audit_log_default_candidate_ids_idx` is created, the plan is a bitmap index scan, and 2,000 inserts of 60 candidates took 0.43 ms each without the index and 0.54 ms with it
- [x] 2.2 `storage/audit.py`: `encode_cursor` and `decode_cursor` (design D4's encoding; a malformed cursor raises `ValueError`) and `AuditStore.search(tenant, *, correlation_id, principal, tool, entity_id, since, until, before, limit)` returning `(rows, next_cursor)`: parameterised SQL only, `(created_at, id) DESC`, `limit + 1` rows fetched, `list_recent`'s columns plus `legal_hold` (design D3, D4). Tests with the fake `_Pool`/`_Conn` pattern: every filter's SQL and arguments, the tenant clause always present, `@>` for the entity, the cursor condition, `next_cursor` set only when an extra row exists, and a cursor round trip with microseconds. Run the same SQL through asyncpg against the throwaway Postgres to check parameter types, the keyset with tied `created_at` and the `@>` filter (done: every filter, a four-page walk across a tie, and tenant isolation)
- [x] 2.3 `storage/audit.py`: `AuditStore.place_legal_hold(audit_id, *, tenant, on_conn)` in one transaction: `SELECT legal_hold, created_at … FOR UPDATE`, `UPDATE … SET legal_hold = TRUE WHERE id = $1 AND created_at = $2 AND tenant = $3` only when unheld, then `on_conn(conn)`; returns `None` for a missing row, else `{id, legal_hold: True, changed}` (design D6). Tests: unheld row (update then `on_conn`), held row (no update, `on_conn` still called), missing row (no update, no `on_conn`), every statement inside the transaction, and an `on_conn` failure rolling back. Run it against the throwaway Postgres with the real trigger (done: hold, repeat hold, foreign tenant, rollback on a failed access insert, and the trigger refusing to clear)
- [x] 2.4 Run `make test-pipeline`

## 3. Routes and authorization

- [x] 3.1 `security.py`: add `("GET", "/audit/search"): "audit.search"` and `("POST", "/audit/{audit_id}/legal-hold"): "audit.legal_hold"` to `ROUTE_ACTIONS`, and `audit.legal_hold` to `STATE_CHANGING`
- [x] 3.2 New `audit_routes.py` router: `GET /audit/search` (parameter validation answering `422` as in design D3) and `POST /audit/{audit_id}/legal-hold` (calling `place_legal_hold` with `security.insert_pending_access_row`; `404` for a missing row). Register it in `app.py` before `GET /audit/{audit_id}` is declared (design D8)
- [x] 3.3 Tests in `services/pipeline/tests/test_audit_routes.py`, through the production guard with the shared fakes:
  - search filters and the hold both reach the store with the caller's tenant (an `acme` caller, not the configured tenant);
  - each `422` case runs no store query, including a cursor or hold `audit_id` outside 1 to 2⁶³−1;
  - a reader gets `403` on both routes, each with an `access_audit_log` deny row;
  - policy unavailable answers `503` with no rows;
  - an allowed search writes no access row;
  - a hold writes its allow row through `on_conn` (inside the store's transaction), reports `changed`, and a `404` writes no allow row;
  - `GET /audit/search` resolves to the search route in the production app, not `/audit/{audit_id}`
- [x] 3.4 `make test-pipeline` passes, including `test_every_route_has_an_action` and `test_action_table_has_no_stale_entries`

## 4. Smoke checks

- [x] 4.1 `tests/smoke/run.sh`, after "Verify retrieval audit row": search by the current run's correlation ID as `opencg-smoke` and check the row, its query and `legal_hold = false`; place a legal hold on it and check `changed`, the column in Postgres and the `access_audit_log` allow row; place it again and check `changed = false`; check that `UPDATE … SET legal_hold = FALSE` fails. In `oidc` mode, check that `opencg-smoke-reader` gets `403` on both routes
- [x] 4.2 `bash -n tests/smoke/run.sh` and `shellcheck` if installed (`bash -n` passes; `shellcheck` is not installed here; the embedded Python checks were run against sample payloads)

## 5. Documentation

- [x] 5.1 `docs/API.md`: both routes, their parameters, the response fields and the `422`, `403`, `404` and `503` answers
- [x] 5.2 `docs/OPERATIONS.md`: "Audit log" gains searching (with `curl` examples), what search returns (the same data as `audit.read`, no document content), placing a legal hold and why a hold can't be cleared; the action list under "Authentication and access control" gains `audit.search` and `audit.legal_hold`; the access audit list gains `audit.legal_hold`; `make db-apply SQL=115_audit_search.sql` for existing volumes
- [x] 5.3 `docs/ARCHITECTURE.md`: the init-script list matches the files in `infra/postgres/init/` (it misses `015_keycloak_db.sh` and `080_retrieval_fts` today) and gains `115_audit_search`; the `audit_log` section names the new index
- [x] 5.4 `CHANGELOG.md` under Unreleased, Added: audit search and legal hold (`add-audit-search`)
- [x] 5.5 `make check-docs`

## 6. Checks

- [x] 6.1 Offline: `make lint typecheck test-pipeline test-shared opa-test check-agent-guides check-docs check-dashboards check-roadmap check-bench-workflows`, `make secrets-scan` and `openspec validate add-audit-search --strict` (all pass, 2026-12-11)
- [ ] 6.2 Live stack (owner): on an existing volume, `make db-apply SQL=115_audit_search.sql`; rebuild the pipeline with `docker compose -f infra/compose/docker-compose.yml --env-file .env --profile dev build pipeline` and recreate it with `make up-d`; restart OPA with `docker compose -f infra/compose/docker-compose.yml --env-file .env --profile dev restart opa` so it loads the new actions
- [x] 6.3 Live stack (owner): `make smoke` in `oidc` mode and with `OPENCG_TEST_AUTH_MODE=none make smoke`; both pass, including the checks from task 4.1 (Done: covered by the combined `development` stack, which includes this change. `make smoke` and `make e2e` passed in `oidc` and `none` modes (`add-mcp-connect-page` task 4.3, 2026-12-13), and smoke, e2e and smoke again passed after `make down-v` (`fix-legal-fixture-prune` task 3.3, 2026-12-12).)
- [x] 6.4 Live stack (owner): `make e2e` passes unchanged (Done: covered by the combined `development` stack, which includes this change. `make smoke` and `make e2e` passed in `oidc` and `none` modes (`add-mcp-connect-page` task 4.3, 2026-12-13), and smoke, e2e and smoke again passed after `make down-v` (`fix-legal-fixture-prune` task 3.3, 2026-12-12).)

## 7. Archive

- [x] 7.1 After merge: `openspec archive add-audit-search`, which merges the `entitlement-audit` and `retrieval-pipeline` deltas into `openspec/specs/`, and delete the item from `ROADMAP.md` in the same pull request; `make check-roadmap` (Done: archived on 2026-12-13.)

## Disposition at archive (2026-12-13)

| Task | Disposition |
|---|---|
| 6.2 `make db-apply SQL=115_audit_search.sql` on an existing volume | Carried to roadmap `run-live-stack-checks` |
| 6.3 Smoke in both auth modes | Covered by the combined `development` stack runs (smoke and e2e, both auth modes) |
| 6.4 e2e | Covered by the combined `development` stack runs (smoke and e2e, both auth modes) |
| 7.1 Archive | Done |
