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

### Catalogue and ingestion

| Method and path | Purpose |
|---|---|
| `GET /entities?source=&classification=&freshness_state=&limit=&offset=` | Paginated entity list, newest first; entities the caller may not see are not listed |
| `GET /entities/{id}` | One entity with body, metadata, lineage (parent and chunks) and recent audit appearances; a denied entity is a `404` |
| `DELETE /entities/{id}` | Tombstone (soft delete; idempotent) |
| `POST /search/vector` | Admin vector search `{query, top_k ≤ 100, filters?}`; no audit row; tombstoned entities excluded |
| `GET /ingestion/connectors` · `POST /ingestion/git/run` · `GET /ingestion/runs/recent` | Proxies to the ingestion service |

### Knowledge graph

Every graph route answers for the caller only. Each concept and edge is built from the documents behind it that the caller may read, so two callers can get different names, descriptions or confidence for the same concept, and a concept or edge with nothing readable behind it is not there at all. [`ARCHITECTURE.md`](./ARCHITECTURE.md#who-sees-which-graph-items) explains the rule.

| Method and path | Purpose |
|---|---|
| `GET /graph/vocab` · `POST /graph/vocab` · `PATCH /graph/vocab/{name}` · `POST /graph/vocab/{name}/deprecate` | Relationship vocabulary (the same for every caller) |
| `GET /graph/concepts?state=&search=&kind_id=&unkinded=&limit=&offset=` · `GET /graph/concepts/{id}` | Concept list and search, optionally by kind or only unkinded concepts; one concept with confirmed and candidate neighbours |
| `POST /graph/concepts/{id}/promote` · `/demote` · `PATCH` · `DELETE /graph/concepts/{id}` · `POST /graph/concepts/merge` | Concept review: confirm, back to candidate, edit (including `kind_id`, or `null` to clear it), tombstone, merge |
| `GET /graph/edges?state=&type=&limit=&offset=` | Relationship edges by state (tombstoned edges are never listed), ordered by confidence |
| `POST /graph/edges/{id}/promote` · `/demote` · `PATCH` · `DELETE /graph/edges/{id}` | Edge review; `DELETE` tombstones |
| `GET /graph/traverse?concept_id=&depth=&types=&limit=&include_candidates=` | Neighbourhood traversal (depth 1–4, default 2; the map offers 1–3) |
| `GET /graph/kinds?state=&limit=&offset=` · `GET /graph/kinds/{id}` | Concept kinds (default states `confirmed,candidate`); one kind with its name, definition, confirmed aliases, and for writers its candidate aliases |
| `POST /graph/kinds` · `PATCH` · `POST /graph/kinds/{id}/promote` · `/demote` · `DELETE /graph/kinds/{id}` · `POST /graph/kinds/merge` | Kind review: create `{name, definition?, parent_kind_id?, iri?}`, rename (the old name becomes an alias), confirm, back to candidate, tombstone, merge `{into_id, from_ids}` |
| `POST /graph/kinds/{id}/aliases/{label_id}/promote` · `DELETE /graph/kinds/{id}/aliases/{label_id}` | Alias review: publish or reject a candidate alias; a rejected alias isn't proposed again |
| `POST /graph/kinds/induce` | Start kind induction for `{source}` in the background; returns `202` |
| `GET /graph/concepts/{id}/links` · `POST /graph/concepts/{id}/links` | A concept's links; add one `{link_type, entity_id or target_iri, label?}` (exactly one target, otherwise `422`; a duplicate is `409`) |
| `PATCH /graph/links/{id}` · `POST /graph/links/{id}/promote` · `/demote` · `DELETE /graph/links/{id}` | Link review: retarget or relabel, confirm, back to candidate, tombstone |
| `GET /graph/link-vocab` · `POST /graph/link-vocab` | Link types; adding one needs the vocabulary permission |
| `GET /graph/lineage/{target_kind}/{id}` | Lineage of a `concept`, `kind`, `kind_label`, `edge` or `link`: each activity, its agent, and the documents it used as they stood then; rows from merged-away elements carry `via` |
| `POST /graph/import/ossie` | Import one Apache Ossie semantic model `{document, classification, source_revision?}` as confirmed concepts, edges and links (see below) |

What each caller gets:

- **Fields.** A concept's name, description, aliases and code symbol come from the caller's readable documents, plus any value a reviewer set by hand. An edge lists only the caller's readable evidence in `evidence_entity_ids`, and its `confidence` is the highest among those.
- **Hidden items.** A concept or edge you can't see answers exactly as a missing one: `404` on `GET /graph/concepts/{id}` and on traversal from it. A traversal never passes through a hidden concept.
- **Kinds, links and lineage.** A kind you can't see is a `404`, and a concept whose kind assignment you can't see has `kind_id: null`. Links and lineage rows that cite a document you can't read are left out, with no count or marker; `total` counts what you can see.
- **Lists.** `GET /graph/concepts` and `GET /graph/edges` read at most `OPENCG__GRAPH__LIST_SCAN_LIMIT` matching rows (default 1,000) and page over the ones you can see. `total` counts those visible rows, and `has_more` is `true` when more remain after this page. Narrow the search to reach rows past the limit.
- **Policy outage.** When OPA can't decide, every graph route returns `503` with `{"detail": {"code": "policy_unavailable", "message": "access policy unavailable"}}` and no graph data.

**Importing a semantic model.** `POST /graph/import/ossie` needs the `graph.import` permission (admin only by default). Send the model's YAML or JSON text as `document` and a `classification`, which has no default; you must be able to read that classification, and the model's current one if it was imported before. [`ARCHITECTURE.md`](./ARCHITECTURE.md#importing-a-semantic-model) explains what each part of the model becomes.

- **`200`:** `{status, entity_id, source_uri, source_revision, content_hash, classification, model, ossie_version, datasets, fields, metrics, relationships, removed_concepts, removed_edges, removed_links}`. `status` is `unchanged` when the same document, classification and revision were already imported; nothing is written then. The counts describe the document, and the `removed_*` counts what its earlier version declared and this one doesn't.
- **`400 invalid_classification`**, **`413 document_too_large`** (over 2 MiB), **`409 import_conflict`** (the model changed during the import; retry).
- **`422`:** `invalid_ossie_document` with `errors: [{path, message}]`, or `unsupported_version`. Versions `0.1.1` and `0.3.0.dev0` are read.
- **`403`:** `{"code": "forbidden", "reason": "not_entitled"}` when you can't read the classification or the stored model's, with a `deny` row (`classification_not_entitled`) in `opencg.access_audit_log`.

Every graph write accepts an optional `{"reason": "…"}` and records a row in `opencg.graph_audit_log`. A write first checks the request itself (`400` for an empty patch or an unknown relationship type), then gives a hidden target, merge member or new edge endpoint the same response as a missing one. It changes nothing, and `opencg.access_audit_log` gets a `deny` row with reason `item_not_entitled` for each hidden ID. A successful write returns the item as you would read it.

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
