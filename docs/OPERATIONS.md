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

Ollama defaults to 11435 so it doesn't shadow a native Ollama app on 11434. The `curl` examples below use the default ports; substitute yours if you moved them. `make smoke` and `make e2e` read the same variables from `.env`.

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
- **Secrets:** every password and client secret comes from `.env`. The `dev-only-…` values in `.env.example` are public; change all of them before Keycloak is reachable from any network. Outside `OPENCG__ENVIRONMENT=dev` or `test` (and an unset value means `production`), Keycloak and every openCG service **refuse to start** while any `OPENCG__*` or `KC_*` variable still starts with `dev-only-`; the message names the variables. Keycloak reads them at the first realm import, so changing them later needs `make down-v` or the Keycloak console.
- **Why two URLs:** browsers reach Keycloak at the public issuer (`localhost:8380`), containers at `keycloak:8080`. Tokens always carry the public issuer; `INTERNAL_URL` is only where services fetch discovery and keys.
- **Existing Postgres volume:** the `keycloak` database is created with a new volume. On an existing one, run `make db-apply SQL=015_keycloak_db.sh` once.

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
- `opencg.admin`: one decision per API action (`retrieve`, `search.vector`, `audit.read`, `entity.read`, `entity.tombstone`, `graph.read`, `graph.write`, `graph.import`, `vocab.write`, `ingestion.read`, `ingestion.run`). `reader` gets `retrieve`, `search.vector` and every `*.read`; `admin` gets everything; unknown actions are denied.

Entitlement applies wherever catalog content leaves the pipeline: `/retrieve`, `/search/vector`, `GET /entities` (denied rows are not listed), `GET /entities/{id}` (a denied entity is a `404`, like a missing one) and every graph route. Graph concepts and edges are judged by the documents behind them, so a reader sees only what readable documents say; see [Who sees which graph items](./ARCHITECTURE.md#who-sees-which-graph-items). There is no bypass for `admin`: an admin without the `legal` role doesn't see a concept that only `confidential:legal` documents mention.

OPA's own REST API is locked down: OPA runs with `--authorization=basic` and `infra/opa/policies/system_authz.rego` allows only `POST /v1/data/opencg/...` decision queries and `GET /health`. Any attempt to change policy or data through the API (`PUT /v1/data/...`, `PUT /v1/policies/...`) gets `401`. The debugging port (`OPENCG__OPA__HOST_PORT`, default 8281) is always bound to `127.0.0.1`, whatever `OPENCG__BIND_ADDRESS` is.

To change the rules, edit `infra/opa/policies/*.rego` or `infra/opa/data/opencg.json`, run `make opa-revision` (the revision is a hash of the policy and data files and is written into every audit decision), then `make opa-test`, and restart `opa`. If OPA is down, slow (`OPENCG__OPA__TIMEOUT_MS`, default 2000) or returns a partial answer, requests are **denied**: `/retrieve` returns `503 policy_unavailable` and still writes an `outcome = "error"` audit row, and the entity and graph routes return `503` with the same generic body, never the policy client's error text. The admin UI's graph pages then say the access policy is unavailable instead of showing an empty graph.

To label content, ingest with a classification: `opencg-ingest git <url> --classification confidential:legal` (CLI) or `{"repo_url": …, "classification": "confidential:legal"}` on `POST /run/git` (admin UI "Run now").

### Access audit log

`opencg.access_audit_log` records every **denied** request and every **allowed state-changing** action (`entity.tombstone`, `graph.write`, `vocab.write`, `ingestion.run`) with the principal, roles, auth method, action, resource, decision, reason and policy revision. Graph and tombstone rows are written in the same transaction as the change. Reads and failed authentications are not recorded there (they are in `audit_log` and the metrics). Like the other audit tables it is append-only: `UPDATE`, `DELETE` and `TRUNCATE` raise errors. On an existing volume, create it with `make db-apply SQL=070_access_audit.sql`; the pipeline's and the ingestion service's `/readyz` report `503` until then, naming every missing table or column and the script that adds it (`060_audit_cost.sql` for the cost columns, `070_access_audit.sql` for this table and `audit_log.auth_method`).

### Migrating from the stopgaps

The shared-password admin UI gate and the MCP OAuth stopgap are **removed**. A service refuses to start if `OPENCG__ADMIN_UI__PASSWORD` or `OPENCG__MCP__OAUTH_PASSWORD` is set, so no deployment silently becomes open.

1. Remove both variables from `.env`. Keep `OPENCG__AUTH__MODE=none` on loopback-only stacks if that is all you need (`OPENCG__MCP__HTTP_TOKEN` still works there, in `dev` only).
2. Apply the new tables on an existing volume: `make db-apply SQL=070_access_audit.sql` (and `SQL=015_keycloak_db.sh` for the bundled Keycloak).
3. Register openCG with your IdP (above), set `OPENCG__AUTH__MODE=oidc` and the issuer, audience, claim and admin UI client variables, and `make up-d`.
4. Reconnect MCP clients: they discover the IdP from the protected-resource metadata. Remove and re-add claude.ai custom connectors.
5. Adjust `infra/opa/data/opencg.json` to your roles and confidential domains, then `make opa-revision && make opa-test`.

Rollback: `OPENCG__AUTH__MODE=none` on a loopback-only stack. The new tables and audit columns are additive.

## Configuration

A single `opencg.yaml` file is the source of truth. Environment variables override file values using the convention `OPENCG__<SECTION>__<KEY>` (double underscore separates nesting levels). Copy `.env.example` to `.env` and edit; the compose stack mounts `.env` into every service.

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
| `OPENCG__GRAPH__LIST_SCAN_LIMIT` | `1000` | Most rows a graph concept or edge list reads before filtering to what the caller may see. `total` and paging cover only those rows. |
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

`POST /graph/kinds/induce` starts the same proposal from the API.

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

## Ingestion

A single connector ships today: `git`. Trigger an ingest from any of:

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

URLs submitted through the admin UI or the HTTP API (options 2 and 3) are checked before cloning. They must be `https://`, `ssh://`, `git://` or `user@host:path`, must not embed a password or start with `-`, and must resolve to a public address. Local paths are refused unless they sit under a directory in `OPENCG__INGESTION__GIT__LOCAL_ROOTS`. `OPENCG__INGESTION__GIT__ALLOWED_HOSTS` lists internal git hosts that may resolve to private addresses. The CLI (options 1 and 4) is operator-driven and not restricted.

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

A chunk is skipped when it was already extracted from its current text and classification by the current extractor version. Add `--force` to re-extract every selected chunk anyway. Failures are counted and the command continues with later chunks.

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
| `opencg_extractor_edges_total`, `opencg_extractor_errors_total` | `relation`, `state` / `reason` | ingestion |
| `opencg_retrieval_profile_mismatch_total` | `tenant` | pipeline |
| `opencg_ossie_imports_total` | `outcome` (`imported`, `unchanged`, `rejected`, `error`) | pipeline |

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
docker compose -f infra/compose/docker-compose.yml --env-file .env exec -T postgres \
  sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
  < infra/postgres/init/060_audit_cost.sql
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
- **Run history is in memory.** The ingestion run list clears when the service restarts.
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
