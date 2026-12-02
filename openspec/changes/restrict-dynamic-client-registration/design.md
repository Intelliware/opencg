## Context

`add-identity-and-opa` added a bundled Keycloak (compose profile `idp`) with a committed `opencg` realm (`infra/keycloak/realm-opencg.json`). Its entrypoint (`infra/keycloak/entrypoint.sh`) chooses behaviour from `OPENCG__ENVIRONMENT`:

- `dev` and `test`: `start-dev`, the dev users, and the smoke service accounts enabled;
- `staging` and `production` (and unset): `start` behind the operator's TLS proxy, no users, smoke accounts disabled, and `dev-only-*` secrets refused.

The realm is imported once, with strategy `IGNORE_EXISTING`. Keycloak resolves `${VAR}` placeholders in the realm file from the container's environment at import. The entrypoint already uses this for `OPENCG_KEYCLOAK_TEST_CLIENTS_ENABLED`, an internal variable it sets itself.

Anonymous registration is governed by the realm's `ClientRegistrationPolicy` components with `subType: anonymous`. Today they are, in every environment:

| Policy | Setting |
|---|---|
| Trusted Hosts | `client-uris-must-match: true`, `host-sending-registration-request-must-match: false`, hosts `localhost`, `127.0.0.1`, `host.docker.internal` |
| Consent Required | on |
| Full Scope Disabled | on |
| Max Clients Limit | 200 |
| Allowed Client Scopes, Web Origins, Protocol Mapper Types | Keycloak defaults |

The sending-host check is off because requests through a published Docker port arrive from the Docker gateway, not from `127.0.0.1` (design of `add-identity-and-opa`, "Dynamic client registration"). The network boundary was the loopback-only port binding. That holds in `dev`, but not once an operator puts Keycloak behind a public proxy, which `staging` and `production` require for browser and claude.ai sign-in.

The URI check passes a client that declares no URIs. Such a client, registered with `grant_types: ["client_credentials"]`, gets a service account and tokens carrying the realm's default `opencg` scope: audience `opencg` and an empty `roles` claim. openCG accepts those tokens and OPA denies every action for lack of a role.

## Goals / Non-Goals

**Goals:**
- No anonymous client registration in `staging` or `production`, including when `OPENCG__ENVIRONMENT` is unset.
- `dev` and `test` keep self-registration, so the quickstart, smoke and e2e need no client set-up.
- Operators have documented steps to register MCP clients by hand, and to apply the change to an existing realm.
- A check that proves both policies.

**Non-Goals:**
- Restricting anonymous registration on an operator's own IdP (Okta, Auth0, Entra ID). The documentation points out the risk; the configuration is theirs.
- An operator setting to re-enable anonymous registration in `staging` or `production`. See open question 1.
- A committed, pre-registered MCP client in the realm. See open question 2.
- Changing authenticated registration (initial access tokens, admin console, `kcadm.sh`).
- Changing how openCG treats a token with no roles. OPA already denies it.
- Moving Keycloak secrets out of the shared `.env`. That is `split-keycloak-env`.

## Decisions

### D1. Turn anonymous registration off, not cap it, outside `dev` and `test`

The roadmap item allows either. A cap (trusted hosts plus a lower client limit) still lets anyone reaching the public URL register a few clients, and the trusted-hosts check can't tell a real local client from a remote one once requests pass through a proxy: by the source address it sees the proxy or the Docker gateway, and by `X-Forwarded-For` it sees a header the caller can set. The clients that need self-registration are developer tools on `localhost`, which use `dev` stacks. In a shared deployment, the number of MCP client types is small (Claude Code, Cursor, claude.ai) and an administrator can register one client per type once.

**Alternatives considered:**
- **Cap with trusted hosts and a smaller limit.** Rejected for the reasons above. It reduces the size of the problem but not who can cause it.
- **Turn the sending-host check on in production.** Rejected: it depends on proxy headers the caller can influence, and would refuse legitimate clients behind a proxy anyway.
- **Block `/realms/*/clients-registrations/` at the proxy.** Rejected as the main control: the proxy is the operator's, outside this repository, and it would also block authenticated registration. The documentation mentions it as extra defence.

### D2. Use the Max Clients Limit, set per environment by a placeholder

The anonymous Max Clients Limit's `max-clients` value becomes `${OPENCG_KEYCLOAK_DCR_MAX_CLIENTS}`. The entrypoint exports it next to `OPENCG_KEYCLOAK_TEST_CLIENTS_ENABLED`: `200` in `dev` and `test`, `0` in `staging` and `production`. Keycloak refuses an anonymous registration when the realm already has at least that many clients; every realm has its built-in clients, so `0` refuses every request. The value is a single string, which a placeholder can carry; the Trusted Hosts list can't be emptied or filled the same way.

Like `OPENCG_KEYCLOAK_TEST_CLIENTS_ENABLED`, the variable has a single underscore after `OPENCG` because it is internal: the entrypoint always sets it, compose doesn't pass it, and `.env.example` doesn't list it.

If Keycloak 26.8.1 refuses `0` as a component value at import (to be confirmed in task 1.1), the fallback is `1`: the realm always holds more than one client, so the effect is the same. The entrypoint logs which way anonymous registration is set, without printing secrets.

**Alternatives considered:**
- **Delete the anonymous policies in production.** Rejected: with no anonymous policies, Keycloak applies none, which opens registration completely.
- **Two realm files, one per environment.** Rejected: the realm is over 800 lines, and two copies would drift. One placeholder is enough.
- **Edit the realm file in the entrypoint with `jq` or `sed`.** Rejected: the image has no `jq`, and editing JSON with `sed` is fragile.

### D3. Existing realms: a documented one-time step, not an automatic fix

The realm is imported only when it doesn't exist, so a `staging` or `production` stack created before this change keeps a limit of 200. Automating the fix would mean the entrypoint starting Keycloak, waiting, and calling the admin API on every start, which changes the startup path for every deployment to cover a one-time migration. Instead, `docs/OPERATIONS.md` gives the fix in two forms: the admin console path (realm `opencg` → Clients → Client registration → Anonymous access policies → Max Clients Limit → 0) and a copy-pasteable `kcadm.sh` command run inside the container. `CHANGELOG.md` flags it. `make down-v` and a fresh import also apply it, at the cost of the realm's data.

### D4. Document pre-registered MCP clients per client type

The MCP authorization flow works without registration when the client is given a client ID. Claude Code supports this with `claude mcp add --client-id <id> --callback-port <port>`, and claude.ai's custom connector has an OAuth client ID field under advanced settings. `docs/OPERATIONS.md` gets one numbered procedure:

1. In the Keycloak admin console, create an OpenID Connect client per client type, for example `opencg-mcp-claude-code`.
2. Turn client authentication off (a public client) and allow only the standard flow, with PKCE method `S256`.
3. Set the redirect URIs: `http://localhost:<port>/callback` for Claude Code with a fixed callback port, and claude.ai's documented callback URL for its connector.
4. Leave the default client scopes, which include `opencg`.
5. Enter the client ID in the MCP client.

Success looks like the client signing in and `tools/list` returning openCG's tools. The same section notes that the existing "Connecting your own IdP" step 3 applies: if an operator's own IdP allows anonymous registration, they should restrict it there too. Exact redirect URIs and flags are checked against each client's current documentation when the docs are written (task 4.1).

### D5. Prove both policies: smoke for `dev`/`test`, a by-hand check for production

- **Smoke (`oidc` mode, `test` environment):** register an anonymous client with a `localhost` redirect URI and expect `201`, then delete it with its registration access token so repeated runs never approach the cap. Register one with `https://registration-check.invalid/cb` and expect `403`. This covers the dev behaviour that the quickstart depends on, which no test checks today.
- **`make idp-prod-check`:** starts Postgres and Keycloak in a throwaway compose project (its own name and volumes) with `OPENCG__ENVIRONMENT=production` and generated secrets. When Keycloak is ready it checks that an anonymous registration with a `localhost` redirect URI and one with no redirect URI (client-credentials grant) both get `403`. It then removes the project and its volumes. A fresh project matters because the realm imports only once.

`idp-prod-check` runs by hand during verification, not in CI, because it adds a second Keycloak start (about a minute) to a job that already starts one. See open question 3.

### Measurement

This change does not touch retrieval and has no benchmark row. The benchmark arms and the comparison demo run in `dev` or `test`, where registration is unchanged, so their results can't move. It is kept if the smoke's two registration assertions and `make idp-prod-check` pass, and `make smoke` and `make e2e` stay green.

## Risks / Trade-offs

- **[Existing production realms stay open until the operator acts]** → `CHANGELOG.md` and `docs/OPERATIONS.md` give the one-time step. An automatic fix is open question 4.
- **[Operators must register each MCP client type by hand]** → One client per type, not per user, documented step by step. It is the same model already documented for Entra ID.
- **[A `staging` stack used as a shared developer sandbox loses self-registration]** → Such a stack can set `OPENCG__ENVIRONMENT=dev` (with dev users and API keys, so only on a trusted network) or use pre-registered clients.
- **[Keycloak's Max Clients Limit counts all realm clients, not only anonymous ones]** → That is why `0` refuses everything. It also means the dev cap of 200 allows slightly fewer than 200 registrations, as it does today.
- **[Keycloak may change the policy's semantics in a later version]** → `make idp-prod-check` catches it when the pinned image is bumped. The image bump procedure gains that step.

## Migration Plan

1. Ship the realm and entrypoint change. New `staging` and `production` realms import with anonymous registration off.
2. Existing `staging` and `production` stacks apply the documented one-time step (admin console or `kcadm.sh`), then register their MCP clients as in D4.
3. `dev` and `test` stacks need nothing.
4. Rollback: revert the commit. A realm imported with `0` keeps it until an administrator raises the limit in the console, which the same documentation describes.

## Open Questions

1. **Opt-in for anonymous registration in `staging`?** Some teams may want claude.ai or Claude Code users to self-register against a shared stack. This change offers no setting for it; an administrator can still raise the limit in the console. Should there be an operator setting, such as `OPENCG__KEYCLOAK__ANONYMOUS_REGISTRATION=on` with an explicit redirect-host allow-list?
2. **Ship pre-registered MCP clients in the realm?** The realm could carry disabled-by-default public clients (`opencg-mcp-claude-code`, `opencg-mcp-claude-ai`) so operators only enable them and set redirect URIs. That widens the realm and its review surface; this change documents manual creation instead.
3. **Run `make idp-prod-check` in CI?** It would catch Keycloak bumps that change the policy, at about a minute per `stack` run. The proposal keeps it by hand and adds it to the Keycloak image bump procedure.
4. **Fix existing realms automatically?** A one-shot `make idp-restrict-registration` target (using `kcadm.sh` in the running container) would make D3's step a single command. It is small; it is left out only to keep the change to its item's Scope.
