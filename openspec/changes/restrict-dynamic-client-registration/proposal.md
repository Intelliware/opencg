Roadmap item: [`restrict-dynamic-client-registration`](../../../ROADMAP.md#restrict-dynamic-client-registration)

## Why

Roadmap item `restrict-dynamic-client-registration` (Now band, a security follow-up from `add-identity-and-opa` task 15.9). The bundled Keycloak's `opencg` realm allows anonymous dynamic client registration (DCR) in every environment. Its only limits are a Trusted Hosts policy that checks the client's declared URIs (`localhost`, `127.0.0.1`, `host.docker.internal`), not where the request comes from, and a refusal once the realm holds 200 clients. In `staging` and `production` Keycloak sits behind the operator's TLS proxy at a public URL, because browsers and claude.ai must reach it to sign in. So anyone who can reach that URL can register OAuth clients until the cap is hit. A client with no URIs passes the URI check, and with the client-credentials grant it gets a service account that can mint tokens. (The spike found those tokens lack audience `opencg`, because Keycloak applies the `opencg` client scope only to subjects holding one of its roles, so openCG rejects them at authentication; design.md, Context.) Nothing leaks today, but an outsider can fill the realm with unvetted clients up to the cap, on any of Keycloak's three registration endpoints (OpenID Connect, native and SAML), and those clients stay active, able to update themselves, until someone deletes them. Self-registration exists so that MCP clients on a developer's machine work with no set-up; a shared deployment doesn't need it.

This change is not a benchmark improvement. It is in the Now band because the benchmark and the comparison demo are meant to be run by banks on their own stacks, and a bundled IdP that accepts anonymous registrations is an avoidable finding in their security review.

## What Changes

- **Anonymous DCR is off in new `staging` and `production` realms.** The Keycloak entrypoint already picks dev or production behaviour from `OPENCG__ENVIRONMENT` (unset means `production`). It now also sets the realm's anonymous Max Clients Limit through an import placeholder: 200 in `dev` and `test`, as today, and 0 in `staging` and `production`, which refuses every anonymous registration request. Keycloak imports the realm only into an empty database, so this applies to realms imported after the change; an existing realm keeps its stored policy until an operator applies the documented one-time step.
- **`dev` and `test` are unchanged.** Claude Code, Cursor and other MCP clients on `localhost` still register themselves, so the quickstart and the smoke and e2e suites keep working.
- **Authenticated registration is unchanged.** An administrator can still create clients in the Keycloak admin console, with `kcadm.sh`, or with an initial access token.
- **Smoke proves the dev policy:** a registration with a `localhost` redirect URI succeeds (the client is then deleted), and one with a non-local redirect URI is refused.
- **A production check, by hand and in CI:** `make idp-prod-check` starts a throwaway Postgres and Keycloak in its own compose projects, with their own ports and a generated env file, for `OPENCG__ENVIRONMENT=production` and for an unset environment. It checks that anonymous registrations on all three of Keycloak's registration endpoints are refused and create no client, that the entrypoint logs the setting, and that administrator and initial-access-token registration still work. A path-filtered CI job runs it on pull requests that touch Keycloak, including Dependabot's image bumps.
- **`make idp-restrict-registration`** applies the one-time fix to an existing realm and lists the clients that aren't expected, for the operator to review.
- **Documentation:**
  - `docs/OPERATIONS.md` gains a section on registering MCP clients when self-registration is off: a public client for Claude Code (and Cursor, where its version accepts a client ID), a confidential client for claude.ai's custom connector and Claude Desktop's connectors, all with standard flow only, PKCE `S256` and full scope off. It explains that a `403` during MCP sign-in means a client ID is needed, and how to turn anonymous registration off in a realm imported before this change and remove clients registered while it was on. A realm imported in `dev` and switched to production must be recreated instead. "Connecting your own IdP" recommends pre-registered MCP clients instead of presenting open registration as the norm.
  - `docs/MCP.md` says self-registration works with the bundled Keycloak only in `dev` and `test`, shows `claude mcp add --client-id`, and updates "Connect from claude.ai", which needs a pre-registered client with the bundled Keycloak in every environment.
  - `SECURITY.md`'s "Bundled Keycloak" row and `CHANGELOG.md` note the restriction.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `identity-access`: adds six requirements: anonymous client registration only in dev and test (on all three of Keycloak's registration endpoints); registration setting applies at first import and is logged; development registration limits; administrators register clients in every environment; MCP client registration is documented; existing realm remediation is documented. The capability is still in flight in `add-identity-and-opa`, which is shipped but not archived, so the delta can only add requirements for now. That change's "Development realm clients" requirement says, as written: "The committed `opencg` realm SHALL define … anonymous dynamic client registration limited to trusted local hosts." It names no environment (only its scenario uses the dev realm), so once in the baseline it would contradict the first requirement above. Once `add-identity-and-opa` archives and its requirement is in the baseline, this change adds a MODIFIED delta that limits that clause to realms imported for `dev` and `test`, before it archives (tasks 6.2 and 6.3).

## Impact

- **Code and configuration:**
  - `infra/keycloak/realm-opencg.json`: the anonymous Max Clients Limit becomes a placeholder;
  - `infra/keycloak/entrypoint.sh`: sets that placeholder per environment and logs what the realm import will set;
  - `tests/smoke/run.sh` (and `lib.sh`): two registration assertions in `oidc` mode;
  - new `tests/smoke/idp-prod-check.sh`, with an `idp-prod-check` target in `Makefile`, and its path-filtered workflow `.github/workflows/idp-prod-check.yml`;
  - new `infra/keycloak/restrict-registration.sh`, run inside the container by the `idp-restrict-registration` target in `Makefile`;
  - unit tests in `scripts/tests/test_restrict_dynamic_client_registration.py`;
  - a comment by the pinned Keycloak image in `infra/compose/docker-compose.yml`, the Keycloak bump step in `CONTRIBUTING.md`, and a gotcha line in `AGENTS.md` and its three mirrors (`CLAUDE.md`, `.cursor/rules/opencg.mdc`, `.github/copilot-instructions.md`);
  - `docs/OPERATIONS.md`, `docs/MCP.md`, `SECURITY.md`, `CHANGELOG.md`.
- **No new operator settings** and no change to the services, OPA or the admin UI.
- **Existing deployments:** a realm imported before this change keeps a limit of 200, and any client registered anonymously while it was exposed stays active. Operators of `staging` and `production` stacks apply the documented one-time step: set the limit to 0, then review the realm's clients and delete unexpected ones. The release notes say so.
- **Benchmark:** none. The benchmark arms run in `dev`, where registration is unchanged.
- **Roadmap neighbours:**
  - `split-keycloak-env` also edits the Keycloak service and its documentation, but moves secrets only. The build order put this change second, so it is rebased onto it (draft PR #17); design.md, "Implementation record", lists what the split changed here. `idp-prod-check.sh` writes its own `.env`/`.env.keycloak` pair.
  - `add-identity-and-opa` must archive first, so that `identity-access` has a baseline to add these requirements to.
  - `isolate-smoke-fixtures` is unaffected: the smoke's registered client is deleted in the same step, so repeated runs never approach the dev cap.
