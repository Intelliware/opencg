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

The URI check only examines URIs a client declares, so a client that declares none passes. Such a client, registered with `grant_types: ["client_credentials"]`, gets a service account and can mint tokens.

**Corrected by the spike (task 1.1):** those tokens do **not** carry audience `opencg`. Keycloak applies a client scope that has role scope mappings only when the subject holds one of the mapped roles, and the `opencg` scope maps `admin`, `reader` and `legal`, which an anonymous service account never has. The token has `scope: profile email`, no `aud` and no `roles`, so openCG rejects it at authentication (wrong audience), before OPA. It gains `aud: opencg` only if an administrator grants it a role. The proposal's "can mint accepted tokens" overstated this. What anonymous registration still allows is: up to 200 unvetted clients (on any of the three registration endpoints) filling the realm; authorization-code clients with local redirect URIs that a signed-in user's token would serve; and clients that stay active, with self-update rights, until someone deletes them. The change is still needed, for the security-review finding and these reasons.

## Goals / Non-Goals

**Goals:**
- No anonymous client registration in realms imported for `staging` or `production`, including when `OPENCG__ENVIRONMENT` is unset, and a documented step for realms imported earlier.
- `dev` and `test` keep self-registration, so the quickstart, smoke and e2e need no client set-up.
- Operators have documented steps to register MCP clients by hand.
- A check that proves both policies.

**Non-Goals:**
- Restricting anonymous registration on an operator's own IdP (Okta, Auth0, Entra ID). The documentation points out the risk; the configuration is theirs.
- An operator setting to re-enable anonymous registration in `staging` or `production` (owner decision 1).
- A committed, pre-registered MCP client in the realm (owner decision 2; follow-up `add-preregistered-mcp-clients`).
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

The realm is imported only when it doesn't exist, so a `staging` or `production` stack whose realm was imported before this change keeps a limit of 200. Automating the fix would mean the entrypoint starting Keycloak, waiting, and calling the admin API on every start, which changes the startup path for every deployment to cover a one-time migration. Instead, `docs/OPERATIONS.md` gives the fix in two forms (owner decision 4 wraps the command in `make idp-restrict-registration`):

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

**Clients already registered anonymously stay active.** Lowering the limit stops new registrations only. A client an outsider registered while the realm was exposed keeps its secret and its registration access token, which Keycloak checks against the authenticated policies, not the anonymous ones. A client-credentials client can keep minting tokens, though openCG rejects them for lacking audience `opencg` unless an administrator grants the client a role (Context); an authorization-code client with a local redirect URI keeps receiving a signed-in user's tokens; and every such client can keep updating itself. So the one-time step has a second part: list the realm's clients, and delete every client not on the list of expected clients and not registered by the operator on purpose. The list is the client IDs a fresh 26.8.1-1 import of the committed realm creates (Keycloak's built-ins, `opencg-admin-ui` and the disabled `opencg-smoke`, `opencg-smoke-reader` and `opencg-smoke-legal`), recorded in task 1.1 and copied verbatim into the documentation. The listing is a repository-root command of the same shape as the fix (`--profile idp exec -T keycloak sh -c '…'`, the same temporary config file and `trap`), running `kcadm.sh get clients -r opencg --fields clientId,id --format csv --noquotes`.

`CHANGELOG.md` flags both parts. `make down-v` and a fresh import also apply them, at the cost of the realm's data.

### D4. Document pre-registered MCP clients per client type

The MCP authorization flow works without registration when the client is given a client ID. Claude Code supports this with `claude mcp add --client-id <id> --callback-port <port>`, and claude.ai's custom connector has OAuth client ID and secret fields under advanced settings. `docs/OPERATIONS.md` gets one numbered procedure:

1. In the Keycloak admin console, create an OpenID Connect client per client type, for example `opencg-mcp-claude-code` and `opencg-mcp-claude-ai`.
2. Choose the client type and flows. Keep **Direct access grants** (the password grant) off, and leave **Standard flow** as the only flow:
   - for tools on the user's machine (Claude Code, and Cursor where its version accepts a client ID): client authentication off (a public client);
   - for claude.ai (and Claude Desktop's connectors, below), which runs the flow on its servers: client authentication on (a confidential client, with a secret entered in the connector).
3. Turn **Require PKCE** on with method `S256`.

   **Corrected against the 26.8.1 console (task 1.4):** the design assumed the wizard turns direct access grants on and offers PKCE only on the Advanced tab after saving. In the pinned image's admin console (`NewClientForm` defaults, read from the bundled admin UI) the wizard starts with client authentication off, standard flow on and direct access grants **off**, and its capability step has a **Require PKCE** switch that sets `S256` ("PKCE Method"). Full scope allowed is still on for new clients (step 5). The documented steps follow the 26.8.1 labels.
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
  1. writes fresh env files with mode 600 in a temporary directory, with generated Keycloak, database and admin UI secrets and no `dev-only-*` values, and removes them on exit. Since `split-keycloak-env` it writes the same pair an operator has, an `.env`-like file and an `.env.keycloak`-like one (`OPENCG__KEYCLOAK__DB_PASSWORD`, `OPENCG__KEYCLOAK__ADMIN_PASSWORD`), and passes both with `--env-file`;
  2. runs compose with the host's `OPENCG__*`, `KC_*` and `COMPOSE_*` variables removed from its environment, so neither values nor `COMPOSE_PROFILES` or `COMPOSE_ENV_FILES` leak in (the compose file passes `OPENCG__SMOKE__*` and `OPENCG__IDP__*` through, and their `dev-only-*` values would make the entrypoint exit);
  3. adds a small compose override that sets `env_file: !override []` on `pipeline`, `mcp-server`, `ingestion` and `admin-ui`. Compose reads every service's `env_file` while loading the project, even for inactive profiles, and a plain `env_file: []` merges instead of clearing (`!override` needs Compose 2.24.4 or later, which the script checks). It then starts only the named services, `up -d --build postgres keycloak`, with `--profile dev --profile idp`. **Corrected in implementation:** `--profile idp` alone is an invalid project (`keycloak` depends on `postgres`, which is only in `dev`), so both profiles are needed; naming the two services still starts nothing else. The override also gives `postgres` its own image tag, `opencg/postgres-age:idp-prod-check`, built from the checkout: since `split-keycloak-env`, Postgres creates Keycloak's role and database at first start from `OPENCG__KEYCLOAK__DB_PASSWORD` (`015_keycloak_db.sh`), and a developer's `opencg/postgres-age:local` can predate that script (the shared stack's did), while rebuilding that tag would change the dev stack's image;
  4. uses a separate compose project name per run and environment, with a random suffix (for example `opencg-idp-prod-check-production-1a2b3c4d`), so each run imports into its own new database and two checks on one Docker host never share a project, and free host ports for Postgres and Keycloak (`OPENCG__POSTGRES__HOST_PORT`, `OPENCG__KEYCLOAK__HOST_PORT`), so it doesn't collide with the dev stack's 5432 and 8380;
  5. runs once with `OPENCG__ENVIRONMENT=production` and once with no `OPENCG__ENVIRONMENT` line, and asserts in each that Keycloak's log shows the realm was imported (`Realm 'opencg' imported`), not `Realm 'opencg' already exists. Import skipped`, so a leftover database can't produce a false green. It waits for the realm's discovery document, not compose's health status: compose reports Keycloak healthy while it still answers `503 Bootstrap in progress` during the import;
  6. in each run, checks that the entrypoint logged that the import sets anonymous registration off; that each anonymous payload gets `403` from the Max Clients Limit (Keycloak's `error_description` names the policy, so a refusal by another policy doesn't count) on all three registration endpoints, the OIDC one (`/clients-registrations/openid-connect`), Keycloak's native one (`/clients-registrations/default`) and the SAML one (`/clients-registrations/saml2-entity-descriptor`): a `localhost` redirect URI, and no URIs with the client-credentials grant (native form: `serviceAccountsEnabled: true`), and a SAML entity descriptor with a `localhost` assertion consumer service; that the realm's client count, read through the admin API, is unchanged after them; that an administrator can create a public client with PKCE method `S256` through the admin API, and reads it back with that setting; and that a registration with an initial access token from the admin API gets `201`. The admin token and the initial access token go through mode-600 header files in the temporary directory, as in `tests/smoke/lib.sh`, never on a command line;
  7. tears each project down with `--profile dev --profile idp down -v --remove-orphans` (both profiles, as `make down-v` does, so `postgres` and its volume go too), after each run and again on exit, also on failure.

**The negative check must not pass for the wrong reason.** A `403` at limit `0` only proves something if the same request succeeds at the old limit. Task 1.1 therefore first sends the exact payloads, on every endpoint, at limit `200`, expects `201`, and confirms the no-URI client can mint a token. (That token turned out to carry no `opencg` audience; see Context. The check doesn't depend on it.) Only then does it confirm `403` at `0`. Task 3.3's deliberate failure run sends each payload independently, so one failing assertion doesn't hide the others.

`idp-prod-check` runs by hand during verification, and in a path-filtered CI job on pull requests that touch Keycloak (owner decision 3).

### Measurement

This change does not touch retrieval and has no benchmark row. The benchmark arms and the comparison demo run in `dev`, where registration is unchanged, so their results can't move. It is kept if the smoke's two registration assertions and `make idp-prod-check` pass, and `make smoke` and `make e2e` stay green.

## Risks / Trade-offs

- **[Existing production realms stay open until the operator acts]** → `CHANGELOG.md`, `docs/OPERATIONS.md` and the entrypoint's log line point at the one-time step. `make idp-restrict-registration` makes the step one command (owner decision 4).
- **[Clients registered anonymously before the fix keep working]** → Lowering the limit doesn't remove them, and their registration access tokens pass the authenticated policies. The one-time step's second part reviews the realm's clients and deletes unexpected ones (D3).
- **[Operators must register each MCP client type by hand]** → One client per type, not per user, documented step by step. It is the same model already documented for Entra ID.
- **[MCP clients still try registration and fail with `403`]** → Keycloak advertises the registration endpoint for authenticated use. The troubleshooting note explains the `403`.
- **[A client created by hand keeps Keycloak's default full scope]** → Its tokens would carry built-in roles in `roles`. The documented steps turn full scope off; the policy acts only on the roles named in its data, so the extra roles add noise, not access.
- **[A client created by hand has direct access grants on]** → Anyone holding a public client's ID could then send a user's password straight to the token endpoint, bypassing the browser sign-in and any second factor configured there. The 26.8.1 wizard defaults it off (task 1.4), but other Keycloak versions and imported client JSON may not; the documented steps say to keep it off, and the password-grant scenario checks it.
- **[A `staging` stack used as a shared developer sandbox loses self-registration]** → Such a stack can use pre-registered clients. Setting `OPENCG__ENVIRONMENT=dev` instead brings back dev users, API keys and anonymous registration (including no-URI client-credentials clients) for a freshly imported realm, so it belongs only on a trusted network.
- **[Keycloak's Max Clients Limit counts all realm clients, not only anonymous ones]** → That is why `0` refuses everything. It also means the dev cap of 200 allows slightly fewer than 200 registrations, as it does today.
- **[Keycloak may change the policy's semantics in a later version, and Dependabot opens weekly compose image bumps]** → A comment by the pinned image in `docker-compose.yml` and the Keycloak bump step in `CONTRIBUTING.md` say to run `make idp-prod-check`. The path-filtered CI job runs it on such pull requests (owner decision 3).

## Migration Plan

1. Ship the realm and entrypoint change. New `staging` and `production` realms import with anonymous registration off.
2. Existing `staging` and `production` stacks whose realm was imported in `staging` or `production` apply the documented one-time step (admin console or `kcadm.sh`): set the limit to 0, then review the realm's clients and delete unexpected ones. Then they create users if needed and register their MCP clients as in D4. A stack whose realm was imported in `dev` recreates the `keycloak` database instead.
3. `dev` and `test` stacks need nothing.
4. Rollback: revert the commit. A realm imported with `0` keeps it until an administrator raises the limit in the console, which the same documentation describes.

## Decisions by the owner

The proposal's open questions, decided at approval. Where a decision adds work, the tasks include it, and it overrides the earlier text of D3 and D5.

1. **Opt-in for anonymous registration in `staging`.** Decided by the owner, 2026-12-02: no operator setting. Anonymous registration stays off in `staging` and `production`; an administrator who needs it can still raise the limit in the console, as documented.
2. **Pre-registered MCP clients in the realm.** Decided by the owner, 2026-12-02: not in this change, which documents creating them by hand. Shipping pre-registered clients in the realm is a follow-up roadmap item, `add-preregistered-mcp-clients`.
3. **`make idp-prod-check` in CI.** Decided by the owner, 2026-12-02: a path-filtered CI job runs it on pull requests that change `infra/keycloak/**`, `tests/smoke/idp-prod-check.sh`, or `infra/compose/docker-compose.yml` (which carries the pinned Keycloak image, so Dependabot's weekly bumps trigger it). It still runs by hand during verification. This replaces D5's "not in CI"; the job is a separate workflow job, not a step in `stack`, so other pull requests pay nothing (task 3.5).
4. **Fixing existing realms.** Decided by the owner, 2026-12-02: add `make idp-restrict-registration`. It runs D3's remediation command against the running stack's `keycloak` and then prints the clients that are not on the expected list recorded in task 1.1, leaving deletion to the operator. `docs/OPERATIONS.md` documents the target as the main path, with the admin console as the alternative; the long copy-pasteable command is no longer needed in the docs (task 4.3).
5. **Cursor and Claude Desktop.** Decided by the owner, 2026-12-02: document the limit. If the current Cursor release, or a Claude Desktop config-file entry, can't take a fixed client ID, the documentation says it works only against a `dev` stack with the bundled Keycloak; `add-preregistered-mcp-clients` revisits them.
6. **Size.** Decided by the owner, 2026-12-02: the item stays S, and nothing moves to a follow-up. The CI job and the `make` target from decisions 3 and 4 are in scope.

## Implementation record

Recorded while building, 2026-12-08. Where an entry contradicts earlier text, the entry wins; the earlier text is corrected in place where it was short enough to do so.

### Rebased onto `split-keycloak-env`

The build order puts this change after `split-keycloak-env` (draft PR #17), which moved the bundled Keycloak's secrets from `.env` into `.env.keycloak`. The first rebase had no conflicts. The rebase onto the split's review round 3 (2026-12-10) had one, in `docs/OPERATIONS.md`, where both sides added text after the plain-compose paragraph; both were kept. What the split changes here:

- **Where the admin password lives.** `KC_BOOTSTRAP_ADMIN_PASSWORD` now comes from `OPENCG__KEYCLOAK__ADMIN_PASSWORD` in `.env.keycloak`. The remediation reads it from the container's environment, as planned, so only the compose command matters: `make idp-restrict-registration` uses the Makefile's `$(COMPOSE)`, which adds `--env-file .env.keycloak` when the file exists, and `$(PROFILES_ALL)` (both profiles, for the reason in D5 item 3).
- **The production check's env files.** It writes the `.env`/`.env.keycloak` pair (D5 item 1). It never runs `scripts/keycloak-env.sh`: that preflight guards the repository's `.env`, which the check never reads, and the Keycloak database comes from Postgres's first-start init instead.
- **Keycloak's database.** `015_keycloak_db.sh` (formerly SQL) creates the role and database at Postgres's first start when `OPENCG__KEYCLOAK__DB_PASSWORD` is set, and the preflight runs it again whenever the tooling starts Keycloak. The check therefore builds Postgres from the checkout under its own tag (D5 item 3). The documented "recreate only Keycloak's database" recipe runs the same preflight explicitly: stop `keycloak`, `DROP DATABASE keycloak`, `make db-apply SQL=015_keycloak_db.sh` (which always runs `scripts/keycloak-env.sh --keycloak`), then `docker compose … --profile dev --profile idp up -d --force-recreate keycloak`. Not `make up-d`: it runs the `--keycloak` preflight and adds the `idp` profile only when the issuer is unset or local (`BUNDLED_IDP` in the Makefile), so with a `staging`/`production` public issuer it neither recreates the database nor starts Keycloak (code review round 1; verified in a throwaway project with an `https://` issuer).
- **Production realms and `dev-only-*` values.** The entrypoint now refuses `dev-only-*` values from `.env.keycloak` too, and `.env.keycloak.example` tells production operators to delete the smoke and dev-user lines. The check's generated files hold only the two Keycloak secrets, so the refusal never trips.
- **Docs.** Every hand-written compose command in the new sections passes both `--env-file` flags, as `docs/OPERATIONS.md` requires since the split.

### What the spike settled (tasks 1.1 to 1.5)

All on throwaway compose projects (own names, ports and volumes), against the pinned 26.8.1-1 image, in production mode with an `https://` public URL where it mattered.

- **The value is `0`.** Keycloak accepts it at import, through the admin API (the request the console sends) and with `kcadm.sh update`. Every anonymous payload then gets `403` on both endpoints with `Policy 'Max Clients Limit' rejected request … max 0 clients per realm`, and the client count doesn't change. At `200` the same four payloads got `201`. (The SAML endpoint, found in the PR #18 review, behaves the same; see below.)
- **Expected clients.** A fresh import creates the same ten clients in `dev` and `production`: `account`, `account-console`, `admin-cli`, `broker`, `opencg-admin-ui`, `opencg-smoke`, `opencg-smoke-legal`, `opencg-smoke-reader`, `realm-management`, `security-admin-console`.
- **Tokens of an anonymous client-credentials client** carry no `opencg` audience (Context, corrected).
- **Authenticated paths at `0`.** The admin API creates clients, and a registration with an initial access token gets `201`. An anonymously registered client from before the change still mints tokens, and updates itself with its registration access token (`200`), as D3 assumed.
- **Discovery** still advertises `registration_endpoint`.
- **Log lines.** `Realm 'opencg' imported` and `Realm 'opencg' already exists. Import skipped`.
- **Dev.** Registering a localhost URI gets `201`, its registration access token `DELETE` gets `204`, and a non-local URI gets `403` from Trusted Hosts.
- **Hand-made clients** (task 1.4). With full scope allowed on, `roles` holds `reader`, `offline_access`, `uma_authorization` and `default-roles-opencg`, and `aud` adds `account`. With it off, `roles` is `["reader"]`. The password grant is refused when direct access grants are off. The console's defaults are in D4 (corrected).
- **The pinned image** has `sh` (bash), `sed`, `grep`, `sort`, `comm`, `tr`, `cut` and `mktemp`, and no `awk`, `jq`, `python3` or `curl`. `kcadm.sh` reads the password from `KC_CLI_PASSWORD`.

### The remediation as built (D3, owner decision 4)

- **A script file, not an inline `sh -c`.** `infra/keycloak/restrict-registration.sh` runs inside the container, fed on stdin with `exec -T keycloak sh -s`, like `make db-apply`, so it can be read, reviewed and unit-tested with a fake `kcadm.sh`.
- **No password in any argv.** The password goes through `KC_CLI_PASSWORD`, so it is not even in the container's process list. The `kcadm` config sits in a mode-700 temporary directory that a `trap` removes.
- **A replaced bootstrap admin.** `IDP_ADMIN_USER` and `IDP_ADMIN_PASSWORD`, which the Makefile passes to `exec` by name only, replace the bootstrap admin. A user without a password is refused rather than paired with the bootstrap password.
- **Behaviour.** It is idempotent ("already off"). It exits non-zero, naming the problem and changing nothing, when sign-in fails or there isn't exactly one anonymous `max-clients` component. It lists the clients not on the expected list and deletes none. When `opencg-smoke` is enabled the realm was imported in `dev` or `test`: it still turns registration off, so an exposed realm stops accepting registrations, then exits non-zero, because that realm must be recreated and `make idp-restrict-registration` must not read as success (code review round 1).
- **Verified** against a production-mode realm imported before the change, behind an `https://` public URL: it lowered the limit from 200 to 0, listed the anonymously registered clients and left no config file. It was also run through `make` from a copy of the tree, by project name.

### Code review round 1

Two reviewers, 2026-12-08. Fixed:

- **The recreate recipe.** Its final `make up-d` doesn't bring Keycloak back with a public issuer. The runbook now uses explicit steps, as in the "Keycloak's database" entry above.
- **Remediation on a dev-imported realm.** It exits non-zero, as in "Behaviour" above.
- **Signal handling.**
  - `idp-prod-check.sh`'s cleanup can't be interrupted, and `HUP`, `INT` and `TERM` exit 129, 130 and 143.
  - A failed `up` is torn down at once.
  - An unchecked `mktemp` now stops the run.
  - The remediation script's traps exit instead of carrying on with its temporary directory removed.
- **The initial-access-token check.** It also requires a `client_id`.
- **The password prompt.** The runbook's snippet for a replaced admin runs in a subshell, so `IDP_ADMIN_PASSWORD` doesn't stay in the operator's shell.
- **Troubleshooting heading.** It is now "Bundled Keycloak".
- **Missing tests.** The new ones cover:
  - other spellings of `OPENCG__ENVIRONMENT` (`DEV`, `Production`, `prod`, `dev `), which still exit 1 before any import;
  - an empty value, which means `production`;
  - a pre-set `OPENCG_KEYCLOAK_DCR_MAX_CLIENTS`, which the entrypoint overrides;
  - a remediation read-back that isn't 0;
  - the production check's teardown and signal paths.

### Human review on PR #18

The owner's reviewer, 2026-12-08. Fixed:

- **A hostile `clientId` could hide in the client review (blocking).** On the native endpoint a registrant chooses the `clientId`, and the internal `id` too. Both can contain line breaks and terminal escapes; a throwaway 26.8.1 realm accepted `account\nbroker`, ESC sequences, C1 and bidi characters, and an `id` of `a\nb`. The CSV listing went through `sort -u | comm -23`, so `account\nbroker` split into two expected names and vanished, and escapes reached the terminal.
  - The review now reads `--format json`, where `kcadm` escapes every control character and each value stays on one line, and compares one client at a time.
  - It checks that the number of clients read equals the number of objects listed. That check caught the missing final newline in `kcadm`'s output while this was built.
  - It prints each name and internal ID with every byte outside printable ASCII replaced by `?` (replaced by reversible `\xHH` escaping in the approval follow-up below).
  - It lists all clients in one call: 127 clients came back without pagination.
  - Remaining limit: nothing in the admin API marks a client as registered (`registrationAccessToken` isn't returned). If an expected client is deleted, a registrant could take its name, so the review notes any expected client that is missing.
- **The dev-realm check covered only `opencg-smoke`.** It now covers all three smoke clients and the seeded users `alice`, `bob` and `carol` with an `example.com` email. A real user who happens to be called `alice` isn't flagged. (The approval follow-up below matches by username or email instead.)
- **Fixed project names in `idp-prod-check`.** Each run's projects get a random suffix (item 4 above). Teardown failures fail the check and say how to finish. Cleanup first restores the original stdout and stderr: a signal's trap can fire inside a redirected function call, and cleanup's messages were going into a file it then deleted.
- **The SAML registration endpoint.** 26.8.1 has `/clients-registrations/saml2-entity-descriptor`, which accepted an anonymous entity descriptor with a `localhost` ACS URL at limit `200`. The Max Clients Limit refuses it at `0`, so the fix already covered it; the check and the spec now name it.
- **Leftover probe clients.** The smoke's exit trap deletes leftover probe clients with their own registration access tokens before removing the token files.
- **Credentials in the Makefile.** `$(value …)` tests the admin credentials, so a `$(…)` in a password no longer runs when `make` reads the line. That expansion was reproduced.
- **CI paths.** The workflow's paths include `Makefile` and `infra/postgres/**`.
- **Docs and spec.** `docs/MCP.md` says to run `claude mcp remove opencg` before re-adding with a client ID, and the spec states the 200-client cap in `dev`.

Follow-up notes with the approval, 2026-12-09. Fixed:

- **`?` collapsed distinct IDs.** `audit-é` and `audit-ñ` both printed as `audit-??`. The review now writes each byte outside printable ASCII as `\xHH`, with a `sed` script it generates using `printf`, since the image has no `awk` or `python3`. The values are still JSON-escaped, where a backslash is never followed by `x`, so a literal `\xC3` in a name prints as `\\xC3` and every printed ID is unique and reversible. Building the test found that `die` used `echo`, which some `sh` builds (macOS's among them) expand backslash escapes in, so an escaped `\x1B` in an error became a raw ESC again; `die` now uses `printf`.
- **Seeded dev users matched only by email.** A dev-imported realm where someone edited or cleared `alice`'s email, keeping the `dev-only-*` password, passed. A seeded user is now matched by exact username, or by exact `<name>@example.com` email under another username. The cost: a real user named `alice`, `bob` or `carol` makes the command exit non-zero; the runbook says so.
- **The production check's shared Postgres tag and silent leftovers.** The throwaway Postgres image is tagged with the run's suffix, so two checkouts on one host can't retag each other's image mid-run, and the tag is removed on exit. After each `down`, the check lists any container, volume or network still labelled with the project and fails if there is one, since Compose can warn and exit 0.
- **D3 overstated what a pre-existing anonymous client can do.** It said such a client mints tokens openCG accepts, contradicting Context; it now says what the client can still do.

Noted, no change: `make` reads three settings from `.env` at parse time, for every target. That block belongs to `split-keycloak-env`, nothing exports those values, and the check drops `OPENCG__*` before running compose.

### CI (owner decision 3)

The job is its own workflow, `.github/workflows/idp-prod-check.yml`, because GitHub's `paths` filter applies per workflow. A job-level filter would need a third-party action or a checkout-and-diff step on every pull request. The workflow runs on pull requests that change the paths in decision 3, plus `infra/postgres/init/015_keycloak_db.sh` (the check depends on it) and the workflow file itself, and on `workflow_dispatch`. It restores the `stack` job's Keycloak and OPA image cache by the same key, without saving it, and falls back to pulling Keycloak. It is not a required check, because a path-filtered required check would block every pull request that skips it.

### MCP clients (task 4.1, owner decision 5)

Each client's current documentation shows it can take a fixed client ID, so no client is limited to `dev`:

- **Claude Code:** `claude mcp add --transport http --client-id <id> --callback-port <port>`, redirect URI `http://localhost:<port>/callback`.
- **Cursor desktop:** `auth.CLIENT_ID` in `mcp.json`, redirect URI `http://localhost:8787/callback`. Releases before mid-2026 use `cursor://anysphere.cursor-mcp/oauth/callback`.
- **A Claude Desktop config-file entry through `mcp-remote`:** `--static-oauth-client-info` with a fixed port, redirect URI `http://localhost:<port>/oauth/callback`.
- **claude.ai and Claude Desktop's connectors:** "Your own OAuth client", redirect URI `https://claude.ai/api/mcp/auth_callback`.

claude.ai also offers its own Client ID Metadata Document (CIMD) instead of a client ID. Whether Keycloak can accept that is left to `add-preregistered-mcp-clients`.
