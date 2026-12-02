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

The realm is imported only when it doesn't exist, so a `staging` or `production` stack whose realm was imported before this change keeps a limit of 200. Automating the fix would mean the entrypoint starting Keycloak, waiting, and calling the admin API on every start, which changes the startup path for every deployment to cover a one-time migration. Instead, `docs/OPERATIONS.md` gives the fix in two forms:

- the admin console path: realm `opencg` → Clients → Client registration → Anonymous access policies → Max Clients Limit → 0;
- one copy-pasteable command run from the repository root, following the `kcadm` helper in `demo/scripts/common.sh`: `docker compose -f infra/compose/docker-compose.yml --env-file .env --profile idp exec -T keycloak sh -c '…'`. The `--profile idp` is needed because `keycloak` is only in that profile. Inside one shell, the script:
  1. creates a mode-600 temporary `kcadm` config file and removes it on exit (`trap`), so no master-realm token stays on the container;
  2. signs in to the master realm with `--config` that file and the container's own `$KC_BOOTSTRAP_ADMIN_USERNAME` and `$KC_BOOTSTRAP_ADMIN_PASSWORD`, so no password is on the host's command line;
  3. finds the component with `providerId` `max-clients` and `subType` `anonymous` by reading `kcadm.sh get components -r opencg --fields id,providerId,subType --format csv --noquotes` with a POSIX `while IFS=, read -r id provider sub` loop, and exits non-zero, naming the problem, if it finds none or more than one;
  4. sets `config.max-clients` to the string list holding the value chosen in task 1.1 (`["0"]`, or `["1"]`), the form the realm file uses, with `kcadm.sh update components/<id> -r opencg -s 'config.max-clients=["0"]'`.

  **Why parse inside the container.** The 26.8.1-1 image is minimal: it has `sh`, `sed`, `grep`, `cut`, `tr` and `mktemp`, but no `awk`, `jq`, `python3` or `curl` (checked on the pinned image). A shell `read` loop needs none of them. Parsing on the host, as `demo/scripts/seed.sh` does, would need a second `exec`, so the admin token's config file would have to outlive the first one. One `exec` keeps the credentials, the token and the lookup in a single shell, and the `trap` cleans up in one place.

  It talks to Keycloak at `http://localhost:8080` inside the container. That must work in production mode too (`kc.sh start`, `KC_PROXY_HEADERS=xforwarded`, an `https://` public hostname), so task 1.5 tests it there. The section notes that the command uses the bootstrap admin from the container's environment; an operator who replaced that temporary account substitutes their own administrator's credentials.

Both forms end with how to check the result: an anonymous registration request gets `403`. The section warns operators **not to delete** the anonymous policies in the console to "turn registration off": with no anonymous policies, Keycloak applies none, which opens registration completely (D2).

**A realm imported in `dev` is not fixed by this step.** It also holds the dev users (`alice`, `bob`, `carol`) and the smoke clients enabled with their `.env` secrets, because the import runs only once. A stack switched from `dev` to `staging` or `production` must recreate the `keycloak` database (`make down-v`, or drop that database), as `docs/OPERATIONS.md` already says for users; the section repeats it here.

**Clients already registered anonymously stay active.** Lowering the limit stops new registrations only. A client an outsider registered while the realm was exposed keeps its secret and its registration access token, which Keycloak checks against the authenticated policies, not the anonymous ones. It can keep minting tokens that openCG accepts, filling the access audit log with denials and opening MCP sessions. So the one-time step has a second part: list the realm's clients, and delete every client not on the list of expected clients and not registered by the operator on purpose. The list is the client IDs a fresh 26.8.1-1 import of the committed realm creates (Keycloak's built-ins, `opencg-admin-ui` and the disabled `opencg-smoke`, `opencg-smoke-reader` and `opencg-smoke-legal`), recorded in task 1.1 and copied verbatim into the documentation. The listing is a repository-root command of the same shape as the fix (`--profile idp exec -T keycloak sh -c '…'`, the same temporary config file and `trap`), running `kcadm.sh get clients -r opencg --fields clientId,id --format csv --noquotes`.

`CHANGELOG.md` flags both parts. `make down-v` and a fresh import also apply them, at the cost of the realm's data.

### D4. Document pre-registered MCP clients per client type

The MCP authorization flow works without registration when the client is given a client ID. Claude Code supports this with `claude mcp add --client-id <id> --callback-port <port>`, and claude.ai's custom connector has OAuth client ID and secret fields under advanced settings. `docs/OPERATIONS.md` gets one numbered procedure:

1. In the Keycloak admin console, create an OpenID Connect client per client type, for example `opencg-mcp-claude-code` and `opencg-mcp-claude-ai`.
2. Choose the client type and flows. Keycloak's wizard turns **Direct access grants** (the password grant) on by default; turn it off, and leave **Standard flow** as the only flow:
   - for tools on the user's machine (Claude Code, and Cursor where its version accepts a client ID): client authentication off (a public client);
   - for claude.ai (and Claude Desktop's connectors, below), which runs the flow on its servers: client authentication on (a confidential client, with a secret entered in the connector).
3. After saving, open the client's **Advanced** tab and set **Proof Key for Code Exchange Code Challenge Method** to `S256`. The wizard doesn't offer it.
4. Set the redirect URIs: `http://localhost:<port>/callback` for Claude Code with a fixed callback port, Cursor's documented callback, and claude.ai's documented callback URL.
5. On the client's **Client scopes → Dedicated scope → Scope** tab, turn **Full scope allowed** off. Every client in the committed realm has it off, so the `roles` claim carries only the roles mapped into the `opencg` client scope, not `default-roles-opencg` or `offline_access`. Keycloak turns it on for clients created by hand.
6. Leave the default client scopes, which include `opencg`. The realm maps only `admin`, `reader` and `legal` into that scope (`scopeMappings` in `realm-opencg.json`). An operator who adds a confidential domain role must also add it to the `opencg` client scope's role mappings, as `demo/scripts/seed.sh` does for the demo roles; otherwise tokens silently lack it.
7. Enter the client ID (and, for claude.ai, the secret) in the MCP client.

**Users.** A `staging` or `production` realm has no users: the dev users are imported only in `dev` and `test`. Before an MCP client can sign in, an administrator creates users (or connects a user federation), sets their credentials, and assigns realm roles such as `reader`. The documented steps say so and link to Keycloak's user management; the verification in task 5.5 creates a temporary user with only `reader`.

**Claude Desktop.** Its custom connectors (Settings → Connectors) are claude.ai connectors and use the claude.ai client. A local entry in `claude_desktop_config.json` that bridges to the remote server through a helper such as `mcp-remote` behaves like a local tool; whether it can be given a fixed client ID is checked in task 4.1 and documented either way.

Success looks like a user signing in through the client, listing openCG's tools, and getting results from a `retrieve_for_context` call, which is the first call that carries the token through the pipeline and OPA. A troubleshooting note says that a `403` from the registration endpoint during MCP sign-in means anonymous registration is off and the client needs a pre-registered client ID. The section also points out that a client's version may not accept a fixed client ID (Cursor is checked in task 4.1); such a client can only be used against a `dev` stack.

The existing "Connecting your own IdP" step 3 currently presents open self-registration as the norm ("clients register themselves"). It is reworded so that pre-registering one client per MCP client type is the recommended path for any shared deployment, and an IdP's anonymous registration is used only if its anonymous policies are restricted (for example to known redirect hosts). Blocking the registration endpoint at a proxy is mentioned only with D1's caveat that it also blocks authenticated registration. The paragraph that lists what an unset `OPENCG__ENVIRONMENT` turns off (dev users, API keys, dev-only secrets) gains anonymous client registration in the bundled Keycloak.

`docs/MCP.md`'s "Connect from claude.ai" section is updated too: claude.ai's callback is not a local URI, so with the bundled Keycloak claude.ai always needs a pre-registered confidential client, in `dev` as well. Its steps add what claude.ai needs beyond the MCP URL: Keycloak reachable over HTTPS (`OPENCG__KEYCLOAK__PUBLIC_URL` and `OPENCG__AUTH__OIDC__ISSUER` set to that URL), the client created as above, and its client ID and secret entered in the connector's advanced settings. Exact redirect URIs and flags are checked against each client's current documentation when the docs are written (task 4.1).

### D5. Prove both policies: smoke for `dev`, a by-hand check for production

- **Smoke (`oidc` mode):** the smoke and e2e stacks run with `OPENCG__ENVIRONMENT=dev`, from `.env.example`, locally and in CI. The smoke checks the entrypoint's log line for `dev`, reading the whole container log (no `--since`), because the line is written once at container start. `run.sh` runs `up -d keycloak`, which leaves an already-running container alone; when the log has no import line at all, the container predates the new entrypoint, and the smoke reports the check as skipped with the hint to recreate `keycloak`, instead of failing. CI always starts a fresh container. It registers an anonymous client with a `localhost` redirect URI and expects `201`, then deletes it with its registration access token and expects `204`, so repeated runs never approach the cap. The registration access token goes through a mode-600 header file, like the smoke's other tokens (`tests/smoke/lib.sh`), never on a command line. It registers one with `https://registration-check.invalid/cb` and expects `403` with no `client_id` in the response. The smoke has no Keycloak admin login today and doesn't gain one for this: counting clients after a refusal is checked in production by `idp-prod-check`, which has an admin login anyway. This covers the dev behaviour the quickstart depends on, which no test checks today.
- **`make idp-prod-check`:** `tests/smoke/idp-prod-check.sh` must run beside a live dev stack, on a fresh clone with no repository-root `.env`, and must not read the developer's `.env`. It therefore:
  1. writes a fresh env file with mode 600 in a temporary directory, with generated Keycloak, database and admin UI secrets and no `dev-only-*` values, and removes it on exit;
  2. runs compose with the host's `OPENCG__*`, `KC_*` and `COMPOSE_*` variables removed from its environment, so neither values nor `COMPOSE_PROFILES` or `COMPOSE_ENV_FILES` leak in (the compose file passes `OPENCG__SMOKE__*` and `OPENCG__IDP__*` through, and their `dev-only-*` values would make the entrypoint exit);
  3. adds a small compose override that sets `env_file: !override []` on `pipeline`, `mcp-server`, `ingestion` and `admin-ui`. Compose reads every service's `env_file` while loading the project, even for inactive profiles, and a plain `env_file: []` merges instead of clearing (`!override` needs Compose 2.24.4 or later, which the script checks). It then starts only the named services, `up -d postgres keycloak`, with `--profile idp`; naming `postgres` starts it although it is in the `dev` profile;
  4. uses a separate compose project name per run (for example `opencg-idp-prod-check-production` and `-unset`), so each run imports into its own new database, and free host ports for Postgres and Keycloak (`OPENCG__POSTGRES__HOST_PORT`, `OPENCG__KEYCLOAK__HOST_PORT`), so it doesn't collide with the dev stack's 5432 and 8380;
  5. runs once with `OPENCG__ENVIRONMENT=production` and once with no `OPENCG__ENVIRONMENT` line, and asserts in each that Keycloak's log shows the realm was imported, not "already exists. Import skipped", so a leftover database can't produce a false green;
  6. in each run, checks that the entrypoint logged that the import sets anonymous registration off; that each anonymous payload gets `403` on both registration endpoints, the OIDC one (`/clients-registrations/openid-connect`) and Keycloak's native one (`/clients-registrations/default`): a `localhost` redirect URI, and no URIs with the client-credentials grant (native form: `serviceAccountsEnabled: true`); that the realm's client count, read through the admin API, is unchanged after them; that an administrator can create a public client with PKCE method `S256` through the admin API, and reads it back with that setting; and that a registration with an initial access token from the admin API gets `201`. The admin token and the initial access token go through mode-600 header files in the temporary directory, as in `tests/smoke/lib.sh`, never on a command line;
  7. tears each project down with `--profile dev --profile idp down -v --remove-orphans` (both profiles, as `make down-v` does, so `postgres` and its volume go too), after each run and again on exit, also on failure.

**The negative check must not pass for the wrong reason.** A `403` at limit `0` only proves something if the same request succeeds at the old limit. Task 1.1 therefore first sends the exact payloads, on both endpoints, at limit `200`, expects `201`, and confirms the no-URI client can mint a token with audience `opencg`. Only then does it confirm `403` at `0`. Task 3.3's deliberate failure run sends each payload independently, so one failing assertion doesn't hide the others.

`idp-prod-check` runs by hand during verification and on Keycloak image bumps, not in CI, because it adds two Keycloak starts to a job that already starts one. See open question 3.

### Measurement

This change does not touch retrieval and has no benchmark row. The benchmark arms and the comparison demo run in `dev`, where registration is unchanged, so their results can't move. It is kept if the smoke's two registration assertions and `make idp-prod-check` pass, and `make smoke` and `make e2e` stay green.

## Risks / Trade-offs

- **[Existing production realms stay open until the operator acts]** → `CHANGELOG.md`, `docs/OPERATIONS.md` and the entrypoint's log line point at the one-time step. An automatic fix is open question 4.
- **[Clients registered anonymously before the fix keep working]** → Lowering the limit doesn't remove them, and their registration access tokens pass the authenticated policies. The one-time step's second part reviews the realm's clients and deletes unexpected ones (D3).
- **[Operators must register each MCP client type by hand]** → One client per type, not per user, documented step by step. It is the same model already documented for Entra ID.
- **[MCP clients still try registration and fail with `403`]** → Keycloak advertises the registration endpoint for authenticated use. The troubleshooting note explains the `403`.
- **[A client created by hand keeps Keycloak's default full scope]** → Its tokens would carry built-in roles in `roles`. The documented steps turn full scope off; the policy acts only on the roles named in its data, so the extra roles add noise, not access.
- **[A client created by hand keeps direct access grants on]** → Anyone holding a public client's ID could then send a user's password straight to the token endpoint, bypassing the browser sign-in and any second factor configured there. The documented steps turn it off, and the password-grant scenario checks it.
- **[A `staging` stack used as a shared developer sandbox loses self-registration]** → Such a stack can use pre-registered clients. Setting `OPENCG__ENVIRONMENT=dev` instead brings back dev users, API keys and anonymous registration (including no-URI client-credentials clients) for a freshly imported realm, so it belongs only on a trusted network.
- **[Keycloak's Max Clients Limit counts all realm clients, not only anonymous ones]** → That is why `0` refuses everything. It also means the dev cap of 200 allows slightly fewer than 200 registrations, as it does today.
- **[Keycloak may change the policy's semantics in a later version, and Dependabot opens weekly compose image bumps]** → A comment by the pinned image in `docker-compose.yml` and the Keycloak bump step in `CONTRIBUTING.md` say to run `make idp-prod-check`. A reviewer can still miss it; open question 3 asks whether to run it in CI on such PRs.

## Migration Plan

1. Ship the realm and entrypoint change. New `staging` and `production` realms import with anonymous registration off.
2. Existing `staging` and `production` stacks whose realm was imported in `staging` or `production` apply the documented one-time step (admin console or `kcadm.sh`): set the limit to 0, then review the realm's clients and delete unexpected ones. Then they create users if needed and register their MCP clients as in D4. A stack whose realm was imported in `dev` recreates the `keycloak` database instead.
3. `dev` and `test` stacks need nothing.
4. Rollback: revert the commit. A realm imported with `0` keeps it until an administrator raises the limit in the console, which the same documentation describes.

## Open Questions

1. **Opt-in for anonymous registration in `staging`?** Some teams may want Claude Code users to self-register against a shared stack. This change offers no setting for it; an administrator can still raise the limit in the console. Should there be an operator setting, such as `OPENCG__KEYCLOAK__ANONYMOUS_REGISTRATION=on` with an explicit redirect-host allow-list?
2. **Ship pre-registered MCP clients in the realm?** The realm could carry disabled-by-default clients (`opencg-mcp-claude-code`, public; `opencg-mcp-claude-ai`, confidential, also used by Claude Desktop's connectors) with standard flow only, PKCE `S256` and full scope off, so operators only enable them, set redirect URIs and, for claude.ai, a secret. That widens the realm and its review surface, and would also fix claude.ai against a `dev` stack. This change documents manual creation instead.
3. **Run `make idp-prod-check` in CI?** Dependabot opens weekly pull requests that bump the compose images, including Keycloak, and a manual step on those is easy to miss. Options: keep it by hand (this proposal); run it in a CI job filtered to changes under `infra/keycloak/` or to the Keycloak image line; or run it in every `stack` run (about two extra Keycloak starts).
4. **Fix existing realms automatically?** A one-shot `make idp-restrict-registration` target could run D3's `kcadm.sh` command and print the clients that are not built-in or committed, leaving the deletion to the operator. That makes the first part a single command and the review a short list. It is small; it is left out only to keep the change to its item's Scope. The copy-pasteable command in D3 is long, which argues for the target.
5. **Cursor and Claude Desktop.** If the current Cursor release, or a Claude Desktop config-file entry, can't be given a fixed client ID, it can't use a `staging` or `production` stack with the bundled Keycloak. Is documenting that limit enough, or should open question 2 cover it?
6. **Size.** The item is sized S. With the spike, the production check script, the remediation command and the documentation, the work sits at the top of S and could run into M. If that is too much, two parts can move out without weakening the fix: `make idp-prod-check` could become a documented manual procedure (open question 3), and the remediation command could become the `make` target in open question 4 in a follow-up.
