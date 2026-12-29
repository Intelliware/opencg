## 1. Tenant list and per-request tenant

- [x] 1.1 `packages/shared-py/src/opencg_shared/config.py`: add `TenancyCfg.tenants` (default `[tenant]`), `OPENCG__TENANCY__TENANTS` parsing handling both single-value (no comma, since `_apply_env_overrides` only splits on `,`) and comma-separated values, name validation and the "deployment tenant listed" check; tests in `packages/shared-py/tests/`
- [x] 1.2 `security.make_guard` (shared by pipeline and ingestion): after `authenticate`, refuse an unlisted identity tenant with `403 tenant_unknown`, an `authenticate` access audit deny row built from the identity, and the auth-failure counter; before OPA, refuse `vocab.write` outside the deployment tenant with `403 vocab_deployment_only` and a deny row (design D2, D5)
- [x] 1.3 `security.tenant_of(request, body_identity=None)` in `services/pipeline/src/opencg_pipeline/security.py` (used by ingestion too); in `none` mode `/retrieve`'s body tenant is checked against the list (`403 tenant_unknown`)
- [x] 1.4 AST test in `services/pipeline/tests/test_tenant_source.py` failing on any configured-tenant read inside a route handler (except `/readyz`) or anywhere in `graph/entitlement.py`, or handing the deployment `cfg` itself to a call (design D1); it also walks `graph/lookup_routes.py`, `ontology_routes.py`, `ossie_routes.py` and ingestion's `server.py`
- [x] 1.5 `opencg.yaml`, `.env.example`: document `OPENCG__TENANCY__TENANTS`

## 2. Catalogue and Qdrant

- [x] 2.1 `admin_routes.py`: entity list, detail, chunks, tombstone and `/search/vector` use `tenant_of`; another tenant's ID answers today's `404 entity not found` with no audit row; `/search/vector` answers a `tenant` filter with `422 invalid_arguments`, resolves candidate tenants from `entity_states` (not the Qdrant payload), and counts any wrong-tenant hits in `opencg_wrong_tenant_hits_total` (tests included)
- [x] 2.2 `storage/vector.py`: required `tenant` on `search` and `search_all`, the `must` tenant condition, rejection of a caller `tenant` filter, the `tenant` keyword payload index in `ensure_collection` and at pipeline start-up
- [x] 2.3 `storage/catalog.py`: `entity_states` (tenant, tombstoned_at, classification per ID) replaces `live_entity_classifications` (`live_entity_ids` stays for ingestion's parent check in `sync.py`); `CatalogHit` and the lexical query carry `e.tenant`. `stages/hybrid_retrieval.py`: tenant to the dense leg; `Candidate.tenant` from the row; `drop_tombstoned` splits `wrong_tenant` from tombstoned drops (span attribute, `opencg_wrong_tenant_hits_total` in `metrics.py`, error log when non-zero)
- [x] 2.4 Unit tests: fake pool binds the caller's tenant on each catalogue statement; Qdrant fake asserts the filter and the rejection

## 3. Graph

- [x] 3.1 `graph/routes.py`, `graph/entitlement.py`: caller's tenant on every read, write and graph audit row; `graph/extract.py` `extract_for_chunk` takes `tenant` with no default
- [x] 3.2 `storage/graph.py`: tenant predicate on every vertex and edge in the traverse Cypher; `load_entitlement_inputs` adds `cs.tenant` and `e.tenant` predicates on its source join, `ev.tenant` and `e.tenant` on its evidence query, and selects `e.tenant` on both; `merge_concepts` (`UPDATE opencg.relationship_edge`, evidence re-point, edge delete, and `_move_concept_sources` select/delete on `concept_source`) gains tenant predicates; tenant passed to evidence and graph-state writes (the evidence query filters through the joined edge's `ed.tenant` and entity's `e.tenant`; `relationship_evidence` gains no `tenant` column here, design D6)
- [x] 3.3 Unit tests for each graph route with a second-tenant caller

## 4. Database backstop (deferred)

- [x] 4.1 Composite tenant keys, the `tenant` column on `relationship_evidence` and `entity_graph_state`, their backfill, `/readyz` entry and integration test moved to the `add-multi-tenancy` roadmap item (design D6, D9); the work is preserved on the branch `add-multi-tenancy-full`

## 5. Policy backstop

- [x] 5.1 `policy.entitle_entities` forwards `tenant`; `stages/entitle.py`, `admin_routes._visible_hits` (`/search/vector`, via `entity_states`; it makes no per-row OPA call, so its backstop is `keep_visible_live` dropping any row whose catalogue tenant is not the caller's) and `graph/entitlement.py` fill it from the database row's tenant (never the caller's or the Qdrant payload)
- [x] 5.2 `infra/opa/policies/entitlement.rego`: `tenant_mismatch` before `no_role` and `unknown_classification`; cases in `entitlement_test.rego` (matching, mismatched, missing, missing with unknown classification)
- [x] 5.3 `make opa-revision && make opa-test`

## 6. Ingestion

- [x] 6.1 `pipeline_runner.py`: required `tenant` on `run` and `ingest_documents`; no configured-tenant reads inside
- [x] 6.2 `reextract.py`, `cli.py`: `--tenant` on `git` and `re-extract`, refused unless listed
- [x] 6.3 `server.py`, `runs.py`: `POST /run/git` uses the caller's tenant; `RunStore` keeps its one shared `deque(maxlen=100)` and tags each run with its tenant, and `/runs/recent` lists only the caller's tenant's runs (per-tenant history deferred, design D8; `IngestionRun` and its TS mirror unchanged)
- [x] 6.4 Ingestion unit tests for both tenants and the unlisted `--tenant`

## 7. Two-tenant isolation suite

- [x] 7.1 `services/pipeline/tests/test_tenant_isolation.py`: in-memory stores with `default` and `acme` holding the same source URIs and concept names; for every `ROUTE_ACTIONS` route, an `acme` caller gets missing responses for `default` IDs, sees and counts only `acme` rows, never gets another tenant's concept-source text projected onto a concept, changes nothing in `default`, and writes `acme` audit rows; repeated in `none` mode with a body identity, including an unlisted body tenant (`services/pipeline/tests/test_tenant_isolation.py` with the tenant-aware `tenantfakes.py`: one in-memory store per tenant holding the same source URIs and concept names; `/graph/lookup` runs over tenant-aware stand-ins for its SQL; the four deployment-wide vocabulary writes are asserted as `vocab_deployment_only` refusals)
- [x] 7.2 Test that fails when a `ROUTE_ACTIONS` route has no isolation case

## 8. Admin UI

- [x] 8.1 Admin UI tenant display (`services/admin-ui/src/lib/auth/config.ts`, `lib/auth/session.ts`, `lib/auth/claims.ts`, `app/layout.tsx`, `components/Sidebar.tsx`, `components/UserBadge.tsx`, `app/vectors/page.tsx`): read `OPENCG__AUTH__OIDC__TENANT_CLAIM`, map and store the tenant in the session, show the signed-in caller's tenant in the sidebar and on the vectors page (falling back to `/readyz` deployment tenant in `none` mode), and update stories/tests
- [x] 8.2 Deferred to `add-multi-tenancy` (design D9, D11): the dev realm's `tenant` attribute and mapper, `dave` and the `acme` smoke client, the oidc overlay's tenant claim and list, the `acme` smoke stage and the e2e tenant spec

## 9. Docs

- [x] 9.1 `docs/OPERATIONS.md`: a short Tenants section (the tenant list, the tenant claim, `--tenant`, the shared vocabulary); fuller operations docs deferred to `add-multi-tenancy`
- [x] 9.2 `docs/API.md` (`tenant_unknown`, `vocab_deployment_only`, `invalid_arguments` on `/search/vector`), `docs/OPERATIONS.md` (`opencg_wrong_tenant_hits_total`), `docs/ARCHITECTURE.md` (the tenant boundary), `SECURITY.md`, README feature status, `CHANGELOG.md`
- [x] 9.3 `make check-docs`

## 10. Verify and archive

- [x] 10.1 `make ci-static`, all unit suites, `make opa-test` (Covered by CI run 49646261738 on `development` at `1956ec0d` (2026-12-15), which includes this change: `static` (`make ci-static`), `stack` (`make smoke`, `make e2e` and `make demo-smoke`, `oidc` mode), `observability` (`make smoke-obs`) and `observability-negative` (`make smoke-obs-negative`) all passed.)
- [x] 10.2 `make smoke` and `make e2e` against the live stack (deployment tenant only; second-tenant live checks are `add-multi-tenancy`'s) (Covered by CI run 49646261738 on `development` at `1956ec0d` (2026-12-15), which includes this change: `static` (`make ci-static`), `stack` (`make smoke`, `make e2e` and `make demo-smoke`, `oidc` mode), `observability` (`make smoke-obs`) and `observability-negative` (`make smoke-obs-negative`) all passed.)
- [x] 10.3 `openspec archive add-multi-tenancy-foundations`; delete the roadmap item in the same pull request (Done: archived on 2026-12-15.)

## Disposition at archive (2026-12-15)

| Task | Disposition |
|---|---|
| 10.1 `make ci-static`, unit suites, `make opa-test` | Covered by CI run 49646261738 |
| 10.2 Smoke and e2e (deployment tenant) | Covered by CI run 49646261738 |
| 10.3 Archive | Done |
