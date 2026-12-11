# Architecture

This page explains how openCG is built: the retrieval pipeline, the services and stores, the data model, and the rules the system enforces. Read it to understand the design or before changing it. To run the stack, see [`OPERATIONS.md`](./OPERATIONS.md); for every endpoint, see [`API.md`](./API.md).

## The retrieval pipeline

Every request from an AI tool runs the same stages in order. Each stage answers one question, and each is independently testable, observable and replaceable.

| Stage | Question it answers | In openCG today |
|---|---|---|
| Identity | Who is asking? | The OIDC access token in `oidc` mode, or the stub identity in `none` mode |
| Hybrid retrieval | What is relevant? | Dense search in Qdrant and English full-text search over chunks in Postgres, run in parallel and fused by reciprocal rank fusion. It fetches three times `top_k` candidates, up to 200, so the next stage can replace the ones it removes |
| Entitle | What may they see? | One OPA call decides every candidate, based on its classification and the caller's roles. Denied candidates are removed and the first `top_k` allowed ones are kept, so a caller with less access still gets a full set where one exists |
| Assemble | What fits? | The highest-ranked allowed fragments that fit the token budget |
| Audit | What happened? | One append-only audit row with every candidate's decision, the policy revision, tokens and cost |

Intent classification, reranking and token-budget compression are planned stages; see [`ROADMAP.md`](../ROADMAP.md).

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
  end
  idp["OIDC issuer: bundled Keycloak or your own"]
  chat["Chat model: Ollama Cloud (graph extraction)"]
  src[("Git repositories")]
  ai --> mcp
  browser --> ui
  mcp --> pipe
  ui --> pipe
  pipe --> pg
  pipe --> qd
  pipe --> ol
  pipe --> opa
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
| Admin UI | Next.js 16, React 19 | Inspect queries, vectors, entities, ingestion and the graph | 3000 |
| Postgres + Apache AGE | PostgreSQL 16 | Catalogue, audit logs, knowledge graph | 5432 |
| Qdrant | Qdrant | Vector store | 6333 |
| Valkey | Valkey | Admin UI sessions; cache (unused so far) | 6379 |
| Ollama | Ollama | Local embeddings (`nomic-embed-text`) | 11435 |
| OPA | Open Policy Agent | Entitlement and action decisions | 8281 (debugging only) |
| Keycloak | Keycloak | Bundled OIDC issuer, `oidc` mode only | 8380 |
| OTel Collector | OpenTelemetry | Receives traces from every service | 4318 |

Every port binds to `127.0.0.1` by default and can be moved in `.env`. See [`OPERATIONS.md`](./OPERATIONS.md#network-exposure-and-host-ports).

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
| Embeddings | Ollama (`nomic-embed-text`, compose-internal) |
| Chat, extraction | Ollama Cloud (`gemma4:31b` default) |
| Admin UI | Next.js 16 (App Router, React 19) + Storybook |
| Observability | OpenTelemetry → Collector → Tempo, Prometheus, Grafana (opt-in: `make up-obs`); `/metrics` on every service |
| Tests | pytest, vitest, Playwright (admin UI end-to-end), a deterministic smoke script |
| Deployment | Docker Compose (`dev` profile; smoke and e2e overlays for tests) |
| CI | GitHub Actions: `static`, `dependency-review`, full-stack `stack`, `observability`; Dependabot |

## Ingestion

The `git` connector is the only one so far. It clones a repository and splits it two ways:

- **Code files** become one chunk per AST symbol (class, function or method), using [graphifyy](https://github.com/safishamsi/graphify). The same pass writes a deterministic code graph (`calls`, `imports`, `uses`) as confirmed edges.
- **Text files** become paragraph chunks. Each chunk records the Markdown headings it sits under. A Markdown document's title comes from its front-matter `title` or its first `# ` heading.
- **Embedding.** Each chunk is embedded with its document title and heading path in front, and with the embedding model's document prefix (`search_document: ` for `nomic-embed-text`); queries get the query prefix. The stored text is the chunk alone. The wrapping is the **embedding profile** (`embeddings.profile` in `opencg.yaml`), and each vector records the profile's name and a fingerprint of its document prefix and template.
- **Graph extraction.** After the catalogue and vector writes succeed, a chat model extracts candidate concepts and relationships. The prompt is in [`EXTRACTOR_PROMPT.md`](./EXTRACTOR_PROMPT.md).

Each run stamps one classification on everything it ingests: `public`, `internal` (the default) or `confidential:<domain>`.

## Data model

### PostgreSQL 16 + Apache AGE

The init scripts in `infra/postgres/init/` run once, when the Postgres volume is first created, in file order: `010_extensions`, `020_catalog`, `030_audit`, `040_graph`, `050_graph_audit`, `060_audit_cost`, `070_access_audit`, `080_retrieval_fts`, `085_concept_source`, `090_grants`, `100_ontology`, `110_ossie_import`. They start at `010_` so Apache AGE's bundled `00-create-extension-age.sql` runs first. There is no migration framework yet. A schema change means a new numbered file; existing volumes need `make down-v` or `make db-apply SQL=<file>`.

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
| `owner` | `text` | |
| `metadata` | `jsonb`, default `{}` | For example `chunk_index`, `symbol_id` |
| `freshness_state` | `text`, default `fresh` | `fresh`, `stale` or `unknown` |
| `created_at` · `updated_at` · `ingested_at` · `last_verified_at` | `timestamptz` | |
| `tombstoned_at` | `timestamptz` | Soft delete; cleared by re-ingest |

Indexes: `(tenant, classification)`, `(tenant, freshness_state)`, trigram GIN on `body` and `title`, and full-text GIN on `title || body` (the lexical retrieval leg).

**`opencg.audit_log`** has one row per retrieval. It is range-partitioned on `created_at`; only the `audit_log_default` partition exists so far, and weekly partitions are planned. The primary key is `(id, created_at)`.

- **Columns:** `correlation_id`, `tenant`, `principal`, `roles text[]`, `tool`, `query`, `intent_plan`, `retriever_versions`, `model_versions` (`jsonb`), `vector_collection`, `vector_snapshot_id`, `candidate_ids uuid[]`, `candidate_decisions jsonb`, `final_entity_ids uuid[]`, `final_context_hash`, `tokens_in`, `tokens_out`, `latency_ms`, `outcome` (`ok` or `error`), `error_code`, `legal_hold boolean`, `auth_method`, and the cost columns.
- **Immutability:** the trigger `audit_log_no_update` rejects every `DELETE`, and every `UPDATE` except setting `legal_hold`, which can never be cleared once set.
- **Indexes:** `correlation_id`; `(principal, created_at desc)`; `(tenant, created_at desc)`.

**`opencg.access_audit_log`** records every denied request and every allowed state-changing action. See [`OPERATIONS.md`](./OPERATIONS.md#access-audit-log).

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

**`opencg.graph_audit_log`** records every graph state change.

- **Columns:** `id`, `created_at`, `actor`, `tenant`, `target_kind` (`concept`, `edge`, `vocab`, `kind` or `link`), `target_id`, `from_state`, `to_state`, `reason`, `before` and `after` (`jsonb`).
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

There is one collection per source, named `<collection_prefix><source>` (default `default__git`), with `vector_size` 768 and cosine distance (set in `opencg.yaml`). Point IDs are chunk `entity_id`s.

The payload holds `tenant`, `entity_id`, `parent_entity_id`, `source`, `source_uri` (the parent document's URI), `title`, `text`, `classification`, `chunk_index`, and `symbol_id` for code chunks. Postgres remains the source of truth: tombstones are applied at query time, not written to Qdrant.

### Valkey

Valkey holds admin UI sessions in `oidc` mode. Its cache role is provisioned but not used yet.

## Business rules

- **Retrieval.** The dense and lexical legs run in parallel and are fused by reciprocal rank fusion. One OPA call decides every candidate: `public` and `internal` need `reader` or `admin`; `confidential:<domain>` needs the `<domain>` role; anything else is denied. Denied candidates are removed before the token budget, and assembly keeps what fits.
- **Audit on every retrieval.** Each retrieval writes one audit row recording every candidate's decision and the policy revision.
- **Tombstones** are soft and idempotent, and the original timestamp is kept. A tombstoned entity is excluded from both retrieval legs and from vector search, while its Qdrant point stays. Re-ingesting the source clears the tombstone. Tombstoning does not cascade to chunks.
- **Ingestion is idempotent.** Stable `uuid5` IDs mean re-ingesting unchanged content updates rows in place instead of duplicating them.
- **Graph states.** Code relationships from graphifyy are written `confirmed`. Relationships extracted from text stay `candidate` until an operator promotes them. Those below `OPENCG__PROVIDERS__EXTRACTION__MIN_CONFIDENCE` (0.6) or with an unknown type are dropped.
- **Graph entitlement.** Graph routes show each caller only concepts and edges backed by documents that caller may read; see the next section.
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

## Who sees which graph items

A concept such as "Payments API" can be mentioned by a public runbook and by a confidential legal memo. openCG keeps what each document said about it (`concept_source`) and which documents support each edge (`relationship_evidence`), and builds every graph response from the documents the caller may read. The rule is the same as for retrieval: one OPA `opencg.entitlement` call per request decides every document involved.

- **Concepts.** A concept is visible when at least one current document behind it is readable. Its name, description, aliases and code symbol come only from those documents, plus any value a reviewer set by hand. A reader who only sees the runbook never sees the memo's description or a name that came only from the memo.
- **Edges.** An edge is visible when both its concepts are visible and at least one readable document supports it. Its evidence list and confidence use only those documents.
- **Hidden means missing.** A hidden concept or edge gets the same response as one that doesn't exist, on reads and on writes. Traversal walks only visible items, so a hidden concept never joins two visible ones.
- **Current rows only.** A row written for an older version or classification of its document doesn't count, so a document reclassified to `confidential:legal` stops contributing to readers straight away.
- **No admin bypass.** `admin` reviews the graph but sees confidential concepts only with the matching domain role.

The ontology follows the same rule: everything it adds shows only when the documents it came from are readable.

- **Kinds.** A kind is visible when its name, or one confirmed alias, is visible. A label written by a model is visible only when every document the model read for it is readable; a label set by hand is visible to everyone who sees the kind. Confirming a kind doesn't publish text that came from confidential documents.
- **Kind assignments.** A concept shows its kind only when the kind is visible and the documents that led to the assignment are readable. Otherwise the concept reads as unkinded.
- **Links.** A link is visible when its concept and its target document are visible, and, for an extracted link, when a readable document proposed it.
- **Name-matched edges.** An `implemented_by` edge needs a readable document on both sides: the code file the symbol came from, and the document whose name or alias matched.
- **Lineage.** A lineage row is shown only when every document it cites is readable, both as it was when the row was written and as it is now. A document reclassified to `public` after extraction still withholds rows written while it was confidential. Withheld rows leave no count or marker, and the lineage of a hidden element is a 404.

Lists read a bounded window of matching rows (`OPENCG__GRAPH__LIST_SCAN_LIMIT`) and count only the visible ones, so a search for a confidential codename answers exactly as a search for a word nobody used. The `pipeline.graph_entitle` span records how many documents each decision covered and how long it took.
