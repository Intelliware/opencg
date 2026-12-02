## Why

Roadmap item `restrict-dynamic-client-registration` (Now band, a security follow-up from `add-identity-and-opa` task 15.9). The bundled Keycloak's `opencg` realm allows anonymous dynamic client registration (DCR) in every environment. Its only limits are a Trusted Hosts policy that checks the client's redirect URIs (`localhost`, `127.0.0.1`, `host.docker.internal`), not where the request comes from, and a cap of 200 clients. In `staging` and `production` Keycloak sits behind the operator's TLS proxy at a public URL, because browsers and claude.ai must reach it to sign in. So anyone who can reach that URL can register OAuth clients until the cap is hit. A client with no redirect URIs passes the URI check, and with the client-credentials grant it gets tokens that carry audience `opencg`: openCG authenticates it as a principal with no roles, and OPA then denies its requests. Nothing leaks today, but an outsider can mint accepted tokens, fill the access audit log with denials, and fill the realm up to the cap. Self-registration exists so that MCP clients on a developer's machine work with no set-up; a shared deployment doesn't need it.

This change is not a benchmark improvement. It is in the Now band because the benchmark and the comparison demo are meant to be run by banks on their own stacks, and a bundled IdP that accepts anonymous registrations is an avoidable finding in their security review.

## What Changes

- **Anonymous DCR is off in `staging` and `production`.** The Keycloak entrypoint already picks dev or production behaviour from `OPENCG__ENVIRONMENT` (unset means `production`). It now also sets the realm's anonymous Max Clients Limit through an import placeholder: 200 in `dev` and `test`, as today, and 0 in `staging` and `production`, which rejects every anonymous registration request.
- **`dev` and `test` are unchanged.** Claude Code, Cursor and other MCP clients on `localhost` still register themselves, so the quickstart and the smoke and e2e suites keep working.
- **Authenticated registration is unchanged.** An administrator can still create clients in the Keycloak admin console, with `kcadm.sh`, or with an initial access token.
- **Smoke proves the dev policy:** a registration with a `localhost` redirect URI succeeds (the client is then deleted), and one with a non-local redirect URI is refused.
- **A by-hand check proves the production policy:** `make idp-prod-check` starts a throwaway Keycloak with `OPENCG__ENVIRONMENT=production` in its own compose project and confirms that an anonymous registration is refused.
- **Documentation:**
  - `docs/OPERATIONS.md` gains a section on registering MCP clients when self-registration is off: a public client with PKCE for Claude Code and Cursor, and one for claude.ai's custom connector. It also explains how to turn anonymous registration off in a realm imported before this change, because Keycloak imports the realm only once.
  - `docs/MCP.md` says self-registration works with the bundled Keycloak only in `dev` and `test`, and shows `claude mcp add --client-id` for a pre-registered client.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `identity-access`: adds one requirement, anonymous client registration by environment. The capability is still in flight in `add-identity-and-opa`, which is shipped but not archived, so the delta adds a requirement instead of modifying that change's "Development realm clients" requirement, which stays true for `dev` and `test`. This change archives after `add-identity-and-opa`.

## Impact

- **Code and configuration:**
  - `infra/keycloak/realm-opencg.json`: the anonymous Max Clients Limit becomes a placeholder;
  - `infra/keycloak/entrypoint.sh`: sets that placeholder per environment and logs whether anonymous registration is on;
  - `tests/smoke/run.sh` (and `lib.sh`): two registration assertions in `oidc` mode;
  - new `tests/smoke/idp-prod-check.sh` and a `make idp-prod-check` target;
  - `docs/OPERATIONS.md`, `docs/MCP.md`, `CHANGELOG.md`.
- **No new operator settings** and no change to the services, OPA or the admin UI.
- **Existing deployments:** a realm imported before this change keeps a limit of 200. Operators of `staging` and `production` stacks apply the documented one-time step. The release notes say so.
- **Benchmark:** none. The benchmark arms run in `dev` or `test`, where registration is unchanged.
- **Roadmap neighbours:**
  - `split-keycloak-env` also edits the Keycloak service and its documentation, but moves secrets only. Whichever lands second rebases; neither depends on the other.
  - `add-identity-and-opa` must archive first, so that `identity-access` has a baseline to add this requirement to.
  - `isolate-smoke-fixtures` is unaffected: the smoke's registered client is deleted in the same step, so repeated runs never approach the dev cap.
