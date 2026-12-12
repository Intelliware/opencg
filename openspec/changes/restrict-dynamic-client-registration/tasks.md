## 0. Roadmap

- [x] 0.1 Set `restrict-dynamic-client-registration` in `ROADMAP.md` to `proposed`, with Owner `emphilip`, and `Depends on: add-identity-and-opa` (its archive must come first, task 6.2)
- [x] 0.2 On approval, set it to `in-progress` (owner approval, 2026-12-02)

## 1. Confirm Keycloak behaviour (spike, no commits)

- [x] 1.1 On a fresh 26.8.1-1 import of the committed realm:
  - record every client ID the import creates (Keycloak's built-ins, `opencg-admin-ui`, `opencg-smoke`, `opencg-smoke-reader`, `opencg-smoke-legal`), for the review list in 4.3;
  - at the current limit of `200`, send the exact payloads the checks will use, on both `/realms/opencg/clients-registrations/openid-connect` and `/realms/opencg/clients-registrations/default`, and expect `201` for each: a `localhost` redirect URI, and no URIs with the client-credentials grant (`serviceAccountsEnabled: true` on the native endpoint). Confirm a no-URI client can mint a token whose `aud` is `opencg`;
  - set the limit to `0` at import, in the admin console, and with `kcadm.sh update components/<id> -r opencg -s 'config.max-clients=["0"]'`, and confirm that each way the same payloads get `403` on both endpoints with the client count unchanged.

  If `0` is refused anywhere, use `1` throughout (design D2) and record the chosen value here

  Done: the value is `0` (accepted at import, through the admin API and with `kcadm.sh`; `201` for all four payloads at `200`, `403` from the Max Clients Limit at `0`, count unchanged). The ten expected client IDs are in design.md, "Implementation record". Correction: the no-URI client's token has no `opencg` audience (design.md, Context)
- [x] 1.2 Confirm that admin API registration and initial-access-token registration are unaffected by the anonymous limit, and that a client registered anonymously before the limit was lowered can still get tokens and update itself with its registration access token (design D3)
- [x] 1.3 Confirm the anonymous registration request bodies, the registration access token's `DELETE` call (`204`) the smoke will use, that discovery still advertises `registration_endpoint`, and the exact Keycloak log lines for "realm imported" and "import skipped"
- [x] 1.4 Confirm, for a client created in the admin console: full scope allowed and direct access grants default to on; PKCE is set on the Advanced tab after saving; with full scope off, `roles` is `["reader"]` for a user holding only `reader`

  Done: through the admin API, and the console's wizard defaults and labels read from the 26.8.1 admin UI bundle: direct access grants default **off** and PKCE is a **Require PKCE** switch in the wizard (design D4, corrected); full scope allowed is on. Clicking through the console is part of 5.5
- [x] 1.5 Write the D3 remediation and client-listing commands and run them from the repository root against a **production-mode** Keycloak (`OPENCG__ENVIRONMENT=production`, `kc.sh start`, an `https://` `OPENCG__KEYCLOAK__PUBLIC_URL`):
  - `--profile idp exec -T keycloak sh -c '…'`, a mode-600 temporary `--config` file removed by `trap`, the container's `$KC_BOOTSTRAP_ADMIN_*` variables, `--server http://localhost:8080`;
  - the component found by `providerId` `max-clients` and `subType` `anonymous` with a POSIX `while IFS=, read -r` loop (the image has no `awk`, `jq` or `python3`), non-zero exit naming the problem when none or more than one is found, and the value chosen in 1.1;
  - confirm no `kcadm` config file is left in the container afterwards, and that the listing prints client IDs for the review

  Done: as `infra/keycloak/restrict-registration.sh`, fed with `exec -T keycloak sh -s`; production mode, `https://` public URL, no config file left

## 2. Realm and entrypoint

- [x] 2.1 `infra/keycloak/realm-opencg.json`: set the anonymous "Max Clients Limit" `max-clients` to `${OPENCG_KEYCLOAK_DCR_MAX_CLIENTS}`. Leave the other anonymous and authenticated policies unchanged
- [x] 2.2 `infra/keycloak/entrypoint.sh`: export `OPENCG_KEYCLOAK_DCR_MAX_CLIENTS=200` in `dev`/`test` and the value from 1.1 in `staging`/`production`, next to `OPENCG_KEYCLOAK_TEST_CLIENTS_ENABLED`. Log what the import sets, in every environment with the same first-import note, for example `realm import sets anonymous client registration off (applies on first import only; an existing realm keeps its stored policy, see docs/OPERATIONS.md)`, and `… on for local URIs, max 200 clients (applies on first import only; …)` in `dev`/`test`. Update the header comment
- [x] 2.3 Confirm the secret scan over `infra/keycloak/` still finds nothing

  Done: gitleaks (`make secrets-scan`) over the committed branch

## 3. Checks

- [x] 3.1 Smoke (`oidc` mode, `OPENCG__ENVIRONMENT=dev` as in `.env.example` and CI):
  - the Keycloak log, read in full (no `--since`), shows the `dev` import line from 2.2; if the log has no import line at all, the container predates the new entrypoint, so report the check as skipped with a hint to recreate `keycloak`;
  - an anonymous client with redirect URI `http://localhost:33418/callback` gets `201`; it is deleted with its registration access token, sent from a mode-600 header file as in `tests/smoke/lib.sh`, and the `DELETE` gets `204`;
  - an anonymous client with `https://registration-check.invalid/cb` gets `403` with no `client_id`;
  - helpers in `tests/smoke/lib.sh`; skipped in `none` mode like the other IdP steps

  Done: helpers checked against a throwaway dev Keycloak; the live run is 5.3. After the PR #18 review: the exit trap deletes any probe client still registered before removing its token
- [x] 3.2 `tests/smoke/idp-prod-check.sh` and the `Makefile` target `idp-prod-check` (design D5):
  - write a fresh mode-600 env file in a temporary directory with generated secrets and no `dev-only-*` values, and remove the directory on exit;
  - run compose with the host's `OPENCG__*`, `KC_*` and `COMPOSE_*` variables removed, and free host ports via `OPENCG__POSTGRES__HOST_PORT` and `OPENCG__KEYCLOAK__HOST_PORT`;
  - add an override with `env_file: !override []` for `pipeline`, `mcp-server`, `ingestion` and `admin-ui` (check for Compose 2.24.4 or later), and start only `up -d postgres keycloak` with `--profile idp`;
  - run once with `OPENCG__ENVIRONMENT=production` and once with no `OPENCG__ENVIRONMENT` line, each in its own compose project, and assert each Keycloak log shows the realm imported, not skipped;
  - in each run, assert: the entrypoint's log line; `403` on both registration endpoints for an anonymous `localhost` redirect URI and for an anonymous no-URI client-credentials request, each sent independently; the realm's client count (admin API) unchanged after them; `201` for an admin API public client with PKCE `S256`, read back with that attribute; `201` for a registration with an initial access token. The admin token and the initial access token go through mode-600 header files, never on a command line;
  - tear each project down with `--profile dev --profile idp down -v --remove-orphans` after its run and again on exit, also on failure

  Done: both profiles and Postgres under its own tag (design D5 item 3, corrected); waits for discovery, not compose health. After the PR #18 review: a random suffix on each run's project names, teardown failures reported, and the SAML endpoint (`/clients-registrations/saml2-entity-descriptor`) probed too
- [x] 3.3 Prove the checks fail and are isolated:
  - run 3.2 with the limit temporarily at `200` and confirm each refusal assertion goes red on its own (every payload gets `201`), then revert and confirm green;
  - run it twice in a row and confirm the second run still shows fresh imports;
  - run it with the dev stack up, to show the ports and env file don't collide;
  - run it from a fresh clone with no repository-root `.env`, and with `COMPOSE_PROFILES=dev` set in the calling shell; confirm `docker volume ls` and `docker ps -a` show nothing left from it

  Done: limit `200` made the four refusals and the count go red independently (5 failures), the entrypoint line stayed green; three runs in a row each showed a fresh import; beside the running dev stack; from a copy of the tree with no `.env`, with `COMPOSE_PROFILES=dev`, `COMPOSE_PROJECT_NAME`, `OPENCG__ENVIRONMENT=dev` and a `dev-only-*` `KC_BOOTSTRAP_ADMIN_PASSWORD` in the calling shell; nothing left in `docker ps -a` or `docker volume ls`
- [x] 3.4 Keycloak bump step, so Dependabot's weekly compose bumps get it:
  - a comment by the pinned image in `infra/compose/docker-compose.yml` saying to run `make idp-prod-check` when bumping it;
  - the same step in `CONTRIBUTING.md`, where contributor procedures live;
  - a "Common gotchas" line in `AGENTS.md` and its three mirrors (`CLAUDE.md`, `.cursor/rules/opencg.mdc`, `.github/copilot-instructions.md`), then `make check-agent-guides`
- [ ] 3.5 A path-filtered CI job (owner decision 3) that runs `make idp-prod-check` on pull requests changing `infra/keycloak/**`, `tests/smoke/idp-prod-check.sh` or `infra/compose/docker-compose.yml`, reusing the `stack` job's cached Keycloak image. Confirm it runs on a Keycloak image bump and is skipped on an unrelated pull request

  Written as `.github/workflows/idp-prod-check.yml` (its own workflow, because `paths` is per workflow; design.md, "Implementation record"), and `actionlint` passes. Open: the run-on-bump and skip-elsewhere confirmation needs a pushed pull request
- [x] 3.6 `make idp-restrict-registration` (owner decision 4): runs the 1.5 remediation command against the running stack's `keycloak`, then prints the clients not on the expected list from 1.1; deletes nothing. Exits non-zero when the stack or the component is missing. Test it on the pre-change realm in 5.5

  Done: tested on a production realm imported before the change, in a throwaway project (the second part of 5.5, done there). After the PR #18 review: the client review reads JSON and compares by internal ID, so a hostile `clientId` can't hide, and the dev-realm check covers all three smoke clients and the seeded users

## 4. Documentation

- [x] 4.1 `docs/OPERATIONS.md`, "Using the bundled Keycloak": a bullet saying anonymous client registration is on only in realms imported for `dev`/`test`. A new subsection with numbered steps to register MCP clients by hand (design D4):
  - users first: a `staging`/`production` realm has none, so create users (or connect a federation), set credentials and assign roles such as `reader`;
  - a public client for Claude Code and Cursor, a confidential client with a secret for claude.ai and Claude Desktop's connectors;
  - direct access grants off, standard flow only;
  - PKCE `S256` on the Advanced tab after saving;
  - full scope allowed off, and a note that any added confidential domain role must also be mapped into the `opencg` client scope;
  - the redirect URIs.

  Check Claude Code's `--client-id`/`--callback-port` flags, Cursor's support for a fixed client ID and its callback, claude.ai's connector callback URL and client ID/secret fields, and whether a Claude Desktop config-file entry (through `mcp-remote` or similar) can take a fixed client ID, against their current documentation. Say so for any client that can't. Success looks like a user signing in, listing openCG's tools and getting results from `retrieve_for_context`
- [x] 4.2 `docs/OPERATIONS.md`, troubleshooting: a `403` from the registration endpoint during MCP sign-in means anonymous registration is off and the client needs a pre-registered client ID (Keycloak still advertises the endpoint for authenticated registration)
- [x] 4.3 `docs/OPERATIONS.md`: the one-time step for realms imported in `staging`/`production` before this change (design D3):
  - the admin console path, with a warning **not to delete** the anonymous policies, which would open registration completely;
  - `make idp-restrict-registration` (3.6) as the main path;
  - a note that they use the container's bootstrap admin, and what to substitute if that account was replaced;
  - how to check it worked (an anonymous registration gets `403`);
  - the client review: the clients the target prints, the expected client IDs recorded in 1.1 copied verbatim, and deleting any other client the operator didn't register on purpose;
  - a realm imported in `dev` (dev users, enabled smoke clients) is not fixed this way: recreate the `keycloak` database
- [x] 4.4 `docs/OPERATIONS.md`:
  - "Connecting your own IdP" step 3: reword so that pre-registering one client per MCP client type is the recommended path for a shared deployment, and an IdP's anonymous registration is used only with restricted anonymous policies. Mention blocking the registration endpoint at a proxy only with the caveat that it also blocks initial-access-token registration and client self-updates;
  - the paragraph on an unset `OPENCG__ENVIRONMENT` ("no dev users, no API keys and no dev-only secrets"): add anonymous client registration in the bundled Keycloak
- [x] 4.5 `docs/MCP.md`:
  - "Signed-in mode": self-registration with the bundled Keycloak only in `dev`/`test`; otherwise `claude mcp add --client-id … --callback-port …`, the Claude Desktop finding from 4.1, a link to the OPERATIONS steps and the `403` note;
  - "Connect from claude.ai": with the bundled Keycloak, claude.ai needs a pre-registered confidential client in every environment, because its callback is not a local URI. Add numbered steps: make Keycloak reachable over HTTPS and set `OPENCG__KEYCLOAK__PUBLIC_URL` and `OPENCG__AUTH__OIDC__ISSUER` to it; create the client (link to the OPERATIONS steps); enter its client ID and secret in the connector's advanced settings
- [x] 4.6 `SECURITY.md`, "Bundled Keycloak" row: anonymous client registration is on only in realms imported for `dev`/`test`, and existing realms need the one-time step and client review
- [x] 4.7 `CHANGELOG.md`: the behaviour change, and the one-time step and client review for existing `staging`/`production` realms
- [x] 4.8 `make check-docs`

## 5. Verification

- [x] 5.1 `openspec validate restrict-dynamic-client-registration --strict`
- [x] 5.2 `make ci-static`
- [ ] 5.3 `make smoke` and `make e2e` against the live stack (`oidc` mode, `OPENCG__ENVIRONMENT=dev`), with `keycloak` recreated so its log has the new line
- [x] 5.4 `make idp-prod-check`
- [ ] 5.5 By hand on a `production` stack:
  - create a temporary user holding only `reader`, and a Claude Code client with the documented steps; sign in as that user with `claude mcp add --client-id`, list tools, run a `retrieve_for_context` call, and check the token's `roles` claim is `["reader"]`; check that a password-grant token request for that client is refused; delete the temporary user afterwards;
  - import a realm in `production` from the commit before this change, register one client anonymously, then restart Keycloak with the new entrypoint on the same database: an anonymous registration still gets `201` (the stored policy). Run `make idp-restrict-registration`: an anonymous registration now gets `403`, and the target lists the added client, which is then removed

  The second bullet was run in a throwaway production project (realm imported with the old file, restarted with the new entrypoint: `201`, then `make idp-restrict-registration`: `403`, clients listed). Open: the first bullet, signing in with Claude Code, and a click-through of the console steps

## 6. Ship

- [ ] 6.1 Commit, push and open the pull request
- [ ] 6.2 After `add-identity-and-opa` is archived, add a MODIFIED delta for its "Development realm clients" requirement to `specs/identity-access/spec.md`, limiting the anonymous-registration clause to realms imported for `dev` and `test`, so the baseline doesn't hold two contradicting requirements. Re-run `openspec validate restrict-dynamic-client-registration --strict`
- [ ] 6.3 Run `openspec archive restrict-dynamic-client-registration` and delete the item from `ROADMAP.md` in the same pull request
