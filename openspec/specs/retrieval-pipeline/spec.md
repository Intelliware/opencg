# Retrieval Pipeline

## Purpose

Expose retrieval, catalogue administration, vector search, and ingestion controls with full model-call observability.

## Requirements

### Requirement: Per-stage token accounting

Every stage that invokes a model SHALL record `model`, `provider`, `tokens_in`, `tokens_out` (when the response carries them), `latency_ms` and `cost_usd` on its OTel span AND increment `opencg_tokens_total{stage,model,provider,tenant,direction}` AND increment `opencg_cost_usd_total{provider,model,tenant}` by the cost computed from the configured price table (see the observability capability, "Cost computed wherever tokens are counted").

Text relationship extraction MUST use `stage="graph_extract_text"` and emit an OTel span named `pipeline.graph_extract_text`. Deterministic Graphifyy extraction MUST use `stage="graph_extract_code"` and emit an OTel span named `pipeline.graph_extract_code` with `model="graphifyy"`, `provider="graphifyy"`, and zero tokens; it MUST NOT increment the token counter or the cost counter.

Embedding calls made while ingesting chunks MUST use `stage="ingest_embed"`. The ingestion run MUST count the tokens of every successful embedding call, and the counter increments MUST be visible through the ingestion service's `/metrics` even when the run was started from the CLI.

#### Scenario: Graph extraction token accounting

- **WHEN** the ingestion service runs the extractor on a chunk and the chat model returns a usable response
- **THEN** an OTel span `pipeline.graph_extract_text` is emitted with `model`, `provider`, `tokens_in`, `tokens_out`, `latency_ms`, and `cost_usd`
- **AND** `opencg_tokens_total{stage="graph_extract_text"}` increases by the recorded counts
- **AND** `opencg_cost_usd_total` increases by the cost the price table gives for those counts

#### Scenario: Code extraction emits a token-zero span

- **WHEN** the ingestion service runs Graphifyy on a code file
- **THEN** an OTel span `pipeline.graph_extract_code` is emitted with zero token attributes
- **AND** `opencg_tokens_total{stage="graph_extract_code"}` is not incremented
- **AND** `opencg_cost_usd_total{provider="graphifyy"}` is not incremented

#### Scenario: Ingestion embedding is counted

- **WHEN** an ingestion run embeds N chunks successfully
- **THEN** `opencg_tokens_total{stage="ingest_embed",direction="in"}` increases by the sum of those calls' `tokens_in`

#### Scenario: Other stages unchanged

- **WHEN** a `/retrieve` call completes
- **THEN** the existing token attribution for `hybrid_retrieval` and the vector-search admin endpoint remains as before
- **AND** each of those increments is paired with a cost increment

### Requirement: Entity read HTTP endpoints

The pipeline service SHALL expose entity-side read endpoints used by the admin UI: `GET /entities` (list with filters), `GET /entities/{id}` (single entity with lineage), and `DELETE /entities/{id}` (tombstone). These endpoints MUST be read-only with respect to retrieval state and MUST NOT write audit rows.

`GET /entities` MUST accept and apply the query parameters `source`, `classification`, `freshness_state`, `limit` (default 50, max 200), and `offset` (default 0). It MUST return `{"items":[...], "total": <int>, "limit": <int>, "offset": <int>}`. Filters MUST be evaluated by Postgres using existing indexes; the endpoint MUST NOT scan body text.

`GET /entities/{id}` MUST return the entity row plus a `lineage` block containing `parent` (if any) and `children` (chunks, if this is a parent), each as compact `{entity_id, title, source_uri}` references.

`DELETE /entities/{id}` MUST set `tombstoned_at = now()` on the matching row and return the updated row. It MUST be idempotent (re-tombstoning is a no-op).

#### Scenario: List entities with filters

- **WHEN** a client calls `GET /entities?source=git&classification=internal&limit=50&offset=0`
- **THEN** the response is `{items:[…], total:<int>, limit:50, offset:0}` with up to 50 rows matching the filters
- **AND** the database query uses the existing indexes (no sequential scan over `entity` body text)

#### Scenario: Fetch entity by id

- **WHEN** a client calls `GET /entities/{id}` for an existing parent file with chunks
- **THEN** the response contains the entity columns plus `lineage.children` listing each chunk's `entity_id`, `title`, and `source_uri`

#### Scenario: Fetch entity by id - chunk

- **WHEN** a client calls `GET /entities/{id}` for a chunk
- **THEN** the response contains the chunk plus `lineage.parent` referencing the parent file

#### Scenario: Tombstone an entity

- **WHEN** a client calls `DELETE /entities/{id}` for an entity whose `tombstoned_at` is `NULL`
- **THEN** the row's `tombstoned_at` is set to `now()` and the response contains the updated row
- **AND** a subsequent `GET /entities/{id}` returns the same `tombstoned_at`

### Requirement: Vector search HTTP endpoint

The pipeline service SHALL expose `POST /search/vector` accepting `{"query": <string>, "top_k"?: <int 1..100>, "filters"?: { … }}`. The endpoint MUST embed the query through the same embeddings client used by the retrieve path and MUST return `{"hits": [{ "entity_id", "score", "source", "source_uri", "title", "classification", "snippet" }], "model": "…", "provider": "…", "tokens_in": <int> }`.

The endpoint MUST NOT return hits whose catalogue entity is tombstoned. It SHALL over-fetch from the vector index (up to `min(2 × top_k, 200)` points), drop tombstoned hits using the catalog store's live-subset lookup, and return at most `top_k` hits. It MUST record the number of dropped hits as the `tombstoned_filtered` attribute of its span.

The endpoint MUST NOT return hits the caller is not entitled to. After the tombstone filter, it MUST submit the remaining hits to the `opencg.entitlement` policy in one request with the caller's identity, drop denied hits, and record their number as the `entitlement_filtered` attribute of its span. When the policy is unavailable it MUST respond `503` with `code = "policy_unavailable"`.

The endpoint MUST NOT write an audit row. It MUST emit an OTel span and increment the token counter as defined in the "Per-stage token accounting" requirement above.

#### Scenario: Vector search end-to-end

- **WHEN** a client calls `POST /search/vector` with `{"query":"prompt caching","top_k":10}`
- **THEN** the response contains up to 10 hits ordered by `score` desc
- **AND** the response carries the embedding `model`, `provider`, and `tokens_in`
- **AND** no row is written to `opencg.audit_log`

#### Scenario: Vector search top_k cap

- **WHEN** a client sends `top_k = 500`
- **THEN** the request is rejected with `400 Bad Request` and a message naming the 100 cap

#### Scenario: Tombstoned entities are not returned

- **WHEN** an entity is tombstoned and a client then searches with a query and filter that matched it before
- **THEN** no hit carries that `entity_id`
- **AND** the span's `tombstoned_filtered` attribute counts it

#### Scenario: Filtering keeps up to top_k live hits

- **WHEN** a client requests `top_k = 10`, 3 of the first 10 vector hits are tombstoned, and the first 20 vector hits include at least 10 live ones
- **THEN** the response contains 10 live hits, in score order

#### Scenario: Entitlement filters vector hits

- **WHEN** a principal without the `legal` role searches with a query that matches a `confidential:legal` entity
- **THEN** no hit carries that `entity_id`
- **AND** the span's `entitlement_filtered` attribute counts it

### Requirement: Ingestion control proxies

The pipeline service SHALL proxy three endpoints to the ingestion service over the compose network: `GET /ingestion/connectors`, `POST /ingestion/git/run`, and `GET /ingestion/runs/recent`. Upstream responses map to the caller as follows:

- a `2xx` response MUST be returned with its JSON body;
- a `4xx` response (a client error, such as `400` for an invalid classification, `401`, `403`, or `422` for a rejected repository URL) MUST be returned with the same status, never as `502`, and with the upstream JSON body as the error `detail`;
- a `5xx` response MUST surface as `502 Bad Gateway` with the upstream status and body in the error payload;
- a transport error (the ingestion service is unreachable or the connection fails) MUST surface as `502 Bad Gateway` with `upstream = "unreachable"` and the error in the payload.

The pipeline MUST NOT cache responses; the proxy is a thin pass-through so cross-cutting concerns (OPA, rate limit) have a single attach point. Each proxied call MUST be authorized as `ingestion.read` or `ingestion.run` before it is forwarded, and in `oidc` mode MUST forward the caller's bearer token so the ingestion service can authenticate and authorize it independently.

#### Scenario: Proxy connectors list

- **WHEN** a client calls `GET /ingestion/connectors` against the pipeline
- **THEN** the pipeline forwards to `GET /connectors` on the ingestion service
- **AND** the response body matches the ingestion service's response

#### Scenario: Proxy run request

- **WHEN** a client calls `POST /ingestion/git/run` with `{"repo_url":"https://…"}`
- **THEN** the pipeline forwards to `POST /run/git` on the ingestion service with the same body
- **AND** the response contains `{run_id, status}`

#### Scenario: Upstream failure surfaces as 502

- **WHEN** the ingestion service returns `500` to a proxied request
- **THEN** the pipeline returns `502 Bad Gateway` with the upstream body included in the error payload

#### Scenario: Unreachable ingestion service surfaces as 502

- **WHEN** the pipeline cannot connect to the ingestion service for a proxied request
- **THEN** the pipeline returns `502 Bad Gateway` with `upstream = "unreachable"` in the error payload

#### Scenario: Upstream client error passes through

- **WHEN** the ingestion service returns `400` to a proxied `POST /ingestion/git/run`
- **THEN** the pipeline returns `400`, not `502`, with the upstream JSON body as the error `detail`

#### Scenario: Upstream authorization failure passes through

- **WHEN** the ingestion service returns `403` to a proxied request
- **THEN** the pipeline returns `403`, not `502`

#### Scenario: Reader cannot start a run

- **WHEN** a principal with roles `["reader"]` calls `POST /ingestion/git/run`
- **THEN** the pipeline returns `403` without contacting the ingestion service

### Requirement: Graph read endpoints

The pipeline service SHALL expose graph read endpoints used by the admin UI and the MCP `traverse_graph` tool:

- `GET /graph/concepts?state&search&include_tombstoned&limit&offset` — paginated browse with filters. `state` accepts a comma-separated set of `candidate|confirmed`. `search` is a case-insensitive name substring match. Defaults: `state=confirmed,candidate`, `include_tombstoned=false`, `limit=50` (max 200), `offset=0`.
- `GET /graph/concepts/{concept_id}` — single concept plus its immediate neighbours (confirmed + candidate, each with the connecting edge metadata).
- `GET /graph/traverse?concept_id=&types=&depth=&limit=&include_candidates=` — see the knowledge-graph spec for full semantics.
- `GET /graph/vocab` — list relationship types from `relationship_vocab`.
- `GET /graph/edges?state&type&limit&offset` — paginated edge browse used by the candidate review queue.

All endpoints MUST be read-only (no audit-row write side effects).

#### Scenario: List concepts with filters

- **WHEN** a client calls `GET /graph/concepts?state=candidate&search=prompt&limit=10`
- **THEN** the response is `{items:[…], total:<int>, limit:10, offset:0}` listing concepts in `candidate` state whose name contains "prompt" (case-insensitive)

#### Scenario: Concept detail with neighbours

- **WHEN** a client calls `GET /graph/concepts/{id}` for a concept that has 3 confirmed and 2 candidate edges
- **THEN** the response contains the concept plus `neighbours: { confirmed: […], candidate: […] }` with the edge metadata (type, confidence, evidence_uris) on each entry

#### Scenario: Edge browse paginated

- **WHEN** a client calls `GET /graph/edges?state=candidate&limit=20`
- **THEN** the response is `{items:[…], total:<int>}` with at most 20 candidate edges ordered by `confidence DESC, created_at DESC`

### Requirement: Graph admin write endpoints

The pipeline service SHALL expose graph admin write endpoints. Each MUST be idempotent where the operation is semantically idempotent (re-promoting an already-confirmed edge is a no-op), and every state transition MUST persist a row in `opencg.graph_audit_log`. The row's `actor` MUST be the principal of the authenticated request (the stub principal in `none` mode), never a value read from configuration in `oidc` mode.

- `POST /graph/concepts/{id}/promote` — `{reason?}` → `state = confirmed`.
- `POST /graph/concepts/{id}/demote` — `{reason?}` → `state = candidate`.
- `DELETE /graph/concepts/{id}` — `{reason?}` → `state = tombstoned`.
- `POST /graph/concepts/merge` — `{into_id, from_ids[], reason?}` re-points edges, tombstones the merged-from concepts, and appends their aliases.
- `PATCH /graph/concepts/{id}` — `{name?, description?, aliases?}` updates editable fields.
- `POST /graph/edges/{id}/promote` — same shape as concepts.
- `POST /graph/edges/{id}/demote` — same shape.
- `DELETE /graph/edges/{id}` — tombstone.
- `PATCH /graph/edges/{id}` — `{type?, from_concept_id?, to_concept_id?}` edit endpoints or type.
- `POST /graph/vocab` — `{name, description?, inverse?, directed?}` add a relationship type.
- `PATCH /graph/vocab/{name}` — edit description / inverse / directed.
- `POST /graph/vocab/{name}/deprecate` — mark deprecated.

#### Scenario: Promotion writes audit row

- **WHEN** a client authenticated as `alice` calls `POST /graph/concepts/{id}/promote` with `{reason:"reviewed"}`
- **THEN** the concept's `state` becomes `confirmed`
- **AND** a `graph_audit_log` row is written with `target_kind="concept"`, `from_state="candidate"`, `to_state="confirmed"`, `actor="alice"`, `reason="reviewed"`, and `before` / `after` snapshots

#### Scenario: Merging concepts re-points edges

- **WHEN** an admin calls `POST /graph/concepts/merge` with `{into_id:"A", from_ids:["B","C"], reason:"…"}`
- **THEN** every edge whose endpoint is `B` or `C` is re-pointed to `A`
- **AND** `B` and `C` are tombstoned
- **AND** their aliases are appended to `A.aliases` (deduped)

#### Scenario: Vocabulary insertion of a deprecated name fails

- **WHEN** an admin calls `POST /graph/vocab` with `{name:"causes"}` and `causes` is already deprecated
- **THEN** the response is `409 Conflict` with `code="vocab_name_in_use"`

#### Scenario: Stub actor in open mode

- **WHEN** the auth mode is `none` and a client promotes a concept
- **THEN** the `graph_audit_log` row's `actor` is the configured stub principal

### Requirement: Graph extraction is invoked during ingestion

The pipeline service SHALL expose a callable `extract_for_chunk(chunk_text, chunk_entity_id) -> ExtractionResult` used by the ingestion service after a chunk's vector is upserted. The function MUST:

1. Call the configured chat client (default Ollama Cloud) with a prompt naming the active relationship vocabulary.
2. Parse the response into a `Pydantic` `ExtractionResult` (concepts + relations).
3. Drop relations whose `confidence < min_confidence` (configurable).
4. Upsert concepts and edges in `candidate` state, write evidence rows, and reflect into AGE — all in a single transaction.
5. Emit the `pipeline.graph_extract` OTel span and the per-relation `opencg_extractor_edges_total{relation,state}` counter.

Failures MUST raise to the caller AND increment `opencg_extractor_errors_total{reason}`. The ingestion service catches and logs the exception so the chunk still completes.

#### Scenario: Successful extraction inserts concepts and edges in one transaction

- **WHEN** the ingestion service calls `extract_for_chunk` on a chunk with extractable content
- **THEN** all resulting concepts and edges land in a single Postgres transaction
- **AND** an AGE reflection writes the matching graph nodes/edges in the same transaction

#### Scenario: Configurable extraction disable

- **WHEN** `providers.chat.extraction.enabled = false`
- **THEN** `extract_for_chunk` is a no-op that returns an empty result without calling the chat model
- **AND** no extractor token counter increments

### Requirement: Request identity derivation

The pipeline SHALL derive the identity of every request through one shared dependency. In `oidc` mode it MUST validate the bearer token and map its claims to `IdentityContext`; the `identity` object in a `/retrieve` body MUST be ignored. In `none` mode it MUST use the identity from the request body when present and the configured stub identity otherwise. Stage 1 (identity) MUST record `principal`, `tenant` and `auth_method` on its span.

#### Scenario: Token identity wins over the body

- **WHEN** in `oidc` mode a request authenticated as `bob` posts `/retrieve` with `identity.roles = ["admin","legal"]`
- **THEN** entitlement is evaluated with `bob`'s token roles, not the body's roles

#### Scenario: Stage span carries identity

- **WHEN** any `/retrieve` call completes
- **THEN** the `pipeline.identity` span has `principal`, `tenant` and `auth_method` attributes

### Requirement: Entitlement enforcement at assembly

The retrieval path SHALL run an entitle stage (span `pipeline.entitle`) between hybrid retrieval and assemble. It MUST send all candidates to the `opencg.entitlement` policy in one request, remove every denied candidate, and only then apply the token budget, so denied candidates never consume budget. The span MUST record `candidates_in`, `denied`, `policy_revision` and `latency_ms`. The assemble stage MUST NOT contain role or classification rules of its own.

When `retrieval.basics.entitle_backfill` is on (the default), hybrid retrieval MUST return up to `min(top_k × retrieval.entitle_overfetch, 200)` fused candidates, and the entitle stage MUST keep the first `top_k` allowed candidates in fused order. Allowed candidates beyond `top_k` MUST be recorded in the audit row's decisions with `decision = "drop"` and `reason = "beyond_top_k"`. The span MUST also record `requested`, `allowed` and `short`, where `short` is `top_k` minus the number kept, floored at zero.

`/retrieve` MUST reject a `top_k` outside 1 to 200 with HTTP 422, and the MCP tool MUST reject it as invalid arguments before calling the pipeline. Hybrid retrieval MUST NOT return more than 200 candidates, whether `retrieval.basics.entitle_backfill` is on or off.

#### Scenario: Principal lacks entitlement

- **WHEN** a retrieved document is classified `confidential:legal` and the principal does not have the `legal` role
- **THEN** the document is excluded from the response
- **AND** the audit record contains the document ID, the policy package consulted, the policy revision and the `deny` decision

#### Scenario: Denied candidates do not use the budget

- **WHEN** the top-scored candidate is denied and the remaining candidates fit the budget only without it
- **THEN** the response includes the remaining allowed candidates up to the budget

#### Scenario: One policy call per request

- **WHEN** a `/retrieve` call produces 40 candidates
- **THEN** the pipeline sends exactly one request to the OPA entitlement endpoint

#### Scenario: Denied candidates are backfilled

- **WHEN** a principal without the `payments` role retrieves with `top_k = 10`, the ten best fused candidates include four classified `confidential:payments`, and at least ten allowed candidates exist among the overfetched candidates
- **THEN** the entitle stage keeps ten allowed candidates
- **AND** exactly one OPA request is sent
- **AND** the span records `short = 0`

#### Scenario: Not enough allowed candidates

- **WHEN** only six allowed candidates exist among the overfetched candidates and `top_k = 10`
- **THEN** the entitle stage keeps six candidates
- **AND** the span records `short = 4`

#### Scenario: Allowed overflow is audited

- **WHEN** more than `top_k` overfetched candidates are allowed
- **THEN** each allowed candidate beyond `top_k` appears in the audit row's `candidate_decisions` with `decision = "drop"` and `reason = "beyond_top_k"`

#### Scenario: top_k outside the range is rejected

- **WHEN** a `/retrieve` call asks for `top_k = 250` or `top_k = 0`
- **THEN** the pipeline responds with HTTP 422
- **AND** no OPA request is sent

#### Scenario: The candidate cap holds with backfill off

- **WHEN** a `/retrieve` call asks for `top_k = 200` with backfill off
- **THEN** hybrid retrieval returns at most 200 candidates
- **AND** the one OPA request decides at most 200 candidates

### Requirement: API action authorization

Every pipeline route other than `/healthz`, `/readyz` and `/metrics` SHALL map to exactly one action (`retrieve`, `search.vector`, `audit.read`, `entity.read`, `entity.tombstone`, `graph.read`, `graph.write`, `vocab.write`, `ingestion.read`, `ingestion.run`) and MUST be authorized by the `opencg.admin` policy before its handler runs. A deny MUST return `403` with `code = "forbidden"` and the policy's reason, without performing the action.

#### Scenario: Reader cannot edit the graph

- **WHEN** a principal with roles `["reader"]` calls `POST /graph/edges/{id}/promote`
- **THEN** the response is `403` with `code = "forbidden"`
- **AND** the edge's state is unchanged and no `graph_audit_log` row is written

#### Scenario: Unmapped route fails the build

- **WHEN** a contributor adds a pipeline route without an action mapping
- **THEN** the route-coverage unit test fails and names the route

### Requirement: Default action permissions

The default `opencg.admin` policy SHALL grant `reader` the actions `retrieve`, `search.vector` and every `*.read` action, and MUST grant `admin` every action. Any action the policy does not know MUST be denied.

#### Scenario: Reader can browse

- **WHEN** a principal with roles `["reader"]` calls `GET /graph/concepts`
- **THEN** the response is `200`

#### Scenario: Admin can tombstone

- **WHEN** a principal with roles `["admin"]` calls `DELETE /entities/{id}` for a current-run entity
- **THEN** the entity is tombstoned

### Requirement: Entitlement on entity routes

`GET /entities` and `GET /entities/{id}` SHALL apply the same `opencg.entitlement` decision as `/retrieve`: a row the caller may not retrieve MUST NOT be listed, and `GET /entities/{id}` MUST respond `404` for it, exactly as for a missing entity. Policy unavailability MUST respond `503 policy_unavailable`.

#### Scenario: Reader cannot open a confidential entity by id

- **WHEN** a principal with roles `["reader"]` requests `GET /entities/{id}` for a `confidential:legal` entity
- **THEN** the response is `404` and contains none of the entity's text

### Requirement: Audit routes scoped to the caller's tenant

`GET /audit/recent` SHALL list only retrieval audit rows whose `tenant` is the caller's tenant, and `GET /audit/{id}` MUST respond `404` for a row of another tenant.

#### Scenario: Another tenant's audit row is not found

- **WHEN** a caller in tenant `acme` requests `GET /audit/{id}` for a row written in tenant `default`
- **THEN** the response is `404`

### Requirement: Readiness requires the current schema

The pipeline's and the ingestion service's `/readyz` SHALL respond `503` when Postgres lacks a table or column that a later init script adds (`060_audit_cost.sql`, `070_access_audit.sql`), naming the missing objects and the script to apply.

#### Scenario: Unapplied init script makes the service unready

- **WHEN** an existing volume has `opencg.access_audit_log` but no `opencg.audit_log.auth_method` column
- **THEN** the pipeline's `/readyz` responds `503` naming `opencg.audit_log.auth_method` and `070_access_audit.sql`

### Requirement: Keyword retrieval over chunks with English text search

The lexical leg of hybrid retrieval SHALL search only live rows that are not whole-document rows with indexed chunks. It SHALL match a row when the row's English-configured, title-weighted text-search vector matches **any** of the query's lexemes, each used exactly as the English configuration produced it, or when the trigram fallback matches.

When `retrieval.basics.lexical_chunks_only` or `retrieval.basics.english_fts` is off, the leg MUST behave as before for that aspect.

#### Scenario: Whole-document rows are not returned

- **WHEN** a file's text matches the query and its chunks are indexed
- **THEN** the lexical leg may return the file's chunks
- **AND** it never returns the file's whole-document row

#### Scenario: Stemmed match

- **WHEN** the query is "mortgage rates" and a chunk contains "mortgage rate" but not "rates"
- **THEN** the lexical leg returns that chunk

#### Scenario: Any term matches

- **WHEN** the query is a full question of twelve words and a chunk contains four of its terms
- **THEN** the lexical leg returns that chunk

#### Scenario: URL and path lexemes match as they are

- **WHEN** the query is `https://example.com/a/b?key=foo` and a chunk contains that URL
- **THEN** the lexical leg returns that chunk through full-text search

### Requirement: Keyword search indexes

The English text-search vector MUST be the stored column `opencg.entity.search_tsv`, created by `080_retrieval_fts.sql`. `/readyz` MUST report that script as missing when the column is absent. The trigram fallback MUST test the bare `body` and `title` columns, so their trigram indexes apply.

#### Scenario: One index scan per condition

- **WHEN** Postgres plans the keyword query on a large tenant
- **THEN** the plan can combine `entity_search_tsv_ix`, `entity_body_trgm_ix` and `entity_title_trgm_ix` without a sequential scan

#### Scenario: Old volume

- **WHEN** the pipeline starts against a database without `opencg.entity.search_tsv`
- **THEN** `/readyz` is not ready and names `080_retrieval_fts.sql`

### Requirement: Keyword ranking by distinct terms

With `retrieval.basics.english_fts` on, the lexical leg SHALL rank matches first by the number of distinct query lexemes they contain, then by `ts_rank_cd`, with the title weighted above the body. Repeating one query term MUST NOT rank a row above a row containing more distinct query terms.

#### Scenario: More terms rank higher

- **WHEN** the query is a full question of twelve words, one chunk contains four of its terms and another contains six
- **THEN** the chunk with six terms ranks above the other, all else equal

#### Scenario: Repeating a term does not beat a second term

- **WHEN** the query is "returned cheque fee", one chunk's body is "fee fee fee fee" and another's is "the fee for a returned cheque"
- **THEN** the second chunk ranks above the first

### Requirement: Retrieval filters

`/retrieve` SHALL apply `filters` to both legs before ranking. The accepted keys are `source` and `classification`, each a string or a list of strings. Any other key, or a value of another type, MUST be rejected with HTTP 422 and `code = "invalid_arguments"` before any retrieval runs. Filters only narrow the search; entitlement still applies to every candidate.

#### Scenario: Classification filter

- **WHEN** a caller retrieves with `filters = {"classification": "public"}`
- **THEN** every returned fragment has classification `public`

#### Scenario: Filter cannot widen access

- **WHEN** a principal without the `legal` role retrieves with `filters = {"classification": "confidential:legal"}`
- **THEN** no fragment is returned
- **AND** the audit row records the denied candidates

#### Scenario: Unknown filter key

- **WHEN** a caller retrieves with `filters = {"owner": "x"}`
- **THEN** the response is 422 with `code = "invalid_arguments"`
- **AND** no embedding call is made

### Requirement: Query embedding profile

When `retrieval.basics.query_prefix` is on, the dense leg SHALL embed `embeddings.profile.query_prefix` followed by the query, and the admin vector search endpoint SHALL embed its query the same way.

#### Scenario: Prefixed query

- **WHEN** the profile is `nomic-v1` and the query is "NSF fee"
- **THEN** the embedding request's input is `search_query: NSF fee`

### Requirement: Embedding profile mismatch count

Whatever `retrieval.basics.query_prefix` says, the dense leg SHALL count dense hits whose payload `embed_profile` is missing or differs from `embeddings.profile.name`, or whose `embed_profile_fingerprint` differs from the fingerprint of the configured document prefix and template. It SHALL record the count as the span attribute `profile_mismatch`, and increment `opencg_retrieval_profile_mismatch_total` by it. A non-zero count MUST NOT fail the request.

#### Scenario: Half re-embedded index

- **WHEN** three of the dense hits were embedded under an older profile
- **THEN** the `pipeline.hybrid_retrieval` span records `profile_mismatch = 3`
- **AND** the request succeeds

#### Scenario: Template edited under the same name

- **WHEN** the document template is edited, the profile name is kept, and the index has not been re-embedded
- **THEN** every dense hit embedded before the edit counts towards `profile_mismatch`
