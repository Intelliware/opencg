# Architecture

This page explains how openCG is built: the retrieval pipeline, the services and stores, the data model, and the rules the system enforces. Read it to understand the design or before changing it. To run the stack, see [`OPERATIONS.md`](./OPERATIONS.md); for every endpoint, see [`API.md`](./API.md).

## The reference architecture

openCG was designed against a layered reference architecture for enterprise context engineering: the idea that an AI tool needs more than a vector database, and that each layer between your sources and the model should have its own contract, telemetry and owner. The diagram shows the layers; the table says which openCG component implements each one, and whether it is built yet.

```mermaid
flowchart TB
  src["Sources and ingestion"]
  stores["Catalogue, vectors and graph"]
  idn["Identity"]
  ret["Retrieval, entitlement and assembly"]
  aud["Audit"]
  mdl["Model providers"]
  obs["Observability"]
  mcp["MCP surface"]
  enr["Background enrichment"]
  ai["AI tools"]
  src --> stores
  enr --> stores
  stores --> ret
  idn --> ret
  ret --> aud
  ret --> mcp
  mcp --> ai
  mdl -.-> src
  mdl -.-> ret
  obs -.-> src
  obs -.-> ret
  obs -.-> mcp
```

| Layer | What it is for | In openCG | State |
|---|---|---|---|
| Sources and ingestion | Pull documents from where they live and cut them into chunks with metadata | The ingestion service and its connectors; Git, custom API and web are built, more are on the roadmap | Built: Git, custom API, web. Planned: [`ROADMAP.md`](../ROADMAP.md#add-sharepoint-connector) |
| Catalogue, vectors and graph | Store what was ingested so it can be searched and reasoned over | Postgres (catalogue and full text), Apache AGE (graph) and Qdrant (vectors) | Built |
| Identity | Say who is asking | OIDC access tokens, or a stub identity in `none` mode | Built |
| Retrieval, entitlement and assembly | Find relevant passages, remove what the caller may not see, fit the rest to a token budget | The pipeline service's stages, with OPA deciding entitlement; the intent stage is not built | Built. Planned: [`ROADMAP.md`](../ROADMAP.md#add-intent-classifier) |
| Audit | Record what was returned and why | The append-only audit log in Postgres | Built |
| Model providers | Supply embeddings, chat and reranking from interchangeable servers | Ollama, an OpenAI-compatible server and a rerank API; see [`MODEL_PROVIDERS.md`](./MODEL_PROVIDERS.md) | Built |
| Observability | Show what each stage did, how long it took and what it cost | OpenTelemetry in every service; Prometheus, Tempo and Grafana in an opt-in overlay | Built |
| MCP surface | Give any AI tool one standard way in | The MCP server | Built |
| Background enrichment | Keep the graph and metadata fresh without a new ingest | The enrichment worker; see [Background enrichment](#background-enrichment) | Built |
| Cache and event streams | Speed up repeat work and carry events between services | Valkey holds admin UI sessions, answer and agent sandbox limits, and the ingest event stream the enrichment worker reads; there is no cache | Stream built. Cache not planned: nothing yet needs it, and it adds an operational burden |

## The retrieval pipeline

Every request from an AI tool runs the same stages in order. Each stage answers one question, and each is independently testable, observable and replaceable.

| Stage | Question it answers | In openCG today |
|---|---|---|
| Identity | Who is asking? | The OIDC access token in `oidc` mode, or the stub identity in `none` mode |
| Intent (optional) | How to search? | Off by default. A short chat-model call picks one of five labels for the question, and configuration turns the label into search weights. If it fails, the question is searched as usual |
| Hybrid retrieval | What is relevant? | Dense search in Qdrant and English full-text search over chunks in Postgres, run in parallel and fused by reciprocal rank fusion. It fetches three times `top_k` candidates, up to 200, so the next stage can replace the ones it removes |
| Supersession | Which version is current? | Candidates from a document that a newer live version replaces are moved after the current ones, then left out after entitlement, unless the request asks for history. Documents declare their versions in front matter |
| Entitle | What may they see? | One OPA call decides every candidate, based on its classification and the caller's roles. Denied candidates are removed and the first `top_k` allowed ones are kept, so a caller with less access still gets a full set where one exists |
| Rerank (optional) | Which passages answer best? | A local cross-encoder scores the question against up to `top_k` or 20 allowed candidates, whichever is larger, and keeps the best `top_k`. If it fails, the original order stands |
| Compress (optional) | How to fit more? | Drops candidates that repeat a higher-ranked one, then whole candidates that don't fit the budget; it shortens text only when nothing whole fits |
| Assemble | What fits? | The highest-ranked allowed fragments that fit the token budget |
| Coverage | Do they answer it? | Off by default. Which words of the question the returned fragments contain, and how close the best one is, with advice for the model. No model call |
| Routing | Would a database answer it? | Off by default. When coverage is weak and the question asks for a figure, and OPA allows it, names a configured structured-data MCP server or asks it as the caller. No model call |
| Audit | What happened? | One append-only audit row with every candidate's decision, the policy revision, tokens and cost |

Rerank and compress are off by default (see [`OPERATIONS.md`](./OPERATIONS.md#reranking-and-compression)). With rerank on, the entitle stage keeps the reranker's larger pool rather than `top_k`. The reranker only reads candidates access control allowed. Intent classification, off by default, runs before retrieval and only changes how the two searches are weighted; see [`OPERATIONS.md`](./OPERATIONS.md#intent-classification).

## Services and stores

```mermaid
flowchart LR
  subgraph clients["Clients"]
    direction TB
    ai["AI tools: Claude Code, Claude Desktop, Cursor, claude.ai, agents"]
    browser["Browser: admin UI"]
  end
  mcp["MCP server (TypeScript, :8181)"]
  ui["Admin UI (Next.js, :3000)"]
  subgraph private["Loopback or private network"]
    direction TB
    pipe["Pipeline (FastAPI, :8000)"]
    ing["Ingestion (FastAPI + CLI, :8100)"]
    pg[("Postgres + Apache AGE: catalogue, graph, audit")]
    qd[("Qdrant: vectors")]
    vk[("Valkey: cache, sessions")]
    ol["Ollama: embeddings"]
    opa["OPA: policy"]
    proj["Projector (FastAPI, no host port)"]
  end
  idp["OIDC issuer: bundled Keycloak or your own"]
  chat["Chat model: Ollama Cloud (graph extraction, understandings)"]
  src[("Git repositories")]
  ai --> mcp
  browser --> ui
  mcp --> pipe
  ui --> pipe
  pipe --> pg
  pipe --> qd
  pipe --> ol
  pipe --> opa
  pipe -- "vectors only" --> proj
  pipe -- "proxy runs" --> ing
  ing --> pg
  ing --> qd
  ing --> ol
  ing --> chat
  ing -- "clone" --> src
  mcp -.-> idp
  ui -.-> idp
  pipe -.-> idp
```

| Component | Technology | Role | Default host port |
|---|---|---|---|
| MCP server | TypeScript, `@modelcontextprotocol/sdk` | Exposes openCG's tools over stdio or Streamable HTTP (`/mcp`) | 8181 |
| Pipeline | Python 3.12, FastAPI, asyncpg | Retrieval, admin APIs, graph APIs, proxy to ingestion | 8000 |
| Ingestion | Python 3.12, FastAPI, Click CLI | Clone, chunk, embed and store sources; extract the knowledge graph | 8100 |
| Projector | Python 3.12, FastAPI, UMAP | Turns a set of vectors into 2D coordinates for the map on `/vectors`; receives numbers only, holds no data | none (compose-internal) |
| Admin UI | Next.js 16, React 19 | Inspect queries, vectors, entities, ingestion and the graph | 3000 |
| Postgres + Apache AGE | PostgreSQL 16 | Catalogue, audit logs, knowledge graph | 5432 |
| Qdrant | Qdrant | Vector store | 6333 |
| Valkey | Valkey | Admin UI sessions; cache (unused so far) | 6379 |
| Ollama | Ollama | Local embeddings (`nomic-embed-text`) | 11435 |
| OPA | Open Policy Agent | Entitlement and action decisions | 8281 (debugging only) |
| Keycloak | Keycloak | Bundled OIDC issuer, `oidc` mode only | 8380 |
| OTel Collector | OpenTelemetry | Receives traces from every service | 4318 |

Every port binds to `127.0.0.1` by default and can be moved in `.env`. See [`OPERATIONS.md`](./OPERATIONS.md#network-exposure-and-host-ports).

**The projector.** The map view of a vector search needs the hits' vectors laid out in two dimensions. The pipeline keeps only the hits the caller may read, fetches their vectors and sends the projector those numbers and nothing else: no IDs, titles, text or identity. The projector therefore holds nothing an access decision protects, takes no secrets and has no `env_file`. If it's down, only the map fails.

**Trust boundary.** In `oidc` mode every service checks the caller's access token on every route except health and metrics, and OPA authorises each action. In `none` mode nothing is authenticated, so the services refuse to start on a non-loopback bind address. Postgres, Qdrant, Valkey and Ollama have no openCG authentication; keep them on loopback or a private network.

## Stack

| Concern | Choice |
|---|---|
| Monorepo | `pnpm` + `uv` workspaces |
| MCP server | TypeScript (`@modelcontextprotocol/sdk`) |
| Pipeline, ingestion, workers | Python 3.12 (FastAPI, asyncpg, httpx) |
| Vector store | Qdrant (dense and lexical fusion) |
| Catalogue, audit, graph | PostgreSQL 16 + Apache AGE |
| Cache, admin UI sessions | Valkey |
| Identity, policy | Any OIDC provider (bundled Keycloak `26.8.1` for local use); OPA `1.21.4` for entitlement and action decisions |
| Embeddings | Ollama (`nomic-embed-text`, compose-internal), or any OpenAI-compatible server |
| Chat, extraction, understandings | Ollama Cloud (`gemma4:31b` default), or any OpenAI-compatible server |
| Admin UI | Next.js 16 (App Router, React 19) + Storybook |
| Observability | OpenTelemetry → Collector → Tempo, Prometheus, Grafana (opt-in: `make up-obs`); `/metrics` on every service |
| Tests | pytest, vitest, Playwright (admin UI end-to-end), a deterministic smoke script |
| Deployment | Docker Compose (`dev` profile; smoke and e2e overlays for tests) |
| CI | GitHub Actions: `static`, `dependency-review`, full-stack `stack`, `observability`; Dependabot |

## Ingestion

A **connector** is the code that reads one kind of source, such as git. Every connector implements the same small interface, and one shared runner drives it, so a new connector doesn't reimplement chunking, embedding, scheduling or status. The runner asks the connector what changed since its saved position, fetches each changed item, chooses a chunker for it, writes it to the catalogue and Qdrant, tombstones what the source reports deleted, and saves the new position.

```mermaid
flowchart LR
    S[Scheduler or CLI] --> R[Runner]
    R -->|list_changes, fetch| C[Connector]
    C --> R
    R --> I[Chunk, embed, write]
    R --> T[Tombstone reported deletions]
    R --> P[(connector_state)]
```

A **configured source** is a named source in `opencg.yaml` with its connector, classification and optional schedule; its position lives in `opencg.connector_state`. A one-off run (the admin UI's "Run now", `make ingest-git`) uses the same runner and keeps no position. How to configure sources is in [`OPERATIONS.md`](./OPERATIONS.md#configured-sources-and-schedules).

Three connectors ship. The `custom-api` connector reads one JSON response from a configured URL, picks out records with JSONPath and turns each into a text document. The `web` connector crawls an allow-listed part of a website: it obeys robots.txt, `nofollow` and `noindex`, identifies each page by its canonical URL and sends every page to the paragraph chunker. Both fetch through one guard that refuses loopback, link-local, metadata and (unless allow-listed) private addresses, pins each connection to the address it checked, and caps time and size. How to set them up is in [`OPERATIONS.md`](./OPERATIONS.md#custom-api-sources) and [`OPERATIONS.md`](./OPERATIONS.md#crawling-web-pages).

The `git` connector clones a repository and splits it two ways:

- **Code files** become one chunk per AST symbol (class, function or method), using [graphifyy](https://github.com/safishamsi/graphify). The same pass writes a deterministic code graph (`calls`, `imports`, `uses`) as confirmed edges.
- **Text files** become paragraph chunks. Each chunk records the Markdown headings it sits under. A Markdown document's title comes from its front-matter `title` or its first `# ` heading.
- **Embedding.** Each chunk is embedded with its document title and heading path in front, and with the embedding model's document prefix (`search_document: ` for `nomic-embed-text`); queries get the query prefix. The stored text is the chunk alone. The wrapping is the **embedding profile** (`embeddings.profile` in `opencg.yaml`), and each vector records the profile's name and a fingerprint of its document prefix and template.
- **Graph extraction.** After the catalogue and vector writes succeed, a chat model extracts candidate concepts and relationships. The prompt is in [`EXTRACTOR_PROMPT.md`](./EXTRACTOR_PROMPT.md).
- **Understanding.** Once a document and its chunks are written, the same chat model reads the whole document (up to about 6,000 tokens) and writes its understanding: at most 100 words on what it is, what it covers, who it is for and what it relies on. It is skipped when the stored one was written for the same content, model and prompt, and a failure never fails the ingest. Its tokens are counted under the stage `understand`. People rate the understanding on the entity page, which gives the document its quality score.

Each run stamps one classification on everything it ingests: `public`, `internal` (the default) or `confidential:<domain>`. A configured source can instead map labels its connector reports to classifications, and then skips any document whose label isn't mapped.

## Data model

### PostgreSQL 16 + Apache AGE

The init scripts in `infra/postgres/init/` run once, when the Postgres volume is first created, in file order: `010_extensions`, `020_catalog`, `030_audit`, `040_graph`, `050_graph_audit`, `060_audit_cost`, `070_access_audit`, `080_retrieval_fts`, `085_concept_source`, `090_grants`, `095_supersession_index`, `096_entity_description`, `097_document_understanding`, `100_ontology`, `105_document_links`, `110_connector_state`, `115_audit_search`, `118_audit_replay`, `120_ossie_import`. They start at `010_` so Apache AGE's bundled `00-create-extension-age.sql` runs first. There is no migration framework yet. A schema change means a new numbered file; existing volumes need `make down-v` or `make db-apply SQL=<file>`.

Extensions: `age`, `pg_trgm`, `unaccent`, `uuid-ossp`. An AGE graph named `opencg` holds a `Concept` vertex label and one edge label per vocabulary name. All tables live in the `opencg` schema, and every grant goes to the configured application role (`OPENCG__POSTGRES__USER`).

**`opencg.entity`** is the catalogue: one row per document (parent) and per chunk.

| Column | Type | Notes |
|---|---|---|
| `entity_id` | `uuid` PK | Stable: derived from tenant and `source_uri` (chunks from the parent and chunk or symbol ID) |
| `tenant` · `source` · `source_uri` | `text` not null | Unique together (`entity_source_uri_uq`); chunk URIs carry `#chunk=N` or `#symbol=<id>` |
| `source_revision` | `text` | For example the git commit |
| `parent_entity_id` | `uuid` → `entity`, on delete cascade | Null for documents |
| `title` · `body` | `text` (`body` not null) | Raw text, kept for replay and the admin UI |
| `content_hash` | `text` not null | |
| `classification` | `text`, default `internal` | Checked by OPA at retrieval |
| `owner` | `text` | The `owner` the document declares in its front matter, on the document and its chunks; null without one |
| `description` | `text` | One plain line, at most 300 characters: the document's front-matter `summary`, its first prose paragraph, or a code file's docstring or leading comment (a chunk's comes from its own text), or an admin's edit. No index; not searched or embedded |
| `understanding` | `text` | Documents only: a model's reading of the document in at most 100 words, written at ingest; null on chunks and before generation |
| `understanding_meta` | `jsonb` | How it was written: `model`, `provider`, `prompt_version`, `content_hash`, `understanding_hash` (SHA-256 of the text), `generated_at`, `tokens_in`, `tokens_out`, `input_truncated`, `clipped`, and `last_error` after a failed attempt |
| `quality_score` · `quality_rating_count` | `numeric(3,2)` · `integer` default 0 | The mean of each rater's latest score on the current understanding, and their number; null and 0 until rated |
| `metadata` | `jsonb`, default `{}` | See the keys below |
| `freshness_state` | `text`, default `fresh` | `fresh`, `stale` or `unknown` |
| `created_at` · `updated_at` · `ingested_at` · `last_verified_at` | `timestamptz` | |
| `tombstoned_at` | `timestamptz` | Soft delete; cleared by re-ingest |

Indexes: `(tenant, classification)`, `(tenant, freshness_state)`, trigram GIN on `body` and `title`, full-text GIN on `title || body` (the lexical retrieval leg), and a GIN index on document rows' `metadata` (`entity_document_metadata_ix`, for the supersession lookup).

Common `metadata` keys:

- `path`, `ext`, `size`: the file the row came from; chunks also carry `chunk_index`, `heading_path` or `symbol_id`.
- `description_source`: where the description came from (`front_matter`, `first_paragraph`, `docstring`, `comment`, or `edited` after an admin's edit); absent when there is none.
- `description_derived`: the document's own text, kept beside an edited description so a reset needs no re-ingest. While a description is edited, `description_derived_source`, `description_edited_by` and `description_edited_at` are set too.
- `doc_id`, `version`, `effective`, `supersedes`, `superseded_by` (Markdown documents only): the version links the front matter declares, which retrieval reads to leave superseded versions out; invalid values are left out.
- `front_matter` (documents only): the declared `id`, `doc_type`, `division`, `version`, `effective`, `review`, `related`, `refers_to`, `supersedes`, `superseded_by`, `policies`, `systems`, `products` and `committees`. Each value is a short string or a flat list of them, and the whole object is at most 4 KB. A front-matter `classification` is never stored: the run's classification is the only one.

**`opencg.entity_edit_log`** records every description edit and reset: `edit_id`, `tenant`, `entity_id`, `field`, `old_value`, `new_value`, `principal_id`, `correlation_id`, `created_at`. It is written in the same transaction as the entity update, and the trigger `entity_edit_log_no_modify` rejects every `UPDATE` and `DELETE` (`TRUNCATE` too).

**`opencg.understanding_rating`** keeps every rating of a document's understanding: `rating_id`, `tenant`, `entity_id`, `understanding_hash` (the SHA-256 of the exact text rated), `principal_id`, `score` (1 to 5), `comment` (at most 500 characters), `correlation_id`, `created_at`. A rating and the recomputed `quality_score` share one transaction, under a lock on the entity row. When the understanding is regenerated with different text, the score restarts from ratings of the new text; older rows stay. The trigger `understanding_rating_no_modify` rejects every `UPDATE` and `DELETE` (`TRUNCATE` too). An index on `(tenant, quality_score DESC NULLS LAST)` over documents serves the quality sort.

**`opencg.audit_log`** has one row per retrieval. It is range-partitioned by UTC week on `created_at` (`opencg.audit_log_pYYYYMMDD`, Monday 00:00 UTC to next Monday 00:00 UTC), with `audit_log_default` as a fallback. `130_audit_partitions.sql` defines `opencg.ensure_audit_partitions(weeks_ahead)` (called at init and periodically by the pipeline under a transaction-scoped advisory lock) and the read-only `opencg.audit_partitions(retention_days)` report used by the retention procedure in [`OPERATIONS.md`](./OPERATIONS.md#retention-of-the-retrieval-audit-log). The primary key is `(id, created_at)`.

- **Columns:** `correlation_id`, `tenant`, `principal`, `roles text[]`, `tool`, `query`, `intent_plan`, `retriever_versions`, `model_versions` (`jsonb`), `vector_collection`, `vector_snapshot_id`, `candidate_ids uuid[]`, `candidate_decisions jsonb`, `final_entity_ids uuid[]`, `final_context_hash`, `tokens_in`, `tokens_out`, `latency_ms`, `outcome` (`ok` or `error`), `error_code`, `legal_hold boolean`, `auth_method`, and the cost columns.
- **Immutability:** the trigger `audit_log_no_update` rejects every `DELETE`, and every `UPDATE` except setting `legal_hold`, which can never be cleared once set. `POST /audit/{id}/legal-hold` is the only code that sets it.
- **Indexes:** `correlation_id`; `(principal, created_at desc)`; `(tenant, created_at desc)`; GIN on `candidate_ids` (`115_audit_search`, for the audit search entity filter).

**`opencg.context_text`** stores returned fragment bodies once per tenant and text hash. The pipeline inserts them in the same transaction as the original retrieval audit row. That row stores each entity's original title, source, URI and classification in an internal column used only for replay.

**`opencg.audit_replay_log`** records each completed replay with its audit row ID, actor, mode and outcome. The replay entry and the access audit entry share a transaction. Both replay tables reject updates, deletes and truncation. See [Replaying a retrieval](./OPERATIONS.md#replaying-a-retrieval).

**`opencg.access_audit_log`** records every denied request and every allowed state-changing action. See [`OPERATIONS.md`](./OPERATIONS.md#access-audit-log).

**`opencg.connector_state`** holds one row per tenant and configured source, updated after each of its runs. It is mutable state, not an audit record, and never holds a secret.

| Column | Type | Notes |
|---|---|---|
| `tenant` · `source_name` | `text` | Primary key together |
| `connector` | `text` not null | For example `git` |
| `cursor` | `text` | The connector's saved position, for example the last commit ingested |
| `settings_fingerprint` | `text` | A hash of the source's settings; a change forces a full run |
| `last_run_at` · `last_success_at` | `timestamptz` | When the last run, and the last successful run, finished |
| `last_status` · `last_error` | `text` | `succeeded` or `failed`, and the error with secrets and options redacted |
| `last_embed_errors` · `consecutive_failures` | `integer`, default 0 | Failed embeddings in the last run; failures in a row |
| `updated_at` | `timestamptz` | |

**`opencg.relationship_vocab`** holds the relationship types. Columns: `name` PK (`^[a-z][a-z0-9_]*$`), `description`, `inverse`, `directed`, `deprecated_at`, `created_at`. These are seeded:

- semantic: `depends_on`, `defined_in`, `supersedes`, `mentions`, `related_to` (undirected), `causes`, `derived_from`;
- code: `calls`, `imports`, `uses`;
- domain to code: `implemented_by` and its inverse `implements`;
- semantic models: `references`, from a dataset to the dataset its key identifies.

**`opencg.concept`** holds the graph nodes.

- **Columns:** `concept_id` PK, `tenant`, `name`, `dedupe_key` (unique per tenant), `description`, `aliases text[]`, `state`, `confidence`, `extractor_version`, `symbol_id`, `symbol_kind`, `source_entity_id`, `owner_name`, `owner_description`, `owner_aliases text[]`, `kind_id` (→ `concept_kind`), `kind_provenance_id` (→ `graph_provenance`, the row that set the kind), `iri`, `created_at`, `updated_at`, `tombstoned_at`.
- **Merged and owner fields:** `name`, `description` and `aliases` merge what every document said, so the API never returns them directly (see [Who sees which graph items](#who-sees-which-graph-items)). The `owner_*` columns hold values a reviewer set by hand, which every caller who can see the concept gets.
- **States:** `candidate`, `confirmed` or `tombstoned`.
- **Indexes:** `(tenant, state)`; `(tenant, symbol_id)` where set; `(tenant, kind_id)`.

**`opencg.relationship_edge`** holds the graph edges.

- **Columns:** `edge_id` PK, `tenant`, `type` (→ `relationship_vocab.name`), `from_concept_id`, `to_concept_id` (→ `concept`), `state` (the same three values), `confidence`, `extractor_version`, `created_at`, `updated_at`, `tombstoned_at`.
- **Constraints:** `(tenant, from, type, to)` is unique.
- **Indexes:** `(state, confidence desc)`, `from_concept_id`, `to_concept_id`.

**`opencg.relationship_evidence`** records which chunks support an edge. Columns: `evidence_id` bigserial PK, `edge_id` (→ `relationship_edge`, on delete cascade), `entity_id` (→ `entity`), `span`, `extractor_version`, `confidence`, `entity_content_hash`, `entity_classification`, `role` (`symbol` or `concept` on name-matched `implemented_by` edges, otherwise null), `created_at`. Indexes: `edge_id`, `entity_id`.

**`opencg.concept_source`** records what each document said about a concept: one row per concept and entity.

- **Columns:** `tenant`, `concept_id` (→ `concept`, on delete cascade), `entity_id` (→ `entity`), `name`, `description`, `aliases text[]`, `symbol_id`, `symbol_kind`, `extractor_version`, `entity_content_hash`, `entity_classification`, `first_seen_at`, `last_seen_at`.
- **Keys:** primary key `(concept_id, entity_id)`; index on `entity_id`.

**`opencg.entity_graph_state`** records the last graph extraction of each entity, even one that found nothing. Columns: `entity_id` PK (→ `entity`), `content_hash`, `classification`, `writer` (`text`, `code` or `ossie`), `extractor_version`, `recorded_at`. `re-extract` skips a chunk whose record matches its current text, classification and extractor version.

**Revision binding.** `concept_source` and `relationship_evidence` rows store the entity's `content_hash` and `classification` when they were written. A row counts only while both still match the entity. Re-ingesting a document with new text or a new classification also deletes its rows and its `entity_graph_state` record, and extraction writes fresh ones.

**`opencg.document_link`** holds the links documents declare: one row per link.

- **Columns:** `link_id` PK, `tenant`, `source_entity_id` (the declaring document, → `entity`, on delete cascade), `link_type` (`refers_to`, `related_to` or `links_to`), `target_kind` (`doc_id` or `uri`), `target_ref`, `declared_in` (`front_matter:<key>` or `markdown`), `source_revision`, `source_content_hash`, `created_at`.
- **What it stores:** the reference as written, not the target's ID. A read resolves it against live documents, so a link appears as soon as its target is ingested, in any order.
- **Keys:** unique `(source_entity_id, link_type, target_kind, target_ref)`; index `(tenant, target_kind, target_ref)`. `entity_doc_id_ix` indexes documents by front-matter `id` (`metadata->>'doc_id'`).

**`opencg.graph_audit_log`** records every graph state change.

- **Columns:** `id`, `created_at`, `actor`, `tenant`, `target_kind` (`concept`, `edge`, `vocab`, `kind`, `link` or `document_link`), `target_id`, `from_state`, `to_state`, `reason`, `before` and `after` (`jsonb`).
- **Immutability:** the trigger `graph_audit_log_no_modify` rejects every `UPDATE` and `DELETE`.
- **Indexes:** `(target_id, created_at desc)`, `(actor, created_at desc)`, `(tenant, created_at desc)`.

The ontology tables follow. [The domain ontology](#the-domain-ontology) explains how they fit together.

**`opencg.concept_kind`** holds the kinds concepts are sorted into.

- **Columns:** `kind_id` PK, `tenant`, `dedupe_key` (unique per tenant), `parent_kind_id` (→ `concept_kind`), `iri`, `origin` (`induced`, `code`, `manual`, `imported` or `ossie`), `state` (`candidate`, `confirmed` or `tombstoned`), `kind_embedding real[]`, `created_at`, `updated_at`, `tombstoned_at`.
- **Seeded:** the confirmed `Code` kind and its children `Module`, `Class`, `Function` and `Method`. Code concepts get these from their symbol kind. The first semantic-model import in a tenant creates `Semantic model` and its children `Semantic dataset`, `Semantic field` and `Semantic metric` (origin `ossie`).

**`opencg.kind_label`** holds a kind's text, one row per value, so each value can carry its own origin and visibility.

- **Columns:** `label_id` PK, `tenant`, `kind_id` (→ `concept_kind`), `field` (`name`, `alias` or `definition`), `value`, `dedupe_key`, `state` (`candidate`, `confirmed` or `rejected`), `origin`, `provenance_id` (→ `graph_provenance`), `created_at`, `updated_at`.
- **Constraints:** one live `name` and at most one live `definition` per kind.

**`opencg.graph_provenance`** is the lineage log: one row per activity that created or changed a graph element.

- **Columns:** `provenance_id` bigserial PK, `tenant`, `target_kind` (`concept`, `kind`, `kind_label`, `edge` or `link`), `target_id`, `activity` (`extraction`, `code_extraction`, `kind_induction`, `classification`, `name_match`, `merge`, `edit`, `backfill` or `import`), `activity_id`, `agent` (for example `model:ollama-cloud/gemma4:31b@text-extractor/v2` or `principal:alice`), `detail jsonb`, `at`.
- **Immutability:** triggers reject every `UPDATE`, `DELETE` and `TRUNCATE`, here and on the inputs table.

**`opencg.graph_provenance_input`** lists what each lineage row used: either a catalogue entity or another graph element.

- **Columns:** `input_id` bigserial PK, `provenance_id` (→ `graph_provenance`), `role` (`derived_from` or `used`), then a snapshot of the entity as it stood (`entity_id`, `source`, `source_uri`, `source_revision`, `content_hash`, `classification`, `title`, `parent_entity_id`) or a reference (`element_kind`, `element_id`).
- **No foreign key** on `entity_id`, so lineage outlives a deleted document.

**`opencg.concept_link_vocab`** holds the link types: `implemented_by`, `documented_in`, `defined_in`, `owned_by` and `mentioned_in`. Columns: `name` PK, `description`, `deprecated_at`, `created_at`.

**`opencg.concept_link`** ties a concept to a catalogue entity or to an outside resource.

- **Columns:** `link_id` PK, `tenant`, `concept_id` (→ `concept`), `link_type` (→ `concept_link_vocab`), `entity_id` (→ `entity`) or `target_iri` (exactly one), `label`, `origin` (`manual`, `extraction` or `import`), `state`, `confidence`, `created_at`, `updated_at`, `tombstoned_at`.
- **Constraints:** one link per concept, type and target.

**`opencg.concept_link_evidence`** records which chunks proposed an extracted link. Columns: `evidence_id` bigserial PK, `link_id` (→ `concept_link`, on delete cascade), `entity_id`, `entity_content_hash`, `entity_classification`, `created_at`; unique `(link_id, entity_id)`.

### Qdrant

There is one collection per connector, named `<collection_prefix><connector>` (default `default__git` and `default__web`), with `vector_size` 768 and cosine distance (set in `opencg.yaml`). Point IDs are chunk `entity_id`s.

The payload holds `tenant`, `entity_id`, `parent_entity_id`, `source`, `source_uri` (the parent document's URI), `title`, `text`, `classification`, `chunk_index`, and `symbol_id` for code chunks. Postgres remains the source of truth: tombstones are applied at query time. A tombstone from the admin API leaves its point in place; a re-ingest deletes the points of chunks whose content left the source.

### Valkey

Valkey holds admin UI sessions in `oidc` mode. Its cache role is provisioned but not used yet.

## Background enrichment

Ingest finishes quickly and does only the work a document needs to be searchable. A separate `enrichment-worker` service does the slower follow-up work. Ingestion adds a `document_created` or `document_updated` event to a Valkey stream whenever a document is new or its content changed, and nothing for an unchanged re-ingest. The worker reads the stream, runs a freshness sweep every hour, and, when you turn it on, asks the chat model for relationships between concepts that sit in different sections of one changed document.

```mermaid
flowchart LR
  ING[Ingestion] -->|new or changed document| S[(Valkey stream)]
  S --> W[Enrichment worker]
  W -->|hourly| F[Freshness sweep]
  W -->|per changed document| R[Relationship inference]
  F --> E[(opencg.entity freshness_state)]
  R --> G[(Candidate edges and evidence)]
  W --> T[(enrichment_job_state, enrichment_schedule)]
```

Two small tables keep the worker honest. `enrichment_job_state` records the content hash each job last processed, so a duplicate event or the nightly pass costs one read. `enrichment_schedule` records when each schedule last ran, so a restart neither repeats nor skips one.

## Usage feedback

A person or agent can rate a retrieval. The pipeline checks the rating against that person's own retrieval audit row, so only fragments they were given can be rated, and appends one row per fragment to `opencg.usage_feedback`. The enrichment worker turns the log into one score per document, `opencg.usage_score`, and retrieval can use it to reorder fragments the caller may already read. The boost is off by default.

```mermaid
flowchart LR
  U[Person or agent] -->|submit_feedback| P[Pipeline /feedback]
  P -->|own retrieval only| A[(audit_log)]
  P --> F[(usage_feedback, append-only)]
  F --> W[Enrichment worker, every 15 minutes]
  W --> S[(usage_score)]
  S -.->|optional boost, entitled candidates only| R[Retrieval]
```

## Business rules

- **Retrieval.** The dense and lexical legs run in parallel and are fused by reciprocal rank fusion. One OPA call decides every candidate: `public` and `internal` need `reader` or `admin`; `confidential:<domain>` needs the `<domain>` role; anything else is denied. Denied candidates are removed before the token budget, and assembly keeps what fits.
- **Superseded versions.** Document S supersedes document D when D's front matter names S in `superseded_by`, or S's names D in `supersedes`, by front-matter `id`. Both must be live documents with the same tenant, source, repository and classification, and the two must not claim each other. A superseded version is left out of retrieval, recorded in the audit row as `drop` with reason `superseded`, unless the request sets `include_superseded`. A reference to a document that isn't live is ignored.
- **Audit on every retrieval.** Each retrieval writes one audit row recording every candidate's decision and the policy revision.
- **Tombstones** are soft and idempotent, and the original timestamp is kept. A tombstoned entity is excluded from both retrieval legs and from vector search. Re-ingesting the source clears the tombstone. An admin tombstone does not cascade to chunks and keeps the Qdrant point.
- **Removed source content is tombstoned.** After a complete git run (every file processed, no limit reached), each live entity under the repository's `git://<repo-name>/` prefix that the run did not write is tombstoned, chunks first, with one access audit row each, and its chunks' vector points are deleted. Failed or truncated runs, unreadable files and rows written after the run started are never tombstoned.
- **Ingestion is idempotent.** Stable `uuid5` IDs mean re-ingesting unchanged content updates rows in place instead of duplicating them.
- **Graph states.** Code relationships from graphifyy are written `confirmed`. Relationships extracted from text stay `candidate` until an operator promotes them. Those below `OPENCG__PROVIDERS__EXTRACTION__MIN_CONFIDENCE` (0.6) or with an unknown type are dropped.
- **Graph entitlement.** Graph routes show each caller only concepts and edges backed by documents that caller may read; see the next section.
- **Declared links.** Ingestion records the links each Markdown document declares: front-matter `refers_to` and `related` (by the target's front-matter `id`) and relative Markdown links. They are confirmed as written, with no review, and replaced on every re-ingest; each addition and withdrawal writes a `graph_audit_log` row. A link counts only while its document's text is the text it was read from. An `id` held by two live documents resolves to neither, so a copied `id` can break a link but never redirect it.
- **Extraction is best-effort.** Extractor failures are logged and counted, and never fail an ingest.
- **Audit logs are append-only.** Database triggers enforce it; corrections are new rows.
- **Token accounting.** Every model call records its tokens on its OTel span and in `opencg_tokens_total`.
- **"Run now" URL guard.** URLs must be `https`, `ssh`, `git` or `user@host:path`, and must resolve to public addresses unless listed in `OPENCG__INGESTION__GIT__ALLOWED_HOSTS`. They may not embed a password, start with `-`, or use `ext::` or `file://`. Local paths are allowed only under `OPENCG__INGESTION__GIT__LOCAL_ROOTS`.

## The domain ontology

The graph alone tells you that "Interac e-Transfer" and "Wire" are related. The ontology adds what sort of thing each concept is, where each one is documented or implemented, and which document each fact came from.

```mermaid
flowchart LR
  chunk["Catalogue chunk"] -->|extraction| concept["Concept"]
  concept -->|kind_id| kind["Kind"]
  kind --- label["Kind labels: name, aliases, definition"]
  concept -->|concept_link| target["Document, code or URL"]
  concept -->|implemented_by edge| symbol["Code symbol"]
  lineage["Lineage row"] -.->|cites| chunk
  lineage -.->|describes| concept
  lineage -.->|describes| kind
```

- **Kinds.** After a run creates enough new concepts, a chat model reads a sample of them and proposes kinds such as "Payment rail". openCG reuses an existing kind when the name, an alias or the meaning matches, and sorts the remaining concepts into the kinds it has. Kinds start as candidates; a reviewer confirms, renames, merges or rejects them.
- **Kind-aware extraction.** Each chunk's extraction prompt lists a few of the nearest kinds. In the default `annotate` mode the model may also name a new one; in `strict` mode it can only pick confirmed kinds.
- **Links.** A link ties a concept to a document, a code file or an outside URL, typed by the link vocabulary. Extraction proposes `mentioned_in` links to the document a concept came from, and you add the others by hand.
- **Name-matched edges.** After code extraction, a code symbol whose name equals a domain concept's name or alias gets a candidate `implemented_by` edge from the concept.
- **Lineage.** Every concept, kind, label, edge and link records which activity made or changed it, which agent did it, and the documents it read, as they stood at the time.

The model follows common vocabularies, so you can export it later. A kind is an OWL class and a SKOS concept: `name` is `skos:prefLabel`, aliases are `skos:altLabel`, `definition` is `skos:definition`, and the parent is `rdfs:subClassOf`. A concept's kind is `rdf:type`. Lineage rows follow PROV-O: the element is a `prov:Entity`, the activity a `prov:Activity`, `agent` is `prov:wasAssociatedWith`, and each input is `prov:wasDerivedFrom` (or `prov:used` for a sample a model read).

## Importing a semantic model

If your organisation already describes its data in a semantic model, for example one exported by NVIDIA Auto Ontology, dbt or a BI tool in the Apache Ossie format, you can load it instead of waiting for extraction to rediscover the same terms. The import is deterministic: no model call, and the same document always gives the same graph.

The model document itself becomes one catalogue entity, with source `ossie` and URI `ossie://<model name>`, holding the text exactly as imported. It has no chunks, so retrieval doesn't return it. Every concept, edge, link and lineage row the import writes cites that entity, so a term from the model is visible only to people who may read the model's classification.

| In the model | In the graph |
|---|---|
| A dataset | A concept named after it, of kind `Semantic dataset` |
| A field | A concept named `<dataset>.<field>`, of kind `Semantic field`, with a `defined_in` edge to its dataset |
| A metric | A concept named `<dataset>.<metric>` (or just `<metric>` for one defined across datasets), of kind `Semantic metric`; a `defined_in` edge to its dataset, and a `uses` edge to each field its expression names |
| A relationship | A `references` edge from the dataset that holds the key to the dataset it identifies |
| Every concept | A `defined_in` link to the model's entity, and an `import` lineage row |

- **Names and text.** A concept's description comes from the element's `description`; its display name and AI synonyms become aliases. A term whose name matches an existing concept joins that concept as one more source.
- **States.** Imported concepts and edges are confirmed, and a matching candidate is promoted. A concept, edge or link someone tombstoned stays tombstoned, and a kind someone else set is kept.
- **Re-importing.** The same document, classification and revision again changes nothing. A new version replaces the old one's contribution: terms it no longer declares lose the model as a source and their semantic-model kind, keep their state, and are named in the graph audit log.
- **Kinds.** The four semantic-model kinds are assigned only by the import. Extraction, kind induction and classification never offer them, and never read the model's text.

## The tenant boundary

A deployment serves one or more tenants, and each request runs in exactly one: the caller's, taken from the token's tenant claim (or the deployment tenant in `none` mode). Three layers keep tenants apart, so a mistake in one still leaves the others:

1. **Every query names the tenant.** The catalogue, the graph and the audit tables are always read and written with the caller's tenant in the `WHERE` clause, and Qdrant searches carry a required tenant condition.
2. **The catalogue is checked after the vector search.** Each hit's tenant is read from its catalogue row, never from the vector's payload, and a hit from another tenant is dropped and counted in `opencg_wrong_tenant_hits_total`, which should always read zero.
3. **The policy checks it again.** OPA denies an entity whose tenant is not the caller's, before it looks at roles or classification.

Ingestion takes the tenant as an argument, never from configuration, so a run for one tenant cannot write into another.

## Who sees which graph items

A concept such as "Payments API" can be mentioned by a public runbook and by a confidential legal memo. openCG keeps what each document said about it (`concept_source`) and which documents support each edge (`relationship_evidence`), and builds every graph response from the documents the caller may read. The rule is the same as for retrieval: one OPA `opencg.entitlement` call per request decides every document involved.

- **Concepts.** A concept is visible when at least one current document behind it is readable. Its name, description, aliases and code symbol come only from those documents, plus any value a reviewer set by hand. A reader who only sees the runbook never sees the memo's description or a name that came only from the memo.
- **Edges.** An edge is visible when both its concepts are visible and at least one readable document supports it. Its evidence list and confidence use only those documents.
- **Hidden means missing.** A hidden concept or edge gets the same response as one that doesn't exist, on reads and on writes. Traversal walks only visible items, so a hidden concept never joins two visible ones.
- **Current rows only.** A row written for an older version or classification of its document doesn't count, so a document reclassified to `confidential:legal` stops contributing to readers straight away.
- **Document links.** A link between two documents is shown only to a caller who may read both. A link to or from a document you can't read is simply absent: the response never names that document, its title or its classification, and never says a link was left out.
- **Communities.** A scheduled job groups confirmed concepts that confirmed, evidenced edges link closely (seeded Louvain, so the same graph gives the same groups, with oversized groups split). Each read then shows you the connected pieces of a stored group that you can see: members and edges you can't read are dropped, and a group you see in two pieces is two communities. Two visible concepts joined only through a hidden one therefore share no community for you, while a caller who can read the hidden one sees them together. Names, labels and summaries are built from the documents you can read, and a summary is shown only when every document it used is readable by you.
- **Communities: the residual signal.** The job draws group boundaries over the whole graph, so where a line falls between two concepts you can see can depend on edges you can't. You learn that two linked concepts sit in different communities, never which hidden concept, text or group caused it.
- **No admin bypass.** `admin` reviews the graph but sees confidential concepts only with the matching domain role.

The ontology follows the same rule: everything it adds shows only when the documents it came from are readable.

- **Kinds.** A kind is visible when its name, or one confirmed alias, is visible. A label written by a model is visible only when every document the model read for it is readable; a label set by hand is visible to everyone who sees the kind. Confirming a kind doesn't publish text that came from confidential documents.
- **Kind assignments.** A concept shows its kind only when the kind is visible and the documents that led to the assignment are readable. Otherwise the concept reads as unkinded.
- **Links.** A link is visible when its concept and its target document are visible, and, for an extracted link, when a readable document proposed it.
- **Name-matched edges.** An `implemented_by` edge needs a readable document on both sides: the code file the symbol came from, and the document whose name or alias matched.
- **Lineage.** A lineage row is shown only when every document it cites is readable, both as it was when the row was written and as it is now. A document reclassified to `public` after extraction still withholds rows written while it was confidential. Withheld rows leave no count or marker, and the lineage of a hidden element is a 404.

Lists read a bounded window of matching rows (`OPENCG__GRAPH__LIST_SCAN_LIMIT`) and count only the visible ones, so a search for a confidential codename answers exactly as a search for a word nobody used. The `pipeline.graph_entitle` span records how many documents each decision covered and how long it took.
