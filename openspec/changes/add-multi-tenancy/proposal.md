Status: approved for implementation under the owner's instruction to execute the whole roadmap; the owner's final approval is the merge of this PR.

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

- **A configured tenant list.** New `tenancy.tenants` setting (default: the one `tenant`). A caller whose tenant is not on the list is refused with `403 tenant_unknown` and an access audit deny row before any route runs. Tenant names are validated at start-up.
- **One tenant source per request.** Every pipeline and ingestion route takes its tenant from the caller's resolved identity through one helper, `security.tenant_of(request)`. `cfg.tenant` stays only as the tenant for the stub identity, API keys, the CLI default, vocabulary writes, start-up and `/readyz`. A unit test fails if a route handler reads `cfg.tenant` for data. In `none` mode, the identity `/retrieve` accepts in its body is held to the tenant list too.
- **Catalogue and admin routes.** `/entities`, entity detail and chunks, tombstone and `/search/vector` use the caller's tenant. Another tenant's entity gets the same `404` (and the same absence of an audit row) as a missing one.
- **Qdrant.** Every search (retrieval's dense leg and `/search/vector`) carries a `tenant` payload filter, backed by a keyword payload index created with each collection and added to existing ones at start-up. A caller filter on `tenant` gets `422`. Dense hits from another tenant (expected never) are dropped and counted in `opencg_wrong_tenant_hits_total`.
- **Graph.** Every `/graph` route, the graph entitlement helper and graph audit rows use the caller's tenant. The shared relationship vocabulary stays deployment-wide; only callers in the deployment tenant may change it (`403 vocab_deployment_only` from the auth guard, before OPA, otherwise).
- **Ingestion.** HTTP-triggered runs write into the caller's tenant; the CLI and `re-extract` gain `--tenant` (default `cfg.tenant`, must be on the list). `/runs/recent` lists only the caller's tenant's runs.
- **Database backstop.** New `infra/postgres/init/170_tenant_keys.sql` adds `(tenant, id)` unique keys and tenant-carrying composite foreign keys to every child table, so a cross-tenant link is rejected by Postgres. Reads stay scoped by the application alone until `add-tenant-row-security`.
- **Policy backstop.** Each OPA entitlement candidate carries its database row's `tenant`, plumbed through the retrieval and graph candidate types; a new first reason, `tenant_mismatch`, denies any candidate whose tenant is missing or differs from the principal's.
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
- `admin-ui`: the signed-in caller's tenant in the sidebar and on the vectors page.

## Impact

- **Config:** `opencg_shared/config.py` gains `TenancyCfg` (`tenants`); `opencg.yaml` and `.env.example` document `OPENCG__TENANCY__TENANTS`.
- **Shared auth:** the shared guard (`security.make_guard`) refuses unknown tenants and non-deployment vocabulary writes; `security.tenant_of` in the pipeline and ingestion.
- **Pipeline:** `admin_routes.py`, `graph/routes.py`, `graph/entitlement.py`, `graph/extract.py`, `policy.py`, `stages/entitle.py`, `stages/hybrid_retrieval.py`, `storage/catalog.py`, `storage/graph.py`, `storage/vector.py`, `opencg_shared/metrics.py`, `app.py` (the tenant helper; `/readyz` keeps reporting the deployment tenant, design D10).
- **Ingestion:** `server.py`, `pipeline_runner.py`, `reextract.py`, `runs.py`, `cli.py`, `graph_sources.py`, `text_graph_writer.py`, `graph_writer.py`.
- **Database:** `170_tenant_keys.sql`, idempotent; existing stacks run `make db-apply SQL=170_tenant_keys.sql`, and `/readyz` names it until they do.
- **Policy:** `entitlement.rego` and its tests; `make opa-revision`.
- **Keycloak (dev/test only):** a `tenant` user attribute and access-token mapper, alice/bob/carol and the three existing smoke service accounts (`service-account-opencg-smoke`, `service-account-opencg-smoke-reader`, `service-account-opencg-smoke-legal`) in `default`, plus a new `dave` admin and a smoke service account in `acme`, with their secret/password env vars wired in `infra/keycloak/entrypoint.sh`, `infra/compose/docker-compose.yml`, `.env.example` (and `.env.keycloak.example` on rebase onto `split-keycloak-env`), and `tests/smoke/lib.sh`; the oidc overlay sets `OPENCG__AUTH__OIDC__TENANT_CLAIM=tenant` in the shared env anchor (the MCP server enforces the tenant claim on incoming tokens via `mapClaims`, while ignoring `OPENCG__TENANCY__TENANTS`).
- **Admin UI:** `lib/auth/config.ts`, `lib/auth/session.ts`, `lib/auth/claims.ts`, `app/layout.tsx`, `components/Sidebar.tsx`/`UserBadge.tsx`, and `app/vectors/page.tsx` map and display the signed-in caller's tenant (falling back to `/readyz`'s deployment tenant in `none` mode). No other UI change.
- **MCP server:** no code change; its existing `mapClaims` enforces `OPENCG__AUTH__OIDC__TENANT_CLAIM` (rejecting tokens missing the claim as `token_invalid`), it ignores `OPENCG__TENANCY__TENANTS`, and it forwards the caller's token so the pipeline enforces the tenant list and data boundary.
- **Docs:** `docs/OPERATIONS.md` (tenants, the migration, ingesting for a tenant), `docs/ARCHITECTURE.md`, `docs/API.md` (`tenant_unknown`, `vocab_deployment_only`), `SECURITY.md`, README feature status, `CHANGELOG.md`.
- **Neighbours:** consistent with #47 and #51, which already scope by `security.auth_of(request).identity.tenant` and answer another tenant's row as missing. Whichever of #47, #51 or this change lands second switches those call sites to `security.tenant_of`. `add-document-links` and `add-graph-enriched-retrieval` inherit the tenant from the graph helper. New roadmap items: `add-tenant-administration`, `add-tenant-row-security`.
