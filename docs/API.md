# API reference

This page lists every HTTP endpoint openCG serves: the pipeline, the ingestion service, the MCP server and the admin UI's own routes. Use it when you script against openCG or build an integration. To connect an AI tool instead, see [`MCP.md`](./MCP.md).

Host ports below are the defaults; all of them can be moved in `.env`.

## Authentication

In `oidc` mode every pipeline, ingestion and MCP server endpoint needs `Authorization: Bearer <access token>` from the configured issuer, except `/healthz`, `/readyz`, `/metrics` and the OAuth discovery document `/.well-known/oauth-protected-resource`. OPA authorises every route as one action, such as `retrieve`, `graph.write` or `ingestion.run`. The admin UI uses a sign-in session instead of a token, and its `/api/healthz` and `/api/auth/*` routes are open so you can sign in.

In `none` mode requests run as the stub identity, and OPA still applies. Dev-only API keys (`ock_…`) work in either mode when `OPENCG__ENVIRONMENT=dev`. See [`OPERATIONS.md`](./OPERATIONS.md#authentication-and-access-control).

## Pipeline (`http://localhost:8000`)

### Retrieval, health and audit

| Method and path | Purpose |
|---|---|
| `GET /healthz` · `GET /readyz` | Liveness; readiness of Postgres and Qdrant, plus the active embedding model and vector size |
| `GET /metrics` | Prometheus metrics, including `opencg_tokens_total{stage,model,provider,tenant,direction}` |
| `POST /retrieve` | Run the retrieval pipeline (body below); returns fragments, a per-stage `usage` envelope and the context hash; writes one audit row |
| `GET /audit/recent?limit=` · `GET /audit/{id}` | Recent retrieval audit rows; one full audit record |
| `GET /audit/search?correlation_id=&principal=&tool=&entity_id=&since=&until=&limit=&before=` | Search retrieval audit rows, newest first, a page at a time (admin only by default; below) |
| `POST /audit/{id}/legal-hold` | Place a legal hold on one retrieval audit row (admin only by default); a hold can't be cleared |

`POST /retrieve` takes `{correlation_id, identity, tool, query, top_k?, token_budget?, filters?}`. In `oidc` mode the identity comes from the token, not the body. `top_k` is an integer from 1 to 200 (default 20); any other value returns `422`. `filters` narrows the search with `source` and `classification`, each a string or a list of strings; any other key returns `422` with `code: invalid_arguments`. Access control still applies to every result.

`GET /audit/search` finds retrieval audit rows in your tenant. Every filter is optional, and filters combine:

- `correlation_id`, `principal` and `tool` match exactly;
- `entity_id` (a UUID) matches retrievals that considered that entity, whether it was returned, denied or dropped;
- `since` (inclusive) and `until` (exclusive) are ISO 8601 times with an offset, such as `2026-12-01T00:00:00Z`;
- `limit` is 1 to 200 (default 50), and `before` takes the previous page's `next_cursor`.

The response is `{items, next_cursor}`, where `next_cursor` is `null` on the last page. Each item has the fields of `GET /audit/recent` plus `legal_hold`. A bad value, such as a time without an offset, a Unix timestamp or `since` not before `until`, returns `422`.

`POST /audit/{id}/legal-hold` takes no body and returns `{id, legal_hold: true, changed}`, where `changed` is `false` if the row was already held. A row that isn't in your tenant returns `404`, and an `{id}` that isn't a whole number from 1 to 2⁶³−1, written without a sign or leading zeros, returns `422`.

Both routes return `403` with `code: forbidden` when the policy denies the action, and `503` with `code: policy_unavailable` when the policy can't be evaluated.

#`POST /audit/{id}/replay` revisits a retrieval in your tenant. Send `{"mode":"reconstruct"}` to verify the historical context from stored text. This is the default if you omit the body. Send `{"mode":"rerun"}` to repeat the retrieval with today's index and policy using the recorded identity.

| Mode | Outcomes |
|---|---|
| `reconstruct` | `verified` if the context hash matches, `diverged` if it differs or stored text is missing, or `unverifiable` if the row lacks replay data |
| `rerun` | `same` if candidate membership, order, decisions and included text match, or `diverged` if any of those changed. Score changes alone keep the outcome `same` |

The response includes `replay_id`, `audit_id`, `mode`, `outcome`, the recorded and recomputed context hashes, `fragments`, and a `diff` for a rerun. The diff covers result membership, order, decisions, text hashes, settings and policy revisions. Older records may show `unknown` for the original request settings. Text, titles and source URIs are returned only for fragments you can read today. Reconstruction also checks access to the recorded source and classification. When that information is missing or access is denied, the fragment carries `text_withheld: true` alongside its ID, hash and decision.

The route requires `audit.replay`, and rerunning also requires `audit.replay_as`. A denied action returns `403`, a missing or foreign row returns `404`, and an invalid ID or mode returns `422`. If policy is unavailable the route returns `503`. If either audit insert fails it returns `500` without replay results. See [Replaying a retrieval](./OPERATIONS.md#replaying-a-retrieval).

## Catalogue and ingestion

| Method and path | Purpose |
|---|---|
| `GET /entities?source=&classification=&freshness_state=&limit=&offset=` | Paginated entity list, newest first; entities the caller may not see are not listed |
| `GET /entities/{id}` | One entity with body, metadata, lineage (parent and chunks) and recent audit appearances; a denied entity is a `404` |
| `DELETE /entities/{id}` | Tombstone (soft delete; idempotent) |
| `POST /search/vector` | Admin vector search `{query, top_k ≤ 100, filters?}`; no audit row; tombstoned entities excluded |
| `GET /ingestion/connectors` · `POST /ingestion/git/run` · `GET /ingestion/runs/recent` | Proxies to the ingestion service |

### Knowledge graph

| Method and path | Purpose |
|---|---|
| `GET /graph/vocab` · `POST /graph/vocab` · `PATCH /graph/vocab/{name}` · `POST /graph/vocab/{name}/deprecate` | Relationship vocabulary |
| `GET /graph/concepts?state=&search=&limit=&offset=` · `GET /graph/concepts/{id}` | Concept list and search; one concept with confirmed and candidate neighbours |
| `POST /graph/concepts/{id}/promote` · `/demote` · `PATCH` · `DELETE /graph/concepts/{id}` · `POST /graph/concepts/merge` | Concept review: confirm, back to candidate, edit, tombstone, merge |
| `GET /graph/edges?state=&type=&limit=&offset=` | Relationship edges by state (tombstoned edges are never listed), ordered by confidence |
| `POST /graph/edges/{id}/promote` · `/demote` · `PATCH` · `DELETE /graph/edges/{id}` | Edge review; `DELETE` tombstones |
| `GET /graph/traverse?concept_id=&depth=&types=&limit=&include_candidates=` | Neighbourhood traversal (depth 1–4, default 2; the map offers 1–3) |

Every graph write accepts an optional `{"reason": "…"}` and records a row in `opencg.graph_audit_log`.

## Ingestion service (`http://localhost:8100`)

| Method and path | Purpose |
|---|---|
| `GET /healthz` · `GET /readyz` | Liveness and readiness |
| `GET /connectors` | Available connectors (`git` supported; Confluence, custom API and web deferred) |
| `POST /run/git` | Start a git ingest `{repo_url, classification?}` in the background |
| `GET /runs/recent` | In-memory run history (cleared on restart) |

`classification` is `public`, `internal` (the default) or `confidential:<domain>`. The URL is checked first; the rules are in [`ARCHITECTURE.md`](./ARCHITECTURE.md#business-rules).

The CLI inside the container (`python -m opencg_ingestion.cli git <url>` or `re-extract`) offers the same ingest plus re-extraction, without the URL restrictions. See [`OPERATIONS.md`](./OPERATIONS.md#ingestion).

## MCP server (`http://localhost:8181`, or stdio)

| Endpoint | Purpose |
|---|---|
| `/mcp` | Streamable HTTP MCP transport (details below) |
| `GET /healthz` · `GET /readyz` | Liveness; readiness of the pipeline |
| `/.well-known/oauth-protected-resource` | OAuth protected-resource metadata (`oidc` mode): the `/mcp` resource and its authorization server (your IdP) |

In `oidc` mode `/mcp` needs an access token from the configured issuer, and a `401` carries `WWW-Authenticate` with the resource-metadata URL. In `none` mode it is open, or needs a dev-only API key when one is configured.

The tools are listed in [`MCP.md`](./MCP.md#tools).

## Admin UI (`http://localhost:3000`)

Browser code never calls the pipeline directly. It goes through same-origin Next route handlers: `/api/proxy/search/vector`, `/api/proxy/entities/{id}`, `/api/proxy/ingestion/git/run` and `/api/proxy/graph/**`.

The admin UI also serves `/api/healthz` (liveness that doesn't depend on the pipeline) and, in `oidc` mode, `/api/auth/signin`, `/api/auth/callback` and `/api/auth/signout`.
