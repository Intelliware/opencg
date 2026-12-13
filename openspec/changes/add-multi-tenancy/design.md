## Context

openCG has one deployment setting, `tenant` (`OPENCG__TENANT`, default `default`), and an `IdentityContext.tenant` on every caller. With `OPENCG__AUTH__OIDC__TENANT_CLAIM` set, the caller's tenant comes from the token (`opencg_shared/auth.py` `identity_from_claims`); API keys, the legacy token and the stub identity always get `cfg.tenant`. Every catalogue, graph and audit table already has a `tenant` column (except the vocabulary, `relationship_evidence` and `entity_graph_state`; `concept_source` has one, but its foreign keys omit it), and every Qdrant point already carries a `tenant` payload set at ingest.

The proposal's table lists which paths use which tenant. In short: retrieval and the audit reads use the caller's tenant; the admin catalogue routes, all graph routes and all ingestion use `cfg.tenant`; Qdrant search, OPA and the database's foreign keys have no tenant check at all.

Two open neighbours already set the convention this change follows. `add-chat-model-selection` (#47) filters chat models by "the tenant on the caller's resolved identity, the same tenant every other route uses". `add-audit-search` (#51) scopes every query to `tenant = <caller's tenant>` and answers another tenant's row with the same `404` as a missing one.

## Goals / Non-Goals

**Goals:**

- No request can read, count, change or audit data outside the caller's tenant, on any existing route or store.
- At least two independent runtime layers hold the boundary for writes (application scoping + composite foreign keys), vector searches (Qdrant `must` filter + catalogue `entity_states` check) and entitlement candidates (application query + OPA `tenant_mismatch`). Direct reads without OPA (`/entities`, `/audit/*`, concept/edge lists, `/runs/recent`) rely on the application `WHERE` clause plus the AST and route-coverage tests until `add-tenant-row-security` adds Postgres RLS.
- Tests prove it with two tenants holding overlapping source URIs, concept names and entity IDs probed across the boundary.

**Non-Goals:**

- Tenant administration beyond a configured list: creating, disabling or deleting tenants at runtime, per-tenant configuration, or a tenant switcher in the admin UI (`add-tenant-administration`, design D9).
- Postgres row-level security (`add-tenant-row-security`, D9).
- Per-tenant OPA role data, per-tenant chat models (#47 owns that), per-tenant Qdrant collections, per-tenant rate limits or quotas.
- Cross-tenant sharing of any kind.

## Decisions

### D1. The caller's tenant is the only request tenant

A new helper `security.tenant_of(request) -> str` (pipeline and ingestion) returns `security.auth_of(request).identity.tenant`. Every route handler, and every helper a route calls, takes its tenant from it and passes it down explicitly; stores already take `tenant=` as a keyword argument, so the change is at the call sites.

`cfg.tenant` keeps these meanings only: the stub identity's tenant (`none` mode), the tenant for API keys and the legacy token, the CLI's default `--tenant`, the deployment tenant for vocabulary writes (D5), and start-up and `/readyz` (D10). A unit test parses the route modules (`admin_routes.py`, `graph/routes.py`, `graph/lookup_routes.py`, `graph/ontology_routes.py`, `graph/ossie_routes.py`, `app.py`, ingestion `server.py`) with `ast` and fails on any `.tenant` read from `cfg` or `app.state.cfg` inside a route handler (a function registered with a route decorator), except `/readyz`; in `graph/entitlement.py` it fails on any such read. Lifespan functions and `security.py` are out of its scope.

**`none` mode and `POST /retrieve`.** In `none` mode `/retrieve` accepts an identity in the request body (`security.body_identity_or`, the only route that does). `tenant_of(request, body_identity=…)` validates that body tenant against the tenant list and answers `403 tenant_unknown` (with the D2 deny row) if it is not listed, so the body cannot name an arbitrary tenant or widen the metric labels. In every other mode the body identity is ignored, as today. The isolation suite covers both modes.

*Alternatives:* a request-scoped context variable read inside the stores (hides the tenant from call sites and makes the fake-pool tests weaker); a FastAPI dependency per route (equivalent, but the codebase reads auth through `security.auth_of` already).

### D2. A configured tenant list, checked at authentication

New config `tenancy.tenants: list[str]`, env `OPENCG__TENANCY__TENANTS` (comma-separated). Default: `[tenant]`. At start-up every pipeline and ingestion process refuses to start if a name fails `^[a-z0-9][a-z0-9_-]{0,62}$` or if `tenant` is not in the list.

The check runs in `security.make_guard` (shared by the pipeline and ingestion), right after `authenticate` succeeds and before the route-action lookup and OPA. It is not an `AuthError`: the token is valid and the identity is fully resolved, so this is an authorisation deny, not an authentication failure. The guard writes an `access_audit_log` deny row from that identity (`principal`, `roles`, `auth_method`, `tenant` = the claimed value truncated to 64 characters, `action = "authenticate"`, `reason = "tenant_unknown"`), increments the auth-failure counter with code `tenant_unknown`, and answers `403 {"code": "tenant_unknown"}`. The body does not echo the list. The baseline rule "authentication failures are not written" still holds for bad tokens; the access-audit requirement is modified to name this deny.

This fails closed: today a deployment with the tenant claim set accepts any value. After upgrading, such a deployment must list its tenants. The upgrade notes in `docs/OPERATIONS.md` say so, and `/readyz` shows the list's length (not its names).

The list also bounds the `tenant` label on `opencg_tokens_total` and the other metric families, which is unbounded today.

*Alternative:* accept any claimed tenant (no cross-tenant leak, since data is scoped, but typos silently create empty tenants and metrics cardinality is unbounded).

### D3. Catalogue routes and missing-equals-other-tenant

`/entities`, `/entities/{id}` (and its chunks), `DELETE /entities/{id}` and `/search/vector` pass the caller's tenant. The stores already filter `WHERE tenant = $1`, so another tenant's entity ID returns `None` and the route answers exactly what a missing ID gets today: `404 {"detail": "entity not found"}`. A tombstone of another tenant's entity behaves like a tombstone of a missing ID today: the guard's pending allow row is dropped when the handler raises, so no `access_audit_log` row is written and nothing changes. Keeping one rule for both is what makes another tenant's ID indistinguishable from a missing one; the allowed tombstone of an own-tenant entity is still recorded as today.

### D4. Qdrant: one payload filter on every search, backed by an index

`VectorIndex.search` and `search_all` gain a required keyword `tenant: str` and always add `FieldCondition(key="tenant", match=MatchValue(value=tenant))` to the query filter, merged with any caller filters under `must`. A caller filter on `tenant` raises `ValueError` so it cannot widen or replace the scope. `POST /search/vector` passes the request's `filters` through, so it validates them first and answers `422 {"code": "invalid_arguments"}` (the shape `/retrieve` already uses) instead of letting the `ValueError` become a `500`.

`ensure_collection` creates a `keyword` payload index on `tenant` with `is_tenant=True` (Qdrant's tenant-aware index); at start-up the pipeline adds the index to existing prefixed collections, ignoring "already exists". Points already carry `tenant` from `pipeline_runner.py`, so no re-ingest is needed. A point without a `tenant` payload can no longer be found; `docs/OPERATIONS.md` gives a count query for operators.

The catalogue check after the dense leg stays as the second layer, but it can no longer tell tenants apart while it filters by tenant. `live_entity_ids` becomes `entity_states(entity_ids=…)`, returning `{entity_id: (tenant, tombstoned_at)}` for the IDs Qdrant returned (IDs only, no content). `drop_tombstoned` then splits drops into `tombstoned_filtered` (caller's tenant, tombstoned or missing) and `wrong_tenant` (any other tenant), and the kept hits carry the row's tenant into their `Candidate` for D7. `wrong_tenant` is a span attribute on `/retrieve` and `/search/vector` and increments a new counter `opencg_wrong_tenant_hits_total{stage}` (expected always zero; a non-zero value logs an error). It is not added to `RetrievalResponse`.

*Alternatives:* a collection per tenant (strong isolation, but multiplies collections by sources, needs per-tenant start-up and migration of existing points; revisit in `add-tenant-administration` if a customer requires it); relying on the catalogue check only (today's state, which also costs recall).

### D5. Graph: caller's tenant everywhere, vocabulary deployment-wide

Every `/graph` route, `graph/entitlement.py` and `graph_audit_log` rows use the caller's tenant. `graph/extract.py`'s `extract_for_chunk` loses its `tenant="default"` default, so every caller (the ingestion paths in D8) must name the tenant. Concept, edge and traverse lookups are already `WHERE tenant = $1`, and the traverse Cypher also matches `tenant` on the start vertex, the edges and the peers, so another tenant's concept or edge gets #25's missing-item response.

`opencg.relationship_vocab` has no tenant column; its types are the shared schema of relationship names (as #20's ontology kinds are). Making it per tenant means re-keying a table other tables reference and seeding every new tenant, which belongs with tenant administration. In this slice, `GET /graph/vocab` stays readable by every tenant, and `POST /graph/vocab`, `PATCH /graph/vocab/{name}` and `POST /graph/vocab/{name}/deprecate` return `403 {"code": "vocab_deployment_only"}` unless the caller's tenant is `cfg.tenant`. The check lives in `security.make_guard`, which runs before any handler: for action `vocab.write` and a caller outside the deployment tenant, the guard writes an `access_audit_log` deny row (`reason = "vocab_deployment_only"`) and answers `403` before calling OPA, so OPA's decision is never asked. A vocabulary entry's description is therefore written only by the deployment tenant's admins.

The AGE reflection keeps one graph with a `tenant` property on every vertex and edge. All reads go through the relational tables, except the traverse helper in `storage/graph.py`, whose Cypher gains a `tenant` predicate on every matched vertex and edge.

Some graph statements key on a child ID alone today and gain a tenant predicate: `storage/graph.py` `load_entitlement_inputs` (its source query joins `concept_source` and `entity` on ID alone, and its evidence query filters only by `edge_id` and joins `entity` on ID alone; it adds `cs.tenant = $1` and `e.tenant = $1` on the source joins, `ev.tenant = $1 AND e.tenant = $1` on the evidence query, and selects `e.tenant` on both so another tenant's source text is never projected), `merge_concepts` (the edge `UPDATE opencg.relationship_edge`, evidence re-point, edge delete, and `_move_concept_sources` select/delete on `concept_source`), `storage/catalog.py` `delete_graph_contributions`, and `services/ingestion/src/opencg_ingestion/graph_sources.py` `clear_contribution`, `insert_evidence` and `record_graph_state`.

### D6. Database backstop: composite tenant keys

`infra/postgres/init/170_tenant_keys.sql` (idempotent, guarded by `IF NOT EXISTS` checks on `pg_constraint`):

1. Unique indexes `(tenant, entity_id)` on `entity`, `(tenant, concept_id)` on `concept`, `(tenant, edge_id)` on `relationship_edge`.
2. A `tenant` column on `relationship_evidence` and `entity_graph_state`, backfilled from their edge and entity, then `NOT NULL`.
3. Composite foreign keys, added `NOT VALID` then `VALIDATE`d: `entity (tenant, parent_entity_id)`, `concept (tenant, source_entity_id) REFERENCES opencg.entity (tenant, entity_id) ON DELETE SET NULL (source_entity_id)` (the column list, PostgreSQL 15+, keeps the delete from nulling the `NOT NULL` tenant; nullable column; Postgres `MATCH SIMPLE` allows `NULL` while rejecting cross-tenant references), `relationship_edge (tenant, from_concept_id)` and `(tenant, to_concept_id)`, `concept_source (tenant, concept_id)` and `(tenant, entity_id)`, `relationship_evidence (tenant, edge_id)` and `(tenant, entity_id)`, `entity_graph_state (tenant, entity_id)`.

The existing single-column foreign keys stay. Writers in `text_graph_writer.py`, `graph_writer.py`, `graph_sources.py` and `storage/graph.py` pass the tenant into the new columns. With one tenant today, validation cannot fail; if it does (hand-edited data), the script stops and names the constraint, and `docs/OPERATIONS.md` has the query to find the offending rows.

The audit tables are append-only and carry their own `tenant` already; they get no foreign keys, since audit rows must outlive the rows they mention.

Foreign keys constrain writes, not reads. Every read (`/entities`, `/audit/*`, concept lists, `/runs/recent`) stays scoped by one application `WHERE tenant = $1` until `add-tenant-row-security`; for those paths the second layer is the two-tenant suite (D11) and the AST test (D1), not the database. The composite keys and OPA (D7) are backstops for writes and for entitlement candidates.

*Phase ordering:* `relationship_evidence` gets its `tenant` column in `170_tenant_keys.sql` (phase 4); `load_entitlement_inputs` filters evidence by `ev.tenant` and joins the entity (`e.tenant`), and the temporary edge join (`ed.tenant`) is gone.

### D7. Policy backstop: `tenant_mismatch`

Each entitlement candidate sent to `opencg.entitlement` gains `tenant`, taken from the row the database returned, never from the caller. That needs plumbing at every hop: `Candidate` (`stages/hybrid_retrieval.py`) and `CatalogHit` (`storage/catalog.py`) gain `tenant`, and the lexical leg selects `e.tenant`; the dense leg and `/search/vector` (`admin_routes._entitled_hits`, never trusting the Qdrant payload's `tenant`) get it from `entity_states` (D4); `GraphStore.load_entitlement_inputs` selects `e.tenant` (D5); and `policy.entitle_entities` forwards `tenant` alongside `entity_id`, `classification`, `source` and `source_uri` instead of stripping it. In `entitlement.rego`, a new reason `tenant_mismatch` applies when `candidate.tenant` is missing, empty, or not equal to `input.principal.tenant`. It is checked first, before `no_role` and `unknown_classification`, which modifies the baseline's default rules: a candidate from another tenant is denied as `tenant_mismatch` whatever its classification. The result counts as a deny everywhere a deny already counts. `make opa-revision` bumps the revision.

`opencg.admin` (route actions) has no resource and gets no tenant rule. So `tenant_mismatch` covers only entitlement candidates (retrieval, `/search/vector`, `/entities`' entitlement filter, graph reads); admin routes rely on the application scoping described in D6.

### D8. Ingestion writes into one named tenant

`pipeline_runner.run(…, tenant=…)`, `pipeline_runner.ingest_documents(…, tenant=…)` and the `reextract` entry point take the tenant as a required argument and use it for every catalogue row, Qdrant payload, vocabulary load and graph write; `cfg.tenant` is no longer read inside them. `POST /run/git` passes `tenant_of(request)`. The CLI's `git` and `re-extract` commands gain `--tenant` (default `cfg.tenant`), refused unless on the tenant list.

`RunStore` keeps a separate `deque(maxlen=100)` per tenant (`dict[str, deque[IngestionRun]]`) so one tenant's runs cannot evict another's; the `IngestionRun` wire type and its TypeScript mirror stay unchanged, since a caller only ever sees up to 100 of its own tenant's runs. `/runs/recent` returns only the caller's tenant's runs. The pipeline's ingestion proxy already forwards the caller's token, so the ingestion service sees the same tenant.

### D9. Split: what this slice leaves to new roadmap items

The item's Scope also names tenant administration, and a complete boundary would also put the database itself in charge. Both are larger than the rest of this change together, and neither is needed for the boundary to hold:

- **`add-tenant-administration`** (Later, M, depends on this change): a tenant table with create, disable and delete (including Qdrant point and graph clean-up), per-tenant configuration and vocabulary, an admin UI tenant view, and tenant-scoped OPA data. Doing it now would mean designing deletion and per-tenant config before the boundary they rely on exists.
- **`add-tenant-row-security`** (Later, M, depends on this change): Postgres row-level security with `FORCE ROW LEVEL SECURITY`, a non-owner application role, and `set_config('opencg.tenant', …, true)` inside every transaction. It touches every query path and the pool's connection handling, so it deserves its own review; D1, D4, D6 and D7 already give two runtime layers for writes, vector searches and entitlement candidates without it, while direct reads without OPA wait on this item.

Both are added to `ROADMAP.md` in this pull request.

### D10. Small surfaces

- `/readyz` keeps its `tenant` field (the deployment tenant) so existing probes don't break, and adds `tenant_count`. The pipeline and ingestion lifespans keep reading `cfg.tenant` for the auth settings and the tenant-list check; the AST test (D1) exempts them.
- Adding `OPENCG__AUTH__OIDC__TENANT_CLAIM` and `OPENCG__TENANCY__TENANTS` to the shared `&opencg-oidc-env` anchor in `docker-compose.oidc.yml` sets both on the MCP server as well. The MCP server enforces `OPENCG__AUTH__OIDC__TENANT_CLAIM` already (`services/mcp-server/src/auth.ts` `mapClaims` rejects tokens missing the claim as `token_invalid`), and ignores `OPENCG__TENANCY__TENANTS` (the pipeline applies D2 on the forwarded token). Therefore every dev-realm user and service account — including the existing `service-account-opencg-smoke`, `service-account-opencg-smoke-reader` and `service-account-opencg-smoke-legal` (`tenant = "default"`), plus `dave` and the new `acme` smoke client (`tenant = "acme"`) — carries a `tenant` attribute emitted onto access tokens by a protocol mapper.
- The admin UI maps the tenant claim (`OPENCG__AUTH__OIDC__TENANT_CLAIM`, else the deployment tenant) in `lib/auth/claims.ts` and shows the signed-in caller's tenant in the sidebar and on the vectors page.
- The MCP server needs no code change: in `oidc` mode its existing `mapClaims` enforces the tenant claim and forwards the token, and the pipeline applies D2. Its `none`-mode stub uses `cfg.tenant`, as the pipeline's does.
- Valkey holds only admin UI sessions under random IDs; a session holds one user's token, so it carries that user's tenant and nothing else. No change.

### D11. Proof

- **Unit, per store:** fake-pool tests assert that every catalogue, graph and audit SQL statement the changed routes run binds the caller's tenant as a parameter; a Qdrant fake asserts the tenant filter on every search and the rejection of a caller `tenant` filter.
- **Route-level two-tenant suite** (`services/pipeline/tests/test_tenant_isolation.py`, and ingestion's equivalent): two identities (`default`, `acme`) against in-memory stores seeded with the same source URIs and concept names in both tenants. For each route in `ROUTE_ACTIONS`, an `acme` caller probing `default` IDs gets the missing response, lists contain only `acme` rows and counts only `acme` rows, writes change nothing in `default`, and audit rows carry `acme`. A test fails if a new route is added to `ROUTE_ACTIONS` without a case.
- **Database:** an integration test of `170_tenant_keys.sql` showing that inserting a cross-tenant `concept_source`, evidence or edge row raises a foreign-key error.
- **OPA:** `entitlement_test.rego` cases for matching, mismatched and missing candidate tenants.
- **Live:** smoke ingests the fixture into `default` and a one-file fixture into `acme`, then checks (with `opencg_wrong_tenant_hits_total` read from the pipeline's `/metrics` before and after, delta `0`) retrieval, entity detail by ID, vector search, graph concept detail, traversal and audit reads in both directions, plus `tenant_unknown` for a token with an unlisted tenant. An e2e spec signs in as `dave` (`acme` admin) and checks that the entities, vectors and graph pages show none of the `default` fixture.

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

Rollback: the previous images ignore the new columns and constraints, except that their `relationship_evidence` and `entity_graph_state` inserts omit the new `NOT NULL` `tenant` and fail until the script's columns are made nullable again (`ALTER TABLE ... ALTER COLUMN tenant DROP NOT NULL`); the extra foreign keys only reject rows the old code never writes. This is why step 1 deploys the new images before the script runs. The OPA policy is rolled back with its revision.

## Open Questions

1. **Arbitrary tenants:** should a deployment be able to opt out of the tenant list (accept any claim)? This proposal says no (fail closed).
2. **Vocabulary:** is "deployment tenant writes, every tenant reads" acceptable until `add-tenant-administration`, or should non-deployment tenants get read-only graphs with no vocabulary at all?
3. **API keys:** they stay pinned to `cfg.tenant` in this slice. Should a key carry its own tenant in the keys file (useful for the demo's personas in a second tenant)?
4. **Collections per tenant:** is a payload filter enough for the owner's target customers, or do banks expect physically separate collections? Deferred to `add-tenant-administration`.
