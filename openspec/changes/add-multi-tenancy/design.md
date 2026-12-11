## Context

openCG has one deployment setting, `tenant` (`OPENCG__TENANT`, default `default`), and an `IdentityContext.tenant` on every caller. With `OPENCG__AUTH__OIDC__TENANT_CLAIM` set, the caller's tenant comes from the token (`opencg_shared/auth.py` `identity_from_claims`); API keys, the legacy token and the stub identity always get `cfg.tenant`. Every catalogue, graph and audit table already has a `tenant` column (except the vocabulary and three child tables), and every Qdrant point already carries a `tenant` payload set at ingest.

The proposal's table lists which paths use which tenant. In short: retrieval and the audit reads use the caller's tenant; the admin catalogue routes, all graph routes and all ingestion use `cfg.tenant`; Qdrant search, OPA and the database's foreign keys have no tenant check at all.

Two open neighbours already set the convention this change follows. `add-chat-model-selection` (#47) filters chat models by "the tenant on the caller's resolved identity, the same tenant every other route uses". `add-audit-search` (#51) scopes every query to `tenant = <caller's tenant>` and answers another tenant's row with the same `404` as a missing one.

## Goals / Non-Goals

**Goals:**

- No request can read, count, change or audit data outside the caller's tenant, on any existing route or store.
- At least two independent layers hold the boundary for every data path: the application's tenant scoping plus either a Qdrant filter, a database foreign key or an OPA rule.
- Tests prove it with two tenants holding overlapping source URIs, concept names and entity IDs probed across the boundary.

**Non-Goals:**

- Tenant administration beyond a configured list: creating, disabling or deleting tenants at runtime, per-tenant configuration, or a tenant switcher in the admin UI (`add-tenant-administration`, design D9).
- Postgres row-level security (`add-tenant-row-security`, D9).
- Per-tenant OPA role data, per-tenant chat models (#47 owns that), per-tenant Qdrant collections, per-tenant rate limits or quotas.
- Cross-tenant sharing of any kind.

## Decisions

### D1. The caller's tenant is the only request tenant

A new helper `security.tenant_of(request) -> str` (pipeline and ingestion) returns `security.auth_of(request).identity.tenant`. Every route handler, and every helper a route calls, takes its tenant from it and passes it down explicitly; stores already take `tenant=` as a keyword argument, so the change is at the call sites.

`cfg.tenant` keeps three meanings only: the stub identity's tenant (`none` mode), the tenant for API keys and the legacy token, and the CLI's default `--tenant`. A unit test parses each route module (`admin_routes.py`, `graph/routes.py`, `graph/entitlement.py`, `app.py`, ingestion `server.py`) with `ast` and fails on any `.tenant` attribute read from `cfg` or `app.state.cfg`.

*Alternatives:* a request-scoped context variable read inside the stores (hides the tenant from call sites and makes the fake-pool tests weaker); a FastAPI dependency per route (equivalent, but the codebase reads auth through `security.auth_of` already).

### D2. A configured tenant list, checked at authentication

New config `tenancy.tenants: list[str]`, env `OPENCG__TENANCY__TENANTS` (comma-separated). Default: `[tenant]`. At start-up every pipeline and ingestion process refuses to start if a name fails `^[a-z0-9][a-z0-9_-]{0,62}$` or if `tenant` is not in the list.

`identity_from_claims` raises a new `AuthError("tenant_unknown")` when the mapped tenant is not on the list, answered as `403` with `{"code": "tenant_unknown"}` and an `access_audit_log` deny row (`action = "authenticate"`, `tenant` = the claimed value, truncated to 64 characters). The body does not echo the list.

This fails closed: today a deployment with the tenant claim set accepts any value. After upgrading, such a deployment must list its tenants. The upgrade notes in `docs/OPERATIONS.md` say so, and `/readyz` shows the list's length (not its names).

The list also bounds the `tenant` label on `opencg_tokens_total` and the other metric families, which is unbounded today.

*Alternative:* accept any claimed tenant (no cross-tenant leak, since data is scoped, but typos silently create empty tenants and metrics cardinality is unbounded).

### D3. Catalogue routes and missing-equals-other-tenant

`/entities`, `/entities/{id}` (and its chunks), `DELETE /entities/{id}` and `/search/vector` pass the caller's tenant. The stores already filter `WHERE tenant = $1`, so another tenant's entity ID returns `None` and the route answers the same `404 {"detail": "not found"}` as a missing ID. A tombstone attempt on another tenant's entity writes the access audit row with the caller's tenant and `decision = deny`, `reason = not_found`, as for a missing ID.

### D4. Qdrant: one payload filter on every search, backed by an index

`VectorIndex.search` and `search_all` gain a required keyword `tenant: str` and always add `FieldCondition(key="tenant", match=MatchValue(value=tenant))` to the query filter, merged with any caller filters under `must`. A caller filter on `tenant` is rejected with `ValueError` so it cannot widen or replace the scope.

`ensure_collection` creates a `keyword` payload index on `tenant` with `is_tenant=True` (Qdrant's tenant-aware index); at start-up the pipeline adds the index to existing prefixed collections, ignoring "already exists". Points already carry `tenant` from `pipeline_runner.py`, so no re-ingest is needed. A point without a `tenant` payload can no longer be found; `docs/OPERATIONS.md` gives a count query for operators.

The catalogue's `live_entity_ids(tenant=…)` check after the dense leg stays as the second layer. Hits it drops for any reason other than tombstoning are counted in a new `wrong_tenant` telemetry field (expected always zero); a non-zero value logs an error.

*Alternatives:* a collection per tenant (strong isolation, but multiplies collections by sources, needs per-tenant start-up and migration of existing points; revisit in `add-tenant-administration` if a customer requires it); relying on the catalogue check only (today's state, which also costs recall).

### D5. Graph: caller's tenant everywhere, vocabulary deployment-wide

Every `/graph` route, `graph/entitlement.py`, the extraction span and `graph_audit_log` rows use the caller's tenant. Concept, edge and traverse lookups are already `WHERE tenant = $1`, so another tenant's concept or edge gets #25's missing-item response.

`opencg.relationship_vocab` has no tenant column; its types are the shared schema of relationship names (as #20's ontology kinds are). Making it per tenant means re-keying a table other tables reference and seeding every new tenant, which belongs with tenant administration. In this slice, `GET /graph/vocab` stays readable by every tenant, and `POST /graph/vocab`, `PATCH /graph/vocab/{name}` and `POST /graph/vocab/{name}/deprecate` return `403 {"code": "vocab_deployment_only"}` unless the caller's tenant is `cfg.tenant`, before OPA's `vocab.write` decision is asked. A vocabulary entry's description is therefore written only by the deployment tenant's admins.

The AGE reflection keeps one graph with a `tenant` property on every vertex and edge. All reads go through the relational tables, except the traverse helper in `storage/graph.py`, whose Cypher gains a `tenant` predicate on every matched vertex and edge.

### D6. Database backstop: composite tenant keys

`infra/postgres/init/170_tenant_keys.sql` (idempotent, guarded by `IF NOT EXISTS` checks on `pg_constraint`):

1. Unique indexes `(tenant, entity_id)` on `entity`, `(tenant, concept_id)` on `concept`, `(tenant, edge_id)` on `relationship_edge`.
2. A `tenant` column on `relationship_evidence` and `entity_graph_state`, backfilled from their edge and entity, then `NOT NULL`.
3. Composite foreign keys, added `NOT VALID` then `VALIDATE`d: `entity (tenant, parent_entity_id)`, `relationship_edge (tenant, from_concept_id)` and `(tenant, to_concept_id)`, `concept_source (tenant, concept_id)` and `(tenant, entity_id)`, `relationship_evidence (tenant, edge_id)` and `(tenant, entity_id)`, `entity_graph_state (tenant, entity_id)`.

The existing single-column foreign keys stay. Writers in `text_graph_writer.py`, `graph_writer.py` and `storage/graph.py` pass the tenant into the new columns. With one tenant today, validation cannot fail; if it does (hand-edited data), the script stops and names the constraint, and `docs/OPERATIONS.md` has the query to find the offending rows.

The audit tables are append-only and carry their own `tenant` already; they get no foreign keys, since audit rows must outlive the rows they mention.

### D7. Policy backstop: `tenant_mismatch`

Each entitlement candidate sent to `opencg.entitlement` gains `tenant`, filled from the catalogue row (retrieval's `stages/entitle.py`, `graph/entitlement.py`). In `entitlement.rego`, a new first reason `tenant_mismatch` applies when `candidate.tenant` is missing, empty, or not equal to `input.principal.tenant`; it is checked before `unknown_classification`. The result counts as a deny everywhere a deny already counts. `make opa-revision` bumps the revision.

`opencg.admin` (route actions) has no resource and gets no tenant rule; the routes' data scoping covers it.

### D8. Ingestion writes into one named tenant

`pipeline_runner.run(…, tenant=…)`, `pipeline_runner.ingest_documents(…, tenant=…)` and the `reextract` entry point take the tenant as a required argument and use it for every catalogue row, Qdrant payload, vocabulary load and graph write; `cfg.tenant` is no longer read inside them. `POST /run/git` passes `tenant_of(request)`. The CLI's `git` and `re-extract` commands gain `--tenant` (default `cfg.tenant`), refused unless on the tenant list.

`RunStore` records each run's tenant, and `/runs/recent` returns only the caller's tenant's runs. The pipeline's ingestion proxy already forwards the caller's token, so the ingestion service sees the same tenant.

### D9. Split: what this slice leaves to new roadmap items

The item's Scope also names tenant administration, and a complete boundary would also put the database itself in charge. Both are larger than the rest of this change together, and neither is needed for the boundary to hold:

- **`add-tenant-administration`** (Later, M, depends on this change): a tenant table with create, disable and delete (including Qdrant point and graph clean-up), per-tenant configuration and vocabulary, an admin UI tenant view, and tenant-scoped OPA data. Doing it now would mean designing deletion and per-tenant config before the boundary they rely on exists.
- **`add-tenant-row-security`** (Later, M, depends on this change): Postgres row-level security with `FORCE ROW LEVEL SECURITY`, a non-owner application role, and `set_config('opencg.tenant', …, true)` inside every transaction. It touches every query path and the pool's connection handling, so it deserves its own review; D1, D6 and D7 already give two layers without it.

Both are added to `ROADMAP.md` in this pull request.

### D10. Small surfaces

- `/readyz` keeps its `tenant` field (the deployment tenant) so existing probes don't break, and adds `tenant_count`.
- The admin UI maps the tenant claim (`OPENCG__AUTH__OIDC__TENANT_CLAIM`, else the deployment tenant) in `lib/auth/claims.ts` and shows the signed-in caller's tenant in the sidebar and on the vectors page.
- The MCP server needs no change: in `oidc` mode it forwards the token, and the pipeline applies D2. Its `none`-mode stub uses `cfg.tenant`, as the pipeline's does.
- Valkey holds only admin UI sessions under random IDs; a session holds one user's token, so it carries that user's tenant and nothing else. No change.

### D11. Proof

- **Unit, per store:** fake-pool tests assert that every catalogue, graph and audit SQL statement the changed routes run binds the caller's tenant as a parameter; a Qdrant fake asserts the tenant filter on every search and the rejection of a caller `tenant` filter.
- **Route-level two-tenant suite** (`services/pipeline/tests/test_tenant_isolation.py`, and ingestion's equivalent): two identities (`default`, `acme`) against in-memory stores seeded with the same source URIs and concept names in both tenants. For each route in `ROUTE_ACTIONS`, an `acme` caller probing `default` IDs gets the missing response, lists contain only `acme` rows and counts only `acme` rows, writes change nothing in `default`, and audit rows carry `acme`. A test fails if a new route is added to `ROUTE_ACTIONS` without a case.
- **Database:** an integration test of `170_tenant_keys.sql` showing that inserting a cross-tenant `concept_source`, evidence or edge row raises a foreign-key error.
- **OPA:** `entitlement_test.rego` cases for matching, mismatched and missing candidate tenants.
- **Live:** smoke ingests the fixture into `default` and a one-file fixture into `acme`, then checks retrieval, entity detail by ID, vector search, graph concept detail, traversal and audit reads in both directions, plus `tenant_unknown` for a token with an unlisted tenant. An e2e spec signs in as `dave` (`acme` admin) and checks that the entities, vectors and graph pages show none of the `default` fixture.

## Risks / Trade-offs

- **Upgrade breaks deployments that rely on arbitrary tenant claims** → documented in the upgrade notes; the error names the cause (`tenant_unknown`), and the fix is one setting.
- **A Qdrant point without a `tenant` payload becomes unreachable** → all ingest paths set it today; the operations guide gives the count query and the re-ingest command.
- **`VALIDATE CONSTRAINT` scans large tables and holds a `SHARE UPDATE EXCLUSIVE` lock** → it does not block reads or writes; the operations guide recommends a quiet period on large catalogues.
- **The deployment tenant is special for vocabulary writes** → stated in the API docs; per-tenant vocabulary moves to `add-tenant-administration`.
- **A missed call site** → the AST test (D1) and the route-coverage test (D11) fail the build.

## Migration Plan

1. Deploy the new images with `OPENCG__TENANCY__TENANTS` set to every tenant the issuer can emit (or leave it unset if the tenant claim is unset).
2. Run `make db-apply SQL=170_tenant_keys.sql`; `/readyz` names the script until it has run.
3. The pipeline adds the Qdrant `tenant` index at start-up.
4. `make opa-revision && make opa-test`, then reload OPA.

Rollback: the previous images ignore the new columns and constraints; the extra foreign keys only reject rows the old code never writes. The OPA policy is rolled back with its revision.

## Open Questions

1. **Arbitrary tenants:** should a deployment be able to opt out of the tenant list (accept any claim)? This proposal says no (fail closed).
2. **Vocabulary:** is "deployment tenant writes, every tenant reads" acceptable until `add-tenant-administration`, or should non-deployment tenants get read-only graphs with no vocabulary at all?
3. **API keys:** they stay pinned to `cfg.tenant` in this slice. Should a key carry its own tenant in the keys file (useful for the demo's personas in a second tenant)?
4. **Collections per tenant:** is a payload filter enough for the owner's target customers, or do banks expect physically separate collections? Deferred to `add-tenant-administration`.
