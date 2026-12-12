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

`POST /retrieve` takes `{correlation_id, identity, tool, query, top_k?, token_budget?, filters?}`. In `oidc` mode the identity comes from the token, not the body. `top_k` is an integer from 1 to 200 (default 20); any other value returns `422`. `filters` narrows the search with `source` and `classification`, each a string or a list of strings; any other key returns `422` with `code: invalid_arguments`. Access control still applies to every result.

The response also has `coverage`: `null` unless coverage is turned on, and otherwise an object saying which words of the query appear in the returned fragments and how strongly they match. [`MCP.md`](./MCP.md#coverage-when-the-catalogue-may-not-answer) describes its fields.

It also has `routing`: `null` unless a structured-data server is configured and the question looks like one for it, and otherwise an object naming the server, or carrying its answer. [`MCP.md`](./MCP.md#routing-when-a-database-may-answer) describes its fields.

### Answer sandbox

The answer sandbox lets a signed-in user ask a question and watch how an answer is built from openCG's context. The pipeline runs a short loop on the configured chat model: the model calls the same tools an MCP client can use, the pipeline runs them as the caller, and the model answers citing fragments as `[F1]`, `[F2]`. Each retrieval writes its normal audit row with tool `sandbox`. The pipeline stores no transcript.

| Method and path | Purpose |
|---|---|
| `POST /sandbox/chat` | Ask one question; answers with a `text/event-stream` trace of every step (action `sandbox.chat`) |

The body is `{question, history?}`, where `history` is a list of up to six earlier `{question, answer}` pairs. Each event has an `event:` line with its name and a `data:` line of JSON. The first event is `start`; the last is `answer` or `error`.

| Event | Data |
|---|---|
| `start` | The question's `correlation_id`, model, provider, prompt version, whether reasoning text was requested, the tools offered and the limits |
| `context` | Sent before every model call: each block the model receives, in order, with its `role`, `kind` (`system`, `history`, `question`, `assistant`, `tool_result`), `tokens` and `text` |
| `model_turn` | The model's text, its own reasoning text when the provider returns one, the tool calls it asked for, tokens, latency and cost |
| `tool_call` | `call_id`, the tool and its arguments (or `raw_arguments` when they were not valid JSON) |
| `tool_result` | `outcome` (`ok` or `error`), `error_code`, the result exactly as the model saw it, and for a retrieval its labelled fragments, `audit_id`, `correlation_id` and usage |
| `usage` | Tokens and estimated cost by stage, including `sandbox_answer` and retrieval's embedding stage |
| `answer` | The answer text, `citations` (label to entity), `unknown_citations`, `unused` labels and `abstained` |
| `error` | A `code` (`provider_timeout`, `provider_error`, `rate_limited` or `internal_error`) and a message safe to show |

A tool error, such as invalid arguments, an unknown concept, a denied action or a policy outage, goes back to the model as the tool's result and the loop continues. Before streaming starts, the route can refuse with a JSON body `{"detail": {"code", "message"}}`:

| Status | Code | When |
|---|---|---|
| `403` | `forbidden` | The caller's roles don't grant `sandbox.chat` |
| `409` | `sandbox_busy` | The caller already has a question in flight |
| `422` | `sandbox_question_too_long` · `sandbox_history_too_long` | The question or history is over the configured limit |
| `429` | `sandbox_rate_limited` | The caller's hourly limit is used up; `Retry-After` gives the seconds to wait |
| `503` | `sandbox_unavailable` | The sandbox is off, no chat provider is configured, or Valkey is unreachable |

### Catalogue and ingestion

| Method and path | Purpose |
|---|---|
| `GET /entities?source=&classification=&freshness_state=&limit=&offset=` | Paginated entity list, newest first; lists and counts only the entities you may see |
| `GET /entities/sources` | Your visible entity counts per source, largest first: `{items: [{source, count}], total}` |
| `GET /entities/{id}` | One entity with body, metadata, lineage (parent and chunks) and recent audit appearances; a denied entity is a `404` |
| `DELETE /entities/{id}` | Tombstone (soft delete; idempotent) |
| `POST /search/vector` | Admin vector search `{query, top_k ≤ 100, filters?}`; no audit row; tombstoned entities excluded |
| `GET /ingestion/connectors` · `POST /ingestion/git/run` · `GET /ingestion/runs/recent` | Proxies to the ingestion service |

The entity list, the source counts and vector search show only what you may see, and say nothing about the rest:

- Each `GET /entities` page is full while visible entities remain, and `total` counts visible entities only. A `classification` filter you may not see returns no items and `total: 0`, just like a classification no entity has.
- `GET /entities/sources` counts the same entities as an unfiltered `GET /entities`, tombstoned ones included, so its `total` equals the list's `total`.
- `POST /search/vector` returns `top_k` hits whenever that many visible, live entities match, after scanning at most 1,000 points.
- If the access policy can't be reached, these routes return `503` with the body `{"code": "policy_unavailable", "message": "access policy unavailable"}`.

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
| `GET /runs/recent` | In-memory run history (cleared on restart), with `parents`, `chunks` and `tombstoned` counts |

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

Browser code never calls the pipeline directly. It goes through same-origin Next route handlers: `/api/proxy/search/vector`, `/api/proxy/entities/{id}`, `/api/proxy/ingestion/git/run`, `/api/proxy/graph/**` and `/api/proxy/sandbox/chat`, which streams the answer sandbox's events through without buffering.

The admin UI also serves `/api/healthz` (liveness that doesn't depend on the pipeline) and, in `oidc` mode, `/api/auth/signin`, `/api/auth/callback` and `/api/auth/signout`.
