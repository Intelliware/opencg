## 0. Roadmap

- [x] 0.1 Set `restrict-dynamic-client-registration` in `ROADMAP.md` to `proposed`, with Owner `emphilip`
- [ ] 0.2 On approval, set it to `in-progress`

## 1. Confirm Keycloak behaviour (spike, no commits)

- [ ] 1.1 On a throwaway Keycloak 26.8.1-1 realm, confirm that the anonymous Max Clients Limit accepts `0` at import, in the admin console and through `kcadm.sh update components/<id>`, and that with `0` every anonymous registration gets `403`, including one with no URIs and the `client_credentials` grant, with the client count unchanged. If `0` is refused anywhere, use `1` throughout (design D2) and record which value was used here
- [ ] 1.2 Confirm that admin API registration and initial-access-token registration are unaffected by the anonymous limit
- [ ] 1.3 Confirm the anonymous registration endpoint and request body, the registration access token's `DELETE` call the smoke will use, and that discovery still advertises `registration_endpoint`
- [ ] 1.4 Confirm that a client created in the admin console defaults to full scope allowed, and that turning it off leaves `roles` as `["reader"]` for `bob`

## 2. Realm and entrypoint

- [ ] 2.1 `infra/keycloak/realm-opencg.json`: set the anonymous "Max Clients Limit" `max-clients` to `${OPENCG_KEYCLOAK_DCR_MAX_CLIENTS}`. Leave the other anonymous and authenticated policies unchanged
- [ ] 2.2 `infra/keycloak/entrypoint.sh`: export `OPENCG_KEYCLOAK_DCR_MAX_CLIENTS=200` in `dev`/`test` and `0` (or the value from 1.1) in `staging`/`production`, next to `OPENCG_KEYCLOAK_TEST_CLIENTS_ENABLED`. Log what the import sets and that it applies on first import only, for example `realm import sets anonymous client registration off (applies on first import only; an existing realm keeps its stored policy, see docs/OPERATIONS.md)`, or `on (localhost URIs only, max 200 clients)` in `dev`/`test`. Update the header comment
- [ ] 2.3 Confirm the secret scan over `infra/keycloak/` still finds nothing

## 3. Checks

- [ ] 3.1 Smoke (`oidc` mode, `OPENCG__ENVIRONMENT=dev` as in `.env.example` and CI): register an anonymous client with redirect URI `http://localhost:33418/callback` and expect `201`, then delete it with its registration access token; register one with `https://registration-check.invalid/cb` and expect `403`. Helpers in `tests/smoke/lib.sh`; skipped in `none` mode like the other IdP steps
- [ ] 3.2 `tests/smoke/idp-prod-check.sh` and `make idp-prod-check` (design D5):
  - write a fresh mode-600 env file in a temporary directory with generated secrets and no `dev-only-*` values, and remove it on exit;
  - run compose with the host's `OPENCG__*` and `KC_*` variables removed from its environment, its own project name and volumes, and free host ports via `OPENCG__POSTGRES__HOST_PORT` and `OPENCG__KEYCLOAK__HOST_PORT`;
  - run once with `OPENCG__ENVIRONMENT=production` and once with no `OPENCG__ENVIRONMENT` line, each on fresh volumes;
  - in each run, assert: the entrypoint's log line; `403` for an anonymous `localhost` redirect URI and for an anonymous no-URI client-credentials request; the realm's client count (admin API) unchanged after both; `201` for an admin API public client; `201` for a registration with an initial access token;
  - always remove the project and its volumes, also on failure
- [ ] 3.3 Prove the checks fail: run 3.2 with the limit temporarily at `200` and confirm it goes red, then revert and confirm green. Run it with the dev stack up, to show the ports and env file don't collide
- [ ] 3.4 Keycloak bump step, so Dependabot's weekly compose bumps get it:
  - a comment by the pinned image in `infra/compose/docker-compose.yml` saying to run `make idp-prod-check` when bumping it;
  - the same step in `CONTRIBUTING.md`, where contributor procedures live;
  - a "Common gotchas" line in `AGENTS.md` and its three mirrors (`CLAUDE.md`, `.cursor/rules/opencg.mdc`, `.github/copilot-instructions.md`), then `make check-agent-guides`

## 4. Documentation

- [ ] 4.1 `docs/OPERATIONS.md`, "Using the bundled Keycloak": a bullet saying anonymous client registration is on only in realms imported for `dev`/`test`. A new subsection with numbered steps to register MCP clients by hand (design D4): a public client with PKCE `S256` for Claude Code and Cursor, a confidential client with a secret for claude.ai, full scope allowed turned off, and the redirect URIs. Check Claude Code's `--client-id`/`--callback-port` flags, Cursor's support for a fixed client ID and its callback, and claude.ai's connector callback URL and client ID/secret fields against their current documentation; if Cursor can't take a client ID, say so. Success looks like the client listing openCG's tools
- [ ] 4.2 `docs/OPERATIONS.md`, troubleshooting: a `403` from the registration endpoint during MCP sign-in means anonymous registration is off and the client needs a pre-registered client ID (Keycloak still advertises the endpoint for authenticated registration)
- [ ] 4.3 `docs/OPERATIONS.md`: the one-time step for realms imported before this change (design D3): the admin console path, and a command copy-pasteable from the repository root with `docker compose -f infra/compose/docker-compose.yml --env-file .env exec keycloak /opt/keycloak/bin/kcadm.sh …`, using only `kcadm.sh` and the image's shell tools (no `jq` or `python3`). Note that it signs in as the bootstrap admin and what to substitute if that account was replaced. End with how to check it worked (an anonymous registration gets `403`)
- [ ] 4.4 `docs/OPERATIONS.md`, "Connecting your own IdP" step 3: one sentence advising operators to restrict anonymous registration in their own IdP's policies. Mention blocking the registration endpoint at a proxy only with the caveat that it also blocks initial-access-token registration and client self-updates
- [ ] 4.5 `docs/MCP.md`, "Signed-in mode": self-registration with the bundled Keycloak only in `dev`/`test`; otherwise `claude mcp add --client-id … --callback-port …`, with a link to the OPERATIONS steps and the `403` note. "Connect from claude.ai": with the bundled Keycloak, claude.ai needs a pre-registered confidential client in every environment, because its callback is not a local URI; link to the steps
- [ ] 4.6 `SECURITY.md`, "Bundled Keycloak" row: anonymous client registration is on only in realms imported for `dev`/`test`, and existing realms need the one-time step
- [ ] 4.7 `CHANGELOG.md`: the behaviour change and the one-time step for existing `staging`/`production` realms
- [ ] 4.8 `make check-docs`

## 5. Verification

- [ ] 5.1 `openspec validate restrict-dynamic-client-registration --strict`
- [ ] 5.2 `make ci-static`
- [ ] 5.3 `make smoke` and `make e2e` against the live stack (`oidc` mode, `OPENCG__ENVIRONMENT=dev`)
- [ ] 5.4 `make idp-prod-check`
- [ ] 5.5 By hand on a `production` stack: create a Claude Code client with the documented steps, sign in with `claude mcp add --client-id`, list tools, and check the token's `roles` claim. Then apply the one-time step (4.3) to a realm imported before this change and confirm an anonymous registration gets `403`

## 6. Ship

- [ ] 6.1 Commit, push and open the pull request
- [ ] 6.2 After `add-identity-and-opa` is archived (its `identity-access` baseline must exist), run `openspec archive restrict-dynamic-client-registration` and delete the item from `ROADMAP.md` in the same pull request
