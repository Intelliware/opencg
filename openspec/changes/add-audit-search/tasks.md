## 0. Roadmap and approval

- [x] 0.1 Set the `add-audit-search` item in `ROADMAP.md` to `proposed` with Owner `emphilip`. Change its Capabilities to `entitlement-audit, retrieval-pipeline` and add to its Scope that the change is API-only, because PRs #19 and #36 are rebuilding the query pages (design D9). Add to `add-audit-partitions`' Scope that dropping a partition must keep rows under legal hold (design D6). Verify with `make check-roadmap` and `openspec validate add-audit-search --strict`
- [ ] 0.2 Record approval: set the item to `in-progress` and add the approval line at the top of `proposal.md`. Verify with `make check-roadmap`

## 1. Policy

- [ ] 1.1 `infra/opa/data/opencg.json`: add `"audit.search": ["admin"]` and `"audit.legal_hold": ["admin"]` (design D2)
- [ ] 1.2 `infra/opa/policies/admin_test.rego`: `audit.legal_hold` joins `write_actions`; `audit.search` goes in a new `admin_read_actions` list, because `read_actions` asserts that readers are allowed. Include the new list in `test_admin_gets_everything`, `test_every_configured_action_is_tested` and a new test that `reader` is denied it with `insufficient_role`; test that a principal with only `legal` is denied both actions
- [ ] 1.3 `make opa-revision && make opa-test`. Verify the recorded revisions change and every policy test passes

## 2. Storage

- [ ] 2.1 `infra/postgres/init/115_audit_search.sql`: a re-runnable `CREATE INDEX IF NOT EXISTS audit_log_candidate_ids_ix ON opencg.audit_log USING gin (candidate_ids)` with the `make db-apply` note in its header (design D7). Verify on a throwaway Postgres 16 container (not the shared stack) that it applies twice without error, that the partition gets the index, that `EXPLAIN` of `candidate_ids @> ARRAY[$1::uuid]` can use it, and how long a batch of single-row audit inserts takes with and without the index (design D7, Risks)
- [ ] 2.2 `storage/audit.py`: `encode_cursor` and `decode_cursor` (design D4's encoding; a malformed cursor raises `ValueError`) and `AuditStore.search(tenant, *, correlation_id, principal, tool, entity_id, since, until, before, limit)` returning `(rows, next_cursor)`: parameterised SQL only, `(created_at, id) DESC`, `limit + 1` rows fetched, the summary columns plus `legal_hold` and `cardinality(candidate_ids) AS candidate_count`, without `candidate_ids` (design D3, D4, D5). Tests with the fake `_Pool`/`_Conn` pattern: every filter's SQL and arguments, the tenant clause always present, `@>` for the entity, the cursor condition, `next_cursor` set only when an extra row exists, and a cursor round trip with microseconds. Run the same SQL through asyncpg against the throwaway Postgres to check parameter types, the keyset with tied `created_at` and the `@>` filter
- [ ] 2.3 `storage/audit.py`: `AuditStore.place_legal_hold(audit_id, *, tenant, on_conn)` in one transaction: `SELECT … FOR UPDATE`, `UPDATE … SET legal_hold = TRUE` only when unheld, then `on_conn(conn)`; returns `None` for a missing row, else `{id, legal_hold: True, changed}` (design D6). Tests: unheld row (update then `on_conn`), held row (no update, `on_conn` still called), missing row (no update, no `on_conn`), every statement inside the transaction, and an `on_conn` failure propagating out of the transaction
- [ ] 2.4 `storage/catalog.py`: `CatalogStore.entitlement_inputs(tenant, entity_ids)` returning `{entity_id, classification, source, source_uri}` for existing rows, tombstoned included; no query for an empty list (design D8). Tests with the fake pool
- [ ] 2.5 Run `make test-pipeline`

## 3. Routes and authorization

- [ ] 3.1 `security.py`: add `("GET", "/audit/search"): "audit.search"` and `("POST", "/audit/{audit_id}/legal-hold"): "audit.legal_hold"` to `ROUTE_ACTIONS`, and `audit.legal_hold` to `STATE_CHANGING`
- [ ] 3.2 New `audit_routes.py` router: `GET /audit/search` (parameter validation answering `422` as in design D3; the entity gate and query withholding through `CatalogStore.entitlement_inputs` and `admin_routes._allowed_ids` with `tool = "audit.search"`; `503 policy_unavailable` on policy failure) and `POST /audit/{audit_id}/legal-hold` (calling `place_legal_hold` with `security.insert_pending_access_row`; `404` for a missing row). Register it in `app.py` before `GET /audit/{audit_id}` is declared
- [ ] 3.3 Tests in `services/pipeline/tests/test_audit_routes.py`, through the production guard with the shared fakes:
  - filters reach the store with the caller's tenant (not the configured tenant);
  - each `422` case runs no store query;
  - a reader gets `403` on both routes, each with an `access_audit_log` deny row;
  - query withholding: a row whose final context holds a denied entity, a row whose final entity is missing from the catalogue, a row with an empty final context, and a readable row; one entitlement call per page, and none when no row returned anything;
  - ID filtering: `final_entity_ids` keeps only allowed entities, `final_count` counts them all, and no item has `candidate_ids`;
  - the entity gate: a hidden entity and a missing entity both return an empty page without calling the audit store;
  - entitlement unavailable answers `503` with no rows;
  - an allowed search writes no access row;
  - a hold writes its allow row through `on_conn` (inside the store's transaction), reports `changed`, and a `404` writes no allow row;
  - `GET /audit/search` resolves to the search route in the production app, not `/audit/{audit_id}`
- [ ] 3.4 `make test-pipeline` passes, including `test_every_route_has_an_action` and `test_action_table_has_no_stale_entries`

## 4. Smoke checks

- [ ] 4.1 `tests/smoke/run.sh`, after "Verify retrieval audit row": search by the current run's correlation ID as `opencg-smoke` and check the row and its query; place a legal hold on it and check `changed`, the column in Postgres and the `access_audit_log` allow row; place it again and check `changed = false`; check that `UPDATE … SET legal_hold = FALSE` fails. In `oidc` mode, check that `opencg-smoke-reader` gets `403` on both routes
- [ ] 4.2 `tests/smoke/run.sh`, in the `oidc` legal block after the `smoke-$RUN_ID-legal-allow` retrieval: as `opencg-smoke` (no `legal` role), search by that correlation ID and check `query_withheld = true` and that no ID from `$LEGAL_IDS` is in `final_entity_ids`; then take an entity ID from the legal fragments in `$ALLOWED` (so a matching audit row is known to exist; `$LEGAL_IDS` also holds parent documents that never appear as candidates), search by it and check an empty page. As `opencg-smoke-legal` (roles `reader` and `legal`, no `admin`), check that search answers `403`
- [ ] 4.3 `bash -n tests/smoke/run.sh` and `shellcheck` if installed

## 5. Documentation

- [ ] 5.1 `docs/API.md`: both routes, their parameters, the response fields, withholding and the `422`, `403`, `404` and `503` answers
- [ ] 5.2 `docs/OPERATIONS.md`: "Audit log" gains searching (with `curl` examples), placing a legal hold, why a hold can't be cleared, what search withholds and the `GET /audit/{id}` limit; the action list under "Authentication and access control" gains `audit.search` and `audit.legal_hold`; the access audit list gains `audit.legal_hold`; `make db-apply SQL=115_audit_search.sql` for existing volumes
- [ ] 5.3 `docs/ARCHITECTURE.md`: the init-script list gains `115_audit_search` and the `audit_log` section names the new index
- [ ] 5.4 `CHANGELOG.md` under Unreleased, Added: audit search and legal hold (`add-audit-search`)
- [ ] 5.5 `make check-docs`

## 6. Checks

- [ ] 6.1 Offline: `make lint typecheck test-pipeline test-shared opa-test check-agent-guides check-docs check-dashboards check-roadmap check-bench-workflows`, `make secrets-scan` and `openspec validate add-audit-search --strict`
- [ ] 6.2 Live stack (owner): on an existing volume, `make db-apply SQL=115_audit_search.sql`; rebuild the pipeline with `docker compose -f infra/compose/docker-compose.yml --env-file .env --profile dev build pipeline` and recreate it with `make up-d`; restart OPA with `docker compose -f infra/compose/docker-compose.yml --env-file .env --profile dev restart opa` so it loads the new actions
- [ ] 6.3 Live stack (owner): `make smoke` in `oidc` mode and with `OPENCG_TEST_AUTH_MODE=none make smoke`; both pass, including the checks from tasks 4.1 and 4.2
- [ ] 6.4 Live stack (owner): `make e2e` passes unchanged

## 7. Archive

- [ ] 7.1 After merge: `openspec archive add-audit-search`, which merges the `entitlement-audit` delta into `openspec/specs/`, and delete the item from `ROADMAP.md` in the same pull request; `make check-roadmap`
