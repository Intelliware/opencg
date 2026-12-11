# Operations

Operational runbook for the v0 stack (see [`bootstrap-thin-mvp`](../openspec/changes/archive/2026-11-10-bootstrap-thin-mvp/proposal.md) for the authoritative contract).

## Bringing the stack up

```bash
cp .env.example .env
make up-d    # build + start in the background
make ps      # check status
make logs    # follow combined logs
make down    # stop (keeps volumes); also removes the optional observability containers
make down-v  # stop + DELETE volumes (loses everything, incl. Prometheus/Tempo/Grafana data)
```

Prometheus, Tempo and Grafana are **not** started by `make up-d`. They are an optional overlay you turn on with `make up-obs`; see [Observability](#observability).

First start downloads the Postgres+AGE image, the Qdrant image, the Valkey image, and the Ollama image, and then pulls the configured embedding model (~270 MB for `nomic-embed-text`). Expect 3–5 minutes on a typical laptop.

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

Ollama defaults to 11435 so it doesn't shadow a native Ollama app on 11434. The `curl` examples below use the default ports; substitute yours if you moved them. `make smoke` and `make e2e` read the same host-port variables from `.env`, and the Keycloak credentials they sign in with from `.env.keycloak`.

## Authentication and access control

openCG has two auth modes, set once for every service with `OPENCG__AUTH__MODE`:

| Mode | Who you are | When to use it |
|---|---|---|
| `none` (default) | Every request runs as the stub identity (`OPENCG__IDENTITY__PRINCIPAL` / `ROLES` / `OPENCG__TENANT`, default `local-dev` / `admin,reader` / `default`). The admin UI shows an "Unauthenticated mode" banner. | A single-user stack on your own machine. Services **refuse to start** in this mode if `OPENCG__BIND_ADDRESS` is not a loopback address. |
| `oidc` | Every request except `/healthz`, `/readyz`, `/metrics` and the admin UI's sign-in routes needs an access token from one OpenID Connect issuer. Identity comes only from the token. | Anything shared, and every non-dev deployment. |

Policy runs in **both** modes: OPA decides what each identity may see and do, so turning on OIDC changes who you are, not which rules apply.

`OPENCG__ENVIRONMENT` (`dev`, `test`, `staging` or `production`) names the deployment. An **unset value means `production`**, in every service and in the compose stack; `.env.example` sets `dev`. An `.env` written from scratch without this line therefore gets no dev users, no API keys and no dev-only secrets.

### Using the bundled Keycloak

The stack includes a Keycloak service so you can run OIDC without your own IdP. It runs in the same compose project, keeps its data in its own `keycloak` database on the stack's Postgres, and is only started in `oidc` mode. In `.env`:

```bash
OPENCG__AUTH__MODE=oidc
OPENCG__AUTH__OIDC__ISSUER=http://localhost:8380/realms/opencg
OPENCG__AUTH__OIDC__INTERNAL_URL=http://keycloak:8080/realms/opencg
OPENCG__ADMIN_UI__PUBLIC_URL=http://localhost:3000   # match OPENCG__ADMIN_UI__HOST_PORT
```

Then `make up-d` (it adds the `idp` profile itself). Keycloak is at <http://localhost:8380> (admin console user `admin`, password `OPENCG__KEYCLOAK__ADMIN_PASSWORD`).

- **Realm `opencg`:** roles `admin`, `reader`, `legal`; the admin UI client `opencg-admin-ui`; service accounts `opencg-smoke` (admin, reader), `opencg-smoke-reader` (reader) and `opencg-smoke-legal` (reader, legal) for smoke, e2e and scripts.
- **Dev users** `alice` (admin, reader), `bob` (reader) and `carol` (reader, legal) are imported **only** when `OPENCG__ENVIRONMENT` is `dev` or `test`. In `staging`/`production` the realm has no users and the smoke clients are disabled.
- **Secrets:** Keycloak's passwords and client secrets live in a second file, `.env.keycloak` (template: `.env.keycloak.example`, gitignored like `.env`). Compose reads it only to fill in variables: Keycloak gets its secrets by name, Postgres gets only `OPENCG__KEYCLOAK__DB_PASSWORD`, and no openCG service gets any of them. The admin UI's client secret, `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET`, stays in `.env`, because the admin UI needs it. With `OPENCG__ENVIRONMENT=dev` or `test`, `make up-d`, `make smoke`, `make e2e` and `make demo-up` copy the example the first time they start Keycloak. In any other environment they stop and ask you to create it.
- **Public values:** the `dev-only-…` values in both example files are public; change all of them before Keycloak is reachable from any network. Outside `OPENCG__ENVIRONMENT=dev` or `test` (an unset value means `production`), each process **refuses to start** while a variable in its own environment still starts with `dev-only-`, and the message names the variables. Keycloak checks every `OPENCG__*` and `KC_*` variable it gets, including those from `.env.keycloak`. Keycloak reads them at the first realm import, so changing them later needs `make down-v` or the Keycloak console.
- **Production with the bundled Keycloak:** delete or replace the six smoke and dev-user lines in `.env.keycloak` (`OPENCG__SMOKE__*`, `OPENCG__SMOKE_READER__*`, `OPENCG__SMOKE_LEGAL__*` and `OPENCG__IDP__*`). Keycloak doesn't use them there, but it still refuses their public values.
- **Why two URLs:** browsers reach Keycloak at the public issuer (`localhost:8380`), containers at `keycloak:8080`. Tokens always carry the public issuer; `INTERNAL_URL` is only where services fetch discovery and keys.
- **Keycloak's database:** whenever the stack starts Keycloak, it first gives Postgres the database password and creates the `keycloak` role and database if they are missing. The first time, on a stack that ran without Keycloak, this recreates the Postgres container once; its data volume is kept, and the command says so first. `make db-apply SQL=015_keycloak_db.sh` runs the same step on its own.

To run compose yourself with the bundled Keycloak, pass both files before the subcommand. This needs Docker Compose v2.17 or later (`docker compose version`):

```bash
docker compose -f infra/compose/docker-compose.yml --env-file .env --env-file .env.keycloak \
  --profile dev --profile idp up -d
```

A plain compose command skips the checks that `make` runs first. In `dev` or `test`, a Keycloak line still left in `.env` then keeps reaching every openCG service, which only logs a warning. Outside `dev` and `test` the services refuse to start; see [Moving Keycloak secrets to .env.keycloak](#moving-keycloak-secrets-to-envkeycloak).

It also skips the Keycloak database step. If your stack has already run without the bundled Keycloak, its Postgres has neither the database password nor the `keycloak` role, so run `make db-apply SQL=015_keycloak_db.sh` once before your first two-file command. It gives Postgres the password and creates the role and database; Keycloak then starts against them.

### Connecting your own IdP (Entra ID, Okta, Auth0, Keycloak)

Set the public issuer and leave `INTERNAL_URL` unset:

```bash
OPENCG__AUTH__MODE=oidc
OPENCG__AUTH__OIDC__ISSUER=https://login.microsoftonline.com/<tenant-id>/v2.0
OPENCG__AUTH__OIDC__AUDIENCE=opencg            # the `aud` your IdP puts in access tokens
OPENCG__AUTH__OIDC__PRINCIPAL_CLAIM=preferred_username   # falls back to `sub`
OPENCG__AUTH__OIDC__ROLES_CLAIM=roles          # dotted path: realm_access.roles, groups, ...
OPENCG__AUTH__OIDC__TENANT_CLAIM=              # empty = OPENCG__TENANT; when set, tokens without it get 401
OPENCG__ADMIN_UI__OIDC__CLIENT_ID=<admin UI client id>
OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET=<secret>
OPENCG__ADMIN_UI__PUBLIC_URL=https://opencg-admin.example.com
OPENCG__MCP__PUBLIC_URL=https://opencg-mcp.example.com
```

Register with the IdP:

1. **An API / resource with audience `opencg`.** Access tokens must carry it in `aud`, be signed with RS256 or ES256, and include the roles claim you configured. Role values must match the policy data (`admin`, `reader`, and one per confidential domain, e.g. `legal`).
2. **The admin UI** as a confidential web client: authorization code with PKCE, redirect URI `${OPENCG__ADMIN_UI__PUBLIC_URL}/api/auth/callback`, post-logout redirect `${OPENCG__ADMIN_UI__PUBLIC_URL}/`, refresh tokens on.
3. **MCP clients.** The MCP server publishes `/.well-known/oauth-protected-resource`, which points OAuth clients (claude.ai, Claude Code) at your issuer. With an IdP that supports dynamic client registration (Keycloak, Okta, Auth0), clients register themselves. **Entra ID does not**, so pre-register one app registration per MCP client and enter its client ID in the client:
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

Put the printed entry in a JSON list in a file and point `OPENCG__AUTH__API_KEYS_FILE` at it. Only the key's SHA-256 is stored. Clients send `Authorization: Bearer ock_…`; requests are audited with `auth_method = "api_key"` and go through the same policy as any other principal. Outside `dev`, a configured key file, or `OPENCG__MCP__HTTP_TOKEN` (now a legacy dev-only key), stops every service from starting, and an `ock_` bearer gets `401 api_key_disabled`.

### Policy (OPA)

The `opa` service evaluates two packages from `infra/opa/` (mounted read-only):

- `opencg.entitlement`: one decision per retrieval candidate. `public` and `internal` need `reader` or `admin`; `confidential:<domain>` needs the role `<domain>` and the domain must be listed in `confidential_domains` in `infra/opa/data/opencg.json`; anything else is denied as `unknown_classification`. The demo stack also loads the demo's domains from `infra/opa/demo/` (see [DEMO.md](./DEMO.md)); no other stack does. Denied candidates are removed before the token budget.
- `opencg.admin`: one decision per API action (`retrieve`, `search.vector`, `audit.read`, `entity.read`, `entity.tombstone`, `graph.read`, `graph.write`, `vocab.write`, `ingestion.read`, `ingestion.run`). `reader` gets `retrieve`, `search.vector` and every `*.read`; `admin` gets everything; unknown actions are denied.

Entitlement applies wherever catalog content leaves the pipeline: `/retrieve`, `/search/vector`, `GET /entities` (denied rows are not listed) and `GET /entities/{id}` (a denied entity is a `404`, like a missing one).

OPA's own REST API is locked down: OPA runs with `--authorization=basic` and `infra/opa/policies/system_authz.rego` allows only `POST /v1/data/opencg/...` decision queries and `GET /health`. Any attempt to change policy or data through the API (`PUT /v1/data/...`, `PUT /v1/policies/...`) gets `401`. The debugging port (`OPENCG__OPA__HOST_PORT`, default 8281) is always bound to `127.0.0.1`, whatever `OPENCG__BIND_ADDRESS` is.

To change the rules, edit `infra/opa/policies/*.rego` or `infra/opa/data/opencg.json`, run `make opa-revision` (the revision is a hash of the policy and data files and is written into every audit decision), then `make opa-test`, and restart `opa`. If OPA is down, slow (`OPENCG__OPA__TIMEOUT_MS`, default 2000) or returns a partial answer, requests are **denied**: `/retrieve` returns `503 policy_unavailable` and still writes an `outcome = "error"` audit row.

To label content, ingest with a classification: `opencg-ingest git <url> --classification confidential:legal` (CLI) or `{"repo_url": …, "classification": "confidential:legal"}` on `POST /run/git` (admin UI "Run now").

### Access audit log

`opencg.access_audit_log` records every **denied** request and every **allowed state-changing** action (`entity.tombstone`, `graph.write`, `vocab.write`, `ingestion.run`) with the principal, roles, auth method, action, resource, decision, reason and policy revision. Graph and tombstone rows are written in the same transaction as the change. Reads and failed authentications are not recorded there (they are in `audit_log` and the metrics). Like the other audit tables it is append-only: `UPDATE`, `DELETE` and `TRUNCATE` raise errors. On an existing volume, create it with `make db-apply SQL=070_access_audit.sql`; the pipeline's and the ingestion service's `/readyz` report `503` until then, naming every missing table or column and the script that adds it (`060_audit_cost.sql` for the cost columns, `070_access_audit.sql` for this table and `audit_log.auth_method`).

### Migrating from the stopgaps

The shared-password admin UI gate and the MCP OAuth stopgap are **removed**. A service refuses to start if `OPENCG__ADMIN_UI__PASSWORD` or `OPENCG__MCP__OAUTH_PASSWORD` is set, so no deployment silently becomes open.

1. Remove both variables from `.env`. Keep `OPENCG__AUTH__MODE=none` on loopback-only stacks if that is all you need (`OPENCG__MCP__HTTP_TOKEN` still works there, in `dev` only).
2. Apply the new tables on an existing volume: `make db-apply SQL=070_access_audit.sql`. The bundled Keycloak's database is created for you when the stack starts Keycloak.
3. Register openCG with your IdP (above), set `OPENCG__AUTH__MODE=oidc` and the issuer, audience, claim and admin UI client variables, and `make up-d`.
4. Reconnect MCP clients: they discover the IdP from the protected-resource metadata. Remove and re-add claude.ai custom connectors.
5. Adjust `infra/opa/data/opencg.json` to your roles and confidential domains, then `make opa-revision && make opa-test`.

Rollback: `OPENCG__AUTH__MODE=none` on a loopback-only stack. The new tables and audit columns are additive.

### Moving Keycloak secrets to .env.keycloak

Read this if `make`, smoke or an openCG service stops with a message naming Keycloak variables "still assigned in .env" or "reached this service". Older checkouts kept the bundled Keycloak's nine secrets in `.env`, and compose loads `.env` into every openCG service, so each container held passwords it never uses. They now live in `.env.keycloak`, which no openCG service receives. The names and values don't change; only the file does.

The nine names are the active lines in `.env.keycloak.example`: `OPENCG__KEYCLOAK__DB_PASSWORD`, `OPENCG__KEYCLOAK__ADMIN_PASSWORD`, `OPENCG__SMOKE__CLIENT_SECRET`, `OPENCG__SMOKE_READER__CLIENT_SECRET`, `OPENCG__SMOKE_LEGAL__CLIENT_SECRET`, `OPENCG__IDP__ALICE_PASSWORD`, `OPENCG__IDP__BOB_PASSWORD`, `OPENCG__IDP__CAROL_PASSWORD` and `OPENCG__DEMO__PASSWORD`. `OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET` stays in `.env`.

1. Check that you have Docker Compose v2.17 or later: `docker compose version`. Older versions silently use only the last `--env-file`, so `make` refuses them.
2. Run `make up-d`. If `.env` still assigns any of the nine names, it stops before starting anything and lists the names, never the values.
3. **Without the bundled Keycloak** (`none` mode, or your own IdP): delete those lines from `.env`. You need no `.env.keycloak`. Skip to step 6.
4. **With the bundled Keycloak:** run `scripts/keycloak-env.sh --move`. It copies `.env` to `.env.bak-keycloak-split` with the same permissions (gitignored), moves the lines word for word into a new `.env.keycloak` that only you can read, and prints the names it moved, never the values. If it stops before it replaces `.env`, whether by an error or Ctrl-C, it removes what it created, so you can run it again. In a Git checkout it first checks that Git ignores `.env.keycloak` and `.env.bak*`; if it doesn't, add both lines to `.gitignore` or to the repository's `.git/info/exclude`, which covers every worktree. In `dev` or `test`, if you never changed the `dev-only-…` values, you can delete the lines instead, and the next `make up-d` copies the example for you; then skip to step 6.
5. Read what `--move` printed after "not in .env, so not moved". In `dev` or `test`, copy those lines from `.env.keycloak.example` into `.env.keycloak`. In `staging` or `production`, Keycloak needs only `OPENCG__KEYCLOAK__DB_PASSWORD` and `OPENCG__KEYCLOAK__ADMIN_PASSWORD`, set to real values: leave the smoke, dev-user and demo lines out, because Keycloak refuses their `dev-only-…` values.

   `--move` also stops, changing nothing, when moving the lines would change a value Compose resolves: for example a moved line that uses a variable assigned later in `.env`, or a line left in `.env` that uses a moved one. Move those lines by hand then. If an editor saves `.env` while `--move` runs, `--move` leaves your saved file as it is; run it again.

   If `.env` is a symlink, as in a worktree that shares another checkout's `.env`, `--move` stops and prints the command to run against the checkout that holds the file. Afterwards, link `.env.keycloak` into each worktree the way you link `.env`. To move the lines by hand instead, create `.env.keycloak` with `touch .env.keycloak && chmod 600 .env.keycloak`, cut the lines into it in your editor, and run `scripts/keycloak-env.sh`, which prints nothing when `.env` holds none of the nine names.
6. Run `make up-d` again. Compose recreates the openCG services without the Keycloak variables. With the bundled Keycloak, it recreates Postgres once if Postgres lacked the database password; the data volume is kept, and Keycloak keeps its realm and users. Success is `make ps` showing every service healthy, and `make smoke` passing.

Rollback: on the previous version of openCG, restore `.env` with `cp -p .env.bak-keycloak-split .env.bak-restore && mv -f .env.bak-restore .env`, which also works when `.env` is read-only (or put the lines back by hand), and delete `.env.keycloak`. Your catalogue data is untouched. With the bundled Keycloak, step 6 may have created the `keycloak` role and database in Postgres if they were missing, and it always sets that role's password to the one in `.env.keycloak`. Rolling back leaves both in place, which is harmless: the previous version uses the same role, database and password.

## Configuration

A single `opencg.yaml` file is the source of truth. Environment variables override file values using the convention `OPENCG__<SECTION>__<KEY>` (double underscore separates nesting levels). Copy `.env.example` to `.env` and edit; the compose stack mounts `.env` into every service.

The bundled Keycloak's secrets go in a second file, `.env.keycloak`, which reaches none of the openCG services (see [Using the bundled Keycloak](#using-the-bundled-keycloak)). You need it only when you run the bundled Keycloak. Passing both files needs Docker Compose v2.17 or later: older versions silently use only the last `--env-file`, so `make` stops with a message instead.

| Key | Default | Notes |
|---|---|---|
| `OPENCG__TENANT` | `default` | Single-tenant deploy slug. |
| `OPENCG__IDENTITY__PRINCIPAL` | `local-dev` | Stubbed identity. Replace before any non-dev deploy. |
| `OPENCG__IDENTITY__ROLES` | `admin,reader` | Comma-separated list. |
| `OPENCG__POSTGRES__USER` / `__PASSWORD` / `__DB` | `opencg` / `opencg` / `opencg` | Compose creates the database with these and derives `OPENCG__POSTGRES__URL` from them. **Change the password** for anything beyond local use. It only takes effect when the volume is first created, so change it before the first `make up-d`, or run `make down-v`. |
| `OPENCG__POSTGRES__URL` | derived | Set only to use an external database. |
| `OPENCG__QDRANT__URL` | `http://qdrant:6333` | Vector store. |
| `OPENCG__VALKEY__URL` | `redis://valkey:6379/0` | Cache (unused by v0). |
| `OPENCG__OLLAMA__BASE_URL` | `http://ollama:11434` | Compose-internal Ollama by default. |
| `OPENCG__OLLAMA__EMBEDDING_MODEL` | `nomic-embed-text` | See "Swapping the embedding model" below. |
| `OPENCG__PROVIDERS__CHAT__BASE_URL` | `https://ollama.com` | Chat endpoint used by text graph extraction. |
| `OPENCG__PROVIDERS__CHAT__MODEL` | `gemma4:31b` | Independently configurable extraction model. |
| `OPENCG__PROVIDERS__CHAT__API_KEY` | empty | Secret bearer token for the chat endpoint. |
| `OPENCG__RETRIEVAL__DEFAULT_TOP_K` | `20` | Per-leg retrieval limit. |
| `OPENCG__RETRIEVAL__DEFAULT_TOKEN_BUDGET` | `4000` | Assemble-stage hard cap. |
| `OPENCG__RETRIEVAL__ENTITLE_OVERFETCH` | `3` | Hybrid retrieval fetches `top_k` times this many candidates (at most 200), so access control can replace the ones it removes. |
| `OPENCG__RETRIEVAL__BASICS__<SWITCH>` | `true` | One switch per retrieval improvement, for benchmark comparisons: `LEXICAL_CHUNKS_ONLY`, `ENGLISH_FTS`, `QUERY_PREFIX`, `DOCUMENT_PROFILE` (read at ingest time) and `ENTITLE_BACKFILL`. Leave them on. |
| `OPENCG__EMBEDDINGS__PROFILE__NAME` (and `__QUERY_PREFIX`, `__DOCUMENT_PREFIX`, `__DOCUMENT_TEMPLATE`) | `nomic-v1` | How text is wrapped before embedding. See "Changing the embedding profile". |

## Extraction model

Two paths share the same chunk → embed → upsert orchestration but differ on what becomes a chunk:

- **Code files** (`.py`, `.ts`, `.go`, `.rs`, `.kt`, ... — anything in graphifyy's tree-sitter dispatch except markdown/yaml/json/html) are processed by `chunk_code_by_symbols`. Each AST symbol (class / function / method) becomes one chunk. The same graphifyy call produces the **deterministic code graph** that lands in `opencg.concept` / `opencg.relationship_edge` as `confirmed` state. Powered by [graphifyy](https://github.com/safishamsi/graphify).
- **Text files** (`.md`, `.yaml`, `.toml`, `.json`, ...) flow through `chunk_text` (paragraph splitter). A best-effort chat-model pass extracts candidate concepts and named relationships after the catalog and vector writes succeed.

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

Re-ingest is idempotent (entities are upserted by stable ID derived from `(tenant, source_uri)`). Run history (from options 2 and 3) is in-memory inside the ingestion container — restarting clears it. A follow-up change adds durable history.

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

Chunks already processed by the current extractor version are skipped. Failures are counted and the command continues with later chunks.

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

**Classification maps.** A connector that reports a label per document (such as a space or a sensitivity label) can map labels to classifications with `classification_map`. A document whose label isn't in the map is skipped and counted in `opencg_ingestion_skipped_total{reason="unmapped_classification"}`, never ingested under a weaker label; a copy ingested before the map existed is tombstoned. The git connector reports no labels, so a git source uses its `classification`.

**Deletions.** When a connector reports that an item was deleted at the source, ingestion tombstones its document and chunks, writing one `access_audit_log` row per entity with `reason = source_deleted`. The git connector doesn't report deletions yet.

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
went up. These checks need no Prometheus, Tempo or Grafana.

The dev stack includes an OpenTelemetry Collector at
`http://otel-collector:4318`. Set `OTEL_EXPORTER_OTLP_ENDPOINT=none` for an
explicit offline run; smoke reports that trace verification was skipped. The
`/metrics` checks still run in that mode.

`make smoke-obs` is the optional observability smoke: it applies the
observability overlay as well, runs the same smoke, then checks Prometheus,
Tempo and Grafana (see [Observability](#observability)).

### Test overlays (smoke and e2e)

The default stack (`make up-d`) runs only what a real deployment needs. Test wiring lives in two compose overlays that the test commands apply for you:

- `infra/compose/docker-compose.smoke.yml` (`make smoke`, `make smoke-cloud`, `make e2e`) adds the deterministic `smoke-chat` stub, mounts the committed fixture into ingestion, and allows local repository paths under `/tmp`.
- `infra/compose/docker-compose.e2e.yml` (`make e2e` only) points ingestion's extraction at `smoke-chat`, so a "Run now" from the UI never calls a provider. `OPENCG_TEST_AUTH_MODE` picks the auth mode for `make smoke`, `make smoke-obs` and `make e2e`: `oidc` (the default) adds `infra/compose/docker-compose.oidc.yml` and the `idp` profile, so every service runs in `oidc` mode against the bundled Keycloak and the auth stages run; `none` is the faster path and prints each auth stage it skips.

A third overlay, `infra/compose/docker-compose.observability.yml`, is not a test overlay: it is the optional Prometheus, Tempo and Grafana stack, applied by `make up-obs` and `make smoke-obs` only (see [Observability](#observability)).

After the e2e suite, its teardown removes `admin-ui-gated` and `smoke-chat` and recreates ingestion with your `.env` settings. Set `E2E_KEEP_OVERLAY=1` to skip that between runs. After `make smoke`, ingestion keeps the smoke overlay (the fixture mount and `/tmp` local roots) until it is next recreated, for example by `make up-d`.

## Vector search

`POST /search/vector` runs the same embeddings + Qdrant path the retrieve pipeline uses but writes no audit row — it is admin/operator exploration. Hit it from the admin UI at `/vectors` or directly:

```bash
curl -X POST http://localhost:8000/search/vector \
  -H 'content-type: application/json' \
  -d '{"query":"prompt caching","top_k":20}'
```

Results are fused across every source collection by Reciprocal Rank Fusion. `top_k` is server-capped at 100.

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

Tombstoning sets `tombstoned_at` on the catalog row, and from then on the entity is excluded from both retrieval legs (`/retrieve`, and so MCP) and from `/search/vector`. Qdrant points are not deleted: every vector hit is checked against the catalogue at query time, and the number dropped is recorded as the `tombstoned_filtered` span attribute. Re-ingesting the source clears the tombstone.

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
# (also update .env's OPENCG__OLLAMA__EMBEDDING_MODEL)
make up-d
# First start re-pulls the new model.
make ingest-git REPO=<your repo>
```

In-place swap (preserves catalog rows but rebuilds vector points) is not yet supported; a `model-providers` follow-up change adds a re-embed CLI.

## Observability

> **The observability backends are optional.** Prometheus, Tempo and Grafana are **not** part of the default stack. `make up-d`, `make smoke`, `make e2e` and the CI `stack` job never start them. Turn them on with `make up-obs`; turn them off with `make down`. They add about 700 MB of RAM.

### What works without the overlay

Every service is instrumented whether or not the backends run:

- **Traces.** The MCP server, the pipeline and the ingestion service export OpenTelemetry spans over OTLP/HTTP to the bundled collector, which prints them to its log (`docker compose -f infra/compose/docker-compose.yml logs otel-collector`). An MCP tool call and the pipeline work it triggers share one trace (`mcp.<tool>` → `pipeline.retrieve` → `pipeline.identity` / `pipeline.hybrid_retrieval` / `pipeline.assemble` → `model.embed` / `model.chat`), and every span carries `correlation_id`.
- **Metrics.** The pipeline (`:8000/metrics`), the ingestion service (`:8100/metrics`) and the MCP server (`:8181/metrics`) serve Prometheus text without authentication. `/metrics` on the MCP server works even when `OPENCG__MCP__HTTP_TOKEN` gates `/mcp`.
- **Usage and cost.** Every `/retrieve` and `/search/vector` response carries a `usage` envelope with per-stage tokens, `by_provider`, `estimated_cost_usd` and `cost_complete`. The retrieval audit row stores the same cost, and the admin UI shows it beside every token count.

Without the overlay nothing stores the spans or charts the metrics over time.

### What the overlay adds

`infra/compose/docker-compose.observability.yml` adds three services and changes one:

| Service | Image | What it does |
|---|---|---|
| Prometheus | `prom/prometheus:v3.15.1` | Scrapes the pipeline, ingestion, MCP server, collector and Tempo every 15 s ([`infra/prometheus/prometheus.yml`](../infra/prometheus/prometheus.yml)). |
| Tempo | `grafana/tempo:3.1.1` | Stores traces (monolithic mode, local disk; [`infra/tempo/tempo.yaml`](../infra/tempo/tempo.yaml)). Its OTLP receiver is compose-internal; only the query API is published. |
| Grafana | `grafana/grafana:13.2.5` | Six provisioned dashboards in an "openCG" folder ([`infra/grafana/`](../infra/grafana/)). |
| OTel Collector (changed) | unchanged image | Also loads [`infra/otel/otel-collector.tempo.yaml`](../infra/otel/otel-collector.tempo.yaml): exports traces to Tempo as well as to its log, and serves its own metrics on `:8888` (internal only). |

### Turning it on and off

```bash
make up-obs        # dev stack + overlay, detached; waits for health
open http://localhost:3030   # Grafana (admin / admin unless you set a password)
make smoke-obs     # optional: smoke + Prometheus/Tempo/Grafana checks
make down          # stops everything, overlay containers included (keeps volumes)
make down-v        # also DELETES the prometheus-data, tempo-data and grafana-data volumes
```

`make down` always passes the overlay file and `--remove-orphans`, so it removes the overlay's containers whether or not you started them. Running plain `make up-d` while the overlay is up switches the collector back to its default config (log only) and leaves Prometheus, Tempo and Grafana running as orphans; run `make down` or `make up-obs` to get back to a consistent state.

| Port | Variable | Default | Notes |
|---|---|---|---|
| Grafana | `OPENCG__GRAFANA__HOST_PORT` | 3030 | Not 3000 (admin UI) or 3001 (the e2e overlay's gated admin UI). |
| Prometheus | `OPENCG__PROMETHEUS__HOST_PORT` | 9090 | Web UI and HTTP API, no login. |
| Tempo | `OPENCG__TEMPO__HOST_PORT` | 3200 | Query API, no login. |

Unlike every other port, these do **not** follow `OPENCG__BIND_ADDRESS`. Prometheus and Tempo have no authentication, and Tempo's traces carry principal and tenant names, so they always bind to `127.0.0.1`. From another machine, use an SSH tunnel (`ssh -L 9090:127.0.0.1:9090 host`). Grafana binds to `127.0.0.1` unless you set `OPENCG__GRAFANA__BIND_ADDRESS`; `make up-obs` then refuses to start while `OPENCG__GRAFANA__ADMIN_PASSWORD` is unset or `admin`. This matters most in `oidc` mode, which is the mode for a non-loopback `OPENCG__BIND_ADDRESS`.

### Grafana login

Anonymous access is off, even on loopback. Sign in as `admin` with the password from `OPENCG__GRAFANA__ADMIN_PASSWORD` (default `admin`). Set a real password in `.env` before setting `OPENCG__GRAFANA__BIND_ADDRESS` beyond loopback (`make up-obs` checks). Grafana stores the password in its volume on first start, so changing it later needs `make down-v` (or a password reset with `grafana cli admin reset-admin-password` inside the container).

### Dashboards

The dashboards are code: JSON in [`infra/grafana/dashboards/`](../infra/grafana/dashboards/), provisioned read-only into the "openCG" folder against the fixed datasource UIDs `opencg-prometheus` and `opencg-tempo`. Edits in the Grafana UI are not saved; to change a dashboard, edit it in Grafana, export the JSON, normalise it (sorted keys, `"id": null`, no `version`) and commit it. `make check-dashboards` (part of `make ci-static`) checks every file: valid JSON, a stable `uid`, only the two datasource UIDs, and only `opencg_*` metrics that `opencg_shared.metrics` defines.

| Dashboard | Shows |
|---|---|
| openCG / Requests | Request volume, outcomes (`ok`, `error`, `rejected`), MCP latency, links to recent traces in Tempo |
| openCG / Pipeline stages | p50/p95/p99 and throughput for every stage (`identity`, `hybrid_retrieval`, `assemble`, `vector_search`, `mcp`, …) |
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

### Metric catalogue

| Metric | Labels | Served by |
|---|---|---|
| `opencg_requests_total` | `tool`, `outcome` (`ok`, `error`, `rejected`) | pipeline, MCP server |
| `opencg_stage_latency_seconds` (histogram) | `stage` | pipeline, ingestion, MCP server (`stage="mcp"`) |
| `opencg_tokens_total` | `stage`, `model`, `provider`, `tenant`, `direction` | pipeline, ingestion |
| `opencg_cost_usd_total` | `provider`, `model`, `tenant` | pipeline, ingestion |
| `opencg_cost_unpriced_tokens_total` | `provider`, `model` | pipeline, ingestion |
| `opencg_provider_errors_total` | `provider`, `error_code` | pipeline, ingestion |
| `opencg_audit_writes_total` | `log` (`retrieval`, `graph`), `outcome` | pipeline |
| `opencg_ingestion_runs_total` | `connector`, `status` | ingestion |
| `opencg_ingestion_documents_total`, `opencg_ingestion_chunks_total` | `connector` | ingestion |
| `opencg_ingestion_run_duration_seconds` (histogram) | `connector` | ingestion |
| `opencg_ingestion_retries_total` | `connector` | ingestion |
| `opencg_ingestion_skipped_total` | `connector`, `reason` (`unsupported`, `fetch_error`, `unmapped_classification`, `outside_prefix`) | ingestion |
| `opencg_ingestion_tombstoned_total` | `connector` | ingestion |
| `opencg_extractor_edges_total`, `opencg_extractor_errors_total` | `relation`, `state` / `reason` | ingestion |
| `opencg_retrieval_profile_mismatch_total` | `tenant` | pipeline |

Labels never carry query text, principals, entity IDs or correlation IDs. The `provider` label comes from the `provider` field of the `providers.<role>` block that served the call: `ollama` for the compose-local embeddings, `ollama-cloud` for Ollama Cloud chat. An older config that says `provider: ollama` with an `ollama.com` base URL is relabelled `ollama-cloud` at start-up, with one log line.

**Ingestion multiprocess metrics.** The ingestion server and the CLI runs started with `docker compose exec` (`make ingest-git`, the smoke) share one container. `PROMETHEUS_MULTIPROC_DIR=/run/opencg-metrics` (a tmpfs) makes every process write its counters there, and the server's `/metrics` sums them, so CLI runs are counted after the process exits. The directory is emptied at every container start (a fresh tmpfs, and the compose `command` clears it before starting the server), so counters reset when the container restarts; Prometheus `rate()` and `increase()` handle that. A multiprocess registry only lists families some process has written to, so a family appears after its first event.

### Pricing

Cost is an estimate from the `observability.pricing` table in `opencg.yaml`: USD per 1,000 tokens, one row per `(provider, model)`, each with a required `source` and `as_of`. A missing `source` or `as_of` stops the service from starting.

- Local Ollama (`ollama` / `nomic-embed-text`) is priced at zero.
- Ollama Cloud rows use the per-token rates published at <https://ollama.com/pricing>. The default chat model `gemma4:31b` is priced at the published `gemma4` rate ($0.14 input / $0.40 output per million tokens on 2026-11-12). A model missing from the list shows as **unpriced**, never as $0.
- A pair with no row is never counted as free: its tokens go to `opencg_cost_unpriced_tokens_total`, its `cost_usd` is `null`, `cost_complete` is `false`, the admin UI shows "unpriced", and each process logs one warning per pair.

To refresh a rate: check the provider's price page, update `input_usd_per_1k` / `output_usd_per_1k` (the page lists USD per million tokens; divide by 1,000), set `source` and `as_of` to today, then rebuild and recreate the pipeline and ingestion as in steps 2 and 3 of [Changing the embedding profile](#changing-the-embedding-profile) (with the overlay, run `make up-obs` instead of `make up-d`). Prices apply from the restart on; counters and audit rows already written keep the old figures.

**Existing databases.** Cost columns on the audit log come from `infra/postgres/init/060_audit_cost.sql`, which Postgres runs only on an empty volume. On an existing volume apply it once (it is idempotent):

```bash
make db-apply SQL=060_audit_cost.sql
```

### Retention, disk and RAM

| Backend | Retention | Volume |
|---|---|---|
| Prometheus | `OPENCG__PROMETHEUS__RETENTION` (default `7d`), capped at 2 GB | `prometheus-data` |
| Tempo | 48 h of trace blocks | `tempo-data` |
| Grafana | users and preferences only (dashboards come from files) | `grafana-data` |

The three backends add about 700 MB of resident memory, measured on 2026-11-12 after `make smoke-obs`: Tempo about 340 MB, Grafana about 260 MB and Prometheus about 70 MB. Tempo grows with trace volume and retention. On Docker Desktop, make sure the VM has headroom before `make up-obs`. `make down-v` deletes all three volumes.

### Observability troubleshooting

- **A Prometheus target is down** (Prometheus → Status → Targets, or `curl -s localhost:9090/api/v1/targets`): `pipeline`, `ingestion`, `mcp-server` are scraped on their container ports, `otel-collector` on `:8888`. A down `otel-collector` target usually means the collector was started without the overlay config; run `make up-obs` again. A down app target usually means the service is still starting or restarting (`make ps`).
- **No traces in Tempo**: check that the collector loaded both configs (`docker compose ... logs otel-collector` should show the `otlp/tempo` exporter), that `OTEL_EXPORTER_OTLP_ENDPOINT` is not `none`, and that Tempo is ready (`curl localhost:3200/ready`). Export errors to `tempo:4317` in the collector log mean Tempo is not running. Search results appear a few seconds after a trace ends.
- **Grafana shows "No data"**: the time range may predate the first scrape, or a family has not been written yet (for example `opencg_provider_errors_total` stays empty until a provider call fails).
- **Grafana port clash**: move it with `OPENCG__GRAFANA__HOST_PORT` in `.env`.

## Audit log

Every retrieval writes a row to `opencg.audit_log` (range-partitioned on `created_at`; only the default partition exists until weekly partitions are pre-created; append-only enforced by trigger). The pipeline exposes two read endpoints:

```bash
# Both are scoped to the caller's tenant: another tenant's row is a 404.
curl http://localhost:8000/audit/recent?limit=50
curl http://localhost:8000/audit/42
```

The admin UI's `/queries` page consumes these.

## Known issues

- **Audit partitioning is planned, not active.** Every audit row lands in the default partition until weekly partitions are pre-created.
- **No schema migrations.** Changing an init script needs a fresh volume (`make down-v`) or `make db-apply SQL=<file>`.
- **Run history is in memory.** The ingestion run list clears when the service restarts. Each configured source's position and last-run state are kept in Postgres.
- **One scheduler per deployment.** Each ingestion service runs its own scheduler. If you run more than one ingestion replica, set `OPENCG__INGESTION__SCHEDULER__ENABLED=false` on all but one.
- **Moderate and low dependency advisories** remain, each needing a major-version upgrade. They are listed with their exposure in [`SECURITY.md`](../SECURITY.md#dependency-advisories).
- **`none` auth mode is the default.** It is meant for a single-user, loopback-only stack. Use `oidc` for anything shared; see [`SECURITY.md`](../SECURITY.md#deployment-model-and-known-stopgaps).

## Troubleshooting

### Fresh clone

- **`make up-d` fails with `env file …/.env not found`**: run `cp .env.example .env` first.
- **`Bind for 127.0.0.1:<port> failed: port is already allocated`**: another process or stack owns that port. Move openCG's side with the matching `OPENCG__*__HOST_PORT` in `.env` (see "Network exposure and host ports"), then `make up-d`. `docker ps --format '{{.Names}}\t{{.Ports}}'` shows who holds it.
- **The MCP server or admin UI never becomes healthy**: both wait for the pipeline, which waits for Postgres, Qdrant, Valkey and Ollama. `make ps` shows which dependency is still starting.
- **`make test` can't find `pytest`, or `make lint` can't find `ruff`**: run `make bootstrap`, which installs the root `dev` dependency group (pytest, pytest-asyncio, respx, ruff) from `uv.lock`.
- **`make e2e` says Chromium is missing**: `make bootstrap` installs it, or run `pnpm --filter @opencg/admin-ui exec playwright install chromium`. On Linux add `--with-deps` for the system libraries.
- **Images rebuild slowly or the build context is huge**: the repo-root `.dockerignore` keeps `node_modules`, `.venv` and build output out of the context. If you vendor something large, add it there.

### Keycloak env file

- **`keycloak-env: … still assigned in .env`**: `.env` holds Keycloak secrets that now belong in `.env.keycloak`. Delete them, or move them if you use the bundled Keycloak; see [Moving Keycloak secrets to .env.keycloak](#moving-keycloak-secrets-to-envkeycloak).
- **A service stops with `… reached this service, which never uses them`**: the same lines reached a service through a compose command or orchestration that skipped `make`. Fix `.env` as above, then recreate the services.
- **`keycloak-env: .env.keycloak not found, and the bundled Keycloak needs it`**: outside `dev` and `test` the stack never copies the example. Copy `.env.keycloak.example` to `.env.keycloak` and set real values.
- **`keycloak-env: OPENCG__KEYCLOAK__DB_PASSWORD is empty`**: set it in `.env.keycloak`. A shell variable with that name wins over the file even when it is empty, so also check `env | grep -c OPENCG__KEYCLOAK__DB_PASSWORD` prints `0`, and `unset` it if not.
- **`keycloak-env: Docker Compose … is too old`**: upgrade to Docker Compose v2.17 or later.
- **`keycloak-env: line … of .env.keycloak … so Compose can't read the file`** (or `.env`): fix the named line, often a quote that is never closed. The check runs before Compose, whose own error message could show the value.
- **`keycloak-env: OPENCG__KEYCLOAK__DB_PASSWORD … still has a public dev-only- value`**: outside `dev` and `test`, set a real password in `.env.keycloak`, or unset a shell variable with that name. Postgres is left untouched until you do.
- **`keycloak-env: Postgres did not accept TCP connections within …`**: Postgres is still starting, often the first start of a new volume. Check `make logs`, then run the command again, or set `KEYCLOAK_ENV_PG_WAIT` to a longer wait in seconds.
- **Keycloak stops with `… must be set (see .env.keycloak.example)`**: compose ran without `--env-file .env.keycloak`. Use `make`, or the two-file command in [Using the bundled Keycloak](#using-the-bundled-keycloak).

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
- **Observability overlay problems** — see [Observability troubleshooting](#observability-troubleshooting).
- **Embedding errors after a model swap** — Qdrant collections retain the old vector dimension. Run `make down-v` and re-ingest.
- **`Authorization: Bearer …` showing up in local Ollama logs** — fine. Local Ollama ignores the header. If you don't want it, leave `OPENCG__OLLAMA__API_KEY` unset.
