## 1. Tenant list and per-request tenant

- [x] 1.1 `packages/shared-py/src/opencg_shared/config.py`: add `TenancyCfg.tenants` (default `[tenant]`), `OPENCG__TENANCY__TENANTS` parsing handling both single-value (no comma, since `_apply_env_overrides` only splits on `,`) and comma-separated values, name validation and the "deployment tenant listed" check; tests in `packages/shared-py/tests/`
- [x] 1.2 `security.make_guard` (shared by pipeline and ingestion): after `authenticate`, refuse an unlisted identity tenant with `403 tenant_unknown`, an `authenticate` access audit deny row built from the identity, and the auth-failure counter; before OPA, refuse `vocab.write` outside the deployment tenant with `403 vocab_deployment_only` and a deny row (design D2, D5)
- [x] 1.3 `security.tenant_of(request, body_identity=None)` in `services/pipeline/src/opencg_pipeline/security.py` (used by ingestion too); in `none` mode `/retrieve`'s body tenant is checked against the list (`403 tenant_unknown`)
- [ ] 1.4 (test and walker are in; its `PENDING` list, in `test_tenant_source.py`, now holds only ingestion's `connectors`, which phase 6 converts; the walker also covers `graph/lookup_routes.py`, `ontology_routes.py` and `ossie_routes.py`) AST test in `services/pipeline/tests/test_tenant_source.py` failing on any configured-tenant read inside a route handler (except `/readyz`) or anywhere in `graph/entitlement.py` (design D1)
- [x] 1.5 `opencg.yaml`, `.env.example`: document `OPENCG__TENANCY__TENANTS`

## 2. Catalogue and Qdrant

- [x] 2.1 `admin_routes.py`: entity list, detail, chunks, tombstone and `/search/vector` use `tenant_of`; another tenant's ID answers today's `404 entity not found` with no audit row; `/search/vector` answers a `tenant` filter with `422 invalid_arguments`, resolves candidate tenants from `entity_states` (not the Qdrant payload), and counts any wrong-tenant hits in `opencg_wrong_tenant_hits_total` (tests included)
- [x] 2.2 `storage/vector.py`: required `tenant` on `search` and `search_all`, the `must` tenant condition, rejection of a caller `tenant` filter, the `tenant` keyword payload index in `ensure_collection` and at pipeline start-up
- [x] 2.3 `storage/catalog.py`: `entity_states` (tenant, tombstoned_at, classification per ID) replaces `live_entity_classifications` (`live_entity_ids` stays for ingestion's parent check in `sync.py`); `CatalogHit` and the lexical query carry `e.tenant`. `stages/hybrid_retrieval.py`: tenant to the dense leg; `Candidate.tenant` from the row; `drop_tombstoned` splits `wrong_tenant` from tombstoned drops (span attribute, `opencg_wrong_tenant_hits_total` in `metrics.py`, error log when non-zero)
- [x] 2.4 Unit tests: fake pool binds the caller's tenant on each catalogue statement; Qdrant fake asserts the filter and the rejection

## 3. Graph

- [x] 3.1 `graph/routes.py`, `graph/entitlement.py`: caller's tenant on every read, write and graph audit row; `graph/extract.py` `extract_for_chunk` takes `tenant` with no default
- [x] 3.2 `storage/graph.py`: tenant predicate on every vertex and edge in the traverse Cypher; `load_entitlement_inputs` adds `cs.tenant` and `e.tenant` predicates on its source join, `ev.tenant` and `e.tenant` on its evidence query, and selects `e.tenant` on both; `merge_concepts` (`UPDATE opencg.relationship_edge`, evidence re-point, edge delete, and `_move_concept_sources` select/delete on `concept_source`) gains tenant predicates; tenant passed to evidence and graph-state writes (the evidence query filters through the joined edge's `ed.tenant` until phase 4 adds `ev.tenant`; evidence and graph-state writes are ingestion's, phase 4)
- [x] 3.3 Unit tests for each graph route with a second-tenant caller

## 4. Database backstop

- [x] 4.1 (written and parsed with `pglast`; not applied to a database, see 4.5) `infra/postgres/init/170_tenant_keys.sql`: `(tenant, id)` unique keys, `tenant` on `relationship_evidence` and `entity_graph_state` with backfill, composite foreign keys (including `concept (tenant, source_entity_id) REFERENCES opencg.entity (tenant, entity_id) ON DELETE SET NULL`) added `NOT VALID` then validated; idempotent
- [x] 4.2 `storage/schema.py`: `/readyz` names `170_tenant_keys.sql` until it has run; `/readyz` adds `tenant_count`
- [x] 4.3 `services/ingestion/src/opencg_ingestion/text_graph_writer.py`, `graph_writer.py`, `graph_sources.py` (`insert_evidence`, `record_graph_state`, `clear_contribution`): write the new `tenant` columns and add tenant predicates; `storage/catalog.py` `delete_graph_contributions` takes and filters by tenant
- [ ] 4.4 Integration test: cross-tenant `concept_source`, evidence and edge inserts raise foreign-key errors; the script runs twice cleanly (written in `services/pipeline/tests/test_tenant_keys_postgres.py`, skipped without a database; owner runs `OPENCG_TEST_POSTGRES_URL=postgresql://<user>@<host>/<scratch-db> uv run --package opencg-pipeline pytest services/pipeline/tests/test_tenant_keys_postgres.py`)
- [ ] 4.5 Owner steps on a live volume: `make db-apply SQL=170_tenant_keys.sql`, run it a second time (must print no error), then confirm the backfill: `docker compose -f infra/compose/docker-compose.yml exec postgres psql -U opencg -d opencg -c "SELECT (SELECT count(*) FROM opencg.relationship_evidence WHERE tenant IS NULL) AS evidence_null, (SELECT count(*) FROM opencg.entity_graph_state WHERE tenant IS NULL) AS state_null, (SELECT count(*) FROM pg_constraint WHERE connamespace = 'opencg'::regnamespace AND contype = 'f' AND NOT convalidated) AS unvalidated"` (all three must be 0) and `curl -s localhost:8000/readyz` (no `170_tenant_keys.sql` in the response, and `tenant_count` present)

## 5. Policy backstop

- [x] 5.1 `policy.entitle_entities` forwards `tenant`; `stages/entitle.py`, `admin_routes._entitled_hits` (`/search/vector`, via `entity_states`; it makes no per-row OPA call, so its backstop is `keep_visible_live` dropping any row whose catalogue tenant is not the caller's) and `graph/entitlement.py` fill it from the database row's tenant (never the caller's or the Qdrant payload)
- [x] 5.2 `infra/opa/policies/entitlement.rego`: `tenant_mismatch` before `no_role` and `unknown_classification`; cases in `entitlement_test.rego` (matching, mismatched, missing, missing with unknown classification)
- [x] 5.3 `make opa-revision && make opa-test`

## 6. Ingestion

- [x] 6.1 `pipeline_runner.py`: required `tenant` on `run` and `ingest_documents`; no configured-tenant reads inside
- [x] 6.2 `reextract.py`, `cli.py`: `--tenant` on `git` and `re-extract`, refused unless listed
- [x] 6.3 `server.py`, `runs.py`: `POST /run/git` uses the caller's tenant; `RunStore` keeps a per-tenant `deque(maxlen=100)` so tenants cannot evict each other's history (`IngestionRun` and its TS mirror unchanged)
- [x] 6.4 Ingestion unit tests for both tenants and the unlisted `--tenant`

## 7. Two-tenant isolation suite

- [ ] 7.1 `services/pipeline/tests/test_tenant_isolation.py`: in-memory stores with `default` and `acme` holding the same source URIs and concept names; for every `ROUTE_ACTIONS` route, an `acme` caller gets missing responses for `default` IDs, sees and counts only `acme` rows, never gets another tenant's concept-source text projected onto a concept, changes nothing in `default`, and writes `acme` audit rows; repeated in `none` mode with a body identity, including an unlisted body tenant (PARTIAL: `test_tenant_isolation.py` runs every route as an `acme` caller against recording store proxies, but 31 of 46 cases do not yet reach a store and are listed in `UNREACHED`; the fakes are not tenant-aware in-memory stores with shared source URIs and concept names yet, and the `none`-mode body-identity repeat is not written)
- [x] 7.2 Test that fails when a `ROUTE_ACTIONS` route has no isolation case

## 8. Dev realm, admin UI and live checks

- [ ] 8.1 `infra/keycloak/realm-opencg.json`, `realm-opencg-dev-users.json`, `infra/keycloak/entrypoint.sh`, `infra/compose/docker-compose.yml`, `.env.example` (and `.env.keycloak.example` / `KEYCLOAK_ONLY_ENV` on rebase onto `split-keycloak-env`), `tests/smoke/lib.sh`: `tenant` user attribute and access-token protocol mapper; `service-account-opencg-smoke`, `service-account-opencg-smoke-reader`, `service-account-opencg-smoke-legal`, `alice`, `bob` and `carol` in `default`; `dave` (`admin`, `reader`) and an `acme` smoke service account in `acme`, with their secret/password env vars wired through `entrypoint.sh` (`require` in `dev|test`, random-UUID fallback in `staging|production`), compose `keycloak` service env, `.env.example`, and `tests/smoke/lib.sh`
- [ ] 8.2 `infra/compose/docker-compose.oidc.yml`: `OPENCG__AUTH__OIDC__TENANT_CLAIM=tenant`, `OPENCG__TENANCY__TENANTS=default,acme`
- [ ] 8.3 Admin UI tenant display (`services/admin-ui/src/lib/auth/config.ts`, `lib/auth/session.ts`, `lib/auth/claims.ts`, `app/layout.tsx`, `components/Sidebar.tsx`, `components/UserBadge.tsx`, `app/vectors/page.tsx`): read `OPENCG__AUTH__OIDC__TENANT_CLAIM`, map and store the tenant in the session, show the signed-in caller's tenant in the sidebar and on the vectors page (falling back to `/readyz` deployment tenant in `none` mode), and update stories/tests
- [ ] 8.4 `tests/smoke/run.sh`, `tests/smoke/lib.sh`: `acme` fixture ingest and the cross-tenant assertions, including `tenant_unknown` and a zero delta of `opencg_wrong_tenant_hits_total` on `/metrics`
- [ ] 8.5 `services/admin-ui/e2e/`: `dave` storage state and a spec for the entities, vectors and graph pages

## 9. Docs

- [ ] 9.1 `docs/OPERATIONS.md`: tenant list, upgrade note, `make db-apply SQL=170_tenant_keys.sql`, ingesting for a tenant, the untagged-point count query
- [ ] 9.2 `docs/API.md` (`tenant_unknown`, `vocab_deployment_only`, `invalid_arguments` on `/search/vector`), `docs/OPERATIONS.md` (`opencg_wrong_tenant_hits_total`), `docs/ARCHITECTURE.md` (the tenant boundary), `SECURITY.md`, README feature status, `CHANGELOG.md`
- [ ] 9.3 `make check-docs`

## 10. Verify and archive

- [ ] 10.1 `make ci-static`, all unit suites, `make opa-test`
- [ ] 10.2 `make smoke` and `make e2e` against the live stack in the oidc overlay
- [ ] 10.3 `openspec archive add-multi-tenancy`; delete the roadmap item in the same pull request
