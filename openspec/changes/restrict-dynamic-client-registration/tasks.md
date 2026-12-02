## 0. Roadmap

- [x] 0.1 Set `restrict-dynamic-client-registration` in `ROADMAP.md` to `proposed`, with Owner `emphilip`
- [ ] 0.2 On approval, set it to `in-progress`

## 1. Confirm Keycloak behaviour (spike, no commits)

- [ ] 1.1 On a throwaway Keycloak 26.8.1-1 realm, confirm that the anonymous Max Clients Limit accepts `0` at import and refuses every anonymous registration with `403`, including one with no redirect URIs and the `client_credentials` grant. If `0` is refused at import, use `1` (design D2) and record which value was used here
- [ ] 1.2 Confirm that authenticated registration (admin API, initial access token) is unaffected by the anonymous limit
- [ ] 1.3 Confirm the anonymous registration endpoint, request body and the registration access token's `DELETE` call that the smoke will use

## 2. Realm and entrypoint

- [ ] 2.1 `infra/keycloak/realm-opencg.json`: set the anonymous "Max Clients Limit" `max-clients` to `${OPENCG_KEYCLOAK_DCR_MAX_CLIENTS}`. Leave the other anonymous and authenticated policies unchanged
- [ ] 2.2 `infra/keycloak/entrypoint.sh`: export `OPENCG_KEYCLOAK_DCR_MAX_CLIENTS=200` in `dev`/`test` and `0` (or the value from 1.1) in `staging`/`production`, next to `OPENCG_KEYCLOAK_TEST_CLIENTS_ENABLED`. Log "anonymous client registration on (localhost only, max 200 clients)" or "anonymous client registration off". Update the header comment
- [ ] 2.3 Confirm the secret scan over `infra/keycloak/` still finds nothing

## 3. Checks

- [ ] 3.1 Smoke (`oidc` mode): register an anonymous client with redirect URI `http://localhost:33418/callback` and expect `201`, then delete it with its registration access token; register one with `https://registration-check.invalid/cb` and expect `403`. Helpers in `tests/smoke/lib.sh`; skipped in `none` mode like the other IdP steps
- [ ] 3.2 `tests/smoke/idp-prod-check.sh` and `make idp-prod-check`: in a throwaway compose project (own name and volumes, generated secrets, `OPENCG__ENVIRONMENT=production`), start Postgres and Keycloak, wait for the realm, and expect `403` for a `localhost` redirect URI and for a client-credentials request with no URIs. Then create a public client through the admin API and expect `201`. Always remove the project and its volumes, also on failure
- [ ] 3.3 Prove the checks fail: run 3.2 with the limit temporarily at `200` and confirm it goes red, then revert and confirm green
- [ ] 3.4 Add `make idp-prod-check` to the Keycloak image bump steps (where the pinned image is documented)

## 4. Documentation

- [ ] 4.1 `docs/OPERATIONS.md`, "Using the bundled Keycloak": a bullet saying anonymous client registration is on only in `dev`/`test`. A new subsection with numbered steps to register MCP clients by hand (design D4), checking Claude Code's `--client-id`/`--callback-port` flags and claude.ai's custom connector callback URL against their current documentation. Success looks like the client listing openCG's tools
- [ ] 4.2 `docs/OPERATIONS.md`: the one-time step for realms imported before this change, as an admin console path and a copy-pasteable `kcadm.sh` command run inside the `keycloak` container, with how to check it worked (an anonymous registration gets `403`)
- [ ] 4.3 `docs/OPERATIONS.md`, "Connecting your own IdP" step 3: one sentence advising operators to restrict anonymous registration on their own IdP, or block its registration endpoint at their proxy
- [ ] 4.4 `docs/MCP.md`: self-registration with the bundled Keycloak only in `dev`/`test`; otherwise `claude mcp add --client-id`, with a link to the OPERATIONS steps
- [ ] 4.5 `CHANGELOG.md`: the behaviour change and the one-time step for existing `staging`/`production` realms
- [ ] 4.6 `make check-docs`

## 5. Verification

- [ ] 5.1 `openspec validate restrict-dynamic-client-registration --strict`
- [ ] 5.2 `make ci-static`
- [ ] 5.3 `make smoke` and `make e2e` against the live stack (`oidc` mode, `test` environment)
- [ ] 5.4 `make idp-prod-check`
- [ ] 5.5 By hand on a `production` stack: create a Claude Code client with the documented steps, sign in with `claude mcp add --client-id`, and list tools. Then apply the one-time step (4.2) to a realm imported before this change and confirm an anonymous registration gets `403`

## 6. Ship

- [ ] 6.1 Commit, push and open the pull request
- [ ] 6.2 After `add-identity-and-opa` is archived (its `identity-access` baseline must exist), run `openspec archive restrict-dynamic-client-registration` and delete the item from `ROADMAP.md` in the same pull request
