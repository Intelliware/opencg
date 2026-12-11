## Why

Roadmap item `add-multi-tenancy` (Later band, size L). It is outside the Now band's benchmark programme; the owner asked for it on 2026-12-11 because several proposals in flight already scope by the caller's tenant (`add-chat-model-selection` #47, `add-audit-search` #51) and assume the rest of the stack does too. It does not.

A caller's tenant comes from their token (`OPENCG__AUTH__OIDC__TENANT_CLAIM`), but most routes ignore it and use the single deployment setting `cfg.tenant` instead. An audit of the base branch (`add-graph-entitlement`, #25) found:

| Path | Tenant used today | Effect for a caller in another tenant |
|---|---|---|
| `/retrieve` lexical leg, `/audit/recent`, `/audit/{id}`, retrieval audit rows | caller's | correct |
| `/retrieve` dense leg (Qdrant) | none: every collection, no tenant filter | other tenants' hits are fetched, then dropped only because the catalogue lookup happens to filter by tenant; they count as "tombstoned" and cost recall |
| `/entities`, `/entities/{id}`, `DELETE /entities/{id}`, `/search/vector` | `cfg.tenant` | reads and tombstones the deployment tenant's documents |
| every `/graph` route, the graph entitlement helper, `graph_audit_log` rows | `cfg.tenant` | reads and edits the deployment tenant's graph |
| `/graph/vocab` writes | none (`relationship_vocab` has no tenant) | edits the vocabulary every tenant shares |
| ingestion `/run/git`, the CLI, `re-extract` | `cfg.tenant` | writes into the deployment tenant; `/runs/recent` lists every tenant's runs |
| OPA input | caller's tenant sent, never checked | no policy-level backstop |
| child tables (`concept_source`, `relationship_evidence`, `entity_graph_state`, `relationship_edge` concept links, `entity.parent_entity_id`) | no tenant in their foreign keys | the database would accept a row linking two tenants |
| Valkey | admin UI sessions only, keyed by a random session ID | no tenant data; unaffected |
| any tenant value in a token | accepted as-is | a typo silently creates an empty tenant, and metrics labels are unbounded |

So enabling the tenant claim today gives every tenant's admin the deployment tenant's catalogue and graph. This change makes the caller's tenant the only tenant any request can touch, and proves it with tests.

## What Changes

This is the first slice of the item: an airtight boundary on every existing store and route. Tenant administration beyond a configured list, and Postgres row-level security, are split into new roadmap items (design D9).

- **A configured tenant list.** New `tenancy.tenants` setting (default: the one `tenant`). A token whose tenant is not on the list is refused with `403 tenant_unknown` before any route runs. Tenant names are validated at start-up.
- **One tenant source per request.** Every pipeline and ingestion route takes its tenant from the caller's resolved identity through one helper, `security.tenant_of(request)`. `cfg.tenant` stays only as the tenant for the stub identity, API keys and the CLI default. A unit test fails if a route module reads `cfg.tenant`.
- **Catalogue and admin routes.** `/entities`, entity detail and chunks, tombstone and `/search/vector` use the caller's tenant. Another tenant's entity gets the same `404` as a missing one.
- **Qdrant.** Every search (retrieval's dense leg and `/search/vector`) carries a `tenant` payload filter, backed by a keyword payload index created with each collection and added to existing ones at start-up.
- **Graph.** Every `/graph` route, the graph entitlement helper and graph audit rows use the caller's tenant. The shared relationship vocabulary stays deployment-wide; only callers in the deployment tenant may change it (`403 vocab_deployment_only` otherwise).
- **Ingestion.** HTTP-triggered runs write into the caller's tenant; the CLI and `re-extract` gain `--tenant` (default `cfg.tenant`, must be on the list). `/runs/recent` lists only the caller's tenant's runs.
- **Database backstop.** New `infra/postgres/init/170_tenant_keys.sql` adds `(tenant, id)` unique keys and tenant-carrying composite foreign keys to every child table, so a cross-tenant link is rejected by Postgres.
- **Policy backstop.** Each OPA entitlement candidate carries its `tenant`; a new first reason, `tenant_mismatch`, denies any candidate whose tenant is missing or differs from the principal's.
- **Proof.** A two-tenant pytest suite per store, OPA tests, and smoke and e2e checks with a second tenant (`acme`) in the bundled Keycloak realm show that no route returns, counts, changes or audits across tenants.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `identity-access`: the tenant list, `403 tenant_unknown`, tenant name validation, and the per-request tenant source.
- `catalog-store`: tenant-scoped admin routes, missing-equals-other-tenant responses, and the composite tenant keys.
- `vector-index`: the tenant payload filter and index on every search.
- `entitlement-audit`: the `tenant_mismatch` policy reason and tenant on every audit row from the caller.
- `knowledge-graph`: tenant-scoped graph routes, the deployment-only vocabulary writes, and composite keys on graph child tables.
- `ingestion`: the run's tenant from the caller or `--tenant`, and tenant-scoped run history.
- `smoke-testing`: the cross-tenant assertions.

## Impact

- **Config:** `opencg_shared/config.py` gains `TenancyCfg` (`tenants`); `opencg.yaml` and `.env.example` document `OPENCG__TENANCY__TENANTS`.
- **Shared auth:** `opencg_shared/auth.py` refuses unknown tenants; `security.tenant_of` in the pipeline and ingestion.
- **Pipeline:** `admin_routes.py`, `graph/routes.py`, `graph/entitlement.py`, `stages/entitle.py`, `storage/vector.py`, `app.py` (the tenant helper; `/readyz` keeps reporting the deployment tenant, design D10).
- **Ingestion:** `server.py`, `pipeline_runner.py`, `reextract.py`, `runs.py`, `cli.py`.
- **Database:** `170_tenant_keys.sql`, idempotent; existing stacks run `make db-apply SQL=170_tenant_keys.sql`, and `/readyz` names it until they do.
- **Policy:** `entitlement.rego` and its tests; `make opa-revision`.
- **Keycloak (dev/test only):** a `tenant` user attribute and mapper, alice/bob/carol in `default`, a new `dave` admin and a smoke service account in `acme`; the oidc overlay sets `OPENCG__AUTH__OIDC__TENANT_CLAIM=tenant`.
- **Admin UI:** `lib/auth/claims.ts` maps the tenant claim; the sidebar and the vectors page show the signed-in caller's tenant instead of `/readyz`'s deployment tenant. No other UI change.
- **MCP server:** no change; it forwards the caller's token, and the pipeline enforces the boundary.
- **Docs:** `docs/OPERATIONS.md` (tenants, the migration, ingesting for a tenant), `docs/ARCHITECTURE.md`, `docs/API.md` (`tenant_unknown`, `vocab_deployment_only`), `SECURITY.md`, README feature status, `CHANGELOG.md`.
- **Neighbours:** consistent with #47 and #51, which already scope by `security.auth_of(request).identity.tenant` and answer another tenant's row as missing. Whichever of #47, #51 or this change lands second switches those call sites to `security.tenant_of`. `add-document-links` and `add-graph-enriched-retrieval` inherit the tenant from the graph helper. New roadmap items: `add-tenant-administration`, `add-tenant-row-security`.
