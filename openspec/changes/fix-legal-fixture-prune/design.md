# Design: fix-legal-fixture-prune

## Context

`isolate-smoke-fixtures` prunes earlier fixture copies through the pipeline API so each tombstone is audited and rechecked for ownership where it is made. `add-graph-entitlement` made graph writes judge the caller's entitlement: a hidden concept or edge is a `404`, like a missing one. No smoke identity is both `admin` (needed for `graph.write`) and `legal`, and smoke relies on `opencg-smoke` *not* seeing `confidential:legal` content and on `opencg-smoke-legal` being refused admin writes.

## Decisions

### D1. A dedicated prune identity

`opencg-smoke-prune` gets `admin`, `reader` and `legal`, so it can write every fixture classification the suites create. The existing accounts keep their roles, so every smoke and e2e assertion about who sees what is unchanged. It is a client-credentials service account like the others, enabled only in `dev`/`test` (`${OPENCG_KEYCLOAK_TEST_CLIENTS_ENABLED}`), with no secret in the realm file.

*Alternatives:* give `opencg-smoke` the `legal` role (breaks the entitlement checks smoke makes as that identity); give `opencg-smoke-legal` `admin` (breaks smoke's check that it is refused a kind promotion).

### D2. The secret is optional

Keycloak imports the realm only on a new database, and the entrypoint refuses to start in `dev`/`test` when a required secret is missing. A required new secret would stop every existing stack whose `.env.keycloak` came from the old example. So the entrypoint requires only the existing names; when `OPENCG__SMOKE_PRUNE__CLIENT_SECRET` is unset it exports a random value, as production mode does for every smoke client, so the client can't be used with a known secret. The prune then falls back (D3, D4).

### D3. Which identity the prune uses

In oidc mode the prune asks for a token for `opencg-smoke-prune`. If that fails (secret unset, or a realm without the client), it uses `opencg-smoke` and prints one line saying so. `none` mode sends no token, as today.

### D4. A direct tombstone for what the API still hides

After a batch of graph `DELETE`s, every `404` is collected instead of stopping the prune. For those IDs, the prune runs `prune.py graph-direct` inside the pipeline container, which calls `GraphStore.transition_concept` / `transition_edge` with `state = "tombstoned"`. That is the method the API route calls after its entitlement check, so the state change, the `graph_audit_log` row and the AGE mirror update are identical; only the entitlement check is skipped. The actor is `opencg-smoke-prune (direct)` so audit readers can tell these rows apart. A row that no longer exists returns nothing and isn't counted.

The IDs come from the ownership query the prune ran just before the batch (`_prune_owned_sql`), so the fallback never reaches beyond what a fixture copy provably owns. Entities don't use it: entity tombstones aren't entitlement-checked, and a `404` there still stops the prune.

*Alternative:* plain SQL `UPDATE` plus an audit `INSERT` from `psql`. Rejected: it would duplicate the store's audit row format and skip the graph mirror update.

## Risks

- A stack whose realm predates the client always takes the fallback until `make down-v`. That is correct, just quieter: the prune prints which identity it used.
- The fallback skips entitlement by design. It is reachable only from the smoke tooling, which already has database access through `docker compose exec`.
