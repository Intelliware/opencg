## 1. Tenant list and per-request tenant

- [ ] 1.1 `packages/shared-py/src/opencg_shared/config.py`: add `TenancyCfg.tenants` (default `[tenant]`), `OPENCG__TENANCY__TENANTS` parsing, name validation and the "deployment tenant listed" check; tests in `packages/shared-py/tests/`
- [ ] 1.2 `packages/shared-py/src/opencg_shared/auth.py`: `AuthError("tenant_unknown")` when the mapped tenant is unlisted; `403` mapping and the `authenticate` access audit deny row in the pipeline and ingestion middleware
- [ ] 1.3 `security.tenant_of(request)` in `services/pipeline/src/opencg_pipeline/security.py` and the ingestion equivalent
- [ ] 1.4 AST test in `services/pipeline/tests/test_tenant_source.py` failing on any configured-tenant read in route modules (design D1)
- [ ] 1.5 `opencg.yaml`, `.env.example`: document `OPENCG__TENANCY__TENANTS`

## 2. Catalogue and Qdrant

- [ ] 2.1 `admin_routes.py`: entity list, detail, chunks, tombstone and `/search/vector` use `tenant_of`; another tenant's ID answers `404`
- [ ] 2.2 `storage/vector.py`: required `tenant` on `search` and `search_all`, the `must` tenant condition, rejection of a caller `tenant` filter, the `tenant` keyword payload index in `ensure_collection` and at pipeline start-up
- [ ] 2.3 `stages/hybrid_retrieval.py`: pass the tenant to the dense leg; split `wrong_tenant` from tombstoned drops in telemetry, with an error log when non-zero
- [ ] 2.4 Unit tests: fake pool binds the caller's tenant on each catalogue statement; Qdrant fake asserts the filter and the rejection

## 3. Graph

- [ ] 3.1 `graph/routes.py`, `graph/entitlement.py`, `graph/extract.py`: caller's tenant on every read, write and graph audit row
- [ ] 3.2 `storage/graph.py`: tenant predicate on every vertex and edge in the traverse Cypher; tenant passed to evidence and graph-state writes
- [ ] 3.3 Vocabulary write routes return `403 vocab_deployment_only` for callers outside the deployment tenant, before the OPA decision
- [ ] 3.4 Unit tests for each graph route with a second-tenant caller

## 4. Database backstop

- [ ] 4.1 `infra/postgres/init/170_tenant_keys.sql`: `(tenant, id)` unique keys, `tenant` on `relationship_evidence` and `entity_graph_state` with backfill, composite foreign keys added `NOT VALID` then validated; idempotent
- [ ] 4.2 `storage/schema.py`: `/readyz` names `170_tenant_keys.sql` until it has run; `/readyz` adds `tenant_count`
- [ ] 4.3 `services/ingestion/src/opencg_ingestion/text_graph_writer.py`, `graph_writer.py`: write the new `tenant` columns
- [ ] 4.4 Integration test: cross-tenant `concept_source`, evidence and edge inserts raise foreign-key errors; the script runs twice cleanly

## 5. Policy backstop

- [ ] 5.1 `stages/entitle.py` and `graph/entitlement.py`: add `tenant` to every entitlement candidate
- [ ] 5.2 `infra/opa/policies/entitlement.rego`: first reason `tenant_mismatch`; cases in `entitlement_test.rego`
- [ ] 5.3 `make opa-revision && make opa-test`

## 6. Ingestion

- [ ] 6.1 `pipeline_runner.py`: required `tenant` on `run` and `ingest_documents`; no configured-tenant reads inside
- [ ] 6.2 `reextract.py`, `cli.py`: `--tenant` on `git` and `re-extract`, refused unless listed
- [ ] 6.3 `server.py`, `runs.py`: `POST /run/git` uses the caller's tenant; runs record and filter by tenant
- [ ] 6.4 Ingestion unit tests for both tenants and the unlisted `--tenant`

## 7. Two-tenant isolation suite

- [ ] 7.1 `services/pipeline/tests/test_tenant_isolation.py`: in-memory stores with `default` and `acme` holding the same source URIs and concept names; for every `ROUTE_ACTIONS` route, an `acme` caller gets missing responses for `default` IDs, sees and counts only `acme` rows, changes nothing in `default`, and writes `acme` audit rows
- [ ] 7.2 Test that fails when a `ROUTE_ACTIONS` route has no isolation case

## 8. Dev realm, admin UI and live checks

- [ ] 8.1 `infra/keycloak/realm-opencg.json`, `realm-opencg-dev-users.json`: `tenant` user attribute and token mapper; alice, bob and carol in `default`; `dave` (`admin`) and a smoke service account in `acme`
- [ ] 8.2 `infra/compose/docker-compose.oidc.yml`: `OPENCG__AUTH__OIDC__TENANT_CLAIM=tenant`, `OPENCG__TENANCY__TENANTS=default,acme`
- [ ] 8.3 `services/admin-ui/src/lib/auth/claims.ts`: map the tenant claim; sidebar and vectors page show the caller's tenant; stories updated
- [ ] 8.4 `tests/smoke/run.sh`, `tests/smoke/lib.sh`: `acme` fixture ingest and the cross-tenant assertions, including `tenant_unknown`
- [ ] 8.5 `services/admin-ui/e2e/`: `dave` storage state and a spec for the entities, vectors and graph pages

## 9. Docs

- [ ] 9.1 `docs/OPERATIONS.md`: tenant list, upgrade note, `make db-apply SQL=170_tenant_keys.sql`, ingesting for a tenant, the untagged-point count query
- [ ] 9.2 `docs/API.md` (`tenant_unknown`, `vocab_deployment_only`, `wrong_tenant`), `docs/ARCHITECTURE.md` (the tenant boundary), `SECURITY.md`, README feature status, `CHANGELOG.md`
- [ ] 9.3 `make check-docs`

## 10. Verify and archive

- [ ] 10.1 `make ci-static`, all unit suites, `make opa-test`
- [ ] 10.2 `make smoke` and `make e2e` against the live stack in the oidc overlay
- [ ] 10.3 `openspec archive add-multi-tenancy`; delete the roadmap item in the same pull request
