# fix-legal-fixture-prune

Status: approved by the owner on 2026-12-12 ("go with 1, then 2"): a dedicated prune service account first, and a direct tombstone through the graph store for what the API still can't reach.

## Why

Roadmap item `fix-legal-fixture-prune` (Now band, beside `isolate-smoke-fixtures`, whose prune it fixes). Smoke and e2e start by pruning earlier fixture copies (`tests/smoke/lib.sh` `fixture_prune`). The prune tombstones each copy's stub concepts and edges with `DELETE /graph/concepts/{id}` and `DELETE /graph/edges/{id}` as `opencg-smoke` (`admin`, `reader`). Since `add-graph-entitlement`, a graph item that only `confidential:legal` documents support is hidden from that identity, and a write on a hidden item answers the missing-item `404` (that change's design D7). The e2e suite ingests a `confidential:legal` copy in oidc mode, so the next prune on that stack stops with `HTTP 404 edge not found`, and the run fails in setup.

Found while deploying `development` locally: smoke passed on a fresh database, e2e then failed in setup, and e2e passed only after a volume reset. CI's `stack` job runs smoke, then e2e, on one stack, so the `development` → `main` pull request would fail the same way.

This is test infrastructure. It changes no retrieval, entitlement or admin behaviour; the 404 for a hidden item is correct and stays.

## What Changes

- **A prune service account.** The `opencg` realm gains `opencg-smoke-prune` (`admin`, `reader`, `legal`), enabled only in `dev` and `test` like the other smoke clients. Its secret is `OPENCG__SMOKE_PRUNE__CLIENT_SECRET` in `.env.keycloak.example`. It is optional: when it isn't set, the Keycloak entrypoint gives the client a random secret, so an older `.env.keycloak` still starts Keycloak, and nothing can use the client.
- **The prune uses it.** In oidc mode the prune tombstones as `opencg-smoke-prune`. When no token can be had for it (an older `.env.keycloak`, or a realm imported before the client existed), it uses `opencg-smoke` as today and says so.
- **A direct fallback for hidden graph items.** When `DELETE /graph/...` still answers `404` for an item the prune just selected, the prune tombstones that item inside the pipeline container through `GraphStore.transition_concept` / `transition_edge`, the same code the API calls: the same state change, `graph_audit_log` row and graph mirror update. The actor is `opencg-smoke-prune (direct)` and the reason the prune's own. Entities never take this path.
- **Keycloak-only secret lists gain the new name**: the services' refusal lists, the restrict-registration script's expected clients, the compose Keycloak environment, and `docs/OPERATIONS.md`.

## Capabilities

- **smoke-testing**: ADDED "Fixture prune reaches every classification" and "Direct tombstone for hidden fixture graph items".
- **identity-access**: ADDED "Fixture prune service account".

## Impact

- `infra/keycloak/realm-opencg.json`, `infra/keycloak/entrypoint.sh`, `infra/keycloak/restrict-registration.sh`, `infra/compose/docker-compose.yml`, `.env.keycloak.example`.
- `packages/shared-py/src/opencg_shared/auth.py`, `services/admin-ui/src/lib/auth/config.ts`, `services/mcp-server/src/config.ts` (Keycloak-only names).
- `tests/smoke/lib.sh`, `tests/smoke/prune.py`, script tests.
- `docs/OPERATIONS.md`, `CHANGELOG.md`.
- An existing stack keeps its realm until `make down-v`, so it uses the fallback until then.
