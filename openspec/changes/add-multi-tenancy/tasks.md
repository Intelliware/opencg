## 1. Tenant list and per-request tenant

- [ ] 1.1 `packages/shared-py/src/opencg_shared/config.py`: add `TenancyCfg.tenants` (default `[tenant]`), `OPENCG__TENANCY__TENANTS` parsing, name validation and the "deployment tenant listed" check; tests in `packages/shared-py/tests/`
- [ ] 1.2 `security.make_guard` (shared by pipeline and ingestion): after `authenticate`, refuse an unlisted identity tenant with `403 tenant_unknown`, an `authenticate` access audit deny row built from the identity, and the auth-failure counter; before OPA, refuse `vocab.write` outside the deployment tenant with `403 vocab_deployment_only` and a deny row (design D2, D5)
- [ ] 1.3 `security.tenant_of(request, body_identity=None)` in `services/pipeline/src/opencg_pipeline/security.py` (used by ingestion too); in `none` mode `/retrieve`'s body tenant is checked against the list (`403 tenant_unknown`)
- [ ] 1.4 AST test in `services/pipeline/tests/test_tenant_source.py` failing on any configured-tenant read inside a route handler (except `/readyz`) or anywhere in `graph/entitlement.py` (design D1)
- [ ] 1.5 `opencg.yaml`, `.env.example`: document `OPENCG__TENANCY__TENANTS`

## 2. Catalogue and Qdrant

- [ ] 2.1 `admin_routes.py`: entity list, detail, chunks, tombstone and `/search/vector` use `tenant_of`; another tenant's ID answers today's `404 entity not found` with no audit row; `/search/vector` answers a `tenant` filter with `422 invalid_arguments`, resolves candidate tenants from `entity_states` (not the Qdrant payload), and counts any wrong-tenant hits in `opencg_wrong_tenant_hits_total` (tests included)
- [ ] 2.2 `storage/vector.py`: required `tenant` on `search` and `search_all`, the `must` tenant condition, rejection of a caller `tenant` filter, the `tenant` keyword payload index in `ensure_collection` and at pipeline start-up
- [ ] 2.3 `storage/catalog.py`: `entity_states` (tenant, tombstoned_at per ID) replaces `live_entity_ids`; `CatalogHit` and the lexical query carry `e.tenant`. `stages/hybrid_retrieval.py`: tenant to the dense leg; `Candidate.tenant` from the row; `drop_tombstoned` splits `wrong_tenant` from tombstoned drops (span attribute, `opencg_wrong_tenant_hits_total` in `metrics.py`, error log when non-zero)
- [ ] 2.4 Unit tests: fake pool binds the caller's tenant on each catalogue statement; Qdrant fake asserts the filter and the rejection

## 3. Graph

- [ ] 3.1 `graph/routes.py`, `graph/entitlement.py`: caller's tenant on every read, write and graph audit row; `graph/extract.py` `extract_for_chunk` takes `tenant` with no default
- [ ] 3.2 `storage/graph.py`: tenant predicate on every vertex and edge in the traverse Cypher; `load_entitlement_inputs` adds `cs.tenant` and `e.tenant` predicates on its source join, `ev.tenant` and `e.tenant` on its evidence query, and selects `e.tenant` on both; `merge_concepts` evidence re-point and edge delete gain tenant predicates; tenant passed to evidence and graph-state writes
- [ ] 3.3 Unit tests for each graph route with a second-tenant caller

## 4. Database backstop

- [ ] 4.1 `infra/postgres/init/170_tenant_keys.sql`: `(tenant, id)` unique keys, `tenant` on `relationship_evidence` and `entity_graph_state` with backfill, composite foreign keys added `NOT VALID` then validated; idempotent
- [ ] 4.2 `storage/schema.py`: `/readyz` names `170_tenant_keys.sql` until it has run; `/readyz` adds `tenant_count`
- [ ] 4.3 `services/ingestion/src/opencg_ingestion/text_graph_writer.py`, `graph_writer.py`, `graph_sources.py` (`insert_evidence`, `record_graph_state`, `clear_contribution`): write the new `tenant` columns and add tenant predicates; `storage/catalog.py` `delete_graph_contributions` takes and filters by tenant
- [ ] 4.4 Integration test: cross-tenant `concept_source`, evidence and edge inserts raise foreign-key errors; the script runs twice cleanly

## 5. Policy backstop

- [ ] 5.1 `policy.entitle_entities` forwards `tenant`; `stages/entitle.py`, `admin_routes._entitled_hits` (`/search/vector`, via `entity_states`) and `graph/entitlement.py` fill it from the database row's tenant (never the caller's or the Qdrant payload)
- [ ] 5.2 `infra/opa/policies/entitlement.rego`: `tenant_mismatch` before `no_role` and `unknown_classification`; cases in `entitlement_test.rego` (matching, mismatched, missing, missing with unknown classification)
- [ ] 5.3 `make opa-revision && make opa-test`

## 6. Ingestion

- [ ] 6.1 `pipeline_runner.py`: required `tenant` on `run` and `ingest_documents`; no configured-tenant reads inside
- [ ] 6.2 `reextract.py`, `cli.py`: `--tenant` on `git` and `re-extract`, refused unless listed
- [ ] 6.3 `server.py`, `runs.py`: `POST /run/git` uses the caller's tenant; `RunStore` keeps a per-tenant `deque(maxlen=100)` so tenants cannot evict each other's history (`IngestionRun` and its TS mirror unchanged)
- [ ] 6.4 Ingestion unit tests for both tenants and the unlisted `--tenant`

## 7. Two-tenant isolation suite

- [ ] 7.1 `services/pipeline/tests/test_tenant_isolation.py`: in-memory stores with `default` and `acme` holding the same source URIs and concept names; for every `ROUTE_ACTIONS` route, an `acme` caller gets missing responses for `default` IDs, sees and counts only `acme` rows, never gets another tenant's concept-source text projected onto a concept, changes nothing in `default`, and writes `acme` audit rows; repeated in `none` mode with a body identity, including an unlisted body tenant
- [ ] 7.2 Test that fails when a `ROUTE_ACTIONS` route has no isolation case

## 8. Dev realm, admin UI and live checks

- [ ] 8.1 `infra/keycloak/realm-opencg.json`, `realm-opencg-dev-users.json`: `tenant` user attribute and access-token protocol mapper; `service-account-opencg-smoke`, `service-account-opencg-smoke-reader`, `service-account-opencg-smoke-legal`, `alice`, `bob` and `carol` in `default`; `dave` (`admin`) and a smoke service account in `acme`
- [ ] 8.2 `infra/compose/docker-compose.oidc.yml`: `OPENCG__AUTH__OIDC__TENANT_CLAIM=tenant`, `OPENCG__TENANCY__TENANTS=default,acme`
- [ ] 8.3 `services/admin-ui/src/lib/auth/claims.ts`: map the tenant claim; sidebar and vectors page show the caller's tenant; stories updated (admin-ui spec delta)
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
