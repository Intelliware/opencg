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
| `GET /healthz` · `GET /readyz` | Liveness; readiness of Postgres and Qdrant, plus the embedding model, provider label and adapter in use (`embedding_model`, `embedding_provider`, `embedding_adapter`) and the vector size. It never reports a base URL or key |
| `GET /metrics` | Prometheus metrics, including `opencg_tokens_total{stage,model,provider,tenant,direction}` and `opencg_wrong_tenant_hits_total{stage}`, which should stay at zero |
| `POST /retrieve` | Run the retrieval pipeline (body below); returns fragments, a per-stage `usage` envelope and the context hash; writes one audit row |
| `GET /audit/recent?limit=` · `GET /audit/{id}` | Recent retrieval audit rows; one full audit record |
| `GET /audit/search?correlation_id=&principal=&tool=&entity_id=&since=&until=&limit=&before=` | Search retrieval audit rows, newest first, a page at a time (admin only by default; below) |
| `POST /audit/{id}/legal-hold` | Place a legal hold on one retrieval audit row (admin only by default); a hold can't be cleared |
| `POST /feedback` | Rate fragments of one of your own recent retrievals (body below) |

`POST /retrieve` takes `{correlation_id, identity, tool, query, top_k?, token_budget?, filters?, include_superseded?}`. In `oidc` mode the identity comes from the token, not the body. `top_k` is an integer from 1 to 200 (default 20); any other value returns `422`. `filters` narrows the search with `source` and `classification`, each a string or a list of strings; any other key returns `422` with `code: invalid_arguments`. Access control still applies to every result.

Superseded document versions are left out unless the body sets `include_superseded: true` (a boolean; any other value returns `422`), which ranks them after every current fragment instead. A fragment from a versioned document carries a `version` object (`document_id`, `version`, `effective`, `status`, `supersedes`, `superseded_by`); other fragments have no `version` key. See [`MCP.md`](./MCP.md#superseded-document-versions).

The response also has `coverage`: `null` unless coverage is turned on, and otherwise an object saying which words of the query appear in the returned fragments and how strongly they match. [`MCP.md`](./MCP.md#coverage-when-the-catalogue-may-not-answer) describes its fields.

With intent classification turned on ([`OPERATIONS.md`](./OPERATIONS.md#intent-classification)), `usage.by_stage` also has an `intent` entry with the classifier's model, provider and tokens (zero tokens and no model when a skip rule or a long question skipped the call). Nothing else in the request or the response changes.

It also has `routing`: `null` unless a structured-data server is configured and the question looks like one for it, and otherwise an object naming the server, or carrying its answer. [`MCP.md`](./MCP.md#routing-when-a-database-may-answer) describes its fields.

`POST /feedback` takes `{correlation_id, identity, rating, entity_ids?, notes?, channel?}`. `rating` is `useful`, `partially_useful` or `not_useful`; `entity_ids` (1 to 200) defaults to every fragment the retrieval returned; `notes` is at most 1,000 characters; `channel` is `mcp` (the default), `sandbox` or `api`. As with `/retrieve`, the identity comes from the token in `oidc` mode. The response is `{feedback_id, rated_entity_ids}`. The `correlation_id` must belong to a successful retrieval by the same principal in the same tenant, no older than `usage.feedback.max_age_hours`; otherwise the answer is `404` with `code: retrieval_not_found`, whichever of those is the reason. An entity that retrieval didn't return is `422` with `code: entity_not_in_retrieval`, and a malformed body is `422`. OPA authorises it as the `feedback.submit` action, which `reader` and `admin` have. No route returns ratings or scores.

### Answer sandbox

The answer sandbox lets a signed-in user ask a question and watch how an answer is built from openCG's context. The pipeline runs a short loop on the configured chat model: the model calls the same tools an MCP client can use, the pipeline runs them as the caller, and the model answers citing fragments as `[F1]`, `[F2]`. Each retrieval writes its normal audit row with tool `sandbox`. The pipeline stores no transcript.

| Method and path | Purpose |
|---|---|
| `GET /sandbox/models` | The chat models the caller's tenant may use, in configuration order (allowed with action `sandbox.chat` or `sandbox.agent`) |
| `POST /sandbox/chat` | Ask one question; answers with a `text/event-stream` trace of every step (action `sandbox.chat`) |

The body is `{question, history?, model?}`, where `history` is a list of up to six earlier `{question, answer}` pairs. Each event has an `event:` line with its name and a `data:` line of JSON. The first event is `start`; the last is `answer` or `error`.

`GET /sandbox/models` returns a list of `{id, label, provider, model, default, available, unavailable_reason, tools, thinking, priced}`. `unavailable_reason` is `not_configured` or `no_tool_calling` when `available` is false, and `tools` is `null` when the model's capabilities could not be read. It never includes a base URL or key. `model` on a chat or agent request is one of those IDs; leave it out to use the tenant's default. An ID that is unknown, or that the caller's tenant may not use, gets `422 sandbox_model_unavailable` (the same body for both) before any model call or rate-limit count, and a tenant with no model gets `503 sandbox_unavailable`. The `start` event carries the chosen model's `id` and `label` as well as its `provider` and `model`.

| Event | Data |
|---|---|
| `start` | The question's `correlation_id`, model, provider, prompt version, whether reasoning text was requested, the tools offered and the limits |
| `context` | Sent before every model call: each block the model receives, in order, with its `role`, `kind` (`system`, `history`, `question`, `assistant`, `tool_result`), `tokens` and `text` |
| `model_turn` | The model's text, its own reasoning text when the provider returns one, the tool calls it asked for, tokens, latency and cost |
| `tool_call` | `call_id`, the tool and its arguments (or `raw_arguments` when they were not valid JSON) |
| `tool_result` | `outcome` (`ok` or `error`), `error_code`, the result exactly as the model saw it, and for a retrieval its labelled fragments, `audit_id`, `correlation_id`, usage and an `explanation` (below) |
| `graph_context` | The knowledge-graph concepts and relationships involved in the question so far (below) |
| `usage` | Tokens and estimated cost by stage, including `sandbox_answer` and retrieval's embedding stage |
| `answer` | The answer text, `citations` (label to entity), `unknown_citations`, `unused` labels and `abstained` |
| `error` | A `code` (`provider_timeout`, `provider_error`, `rate_limited` or `internal_error`) and a message safe to show |

The `explanation` on a retrieval's `tool_result` says why each fragment was kept. It is computed by the pipeline, never appears in `content` (what the model sees), and covers only what the caller may read.

| Field | Contents |
|---|---|
| `fragments` | One per fragment: `label`, `entity_id`, `final_rank`, `dense_rank`, `dense_score`, `lexical_rank`, `lexical_score`, `fused_score`, `rerank_score`, `replaced_superseded` and `tokens` |
| `funnel` | Candidate counts by stage: `dense`, `lexical`, `fused`, `entitlement_removed` (`null` unless the caller may `audit.search`), `superseded_removed`, `beyond_top_k`, `rerank_cut`, `duplicate_removed`, `budget_cut`, `budget_cut_titles` and `returned` |

A `graph_context` event follows each successful tool call that returned fragments or a traversal. It is cumulative for the question and capped at 40 nodes and 80 edges. Nodes pass the same entitlement as the `/graph` routes, and no extra model call is made.

| Field | Contents |
|---|---|
| `nodes` | `concept_id`, `name`, `kind`, `role` (`used`, `retrieval` or `linked`), `call_id`, `start_concept_id`, `depth`, `stage` and `fragments` |
| `edges` | `edge_id`, `source`, `target`, `type`, `role` and `confirmed` |
| `omitted_nodes`, `omitted_edges` | How many were left out by the caps |

The exact shapes are in `packages/shared/src/index.ts` (`FragmentExplanation`, `RetrievalFunnel`, `SandboxGraphContextEvent`).

Chat offers `retrieve_for_context`, `traverse_graph` and `lookup_graph`. `graph_context` nodes also carry `label` (`N1`, `N2`, …) and `first_step`, and the event carries a `path` of visits `{order, kind (fragment or node), label, call_id, step}`.

#### Agent runs

`POST /sandbox/agent` simulates the orchestrator agent that would sit outside openCG (action `sandbox.agent`). openCG lookups run for real as the caller; actions for other agents are simulated and never executed. The body is `{goal, input?, agents?, model?}`:

- `goal` is up to 1,000 characters.
- `input` is optional text or JSON up to 20,000 characters, used for the run only and never stored or written to audit rows.
- `agents` is an optional list of downstream agents, `{name, description}` with a name of 1 to 80 characters and a description of up to 500. The model receives them as data. More than `max_agents` (20 by default) is a `422` with code `invalid_arguments`.

The model works within a budget of 12 tool calls and 180 seconds by default. It has the three lookup tools plus two sandbox-only tools:

- `simulate_action` takes `agent`, `action`, `inputs`, `rationale` and `context` (the `F#` and `N#` labels it relies on). It executes nothing, calls no other system and writes no audit row, and it counts against the tool-call budget. Its result is `Simulated, not executed: the orchestrator's harness would hand "<action>" to <agent> outside openCG.`
- `submit_report` ends the run with the report, including `work_items`.

The route streams the events above (`start` with `mode: "agent"` and `agent_limits`, which includes `max_agents`; `model_turn`, `tool_call`, `tool_result`, `graph_context`, `context`, `usage`, `error`) plus three more:

| Event | Data |
|---|---|
| `plan` | `revision`, `turn`, `steps` and `reason` for a revision; the agent's own account |
| `step` | `step`, `call_id`, `tool`, `intent` (or `null`), `dead_end`, `repeat`, `over_budget`, and `simulated` and `agent` (set for a `simulate_action` step) |
| `report` | `outcome` (`done`, `partial` or `cannot_complete`), `findings` (`text`, `citations`), `work_items`, `gaps`, `next_actions`, `citations` (`label`, `kind`, `target_id`, `title`), `unknown_citations`, `reason` and `budget_reached` |

Each work item is `{id, agent, action, inputs, context, depends_on}`: `context` holds `F#` and `N#` labels, and `depends_on` holds the IDs of other work items. The labels in `context` are resolved into the report's `citations`, and any that match nothing are listed in `unknown_citations`.

For each tool call the order is `tool_call`, `tool_result`, `step`, `graph_context`. If the agent submits no report, the run ends with outcome `cannot_complete` and reason "no report submitted". The lookups write audit rows with tool `sandbox-agent`, all sharing the run's correlation ID. The errors are those of `/sandbox/chat`, with `422` for an over-long goal or input or too many agents.

A tool error, such as invalid arguments, an unknown concept, a denied action or a policy outage, goes back to the model as the tool's result and the loop continues. Before streaming starts, the route can refuse with a JSON body `{"detail": {"code", "message"}}`:

| Status | Code | When |
|---|---|---|
| `403` | `forbidden` | The caller's roles don't grant `sandbox.chat` |
| `409` | `sandbox_busy` | The caller already has a question in flight |
| `422` | `sandbox_question_too_long` · `sandbox_history_too_long` | The question, or the earlier turns (by count or total characters), are over the configured limit |
| `429` | `sandbox_rate_limited` | The caller's hourly limit is used up; `Retry-After` gives the seconds to wait |
| `503` | `sandbox_unavailable` | The sandbox is off or no chat provider is configured |
| `503` | `sandbox_limiter_unavailable` | The rate limiter (Valkey) is unreachable; retry shortly |

`GET /audit/search` finds retrieval audit rows in your tenant. Every filter is optional, and filters combine:

- `correlation_id`, `principal` and `tool` match exactly;
- `entity_id` (a UUID) matches retrievals that considered that entity, whether it was returned, denied or dropped;
- `since` (inclusive) and `until` (exclusive) are ISO 8601 times with an offset, such as `2026-12-01T00:00:00Z`;
- `limit` is 1 to 200 (default 50), and `before` takes the previous page's `next_cursor`.

The response is `{items, next_cursor}`, where `next_cursor` is `null` on the last page. Each item has the fields of `GET /audit/recent` plus `legal_hold`. A bad value, such as a time without an offset, a Unix timestamp or `since` not before `until`, returns `422`.

`POST /audit/{id}/legal-hold` takes no body and returns `{id, legal_hold: true, changed}`, where `changed` is `false` if the row was already held. A row that isn't in your tenant returns `404`, and an `{id}` that isn't a whole number from 1 to 2⁶³−1, written without a sign or leading zeros, returns `422`.

Every route runs in the caller's tenant (see [`OPERATIONS.md`](./OPERATIONS.md#tenants)): another tenant's entity, concept or edge ID is a `404`, exactly as if it did not exist. A caller whose token names a tenant the deployment does not list gets `403` with `code: tenant_unknown`, and changing the shared relationship vocabulary from any tenant but the deployment tenant gets `403` with `code: vocab_deployment_only`. `POST /search/vector` takes no `tenant` filter; sending one returns `422` with `code: invalid_arguments`.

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
| `GET /entities?source=&classification=&freshness_state=&sort=&quality_max=&limit=&offset=` | Paginated entity list, newest first (or by quality with `sort=quality`); lists and counts only the entities you may see |
| `GET /entities/sources` | Your visible entity counts per source, largest first: `{items: [{source, count}], total}` |
| `GET /entities/{id}` | One entity with body, metadata, lineage (parent and chunks) and recent audit appearances; a denied entity is a `404` |
| `PATCH /entities/{id}` | Edit an entity's description, or reset it to the document's own text (body below; `admin` only) |
| `POST /entities/{id}/understanding/rating` | Rate a document's understanding from 1 to 5 (body below; `reader` and `admin`) |
| `DELETE /entities/{id}` | Tombstone (soft delete; idempotent); answers `404` when the entity is missing or the caller may not see it |
| `POST /search/vector` | Admin vector search `{query, top_k ≤ 100, filters?}`; no audit row; tombstoned entities excluded. Each hit carries `parent_entity_id` (the passage's document) and `chunk_index` (its 0-based position there), both `null` for a whole-document hit |
| `POST /search/vector/projection` | A 2D map of the hits `/search/vector` returns for the same query: `{query, top_k ≤ 100 (default 50), filters?}`. Returns `method` (`umap`, `pca` or `none`), `query_point` and `points` (each hit plus `rank`, `x` and `y`, in [-1, 1]). Same entitlement as the list; no audit row; `503` with `code` `projection_unavailable` when the projector is down |
| `GET /ingestion/connectors` · `POST /ingestion/git/run` · `GET /ingestion/runs` · `GET /ingestion/runs/recent` | Proxies to the ingestion service |

Every entity in the list and the detail carries three short fields, each `null` when absent:

- `description`: one line of plain text, at most 300 characters, that says what the entity is about. Ingestion takes it from the document's own text with no model call: its front-matter `summary`, else its first prose paragraph, else a code file's docstring or leading comment. A chunk gets its own, from its own text. An admin can rewrite it.
- `owner`: the `owner` the document declares in its front matter.
- `doc_type`: the document type it declares in its front matter, such as `policy` or `runbook`.

In the detail, each lineage entry (the parent and every chunk) also has its `description`, and `metadata` holds `description_source` (where the text came from, or `edited`), `description_derived` (the document's own text) and, on documents with front matter, `front_matter` (the declared type, version, dates and links). These fields follow the entity's access control: an entity you may not see is not listed, its detail is a `404`, and so its description is never returned.

`PATCH /entities/{id}` takes `{"description": "<text>"}` or `{"description": null}`. Text is trimmed and must be 1 to 300 characters on one line; any other value or key returns `422` with `code: invalid_arguments`. `null` resets the description to the document's own text. OPA authorises it as the `entity.edit` action, which only `admin` has. An entity you may not see is a `404`, and a tombstoned one is a `409` with `code: tombstoned`. The response is the updated list item, and every edit is recorded in `opencg.entity_edit_log`.


The entity list, the source counts and vector search show only what you may see, and say nothing about the rest:

- Each `GET /entities` page is full while visible entities remain, and `total` counts visible entities only. A `classification` filter you may not see returns no items and `total: 0`, just like a classification no entity has.
- `GET /entities/sources` counts the same entities as an unfiltered `GET /entities`, tombstoned ones included, so its `total` equals the list's `total`.
- `POST /search/vector` returns `top_k` hits whenever that many visible, live entities match, after scanning at most 1,000 points.
- If the access policy can't be reached, these routes return `503` with the body `{"code": "policy_unavailable", "message": "access policy unavailable"}`.

#### Understandings and quality scores

A document's **understanding** is a model's reading of the whole document in at most 100 words: what it is, what it covers, who it is for and what it relies on. Ingestion writes it with the configured chat model; chunks never get one. People rate it, and the ratings give the document a **quality score**: the mean of each person's latest score on the current understanding, from 1.00 to 5.00. Nothing in retrieval or MCP reads either field.

The detail of a document adds:

- `understanding`: the text, or `null` before one is written.
- `understanding_meta`: `model`, `prompt_version`, `generated_at`, `input_truncated` (only the first part of a long document was read), `clipped` (the reply was cut to 100 words) and `last_error` (why the last attempt failed: `timeout`, `provider` or `parse`).
- `quality_score` and `quality_rating_count`: `null` and `0` until the first rating.
- `my_rating`: your own latest rating of the current text, `{score, comment, created_at}`, or `null`. Other people's ratings and comments are never returned.

List items carry `quality_score` and `quality_rating_count`. `sort=quality` lists the highest score first and unrated entities last; `quality_max=<1-5>` keeps entities scored at or below it. These fields follow the entity's access control, like its body.

`POST /entities/{id}/understanding/rating` takes `{"score": <1-5>}` with an optional `"comment"` of at most 500 characters. Any other key or value returns `422` with `code: invalid_arguments`. OPA authorises it as the `entity.rate` action, which `reader` and `admin` have, and the document must be one you may see, or the response is a `404`. A chunk is a `409` with `code: not_a_document`, a document without an understanding `no_understanding`, and a tombstoned one `tombstoned`. Rating again replaces your earlier score in the mean, and every rating is kept in `opencg.understanding_rating`. The response is `{quality_score, quality_rating_count, my_rating}`.

### Knowledge graph

Every graph route answers for the caller only. Each concept and edge is built from the documents behind it that the caller may read, so two callers can get different names, descriptions or confidence for the same concept, and a concept or edge with nothing readable behind it is not there at all. [`ARCHITECTURE.md`](./ARCHITECTURE.md#who-sees-which-graph-items) explains the rule.

| Method and path | Purpose |
|---|---|
| `GET /graph/vocab` · `POST /graph/vocab` · `PATCH /graph/vocab/{name}` · `POST /graph/vocab/{name}/deprecate` | Relationship vocabulary (the same for every caller) |
| `GET /graph/concepts?state=&search=&kind_id=&unkinded=&limit=&offset=` · `GET /graph/concepts/{id}` | Concept list and search, optionally by kind or only unkinded concepts; one concept with its sources and confirmed and candidate neighbours |
| `POST /graph/concepts/{id}/promote` · `/demote` · `PATCH` · `DELETE /graph/concepts/{id}` · `POST /graph/concepts/merge` | Concept review: confirm, back to candidate, edit (including `kind_id`, or `null` to clear it), tombstone, merge |
| `GET /graph/edges?state=&type=&document_id=&extractor_version=&sort=&include=&limit=&offset=` | Relationship edges by state (tombstoned edges are never listed), with both concepts named; filters, sort and counts are described below |
| `POST /graph/edges/{id}/promote` · `/demote` · `PATCH` · `DELETE /graph/edges/{id}` | Edge review; `DELETE` tombstones |
| `GET /graph/traverse?concept_id=&depth=&types=&limit=&include_candidates=` | Neighbourhood traversal (depth 1–4, default 2; the map offers 1–3) |
| `GET /graph/kinds?state=&limit=&offset=` · `GET /graph/kinds/{id}` | Concept kinds (default states `confirmed,candidate`); one kind with its name, definition, confirmed aliases, and for writers its candidate aliases |
| `POST /graph/kinds` · `PATCH` · `POST /graph/kinds/{id}/promote` · `/demote` · `DELETE /graph/kinds/{id}` · `POST /graph/kinds/merge` | Kind review: create `{name, definition?, parent_kind_id?, iri?}`, rename (the old name becomes an alias), confirm, back to candidate, tombstone, merge `{into_id, from_ids}` |
| `POST /graph/kinds/{id}/aliases/{label_id}/promote` · `DELETE /graph/kinds/{id}/aliases/{label_id}` | Alias review: publish or reject a candidate alias; a rejected alias isn't proposed again |
| `POST /graph/kinds/induce` | Start kind induction for `{source}` in the background; returns `202`, or `409 extraction_disabled` without a chat model. The ingestion service runs it |
| `GET /graph/concepts/{id}/links` · `POST /graph/concepts/{id}/links` | A concept's links; add one `{link_type, entity_id or target_iri, label?}` (exactly one target, otherwise `422`; a duplicate is `409`) |
| `PATCH /graph/links/{id}` · `POST /graph/links/{id}/promote` · `/demote` · `DELETE /graph/links/{id}` | Link review: retarget or relabel, confirm, back to candidate, tombstone |
| `GET /graph/link-vocab` · `POST /graph/link-vocab` | Link types; adding one needs the vocabulary permission |
| `GET /graph/lineage/{target_kind}/{id}` | Lineage of a `concept`, `kind`, `kind_label`, `edge` or `link`: each activity, its agent, and the documents it used as they stood then; rows from merged-away elements carry `via` |
| `POST /graph/import/ossie` | Import one Apache Ossie semantic model `{document, classification, source_revision?}` as confirmed concepts, edges and links (see below) |
| `GET /graph/communities?limit=&offset=` · `GET /graph/concepts/{id}/community` | Communities: groups of closely linked confirmed concepts, as you may see them. The list is paged by `limit` and `offset` with `has_more` and the time of the last run, and has no total; one concept's community returns its `nodes`, `edges`, `label` and `summary`, or `community: null` when it has none |
| `GET /graph/lookup?q=&limit=` | Turn a concept name or a document reference into graph IDs, with the document's concepts and declared links (`limit` 1–50, default 10) |

What each caller gets:

- **Fields.** A concept's name, description, aliases and code symbol come from the caller's readable documents, plus any value a reviewer set by hand. An edge lists only the caller's readable evidence in `evidence_entity_ids`, and its `confidence` is the highest among those.
- **Sources and evidence.** `GET /graph/concepts/{id}` lists the concept's readable sources in `sources`, most recent first, each `{entity_id, title, document_id, document_title}`. Each neighbour lists its readable evidence in `evidence`, in the order of `evidence_entity_ids`, each with the same fields plus `source_uri`, `heading_path` (the chunk's headings, joined with ` > `) and `span` (the passage the extractor quoted). `document_id` is the chunk's parent document when that document has the chunk's classification, and the entity itself otherwise.
- **Hidden items.** A concept or edge you can't see answers exactly as a missing one: `404` on `GET /graph/concepts/{id}` and on traversal from it. A traversal never passes through a hidden concept.
- **Kinds, links and lineage.** A kind you can't see is a `404`, and a concept whose kind assignment you can't see has `kind_id: null`. Links and lineage rows that cite a document you can't read are left out, with no count or marker; `total` counts what you can see.
- **Lists.** `GET /graph/concepts` and `GET /graph/edges` read at most `OPENCG__GRAPH__LIST_SCAN_LIMIT` matching rows (default 1,000) and page over the ones you can see. `total` counts those visible rows, and `has_more` is `true` when more remain after this page. Narrow the search to reach rows past the limit.
- **Communities.** `GET /graph/traverse` nodes and `GET /graph/concepts/{id}` carry `community_id`, a view ID that belongs to your view of the community and is not stored anywhere. Traversal also returns `communities: [{id, label, size}]` for the groups its nodes belong to, and concept detail returns `community: {id, label, size} | null`. Size counts only the members you can see, and no route returns a total. A `summary` is `null` unless summaries are on and every document behind it is readable by you. A hidden or missing concept gives the same `404` as `GET /graph/concepts/{id}`.
- **Policy outage.** When OPA can't decide, every graph route returns `503` with `{"detail": {"code": "policy_unavailable", "message": "access policy unavailable"}}` and no graph data.

**Listing edges.** Each item of `GET /graph/edges` is the edge plus `from_concept_name`, `to_concept_name`, their descriptions (`from_concept_description`, `to_concept_description`, or `null`) and `evidence`, built from your readable documents as on concept detail. Reviewing candidates needs no second request.

- **Filters.** `type` keeps one relationship type. `document_id` keeps edges with readable evidence in that document, and `extractor_version` keeps edges whose newest readable evidence came from that extractor. A document you can't read matches nothing, exactly as an unknown ID.
- **Sort.** `confidence` (the default) puts the highest first, `newest` the most recently created, and `type` groups by relationship type. `document` orders by each edge's first readable document, by title and then by position in it, so a reviewer reads one document's relationships together. Any other value is a `400`.
- **Counts.** `include=facets` adds `facets` to the response. `types` and `extractors` are `[{value, count}]`. `documents` is `[{value, title, count, grouped}]` in `sort=document` order, where `count` is edges with any evidence there and `grouped` is edges listed under it. Each list applies every filter but its own, so you can see where else to go. `grouped`, `confidence_min` and `confidence_max` apply all of them.

Counts and totals cover the visible rows in the scan window. With `include=facets` the window is read before the `type` and `document_id` filters, so on a large graph a filter may reach fewer rows than it does without counts.

**Importing a semantic model.** `POST /graph/import/ossie` needs the `graph.import` permission (admin only by default). Send the model's YAML or JSON text as `document` and a `classification`, which has no default; you must be able to read that classification, and the model's current one if it was imported before. [`ARCHITECTURE.md`](./ARCHITECTURE.md#importing-a-semantic-model) explains what each part of the model becomes.

- **`200`:** `{status, entity_id, source_uri, source_revision, content_hash, classification, model, ossie_version, datasets, fields, metrics, relationships, removed_concepts, removed_edges, removed_links}`. `status` is `unchanged` when the same document, classification and revision were already imported; nothing is written then. The counts describe the document, and the `removed_*` counts what its earlier version declared and this one doesn't.
- **`400 invalid_classification`**, **`413 document_too_large`** (over 2 MiB), **`409 import_conflict`** (the model changed during the import; retry).
- **`422`:** `invalid_ossie_document` with `errors: [{path, message}]`, or `unsupported_version`. Versions `0.1.1` and `0.3.0.dev0` are read.
- **`403`:** `{"code": "forbidden", "reason": "not_entitled"}` when you can't read the classification or the stored model's, with a `deny` row (`classification_not_entitled`) in `opencg.access_audit_log`.

**Lookup.** `GET /graph/lookup` matches `q` against concept names and aliases, and tries it as a document reference: an entity or chunk ID, a `source_uri` (any `#chunk=N` is ignored) or a front-matter `id`. Each document it finds comes with the concepts it contributes to and the links it declares, in both directions. A link appears only when you may read both documents, and nothing in the response says that something was left out. An empty, over-long (over 500 characters) or control-character `q`, or a `limit` outside 1–50, is a `400`.

```json
{
  "concepts": [{ "concept_id": "…", "name": "Home equity line", "aliases": ["HELOC"], "state": "candidate" }],
  "documents": [{
    "entity_id": "…", "source_uri": "git://handbook/heloc-methodology.md",
    "title": "HELOC methodology", "doc_id": "heloc-methodology",
    "concepts": [{ "concept_id": "…", "name": "Home equity line" }],
    "links": [{ "direction": "outgoing", "type": "refers_to", "declared_in": "front_matter:refers_to",
                "document": { "entity_id": "…", "source_uri": "git://handbook/heloc-parameters.md",
                              "title": "HELOC parameters", "doc_id": "heloc-parameters" } }]
  }]
}
```

Every graph write accepts an optional `{"reason": "…"}` and records a row in `opencg.graph_audit_log`. A write first checks the request itself (`400` for an empty patch or an unknown relationship type), then gives a hidden target, merge member or new edge endpoint the same response as a missing one. It changes nothing, and `opencg.access_audit_log` gets a `deny` row with reason `item_not_entitled` for each hidden ID. A successful write returns the item as you would read it.

## Ingestion service (`http://localhost:8100`)

| Method and path | Purpose |
|---|---|
| `GET /healthz` · `GET /readyz` | Liveness and readiness |
| `GET /connectors` | Available connectors (`git`, `custom-api` and `web` supported; Confluence deferred), each with its configured sources |
| `POST /run/git` | Start a one-off git ingest `{repo_url, classification?}` in the background |
| `GET /runs` | Run history from Postgres, newest first, one page at a time (see below) |
| `GET /runs/recent` | The 100 newest runs, including scheduled runs, with `parents`, `chunks` and `tombstoned` counts |
| `POST /ontology/induce` | Kind induction for `{source}`, as `POST /graph/kinds/induce` forwards it (`graph.write`); returns `202` |

`classification` is `public`, `internal` (the default) or `confidential:<domain>`. The URL is checked first; the rules are in [`ARCHITECTURE.md`](./ARCHITECTURE.md#business-rules).

Each `/connectors` entry has `name`, `supported`, `reason` (for deferred connectors) and `sources`. A source entry gives its `name`, `classification`, `every_minutes`, `status` (`scheduled`, `running`, `retrying`, `failed` or `manual`), `last_run_at`, `last_status`, `last_error`, `next_run_at`, `error_count` (failures in a row) and `embed_errors` (chunks whose embedding failed in the last run). It never includes the source's options or secrets. If the saved state can't be read, the state fields are `null`.

Run history survives restarts. `GET /runs` (the pipeline serves it as `GET /ingestion/runs`, `ingestion.read`) takes `limit` (1 to 200, default 50), `before`, `source` and `status`, and returns `{runs, next_before}`. To read the next page, pass the previous answer's `next_before` as `before`; it is `null` on the last page. An unknown `status`, a bad `limit` or a malformed `before` returns `400`. A run's `status` is `queued`, `running`, `succeeded`, `failed` or `interrupted` (the service stopped before the run's last status was recorded). `POST /run/git` returns `503` with code `run_history_unavailable`, and starts nothing, when the run record can't be created.

Each `/runs/recent` entry also has `source` (the configured source, or `null` for a one-off run), `trigger` (`manual`, `schedule` or `retry`), `tombstoned` and `embed_errors`. Scheduled runs have no `repo` and are requested by `opencg-scheduler`.

The CLI inside the container (`python -m opencg_ingestion.cli git <url>`, `source <name>`, `re-extract`, `backfill-descriptions` or `backfill-understanding`) offers the same ingest, a run of one configured source, re-extraction and the description and understanding backfills, without the URL restrictions for one-off runs. See [`OPERATIONS.md`](./OPERATIONS.md#ingestion).

## MCP server (`http://localhost:8181`, or stdio)

| Endpoint | Purpose |
|---|---|
| `/mcp` | Streamable HTTP MCP transport (details below) |
| `GET /healthz` · `GET /readyz` | Liveness; readiness of the pipeline |
| `/.well-known/oauth-protected-resource` | OAuth protected-resource metadata (`oidc` mode): the `/mcp` resource and its authorization server (your IdP) |

In `oidc` mode `/mcp` needs an access token from the configured issuer, and a `401` carries `WWW-Authenticate` with the resource-metadata URL. In `none` mode it is open, or needs a dev-only API key when one is configured.

The tools are listed in [`MCP.md`](./MCP.md#tools).

## Admin UI (`http://localhost:3000`)

Browser code never calls the pipeline directly. It goes through same-origin Next route handlers: `/api/proxy/search/vector`, `/api/proxy/entities/{id}`, `/api/proxy/ingestion/git/run`, `/api/proxy/graph/**`, `/api/proxy/sandbox/models` and `/api/proxy/sandbox/chat`, which streams the answer sandbox's events through without buffering.

The admin UI also serves `/api/healthz` (liveness that doesn't depend on the pipeline) and, in `oidc` mode, `/api/auth/signin`, `/api/auth/callback` and `/api/auth/signout`.
