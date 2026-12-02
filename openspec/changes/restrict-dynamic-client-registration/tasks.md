## 0. Roadmap

- [x] 0.1 Set `restrict-dynamic-client-registration` in `ROADMAP.md` to `proposed`, with Owner `emphilip`
- [ ] 0.2 On approval, set it to `in-progress`

## 1. Confirm Keycloak behaviour (spike, no commits)

- [ ] 1.1 On a throwaway Keycloak 26.8.1-1 realm at the current limit of `200`, send the exact payloads the checks will use and expect `201` for each: a `localhost` redirect URI, and no URIs with the `client_credentials` grant. Confirm the no-URI client can mint a token whose `aud` is `opencg`. Then set the limit to `0` at import, in the admin console, and with `kcadm.sh update components/<id> -r opencg -s 'config.max-clients=["0"]'`, and confirm that each way the same payloads get `403` with the client count unchanged. If `0` is refused anywhere, use `1` throughout (design D2) and record which value was used here
- [ ] 1.2 Confirm that admin API registration and initial-access-token registration are unaffected by the anonymous limit, and that a client registered anonymously before the limit was lowered can still get tokens and update itself with its registration access token (design D3)
- [ ] 1.3 Confirm the anonymous registration endpoint and request body, the registration access token's `DELETE` call (`204`) the smoke will use, and that discovery still advertises `registration_endpoint`
- [ ] 1.4 Confirm, for a client created in the admin console: full scope allowed and direct access grants default to on; PKCE is set on the Advanced tab after saving; with full scope off, `roles` is `["reader"]` for `bob`
- [ ] 1.5 Write and run the D3 one-time command from the repository root against a dev stack: `--profile idp`, `exec -T keycloak sh -c '…'`, a mode-600 temporary `--config` file removed by `trap`, the container's `$KC_BOOTSTRAP_ADMIN_*` variables, lookup by `providerId` `max-clients` and `subType` `anonymous` with `awk`, and `["0"]`. Confirm no `kcadm` config file is left in the container afterwards

## 2. Realm and entrypoint

- [ ] 2.1 `infra/keycloak/realm-opencg.json`: set the anonymous "Max Clients Limit" `max-clients` to `${OPENCG_KEYCLOAK_DCR_MAX_CLIENTS}`. Leave the other anonymous and authenticated policies unchanged
- [ ] 2.2 `infra/keycloak/entrypoint.sh`: export `OPENCG_KEYCLOAK_DCR_MAX_CLIENTS=200` in `dev`/`test` and `0` (or the value from 1.1) in `staging`/`production`, next to `OPENCG_KEYCLOAK_TEST_CLIENTS_ENABLED`. Log what the import sets, in every environment with the same first-import note, for example `realm import sets anonymous client registration off (applies on first import only; an existing realm keeps its stored policy, see docs/OPERATIONS.md)`, and `… on for localhost URIs, max 200 clients (applies on first import only; …)` in `dev`/`test`. Update the header comment
- [ ] 2.3 Confirm the secret scan over `infra/keycloak/` still finds nothing

## 3. Checks

- [ ] 3.1 Smoke (`oidc` mode, `OPENCG__ENVIRONMENT=dev` as in `.env.example` and CI):
  - the Keycloak log shows the `dev` import line from 2.2;
  - an anonymous client with redirect URI `http://localhost:33418/callback` gets `201`; it is deleted with its registration access token, sent from a mode-600 header file as in `tests/smoke/lib.sh`, and the `DELETE` gets `204`;
  - an anonymous client with `https://registration-check.invalid/cb` gets `403` with no `client_id`;
  - helpers in `tests/smoke/lib.sh`; skipped in `none` mode like the other IdP steps
- [ ] 3.2 `tests/smoke/idp-prod-check.sh` and the `Makefile` target `idp-prod-check` (design D5):
  - write a fresh mode-600 env file in a temporary directory with generated secrets and no `dev-only-*` values, and remove it on exit;
  - run compose with the host's `OPENCG__*`, `KC_*` and `COMPOSE_*` variables removed, its own project name and volumes, and free host ports via `OPENCG__POSTGRES__HOST_PORT` and `OPENCG__KEYCLOAK__HOST_PORT`;
  - start only `postgres` and `keycloak`, with `--profile idp` and no `dev` profile (or a minimal override if Compose still reads the `env_file` of inactive services);
  - run once with `OPENCG__ENVIRONMENT=production` and once with no `OPENCG__ENVIRONMENT` line, each on fresh volumes;
  - in each run, assert: the entrypoint's log line; `403` for an anonymous `localhost` redirect URI and for an anonymous no-URI client-credentials request, each sent independently; the realm's client count (admin API) unchanged after both; `201` for an admin API public client with PKCE `S256`, read back with that attribute; `201` for a registration with an initial access token;
  - always remove the project and its volumes, also on failure
- [ ] 3.3 Prove the checks fail and are isolated:
  - run 3.2 with the limit temporarily at `200` and confirm each refusal assertion goes red on its own (both payloads get `201`), then revert and confirm green;
  - run it with the dev stack up, to show the ports and env file don't collide;
  - run it from a fresh clone with no repository-root `.env`, and with `COMPOSE_PROFILES=dev` set in the calling shell
- [ ] 3.4 Keycloak bump step, so Dependabot's weekly compose bumps get it:
  - a comment by the pinned image in `infra/compose/docker-compose.yml` saying to run `make idp-prod-check` when bumping it;
  - the same step in `CONTRIBUTING.md`, where contributor procedures live;
  - a "Common gotchas" line in `AGENTS.md` and its three mirrors (`CLAUDE.md`, `.cursor/rules/opencg.mdc`, `.github/copilot-instructions.md`), then `make check-agent-guides`

## 4. Documentation

- [ ] 4.1 `docs/OPERATIONS.md`, "Using the bundled Keycloak": a bullet saying anonymous client registration is on only in realms imported for `dev`/`test`. A new subsection with numbered steps to register MCP clients by hand (design D4):
  - a public client for Claude Code and Cursor, a confidential client with a secret for claude.ai and Claude Desktop's connectors;
  - direct access grants off, standard flow only;
  - PKCE `S256` on the Advanced tab after saving;
  - full scope allowed off, and a note that any added confidential domain role must also be mapped into the `opencg` client scope;
  - the redirect URIs.

  Check Claude Code's `--client-id`/`--callback-port` flags, Cursor's support for a fixed client ID and its callback, claude.ai's connector callback URL and client ID/secret fields, and whether a Claude Desktop config-file entry (through `mcp-remote` or similar) can take a fixed client ID, against their current documentation. Say so for any client that can't. Success looks like the client listing openCG's tools
- [ ] 4.2 `docs/OPERATIONS.md`, troubleshooting: a `403` from the registration endpoint during MCP sign-in means anonymous registration is off and the client needs a pre-registered client ID (Keycloak still advertises the endpoint for authenticated registration)
- [ ] 4.3 `docs/OPERATIONS.md`: the one-time step for realms imported before this change (design D3):
  - the admin console path;
  - the command from 1.5, copy-pasteable from the repository root;
  - a note that it uses the container's bootstrap admin, and what to substitute if that account was replaced;
  - how to check it worked (an anonymous registration gets `403`);
  - the client review: list the realm's clients, name Keycloak's built-in client IDs, `opencg-admin-ui` and the disabled `opencg-smoke*` clients, and delete any other client the operator didn't register on purpose
- [ ] 4.4 `docs/OPERATIONS.md`:
  - "Connecting your own IdP" step 3: reword so that pre-registering one client per MCP client type is the recommended path for a shared deployment, and an IdP's anonymous registration is used only with restricted anonymous policies. Mention blocking the registration endpoint at a proxy only with the caveat that it also blocks initial-access-token registration and client self-updates;
  - the paragraph on an unset `OPENCG__ENVIRONMENT` ("no dev users, no API keys and no dev-only secrets"): add anonymous client registration in the bundled Keycloak
- [ ] 4.5 `docs/MCP.md`, "Signed-in mode": self-registration with the bundled Keycloak only in `dev`/`test`; otherwise `claude mcp add --client-id … --callback-port …`, the Claude Desktop finding from 4.1, a link to the OPERATIONS steps and the `403` note. "Connect from claude.ai": with the bundled Keycloak, claude.ai needs a pre-registered confidential client in every environment, because its callback is not a local URI; link to the steps
- [ ] 4.6 `SECURITY.md`, "Bundled Keycloak" row: anonymous client registration is on only in realms imported for `dev`/`test`, and existing realms need the one-time step and client review
- [ ] 4.7 `CHANGELOG.md`: the behaviour change, and the one-time step and client review for existing `staging`/`production` realms
- [ ] 4.8 `make check-docs`

## 5. Verification

- [ ] 5.1 `openspec validate restrict-dynamic-client-registration --strict`
- [ ] 5.2 `make ci-static`
- [ ] 5.3 `make smoke` and `make e2e` against the live stack (`oidc` mode, `OPENCG__ENVIRONMENT=dev`)
- [ ] 5.4 `make idp-prod-check`
- [ ] 5.5 By hand on a `production` stack: create a Claude Code client with the documented steps, sign in with `claude mcp add --client-id`, list tools, check the token's `roles` claim, and check that a password-grant token request for that client is refused. Then, on a realm imported before this change with one anonymously registered client added, apply the one-time step (4.3) and confirm an anonymous registration gets `403` and the client review finds and removes the added client

## 6. Ship

- [ ] 6.1 Commit, push and open the pull request
- [ ] 6.2 After `add-identity-and-opa` is archived, add a MODIFIED delta for its "Development realm clients" requirement to `specs/identity-access/spec.md`, limiting the anonymous-registration clause to realms imported for `dev` and `test`, so the baseline doesn't hold two contradicting requirements. Re-run `openspec validate restrict-dynamic-client-registration --strict`
- [ ] 6.3 Run `openspec archive restrict-dynamic-client-registration` and delete the item from `ROADMAP.md` in the same pull request
