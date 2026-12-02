## Context

`add-identity-and-opa` added a bundled Keycloak (compose profile `idp`) with a committed `opencg` realm (`infra/keycloak/realm-opencg.json`). Its entrypoint (`infra/keycloak/entrypoint.sh`) chooses behaviour from `OPENCG__ENVIRONMENT`:

- `dev` and `test`: `start-dev`, the dev users, and the smoke service accounts enabled;
- `staging` and `production` (and unset): `start` behind the operator's TLS proxy, no users, smoke accounts disabled, and `dev-only-*` secrets refused.

The realm is imported only when it doesn't exist yet in Keycloak's database (strategy `IGNORE_EXISTING`). Keycloak resolves `${VAR}` placeholders in the realm file from the container's environment at import. The entrypoint already uses this for `OPENCG_KEYCLOAK_TEST_CLIENTS_ENABLED`, an internal variable it sets itself.

Anonymous registration is governed by the realm's `ClientRegistrationPolicy` components with `subType: anonymous`. Today they are, in every environment:

| Policy | Setting |
|---|---|
| Trusted Hosts | `client-uris-must-match: true`, `host-sending-registration-request-must-match: false`, hosts `localhost`, `127.0.0.1`, `host.docker.internal` |
| Consent Required | on |
| Full Scope Disabled | on |
| Max Clients Limit | 200 |
| Allowed Client Scopes, Web Origins, Protocol Mapper Types | Keycloak defaults |

The authenticated policies (`subType: authenticated`) cover registrations made with an initial access token; they have no client limit. The admin console and admin API are not subject to registration policies at all.

The sending-host check is off because requests through a published Docker port arrive from the Docker gateway, not from `127.0.0.1` (design of `add-identity-and-opa`, "Dynamic client registration"). The network boundary was the loopback-only port binding. That holds in `dev`, but not once an operator puts Keycloak behind a public proxy, which `staging` and `production` require for browser and claude.ai sign-in.

The URI check only examines URIs a client declares, so a client that declares none passes. Such a client, registered with `grant_types: ["client_credentials"]`, gets a service account and tokens carrying the realm's default `opencg` scope: audience `opencg` and an empty `roles` claim. openCG accepts those tokens and OPA denies every action for lack of a role.

## Goals / Non-Goals

**Goals:**
- No anonymous client registration in realms imported for `staging` or `production`, including when `OPENCG__ENVIRONMENT` is unset, and a documented step for realms imported earlier.
- `dev` and `test` keep self-registration, so the quickstart, smoke and e2e need no client set-up.
- Operators have documented steps to register MCP clients by hand.
- A check that proves both policies.

**Non-Goals:**
- Restricting anonymous registration on an operator's own IdP (Okta, Auth0, Entra ID). The documentation points out the risk; the configuration is theirs.
- An operator setting to re-enable anonymous registration in `staging` or `production`. See open question 1.
- A committed, pre-registered MCP client in the realm. See open question 2.
- Changing authenticated registration (initial access tokens, admin console, `kcadm.sh`).
- Changing how openCG treats a token with no roles. OPA already denies it.
- Tightening dev registration (for example refusing no-URI clients in `dev`). The dev realm is behind a loopback port binding.
- Moving Keycloak secrets out of the shared `.env`. That is `split-keycloak-env`.

## Decisions

### D1. Turn anonymous registration off, not cap it, outside `dev` and `test`

The roadmap item allows either. A cap (trusted hosts plus a lower client limit) still lets anyone reaching the public URL register a few clients, and the trusted-hosts check can't tell a real local client from a remote one once requests pass through a proxy: by the source address it sees the proxy or the Docker gateway, and by `X-Forwarded-For` it sees a header the caller can set. The clients that need self-registration are developer tools on `localhost`, which use `dev` stacks. In a shared deployment, the number of MCP client types is small (Claude Code, Cursor, claude.ai) and an administrator can register one client per type once.

**Alternatives considered:**
- **Cap with trusted hosts and a smaller limit.** Rejected for the reasons above. It reduces the size of the problem but not who can cause it.
- **Turn the sending-host check on in production.** Rejected: it depends on proxy headers the caller can influence, and would refuse legitimate clients behind a proxy anyway.
- **Block `/realms/*/clients-registrations/` at the proxy.** Rejected as the main control: the proxy is the operator's, outside this repository, and it would also block authenticated registration (initial access tokens, and clients updating themselves with their registration access token). The documentation mentions it only with that caveat.

### D2. Use the Max Clients Limit, set per environment by a placeholder

The anonymous Max Clients Limit's `max-clients` value becomes `${OPENCG_KEYCLOAK_DCR_MAX_CLIENTS}`. The entrypoint exports it next to `OPENCG_KEYCLOAK_TEST_CLIENTS_ENABLED`: `200` in `dev` and `test`, `0` in `staging` and `production`. Keycloak refuses an anonymous registration when the realm already holds at least that many clients, counting every client, not only anonymous ones. Every realm has its built-in clients, so `0` refuses every anonymous request. The value is a single string, which a placeholder can carry; the Trusted Hosts list can't be emptied or filled the same way. The limit applies only to anonymous requests: administrators and initial-access-token registrations are unaffected (task 1.2 confirms this).

Like `OPENCG_KEYCLOAK_TEST_CLIENTS_ENABLED`, the variable has a single underscore after `OPENCG` because it is internal: the entrypoint always sets it, compose doesn't pass it, and `.env.example` doesn't list it.

The entrypoint can't tell whether this start will import the realm or find it already there, so its log line says what the import sets and that an existing realm keeps its stored policy: for example, `realm import sets anonymous client registration off (applies on first import only; an existing realm keeps its stored policy, see docs/OPERATIONS.md)`. It prints no secrets.

If Keycloak 26.8.1 refuses `0` (at import, in the admin console or through `kcadm.sh`; task 1.1), the fallback is `1`: the realm always holds more than one client, so the effect is the same.

Keycloak still advertises `registration_endpoint` in the realm's discovery document, because authenticated registration uses it. MCP clients without a configured client ID therefore still try anonymous registration in `staging` and `production`, and get `403`. The documentation turns that symptom into an instruction (D4).

**Alternatives considered:**
- **Delete the anonymous policies in production.** Rejected: with no anonymous policies, Keycloak applies none, which opens registration completely.
- **Two realm files, one per environment.** Rejected: the realm is over 800 lines, and two copies would drift. One placeholder is enough.
- **Edit the realm file in the entrypoint with `jq` or `sed`.** Rejected: the image has no `jq`, and editing JSON with `sed` is fragile.

### D3. Existing realms: a documented one-time step, not an automatic fix

The realm is imported only when it doesn't exist, so a `staging` or `production` stack created before this change, or switched from `dev` without recreating the `keycloak` database, keeps a limit of 200. Automating the fix would mean the entrypoint starting Keycloak, waiting, and calling the admin API on every start, which changes the startup path for every deployment to cover a one-time migration. Instead, `docs/OPERATIONS.md` gives the fix in two forms:

- the admin console path: realm `opencg` → Clients → Client registration → Anonymous access policies → Max Clients Limit → 0;
- a copy-pasteable command run from the repository root with `docker compose -f infra/compose/docker-compose.yml --env-file .env exec keycloak /opt/keycloak/bin/kcadm.sh …`. It signs in to the master realm, finds the anonymous "Max Clients Limit" component with `kcadm.sh get components` and its CSV output, and sets `config.max-clients` to `0`. It uses only `kcadm.sh` and the image's shell tools, because the image has no `jq` or `python3`. The section notes that the command signs in as the bootstrap admin (`KC_BOOTSTRAP_ADMIN_USERNAME`, password `OPENCG__KEYCLOAK__ADMIN_PASSWORD`); an operator who replaced that temporary account substitutes their own administrator.

Both forms end with how to check the result: an anonymous registration request gets `403`. `CHANGELOG.md` flags the step. `make down-v` and a fresh import also apply it, at the cost of the realm's data.

### D4. Document pre-registered MCP clients per client type

The MCP authorization flow works without registration when the client is given a client ID. Claude Code supports this with `claude mcp add --client-id <id> --callback-port <port>`, and claude.ai's custom connector has OAuth client ID and secret fields under advanced settings. `docs/OPERATIONS.md` gets one numbered procedure:

1. In the Keycloak admin console, create an OpenID Connect client per client type, for example `opencg-mcp-claude-code` and `opencg-mcp-claude-ai`.
2. Choose the client type:
   - for tools on the user's machine (Claude Code, and Cursor where its version accepts a client ID): client authentication off (a public client), standard flow only, PKCE method `S256`;
   - for claude.ai, which runs the flow on its servers: client authentication on (a confidential client, with a secret entered in the connector), standard flow only, PKCE method `S256`.
3. Set the redirect URIs: `http://localhost:<port>/callback` for Claude Code with a fixed callback port, Cursor's documented callback, and claude.ai's documented callback URL.
4. On the client's **Client scopes → Dedicated scope → Scope** tab, turn **Full scope allowed** off. Every client in the committed realm has it off, so the `roles` claim carries only `admin`, `reader` and the domain roles, not `default-roles-opencg` or `offline_access`. Keycloak turns it on for clients created by hand.
5. Leave the default client scopes, which include `opencg`.
6. Enter the client ID (and, for claude.ai, the secret) in the MCP client.

Success looks like the client signing in and listing openCG's tools. A troubleshooting note says that a `403` from the registration endpoint during MCP sign-in means anonymous registration is off and the client needs a pre-registered client ID. The section also points out that a client's version may not accept a fixed client ID (Cursor is checked in task 4.1); such a client can only be used against a `dev` stack. The existing "Connecting your own IdP" step 3 gains a sentence: if an operator's own IdP allows anonymous registration, restrict its anonymous policies there. Blocking its registration endpoint at a proxy is mentioned only with D1's caveat that it also blocks authenticated registration.

`docs/MCP.md`'s "Connect from claude.ai" section is updated too: claude.ai's callback is not a local URI, so with the bundled Keycloak claude.ai always needs a pre-registered client, in `dev` as well. Exact redirect URIs and flags are checked against each client's current documentation when the docs are written (task 4.1).

### D5. Prove both policies: smoke for `dev`, a by-hand check for production

- **Smoke (`oidc` mode):** the smoke and e2e stacks run with `OPENCG__ENVIRONMENT=dev`, from `.env.example`, locally and in CI. Register an anonymous client with a `localhost` redirect URI and expect `201`, then delete it with its registration access token so repeated runs never approach the cap. Register one with `https://registration-check.invalid/cb` and expect `403`. This covers the dev behaviour the quickstart depends on, which no test checks today.
- **`make idp-prod-check`:** `tests/smoke/idp-prod-check.sh` must run beside a live dev stack and must not read the developer's `.env`. It therefore:
  1. writes a fresh env file with mode 600 in a temporary directory, with generated Keycloak, database and admin UI secrets and no `dev-only-*` values, and removes it on exit;
  2. runs compose with the host's `OPENCG__*` and `KC_*` variables removed from its environment, so none leak in (the compose file passes `OPENCG__SMOKE__*` and `OPENCG__IDP__*` through, and their `dev-only-*` values would make the entrypoint exit);
  3. uses its own compose project name, its own volumes, and free host ports for Postgres and Keycloak (`OPENCG__POSTGRES__HOST_PORT`, `OPENCG__KEYCLOAK__HOST_PORT`), so it doesn't collide with the dev stack's 5432 and 8380;
  4. runs twice on fresh volumes: once with `OPENCG__ENVIRONMENT=production`, once with no `OPENCG__ENVIRONMENT` line;
  5. in each run, checks that the entrypoint logged that the import sets anonymous registration off; that an anonymous registration with a `localhost` redirect URI and one with no URIs and the client-credentials grant both get `403`; that the realm's client count, read through the admin API, is unchanged after them; that an administrator can create a public client through the admin API; and that a registration with an initial access token from the admin API gets `201`;
  6. removes the project and its volumes, also on failure.

`idp-prod-check` runs by hand during verification and on Keycloak image bumps, not in CI, because it adds two Keycloak starts to a job that already starts one. See open question 3.

### Measurement

This change does not touch retrieval and has no benchmark row. The benchmark arms and the comparison demo run in `dev`, where registration is unchanged, so their results can't move. It is kept if the smoke's two registration assertions and `make idp-prod-check` pass, and `make smoke` and `make e2e` stay green.

## Risks / Trade-offs

- **[Existing production realms stay open until the operator acts]** → `CHANGELOG.md`, `docs/OPERATIONS.md` and the entrypoint's log line point at the one-time step. An automatic fix is open question 4.
- **[Operators must register each MCP client type by hand]** → One client per type, not per user, documented step by step. It is the same model already documented for Entra ID.
- **[MCP clients still try registration and fail with `403`]** → Keycloak advertises the registration endpoint for authenticated use. The troubleshooting note explains the `403`.
- **[A client created by hand keeps Keycloak's default full scope]** → Its tokens would carry built-in roles in `roles`. The documented steps turn full scope off; the policy acts only on the roles named in its data, so the extra roles add noise, not access.
- **[A `staging` stack used as a shared developer sandbox loses self-registration]** → Such a stack can use pre-registered clients. Setting `OPENCG__ENVIRONMENT=dev` instead brings back dev users, API keys and anonymous registration (including no-URI client-credentials clients) for a freshly imported realm, so it belongs only on a trusted network.
- **[Keycloak's Max Clients Limit counts all realm clients, not only anonymous ones]** → That is why `0` refuses everything. It also means the dev cap of 200 allows slightly fewer than 200 registrations, as it does today.
- **[Keycloak may change the policy's semantics in a later version, and Dependabot opens weekly compose image bumps]** → A comment by the pinned image in `docker-compose.yml` and the Keycloak bump step in `CONTRIBUTING.md` say to run `make idp-prod-check`. A reviewer can still miss it; open question 3 asks whether to run it in CI on such PRs.

## Migration Plan

1. Ship the realm and entrypoint change. New `staging` and `production` realms import with anonymous registration off.
2. Existing `staging` and `production` stacks apply the documented one-time step (admin console or `kcadm.sh`), then register their MCP clients as in D4.
3. `dev` and `test` stacks need nothing.
4. Rollback: revert the commit. A realm imported with `0` keeps it until an administrator raises the limit in the console, which the same documentation describes.

## Open Questions

1. **Opt-in for anonymous registration in `staging`?** Some teams may want Claude Code users to self-register against a shared stack. This change offers no setting for it; an administrator can still raise the limit in the console. Should there be an operator setting, such as `OPENCG__KEYCLOAK__ANONYMOUS_REGISTRATION=on` with an explicit redirect-host allow-list?
2. **Ship pre-registered MCP clients in the realm?** The realm could carry disabled-by-default clients (`opencg-mcp-claude-code`, public; `opencg-mcp-claude-ai`, confidential) with full scope off, so operators only enable them, set redirect URIs and, for claude.ai, a secret. That widens the realm and its review surface, and would also fix claude.ai against a `dev` stack. This change documents manual creation instead.
3. **Run `make idp-prod-check` in CI?** Dependabot opens weekly pull requests that bump the compose images, including Keycloak, and a manual step on those is easy to miss. Options: keep it by hand (this proposal); run it in a CI job filtered to changes under `infra/keycloak/` or to the Keycloak image line; or run it in every `stack` run (about two extra Keycloak starts).
4. **Fix existing realms automatically?** A one-shot `make idp-restrict-registration` target (running D3's `kcadm.sh` command) would make the one-time step a single command. It is small; it is left out only to keep the change to its item's Scope.
5. **Cursor.** If the current Cursor release can't be given a fixed client ID, it can't use a `staging` or `production` stack with the bundled Keycloak. Is documenting that limit enough, or should open question 2 cover it?
