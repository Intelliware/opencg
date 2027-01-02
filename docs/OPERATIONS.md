# Operations

Operational runbook for the v0 stack (see [`bootstrap-thin-mvp`](../openspec/changes/archive/2026-11-10-bootstrap-thin-mvp/proposal.md) for the authoritative contract).

## Bringing the stack up

```bash
cp .env.example .env
make up-d    # build + start in the background
make ps      # check status
make logs    # follow combined logs
make down    # stop (keeps volumes); also removes the optional observability containers
make down-v  # stop + DELETE volumes (loses everything, incl. Prometheus/Tempo/Loki/Grafana data)
```

Prometheus, Tempo, Loki and Grafana are **not** started by `make up-d`. They are an optional overlay you turn on with `make up-obs`; see [Observability](#observability).

First start downloads the Postgres+AGE image, the Qdrant image, the Valkey image, and the Ollama image, and then pulls the configured embedding model (~270 MB for `nomic-embed-text`). Expect 3–5 minutes on a typical laptop.

## Production-shaped local stack

Use this profile, `local-prod`, to see openCG run the way it must run in production, on your own machine: sign-in through OIDC only, no API keys, no dev users, and no data store reachable from the host. It is for trying and checking openCG, not a deployment: it has no TLS, no backups and no external identity provider. Banks that trial openCG usually ask to see this shape first.

`local-prod` is the same compose file as `dev` plus an overlay, run as its own project (`opencg-local-prod`) with its own volumes. Its Keycloak imports the realm fresh in production mode, so it never inherits a dev realm, users or registered clients. It needs Docker Compose v2.24.0 or later and Compose service images built from your checkout.

What it forces, whatever your env file says:

- `OPENCG__ENVIRONMENT=production` on every openCG service and on Keycloak.
- `OPENCG__AUTH__MODE=oidc` against the bundled Keycloak on the pipeline, ingestion, MCP server and admin UI.
- An empty API-keys file and no MCP bearer token on the pipeline, ingestion and MCP server.
- Keycloak starts first: the other services wait until it is healthy.
- Only the admin UI (`3300`), the MCP server (`8481`) and Keycloak (`8580`) publish a port, on `OPENCG__BIND_ADDRESS`. Postgres, Qdrant, Valkey, Ollama, the OTel collector, OPA, the pipeline and ingestion are reachable only on the compose network. Use `docker compose -p opencg-local-prod exec ingestion ...` to run the ingestion CLI.
- No Prometheus, Tempo or Grafana.

The default host ports differ from `dev`'s, so both stacks can run side by side.

Start it:

1. Run `make local-prod-init`. It writes `.env.local-prod` and `.env.local-prod.keycloak` from their templates with fresh random secrets and mode `600`. It never overwrites a file and never prints a secret. The stack reads only these two files, never `.env` or `.env.keycloak`.
2. Run `make up-local-prod`. A preflight (`scripts/check-production-env.py`) first refuses an env file that is not production-shaped, one line per problem and never a value: a `dev-only-*` value, a secret left at its public default, a missing secret, an API-keys file, a Keycloak-only setting in the app file, or a non-loopback bind address. Then it builds, starts and waits until every service is healthy.
3. Open `http://localhost:3300` and sign in. In production mode the realm has no users: create one in the Keycloak admin console at `http://localhost:8580/admin` (user `admin`, password `OPENCG__KEYCLOAK__ADMIN_PASSWORD` from `.env.local-prod.keycloak`).

Check it:

- `make check-local-prod` renders the profile and fails if a guard, a port restriction or a no-source-mount rule is lost. It needs no running stack and runs in CI.
- `make smoke-local-prod` checks the running stack: the forced settings in each container, no published port on the eight internal services, the dev users absent, `401` for a missing token or an API key, anonymous client registration refused, and a successful MCP `retrieve` with a temporary client that it creates and always deletes.

Stop it with `make down-local-prod`; add `V=1` to delete its volumes too.

Because it uses plain HTTP, `local-prod` keeps the bind address on loopback and the admin UI's session cookie is not marked `Secure`. A real deployment needs TLS in front of it, an identity provider you operate, and backups. Pointing `local-prod` at an external identity provider is not supported.

## Hot reload

`make up-hot` starts the `dev` stack with each service's `src` folder mounted read-only and run under a file watcher, so a saved change shows up without rebuilding an image. The pipeline and ingestion service restart under `uvicorn --reload`; the MCP server runs under `tsx watch` and the admin UI under `next dev`. Use it only while editing: `make up-d`, smoke, e2e, CI and the benchmark all run built images.

Edits to the shared TypeScript package (`packages/shared`) still need a rebuild, because the Node services import its built output: run `docker compose -f infra/compose/docker-compose.yml -f infra/compose/docker-compose.hot-reload.yml --profile dev build` and then `make up-hot` again. A change that works under `next dev` can still fail `next build`, so run `make up-d` before you open a pull request.

## Demo packs

`make demo-up`, `make demo-seed`, `make demo-reset` and `make demo-smoke` run the wealth, payments and retail showcase: synthetic content in `demo/packs/`, demo personas in the bundled Keycloak, and per-persona scripts. All of it works only with `OPENCG__ENVIRONMENT=dev`. See [`docs/DEMO.md`](./DEMO.md).

## Network exposure and host ports

Every published port binds to `OPENCG__BIND_ADDRESS`, which defaults to `127.0.0.1`, so nothing is reachable from other machines unless you change it. Set it to `0.0.0.0` only on purpose, and only after setting real passwords and tokens (see [`SECURITY.md`](../SECURITY.md)). In `none` auth mode the pipeline and ingestion APIs have no authentication, which is why services refuse a non-loopback bind address in that mode.

Each host port can be moved in `.env` to dodge a collision; the container ports never change:

| Service | Variable | Default host port | Container port |
|---|---|---|---|
| Admin UI | `OPENCG__ADMIN_UI__HOST_PORT` | 3000 | 3000 |
| Pipeline | `OPENCG__PIPELINE__HOST_PORT` | 8000 | 8000 |
| Ingestion | `OPENCG__INGESTION__HOST_PORT` | 8100 | 8100 |
| MCP server (HTTP `/mcp` and health) | `OPENCG__MCP__HOST_PORT` | 8181 | 8080 |
| Postgres | `OPENCG__POSTGRES__HOST_PORT` | 5432 | 5432 |
| Qdrant HTTP / gRPC | `OPENCG__QDRANT__HOST_PORT` / `OPENCG__QDRANT__GRPC_HOST_PORT` | 6333 / 6334 | 6333 / 6334 |
| Valkey | `OPENCG__VALKEY__HOST_PORT` | 6379 | 6379 |
| Ollama | `OPENCG__OLLAMA__HOST_PORT` | 11435 | 11434 |
| OTel Collector OTLP HTTP / health | `OPENCG__OTEL__HTTP_HOST_PORT` / `OPENCG__OTEL__HEALTH_HOST_PORT` | 4318 / 13133 | 4318 / 13133 |
| Gated admin UI (e2e overlay only) | `OPENCG__ADMIN_UI_GATED__HOST_PORT` | 3001 | 3000 |
| Grafana (observability overlay only, `make up-obs`) | `OPENCG__GRAFANA__HOST_PORT` | 3030 | 3000 |
| Prometheus (observability overlay only) | `OPENCG__PROMETHEUS__HOST_PORT` | 9090 | 9090 |
| Tempo query API (observability overlay only) | `OPENCG__TEMPO__HOST_PORT` | 3200 | 3200 |
| Alertmanager (observability overlay only) | `OPENCG__ALERTMANAGER__HOST_PORT` | 9093 | 9093 |

Ollama defaults to 11435 so it doesn't shadow a native Ollama app on 11434. The `curl` examples below use the default ports; substitute yours if you moved them. `make smoke` and `make e2e` read the same host-port variables from `.env`, and the Keycloak credentials they sign in with from `.env.keycloak`.

## Authentication and access control

openCG has two auth modes, set once for every service with `OPENCG__AUTH__MODE`:

| Mode | Who you are | When to use it |
|---|---|---|
| `none` (default) | Every request runs as the stub identity (`OPENCG__IDENTITY__PRINCIPAL` / `ROLES` / `OPENCG__TENANT`, default `local-dev` / `admin,reader` / `default`). The admin UI shows an "Unauthenticated mode" banner. | A single-user stack on your own machine. Services **refuse to start** in this mode if `OPENCG__BIND_ADDRESS` is not a loopback address. |
| `oidc` | Every request except `/healthz`, `/readyz`, `/metrics` and the admin UI's sign-in routes needs an access token from one OpenID Connect issuer. Identity comes only from the token. | Anything shared, and every non-dev deployment. |

Policy runs in **both** modes: OPA decides what each identity may see and do, so turning on OIDC changes who you are, not which rules apply.

`OPENCG__ENVIRONMENT` (`dev`, `test`, `staging` or `production`) names the deployment. An **unset value means `production`**, in every service and in the compose stack; `.env.example` sets `dev`. An `.env` written from scratch without this line therefore gets no dev users, no API keys, no dev-only secrets and, in the bundled Keycloak, no anonymous client registration.

### Using the bundled Keycloak

The stack includes a Keycloak service so you can run OIDC without your own IdP. It runs in the same compose project, keeps its data in its own `keycloak` database on the stack's Postgres, and is only started in `oidc` mode. In `.env`:

```bash
OPENCG__AUTH__MODE=oidc
OPENCG__AUTH__OIDC__ISSUER=http://localhost:8380/realms/opencg
OPENCG__AUTH__OIDC__INTERNAL_URL=http://keycloak:8080/realms/opencg
OPENCG__ADMIN_UI__PUBLIC_URL=http://localhost:3000   # match OPENCG__ADMIN_UI__HOST_PORT
```

Then `make up-d` (it adds the `idp` profile itself). Keycloak is at <http://localhost:8380> (admin console user `admin`, password `OPENCG__KEYCLOAK__ADMIN_PASSWORD`).

- **Realm `opencg`:** roles `admin`, `reader`, `legal`; the admin UI client `opencg-admin-ui`; service accounts `opencg-smoke` (admin, reader), `opencg-smoke-reader` (reader) and `opencg-smoke-legal` (reader, legal) for smoke, e2e and scripts, and `opencg-smoke-prune` (admin, reader, legal) for the fixture prune.
- **Dev users** `alice` (admin, reader), `bob` (reader) and `carol` (reader, legal) are imported **only** when `OPENCG__ENVIRONMENT` is `dev` or `test`. In `staging`/`production` the realm has no users and the smoke clients are disabled.
- **Client registration:** MCP clients such as Claude Code sign in by registering an OAuth client on the fly, with no credentials ("anonymous dynamic client registration"). The realm allows that **only** when it was imported with `OPENCG__ENVIRONMENT` set to `dev` or `test`, and only for clients whose URIs are all on `localhost`, `127.0.0.1` or `host.docker.internal`. Imported for `staging` or `production` (or unset), it refuses every anonymous registration, and an administrator registers each MCP client type once; see [Registering MCP clients by hand](#registering-mcp-clients-by-hand). Keycloak's log says which setting the import applies. A realm imported before this rule existed keeps its old policy; see [Turning off registration in an existing realm](#turning-off-registration-in-an-existing-realm).
- **Secrets:** Keycloak's passwords and client secrets live in a second file, `.env.keycloak` (template: `.env.keycloak.example`, gitignored like `.env`). Compose reads it only to fill in variables: Keycloak gets its secrets by name, Postgres gets only `OPENCG__KEYCLOAK__DB_PASSWORD`, and no openCG service gets any of them. The admin UI's client secret, `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET`, stays in `.env`, because the admin UI needs it. With `OPENCG__ENVIRONMENT=dev` or `test`, `make up-d`, `make smoke`, `make e2e` and `make demo-up` copy the example the first time they start Keycloak. In any other environment they stop and ask you to create it.
- **Public values:** the `dev-only-…` values in both example files are public; change all of them before Keycloak is reachable from any network. Outside `OPENCG__ENVIRONMENT=dev` or `test` (an unset value means `production`), each process **refuses to start** while a variable in its own environment still starts with `dev-only-`, and the message names the variables. Keycloak checks every `OPENCG__*` and `KC_*` variable it gets, including those from `.env.keycloak`. Keycloak reads them at the first realm import, so changing them later needs `make down-v` or the Keycloak console.
- **Production with the bundled Keycloak:** delete or replace the seven smoke and dev-user lines in `.env.keycloak` (`OPENCG__SMOKE__*`, `OPENCG__SMOKE_READER__*`, `OPENCG__SMOKE_LEGAL__*`, `OPENCG__SMOKE_PRUNE__*` and `OPENCG__IDP__*`). Keycloak doesn't use them there, but it still refuses their public values.
- **Why two URLs:** browsers reach Keycloak at the public issuer (`localhost:8380`), containers at `keycloak:8080`. Tokens always carry the public issuer; `INTERNAL_URL` is only where services fetch discovery and keys.
- **Keycloak's database:** whenever the stack starts Keycloak, it first gives Postgres the database password and creates the `keycloak` role and database if they are missing. The first time, on a stack that ran without Keycloak, this recreates the Postgres container once; its data volume is kept, and the command says so first. `make db-apply SQL=015_keycloak_db.sh` runs the same step on its own.

To run compose yourself with the bundled Keycloak, pass both files before the subcommand. This needs Docker Compose v2.17 or later (`docker compose version`):

```bash
docker compose -f infra/compose/docker-compose.yml --env-file .env --env-file .env.keycloak \
  --profile dev --profile idp up -d
```

A plain compose command skips the checks that `make` runs first. A Keycloak line still left in `.env` doesn't reach any openCG service even then, because no service's settings list names it, but `make` refuses it, so delete or move it; see [Moving Keycloak secrets to .env.keycloak](#moving-keycloak-secrets-to-envkeycloak).

It also skips the Keycloak database step. If your stack has already run without the bundled Keycloak, its Postgres has neither the database password nor the `keycloak` role, so run `make db-apply SQL=015_keycloak_db.sh` once before your first two-file command. It gives Postgres the password and creates the role and database; Keycloak then starts against them.

### Registering MCP clients by hand

Read this if you run the bundled Keycloak in `staging` or `production`, or connect claude.ai to it. There, MCP clients can't register themselves, so you create one Keycloak client per kind of MCP client, once, and every user of that kind shares it. Each user still signs in as themselves, and their roles decide what they see. The kind decides two settings, client authentication and the redirect URI, which is where Keycloak sends the browser back after sign-in:

| MCP client | Client authentication | Redirect URI |
|---|---|---|
| Claude Code | Off (a public client) | `http://localhost:<port>/callback`, with the port you pass as `--callback-port` |
| Cursor (desktop app) | Off | `http://localhost:8787/callback`; releases before mid-2026 use `cursor://anysphere.cursor-mcp/oauth/callback` |
| Claude Desktop, through a `claude_desktop_config.json` entry that runs `mcp-remote` | Off | `http://localhost:<port>/oauth/callback`, with the port you give `mcp-remote` |
| claude.ai, and Claude Desktop's connectors (Settings → Connectors) | On (a confidential client, with a secret) | `https://claude.ai/api/mcp/auth_callback` |

claude.ai's callback is not a local address, so with the bundled Keycloak it always needs a client created this way, in `dev` too. Clients change these URIs from time to time: if sign-in fails with a redirect URI mismatch, compare the `redirect_uri` in the browser's address bar with the client's list.

Before you start, the realm needs users. A realm imported for `staging` or `production` has none: in the admin console, open realm `opencg` → **Users** → **Add user**, set a password on the **Credentials** tab, and on **Role mapping** assign `reader` (and `admin`, or a confidential domain role such as `legal`, where needed). You can connect a directory under **User federation** instead; see [Keycloak's user management guide](https://www.keycloak.org/docs/latest/server_admin/index.html#assembly-managing-users_server_administration_guide).

Then, for each kind of MCP client:

1. In the admin console (`OPENCG__KEYCLOAK__PUBLIC_URL`/admin, user `admin`), open realm `opencg` → **Clients** → **Create client**. Keep **OpenID Connect**, enter a **Client ID** such as `opencg-mcp-claude-code`, and click **Next**.
2. Set **Client authentication** as the table says. Under **Authentication flow**, leave **Standard flow** as the only flow. In particular keep **Direct access grants** off: it would let anyone holding the client ID send a user's password straight to Keycloak, skipping the browser sign-in. Turn **Require PKCE** on and keep **PKCE Method** at `S256`. Click **Next**.
3. Enter the client's **Valid redirect URIs** from the table, and click **Save**.
4. On the **Client scopes** tab, open `<client-id>-dedicated` → **Scope**, and turn **Full scope allowed** off. Keycloak turns it on for every new client, and then the token's `roles` claim also carries built-in roles such as `offline_access` and `default-roles-opencg`.
5. Leave the default client scopes as they are: they include `opencg`, which puts the `opencg` audience and the user's roles in the token.
6. For claude.ai, copy the secret from the **Credentials** tab.
7. Enter the client ID (and, for claude.ai, the secret) in the MCP client, as [`MCP.md`](./MCP.md#signed-in-mode-opencg__auth__modeoidc) shows for each one.

Success looks like a user signing in through the client, the client listing openCG's tools, and a `retrieve_for_context` call returning results. The token's `roles` claim then holds only that user's openCG roles, for example `["reader"]`.

The `opencg` client scope passes on only the roles it maps, which are `admin`, `reader` and `legal`. If you add a confidential domain role, also map it into that scope (**Client scopes** → `opencg` → **Scope** → **Assign role**), or tokens silently lack it and the user is denied that domain.

### Turning off registration in an existing realm

Read this if your bundled Keycloak runs in `staging` or `production` and its realm was imported by an openCG version that allowed anonymous registration everywhere. Keycloak imports the realm only once, so that realm still accepts self-registration from anyone who can reach it, and clients registered that way stay active. Do this once:

1. With the stack running, run `make idp-restrict-registration`. It signs in as the bootstrap admin from the Keycloak container's environment, sets the realm's anonymous **Max Clients Limit** to 0, and prints `anonymous client registration is now off` (or `already off`). It never deletes anything. If you replaced the bootstrap admin, name your administrator instead and type their password at the silent prompt. The parentheses run it in a subshell, so the password doesn't stay in your shell afterwards:

   ```bash
   (printf 'Keycloak admin password: ' && IFS= read -rs IDP_ADMIN_PASSWORD && echo && export IDP_ADMIN_PASSWORD && IDP_ADMIN_USER=<admin-user> make idp-restrict-registration)
   ```

2. Check that registration is off. This must print `403`:

   ```bash
   curl -s -o /dev/null -w '%{http_code}\n' -H 'content-type: application/json' \
     -d '{"redirect_uris":["http://localhost:33418/callback"],"token_endpoint_auth_method":"none"}' \
     "<keycloak-public-url>/realms/opencg/clients-registrations/openid-connect"
   ```

3. Review the clients the command listed as ones a fresh import doesn't create. A fresh import creates exactly these: `account`, `account-console`, `admin-cli`, `broker`, `opencg-admin-ui`, `opencg-smoke`, `opencg-smoke-legal`, `opencg-smoke-prune`, `opencg-smoke-reader`, `realm-management` and `security-admin-console`. Self-registered clients usually have a random ID. Each listed client shows its name and its internal ID, the one in the client's admin console URL. A registrant chooses both, so the command prints them as Keycloak escapes them (`\n`, `\u001B`), with any other unusual byte shown as `\xHH` (so `é` prints as `\xC3\xA9`); use the internal ID to find the client. Delete every listed client you didn't create on purpose: **Clients** → the client → **Action** → **Delete**. Lowering the limit doesn't remove them, and they keep working until you do.

In the admin console instead, open realm `opencg` → **Clients** → the **Client registration** tab. Under **Anonymous access polices** (Keycloak's spelling), open **Max Clients Limit**, set the limit to `0` and save, then do steps 2 and 3. **Don't delete the anonymous access policies** to turn registration off: with no anonymous policies, Keycloak applies none and accepts every registration.

A realm imported with `OPENCG__ENVIRONMENT=dev` or `test` is not fixed this way. It also holds the dev users (`alice`, `bob` and `carol` at `example.com`) and the four smoke clients, with their public `dev-only-…` passwords and secrets. On such a realm the command still turns registration off, then stops with an error naming every enabled smoke client and dev user it found. Recreate Keycloak's database instead, so the realm is imported again for your environment. `make down-v` does that but deletes every volume, including the catalogue.

The command counts a user as a dev user if its username is `alice`, `bob` or `carol`, or its email is one of theirs at `example.com`, because either may have been edited while the dev password stayed. If the error names only a real user of yours, such as your own `alice`, your realm wasn't imported in dev: registration is already off, and you can ignore the error.

To keep the catalogue, recreate only Keycloak's database. First set `OPENCG__ENVIRONMENT` in `.env` to the environment the realm is for, and give `.env.keycloak` real values without the smoke and dev-user lines. Then, from the repository root:

1. Stop Keycloak:

   ```bash
   docker compose -f infra/compose/docker-compose.yml --env-file .env --env-file .env.keycloak --profile dev --profile idp stop keycloak
   ```

2. Drop its database:

   ```bash
   docker compose -f infra/compose/docker-compose.yml --env-file .env --env-file .env.keycloak --profile dev \
     exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "DROP DATABASE keycloak"'
   ```

3. Create an empty one, with the password from `.env.keycloak`: `make db-apply SQL=015_keycloak_db.sh`.
4. Start a new Keycloak container, which imports the realm:

   ```bash
   docker compose -f infra/compose/docker-compose.yml --env-file .env --env-file .env.keycloak --profile dev --profile idp up -d --force-recreate keycloak
   ```

Don't use `make up-d` for steps 3 and 4. It starts the bundled Keycloak only when the issuer is unset or points at `localhost`, `127.0.0.1` or `keycloak`. With a public issuer, as in `staging` and `production`, it neither recreates the database nor starts Keycloak.

Success is Keycloak's log (`docker compose … logs keycloak`) showing `realm import sets anonymous client registration off` and `Realm 'opencg' imported`, and the `curl` check earlier in this section printing `403`. Every Keycloak user, client and session is gone, so create users and MCP clients as in [Registering MCP clients by hand](#registering-mcp-clients-by-hand).

### Connecting your own IdP (Entra ID, Okta, Auth0, Keycloak)

On Kubernetes, the same settings go in the Helm chart's values; see [Running openCG on Kubernetes](./KUBERNETES.md), including how to turn off anonymous registration in each provider.

Set the public issuer and leave `INTERNAL_URL` unset:

```bash
OPENCG__AUTH__MODE=oidc
OPENCG__AUTH__OIDC__ISSUER=https://login.microsoftonline.com/<tenant-id>/v2.0
OPENCG__AUTH__OIDC__AUDIENCE=opencg            # the `aud` your IdP puts in access tokens
OPENCG__AUTH__OIDC__PRINCIPAL_CLAIM=preferred_username   # falls back to `sub`
OPENCG__AUTH__OIDC__ROLES_CLAIM=roles          # dotted path: realm_access.roles, groups, ...
OPENCG__AUTH__OIDC__TENANT_CLAIM=              # empty = OPENCG__TENANT; when set, tokens without it get 401, and its value must be in OPENCG__TENANCY__TENANTS
OPENCG__ADMIN_UI__OIDC__CLIENT_ID=<admin UI client id>
OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET=<secret>
OPENCG__ADMIN_UI__PUBLIC_URL=https://opencg-admin.example.com
OPENCG__MCP__PUBLIC_URL=https://opencg-mcp.example.com
```

Register with the IdP:

1. **An API / resource with audience `opencg`.** Access tokens must carry it in `aud`, be signed with RS256 or ES256, and include the roles claim you configured. Role values must match the policy data (`admin`, `reader`, and one per confidential domain, e.g. `legal`).
2. **The admin UI** as a confidential web client: authorization code with PKCE, redirect URI `${OPENCG__ADMIN_UI__PUBLIC_URL}/api/auth/callback`, post-logout redirect `${OPENCG__ADMIN_UI__PUBLIC_URL}/`, refresh tokens on.
3. **MCP clients.** The MCP server publishes `/.well-known/oauth-protected-resource`, which points OAuth clients (claude.ai, Claude Code) at your issuer. For a shared deployment, pre-register one client per kind of MCP client and enter its client ID in the client, as in [Registering MCP clients by hand](#registering-mcp-clients-by-hand): public clients with PKCE for tools on the user's machine, a confidential client for claude.ai. Rely on your IdP's anonymous dynamic client registration (Keycloak, Okta and Auth0 offer it) only if you restrict who and what may register, for example to known redirect hosts; otherwise anyone who reaches the IdP can create clients. Blocking the registration endpoint at a proxy also blocks registration with an initial access token and clients updating themselves. **Entra ID has no dynamic registration**, so there you always pre-register an app registration per MCP client:
   - In Entra ID, create an app registration (public client for Claude Code / Cursor; web for claude.ai with its documented redirect URI), add the API permission for the `opencg` API, and assign app roles `reader`/`admin` to users or groups.
   - Set `OPENCG__AUTH__OIDC__ROLES_CLAIM=roles` (Entra puts app roles there).
   - In the client, add the MCP server URL `${OPENCG__MCP__PUBLIC_URL}/mcp` and supply the client ID when asked.
4. **Scripts and services** use the client-credentials grant and send `Authorization: Bearer <token>`.

Services fetch the issuer's keys from its discovery document, cache them, and refetch at most every 30 s when a token names an unknown key, so key rotation needs no restart. Failed authentications return `401` with `token_missing`, `token_expired`, `token_invalid`, `issuer_unreachable` or `api_key_disabled`, and count in `opencg_auth_failures_total{service,reason}`. Tokens are never logged.

### API keys (dev only)

For tools that cannot do OAuth, named API keys work **only when `OPENCG__ENVIRONMENT=dev`**, in either mode:

```bash
make api-key NAME=my-script ROLES=reader        # prints the key once, and its file entry
```

Put the printed entry in a JSON list in a file and point `OPENCG__AUTH__API_KEYS_FILE` at it. Only the key's SHA-256 is stored. Clients send `Authorization: Bearer ock_…`; requests are audited with `auth_method = "api_key"` and go through the same policy as any other principal. Outside `dev`, a configured key file, or `OPENCG__MCP__HTTP_TOKEN` (now a legacy dev-only key), stops the pipeline, ingestion and MCP server from starting, and an `ock_` bearer gets `401 api_key_disabled`.

### Policy (OPA)

The `opa` service evaluates two packages from `infra/opa/` (mounted read-only):

- `opencg.entitlement`: one decision per retrieval candidate. `public` and `internal` need `reader` or `admin`; `confidential:<domain>` needs the role `<domain>` and the domain must be listed in `confidential_domains` in `infra/opa/data/opencg.json`; anything else is denied as `unknown_classification`. The demo stack also loads the demo's domains from `infra/opa/demo/` (see [DEMO.md](./DEMO.md)); no other stack does. Denied candidates are removed before the token budget.
- `opencg.admin`: one decision per API action (`retrieve`, `search.vector`, `audit.read`, `audit.search`, `audit.legal_hold`, `audit.replay`, `audit.replay_as`, `entity.read`, `entity.edit`, `entity.rate`, `entity.tombstone`, `graph.read`, `graph.write`, `graph.import`, `vocab.write`, `ingestion.read`, `ingestion.run`, `sandbox.chat`). `reader` gets `retrieve`, `search.vector`, `sandbox.chat`, every `*.read` and `entity.rate` (rating a document's understanding); `admin` gets everything; unknown actions are denied.

- `opencg.admin`: one decision per API action (`retrieve`, `search.vector`, `audit.read`, `audit.search`, `audit.legal_hold`, `entity.read`, `entity.edit`, `entity.rate`, `entity.tombstone`, `graph.read`, `graph.write`, `graph.import`, `vocab.write`, `ingestion.read`, `ingestion.run`, `sandbox.chat`, `feedback.submit`). `reader` gets `retrieve`, `search.vector`, `sandbox.chat`, every `*.read` `entity.rate` (rating a document's understanding) and `feedback.submit` (rating a retrieval); `admin` gets everything; unknown actions are denied.

Entitlement applies wherever catalog content leaves the pipeline: `/retrieve`, `/search/vector`, `GET /entities` and `GET /entities/sources` (denied rows are neither listed nor counted), `GET /entities/{id}` (a denied entity is a `404`, like a missing one) and every graph route. Graph concepts and edges are judged by the documents behind them, so a reader sees only what readable documents say; see [Who sees which graph items](./ARCHITECTURE.md#who-sees-which-graph-items). There is no bypass for `admin`: an admin without the `legal` role doesn't see a concept that only `confidential:legal` documents mention.

The entity list, the source counts and vector search don't send each row to OPA. They ask the `classification_filter` rule in `opencg.entitlement` once per request for the classifications the caller may see, and filter in Postgres and Qdrant. The rule is built from the same rules as the per-candidate decision, so the two always agree, as long as one condition holds:

- **Entitlement depends only on a row's classification and the caller's roles.** No rule may read an entity's id, source or URI. `make opa-test` checks this: it fails if `classification_filter` and the per-candidate decision disagree, or if two candidates that differ only in id, source or URI get different decisions. A policy that needs other attributes needs its own change, because these routes would then have to decide row by row again.

OPA's own REST API is locked down: OPA runs with `--authorization=basic` and `infra/opa/policies/system_authz.rego` allows only `POST /v1/data/opencg/...` decision queries and `GET /health`. Any attempt to change policy or data through the API (`PUT /v1/data/...`, `PUT /v1/policies/...`) gets `401`. The debugging port (`OPENCG__OPA__HOST_PORT`, default 8281) is always bound to `127.0.0.1`, whatever `OPENCG__BIND_ADDRESS` is.

To change the rules, edit `infra/opa/policies/*.rego` or `infra/opa/data/opencg.json`, run `make opa-revision` (the revision is a hash of the policy and data files and is written into every audit decision), then `make opa-test`, and restart `opa`. If OPA is down, slow (`OPENCG__OPA__TIMEOUT_MS`, default 2000) or returns a partial answer, requests are **denied**: `/retrieve` returns `503 policy_unavailable` and still writes an `outcome = "error"` audit row, and the entity, vector-search and graph routes return `503` with the same generic body, never the policy client's error text. The admin UI's graph pages then say the access policy is unavailable instead of showing an empty graph.

To label content, ingest with a classification: `opencg-ingest git <url> --classification confidential:legal` (CLI) or `{"repo_url": …, "classification": "confidential:legal"}` on `POST /run/git` (admin UI "Run now").

### Access audit log

`opencg.access_audit_log` records every **denied** request and every **allowed state-changing** action (`entity.tombstone`, `entity.edit`, `entity.rate`, `graph.write`, `vocab.write`, `ingestion.run`, `audit.legal_hold`, `audit.replay`) with the principal, roles, auth method, action, resource, decision, reason and policy revision. Graph, tombstone, description-edit, rating, legal-hold and replay rows are written in the same transaction as the change. Reads and failed authentications are not recorded there (they are in `audit_log` and the metrics). Like the other audit tables it is append-only: `UPDATE`, `DELETE` and `TRUNCATE` raise errors. On an existing volume, create it with `make db-apply SQL=070_access_audit.sql`; the pipeline's and the ingestion service's `/readyz` report `503` until then, naming every missing table or column and the script that adds it (`060_audit_cost.sql` for the cost columns, `070_access_audit.sql` for this table and `audit_log.auth_method`).

### Migrating from the stopgaps

The shared-password admin UI gate and the MCP OAuth stopgap are **removed**. A service refuses to start if `OPENCG__ADMIN_UI__PASSWORD` or `OPENCG__MCP__OAUTH_PASSWORD` is set, so no deployment silently becomes open.

1. Remove both variables from `.env`. Keep `OPENCG__AUTH__MODE=none` on loopback-only stacks if that is all you need (`OPENCG__MCP__HTTP_TOKEN` still works there, in `dev` only).
2. Apply the new tables on an existing volume: `make db-apply SQL=070_access_audit.sql`. The bundled Keycloak's database is created for you when the stack starts Keycloak.
3. Register openCG with your IdP (above), set `OPENCG__AUTH__MODE=oidc` and the issuer, audience, claim and admin UI client variables, and `make up-d`.
4. Reconnect MCP clients: they discover the IdP from the protected-resource metadata. Remove and re-add claude.ai custom connectors.
5. Adjust `infra/opa/data/opencg.json` to your roles and confidential domains, then `make opa-revision && make opa-test`.

Rollback: `OPENCG__AUTH__MODE=none` on a loopback-only stack. The new tables and audit columns are additive.

### Moving Keycloak secrets to .env.keycloak

Read this if `make`, smoke or an openCG service stops with a message naming Keycloak variables "still assigned in .env" or "reached this service". Older checkouts kept the bundled Keycloak's nine secrets in `.env`, and older compose files loaded `.env` into every openCG service, so each container held passwords it never uses. They now live in `.env.keycloak`, which no openCG service receives. The names and values don't change; only the file does.

The names are the active lines in `.env.keycloak.example`: `OPENCG__KEYCLOAK__DB_PASSWORD`, `OPENCG__KEYCLOAK__ADMIN_PASSWORD`, `OPENCG__SMOKE__CLIENT_SECRET`, `OPENCG__SMOKE_READER__CLIENT_SECRET`, `OPENCG__SMOKE_LEGAL__CLIENT_SECRET`, `OPENCG__SMOKE_PRUNE__CLIENT_SECRET` (added after the move, so an older `.env` never holds it), `OPENCG__IDP__ALICE_PASSWORD`, `OPENCG__IDP__BOB_PASSWORD`, `OPENCG__IDP__CAROL_PASSWORD` and `OPENCG__DEMO__PASSWORD`. `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET` stays in `.env`.

1. Check that you have Docker Compose v2.17 or later: `docker compose version`. Older versions silently use only the last `--env-file`, so `make` refuses them.
2. Run `make up-d`. If `.env` still assigns any of these names, it stops before starting anything and lists the names, never the values.
3. **Without the bundled Keycloak** (`none` mode, or your own IdP): delete those lines from `.env`. You need no `.env.keycloak`. Skip to step 6.
4. **With the bundled Keycloak:** run `scripts/keycloak-env.sh --move`. It copies `.env` to `.env.bak-keycloak-split` with the same permissions (gitignored), moves the lines word for word into a new `.env.keycloak` that only you can read, and prints the names it moved, never the values. If it stops before it replaces `.env`, whether by an error or Ctrl-C, it removes what it created, so you can run it again. In a Git checkout it first checks that Git ignores `.env.keycloak` and `.env.bak*`; if it doesn't, add both lines to `.gitignore` or to the repository's `.git/info/exclude`, which covers every worktree. In `dev` or `test`, if you never changed the `dev-only-…` values, you can delete the lines instead, and the next `make up-d` copies the example for you; then skip to step 6.
5. Read what `--move` printed after "not in .env, so not moved". In `dev` or `test`, copy those lines from `.env.keycloak.example` into `.env.keycloak`. In `staging` or `production`, Keycloak needs only `OPENCG__KEYCLOAK__DB_PASSWORD` and `OPENCG__KEYCLOAK__ADMIN_PASSWORD`, set to real values: leave the smoke, dev-user and demo lines out, because Keycloak refuses their `dev-only-…` values.

   `--move` also stops, changing nothing, when moving the lines would change a value Compose resolves: for example a moved line that uses a variable assigned later in `.env`, or a line left in `.env` that uses a moved one. Move those lines by hand then. If an editor saves `.env` while `--move` runs, `--move` leaves your saved file as it is; run it again.

   If `.env` is a symlink, as in a worktree that shares another checkout's `.env`, `--move` stops and prints the command to run against the checkout that holds the file. Afterwards, link `.env.keycloak` into each worktree the way you link `.env`. To move the lines by hand instead, create `.env.keycloak` with `touch .env.keycloak && chmod 600 .env.keycloak`, cut the lines into it in your editor, and run `scripts/keycloak-env.sh`, which prints nothing when `.env` holds none of the nine names.
6. Run `make up-d` again. Compose recreates the openCG services without the Keycloak variables. With the bundled Keycloak, it recreates Postgres once if Postgres lacked the database password; the data volume is kept, and Keycloak keeps its realm and users. Success is `make ps` showing every service healthy, and `make smoke` passing.

Rollback: on the previous version of openCG, restore `.env` with `cp -p .env.bak-keycloak-split .env.bak-restore && mv -f .env.bak-restore .env`, which also works when `.env` is read-only (or put the lines back by hand), and delete `.env.keycloak`. Your catalogue data is untouched. With the bundled Keycloak, step 6 may have created the `keycloak` role and database in Postgres if they were missing, and it always sets that role's password to the one in `.env.keycloak`. Rolling back leaves both in place, which is harmless: the previous version uses the same role, database and password.

## Tenants

A tenant is one organisation's slice of a shared deployment. Every catalogue row, vector, concept, edge and audit row belongs to exactly one tenant, and a caller sees only their own tenant's data: another tenant's items answer as if they did not exist.

1. List the tenants your deployment serves in `OPENCG__TENANCY__TENANTS`, comma-separated (a single name needs no comma). It defaults to `OPENCG__TENANT`, which must be in the list.
2. In `oidc` mode, set `OPENCG__AUTH__OIDC__TENANT_CLAIM` to the claim that holds each caller's tenant. A token naming a tenant that is not listed gets `403 tenant_unknown`, so a deployment that already set the claim must list its tenants before it upgrades.
3. Ingest for a tenant with the CLI's `--tenant` option (it must be listed, and defaults to `OPENCG__TENANT`); `POST /run/git` uses the caller's tenant.

The relationship vocabulary is shared by the whole deployment, so only the deployment tenant can change it (`403 vocab_deployment_only` for anyone else). The bundled Keycloak realm puts every dev user in `default`; it has no second tenant yet.

Vectors need no re-ingest: every point already carries its `tenant`, and the pipeline adds a tenant index to each collection when it starts. A point with no `tenant` can no longer be found.

## Configuration

A single `opencg.yaml` file is the source of truth. Environment variables override file values using the convention `OPENCG__<SECTION>__<KEY>` (double underscore separates nesting levels). Copy `.env.example` to `.env` and edit it.

Compose gives each openCG service only the settings its code reads. Each service in `infra/compose/docker-compose.yml` has an `environment:` list, and no service loads `.env` as a whole. So a secret reaches only the services that use it: the chat model's key reaches only ingestion, and the admin UI's client secret only the admin UI and Keycloak. A setting listed without a value (`NAME:`) reaches the container only when your shell or `.env` sets it; otherwise the service uses `opencg.yaml` or its built-in default. A few settings are listed with a compose default (`${NAME:-default}`), such as `OPENCG__ENVIRONMENT` and `OPENCG__OPA__URL`, and always arrive. `make check-service-env` checks the lists against the code, and `make smoke` checks the running containers against the lists.

A variable exported in your shell wins over the same line in `.env`. If a setting seems to have no effect, check that the service reads it (the `.env.example` section says which services do), and that your shell doesn't export the same name: `env | grep -c '^<NAME>='` should print `0`.

To give a service a setting it doesn't receive yet:

1. Read it in the service's code, as a quoted name (`"OTEL_EXPORTER_OTLP_HEADERS"`) or `env.<NAME>`. In Python, read `opencg.yaml` settings through a variable named `cfg`. This holds for a setting only a library reads, too: name it in a list the code passes on.
2. Add `<NAME>:` to the service's `environment:` list in `infra/compose/docker-compose.yml`.
3. Run `make check-service-env`. Success is `✓ each openCG service is given exactly the settings its code reads`.
4. Run `make up-d` to recreate the service.

To use another `opencg.yaml`, mount it over `/app/opencg.yaml` in the pipeline and ingestion containers; `OPENCG_CONFIG` belongs to their images and isn't passed from `.env`.

The bundled Keycloak's secrets go in a second file, `.env.keycloak`, which reaches none of the openCG services (see [Using the bundled Keycloak](#using-the-bundled-keycloak)). You need it only when you run the bundled Keycloak. Passing both files needs Docker Compose v2.17 or later: older versions silently use only the last `--env-file`, so `make` stops with a message instead.

| Key | Default | Notes |
|---|---|---|
| `OPENCG__TENANT` | `default` | The deployment tenant: the one `none` mode serves, the one the shared relationship vocabulary belongs to, and the default for ingestion's `--tenant`. |
| `OPENCG__TENANCY__TENANTS` | `OPENCG__TENANT` | The tenants this deployment serves, comma-separated. Must include `OPENCG__TENANT`. A caller whose token names any other tenant gets `403 tenant_unknown`. See [Tenants](#tenants). |
| `OPENCG__IDENTITY__PRINCIPAL` | `local-dev` | Stubbed identity. Replace before any non-dev deploy. |
| `OPENCG__IDENTITY__ROLES` | `admin,reader` | Comma-separated list. |
| `OPENCG__POSTGRES__USER` / `__PASSWORD` / `__DB` | `opencg` / `opencg` / `opencg` | Compose creates the database with these and derives `OPENCG__POSTGRES__URL` from them. **Change the password** for anything beyond local use. It only takes effect when the volume is first created, so change it before the first `make up-d`, or run `make down-v`. |
| `OPENCG__POSTGRES__URL` | derived | Set only to use an external database. |
| `OPENCG__QDRANT__URL` | `http://qdrant:6333` | Vector store. |
| `OPENCG__VALKEY__URL` | `redis://valkey:6379/0` | Admin UI sign-in sessions and the answer sandbox's per-user limits. |
| `OPENCG__OLLAMA__BASE_URL` | `http://ollama:11434` | Compose-internal Ollama by default. |
| `OPENCG__OLLAMA__EMBEDDING_MODEL` | `nomic-embed-text` | See "Swapping the embedding model" below. |
| `OPENCG__PROVIDERS__CHAT__BASE_URL` | `https://ollama.com` | Chat endpoint used by text graph extraction and the [answer sandbox](#answer-sandbox). |
| `OPENCG__PROVIDERS__CHAT__MODEL` | `gemma4:31b` | Independently configurable extraction model. |
| `OPENCG__PROVIDERS__CHAT__API_KEY` | empty | Secret bearer token for the chat endpoint. |
| `OPENCG__PROVIDERS__CHAT__ADAPTER` (and `__EMBEDDINGS__`, `__RERANK__`) | unset | Which client speaks to the endpoint: `ollama`, `openai-compatible` or `rerank-api`. Unset keeps today's client. See "Choosing model providers". |
| `OPENCG__RETRIEVAL__DEFAULT_TOP_K` | `20` | Per-leg retrieval limit. |
| `OPENCG__RETRIEVAL__DEFAULT_TOKEN_BUDGET` | `4000` | Assemble-stage hard cap. |
| `OPENCG__RETRIEVAL__ENTITLE_OVERFETCH` | `3` | Hybrid retrieval fetches `top_k` times this many candidates (at most 200), so access control can replace the ones it removes. |
| `OPENCG__GRAPH__LIST_SCAN_LIMIT` | `1000` | Most rows a graph concept or edge list reads before filtering to what the caller may see. `total` and paging cover only those rows. |
| `OPENCG__RETRIEVAL__SUPERSESSION__ENABLED` | `true` | Leave superseded document versions out of retrieval. See "Document versions". |
| `OPENCG__RETRIEVAL__BASICS__<SWITCH>` | `true` | One switch per retrieval improvement, for benchmark comparisons: `LEXICAL_CHUNKS_ONLY`, `ENGLISH_FTS`, `QUERY_PREFIX`, `DOCUMENT_PROFILE` (read at ingest time) and `ENTITLE_BACKFILL`. Leave them on. |
| `OPENCG__RETRIEVAL__COVERAGE__ENABLED` (and `__MIN_TERM_COVERAGE`, `__MIN_DENSE_SCORE`, `__MAX_TERMS`) | `false` (`0.5`, `0.5`, `32`) | Adds a coverage signal to every retrieval. See "Answerability coverage". |
| `OPENCG__ROUTING__STRUCTURED__ENABLED` (and `__MODE`, `__NAME`, `__TOOL`, `__URL`, `__AUDIENCE` and others) | `false` | Points data questions at a structured-data MCP server, or asks it for the caller. See "Structured-data routing". |
| `OPENCG__EMBEDDINGS__PROFILE__NAME` (and `__QUERY_PREFIX`, `__DOCUMENT_PREFIX`, `__DOCUMENT_TEMPLATE`) | `nomic-v1` | How text is wrapped before embedding. See "Changing the embedding profile". |
| `OPENCG__RETRIEVAL__RERANK__ENABLED` | `false` | Turns reranking on. Needs the reranker service; see "Reranking and compression". |
| `OPENCG__RETRIEVAL__RERANK__CANDIDATES` | `20` | The reranker scores up to `top_k` or this many allowed passages, whichever is larger (1 to 200). |
| `OPENCG__RETRIEVAL__RERANK__MAX_CHARS` | `2000` | Each passage is cut to this many characters for scoring only; the text you get back is whole. |
| `OPENCG__RETRIEVAL__RERANK__TIMEOUT_SECONDS` | `30` | Past this, retrieval goes on in its original order. |
| `OPENCG__RETRIEVAL__COMPRESSION__ENABLED` | `false` | Turns compression on. See "Reranking and compression". |
| `OPENCG__PROVIDERS__RERANK__BASE_URL` (and `__MODEL`, `__PROVIDER`, `__API_KEY`) | `http://reranker:8080` | Where the reranker runs. Any server that implements the `/v1/rerank` API works. |

## Extraction model

Two paths share the same chunk → embed → upsert orchestration but differ on what becomes a chunk:

- **Code files** (`.py`, `.ts`, `.go`, `.rs`, `.kt`, ... — anything in graphifyy's tree-sitter dispatch except Markdown, reStructuredText, plain text, YAML, TOML, JSON, INI, HTML and stylesheets) are processed by `chunk_code_by_symbols`. Each AST symbol (class / function / method) becomes one chunk. The same graphifyy call produces the **deterministic code graph** that lands in `opencg.concept` / `opencg.relationship_edge` as `confirmed` state. Powered by [graphifyy](https://github.com/safishamsi/graphify).
- **Text files** (`.md`, `.yaml`, `.toml`, `.json`, `.css`, ...) flow through `chunk_text` (paragraph splitter). A best-effort chat-model pass extracts candidate concepts and named relationships after the catalog and vector writes succeed.

Each code file is extracted once, with an empty graphifyy cache in a temporary directory, so code extraction writes nothing outside the system temporary directory (`/tmp` in the image). Code extraction never runs the C preprocessor: capital-F Fortran files (`.F90`, ...) are parsed with their `#include` lines blanked and their macros unexpanded, so a repository can't use an include to read a file from the ingestion host.

A symbol's ID comes from its file's name and its place in the file (`checks_greeter_greet`), never from where the repository was checked out, so re-ingesting a repository updates its chunks in place. The first re-ingest after an upgrade of graphifyy can add chunks beside the old ones: for symbols the new release recognises, and for any symbol whose ID changed (shell scripts, after the 0.9 upgrade). The old chunks stay in the catalogue.

graphifyy ships inside the ingestion image. After upgrading it, or any other ingestion dependency, rebuild the image and then run `make up-d`, which on its own keeps the old image:

```bash
docker compose -f infra/compose/docker-compose.yml --env-file .env --profile dev build ingestion
```

Code extraction emits `pipeline.graph_extract_code` with zero model tokens. Text extraction emits `pipeline.graph_extract_text`, token counts, latency, accepted-edge counters, and error counters. Provider errors, malformed output, and timeouts are logged and counted but never abort ingestion.

## Knowledge graph

Open `/graph` to search concepts, inspect evidence and neighbours, review candidate edges, and edit the relationship vocabulary. The seven seeded semantic relationship names are `depends_on`, `defined_in`, `supersedes`, `mentions`, `related_to`, `causes`, and `derived_from`. Graphifyy also uses the code-specific `calls`, `imports`, and `uses` names.

Text extraction is controlled by:

| Key | Default | Effect |
|---|---|---|
| `OPENCG__PROVIDERS__EXTRACTION__ENABLED` | `true` | Enables best-effort text extraction during ingest and re-extract. |
| `OPENCG__PROVIDERS__EXTRACTION__MIN_CONFIDENCE` | `0.6` | Drops model relationships below this confidence. |
| `OPENCG__PROVIDERS__EXTRACTION__TIMEOUT_SECONDS` | `30` | Per-chunk chat request deadline. |
| `OPENCG__PROVIDERS__EXTRACTION__CHAT_QPS` | empty | Reserved rate limit; empty means unbounded. |

The active prompt and JSON response contract are documented in [`EXTRACTOR_PROMPT.md`](./EXTRACTOR_PROMPT.md).

### Upgrading a stack that already has a graph

openCG records which document contributed each concept name, description, alias and edge, so it can show each caller only what their readable documents say. A volume created before that record existed needs one script, and its graph shows names only until you re-extract.

1. Apply the script. It is safe to run twice:

   ```bash
   make db-apply SQL=085_concept_source.sql
   ```

   Until you do, the pipeline's and the ingestion service's `/readyz` return `503` and name `085_concept_source.sql`.
2. Re-run text extraction, so descriptions and aliases come back. It processes every chunk that has no extraction record yet:

   ```bash
   docker compose -f infra/compose/docker-compose.yml exec ingestion \
     uv run --package opencg-ingestion \
     python -m opencg_ingestion.cli re-extract
   ```

3. Re-ingest each code repository with `make ingest-git REPO=<repo-url>`, so code symbols come back.

Success looks like concepts in `/graph` showing their descriptions again. Re-extraction calls the chat model once per chunk; scope it with `--source` and `--since` on a large catalogue. A concept learned from a document that has changed since it was extracted stays hidden until that document is extracted again.

### Concept kinds, links and lineage

openCG sorts concepts into kinds (for example "Payment rail"), links them to the documents and code that describe or implement them, and records where every graph fact came from. [`ARCHITECTURE.md`](./ARCHITECTURE.md#the-domain-ontology) explains the model and who sees what.

**Upgrading.** A volume created before kinds existed needs one script. It is safe to run twice, and it backfills a lineage row for every existing concept and edge and kinds existing code concepts:

```bash
make db-apply SQL=100_ontology.sql
```

Until you apply it, the pipeline's and the ingestion service's `/readyz` return `503` and name `100_ontology.sql`.

**How kinds appear.** After a run creates at least `MIN_NEW_CONCEPTS` new concepts from one classification, a chat model reads a sample of them and proposes kinds. Each classification gets its own call, so text from a confidential document never reaches a prompt about public ones. The run summary reports `kinds_created`, `kinds_reused` and `concepts_kinded`. New kinds are candidates until you confirm them.

| Key | Default | Effect |
|---|---|---|
| `OPENCG__GRAPH__ONTOLOGY__INDUCTION_ENABLED` | `true` | Proposes kinds after a run. Also needs text extraction on. |
| `OPENCG__GRAPH__ONTOLOGY__MIN_NEW_CONCEPTS` | `20` | New concepts per classification before a run proposes kinds. |
| `OPENCG__GRAPH__ONTOLOGY__SAMPLE_CHUNKS` · `__SAMPLE_TOKENS` | `40` · `8000` | How much the model reads per proposal. |
| `OPENCG__GRAPH__ONTOLOGY__MAX_KINDS_PER_RUN` | `15` | Most kinds one proposal may add. |
| `OPENCG__GRAPH__ONTOLOGY__KIND_SIMILARITY` | `0.85` | How close in meaning a proposed kind must be to reuse an existing one. A reuse adds the proposed name as a candidate alias. |
| `OPENCG__GRAPH__ONTOLOGY__KINDS_PER_CHUNK` | `8` | Nearest kinds listed in each chunk's extraction prompt. |
| `OPENCG__GRAPH__ONTOLOGY__GROUNDING` | `annotate` | `annotate` lets extraction name a new kind; `strict` allows only confirmed kinds. |

**Running it by hand.** Two commands work on what is already in the catalogue. Each prints the kinds created, reused, the concepts kinded, and any skipped groups or errors:

```bash
docker compose -f infra/compose/docker-compose.yml exec ingestion \
  uv run --package opencg-ingestion \
  python -m opencg_ingestion.cli induce-kinds --source <repo-name>
docker compose -f infra/compose/docker-compose.yml exec ingestion \
  uv run --package opencg-ingestion \
  python -m opencg_ingestion.cli classify-concepts --source <repo-name> --limit 500
```

`POST /graph/kinds/induce` starts the same proposal from the API. The pipeline passes it to the ingestion service, because only ingestion holds the chat model's key.

**Reviewing.** Confirm, rename, merge or tombstone kinds through the `/graph/kinds` routes in [`API.md`](./API.md#knowledge-graph). Proposed aliases wait as candidates: publish one with `POST /graph/kinds/<kind-id>/aliases/<label-id>/promote`, or reject it with `DELETE`, and a rejected alias isn't proposed again. Only published aliases count when openCG matches code symbols to concepts.

**Re-extracting after the upgrade.** The extraction prompt now lists kinds, so its version moved to `text-extractor/v2`. `re-extract` (above) treats every chunk extracted under the old version as due. Each chunk is one chat call: the chunk's own tokens plus about 330 prompt tokens in (170 before kinds), and typically 100 to 300 tokens out. Multiply by your chunk count and your model's price for an estimate, scope the run with `--source`, and watch `opencg_tokens_total{stage="graph_extract_text"}` as it goes.

### Importing an Apache Ossie semantic model

You can load business terms from an Apache Ossie semantic model (the format NVIDIA Auto Ontology and several BI tools export) straight into the graph. [`ARCHITECTURE.md`](./ARCHITECTURE.md#importing-a-semantic-model) says what each part of the model becomes. openCG reads Ossie versions `0.1.1` and `0.3.0.dev0`; the second is an unreleased draft, so treat its support as provisional.

**Upgrading.** A volume created before the import existed needs one script, which is safe to run twice:

```bash
make db-apply SQL=120_ossie_import.sql
```

Until you apply it, the pipeline's and the ingestion service's `/readyz` return `503` and name `120_ossie_import.sql`. The script stops with an error if someone already created a relationship type called `references` with another inverse or direction through `POST /graph/vocab`; rename that type, then run the script again.

**Importing.** You need the `graph.import` permission, which only `admin` has by default, and you must be able to read the classification you give the model.

1. Pick the model's classification, `<classification>`: `public`, `internal` or `confidential:<domain>`. There is no default.
2. Send the file `<model-file>` with a token for an admin, `<token>`:

   ```bash
   jq -Rs --arg classification "<classification>" '{document: ., classification: $classification}' <model-file> |
     curl -sS -X POST http://localhost:8000/graph/import/ossie \
       -H "Authorization: Bearer <token>" -H "Content-Type: application/json" --data @-
   ```

3. Check the answer: `"status": "imported"`, the model's `source_uri` (`ossie://<model name>`), and the dataset, field, metric and relationship counts. A `422` lists each problem in the document with its path.
4. Run the same command again. It answers `"status": "unchanged"` and writes nothing.

Add `"source_revision": "<commit>"` to the body to record where the file came from, for example the commit of the repository that holds it; otherwise openCG records a short hash of the text. Lineage shows that revision for every imported term.

**Granting the import to another role.** Add the role to `graph.import` in `infra/opa/data/opencg.json`, then run `make opa-revision` and `make opa-test` and restart `opa`.

**Removing terms.** Tombstone the concepts you don't want through `DELETE /graph/concepts/<concept-id>`; an import never brings a tombstoned concept back. Importing a version of the model that no longer declares a term removes the model as that term's source.

### Document links

Ingestion records the links Markdown documents declare, with no model call, so it works with text extraction off. A front-matter `id` becomes the document's `doc_id`; `refers_to` and `related` name other documents by that `id`; and relative Markdown links name files in the same repository. Agents follow them with the MCP tool `opencg/lookup_graph`, and each caller sees only links between documents they may read.

| Key | Default | Effect |
|---|---|---|
| `OPENCG__GRAPH__DOCUMENT_LINKS__ENABLED` | `true` | Imports declared links at ingest. Off stops new imports; stored links stay until their document's text changes. |
| `OPENCG__GRAPH__DOCUMENT_LINKS__MARKDOWN_LINKS` | `true` | Also imports relative Markdown links as `links_to`. |
| `graph.document_links.front_matter_keys` (`opencg.yaml` only) | `refers_to: refers_to`, `related: related_to` | Front-matter keys to import, and the link type each one gives. Add `policies: refers_to` to import the corpus's `policies` field. |
| `OPENCG__MCP__GRAPH_LOOKUP` | `true` | Offers `opencg/lookup_graph`. Only `true` or `false`; anything else stops the MCP server. |

To add links to a stack created before this feature:

1. Apply the script. It is safe to run twice. Apply init scripts in number order:

   ```bash
   make db-apply SQL=105_document_links.sql
   ```

   Until you do, the pipeline's and the ingestion service's `/readyz` return `503` and name `105_document_links.sql`.
2. Re-ingest each source with `make ingest-git REPO=<repo-url>` (or `make demo-seed` for the demo data). Unchanged documents get their links on this pass.

Success looks like `GET /graph/lookup?q=<a document's id>` listing its links. Each import counts under `opencg_document_link_writes_total{outcome}`: `ok`, `stale` (a newer run of the same document got there first and imports its own links) or `error` (logged with the document's URI; the ingest carries on). `opencg_document_links_changed_total{change}` counts links `added` and `removed`.

### Graph communities

The ingestion service groups confirmed concepts into communities on a schedule, so the Map can colour them and a concept's detail can name its group. The first run happens one interval after start-up. You can also run it by hand at any time.

| Key | Default | Effect |
|---|---|---|
| `OPENCG__GRAPH__COMMUNITIES__ENABLED` | `true` | Turns the job and the community reads' data on or off. |
| `OPENCG__GRAPH__COMMUNITIES__EVERY_MINUTES` | `360` | Minutes between runs; `0` turns the schedule off, and the CLI still works. |
| `OPENCG__GRAPH__COMMUNITIES__MIN_SIZE` | `3` | Smallest group kept as a community. |
| `OPENCG__GRAPH__COMMUNITIES__MAX_MEMBERS` | `500` | Groups above this are split, so no read loads more. |
| `OPENCG__GRAPH__COMMUNITIES__SUMMARIES__ENABLED` | `false` | Writes a short summary per community with the chat model. |
| `OPENCG__GRAPH__COMMUNITIES__SUMMARIES__MAX_PER_RUN` | `50` | Caps summary calls per run, which caps their cost. |

To turn it on for a stack created before this feature:

1. Apply the script. It is safe to run twice:

   ```bash
   make db-apply SQL=140_graph_communities.sql
   ```

   Until you do, the pipeline's and the ingestion service's `/readyz` return `503` and name `140_graph_communities.sql`.
2. Run the job once instead of waiting for the schedule:

   ```bash
   docker compose -f infra/compose/docker-compose.yml exec ingestion uv run python -m opencg_ingestion.cli detect-communities --force
   ```

   Without `--force`, a run is skipped when the graph hasn't changed since the last one.

Success looks like the CLI printing a run record with a community count, and the Map showing a legend. Runs count under `opencg_community_runs_total{tenant,outcome}` (`succeeded`, `skipped`, `failed`). Summaries are off by default because each one is a chat-model call; when you turn them on, each call is counted under `opencg_tokens_total` with stage `graph_community_summary` and under `opencg_community_summaries_total{tenant,outcome}`. A failed summary never fails a run.

## Answer sandbox

The answer sandbox lets a signed-in user ask a question and see how an answer is built: the tool calls the chat model made, the fragments it got back, the exact context window and which fragment each claim cites. It runs on the pipeline as `POST /sandbox/chat` (see [`API.md`](./API.md#answer-sandbox)). The model gets the same tools as an MCP client, and they run as the signed-in user, so the sandbox never shows more than that user could retrieve through MCP.

To turn it on:

1. Configure a chat provider: `OPENCG__PROVIDERS__CHAT__BASE_URL` and `OPENCG__PROVIDERS__CHAT__MODEL`, and `OPENCG__PROVIDERS__CHAT__API_KEY` for Ollama Cloud. The default is `gemma4:31b` on Ollama Cloud.
2. Restart the pipeline. Its log says "answer sandbox unavailable" if the provider is missing; otherwise the route answers.
3. Check the policy: `sandbox.chat` is granted to `reader` and `admin` in `infra/opa/data/opencg.json`. To narrow it, for example to admins only, edit that list, then run `make opa-revision && make opa-test` and restart `opa`.

The sandbox needs Ollama-style tool calling, so it works only when the chat adapter is `ollama` (`OPENCG__PROVIDERS__CHAT__ADAPTER=ollama`, or unset with an Ollama endpoint). With another adapter, such as `openai-compatible`, the route returns `503 sandbox_unavailable`.

Without a chat provider, or with `OPENCG__SANDBOX__ENABLED=false`, the route returns `503 sandbox_unavailable` and makes no model call. At start-up the pipeline asks the model for its capabilities; when they include `thinking`, the sandbox requests and shows the model's reasoning text, labelled as the model's own unverified account.

| Key | Default | Effect |
|---|---|---|
| `OPENCG__SANDBOX__ENABLED` | `true` | Turns the route on when a chat provider is configured. |
| `OPENCG__SANDBOX__TURNS_PER_HOUR` | `30` | Questions per user per hour, counted in Valkey; over it the route returns `429` with `Retry-After`. |
| `OPENCG__SANDBOX__MAX_TOOL_CALLS` | `4` | Tool calls per question; then the model gets one last call with no tools. |
| `OPENCG__SANDBOX__MAX_HISTORY_TURNS` | `6` | Earlier question-and-answer pairs a request may carry. |
| `OPENCG__SANDBOX__MAX_QUESTION_CHARS` | `2000` | Longest question accepted. |

Each user can have one question in flight; a second gets `409 sandbox_busy` until the first ends, or after two minutes if the stream was cut. If Valkey is unreachable the sandbox refuses questions rather than run without limits.

Cost: a question with four retrievals of 4,000 tokens each sends about 20,000 input tokens to the chat model, a few US cents on Ollama Cloud. Every model call counts in `opencg_tokens_total{stage="sandbox_answer"}` and `opencg_cost_usd_total`, and each question in `opencg_sandbox_turns_total{outcome}` (`answered`, `abstained`, `error`, `rate_limited`). The observability overlay's Requests dashboard has an Answer sandbox row.

### Choosing chat models

By default the sandbox offers one model, the one set in `providers.chat`. To let people choose, list several under `providers.chat_models` in `opencg.yaml`. Each entry has an ID (lowercase letters, digits and underscores), a label people see, and the same endpoint fields as `providers.chat`:

```yaml
providers:
  chat_models:
    gemma_cloud:
      label: Gemma 4 31B (Ollama Cloud)
      provider: ollama-cloud
      base_url: https://ollama.com
      model: gemma4:31b
      default: true
    qwen_local:
      label: Qwen 3 14B (local)
      provider: ollama
      base_url: http://ollama:11434
      model: qwen3:14b
      tenants: [default]
```

- **Keys come from the environment**, one per entry, so they never sit in the file: `OPENCG__PROVIDERS__CHAT_MODELS__GEMMA_CLOUD__API_KEY`.
- **Tenants:** an entry with a `tenants` list is offered only to those tenants; with no list it is offered to all. A tenant's default is the entry marked `default: true` that it may use, or else the first it may use. The pipeline refuses to start if one tenant could see two defaults.
- **Availability:** at start-up the pipeline reads each model's capabilities. A model that reports no tool calling, or whose endpoint or key is missing, is listed but cannot be chosen. A model whose capability read fails stays available, with reasoning text off. Restart the pipeline to re-read them.
- **Who may choose:** `GET /sandbox/models` is open to anyone allowed `sandbox.chat` or `sandbox.agent`, so the picker works on whichever page a person can use. The same model list applies to Chat and Agent.
- **What a hosted model receives:** the question or goal, and the fragments the person may read, as with any chat model. Use `tenants` to keep a hosted model away from a tenant whose data must stay local.
- **Cost:** people can pick a dearer model, so check the per-model split in `opencg_tokens_total{stage="sandbox_answer"}` and `opencg_cost_usd_total`. A model without a price shows its cost as unpriced, not zero. Rate limits count per person across all models.

### Agent runs

The same page group has an agent: `POST /sandbox/agent` (see [`API.md`](./API.md#agent-runs)) lets the chat model work towards a goal with the same tools, as the signed-in user. It needs the same chat provider as above. The OPA action is `sandbox.agent`, granted to `reader` and `admin` by default in `infra/opa/data/opencg.json`; narrow it the same way as `sandbox.chat`, then run `make opa-revision && make opa-test`.

| Key | Default | Effect |
|---|---|---|
| `OPENCG__SANDBOX__AGENT_RUNS_PER_HOUR` | `10` | Runs per user per hour, counted in Valkey; over it the route returns `429` with `Retry-After`. |
| `OPENCG__SANDBOX__AGENT_MAX_TOOL_CALLS` | `12` | Tool calls per run; accepted up to 24. |
| `OPENCG__SANDBOX__AGENT_MAX_SECONDS` | `180` | Wall-clock limit for a run. |
| `OPENCG__SANDBOX__MAX_GOAL_CHARS` | `1000` | Longest goal accepted. |
| `OPENCG__SANDBOX__MAX_INPUT_CHARS` | `20000` | Longest input accepted. |
| `OPENCG__SANDBOX__MAX_AGENTS` | `20` | Most downstream agents a request may list; over it the route returns `422 invalid_arguments`. |

The agent simulates an orchestrator: its lookups are real, but its actions for other agents are simulated. A simulated action calls no other system, executes nothing and writes no audit row, and it counts against the tool-call budget. Only the lookups leave audit rows.

A person can have one Chat or Agent request in flight, so a second gets `409 sandbox_busy`.

Cost: at the defaults a run can use up to about 13 model calls (12 tool calls and a final answer), and each call re-sends the growing context, including every earlier retrieval. A run that uses its whole budget is therefore several times the cost of a Chat question. This is an estimate, to be replaced by the figure from the acceptance run. Model calls count in `opencg_tokens_total{stage="sandbox_agent"}` and `opencg_cost_usd_total`, and each run in `opencg_sandbox_agent_runs_total{outcome}`. The Requests dashboard's Answer sandbox row has a panel for runs by outcome. The input is never logged or stored; audit rows use tool `sandbox-agent` with the run's correlation ID.

The pipeline keeps no transcript and logs no question or answer text. What stays is what an MCP client would leave: one audit row per retrieval with tool `sandbox` and the question's correlation ID, access-log rows for denied actions, and metrics.

## Ingestion

Two connectors ship today: `git`, for repositories, and `custom-api`, for internal systems that answer with JSON (see [Custom API sources](#custom-api-sources)). You can ingest a repository once, as below, or configure it as a source that ingestion keeps in sync on a schedule (see [Configured sources and schedules](#configured-sources-and-schedules)). Trigger a one-off git ingest from any of:

```bash
# 1. From the host
make ingest-git REPO=https://github.com/anthropics/anthropic-cookbook

# 2. From the admin UI
open http://localhost:3000/ingestion   # use the "Run now" form

# 3. From the pipeline API (which proxies to the ingestion service)
curl -X POST http://localhost:8000/ingestion/git/run \
  -H 'content-type: application/json' \
  -d '{"repo_url":"https://github.com/anthropics/anthropic-cookbook"}'

# 4. Direct CLI inside the ingestion container
docker compose -f infra/compose/docker-compose.yml exec ingestion \
  uv run --package opencg-ingestion \
  python -m opencg_ingestion.cli git <repo-url>
```

URLs submitted through the admin UI or the HTTP API (options 2 and 3) are checked before cloning. They must be `https://`, `ssh://`, `git://` or `user@host:path`, must not embed a password or start with `-`, and must resolve to a public address. Local paths are refused unless they sit under a directory in `OPENCG__INGESTION__GIT__LOCAL_ROOTS`. `OPENCG__INGESTION__GIT__ALLOWED_HOSTS` lists internal git hosts that may resolve to private addresses. The CLI (options 1 and 4) is operator-driven and not restricted. Configured git sources go through the same checks before every run, because the scheduler runs them with nobody watching.

Re-ingest is idempotent (entities are upserted by stable ID derived from `(tenant, source_uri)`). Run history is kept in Postgres (see [Run history](#run-history)).

### Run history

The ingestion service records every run it starts (admin UI, HTTP API or schedule) in `opencg.ingestion_run`, so the list on `/ingestion` survives restarts. Runs started with the CLI (`opencg-ingest git`, `opencg-ingest source`) are not recorded.

- **Existing volumes** need the table before you start the new ingestion image: `make db-apply SQL=125_ingestion_runs.sql`. Until then `/readyz` on the pipeline and ingestion services reports it missing, and every new run is refused with `503`.
- **Retention.** Finished runs older than `ingestion.runs.retention_days` (default 90, 1 to 3650; `OPENCG__INGESTION__RUNS__RETENTION_DAYS`) are deleted when the service starts and when a run finishes. Runs still queued or running are never deleted.
- **`interrupted`.** When the service starts, it marks every run still `queued` or `running` as `interrupted`, because the process that was running it is gone. The run may have finished anyway: if only its last status update failed, the entities and the source's saved state show the result. Nothing needs fixing for the source; a scheduled source runs again at its next interval, and a one-off run needs "Run now" again.
- **Failures to record.** `opencg_ingestion_run_record_errors_total{op}` counts failed writes (`add`, `update`, `recover`, `prune`). Only a failed `add` stops a run; the others are logged and the ingest carries on.
- **One ingestion replica.** A second replica starting would mark the first one's live runs `interrupted`. Run one ingestion service per tenant.

### What re-ingest does with removed files

A complete re-ingest also removes what the repository no longer holds. Every file in openCG is stored under `git://<repo-name>/<path>`, where `<repo-name>` is the last segment of the repository URL. After a run has processed every file, it tombstones each live entity under that prefix that it did not write:

- a file deleted or renamed upstream, and every chunk under it;
- a chunk that a changed file no longer produces, such as a removed section or function;
- a file the run now skips: larger than 1 MB, or no longer valid UTF-8;
- a code file newly listed in `.graphifyignore`. Text files such as Markdown are discovered by extension and ignore entries don't apply to them, so they stay live.

It then deletes the vector points of every tombstoned chunk under the prefix. The summary line ends with `tombstoned=<n>`, the number of entities tombstoned, and `GET /runs/recent` shows the same count as `tombstoned`.

The sweep never runs when it can't trust the tree:

- A run that fails, or whose file listing fails, tombstones nothing.
- A CLI run stopped early by `--max-documents` or `--max-chunks` skips the sweep and prints `tombstoned=skipped`. In `GET /runs/recent`, `tombstoned` stays empty (`null`) until a run succeeds.
- A file that is found but can't be read keeps its rows, in case the error is temporary.
- A row another run wrote after this run started is kept.

Give each repository a distinct last path segment. Two URLs ending in the same name, such as `https://<host>/a/docs` and `https://<host>/b/docs`, share one prefix, so ingesting one tombstones the other's files that it lacks. Re-ingesting the other restores them.

Each tombstone is recorded in `opencg.access_audit_log` with the run ID as `correlation_id`, `service = 'ingestion'` and `reason = 'source_removed'`. The principal is the person who started the run over HTTP, or `opencg-ingest` with `auth_method = 'cli'` for the CLI. To list a run's tombstones:

```bash
tests/smoke/fixture.sh sql "SELECT created_at, principal, resource FROM opencg.access_audit_log WHERE service = 'ingestion' AND reason = 'source_removed' ORDER BY id DESC LIMIT 50"
```

To restore a file, put it back in the repository and ingest again: the upsert clears the tombstone and re-creates its vector points.

Re-run text graph extraction without re-embedding:

```bash
docker compose -f infra/compose/docker-compose.yml exec ingestion \
  uv run --package opencg-ingestion \
  python -m opencg_ingestion.cli re-extract

# Optional catalog filters
docker compose -f infra/compose/docker-compose.yml exec ingestion \
  uv run --package opencg-ingestion \
  python -m opencg_ingestion.cli re-extract --source git --since 2026-06-01
```

A chunk is skipped when it was already extracted from its current text and classification by the current extractor version. Add `--force` to re-extract every selected chunk anyway. Failures are counted and the command continues with later chunks.

### Background enrichment

The `enrichment-worker` service runs a freshness sweep and, if you turn it on, relationship inference. If your database predates this feature, apply the new tables once: `make db-apply SQL=150_enrichment.sql`. Then `make up-d` starts the worker. Its health check is `http://127.0.0.1:8190/healthz` (200 when Postgres and Valkey answer) and its metrics are on `/metrics`.

**What `stale` means.** Every ingest marks the documents it writes `fresh`. The sweep marks a document `stale` when its source hasn't re-confirmed it for `enrichment.freshness.stale_after_days` (30 by default; set `per_source` for a different number of days for one source). It means "not re-verified lately", not "wrong". Re-ingesting a stale document makes it `fresh` again straight away. Nothing in retrieval reads it yet.

**Relationship inference** is off by default because it spends chat tokens. To turn it on, set `OPENCG__ENRICHMENT__INFERENCE__ENABLED=true` and configure the chat provider. It makes one call per changed document, at most `max_documents_per_run` (200) a day, and writes `candidate` edges that appear in the graph review queue with an `extractor_version` starting `relationship-inference/`. Watch `opencg_tokens_total{stage="relationship_inference"}` and `opencg_enrichment_errors_total`. To run a schedule once by hand: `docker compose -f infra/compose/docker-compose.yml exec enrichment-worker uv run --package opencg-ingestion opencg-ingest enrichment run freshness_sweep`.

To stop all enrichment, set `OPENCG__ENRICHMENT__ENABLED=false`; the worker stays up and idle.

### Usage feedback

People and agents rate retrievals with `opencg/submit_feedback` ([MCP.md](./MCP.md#rating-a-retrieval-with-submit_feedback)). Each rating is kept, never changed, in `opencg.usage_feedback`. If your database predates this feature, apply the tables once: `make db-apply SQL=160_usage_feedback.sql`; until then `/readyz` returns `503` and names the script.

**The usage score.** Every `usage.score.interval_minutes` (15) the enrichment worker recomputes `opencg.usage_score` for each document: it takes each person's latest rating in the last `window_days` (90), ignores ratings given before the document last changed, and averages them with a pull toward neutral. A document gets a score only once `min_raters` (3) different people have rated it, so one person can't move it, and three people who all say `useful` give 0.6875 rather than 1. A failed run shows in `opencg.enrichment_schedule`.

**The ranking boost is off.** Scores don't change retrieval until you set `OPENCG__RETRIEVAL__USAGE_BOOST__ENABLED=true`. Then retrieval multiplies each fragment's score by `1 + weight × (2 × usage − 1)` (`weight` 0.2, so 0.8 to 1.2) and re-sorts, after access control and any rerank and before compression. It stays off until a benchmark row shows it helps; turn it on at your own risk. `opencg_retrieval_usage_boosted_total{outcome}` counts boosted and unscored fragments.

**Feedback stays inside access control.** You can rate only a retrieval you made and only the fragments it returned. The boost only reorders fragments the caller may already read, and no route returns ratings, notes or scores, so a hidden document can't influence or be inferred from anyone else's results. Notes are free text kept for good: don't put secrets in them. `opencg_feedback_total{rating,outcome}` counts submissions.

### Configured sources and schedules

A configured source is a named source in `opencg.yaml` that ingestion keeps in sync. Each one has a connector, a classification for everything it ingests, and optionally a schedule. Ingestion saves each source's position (for git, the last commit it ingested), so a scheduled run of an unchanged repository costs one `git ls-remote` and nothing else.

To add a source:

1. Add it under `ingestion.sources` in `opencg.yaml`:

   ```yaml
   ingestion:
     sources:
       - name: handbook                 # lowercase letters, digits and hyphens
         connector: git
         classification: internal       # public, internal or confidential:<domain>
         schedule: {every_minutes: 60}  # leave out for a source you run by hand
         options:
           repo_url: https://github.com/<org>/<repo>
   ```

2. Rebuild and restart the ingestion service. `opencg.yaml` is baked into the image, so a restart alone doesn't pick up the change; alternatively mount your own file and point `OPENCG_CONFIG` at it.

   ```bash
   docker compose -f infra/compose/docker-compose.yml up -d --build ingestion
   ```

3. Check the source on the admin UI's `/ingestion` page, or on the API. It shows `scheduled` with a next run time:

   ```bash
   curl -s http://localhost:8000/ingestion/connectors
   ```

The ingestion service refuses to start if a source is invalid: an unknown connector, missing or extra options, a classification that isn't `public`, `internal` or `confidential:<domain>`, a schedule under 5 minutes, or a repository URL with a password in it. Two git sources whose URLs end in the same repository name are refused too, because they would overwrite each other. The error names the source and the setting.

**Run a source by hand.** This runs it once from its saved position and saves the new one. Add `--full` to ignore the saved position and list everything again:

```bash
docker compose -f infra/compose/docker-compose.yml exec ingestion \
  uv run --package opencg-ingestion \
  python -m opencg_ingestion.cli source <name>
```

It prints `unchanged` when nothing changed since the last run. A full run happens on its own when you change a source's options or classification, or the embedding model or profile. After changing chunking or extraction settings, run each source once with `--full`.

**Retries.** When a scheduled run fails, ingestion retries it after a backoff that doubles each time and is shortened at random by up to half. With the default `retry` settings (`max_attempts: 3`, `initial_backoff_seconds: 60`, `max_backoff_seconds: 3600`) that is a retry within 60 seconds, then one within 2 minutes. After the last attempt the source shows `failed` and waits for its next interval. A success resets the count. Errors shown for a configured source have its options, such as the repository URL, replaced with `<options.repo_url>`.

**Source statuses** on `/connectors` and the `/ingestion` page:

| Status | Meaning |
|---|---|
| `scheduled` | Waiting for its next run; the last one succeeded, or it hasn't run yet |
| `running` | A scheduled run is in progress |
| `retrying` | The last run failed and a retry is pending |
| `failed` | Every retry failed; it tries again at its next interval |
| `manual` | No schedule, or the scheduler is off (`OPENCG__INGESTION__SCHEDULER__ENABLED=false`) |

**Secrets.** A connector that needs credentials reads them from an environment variable or a file, never from `opencg.yaml` or the database. Reference them by name; ingestion refuses a literal value:

```yaml
secrets:
  api_key: {env: OPENCG_SOURCE_HR_API_KEY}
  client_secret: {file: /run/secrets/hr-client-secret}
```

Secrets are read at the start of every run, so a rotated file is picked up without a restart. Their values never appear in logs, run records, metrics or API responses. The git connector needs none.

Compose gives the ingestion service only the settings its `environment:` list names (see [Configuration](#configuration)), so a variable named in `secrets` doesn't reach it from `.env` on its own. Add it to the `ingestion` service in a compose override file, or use a `file:` reference with a mounted secret.

**Classification maps.** A connector that reports a label per document (such as a space or a sensitivity label) can map labels to classifications with `classification_map`. A document whose label isn't in the map is skipped and counted in `opencg_ingestion_skipped_total{reason="unmapped_classification"}`, never ingested under a weaker label; a copy ingested before the map existed is tombstoned. The git connector reports no labels, so a git source uses its `classification`.

**Deletions.** When a connector reports that an item was deleted at the source, ingestion tombstones its document and chunks, writing one `access_audit_log` row per entity with `reason = source_deleted`. The git connector doesn't report deletions. Instead, after a complete listing it tombstones what the repository no longer holds, as described in [What re-ingest does with removed files](#what-re-ingest-does-with-removed-files). The web connector does report them (see [Crawling web pages](#crawling-web-pages)).

The position and last-run state live in `opencg.connector_state`. On an existing volume, create the table once:

```bash
make db-apply SQL=110_connector_state.sql
```

Until you do, `/readyz` on the pipeline and ingestion services reports the missing table.

### Custom API sources

A custom API source ingests the records of an internal system that answers an HTTP `GET` with JSON, such as a policy register or a product catalogue. Each run reads one response from one URL, picks out the records with a [JSONPath](https://www.rfc-editor.org/rfc/rfc9535) expression, and turns each record into one document. A custom API source is always a configured source: there is no one-off run for it.

To add one:

1. Add the source under `ingestion.sources` in `opencg.yaml`. The `fields` expressions are evaluated against each record:

   ```yaml
   ingestion:
     sources:
       - name: policy-register
         connector: custom-api
         classification: internal
         schedule: {every_minutes: 60}
         secrets:
           api_token: {env: OPENCG_SOURCE_POLICY_TOKEN}
         options:
           url: https://policies.example.com/api/v1/policies?status=published&limit=1000
           auth: {header: Authorization, secret: api_token, prefix: "Bearer "}
           records: "$.items[*]"
           fields:
             id: "$.id"                         # required: a string or integer, unique per record
             body: "$.content"                  # required: text, or a list of text
             title: "$.title"                   # optional; defaults to the id
             revision: "$.updated_at"           # optional
             classification_key: "$.sensitivity"  # optional; used with classification_map
             metadata: {owner: "$.owner.name", tags: "$.tags[*]"}
           body_format: markdown              # or text, the default
   ```

2. Put the token in the environment of the ingestion container as `OPENCG_SOURCE_POLICY_TOKEN`, or reference a file with `{file: /run/secrets/<name>}`.

3. Rebuild and restart ingestion, as for any source, then run it once by hand:

   ```bash
   docker compose -f infra/compose/docker-compose.yml exec ingestion \
     uv run --package opencg-ingestion \
     python -m opencg_ingestion.cli source policy-register
   ```

   It prints the number of documents and chunks. Run it again: with nothing changed at the API, it prints `unchanged` and embeds nothing.

Each record becomes a document with the URI `custom-api://<source name>/<id>`, so renaming a source ingests every record again under new IDs; tombstone the old ones. Every document goes to the paragraph chunker, whatever its title, and its metadata holds `record_id` and the fields you mapped, never the URL.

**What the startup check refuses.** Besides the checks every source gets, the ingestion service refuses to start when a JSONPath expression doesn't parse or uses `match()` or `search()` (no regular expressions run over API data), when a static header looks like a credential (`Authorization`, `Cookie`, or a name containing `auth`, `token`, `key`, `secret`, `password` or `session`) or changes routing (`Host`, `Content-Length` and the like), when `auth` names a secret the source doesn't reference, or when a limit is out of range. Credentials only ever come from `secrets` through `auth`.

**Network safety.** The ingestion container fetches these URLs on a timer with nobody watching, so every request is checked:

- only `https`, unless the source sets `allow_http: true`, which a source with `auth` can't;
- never to a loopback, link-local or cloud metadata address, such as `169.254.169.254`, even after a redirect or a change in DNS;
- never to a private address (`10.0.0.0/8`, `192.168.0.0/16`, `172.16.0.0/12` and the like) unless the host is listed in the source's `allow_private_hosts`, as a bare hostname;
- the token is dropped when a redirect leaves the configured host, and cookies are never kept;
- the environment's proxy settings are ignored. For an API behind a private certificate authority, set `ca_file` to the CA's PEM file.

These checks protect what the connector sends. In production, also restrict the ingestion container's outbound traffic at the network level.

**Limits.** A run fails, and keeps its saved position, when the response is not JSON, is compressed, is larger than `max_response_bytes` (default 10 MB), takes longer than `timeout_seconds` (default 30), or holds more than `max_records` records (default 5,000). A record is skipped, and counted in `opencg_ingestion_skipped_total{connector="custom-api",reason="unsupported"}`, when it has no usable `id`, repeats an `id`, has no text body, has a body over 1 MB, or has a value Postgres can't store. A record that contains the source's own token is skipped too, so a token the API echoes never reaches the catalogue.

**What it doesn't do yet.**

- **Pagination.** Only the first response is read. Ask the API for a page large enough for everything (`limit=1000` above); a response with more than `max_records` records fails rather than being cut short.
- **Removed records.** A record that disappears from the API stays retrievable. To withdraw it, tombstone its document and each of its chunks on the admin UI's entity pages.
- **Tightening a classification.** Ingesting again under a stricter `classification` or `classification_map` updates every record that is still in the response, but chunks left over from a longer earlier version keep their old label. Tombstone the source's documents first when you tighten it.

**Graph extraction.** As with git, each text chunk goes to the configured chat model for graph extraction when `providers.extraction.enabled` is on, which by default is Ollama Cloud. Before ingesting confidential API records, turn extraction off or point it at a local model.

### Crawling web pages

The `web` connector turns an allow-listed part of a website, public or intranet, into documents you can search. Use it for a handbook, a policy site or a product guide that has no git repository. It reads each HTML or plain-text page once per run, follows links inside the scope you set, and obeys the site's robots.txt.

To add a web source:

1. Add it under `ingestion.sources` in `opencg.yaml`:

   ```yaml
   ingestion:
     sources:
       - name: handbook-site
         connector: web
         classification: internal
         schedule: {every_minutes: 1440}       # once a day suits most sites
         options:
           start_urls:
             - https://intranet.example.com/handbook/
           allowed_prefixes: []                 # default: each start URL's directory
           allow_private_hosts:                 # needed for intranet hosts
             - intranet.example.com
   ```

2. Rebuild and restart the ingestion service, as for any source.
3. Run it once by hand and check the summary line, which names the pages and chunks ingested:

   ```bash
   docker compose -f infra/compose/docker-compose.yml exec ingestion \
     uv run --package opencg-ingestion \
     python -m opencg_ingestion.cli source handbook-site
   ```

**Scope.** A page is fetched only when its URL starts with one of `allowed_prefixes`. Each prefix must end in `/`, so `https://intranet.example.com/handbook/` never matches `/handbook-old/`. Links, redirects and canonical URLs outside the prefixes are ignored. Every start URL must fall under a prefix.

**Private and intranet hosts.** Ingestion never connects to loopback, link-local or cloud metadata addresses, and connects to private addresses (such as `10.0.0.0/8`) only for hosts listed in `allow_private_hosts`. It checks every address a host resolves to, connects only to an address it checked, and re-checks each redirect. Proxy settings from the environment are ignored. For production, also restrict the ingestion container's outbound traffic with a network egress policy.

**Politeness.** Every request carries the `User-Agent` `opencg-web-indexer/1.0 (+https://github.com/Intelliware/opencg)`, and robots.txt rules for `opencg-web-indexer` (or `*`) are obeyed. Requests go one at a time, spaced by `delay_seconds` or the site's `Crawl-delay`, whichever is longer. A page marked `noindex` isn't ingested, and links on a `nofollow` page, or with `rel="nofollow"`, aren't followed. If robots.txt can't be read (a server error or a timeout), nothing on that site is fetched that run.

**What a page becomes.** Each page is one document, identified by its canonical URL (from `<link rel="canonical">` when it is in scope), so two URLs for one page give one document. Scripts, styles and embedded objects are dropped, and nothing on the page is run. Links to files such as PDFs, images and archives aren't followed, and responses that aren't HTML, XHTML or plain text are skipped and counted in `opencg_ingestion_skipped_total{reason="unsupported"}`. A source's `classification_map` maps page hosts to classifications, for example `{"hr.intranet.example.com": "confidential:hr"}`.

**Limits.** These options bound each run:

| Option | Default | Range | Bounds |
|---|---|---|---|
| `max_depth` | 3 | 0–10 | Link hops from a start URL |
| `max_pages` | 500 | 1–5,000 | Page requests per run (robots.txt not counted) |
| `max_run_minutes` | 60 | 1–720 | Run time; a long `Crawl-delay` stops the run early rather than sleeping past it |
| `delay_seconds` | 1.0 | 0.5–60 | Seconds between requests to one site |
| `timeout_seconds` | 20 | 1–120 | One request, redirects included |
| `max_page_bytes` | 5,000,000 | 1,024–20,000,000 | One response |

Plain `http` start URLs need `allow_http: true`; a redirect from `https` to `http` is never followed. At the default delay, 500 pages take about nine minutes, during which the scheduler runs nothing else.

**Changes and deletions.** A run that finds the same pages with the same text prints `unchanged` and re-embeds nothing. Otherwise every crawled page is ingested again. A page ingested before is tombstoned only on a definite answer: it now returns `404` or `410`, is `noindex`, is disallowed by robots.txt, redirects permanently, names another canonical URL, or is no longer HTML or plain text. A page that fails (a timeout, a server error) is kept and checked again next run. A page that is still there but no longer linked stays too. If you narrow `allowed_prefixes`, pages that fall outside aren't tombstoned automatically: tombstone them from the admin UI.

Renaming a source changes its documents' identities, so the next run ingests every page again under the new name.

### Bounded ingestion

The Git CLI accepts optional positive limits for diagnostics and provider
canaries. Normal ingestion remains unlimited when these options are omitted:

```bash
docker compose -f infra/compose/docker-compose.yml exec ingestion \
  uv run --package opencg-ingestion \
  python -m opencg_ingestion.cli git <repo-url> \
  --max-documents 1 --max-chunks 2
```

### Full smoke and cloud canary

`make smoke` is deterministic and does not call a paid chat provider. It
constructs a uniquely named local Git repository from the committed fixture,
uses the real local embedding model and a compose-local Ollama-compatible chat
stub, verifies current-run vector/graph/audit records and OTel spans, and
terminates after 300 seconds by default.

```bash
make smoke
SMOKE_TIMEOUT_SECONDS=180 make smoke
```

Each fixture copy carries a one-word run token in every chunk, and the smoke's queries include it, so a run finds its own copy among the identical copies earlier runs left. Before it builds its fixture, the smoke also prunes those earlier copies: it tombstones their entities, their two chat-stub concepts and those concepts' edges through the pipeline API (so each tombstone is audited), and deletes their points from Qdrant. A copy whose directory is still in the ingestion container is left alone for two hours, in case its run is still going. Pruning never touches anything outside `git://opencg-smoke-` sources.

In oidc mode the prune acts as `opencg-smoke-prune`, which may also see the `confidential:legal` copy e2e ingests. A stack whose `.env.keycloak` or realm predates that account prunes as `opencg-smoke` and prints `prune: … using opencg-smoke`; a concept or edge that account may not see then answers `404`, and the prune tombstones it directly through the pipeline's graph store, with the same audit row and the actor `opencg-smoke-prune (direct)`. To give an existing stack the account, add `OPENCG__SMOKE_PRUNE__CLIENT_SECRET` from `.env.keycloak.example` to `.env.keycloak` and recreate Keycloak's database (`make down-v` deletes every volume).

The prune stage has its own deadline, `SMOKE_PRUNE_TIMEOUT_SECONDS` (120 by default). On a stack that has run the smoke many times, clear the backlog once without a deadline, then run the smoke:

```bash
tests/smoke/fixture.sh prune
make smoke
```

The prune is safe to rerun: each run picks up where the last stopped. Don't run `make smoke` and `make e2e` at the same time, because each recreates the ingestion container the other is using.

The prune removes only copies that a smoke or e2e run recorded as its own: each run notes its fixture commits in a small table in the stack's Postgres. Copies that older versions of openCG left on your stack, before that record existed, are never pruned. To clear them, do this once:

1. List them and confirm. The command shows each copy whose files and text match the smoke fixture exactly, then asks `Register these <n> copies, so that the prune can remove them? [y/N]`. Answer `y` only if every listed ID is a smoke or e2e run; in a script, pass `--yes` instead of answering.

   ```bash
   tests/smoke/fixture.sh adopt
   ```

2. Prune them. Success looks like `pruned <n> earlier fixture copies`.

   ```bash
   tests/smoke/fixture.sh prune
   ```

If a repository is ingested while the prune runs and rewrites a row the prune was about to tombstone, the prune stops and names that row. Ingest that repository again to restore it.

The real-provider canary is explicit and bounded to one document and two
chunks:

```bash
make smoke-cloud
```

It requires `OPENCG__PROVIDERS__CHAT__BASE_URL`,
`OPENCG__PROVIDERS__CHAT__MODEL`, and
`OPENCG__PROVIDERS__CHAT__API_KEY` in `.env`.

The smoke also scrapes `/metrics` on the pipeline, the ingestion service and
the MCP server (it makes one MCP `retrieve_for_context` call over HTTP, sending
`OPENCG__MCP__HTTP_TOKEN` when it is set), fails if a required metric family is
missing, and checks that ingestion's `opencg_tokens_total{stage="ingest_embed"}`
went up. These checks need no Prometheus, Tempo, Loki or Grafana.

The dev stack includes an OpenTelemetry Collector at
`http://otel-collector:4318`. Set `OTEL_EXPORTER_OTLP_ENDPOINT=none` for an
explicit offline run; smoke reports that trace verification was skipped. The
`/metrics` checks still run in that mode.

`make smoke-obs` is the optional observability smoke: it applies the
observability overlay as well, runs the same smoke, then checks Prometheus,
Tempo, Loki and Grafana (see [Observability](#observability)).

### Test overlays (smoke and e2e)

The default stack (`make up-d`) runs only what a real deployment needs. Test wiring lives in two compose overlays that the test commands apply for you:

- `infra/compose/docker-compose.smoke.yml` (`make smoke`, `make smoke-cloud`, `make e2e`) adds the deterministic `smoke-chat` stub, mounts the committed fixture into ingestion, and allows local repository paths under `/tmp`.
- `infra/compose/docker-compose.e2e.yml` (`make e2e` only) points ingestion's extraction at `smoke-chat`, so a "Run now" from the UI never calls a provider. `OPENCG_TEST_AUTH_MODE` picks the auth mode for `make smoke`, `make smoke-obs` and `make e2e`: `oidc` (the default) adds `infra/compose/docker-compose.oidc.yml` and the `idp` profile, so every service runs in `oidc` mode against the bundled Keycloak and the auth stages run; `none` is the faster path and prints each auth stage it skips.

A third overlay, `infra/compose/docker-compose.observability.yml`, is not a test overlay: it is the optional Prometheus, Tempo, Loki and Grafana stack, applied by `make up-obs` and `make smoke-obs` only (see [Observability](#observability)).

After the e2e suite, its teardown removes `admin-ui-gated` and `smoke-chat` and recreates ingestion with your `.env` settings. Set `E2E_KEEP_OVERLAY=1` to skip that between runs. After `make smoke`, ingestion keeps the smoke overlay (the fixture mount and `/tmp` local roots) until it is next recreated, for example by `make up-d`.

## Vector search

`POST /search/vector` runs the same embeddings + Qdrant path the retrieve pipeline uses but writes no audit row — it is admin/operator exploration. Hit it from the admin UI at `/vectors` or directly:

```bash
curl -X POST http://localhost:8000/search/vector \
  -H 'content-type: application/json' \
  -d '{"query":"prompt caching","top_k":20}'
```

Results are fused across every source collection by Reciprocal Rank Fusion. `top_k` is server-capped at 100.

### The projector

`POST /search/vector/projection` returns the same hits as a 2D map: each hit gets an `x` and `y` in [-1, 1], so close points are similar passages. The pipeline asks the `projector` service, a small container with no host port, to lay the vectors out. It sends vectors only, never IDs, titles or text, and the projector has no secrets.

1. Check it's up with `docker compose --profile dev ps projector`. It reports healthy once its first (slow) start-up compile finishes, which can take about a minute.
2. Watch it in the observability overlay: the `projector` Prometheus job exposes `opencg_projection_requests_total{method,outcome}` and `opencg_projection_seconds`, and the pipeline's `opencg_projection_calls_total{outcome}` counts `ok`, `empty` and `unavailable`.
3. If it's down or slow (over `OPENCG__PROJECTOR__TIMEOUT_S`, default 10 seconds), the route answers `503` with code `projection_unavailable`. Search, retrieval and ingestion are unaffected.

The map uses UMAP from 10 hits, PCA from 3 to 9, and fixed positions for 1 or 2. The same search gives the same map.

## Entity browse and tombstone

Browse via the admin UI (`/entities` with filters) or directly:

```bash
# List with filters
curl "http://localhost:8000/entities?source=git&classification=internal&limit=50"

# Fetch a single entity with lineage (parent + chunks)
curl http://localhost:8000/entities/<entity_id>

# Soft delete (tombstone). Idempotent — re-tombstoning preserves the original timestamp.
curl -X DELETE http://localhost:8000/entities/<entity_id>
```

Tombstoning sets `tombstoned_at` on the catalog row, and from then on the entity is excluded from both retrieval legs (`/retrieve`, and so MCP) and from `/search/vector`. It does not cascade to the entity's chunks. Qdrant points are not deleted (re-ingest deletes them only for content removed from the source; see [What re-ingest does with removed files](#what-re-ingest-does-with-removed-files)): every vector hit is checked against the catalogue at query time, and the number dropped is recorded as the `tombstoned_filtered` span attribute. Re-ingesting the source clears the tombstone.

## Reranking and compression

Two optional retrieval steps run after access control and before the token budget. Both are off by default. Turn them on to put the passages that best answer a question into the budget, instead of the ones the first search ranked highest.

- **Reranking** reads the question and each allowed passage together with a cross-encoder model, `bge-reranker-v2-m3`, and puts the best answers first. It scores up to `top_k` or 20 allowed passages, whichever is larger, and keeps the best `top_k`. The model runs on your machine, in the optional `reranker` container, so no text leaves your stack, and it only ever sees passages the caller may read.
- **Compression** fits the token budget without cutting text where it can. It drops a passage that repeats a higher-ranked one, then drops whole passages that don't fit. Only when no whole passage fits does it shorten the best one, at a paragraph, line or sentence break, and end it with ` […]`.

To turn them on:

1. Add both switches to `.env`:

   ```bash
   OPENCG__RETRIEVAL__RERANK__ENABLED=true
   OPENCG__RETRIEVAL__COMPRESSION__ENABLED=true
   ```

2. Start the stack with the reranker: `make up-d RERANK=1`, or `make demo-up RERANK=1` for the demo stack. The first start downloads about 640 MB into the `reranker-models` volume.
3. Wait until the reranker is healthy (`make up-d` doesn't wait for it):

   ```bash
   docker compose -f infra/compose/docker-compose.yml --env-file .env --profile rerank ps reranker
   ```

   Success is `healthy` in the status column.
4. Run any retrieval. Its response's `usage.by_stage` now has a `rerank` entry with `tokens_in` above zero and a `compress` entry, and its audit row has `model_versions.reranker`.

To turn them off, set both switches to `false` (or remove them) and run `make up-d`. A reranker started earlier keeps running until `make down`.

**If the reranker is down or slow**, retrieval doesn't fail: it keeps the allowed passages in their original order. You can tell, because the `pipeline.rerank` span has `fallback = true` and a `fallback_reason`, `opencg_provider_errors_total{provider="llama-cpp"}` grows (`invalid_response` means the reranker answered with something other than one score per passage), and the audit row has no `model_versions.reranker`.

**Speed.** Reranking 20 passages takes about 6 seconds on a laptop CPU. Watch `opencg_stage_latency_seconds{stage="rerank"}`, and lower `OPENCG__RETRIEVAL__RERANK__CANDIDATES` or `__MAX_CHARS` if it is too slow.

**In the audit row**, each candidate keeps one decision. Reranking adds `rerank_score` to every candidate it scored, and drops the ones below the cut as `rerank_cut`. Compression drops repeats as `duplicate` and passages over the budget as `budget_exhausted`, and marks a shortened passage `truncated` with its `original_tokens`. A compressed retrieval also has `retriever_versions.compress`.

### Entity descriptions

Each entity has a one-line description that says what it is about, shown under its title on `/entities` and at the top of its page. Ingestion takes it from the document's own text, with no model call: the front-matter `summary`, else the first prose paragraph, else a code file's docstring or leading comment. It also stores the front-matter `owner` and document type. The fields are listed in [`API.md`](./API.md#catalogue-and-ingestion).

An admin can rewrite a description on the entity page, or reset it to the document's own text. An edited description is kept when the source is re-ingested. Every edit is recorded in `opencg.entity_edit_log`, which is append-only.

**Upgrading an existing stack.** A volume created before descriptions existed has no `description` column, and both services' `/readyz` return `503` naming `096_entity_description.sql`. To add it and fill the existing rows without re-ingesting:

1. Apply the script: `make db-apply SQL=096_entity_description.sql`. `/readyz` returns `200` again.
2. See what the backfill would change, writing nothing: `make backfill-descriptions DRY_RUN=1`. It prints the rows read, the rows it would change, and the count by source (`front_matter`, `first_paragraph`, `docstring`, `comment`, `edited`, `null`).
3. Run it: `make backfill-descriptions`.
4. Run it again. Success is `changed=0`: the backfill changes only rows whose values differ.

The backfill recomputes the description, owner and front matter from each row's stored text, tombstoned rows included. It keeps an admin's edited description and leaves every other column alone, including `updated_at` and `content_hash`. Rerun it after any upgrade that changes how descriptions are derived; a re-ingest does the same for the sources it touches.

### Document understandings and quality scores

Each document gets an **understanding**: the chat model's reading of it in at most 100 words, saying what it is, what it covers, who it is for and which documents or systems it relies on. It is shown on the entity page under the description. Anyone who can see the document can rate it from 1 ("wrong") to 5 ("exact"), and the mean of each person's latest rating is the document's **quality score**, shown as a badge on `/entities` with a Quality sort. A score from fewer than three people is labelled provisional. Nothing in retrieval or MCP uses the score yet.

**What is sent to the model.** Ingestion sends each document's title, its declared type, owner, version and effective date, and its body up to about 6,000 tokens to the chat endpoint in `providers.chat`, the same endpoint graph extraction already sends every chunk to. The understanding is stored on the document and follows its access control, like the body; it is not in any retrieval result. If documents must not leave your network, point `providers.chat` at a local model, or turn understandings off.

**When it runs.** Once a document and its chunks are written. It is skipped when the stored understanding was written for the same content, model and prompt, so re-ingesting unchanged sources costs nothing. A timeout, provider error or unusable reply is logged with the source, counted in `opencg_understanding_errors_total{reason}`, and leaves the stored understanding as it was; the ingest carries on. Tokens are counted in `opencg_tokens_total{stage="understand"}` and the cost metrics, and the ingest CLI prints how many were generated, skipped and failed.

| Key | Default | Effect |
|---|---|---|
| `OPENCG__INGESTION__UNDERSTANDING__ENABLED` | `true` | Generate understandings at ingest. `false` makes no call and leaves stored ones as they are. |
| `OPENCG__INGESTION__UNDERSTANDING__MAX_INPUT_TOKENS` | `6000` | How much of the body is sent (counted as characters ÷ 4). Longer documents are marked "from the first part of the document". |
| `OPENCG__INGESTION__UNDERSTANDING__TIMEOUT_SECONDS` | `60` | Per-document deadline. |
| `OPENCG__INGESTION__UNDERSTANDING__MAX_WORDS` | `100` | Word limit; it can't be raised above 100. |

**Upgrading an existing stack.** A volume created before understandings existed has no `understanding` column, and both services' `/readyz` return `503` naming `097_document_understanding.sql`. To add it and generate understandings for stored documents without re-ingesting:

1. Apply the script: `make db-apply SQL=097_document_understanding.sql`. `/readyz` returns `200` again.
2. See how many documents would be sent and roughly how many input tokens, with no model call: `make backfill-understanding DRY_RUN=1`.
3. Run it: `make backfill-understanding`. Add `LIMIT=<n>` to stop after `n` documents. After each batch of 50 it prints documents generated, skipped and failed, tokens in and out, and the cost so far.
4. Run it again. Success is `generated=0`: every document is skipped as current. A stopped run resumes the same way.

`FORCE=1` regenerates every understanding, for example after changing the model. A new text restarts the document's quality score from ratings of that text; earlier ratings stay in `opencg.understanding_rating`, which is append-only.

## Document versions

When a document replaces an older version, openCG leaves the older version out of retrieval, so an agent doesn't quote a superseded value next to the current one. You say which document replaces which in each Markdown file's YAML front matter.

1. Give every version an `id` in its front matter.
2. In the newer version, list the versions it replaces in `supersedes`. Or, in the older version, name its replacement in `superseded_by`. Either one is enough; you can write both.
3. Ingest both versions from the same repository, with the same classification.

```yaml
---
id: fee-schedule
version: "1.5"
effective: 2026-09-01
supersedes: [fee-schedule-v1]
---
```

`version` and `effective` are optional; the agent sees them in the fragment's `version` object ([`MCP.md`](./MCP.md#superseded-document-versions)). A reference to a document that isn't ingested, or is tombstoned, is ignored, so the older version stays until its replacement arrives. A link between two repositories or two classifications is ignored too, so one repository can't hide another's documents.

To check it works, retrieve a question the older version answers: it shouldn't appear, and the audit row's `candidate_decisions` record it as `drop` with reason `superseded`. `opencg_retrieval_superseded_total` counts the superseded versions left out (`action="excluded"`) and those returned on request (`action="demoted"`). It counts only candidates the caller may read, so it never reveals that a confidential document matched.

**Upgrading an existing stack.** Apply the lookup index with `make db-apply SQL=095_supersession_index.sql`; without it the lookup is correct but slower on a large catalogue. Then re-ingest every source whose documents declare versions, so their front matter is recorded. To turn the behaviour off, set `OPENCG__RETRIEVAL__SUPERSESSION__ENABLED=false` and run `make up-d`.

## Changing the embedding profile

The embedding profile says how text is wrapped before it is embedded: a query prefix, a document prefix, and a template that puts the document title and heading path before each chunk. Query and document vectors must come from the same profile, so changing any part of it, or the `retrieval.basics.document_profile` switch, means re-embedding everything.

Every vector records the profile's name and a fingerprint of its document prefix and template. Retrieval counts the hits whose name or fingerprint differs from the running configuration, so an edited template shows up even if you keep the name. The template may use only `{title}`, `{heading_path}` and `{text}`, written plain, and must contain `{text}`. Any other field, or a field with a conversion or format spec such as `{text:.100}`, stops the services from starting.

1. Change `embeddings.profile` in `opencg.yaml`, or its `OPENCG__EMBEDDINGS__PROFILE__*` variables in `.env`.
2. Rebuild the pipeline and ingestion images, which carry a copy of `opencg.yaml`:

   ```bash
   docker compose -f infra/compose/docker-compose.yml --env-file .env --profile dev build pipeline ingestion
   ```

3. Run `make up-d` to recreate both containers with the new images and `.env`. On its own, `make up-d` does not rebuild, so it keeps the old `opencg.yaml`; a plain `docker compose restart` picks up neither change.
4. Re-ingest every source with the same commands you first used. Entity IDs are stable, so re-ingesting creates no duplicates. For the demo, run `make demo-seed`, with `CORPUS=…` if the corpus is loaded.
5. Run a few retrievals and check the `pipeline.hybrid_retrieval` span's `profile_mismatch` attribute, which is zero on each request once every source is re-embedded. The counter `opencg_retrieval_profile_mismatch_total` only ever grows, so check that `increase(opencg_retrieval_profile_mismatch_total[15m])` is zero rather than the counter itself.

This zero check applies only with `retrieval.basics.document_profile` on. With it off, vectors record no profile, so every dense hit counts as a mismatch and the count never reaches zero.

Until then, retrieval works but ranks worse. Each pipeline process logs one warning naming the current profile.

**Upgrading an existing stack.** Keyword search uses a stored English text-search column. On a volume created before it existed, apply it with `make db-apply SQL=080_retrieval_fts.sql`; `/readyz` returns `503` naming that script until you do. Then re-ingest, as above, to pick up the `nomic-v1` profile.

## Choosing model providers

openCG calls three kinds of model: an embedding model (for every chunk it stores and every query), a chat model (for knowledge-graph extraction during ingest) and, if you turn them on, a reranker and an intent classifier ([Intent classification](#intent-classification)). Each has its own endpoint under `providers` in `opencg.yaml`: `embeddings`, `chat`, `rerank` and `intent`. This section is for operators who want to run one of them somewhere other than the default.

Each endpoint has two names. The **provider** is a label: tokens, cost, errors and traces are counted under it, and prices are looked up by provider and model. The **adapter** is the client that speaks to the server. One adapter can serve many labels, so a vLLM server and OpenAI can both use the OpenAI-compatible adapter under the labels `vllm` and `openai`.

| Adapter | Serves | Speaks to |
|---|---|---|
| `ollama` | embeddings, chat, intent | Ollama's own API (`/api/embed`, `/api/chat`), locally or on Ollama Cloud |
| `openai-compatible` | embeddings, chat, intent | `/embeddings` and `/chat/completions` on vLLM, LM Studio, llama.cpp, OpenAI, Ollama's `/v1` routes and similar servers |
| `rerank-api` | rerank | `/v1/rerank`, as served by the bundled llama.cpp reranker |

With no `adapter` set, embeddings, chat and intent use `ollama` and rerank uses `rerank-api`, which is what a new stack runs. An adapter that can't serve its endpoint, or a name openCG doesn't know, stops the services at start-up with a message naming the adapters that would work.

**What leaves your network.** Every ingested chunk is sent to the embeddings endpoint, of every classification, confidential included, and so is every query. Chunks sent for extraction go to the chat endpoint. Point either at a hosted provider only if your data may go there. The ingestion service's `/readyz` also makes one small embedding call each time it is checked; compose's own health checks use `/healthz`, so it runs only when you or your monitoring call it.

### Pointing chat at an OpenAI-compatible server

1. Add these lines to `.env`, with your server's values. `<base-url>` is the API root including its version path, such as `http://vllm:8000/v1`; `<label>` is the name you want in metrics and prices, such as `vllm`.

   ```bash
   OPENCG__PROVIDERS__CHAT__ADAPTER=openai-compatible
   OPENCG__PROVIDERS__CHAT__PROVIDER=<label>
   OPENCG__PROVIDERS__CHAT__BASE_URL=<base-url>
   OPENCG__PROVIDERS__CHAT__MODEL=<model>
   OPENCG__PROVIDERS__CHAT__API_KEY=<API_KEY>
   ```

2. Run `make up-d` to recreate the ingestion service with the new settings.
3. Ingest a source. The ingest output shows a line such as `chat: vllm:<model> (adapter openai-compatible)`, and the ingestion service's `/metrics` shows `opencg_tokens_total{stage="graph_extract_text",provider="<label>"}`.

The server must accept JSON mode (`response_format: {"type": "json_object"}`), because extraction asks for a JSON reply. A server that rejects it fails each chunk's extraction, which is counted in `opencg_extractor_errors_total` and never stops the ingest. Smoke tests (by default) and the end-to-end stack keep using their own chat stub whatever you set here, and so does the demo with `DEMO_STUB=1`. The default demo seed and `make smoke-cloud` use the chat endpoint you configure, so they call it too.

### Pointing embeddings at an OpenAI-compatible server

Embeddings work the same way with `OPENCG__PROVIDERS__EMBEDDINGS__*`, with one difference. While `OPENCG__PROVIDERS__EMBEDDINGS__ADAPTER` is unset, the embedding model's address, name and key come from the `OPENCG__OLLAMA__*` settings, as they always have. Once you set the adapter, the `OPENCG__PROVIDERS__EMBEDDINGS__*` settings are used alone and the `OPENCG__OLLAMA__*` ones are ignored for embeddings, so set the adapter, provider, base URL and model. Leave `__API_KEY` out, or empty, when your server needs no key.

The pipeline's `/readyz` reports the embedding model, provider label and adapter in use (`embedding_model`, `embedding_provider`, `embedding_adapter`), so you can check which client is running. A new embedding model usually needs a new vector size, embedding profile and a re-ingest: see [Changing the embedding profile](#changing-the-embedding-profile) and [Swapping the embedding model](#swapping-the-embedding-model).

### Pricing a hosted model

No price rows ship for hosted OpenAI-compatible models. Until you add one, a model's tokens are counted as **unpriced**, never as free: they go to `opencg_cost_unpriced_tokens_total`, and the admin UI shows "unpriced". To price it, add a row with your `<label>` and model to `observability.pricing`, as described in [Pricing](#pricing).


## Answerability coverage

Coverage tells the AI tool how well the returned fragments support the question, so it can say it can't find an answer rather than answer from weak context. Each retrieval then reports which words of the question appear in the fragments it returns, and a level from `strong` to `none`. [`MCP.md`](./MCP.md#coverage-when-the-catalogue-may-not-answer) shows what the model reads.

It is off by default while the benchmark measures it. It makes no model call: it costs one short Postgres text-search query per retrieval, which reads no table. It looks only at the fragments the caller receives, so it can't reveal documents they may not read.

1. Add `OPENCG__RETRIEVAL__COVERAGE__ENABLED=true` to `.env`.
2. Restart the pipeline with `make up-d`.
3. Ask a question through `retrieve_for_context`. Success is a `coverage` object next to `fragments` in the result, and a growing `opencg_retrieval_coverage_total` on the pipeline's `/metrics`.

Two thresholds set the `weak` level. `MIN_TERM_COVERAGE` (default `0.5`) is the share of the question's words that must appear in some fragment. `MIN_DENSE_SCORE` (default `0.5`) is the closest fragment's cosine similarity. Set `MIN_DENSE_SCORE` to an empty value or `null` to turn that test off, which you must do if `qdrant.distance` is `dot`.

Each retrieval adds a `pipeline.coverage` span and a `coverage` entry to the usage envelope. If the coverage query fails, the retrieval still succeeds without `coverage`, and the counter records `level="unavailable"`. To turn coverage off, remove the line from `.env` and run `make up-d` again.

## Intent classification

Intent classification lets a short chat-model call decide how a question is searched. A question for one exact figure leans on keyword search, and a question about a concept leans on meaning-based search. This section is for operators who want to try it.

It is off by default while the benchmark measures it, and with it off no model is called and retrieval is unchanged. When it is on, every question is sent to the model you name under `providers.intent`, in addition to the embeddings endpoint. If that is a hosted model, the questions leave your network. The classifier never falls back to the `chat` endpoint, so a hosted chat model never receives questions you didn't choose to send. A local model keeps them inside the deployment.

The model sees only the question and the labels and source descriptions in your configuration. It never sees fragments, who is asking or any audit data. It picks one of five labels, `lookup`, `conceptual`, `code`, `relational` or `general`, and your configuration turns the label into a plan. The plan only reorders fragments the caller may already read. Access control is unchanged, and a request's `filters` are never widened.

1. Add the endpoint to `.env`: `OPENCG__PROVIDERS__INTENT__PROVIDER`, `OPENCG__PROVIDERS__INTENT__BASE_URL` and `OPENCG__PROVIDERS__INTENT__MODEL`, plus `OPENCG__PROVIDERS__INTENT__API_KEY` for a hosted one. Any chat adapter works ([Choosing model providers](#choosing-model-providers)).
2. Add `OPENCG__RETRIEVAL__INTENT__ENABLED=true` to `.env`.
3. Restart the pipeline with `make up-d`. With the switch on and no `providers.intent`, the pipeline refuses to start and names the setting.
4. Ask a question through `retrieve_for_context`. Success is an `intent` entry in the result's usage, and a growing `opencg_intent_classifications_total` on the pipeline's `/metrics`.

The plan table `retrieval.intent.plans` in `opencg.yaml` gives each label a `dense` and a `keyword` weight (0 to 4) and an advisory `graph_depth` (0 to 2). The weights multiply each search's contribution when the two rankings are combined. A weight of `0` skips that search, and skipping the dense one also skips the embedding call. Both weights can't be `0`.

| Label | `dense` | `keyword` | `graph_depth` |
|---|---|---|---|
| `lookup` | 0.7 | 1.3 | 0 |
| `conceptual` | 1.3 | 0.7 | 0 |
| `code` | 0.8 | 1.2 | 0 |
| `relational` | 1.0 | 1.0 | 1 |
| `general` | 1.0 | 1.0 | 0 |

`graph_depth` is recorded in the audit row for a later graph search to read; this release adds no graph lookups. `retrieval.intent.sources` maps a source label to a one-line description, and the model may name sources that probably hold the answer. Those sources get their scores multiplied by `source_boost` (default 1.5). Nothing is removed, and a request's `source` filter turns the boost off.

Skip rules decide the label without a model call. List them in `retrieval.intent.rules`, in order, each with a regular expression `pattern` and an `intent`; the first match wins. For example, to send anything that looks like a code identifier to the `code` plan:

```yaml
retrieval:
  intent:
    rules:
      - pattern: '\w+\.\w+\(|::|\.py\b'
        intent: code
```

A question longer than `max_query_chars` (default 2000) skips the model too. A bad pattern or an unknown intent stops the service at start-up.

If the model is slow, fails or replies with something unusable, the question is searched exactly as it is with the classifier off. A call that takes longer than `timeout_seconds` (default 5) counts as a failure. The retrieval never fails because of the classifier. The audit row's `intent_plan` records the outcome (`classified`, `rule`, `skipped_long`, `fallback_timeout`, `fallback_error` or `fallback_invalid`), the label, the weights and the model that classified, and `opencg_intent_classifications_total{tenant,intent,outcome}` counts them. The **Intent classification** row of the stage dashboard charts the outcomes. A warning in the pipeline log names the outcome and the endpoint, never the question.

To turn the classifier off, remove `OPENCG__RETRIEVAL__INTENT__ENABLED` from `.env` (or set it to `false`) and restart the pipeline with `make up-d`. There is nothing to migrate back.

## Structured-data routing

openCG answers from documents and code. A question about figures held in a database, such as "How many accounts were opened last quarter, by branch?", needs a text-to-SQL server instead, such as NVIDIA's auto-ontology. Structured-data routing connects openCG to one such server over MCP. Read this section if you run one and want AI tools to reach it from openCG.

Routing acts only when two things are true. Coverage (see "Answerability coverage") says the returned fragments answer the question weakly or not at all, and the question asks for a figure: it contains a word such as "how many", "total" or "average", or one of the terms you list for your data. Nothing is sent anywhere, and nothing changes in any response, until you configure a server. It makes no model call.

It has two modes:

| Mode | What the AI tool gets | What leaves openCG |
|---|---|---|
| `hint` | A `routing` object naming the server and its tool, with a note that it may answer | Nothing |
| `forward` | The server's own answer in `routing.result`, asked as the caller | The question and the caller's access token, sent to the server |

[`MCP.md`](./MCP.md#routing-when-a-database-may-answer) shows what the model reads.

### Who may use it

Before any hint or forward, openCG asks OPA whether the caller may use the action `route.structured`. By default only `admin` holds it. To let other roles use it, add them to `route.structured` in `infra/opa/data/opencg.json`, then run `make opa-revision && make opa-test`. A caller without it sees no `routing` at all, the same as when routing doesn't apply.

A hint never depends on documents the caller may not read. It comes from your settings and from coverage, which looks only at the fragments the caller received.

### Turn on hint mode

1. Turn on coverage: add `OPENCG__RETRIEVAL__COVERAGE__ENABLED=true` to `.env`. Routing refuses to start without it.
2. Add the server's details to `.env`:

   ```bash
   OPENCG__ROUTING__STRUCTURED__ENABLED=true
   OPENCG__ROUTING__STRUCTURED__NAME=auto-ontology
   OPENCG__ROUTING__STRUCTURED__TOOL=<tool-name>
   OPENCG__ROUTING__STRUCTURED__DESCRIPTION=Deposits and lending data, queried with SQL
   OPENCG__ROUTING__STRUCTURED__TERMS=deposit,branch,loan
   ```

   Put the server's tool that takes a question in `<tool-name>`. Write terms in the singular: `deposit` also matches "deposits".
3. Recreate the pipeline so it reads `.env`:

   ```bash
   docker compose -f infra/compose/docker-compose.yml --env-file .env --profile dev up -d --no-deps --force-recreate pipeline
   ```

4. As an admin, ask a question about figures that your documents don't cover. Success is a `routing` object with `"status": "suggested"` next to `fragments`, and a growing `opencg_structured_routing_total` on the pipeline's `/metrics`.

### Turn on forward mode

In forward mode openCG asks the server itself, as the caller, and passes its answer back. It sends the caller's own OIDC access token, never an API key and never a credential of its own, so the server applies its access control to that person. The server must accept tokens from openCG's issuer.

openCG forwards a token only if it names the server in its `aud` (audience) claim. A token issued only for openCG is never sent. In the bundled Keycloak, add an "Audience" mapper for the server's audience to the client your AI tools use.

1. Set up hint mode as above, with `OPENCG__AUTH__MODE=oidc`. Forward mode refuses to start in `none` mode.
2. Add to `.env`:

   ```bash
   OPENCG__ROUTING__STRUCTURED__MODE=forward
   OPENCG__ROUTING__STRUCTURED__URL=https://<server-host>/mcp
   OPENCG__ROUTING__STRUCTURED__AUDIENCE=<server-audience>
   ```

   The URL is the server's Streamable HTTP endpoint, and it must use `https` unless `OPENCG__ENVIRONMENT` is `dev` or `test`. It can't hold a user name or password, because those would replace the caller's token. The audience must differ from `OPENCG__AUTH__OIDC__AUDIENCE`.

   openCG connects to the URL directly and ignores `HTTP_PROXY` and `HTTPS_PROXY`, so no proxy sees the caller's token. For a server behind a private certificate authority, set `SSL_CERT_FILE` on the pipeline.
3. Recreate the pipeline as above.
4. Ask the same question with a token that names the server's audience. Success is `"status": "forwarded"` with the server's answer in `result`. An `access_audit_log` row with `action = "route.structured"` and `decision = "allow"` records the forward, and the retrieval's audit row has `intent_plan.routing`.

openCG writes the access row before it sends anything; if it can't, it sends nothing. If the server fails or times out, the retrieval still returns its fragments, with `"status": "failed"`. The server holds a token that openCG also accepts, so run it inside the same trust boundary as openCG.

### Other settings

| Setting | Default | Meaning |
|---|---|---|
| `__ARGUMENT` | `question` | The tool's argument that takes the question. |
| `__LEVELS` | `none,weak` | Coverage levels that may trigger routing. `partial` is also allowed. |
| `__CUES` | a list of words such as `how many`, `total`, `average`, `top` | Words that mark a question as asking for a figure. Setting it replaces the whole list. |
| `__TIMEOUT_SECONDS` | `20` | The longest a forward may take. |
| `__MAX_RESULT_CHARS` | `8000` | Longer answers are cut, with `truncated: true`. |

Each name starts with `OPENCG__ROUTING__STRUCTURED`. To turn routing off, remove `OPENCG__ROUTING__STRUCTURED__ENABLED` from `.env` and recreate the pipeline. Before a benchmark run, do that and check that a data question returns no `routing`, because the benchmark doesn't record these settings reliably.

## Swapping the embedding model

The vector dimension is per-collection in Qdrant. If you change `embedding_model`, you must also change `qdrant.vector_size` in `opencg.yaml` to match the new model's output dim — and either recreate the Qdrant collections or stand up a fresh tenant.

| Model | Dimension | Notes |
|---|---|---|
| `nomic-embed-text` (default) | 768 | Fast on CPU. Good general baseline. |
| `bge-m3` | 1024 | Multilingual; larger. |
| `qwen3-embedding:8b` | 4096 | Heavy; needs ≥ 16 GB RAM in the Ollama container. |
| `embeddinggemma` | 768 | Google's small embed model. |

Procedure to swap (full reset):

```bash
make down-v
# Edit opencg.yaml: ollama.embedding_model AND qdrant.vector_size
# (also update .env's OPENCG__OLLAMA__EMBEDDING_MODEL, or
# OPENCG__PROVIDERS__EMBEDDINGS__MODEL once its adapter is set)
make up-d
# First start re-pulls the new model.
make ingest-git REPO=<your repo>
```

In-place swap (preserves catalog rows but rebuilds vector points) is not yet supported; a `model-providers` follow-up change adds a re-embed CLI.

## Observability

> **The observability backends are optional.** Prometheus, Tempo, Loki and Grafana are **not** part of the default stack. `make up-d`, `make smoke`, `make e2e` and the CI `stack` job never start them. Turn them on with `make up-obs`; turn them off with `make down`. They add about 1 GB of RAM.

### What works without the overlay

Every service is instrumented whether or not the backends run:

- **Traces.** The MCP server, the pipeline and the ingestion service export OpenTelemetry spans over OTLP/HTTP to the bundled collector, which prints them to its log (`docker compose -f infra/compose/docker-compose.yml logs otel-collector`). An MCP tool call and the pipeline work it triggers share one trace (`mcp.<tool>` → `pipeline.retrieve` → `pipeline.identity` / `pipeline.hybrid_retrieval` / `pipeline.entitle` / `pipeline.rerank` / `pipeline.compress` / `pipeline.assemble` → `model.embed` / `model.chat` / `model.rerank`; the rerank and compress spans appear only when those steps are on), and every span carries `correlation_id`. Exported spans keep the route template (`http.route`) and `error.type`, and strip raw paths, query strings, exception messages, tracebacks and status descriptions.
- **Metrics.** The pipeline (`:8000/metrics`), the ingestion service (`:8100/metrics`) and the MCP server (`:8181/metrics`) serve Prometheus text without authentication. `/metrics` on the MCP server works even when `OPENCG__MCP__HTTP_TOKEN` gates `/mcp`.
- **Usage and cost.** Every `/retrieve` and `/search/vector` response carries a `usage` envelope with per-stage tokens, `by_provider`, `estimated_cost_usd` and `cost_complete`. The retrieval audit row stores the same cost, and the admin UI shows it beside every token count.
- **Logs.** Every service writes structured JSON log lines to stderr, so `docker compose logs` shows them. See [Log lines](#log-lines).

Without the overlay nothing stores the spans or logs, or charts the metrics over time.

### Log lines

The pipeline, the ingestion service (server and CLI), the MCP server and the admin UI's server all write one JSON object per line to stderr. Stdout stays free for the MCP server's stdio channel and the ingestion CLI's summary. A line written during a request, a tool call or an ingestion run carries the IDs you need to find the rest of that work.

| Field | When | Value |
|---|---|---|
| `time` | always | UTC, for example `2026-12-10T23:02:11.482Z` |
| `level` | always | `debug`, `info`, `warning`, `error` or `critical` |
| `service` | always | `opencg-pipeline`, `opencg-ingestion`, `opencg-mcp-server` or `opencg-admin-ui` |
| `message` | always | What happened, for example `request`, `tool call`, `pipeline call` or `ingestion run finished` |
| `trace_id`, `span_id` | inside a trace | The OpenTelemetry trace and span, so you can open the trace in Tempo |
| `correlation_id` | inside a request, tool call or run | The request's correlation ID, or the run ID for ingestion runs |
| other fields | per line | For example `route`, `status` and `duration_ms` on a request line |

Each unit of work logs one summary line. The pipeline and the ingestion service log a `request` line with the method, the route template (such as `/entities/{entity_id}`), the status and the duration. Health checks and `/metrics` scrapes log at `debug`, so they don't appear by default. The MCP server logs a `tool call` line with the tool, the outcome and the error code. The admin UI logs a `pipeline call` line for every call it makes to the pipeline.

To read the lines by eye, pipe them through `jq`:

```bash
docker compose -f infra/compose/docker-compose.yml logs --no-log-prefix pipeline | jq -c '{time, level, message, route, status, trace_id}'
```

**What logs never contain.** Query text, fragment and chunk text, document bodies and titles, model prompts and responses, request and response bodies, tokens, API keys, passwords and cookies. A failure while processing a document logs the exception type and the document's identifier, not the exception message, because a message can quote the document. Lines do keep the identifiers you need to operate the system: entity IDs, source URIs, repository URLs (with any credentials masked), run IDs and status codes.

As a second line of defence, every service passes each line through the same redactor before it is written or shipped. It masks bearer tokens, JWTs, `sk-` and `ock_` keys, credentials in URLs and `password=`-style pairs, and it replaces fields named like `authorization`, `token`, `query` or `text`. The redactor can't recognise free-form content, which is why the rule above keeps content out of log calls in the first place.

### What the overlay adds

`infra/compose/docker-compose.observability.yml` adds five services and changes five:

| Service | Image | What it does |
|---|---|---|
| Prometheus | `prom/prometheus:v3.15.1` | Scrapes the pipeline, ingestion, MCP server, collector, Tempo, Loki and Alertmanager every 15 s, evaluates [`infra/prometheus/rules/opencg.rules.yml`](../infra/prometheus/rules/opencg.rules.yml) and sends firing alerts to Alertmanager ([`infra/prometheus/prometheus.yml`](../infra/prometheus/prometheus.yml)). |
| Alertmanager | `prom/alertmanager:v0.35.1` | Groups, silences and routes Prometheus alerts ([`infra/alertmanager/alertmanager.yml`](../infra/alertmanager/alertmanager.yml)). Safe by default: shipped receivers have no external integrations. |
| Tempo | `grafana/tempo:3.1.1` | Stores traces (monolithic mode, local disk; [`infra/tempo/tempo.yaml`](../infra/tempo/tempo.yaml)). Its OTLP receiver is compose-internal; only the query API is published. |
| Loki | `grafana/loki:3.7.11` | Stores log lines (single binary, local disk; [`infra/loki/loki.yaml`](../infra/loki/loki.yaml)). |
| Grafana | `grafana/grafana:13.2.5` | Six provisioned dashboards in an "openCG" folder, trace-to-log links, and the `opencg-alertmanager` datasource for viewing and silencing alerts ([`infra/grafana/`](../infra/grafana/)). |
| OTel Collector (changed) | unchanged image | Also loads [`infra/otel/otel-collector.tempo.yaml`](../infra/otel/otel-collector.tempo.yaml) (traces to Tempo as well as to its log, and its own metrics on `:8888`, internal only) and [`infra/otel/otel-collector.loki.yaml`](../infra/otel/otel-collector.loki.yaml) (logs to Loki). |
| The four openCG services (changed) | unchanged images | `OPENCG__TELEMETRY__EXPORT_LOGS=true`: each also sends its log lines over OTLP to the collector. The default stack leaves this off, and its collector has no logs pipeline. |

### Turning it on and off

```bash
make up-obs        # dev stack + overlay, detached; waits for health
open http://localhost:3030   # Grafana (admin / admin unless you set a password)
make smoke-obs     # optional: smoke + Prometheus/Alertmanager/Tempo/Loki/Grafana checks
make down          # stops everything, overlay containers included (keeps volumes)
make down-v        # also DELETES the prometheus-data, alertmanager-data, tempo-data, loki-data and grafana-data volumes
```

`make down` always passes the overlay file and `--remove-orphans`, so it removes the overlay's containers whether or not you started them. Running plain `make up-d` while the overlay is up switches the collector back to its default config (log only) and leaves Prometheus, Alertmanager, Tempo, Loki and Grafana running as orphans, and the services stop shipping logs; run `make down` or `make up-obs` to get back to a consistent state.

| Port | Variable | Default | Notes |
|---|---|---|---|
| Grafana | `OPENCG__GRAFANA__HOST_PORT` | 3030 | Not 3000 (admin UI) or 3001 (the e2e overlay's gated admin UI). |
| Prometheus | `OPENCG__PROMETHEUS__HOST_PORT` | 9090 | Web UI and HTTP API, no login. |
| Alertmanager | `OPENCG__ALERTMANAGER__HOST_PORT` | 9093 | Web UI and HTTP API (can create silences), no login. |
| Tempo | `OPENCG__TEMPO__HOST_PORT` | 3200 | Query API, no login. |
| Loki | `OPENCG__LOKI__HOST_PORT` | 3100 | Query API, no login. |

Unlike every other port, these do **not** follow `OPENCG__BIND_ADDRESS`. Prometheus, Alertmanager, Tempo and Loki have no authentication, and traces and logs carry principal, tenant and source names, so they always bind to `127.0.0.1`. From another machine, use an SSH tunnel (`ssh -L 9090:127.0.0.1:9090 host`). Grafana binds to `127.0.0.1` unless you set `OPENCG__GRAFANA__BIND_ADDRESS`; `make up-obs` then refuses to start while `OPENCG__GRAFANA__ADMIN_PASSWORD` is unset or `admin`. This matters most in `oidc` mode, which is the mode for a non-loopback `OPENCG__BIND_ADDRESS`.

### Grafana login

Anonymous access is off, even on loopback. Sign in as `admin` with the password from `OPENCG__GRAFANA__ADMIN_PASSWORD` (default `admin`). Set a real password in `.env` before setting `OPENCG__GRAFANA__BIND_ADDRESS` beyond loopback (`make up-obs` checks). Grafana stores the password in its volume on first start, so changing it later needs `make down-v` (or a password reset with `grafana cli admin reset-admin-password` inside the container).

### Dashboards

The dashboards are code: JSON in [`infra/grafana/dashboards/`](../infra/grafana/dashboards/), provisioned read-only into the "openCG" folder against the fixed datasource UIDs `opencg-prometheus`, `opencg-tempo` and `opencg-loki`. Edits in the Grafana UI are not saved; to change a dashboard, edit it in Grafana, export the JSON, normalise it (sorted keys, `"id": null`, no `version`) and commit it. `make check-dashboards` (part of `make ci-static`) checks every file: valid JSON, a stable `uid`, only those datasource UIDs, and only `opencg_*` metrics that `opencg_shared.metrics` defines.

| Dashboard | Shows |
|---|---|
| openCG / Requests | Request volume, outcomes (`ok`, `error`, `rejected`), MCP latency, links to recent traces in Tempo |
| openCG / Pipeline stages | p50/p95/p99 and throughput for every stage (`identity`, `hybrid_retrieval`, `entitle`, `rerank`, `compress`, `assemble`, `vector_search`, `mcp`, …) |
| openCG / Tokens and cost | Tokens and estimated cost by tenant, provider and model; unpriced tokens |
| openCG / Ingestion | Runs, documents, chunks and duration per connector; ingest embedding tokens; extractor edges and errors |
| openCG / Audit | Retrieval and graph audit writes, failures, and audit coverage of retrievals |
| openCG / Providers | Provider errors by HTTP status or `timeout`, traffic per provider, collector span throughput, scrape targets |

### Finding a trace by correlation ID

Every MCP result and every audit row carries a `correlation_id`. In Grafana, open **Explore → Tempo** and run:

```text
{ span.correlation_id = "<correlation id>" }
```

or query Tempo directly: `curl -G http://localhost:3200/api/search --data-urlencode 'q={ span.correlation_id = "<id>" }'`. Traces are searchable a few seconds after the call ends.

### Finding the logs of a trace

Grafana links traces and logs both ways:

- **From a trace to its logs.** Open the trace in **Explore → Tempo**, then choose **Logs for this span** on any span. Grafana queries Loki for every openCG service's lines with that trace's ID, five minutes either side of the span.
- **From a log line to its trace.** In **Explore → Loki**, expand a line that has a `trace_id`, then choose the **Trace** link beside it.

You can also query Loki yourself in **Explore → Loki**. Replace `<correlation id>` or `<trace id>` with the ID you have:

```text
{service_name=~"opencg-.+"} | correlation_id="<correlation id>"
{service_name=~"opencg-.+"} | trace_id="<trace id>"
```

The service name is a stream label; `trace_id`, `span_id`, `correlation_id` and the line's other fields are structured metadata, so filter on them with `| name="value"` rather than searching the line text. Ingestion CLI runs (`make ingest-git`) are shipped too, under their run ID, even though they never reach `docker compose logs`.

### Metric catalogue

| Metric | Labels | Served by |
|---|---|---|
| `opencg_requests_total` | `tool`, `outcome` (`ok`, `error`, `rejected`) | pipeline, MCP server |
| `opencg_stage_latency_seconds` (histogram) | `stage` | pipeline, ingestion, MCP server (`stage="mcp"`) |
| `opencg_tokens_total` | `stage`, `model`, `provider`, `tenant`, `direction` | pipeline, ingestion |
| `opencg_cost_usd_total` | `provider`, `model`, `tenant` | pipeline, ingestion |
| `opencg_cost_unpriced_tokens_total` | `provider`, `model` | pipeline, ingestion |
| `opencg_provider_errors_total` | `provider`, `error_code` | pipeline, ingestion |
| `opencg_policy_unavailable_total` | `service`, `action` | pipeline, ingestion |
| `opencg_audit_writes_total` | `log` (`retrieval`, `graph`), `outcome` | pipeline |
| `opencg_ingestion_runs_total` | `connector`, `status` | ingestion |
| `opencg_ingestion_documents_total`, `opencg_ingestion_chunks_total` | `connector` | ingestion |
| `opencg_ingestion_tombstoned_total` | `connector` | ingestion |
| `opencg_ingestion_run_duration_seconds` (histogram) | `connector` | ingestion |
| `opencg_ingestion_retries_total` | `connector` | ingestion |
| `opencg_ingestion_skipped_total` | `connector`, `reason` (`unsupported`, `fetch_error`, `unmapped_classification`, `outside_prefix`) | ingestion |
| `opencg_ingestion_tombstoned_total` | `connector` | ingestion |
| `opencg_extractor_edges_total`, `opencg_extractor_errors_total` | `relation`, `state` / `reason` | ingestion |
| `opencg_document_link_writes_total`, `opencg_document_links_changed_total` | `outcome` (`ok`, `stale`, `error`) / `change` (`added`, `removed`) | ingestion |
| `opencg_understanding_errors_total` | `reason` (`timeout`, `provider`, `parse`) | ingestion |
| `opencg_understanding_ratings_total` | `tenant`, `score` | pipeline |
| `opencg_retrieval_profile_mismatch_total` | `tenant` | pipeline |
| `opencg_retrieval_superseded_total` | `tenant`, `action` (`excluded`, `demoted`) | pipeline |
| `opencg_intent_classifications_total` | `tenant`, `intent` (a label, or `none`), `outcome` (`classified`, `rule`, `skipped_long`, `fallback_timeout`, `fallback_error`, `fallback_invalid`) | pipeline |
| `opencg_retrieval_coverage_total` | `tenant`, `level` (`strong`, `partial`, `weak`, `none`, `unavailable`) | pipeline |
| `opencg_wrong_tenant_hits_total` | `stage` | pipeline |
| `opencg_structured_routing_total` | `tenant`, `outcome` (`suggested`, `forwarded`, `no_credential`, `failed`, `denied`, `policy_unavailable`) | pipeline |
| `opencg_ossie_imports_total` | `outcome` (`imported`, `unchanged`, `rejected`, `error`) | pipeline |

Labels never carry query text, principals, entity IDs or correlation IDs. The `provider` label comes from the `provider` field of the `providers.<role>` block that served the call: `ollama` for the compose-local embeddings, `ollama-cloud` for Ollama Cloud chat, `llama-cpp` for the local reranker, or the label you chose for another provider (see [Choosing model providers](#choosing-model-providers)). An older config that says `provider: ollama` with an `ollama.com` base URL is relabelled `ollama-cloud` at start-up, with one log line.

**Ingestion multiprocess metrics.** The ingestion server and the CLI runs started with `docker compose exec` (`make ingest-git`, the smoke) share one container. `PROMETHEUS_MULTIPROC_DIR=/run/opencg-metrics` (a tmpfs) makes every process write its counters there, and the server's `/metrics` sums them, so CLI runs are counted after the process exits. The directory is emptied at every container start (a fresh tmpfs, and the compose `command` clears it before starting the server), so counters reset when the container restarts; Prometheus `rate()` and `increase()` handle that. A multiprocess registry only lists families some process has written to, so a family appears after its first event.

### Pricing

Cost is an estimate from the `observability.pricing` table in `opencg.yaml`: USD per 1,000 tokens, one row per `(provider, model)`, each with a required `source` and `as_of`. A missing `source` or `as_of` stops the service from starting.

- Local Ollama (`ollama` / `nomic-embed-text`) and the local reranker (`llama-cpp` / `bge-reranker-v2-m3`) are priced at zero.
- Ollama Cloud rows use the per-token rates published at <https://ollama.com/pricing>. The default chat model `gemma4:31b` is priced at the published `gemma4` rate ($0.14 input / $0.40 output per million tokens on 2026-11-12). A model missing from the list shows as **unpriced**, never as $0.
- A pair with no row is never counted as free: its tokens go to `opencg_cost_unpriced_tokens_total`, its `cost_usd` is `null`, `cost_complete` is `false`, the admin UI shows "unpriced", and each process logs one warning per pair.

To refresh a rate: check the provider's price page, update `input_usd_per_1k` / `output_usd_per_1k` (the page lists USD per million tokens; divide by 1,000), set `source` and `as_of` to today, then rebuild and recreate the pipeline and ingestion as in steps 2 and 3 of [Changing the embedding profile](#changing-the-embedding-profile) (with the overlay, run `make up-obs` instead of `make up-d`). Prices apply from the restart on; counters and audit rows already written keep the old figures.

**Existing databases.** Cost columns on the audit log come from `infra/postgres/init/060_audit_cost.sql`, which Postgres runs only on an empty volume. On an existing volume apply it once (it is idempotent):

```bash
make db-apply SQL=060_audit_cost.sql
```

### Alerts

Alert rules live in [`infra/prometheus/rules/opencg.rules.yml`](../infra/prometheus/rules/opencg.rules.yml) (group `opencg`) and are evaluated by Prometheus only when the observability overlay is running (`make up-obs`). Every alert aggregates onto allowlisted labels only (`job`, `tool`, `stage`, `provider`, `model`, `error_code`, `action`) so notifications never carry query text, document text, tenants, principals, hostnames or secrets. Run `make check-alerts` to validate rules, unit tests (`promtool test rules`) and Alertmanager config offline.

| Alert | Default threshold | For | Severity | Labels kept |
|---|---|---|---|---|
| `OpencgTargetDown` | `up == 0` for `pipeline`, `ingestion`, or `mcp-server` | 2m | `critical` | `job` |
| `OpencgRequestErrors` | Error share > 5% over 10m (min 10 requests) | 10m | `warning` | `tool` |
| `OpencgProviderErrors` | >= 5 provider errors in 10m | 5m | `warning` | `provider`, `error_code` |
| `OpencgPolicyUnavailable` | Any 503 `policy_unavailable` in 5m | 2m | `critical` | `action` |
| `OpencgToolLatencyHigh` | MCP tool p95 > 10s over 10m (min 10 calls) | 15m | `warning` | none |
| `OpencgDailyCostHigh` | Rolling 24h estimated cost > USD 20 | 5m | `warning` | none |
| `OpencgUnpricedTokens` | Any unpriced tokens in 1h | 15m | `info` | `provider`, `model` |
| `OpencgAlertingWatchdog` | Always firing (`vector(1)`) | none | `none` | none |

#### OpencgTargetDown

Prometheus could not scrape `pipeline`, `ingestion` or `mcp-server` for two minutes. Likely causes: a crashed container, an out-of-memory kill, a startup failure after a bad config change, or a network disconnect. First steps: check `make ps` and `docker compose -f infra/compose/docker-compose.yml logs --tail=100 <service>`, then inspect `/healthz` and `/readyz` on that service.

#### OpencgRequestErrors

More than 5% of calls to one tool ended with `outcome="error"` over a 10-minute window with at least 10 calls. Likely causes: downstream dependency errors (Postgres, Qdrant, Ollama or OPA), invalid client requests or a regression after deploy. First steps: open the **openCG / Requests** dashboard in Grafana, filter Loki by `{service_name=~"opencg-.+"} | level="error"`, and inspect a failing trace in Tempo.

#### OpencgProviderErrors

A model provider returned at least five errors with the same `error_code` (HTTP status or `timeout`) in 10 minutes. Likely causes: upstream rate limits (429), expired API keys (401/403), provider outage (5xx) or an overloaded local Ollama container. First steps: open **openCG / Providers** in Grafana, verify credentials and endpoint health, and check whether retries or fallback models are absorbing the errors.

#### OpencgPolicyUnavailable

One or more requests were answered HTTP 503 `policy_unavailable` because OPA could not be reached or returned no decision. openCG fails closed by design, so affected users cannot read or write until OPA recovers. First steps: check `make ps`, inspect OPA logs (`docker compose -f infra/compose/docker-compose.yml logs --tail=100 opa`), verify OPA `/health`, and confirm the policy bundle loaded without errors.

#### OpencgToolLatencyHigh

The 95th-percentile latency of MCP tool calls (`stage="mcp"`) exceeded 10 seconds over 10 minutes with at least 10 calls. Likely causes: slow embedding or chat responses, Qdrant or Postgres contention, or a large retrieval budget. First steps: open **openCG / Requests** and **openCG / Retrieval**, compare stage latencies (`hybrid_retrieval`, `entitle`, `assemble`, `model.embed`), and inspect slow traces in Tempo.

#### OpencgDailyCostHigh

Total estimated model cost across all providers exceeded USD 20 over a **rolling 24-hour window** (`increase(opencg_cost_usd_total[24h])`, not a calendar day). Counter resets on service restart are handled by `increase()`, and after a burst stops the alert resolves once the burst ages out of the 24-hour window. First steps: open **openCG / Cost & Tokens** in Grafana to identify which provider, model and stage drove the spend, and check for runaway ingestion or retrieval loops.

#### OpencgUnpricedTokens

Tokens were spent on a `(provider, model)` pair missing from `observability.pricing` in `opencg.yaml`. Those tokens are excluded from `opencg_cost_usd_total`, so `OpencgDailyCostHigh` cannot see them. First steps: add a price entry with `source` and `as_of` following [Pricing](#pricing), then rebuild and restart the pipeline and ingestion services.

#### OpencgAlertingWatchdog

Always-firing dead-man's-switch alert with `severity="none"`, routed to the dedicated `watchdog` receiver (12-hour repeat interval). It confirms that Prometheus is evaluating the `opencg` rule group and delivering to Alertmanager. If you connect an external dead-man's-switch monitor, route only the `watchdog` receiver to it so regular receivers stay quiet.

#### Adding receivers with secrets in files

The shipped [`infra/alertmanager/alertmanager.yml`](../infra/alertmanager/alertmanager.yml) defines empty `default` and `watchdog` receivers so nothing leaves the machine by default. To send notifications, copy it to an ignored local file such as `infra/alertmanager/alertmanager.local.yml`, keep every secret in a mounted read-only file referenced via Alertmanager's `*_file` fields (`url_file`, `api_url_file`, `auth_password_file`), and set `OPENCG__ALERTMANAGER__CONFIG=../alertmanager/alertmanager.local.yml` in `.env`:

```yaml
receivers:
  - name: default
    webhook_configs:
      - url_file: /run/secrets/alertmanager-webhook-url
        send_resolved: true
  - name: watchdog
```

Never commit receiver URLs, tokens or passwords into `alertmanager.yml` or `.env`.

#### Silencing alerts and changing thresholds

To silence an alert during maintenance, open Alertmanager at `http://localhost:9093` (or **Alerting → Silences** in Grafana using the `opencg-alertmanager` datasource) and match on `alertname` and any allowlisted label.

To change alert thresholds without dirtying git, copy [`infra/prometheus/rules/`](../infra/prometheus/rules/) to your own directory, edit the constants in `opencg.rules.yml`, point `OPENCG__PROMETHEUS__RULES_DIR` at that directory in `.env`, and run `make up-obs`.

### Retention, disk and RAM

| Backend | Retention | Volume |
|---|---|---|
| Prometheus | `OPENCG__PROMETHEUS__RETENTION` (default `7d`), capped at 2 GB | `prometheus-data` |
| Alertmanager | 120 h notification log and silences (Alertmanager default) | `alertmanager-data` |
| Tempo | 48 h of trace blocks | `tempo-data` |
| Loki | 72 h of log lines, so logs outlive the traces they link to ([`infra/loki/loki.yaml`](../infra/loki/loki.yaml)) | `loki-data` |
| Grafana | users and preferences only (dashboards come from files) | `grafana-data` |

The backends add about 1 GB of resident memory. Measured on 2026-11-12 after `make smoke-obs`, Tempo used about 340 MB, Grafana about 260 MB and Prometheus about 70 MB; Loki is estimated at 150 to 300 MB and Alertmanager uses roughly 30 to 50 MB. Tempo and Loki grow with volume and retention. On Docker Desktop, make sure the VM has headroom before `make up-obs`. `make down-v` deletes all five volumes.

### Observability troubleshooting

- **A Prometheus target is down** (Prometheus → Status → Targets, or `curl -s localhost:9090/api/v1/targets`): `pipeline`, `ingestion`, `mcp-server` are scraped on their container ports, `otel-collector` on `:8888`, `tempo` on `:3200`, `loki` on `:3100` and `alertmanager` on `:9093`. A down `otel-collector` target usually means the collector was started without the overlay config; run `make up-obs` again. A down app target usually means the service is still starting or restarting (`make ps`).
- **Rule group `opencg` missing in Prometheus**: verify `OPENCG__PROMETHEUS__RULES_DIR` points to a directory containing `opencg.rules.yml` (default `../prometheus/rules`), run `make check-alerts`, and check Prometheus logs for rule-loading errors.
- **No active Alertmanager in Prometheus** (`curl -s localhost:9090/api/v1/alertmanagers`): check that the `alertmanager` container is healthy (`curl -s localhost:9093/-/ready`) and that `OPENCG__ALERTMANAGER__CONFIG` points to a valid Alertmanager YAML file (`amtool check-config`).
- **No traces in Tempo**: check that the collector loaded all three configs (`otel-collector.yaml`, `otel-collector.tempo.yaml` and `otel-collector.loki.yaml`; `docker compose ... logs otel-collector` should show the `otlp/tempo` exporter), that `OTEL_EXPORTER_OTLP_ENDPOINT` is not `none`, and that Tempo is ready (`curl localhost:3200/ready`). Export errors to `tempo:4317` in the collector log mean Tempo is not running. Search results appear a few seconds after a trace ends.
- **Grafana shows "No data"**: the time range may predate the first scrape, or a family has not been written yet (for example `opencg_provider_errors_total` stays empty until a provider call fails).
- **No logs in Loki**: check that Loki is ready (`curl localhost:3100/ready`) and that the collector loaded all three configs (its log should show the `otlphttp/loki` exporter; run `make up-obs` again if not). A service only ships logs when the overlay set `OPENCG__TELEMETRY__EXPORT_LOGS=true` on it, so a service started with plain `make up-d` ships nothing until you run `make up-obs`. Lines can take a few seconds to appear. Query by label, for example `{service_name="opencg-pipeline"}`, before adding filters.
- **Grafana port clash**: move it with `OPENCG__GRAFANA__HOST_PORT` in `.env`.

### Proving the checks can fail

`make smoke-obs-negative` (`tests/smoke/obs-negative.sh`) proves the observability smoke checks catch broken configs. For each row in `tests/smoke/faults/cases.tsv`, it passes a compose override via `SMOKE_COMPOSE_EXTRA` to `make smoke-obs` and requires the smoke to fail with that check's error message after the preceding check passes. It then runs a clean `make smoke-obs` and requires it to pass.

The cases break one thing each:

| Case | What it breaks | The check that must fail |
|---|---|---|
| `tempo-exporter-removed` | The collector stops sending traces to Tempo | Tempo trace for the traced call |
| `ingestion-metrics-unscraped` | Prometheus scrapes ingestion on a path that serves nothing | Prometheus targets up |
| `loki-log-export-off` | The four openCG services stop sending their logs to the collector | Loki lines for the traced call |

The runner recreates `otel-collector`, `prometheus` and the four openCG services with broken settings while it runs, so avoid running it against a shared stack. An `EXIT`/`INT`/`TERM` trap restores all of them to the clean overlay config on any stop or interrupt. Full logs for each case are written under `tests/smoke/.obs-negative/`.

To add a fault case, add a compose override under `tests/smoke/faults/` and a tab-separated row to `tests/smoke/faults/cases.tsv` naming the override, the expected failure pattern and the preceding pass line from `tests/smoke/run.sh`.

## Audit log

Every retrieval writes a row to `opencg.audit_log` (range-partitioned by UTC week on `created_at`, append-only enforced by trigger). On fresh volumes, `infra/postgres/init/130_audit_partitions.sql` creates weekly partitions (`opencg.audit_log_pYYYYMMDD`, Monday 00:00 UTC to next Monday 00:00 UTC) for the current week and the next four weeks. The pipeline runs `opencg.ensure_audit_partitions(audit.partitions.weeks_ahead)` at startup and then every `audit.partitions.check_interval_hours` under a transaction-scoped Postgres advisory lock.

Two endpoints read recent rows and one full record; search and legal hold follow below.

```bash
# Both are scoped to the caller's tenant: another tenant's row is a 404.
curl http://localhost:8000/audit/recent?limit=50
curl http://localhost:8000/audit/42
```

The admin UI's `/queries` page consumes these.

### Searching the audit log

`GET /audit/search` finds retrievals by correlation ID, user, tool, entity and time, newest first. It needs the `audit.search` action, which the default policy gives only to `admin`. The parameters and response are in [`API.md`](./API.md#retrieval-health-and-audit).

```bash
# Every retrieval by alice on 1 December 2026 (UTC); pass next_cursor as before= for the next page.
curl -H "Authorization: Bearer <token>" \
  "http://localhost:8000/audit/search?principal=alice&since=2026-12-01T00:00:00Z&until=2026-12-02T00:00:00Z"
# Every retrieval that considered one entity, whether it was returned, denied or dropped.
curl -H "Authorization: Bearer <token>" "http://localhost:8000/audit/search?entity_id=<entity-id>"
```

Search returns the fields of `GET /audit/recent` plus `legal_hold`, all of which `GET /audit/{id}` already shows anyone with `audit.read`, and no document text: audit rows store a request's query and entity IDs, never what the documents say. Neither search nor the older audit routes yet hide a query or an entity ID from someone whose roles don't cover the documents that request returned. That filtering is planned for every audit read at once.

The entity filter uses a GIN index on `audit_log.candidate_ids`. On an existing volume, create it once; search works without it, only more slowly:

```bash
make db-apply SQL=115_audit_search.sql
```

### Placing a legal hold

A legal hold keeps a retrieval audit row for a legal matter. The row's `legal_hold` column becomes `true`, and the database trigger refuses ever to set it back, so a hold is permanent. Only `admin` holds the `audit.legal_hold` action by default.

```bash
curl -X POST -H "Authorization: Bearer <token>" "http://localhost:8000/audit/<audit-id>/legal-hold"
# {"id": <audit-id>, "legal_hold": true, "changed": true}
```

Each hold writes an `access_audit_log` row with your principal, `action = "audit.legal_hold"` and the row ID as `resource`, in the same transaction as the hold. Holding a held row returns `changed: false` and is recorded too. The smoke test holds the audit row of its own retrieval each run, so a stack you smoke-test keeps one held row per run.

On an existing volume created before `130_audit_partitions.sql`, apply the script once and restart the pipeline:

```bash
make db-apply SQL=130_audit_partitions.sql
```

Rows already in `opencg.audit_log_default` are never moved or deleted; if the current week already has rows in `audit_log_default`, `ensure_audit_partitions` skips that week and starts creating partitions from next week. To pre-create additional weeks by hand, run:

```sql
SELECT * FROM opencg.ensure_audit_partitions(8);
```

### Retention of the retrieval audit log

openCG never drops, detaches or deletes audit data on its own. Retention is an operator procedure guided by the read-only report `opencg.audit_partitions(<retention_days>)` (pass your configured `audit.retention_days` value; passing `0` marks nothing as past retention):

1. Inspect the partitions:

```sql
SELECT * FROM opencg.audit_partitions(90);
```

2. For each partition with `past_retention = true` and `has_legal_hold = false`, detach it concurrently as its own statement outside any transaction block (do not wrap multiple detaches in `BEGIN`/`COMMIT`), and wait for it to return before moving on:

```sql
ALTER TABLE opencg.audit_log DETACH PARTITION opencg.audit_log_p20260105 CONCURRENTLY;
```

3. Archive the detached table if your records policy requires it, for example with `pg_dump -t opencg.audit_log_p20260105`.
4. Only after the detach has returned, drop the detached table:

```sql
DROP TABLE opencg.audit_log_p20260105;
```

Never detach or drop a partition where `has_legal_hold = true`, and never drop `opencg.audit_log_default`.

### Replaying a retrieval

Use replay to verify the context a retrieval returned or to compare it with what the same request returns today. Find the record's ID by [searching the audit log](#searching-the-audit-log). You need `audit.replay` for either mode and `audit.replay_as` to repeat the request as the original caller. The default policy grants both actions to `admin`. You can only replay records from your tenant, and rerunning requires you to hold every role recorded for the original caller.

Verify the historical context with the command below. Replace `<token>` with your access token and `<audit-id>` with the record ID. Look for `outcome: "verified"` when the stored context matches.

```bash
curl -fsS -X POST -H "Authorization: Bearer <token>" \
  "http://localhost:8000/audit/<audit-id>/replay"
```

To compare against today's results, add `-H 'Content-Type: application/json' -d '{"mode":"rerun"}'` to the command. Check `outcome` and the `diff` for changes in candidates, decisions or included text. A rerun uses the current embedding provider and can incur its usual costs. See the [API reference](./API.md#retrieval-health-and-audit) for the full response and the outcomes for older rows.

On an existing Postgres volume, apply the replay schema before deploying the new services.

```bash
make db-apply SQL=118_audit_replay.sql
```

Reload OPA's updated policy and rebuild the pipeline. Check that the pipeline and ingestion `/readyz` endpoints both return HTTP `200`.

Stored text can contain confidential fragments and persists after a document is re-ingested or tombstoned. Reconstruction checks your current entitlements against both the current document and the source and classification recorded with the retrieval. Include the replay tables and the retrieval audit log in your database and backup capacity planning. To measure space used by the replay tables and their indexes, run this query in the openCG database.

```sql
SELECT pg_size_pretty(pg_total_relation_size('opencg.context_text')) AS context_text,
       pg_size_pretty(pg_total_relation_size('opencg.audit_replay_log')) AS replay_log;
```

## Known issues

- **No schema migrations.** Changing an init script needs a fresh volume (`make down-v`) or `make db-apply SQL=<file>`.
- **CLI runs are not in the run history.** `opencg-ingest git` and `opencg-ingest source` (including `make demo-seed`) don't appear on `/ingestion`. Runs started from the admin UI, the HTTP API or a schedule are kept in Postgres.
- **One scheduler per deployment.** The scheduler runs inside the ingestion service, and you run one ingestion service per tenant (see [One ingestion replica](#troubleshooting)), so each tenant has one scheduler. A second replica would start a second scheduler and mark the first one's live runs `interrupted`.
- **Development-only dependency advisories** remain in copies of `ws` bundled inside Storybook's Vite and Playwright; none ships in a service image. They are listed with their exposure in [`SECURITY.md`](../SECURITY.md#dependency-advisories).
- **`none` auth mode is the default.** It is meant for a single-user, loopback-only stack. Use `oidc` for anything shared; see [`SECURITY.md`](../SECURITY.md#deployment-model-and-known-stopgaps).

## Troubleshooting

### Fresh clone

- **`make up-d` fails with `env file …/.env not found`**: run `cp .env.example .env` first.
- **`Bind for 127.0.0.1:<port> failed: port is already allocated`**: another process or stack owns that port. Move openCG's side with the matching `OPENCG__*__HOST_PORT` in `.env` (see "Network exposure and host ports"), then `make up-d`. `docker ps --format '{{.Names}}\t{{.Ports}}'` shows who holds it.
- **The MCP server or admin UI never becomes healthy**: both wait for the pipeline, which waits for Postgres, Qdrant, Valkey and Ollama. `make ps` shows which dependency is still starting.
- **`make test` can't find `pytest`, or `make lint` can't find `ruff`**: run `make bootstrap`, which installs the root `dev` dependency group (pytest, pytest-asyncio, respx, ruff) from `uv.lock`.
- **`make e2e` says Chromium is missing**: `make bootstrap` installs it, or run `pnpm --filter @opencg/admin-ui exec playwright install chromium`. On Linux add `--with-deps` for the system libraries.
- **Images rebuild slowly or the build context is huge**: the repo-root `.dockerignore` keeps `node_modules`, `.venv` and build output out of the context. If you vendor something large, add it there.

### Production-shaped local stack

- **`make up-local-prod` prints lines such as `.env.local-prod: OPENCG__POSTGRES__PASSWORD is required…`**: the preflight refuses the file before anything starts. Fix each named setting, or run `make local-prod-init` for a fresh pair of files. It never prints a value.
- **`docker compose: v2.24.0 or later is required`**: the profile resets ports with `!reset`, which older Compose versions don't understand. Upgrade Docker Compose.
- **`make local-prod-init` says a file already exists**: it never overwrites. Delete the file you want regenerated, and `make down-local-prod V=1` first if the stack already ran with the old secrets.

### Bundled Keycloak

- **`keycloak-env: … still assigned in .env`**: `.env` holds Keycloak secrets that now belong in `.env.keycloak`. Delete them, or move them if you use the bundled Keycloak; see [Moving Keycloak secrets to .env.keycloak](#moving-keycloak-secrets-to-envkeycloak).
- **A service stops with `… reached this service, which never uses them`**: your own orchestration passed those lines to the service; the compose file never does. Remove them from what your orchestration passes, then recreate the services.
- **`keycloak-env: .env.keycloak not found, and the bundled Keycloak needs it`**: outside `dev` and `test` the stack never copies the example. Copy `.env.keycloak.example` to `.env.keycloak` and set real values.
- **`keycloak-env: OPENCG__KEYCLOAK__DB_PASSWORD is empty`**: set it in `.env.keycloak`. A shell variable with that name wins over the file even when it is empty, so also check `env | grep -c OPENCG__KEYCLOAK__DB_PASSWORD` prints `0`, and `unset` it if not.
- **`keycloak-env: Docker Compose … is too old`**: upgrade to Docker Compose v2.17 or later.
- **`keycloak-env: line … of .env.keycloak … so Compose can't read the file`** (or `.env`): fix the named line, often a quote that is never closed. The check runs before Compose, whose own error message could show the value.
- **`keycloak-env: OPENCG__KEYCLOAK__DB_PASSWORD … still has a public dev-only- value`**: outside `dev` and `test`, set a real password in `.env.keycloak`, or unset a shell variable with that name. Postgres is left untouched until you do.
- **`keycloak-env: Postgres did not accept TCP connections within …`**: Postgres is still starting, often the first start of a new volume. Check `make logs`, then run the command again, or set `KEYCLOAK_ENV_PG_WAIT` to a longer wait in seconds.
- **Keycloak stops with `… must be set (see .env.keycloak.example)`**: compose ran without `--env-file .env.keycloak`. Use `make`, or the two-file command in [Using the bundled Keycloak](#using-the-bundled-keycloak).
- **MCP sign-in fails with `403` from `/clients-registrations/`**: the realm refuses anonymous registration, as it does outside `dev` and `test`. Keycloak still advertises the registration endpoint, because administrators use it with initial access tokens, so clients without a client ID try it and get `403`. Create a client for that MCP client and give it the client ID; see [Registering MCP clients by hand](#registering-mcp-clients-by-hand).

### Hydration stress check

`make hydration-stress` loads every admin route from several concurrent Chromium browsers against the running production build and counts React hydration errors (#418), other console errors, pages that never hydrated, and client navigations that don't commit within 5 s. It prints a JSON summary (set `SUMMARY_FILE` to also write it to a file) and fails if any count is above zero.

- It needs seeded data, so run it after `make smoke` or `make e2e`.
- When the admin UI requires sign-in (`oidc` mode, as in CI), every browser reuses the signed-in `alice` session that `make e2e` saves in `services/admin-ui/e2e/.auth/alice.json`, so run `make e2e` first (or point `STORAGE_STATE` at another Playwright storage state). Without a session it stops with a message naming the sign-in redirect.
- Defaults: `BROWSERS=7 CYCLES=30`, 1,680 page loads, a few minutes. Override with `make hydration-stress BROWSERS=4 CYCLES=10`.
- Run the full default pass on **every Next.js or React version bump**. CI runs the smaller 4 × 10 pass nightly in the `stack` job.
- Background: issue #2 only appeared under this kind of load. On Next 15.5.29 it hit about 6–8% of loads; it must stay at zero.

### Running stack

- **`make up-d` hangs on `ollama` health** — first start has to download the embedding model. Tail `docker compose logs ollama` to watch the pull. If it hangs longer than ~5 minutes, check the host's network access to `registry.ollama.ai`.
- **`pipeline /readyz` returns 503** — typically Postgres or Qdrant is still starting; `make ps` shows healthcheck state. If the detail names a missing table or column, the volume predates an init script: run the `make db-apply SQL=…` it prints.
- **Graph extraction or document understandings are missing** — ingest succeeds but no graph edges or understandings appear. Two causes. (1) The chat model does not exist: ingestion's `/readyz` stays `200` but lists a `warnings` entry, the ingestion log has one `ERROR` naming the model, and `opencg_provider_errors_total{error_code="model_unavailable"}` counts each failed call. Set `OPENCG__PROVIDERS__CHAT__MODEL` to a model your provider serves (Ollama Cloud retires models), then restart ingestion and run the ingestion CLI's `re-extract` command. (2) No `providers.chat` block is configured: the service logs one start-up warning and skips extraction. Add the block (see `opencg.yaml`).
- **Observability overlay problems** — see [Observability troubleshooting](#observability-troubleshooting).
- **Embedding errors after a model swap** — Qdrant collections retain the old vector dimension. Run `make down-v` and re-ingest.
- **A setting in `.env` has no effect**: only the services that read a setting receive it, and a shell variable with the same name wins. See [Configuration](#configuration).
- **Smoke fails with `… holds variables neither its compose environment nor its image sets` or `… lacks variables its compose environment gives it`**: the container was created from an older configuration, or something outside compose changed it. Run `make up-d` to recreate it, then `make smoke` again.
- **`Authorization: Bearer …` showing up in local Ollama logs** — fine. Local Ollama ignores the header. If you don't want it, leave `OPENCG__OLLAMA__API_KEY` unset.
