# knowledge-graph Specification

## Purpose

Maintain a named-relationship knowledge graph over the catalogue: deterministic code graphs from graphifyy, best-effort concept and relationship extraction from text, an editable relationship vocabulary, operator review of candidate relationships, evidence linking back to source chunks, and graph traversal.

## Requirements

### Requirement: Named relationship vocabulary

The graph schema SHALL represent concept-to-concept relationships as **named edges** drawn from a curated, extensible vocabulary stored in `opencg.relationship_vocab`. Vocabulary rows SHALL include `name` (primary key), `description`, `inverse` (optional name of the inverse relation), `directed` (boolean, default true), and `deprecated_at` (nullable timestamp). The vocabulary MUST be seeded at DB init with at least: `depends_on`, `defined_in`, `supersedes`, `mentions`, `related_to`, `causes`, `derived_from`.

The deterministic code extractor also requires the seeded names `calls`, `imports`, and `uses`, for a total of ten default vocabulary entries.

Edges in `opencg.relationship_edge` SHALL carry a `type TEXT` column with a FK to `relationship_vocab.name`. Inserts with an unknown name MUST fail at the database level.

The vocabulary table MUST be editable through an admin API: add a row, edit `description` / `inverse` / `directed`, mark a row deprecated. Marking a row deprecated MUST NOT delete it nor cascade to existing edges.

The vocabulary SHALL remain shared across all tenants and readable by every tenant (`GET /graph/vocab`). Vocabulary writes (`POST /graph/vocab`, `PATCH /graph/vocab/{name}`, `POST /graph/vocab/{name}/deprecate`, `POST /graph/link-vocab`) MUST be allowed only for a deployment-tenant admin; any other tenant MUST receive `403` with `code = "vocab_deployment_only"` before OPA with an `access_audit_log` deny row.

#### Scenario: Vocabulary FK rejects unknown names

- **WHEN** any caller attempts to insert into `opencg.relationship_edge` with `type = "nonsense"`
- **THEN** the insert fails with a foreign key violation

#### Scenario: Vocabulary seeded at init

- **WHEN** the database first starts under this change
- **THEN** `relationship_vocab` contains the ten seeded semantic and code relationship names with `deprecated_at IS NULL`

#### Scenario: Admin adds a new relationship type

- **WHEN** an admin in the deployment tenant posts `{name:"compatible_with", description:"…", inverse:"compatible_with", directed:false}` to the vocabulary admin endpoint
- **THEN** subsequent inserts using `compatible_with` are accepted

#### Scenario: Non-deployment admin cannot change the vocabulary

- **WHEN** an `acme` admin calls `POST /graph/vocab` while the deployment tenant is `default`
- **THEN** the response is `403` with `code = "vocab_deployment_only"`, the vocabulary is unchanged, no OPA decision is requested, and an access audit deny row with reason `vocab_deployment_only` is written

#### Scenario: Deprecation preserves existing edges

- **WHEN** a deployment-tenant admin deprecates the `causes` vocabulary row
- **THEN** existing edges with `type = "causes"` continue to traverse normally
- **AND** new edge inserts with `type = "causes"` are rejected with a `vocab_deprecated` error

### Requirement: Deterministic code-graph extraction during ingestion

For every code file (where `is_code_path(path)` is true), the ingestion service SHALL invoke graphifyy's extractor exactly once per file, through `graphifyy_adapter.extract_code_graph`. That one result MUST feed both the symbol chunker and the `graph_writer` module, which persists the resulting `{nodes, edges}` to `opencg.concept`, `opencg.relationship_edge`, and `opencg.relationship_evidence`. The persistence MUST run inside a single Postgres transaction so a partial failure leaves no orphan rows.

Each extraction MUST start from an empty graphifyy cache in a temporary directory that is removed when the extraction returns. Extraction MUST NOT write to the working directory or reuse cached results from another file, ingest or repository. It MUST succeed when the working directory is read-only.

Code extraction MUST NOT call any chat model. Code extraction MUST be best-effort: a graphifyy failure on one file MUST NOT abort the surrounding ingest — the file's catalog row and (text-fallback) chunks still upsert.

#### Scenario: Python file extraction is deterministic and silent

- **WHEN** ingestion processes a Python file containing two classes and a top-level function
- **THEN** graphifyy's extractor is called exactly once for that file
- **AND** no chat-model call is made for any chunk derived from that file
- **AND** the resulting concepts and edges land in `opencg.concept` / `opencg.relationship_edge` in a single transaction

#### Scenario: Chunks and graph share one extraction

- **WHEN** ingestion processes a code file
- **THEN** every chunk that carries a `symbol_id` names the `id` of a node in the graph passed to `graph_writer` for that file
- **AND** chunks from the paragraph fallback carry no `symbol_id`

#### Scenario: Extraction leaves nothing behind

- **WHEN** ingestion extracts a code file with the working directory set to a read-only directory
- **THEN** the extraction returns the file's symbols
- **AND** no `graphify-out` directory exists in the working directory afterwards
- **AND** the extraction's cache directory no longer exists

#### Scenario: Code file with zero symbols does not produce graph rows

- **WHEN** ingestion processes a `.py` file that contains only configuration constants (no `def`, no `class`)
- **THEN** the paragraph chunker handles embedding
- **AND** no symbol concept is written for that file; only the file's own module concept, and edges from it to the modules it imports, may be written

#### Scenario: Extraction failure does not abort the ingest

- **WHEN** graphifyy raises on a single corrupted file
- **THEN** the surrounding files in the same repo are still ingested
- **AND** a structured warning is logged naming the failed file

### Requirement: Auto-confirmation policy for code-graph rows

The `graph_writer` module SHALL assign `state` and numeric `confidence` to graphifyy-extracted rows according to graphifyy's `confidence` label:

- `EXTRACTED` → `state = "confirmed"`, `confidence = 1.0`
- `INFERRED` → `state = "confirmed"`, `confidence = 0.85`
- `AMBIGUOUS` → `state = "candidate"`, `confidence = 0.5`

Every persisted row MUST record `extractor_version` as `graphifyy/{version}` so admins can identify provenance. `{version}` MUST be the installed graphifyy distribution's version, read from package metadata, or `unknown` when the metadata is missing.

#### Scenario: EXTRACTED edge lands confirmed

- **WHEN** the graph writer persists an edge with graphifyy confidence label `EXTRACTED`
- **THEN** the row's `state` is `confirmed` and `confidence` is `1.0`

#### Scenario: AMBIGUOUS edge enters the review queue

- **WHEN** the graph writer persists an edge with graphifyy confidence label `AMBIGUOUS`
- **THEN** the row's `state` is `candidate` and `confidence` is `0.5`

#### Scenario: INFERRED edge is confirmed at a lower confidence

- **WHEN** the graph writer persists an edge with graphifyy confidence label `INFERRED`
- **THEN** the row's `state` is `confirmed` and `confidence` is `0.85`

#### Scenario: Version names the installed release

- **WHEN** the graph writer persists a concept, an edge and an evidence row with graphifyy 0.9.129 installed
- **THEN** each row's `extractor_version` is `graphifyy/0.9.129`
- **AND** the symbol chunks of the same file carry the same `extractor_version`

### Requirement: Graphifyy relation mapping

Graphifyy emits relation names richer than the seeded vocabulary. The `graph_writer` module SHALL map them onto in-vocabulary names before insert:

- `calls` → `calls`
- `imports` → `imports`
- `imports_from` → `imports`
- `contains` → `defined_in`
- `method` → `defined_in`
- `uses` → `uses`

Any graphifyy relation outside this map MUST be skipped with a debug log entry; no edge row is inserted for it.

#### Scenario: contains and method both map to defined_in

- **WHEN** the writer processes graphifyy edges with relations `contains` and `method`
- **THEN** the resulting `relationship_edge` rows both carry `type = "defined_in"`

#### Scenario: imports_from maps to imports

- **WHEN** the writer processes a graphifyy edge with relation `imports_from`
- **THEN** the resulting `relationship_edge` row carries `type = "imports"`

#### Scenario: Unknown relation is dropped

- **WHEN** the writer encounters a graphifyy edge with relation `smells_like` (not in the map)
- **THEN** no edge row is written for that triple
- **AND** the writer continues with subsequent edges

### Requirement: External target concept creation

When graphifyy emits an edge with a mapped relation whose source is a stored node and whose target isn't, the `graph_writer` SHALL create a concept row for that target on the fly so the edge has a valid `to_concept_id`. That includes an external module (`imports os`) and a stub node. A stub node is one that graphifyy emits with neither a `source_file` nor a `source_location`, for a name the file references but doesn't define. The on-the-fly concept MUST land at `state = "confirmed"`, `confidence = 1.0`, and dedupe on the normalised target name. Its `name` MUST be the stub node's `label` when the target is a stub node, and the target string otherwise.

The writer MUST NOT store a stub node as a concept unless such an edge points at it. It MUST store every other AST code node with a non-empty normalised label, including a file node that has a `source_file` but no `source_location`. It MUST NOT create a concept for the target of an edge whose source isn't stored, or whose target normalises to an empty name.

#### Scenario: imports os creates the os concept

- **WHEN** the writer processes an edge `(module, "imports", "os")` and no node with id `"os"` exists in the extraction
- **THEN** a new `opencg.concept` row is created with `name = "os"` and `state = "confirmed"`
- **AND** the edge's `to_concept_id` references the new concept

#### Scenario: Unreferenced stub node is not stored

- **WHEN** the extraction contains a stub node `{"id": "parametrize", "label": "parametrize", "source_file": "", "source_location": ""}` whose only inbound edge has relation `references`
- **THEN** no `opencg.concept` row is written for `parametrize`

#### Scenario: Stub node behind a mapped edge keeps its label

- **WHEN** the extraction contains a stub node `{"id": "path", "label": "Path", "source_file": "", "source_location": ""}` and an edge `(module, "imports_from", "path")`
- **THEN** a concept is created with `name = "Path"`
- **AND** an `imports` edge links the module's concept to it

#### Scenario: File node without a line is stored

- **WHEN** the extraction contains a file node `{"id": "schema", "label": "schema.sql", "source_file": "schema.sql", "source_location": null}` and an edge `("schema", "contains", "schema_users")` to a stored node
- **THEN** a concept is written for `schema.sql`
- **AND** a `defined_in` edge links it to the `schema_users` concept

#### Scenario: Edge from a node that isn't stored creates nothing

- **WHEN** the extraction contains an edge `("missing", "imports", "os")` and no stored node has id `missing`
- **THEN** no concept is created for `os` and no edge row is written

### Requirement: Symbol identity flows through the catalog

The catalog `metadata` JSONB on chunks produced by `chunk_code_by_symbols` MUST include:

- `symbol_id`: graphifyy's per-symbol id, built from the file's name and the symbol's path within the file, never from the location of the checkout or of a temporary copy. For example, method `greet` of class `Greeter` in `evals/checks.py` is `checks_greeter_greet`. It MUST NOT contain a transient or randomly-generated path segment.
- `symbol_kind` (one of `class`, `function`, `method`, `module`)
- `start_line`, `end_line` (integers)
- `extractor_version` (e.g., `graphifyy/0.9.129`)

These fields MUST be queryable via the existing `GET /entities/{id}` endpoint without changes to the route schema.

The chunk's `entity_id` MUST be derived as `uuid5(_SYMBOL_NS, f"{parent_entity_id}:{symbol_id}")` for symbol-aligned chunks. Because `symbol_id` doesn't depend on where the file was checked out or copied, re-ingest of an unchanged file produces stable IDs and upserts are idempotent.

#### Scenario: Symbol chunk metadata is queryable

- **WHEN** an admin calls `GET /entities/{chunk_id}` on a symbol-aligned chunk
- **THEN** the response's `metadata` block contains `symbol_id`, `symbol_kind`, `start_line`, `end_line`, and `extractor_version`

#### Scenario: Idempotent re-ingest of unchanged code

- **WHEN** a repo is re-ingested without changes, with the same graphifyy release as the previous ingest
- **THEN** existing symbol chunks have unchanged `entity_id` values
- **AND** the catalog rows upsert in place (no duplicate rows)
- **AND** no symbol chunk written by that release has a `symbol_id` containing a transient temp-file stem
- **AND** the existing graph concepts and edges are unchanged

#### Scenario: First re-ingest after the graphifyy upgrade

- **WHEN** a repo first ingested with graphifyy 0.8 is re-ingested unchanged with graphifyy 0.9
- **THEN** every symbol chunk whose `symbol_id` 0.8 also produced keeps its `entity_id` and upserts in place
- **AND** chunks whose `symbol_id` 0.9 no longer produces (such as 0.8's shell-script ids that held the temporary path) are left in place, not deleted
- **AND** no `symbol_id` written by 0.9 contains a transient temp-file stem

#### Scenario: IDs don't depend on the checkout location

- **WHEN** the same file body and repo-relative path are extracted from two different temporary directories, one after the other in the same process
- **THEN** both extractions produce the same node ids, edges and chunk `symbol_id` values

#### Scenario: Symbol IDs are the established ones

- **WHEN** ingestion extracts a file at `evals/checks.py` whose body defines class `Greeter` with methods `__init__` and `greet`, and functions `parse_registry` and `title_of`
- **THEN** the ids of the AST code nodes that have a `source_location` are exactly `checks`, `checks_greeter`, `checks_greeter_init`, `checks_greeter_greet`, `checks_parse_registry` and `checks_title_of`, the ids graphifyy 0.8.38 produced for the same file
- **AND** any stub nodes are additional, and those without a mapped inbound edge are not stored as concepts

### Requirement: Graph rows persist via a single transaction

The `graph_writer.write_code_graph` function SHALL wrap all node and edge inserts for a single file in one Postgres transaction acquired from the catalog's connection pool. A failure on any insert MUST roll back every prior insert for that file. The function MUST return `(concepts_written, edges_written)` counts so the caller can record metrics.

#### Scenario: Transaction wraps multi-statement write

- **WHEN** the writer processes one file's nodes and edges
- **THEN** all SQL statements execute inside a single `BEGIN/COMMIT` block
- **AND** the returned counts equal the number of rows successfully inserted

### Requirement: Automatic relationship extraction

Ingestion SHALL run a *concept-and-relationship extractor* on every chunk after the chunk's vector point is upserted to Qdrant. The extractor MUST call a chat model (default: Ollama Cloud `gemma4:31b`) and request a structured JSON output containing `concepts` and `relations`. Concepts MUST be deduped against `opencg.concept` by a normalised `dedupe_key` (Unicode-folded, case-folded, whitespace-collapsed). New concepts AND new edges land in `state = "candidate"`.

The extractor MUST be best-effort: a failure (timeout, parse error, model unavailable) on one chunk MUST NOT fail the ingest. Failures MUST increment `opencg_extractor_errors_total{reason}` and log a structured warning naming the chunk's `entity_id`.

Every extracted edge MUST carry a `confidence FLOAT`, an `evidence_uri TEXT` pointing at the source chunk's `entity_id`, and an `extractor_version TEXT`. Edges below a configurable `min_confidence` (default 0.6) MUST NOT be inserted at all.

#### Scenario: Extractor finds two new concepts and an edge in a chunk

- **WHEN** a newly upserted chunk's text mentions "Service A depends on Service B"
- **THEN** two `candidate` concept rows are created with `name` = `Service A` / `Service B` and normalised `dedupe_key`s
- **AND** a `candidate` edge is created with `type = "depends_on"`, `evidence_uri` referencing the chunk, and `confidence ≥ 0.6`

#### Scenario: Extractor reuses an existing concept

- **WHEN** a chunk mentions "Prompt Caching" and a concept with `dedupe_key = "prompt caching"` already exists
- **THEN** no new concept is created
- **AND** any new edge refers to the existing concept's `concept_id`

#### Scenario: Extractor failure does not fail the ingest

- **WHEN** the chat model is unreachable during a chunk's extraction pass
- **THEN** the chunk's catalog row and Qdrant point are still upserted
- **AND** `opencg_extractor_errors_total{reason}` increments
- **AND** no concept or edge rows are written for that chunk

#### Scenario: Edges below the confidence threshold are dropped

- **WHEN** the extractor returns an edge with `confidence = 0.3` and the configured `min_confidence` is `0.6`
- **THEN** no edge row is written for that triple

### Requirement: Review, promote, edit, and delete

The admin API SHALL expose endpoints to list, promote, edit, and delete both candidate concepts and candidate edges. Every state transition MUST write a row to `opencg.graph_audit_log` (separate from the retrieval audit log) capturing `actor`, `target_id`, `target_kind ∈ {concept, edge, vocab}`, `from_state`, `to_state`, `reason`, `at`, and a JSONB `before` / `after` snapshot.

Promotion changes `state` from `candidate` to `confirmed`. Demotion (`confirmed → candidate`) MUST also be supported. Soft-delete (`* → tombstoned`) MUST be supported. `tombstoned` rows MUST NOT appear in traversal or browse responses by default.

#### Scenario: Admin promotes a candidate edge

- **WHEN** an admin posts `POST /graph/edges/{id}/promote` with a reason
- **THEN** the edge's `state` becomes `confirmed`
- **AND** a `graph_audit_log` row is written with `from_state = "candidate"`, `to_state = "confirmed"`, `actor`, `reason`, and the before/after snapshots

#### Scenario: Admin edits an edge type

- **WHEN** an admin posts `PATCH /graph/edges/{id}` with `{type:"defined_in"}` (assume the original type was `mentions`)
- **THEN** the edge's type changes to `defined_in`
- **AND** a `graph_audit_log` row is written with `target_kind = "edge"` and a `before` snapshot containing the old type

#### Scenario: Admin tombstones a concept

- **WHEN** an admin posts `DELETE /graph/concepts/{id}`
- **THEN** the concept's `state` becomes `tombstoned`
- **AND** subsequent `GET /graph/concepts` and `GET /graph/traverse` calls exclude it by default

### Requirement: Graph traversal API

The system SHALL expose `GET /graph/traverse?concept_id=…&types=…&depth=…&limit=…&include_candidates=…` returning the reachable subgraph as `{nodes: [...], edges: [...]}`. `depth` defaults to `2` and is capped at `4`. `limit` defaults to `50` and is capped at `200`. `types` accepts a comma-separated list of vocabulary names; absence means "all types". `include_candidates` defaults to `false`; when `true`, candidate edges and their endpoints are included.

The endpoint MUST execute the traversal via Apache AGE (openCypher) against the `opencg` graph, then hydrate node rows from `opencg.concept` so `name`, `description`, and `state` are present.

#### Scenario: Bounded depth traversal

- **WHEN** a caller calls traverse with `concept_id = C1`, `depth = 2`, `types = "depends_on"`, `limit = 50`
- **THEN** the response contains at most 50 nodes reachable via up to two `depends_on` hops from `C1`
- **AND** confirmed edges only — candidate edges are not present

#### Scenario: Include candidates flag

- **WHEN** the same caller passes `include_candidates = true`
- **THEN** candidate edges and the candidate concepts they connect to are included
- **AND** each node and edge in the response carries its `state` field

#### Scenario: Cap enforcement

- **WHEN** a caller passes `depth = 10`
- **THEN** the request is rejected with `400 Bad Request` and an error message naming the depth cap

### Requirement: Concept identity and lifecycle

The system SHALL maintain a `opencg.concept` table with `concept_id UUID PRIMARY KEY`, `tenant TEXT NOT NULL`, `name TEXT NOT NULL`, `dedupe_key TEXT NOT NULL`, `description TEXT`, `aliases TEXT[] NOT NULL DEFAULT '{}'`, `state TEXT NOT NULL DEFAULT 'candidate'`, `confidence FLOAT`, `extractor_version TEXT`, `created_at TIMESTAMPTZ`, `updated_at TIMESTAMPTZ`, `tombstoned_at TIMESTAMPTZ`. A UNIQUE constraint on `(tenant, dedupe_key)` enforces dedupe.

The `dedupe_key` MUST be computed as `lower(unaccent(regexp_replace(trim(name), '\s+', ' ', 'g')))` so visually-equivalent surface forms collide.

#### Scenario: Dedupe key catches case and whitespace variants

- **WHEN** the extractor inserts `name = "Prompt Caching"` and later `name = " PROMPT  CACHING "`
- **THEN** the second insert collides on `(tenant, dedupe_key)` and the existing concept is reused
- **AND** the new surface form is appended to `aliases` if it is not already present

#### Scenario: Tombstoned concepts are excluded from browse

- **WHEN** an admin tombstones a concept
- **THEN** `GET /graph/concepts` excludes it by default
- **AND** the concept can be re-included by passing `include_tombstoned=true`

### Requirement: Evidence linkage

Every candidate edge SHALL have at least one row in `opencg.relationship_evidence` when written, linking it to the source chunk's `entity_id` (`opencg.entity`), with a `span TEXT` (optional, the supporting text fragment), `extractor_version`, `confidence`, and the entity's `content_hash` and `classification` at write time. Promotion to `confirmed` MUST preserve all evidence rows. Evidence rows MAY be removed only when their chunk is re-extracted or its content or classification changes.

#### Scenario: Evidence row written alongside candidate edge

- **WHEN** the extractor inserts a candidate edge from a specific chunk
- **THEN** a row in `relationship_evidence` is written with the chunk's `entity_id`, the edge's `edge_id`, the `extractor_version`, the `confidence`, and the chunk's current `content_hash` and `classification`

#### Scenario: Multiple chunks support the same edge

- **WHEN** the same `(from, type, to)` triple is extracted from two different chunks
- **THEN** the edge is deduped (one row in `relationship_edge`)
- **AND** two rows exist in `relationship_evidence`, one per chunk

#### Scenario: Re-extracting a chunk does not duplicate evidence

- **WHEN** a chunk is re-extracted and yields the same edge again
- **THEN** that chunk still has exactly one evidence row for the edge

### Requirement: Graph audit log immutability

The `opencg.graph_audit_log` table SHALL be append-only with the same immutability semantics as `opencg.audit_log`: a trigger MUST forbid `DELETE` and forbid `UPDATE` on every column. Partitioning by week MAY be deferred to the operations follow-up change.

#### Scenario: Cannot update a graph audit row

- **WHEN** any code path attempts to `UPDATE` or `DELETE` a `graph_audit_log` row
- **THEN** the database raises an error and the operation fails

### Requirement: Code-graph names derive from the real source path

graphifyy derives node labels and per-symbol ids from the file path it is given. Because the git connector exposes only a file **body** and a **repo-relative path** (`doc.metadata["path"]`) and never an on-disk location, the ingestion service SHALL materialise each code file under its true repo-relative path (e.g. `<tmpdir>/evals/checks.py`) before extracting it.

Module/file node labels MUST be the file's real basename. Per-symbol ids MUST follow the "Symbol identity flows through the catalog" requirement. The service MUST NOT feed graphifyy a randomly-named or otherwise transient filename whose stem would leak into node labels or symbol identifiers.

When graphifyy builds a node id or an edge endpoint from the absolute path of the materialised copy, the service MUST strip the copy's root from it before anything is chunked or stored, leaving the repository-relative part. An example is an import of a sibling file that wasn't copied. A node id or endpoint equal to the copy's root names nothing inside the repository, so the service MUST drop that node and every edge touching it. Any temporary on-disk materialisation MUST be removed after extraction completes, including on the error/fallback path.

#### Scenario: Code-file node reflects its real basename

- **WHEN** the symbol chunker processes `evals/checks.py` from a git ingest whose cloned working tree is no longer on disk
- **THEN** the persisted module/file node is labelled `checks.py` (its real basename)
- **AND** no persisted node label or `symbol_id` contains a transient `tmp`-prefixed random stem

#### Scenario: Repeated extraction of identical content is stable

- **WHEN** the same file body and repo-relative path are extracted twice
- **THEN** the `symbol_id` values produced are identical across both runs

#### Scenario: Import of a file that wasn't copied

- **WHEN** ingestion extracts `services/mcp-server/src/server.test.ts`, which imports `./server.js`, and only that one file is materialised
- **THEN** the import edge's target is `services_mcp_server_src_server_js`
- **AND** no node id or edge endpoint in the extraction contains the materialisation directory's name

#### Scenario: Endpoint naming the copy's root is dropped

- **WHEN** graphifyy returns an edge whose target is exactly the copy's root slug
- **THEN** the returned extraction contains no such edge, and no node with that id

### Requirement: Concept sources

The system SHALL keep one `opencg.concept_source` row per concept and per entity that contributed to it, holding that entity's name, description, aliases and code symbol. A graph writer MUST replace an entity's rows and evidence in one transaction, so a concept the entity no longer yields loses it. A concept merge MUST move the merged concepts' rows onto the target.

#### Scenario: Two chunks mention one concept

- **WHEN** a public chunk and a `confidential:legal` chunk both yield the concept "Payments API" with different descriptions
- **THEN** the concept has two `concept_source` rows, one per chunk entity
- **AND** each row holds the description that chunk produced

#### Scenario: Re-extracting a chunk replaces its contribution

- **WHEN** a chunk that contributed "Payments API" and one edge is re-extracted and now yields only "Payments platform"
- **THEN** the chunk has no `concept_source` row for "Payments API" and its earlier evidence row is gone
- **AND** it has one row for "Payments platform"

#### Scenario: Merge carries sources

- **WHEN** an admin merges concept B into concept A
- **THEN** every `concept_source` row of B is attached to A

### Requirement: Graph extraction records

Each graph writer SHALL record in `opencg.entity_graph_state` the entity's `content_hash` and `classification` and the extractor version it ran, in the same transaction as its rows, including when extraction yields nothing. A failed extraction MUST NOT write a record.

#### Scenario: Extraction that yields nothing is recorded

- **WHEN** the text extractor returns no concepts or relations for a chunk
- **THEN** `entity_graph_state` holds a record for that chunk's current `content_hash` and `classification`

### Requirement: Contributions are bound to the entity revision

Every `concept_source` and `relationship_evidence` row SHALL store the entity's `content_hash` and `classification` at write time. A row MUST count as current only when both match the entity's present values, and graph reads MUST ignore rows that are not current.

#### Scenario: Reclassified chunk with failed extraction

- **WHEN** a `confidential:legal` chunk that contributed "Project Falcon" is re-ingested as `public` and extraction then fails
- **THEN** no graph read treats its earlier contribution as a public source
- **AND** "Project Falcon" is hidden from a principal with roles `["reader"]` unless another current source is entitled

### Requirement: Re-ingest invalidates contributions

When a catalogue upsert changes an entity's `content_hash` or `classification`, the same transaction SHALL delete that entity's `concept_source`, `relationship_evidence` and `entity_graph_state` rows. Re-ingesting unchanged content with the same classification MUST keep them.

#### Scenario: Content change removes stale rows

- **WHEN** a document is re-ingested with different text
- **THEN** its chunks' earlier `concept_source` and evidence rows are deleted before extraction runs

#### Scenario: Unchanged re-ingest keeps rows

- **WHEN** a document is re-ingested with the same text and classification and extraction is disabled
- **THEN** its chunks' `concept_source` and evidence rows are unchanged

### Requirement: Concept source backfill

The migration that creates `opencg.concept_source` SHALL backfill rows from `concept.source_entity_id` and from evidence entities of edges touching each concept, with no description, aliases or symbol. It MUST bind a backfilled or existing evidence row to its entity's revision only when the row is no older than the entity's `updated_at`, and MUST be safe to re-run.

#### Scenario: Backfill on an existing stack

- **WHEN** the migration runs twice on a database with existing concepts and edges
- **THEN** every concept has a source row for its `source_entity_id` and for each evidence entity of its edges, with null description
- **AND** the second run adds no rows and raises no error

#### Scenario: Contributions older than the entity stay unbound

- **WHEN** an evidence row was created before its chunk was last re-ingested
- **THEN** the migration leaves its revision columns null and graph reads ignore it

### Requirement: Graph reads follow entity entitlement

Every `/graph` route that returns a concept or edge SHALL decide what to return from the entitlement of the entities behind it, using the `opencg.entitlement` decision the entity routes use, once per request and not cached across requests. `GET /graph/traverse` MAY send one second `opencg.entitlement` request (tool `graph.communities`), only after its `graph.traverse` decision and `reachable_ids`, over at most `traverse_community_cap` stored communities of its returned nodes. Principals with the `admin` role MUST NOT bypass the decision.

#### Scenario: One decision per request

- **WHEN** a reader calls `GET /graph/concepts/{id}` for a concept whose neighbourhood cites 40 entities
- **THEN** the pipeline sends exactly one entitlement request, listing those entities

#### Scenario: Admin without the domain role

- **WHEN** a principal with roles `["admin","reader"]` lists concepts
- **THEN** concepts whose only current sources are `confidential:legal` are not returned

#### Scenario: Traverse uses one decision plus a bounded community decision

- **WHEN** a reader calls `GET /graph/traverse` for a concept whose subgraph cites 40 entities and whose returned nodes belong to stored communities
- **THEN** the pipeline sends one `graph.traverse` entitlement request and, after computing `reachable_ids`, at most one `graph.communities` request over at most `traverse_community_cap` stored communities of the returned nodes
- **AND** every other `/graph` read route sends exactly one entitlement request

### Requirement: Graph routes fail closed with a generic body

When the entitlement decision is unavailable or leaves a candidate undecided, a graph route SHALL respond `503` with `detail` set to `{"code": "policy_unavailable", "message": "access policy unavailable"}` and no graph data, whether the action check or the entitlement decision failed. The body MUST NOT include the policy client's exception text or any entity ID.

#### Scenario: OPA down blocks graph reads

- **WHEN** OPA is stopped and a reader calls `GET /graph/concepts`
- **THEN** the response is `503` with `code = "policy_unavailable"` and the generic message

#### Scenario: Undecided candidate is not named

- **WHEN** OPA returns no decision for one candidate entity of a traversal
- **THEN** the `503` body does not contain that entity's ID

### Requirement: Concept visibility

A concept SHALL be visible when at least one current source is entitled to the caller. Tombstoned entities MUST be judged by their classification like any other, and confirmation MUST NOT make a concept visible. A concept with no current source MUST be hidden from every caller.

#### Scenario: Concept only in confidential content

- **WHEN** a concept's only source is classified `confidential:legal` and a principal with roles `["reader"]` searches for it
- **THEN** it is not listed and `GET /graph/concepts/{id}` returns `404`
- **AND** a principal with roles `["reader","legal"]` gets it

#### Scenario: Confirmed code concept from a tombstoned confidential file

- **WHEN** a code concept's only source is a tombstoned `confidential:legal` file and the concept is `confirmed`
- **THEN** a principal with roles `["reader"]` does not see it
- **AND** a principal with roles `["reader","legal"]` does

### Requirement: Hidden concepts look missing

A hidden concept MUST NOT appear in a concept list, as a neighbour peer, as a traversal node, or as an edge endpoint. `GET /graph/concepts/{id}` for a hidden concept MUST respond with the same status and body as for a missing one.

#### Scenario: Detail of a hidden concept

- **WHEN** a principal with roles `["reader"]` requests a concept whose only source is `confidential:legal`
- **THEN** the status and body equal those for a concept ID that does not exist

### Requirement: Concept projection

Every concept a graph route returns SHALL be built from the caller's entitled current sources and the owner-set fields, never from the stored merged columns. This MUST apply to list rows, detail, neighbour peers, traversal nodes and write responses, and the response MUST NOT indicate that anything was withheld.

#### Scenario: Reader sees only the public description

- **WHEN** "Payments API" has a public source with description "Public REST API for payments" and a later `confidential:legal` source with description "Subject to the pending settlement"
- **AND** a principal with roles `["reader"]` opens the concept or lists it
- **THEN** its description is "Public REST API for payments" and its aliases include none contributed only by the legal source
- **AND** the response has no field counting or flagging withheld sources

#### Scenario: Fully entitled caller sees every contribution

- **WHEN** a principal with roles `["reader","legal"]` opens the same concept
- **THEN** its description is the legal source's, the most recently seen, and its aliases are those of both sources

### Requirement: Projected concept fields

In a projection, `name` SHALL be the owner-set name, else the stored name when an entitled source's name has the concept's `dedupe_key`, else the most recently seen entitled source's name. `description` MUST be the owner-set one, else the most recent entitled source's; `aliases` the owner-set ones plus entitled sources'. `symbol_id`, `symbol_kind` and `source_entity_id` MUST come only from entitled sources.

#### Scenario: Merge does not expose the target's name

- **WHEN** an admin merges a concept named "Payments API", sourced from a public chunk, into "Project Falcon", sourced only from `confidential:legal` chunks
- **THEN** a principal with roles `["reader"]` sees the merged concept named "Payments API"
- **AND** a principal with roles `["reader","legal"]` sees "Project Falcon"

#### Scenario: Symbol from a confidential file is withheld

- **WHEN** a concept's `symbol_id` came only from a `confidential:legal` file and it also has a public text source
- **THEN** a principal with roles `["reader"]` sees `symbol_id` and `symbol_kind` as null

### Requirement: Owner-set concept text

`PATCH /graph/concepts/{id}` SHALL store a new name, description and aliases as owner-set values as well as updating the stored concept. Every caller who can see the concept MUST get the owner-set values.

#### Scenario: Owner-set description reaches partial viewers

- **WHEN** an admin patches the concept's description to "Payments platform API"
- **THEN** a principal with roles `["reader"]` sees "Payments platform API"

### Requirement: Edge visibility

An edge SHALL be visible when both of its concepts are visible and at least one current evidence entity is entitled. An edge with no current evidence MUST be hidden from every caller. This rule MUST apply to `GET /graph/edges`, neighbour lists, traversal and write responses.

#### Scenario: Edge evidenced only by confidential content

- **WHEN** an edge joins two public concepts and its only evidence is a `confidential:legal` chunk
- **THEN** it is absent from `GET /graph/edges` and from both concepts' neighbour lists for a principal with roles `["reader"]`

#### Scenario: Edge whose evidence was invalidated

- **WHEN** an edge's only evidence chunk is re-ingested with new text that no longer yields it
- **THEN** the edge is hidden from every caller

### Requirement: Edge projection

Every edge a graph route returns SHALL list only entitled current evidence entities in `evidence_entity_ids`, and MUST take `confidence` and `extractor_version` from those evidence rows only.

#### Scenario: Evidence list and confidence are filtered

- **WHEN** an edge has public evidence with confidence 0.6 and `confidential:legal` evidence with confidence 0.9
- **THEN** a principal with roles `["reader"]` sees only the public entity in `evidence_entity_ids` and `confidence = 0.6`

### Requirement: Graph lists count only visible rows

`GET /graph/concepts` and `GET /graph/edges` SHALL read at most `graph.list_scan_limit` matching rows in list order, filter them, and return the visible rows from `offset` to `offset + limit`. `total` MUST count only visible rows in that window, `has_more` MUST say whether visible rows follow the page, and the response MUST NOT say whether the window was cut short.

#### Scenario: Searching for a confidential codename

- **WHEN** "Project Falcon" appears only in `confidential:legal` concepts and a principal with roles `["reader"]` calls `GET /graph/concepts?search=falcon`
- **THEN** the response has no items, `total = 0` and `has_more = false`
- **AND** it equals the response for a search term that matches nothing

### Requirement: Entitled traversal

`GET /graph/traverse` SHALL validate `types` before it looks up the start, and compute reachability over visible concepts and edges only, so a hidden concept never connects two visible ones. A hidden start MUST get the same status and body as a missing one: `404` with `code = "concept_not_found"`.

#### Scenario: Hidden concept does not bridge

- **WHEN** visible concept A links only to hidden concept H, which links to visible concept B
- **AND** a caller who cannot see H traverses from A with `depth = 2`
- **THEN** the response contains A and not H or B

#### Scenario: Traversal from a hidden concept

- **WHEN** a principal with roles `["reader"]` traverses from a concept whose only source is `confidential:legal`
- **THEN** the response is `404` with the same body as for a concept ID that does not exist

#### Scenario: Unknown type with a hidden start

- **WHEN** a principal with roles `["reader"]` traverses with an unknown relationship type, once from a hidden concept and once from a missing ID
- **THEN** both responses are `400` with the same body

### Requirement: Writes on hidden graph items

Every `graph.write` route SHALL validate its request first, then give a hidden target the same status and body as a missing one, change nothing and write no `graph_audit_log` row. A merge MUST require `into_id` and every `from_ids` entry to be visible, and an edge patch that changes an endpoint MUST require the new concept to be visible.

#### Scenario: Reader-admin promotes a hidden edge

- **WHEN** a principal with roles `["admin","reader"]` posts `POST /graph/edges/{id}/promote` for an edge evidenced only by `confidential:legal` content
- **THEN** the response is `404` and the edge's state is unchanged
- **AND** no `graph_audit_log` row is written for the edge

#### Scenario: Merge with a hidden concept

- **WHEN** an admin merges a visible concept with a hidden concept in `from_ids`
- **THEN** the response equals the one for a `from_ids` entry that does not exist, and neither concept changes

### Requirement: Write responses are projected

A successful `graph.write` on a concept or edge SHALL return the item projected for the caller, as the matching read would, and MUST NOT return the stored row.

#### Scenario: Promoting a mixed-source concept

- **WHEN** a principal with roles `["admin","reader"]` promotes a concept with a public and a `confidential:legal` source
- **THEN** the response's description and aliases are those a `GET` by the same principal returns

### Requirement: Code extraction cannot read host files

Code extraction SHALL NOT follow a source file's C-preprocessor `#include` directive to read another file, by absolute path or by `../` traversal, whether or not `cpp` is installed (GHSA-pcc4-rvhr-2pr8). Content of a file outside the repository MUST NOT reach any stored row or chunk through such a directive. The ingestion service MUST depend on graphifyy `>=0.9.70,<0.10`.

#### Scenario: The fixed graphifyy is installed

- **WHEN** the ingestion service's dependencies are resolved from `uv.lock`
- **THEN** the installed graphifyy version is at least 0.9.70 and below 0.10

#### Scenario: Absolute include of a host file is not read

- **WHEN** a repository contains `src/leak_abs.F90`, defining subroutine `s`, whose free-form `use` statement continues onto `#include "<absolute path of a file outside the repository>"`
- **AND** `cpp` that resolves includes is on the ingestion service's `PATH`
- **THEN** ingesting the repository stores subroutine `s`
- **AND** the outside file is never opened
- **AND** no stored concept, edge, evidence row, chunk text or chunk metadata contains that outside file's content

#### Scenario: Traversal include of a host file is not read

- **WHEN** a repository contains `src/leak_rel.F90`, defining subroutine `t`, with `#include "../../<…>/<path of a file outside the repository>"`, deep enough to reach the filesystem root from any directory
- **AND** `cpp` that resolves includes is on the ingestion service's `PATH`
- **THEN** ingesting the repository stores subroutine `t`
- **AND** the outside file is never opened
- **AND** no stored concept, edge, evidence row, chunk text or chunk metadata contains that outside file's content

### Requirement: Code extraction never runs the C preprocessor

The ingestion service SHALL NOT run the C preprocessor on repository content during code extraction. Capital-F Fortran sources (`.F`, `.F90`, `.F95`, `.F03`, `.F08`) MUST be parsed as graphifyy parses them on a host without `cpp`: with their `#include` lines blanked and without macro expansion. If the installed graphifyy no longer exposes the hook that keeps it from running `cpp`, the ingestion service MUST refuse to start rather than extract.

#### Scenario: cpp is not run for a capital-F Fortran file

- **WHEN** ingestion extracts `src/leak_abs.F90` and `src/leak_rel.F90` with a `cpp` first on `PATH`
- **THEN** that `cpp` is never invoked
- **AND** subroutines `s` and `t` are stored

#### Scenario: Missing hook fails closed

- **WHEN** the installed graphifyy's Fortran extractor has no `_cpp_preprocess` function
- **THEN** importing the ingestion service's graphifyy adapter raises an error naming the missing hook

### Requirement: Tenant-scoped graph routes

Every `/graph` route SHALL read and change only concepts, edges, sources and evidence in the caller's tenant, including traversal and the AGE Cypher it runs, and `load_entitlement_inputs` MUST filter both its source and evidence joins by tenant. A concept or edge ID from another tenant MUST get the same status and body as a missing one, and a write on it MUST change nothing.

#### Scenario: Concept detail by another tenant's ID

- **WHEN** an `acme` caller calls `GET /graph/concepts/{id}` with the ID of a `default` concept
- **THEN** the response matches the response for a random UUID

#### Scenario: Same concept name in two tenants

- **WHEN** both tenants have a concept named `Payments Gateway` and an `acme` caller lists concepts
- **THEN** only the `acme` concept is listed and `total` counts only `acme` concepts

#### Scenario: Traversal stays in the tenant

- **WHEN** an `acme` caller traverses from an `acme` concept
- **THEN** no concept or edge from `default` appears in the result

#### Scenario: Another tenant's source text is never projected

- **WHEN** `load_entitlement_inputs` loads a concept for tenant `acme`
- **THEN** its `concept_source` and `entity` joins require `acme`, and no `default` source text is projected

### Requirement: Community detection over confirmed edges

The system SHALL group concepts into communities using seeded Louvain over an undirected graph of confirmed, non-tombstoned concepts and the confirmed `relationship_edge` rows between them that have at least one current evidence row. Candidate edges, `concept_link` and `document_link` rows MUST NOT be input. A concept with no such edge SHALL have no community.

#### Scenario: Only confirmed, evidenced edges form communities

- **WHEN** concepts A, B and C are confirmed, A–B is a confirmed edge with current evidence, B–C is a candidate edge, and the job runs
- **THEN** C is in no community, and no stored community contains both B and C because of the candidate edge

#### Scenario: An edge without current evidence is ignored

- **WHEN** a confirmed edge's only evidence row no longer matches its entity's content hash
- **THEN** the job leaves that edge out of its input graph

### Requirement: Deterministic, bounded communities

The same input graph and parameters SHALL give the same partition. A community larger than `graph.communities.max_members` MUST be partitioned again while that shrinks it; a piece still above the cap that repartitioning doesn't shrink SHALL be cut into consecutive chunks of `max_members` by sorted concept ID. Communities smaller than `min_size` SHALL NOT be stored.

#### Scenario: Two runs on the same graph agree

- **WHEN** the job runs twice with `--force` on an unchanged graph
- **THEN** both runs store the same communities with the same members and the same community IDs

#### Scenario: Oversized communities are split

- **WHEN** Louvain returns a community with more members than `max_members`
- **THEN** no stored community has more than `max_members` members

#### Scenario: A clique above the cap is cut by concept ID

- **WHEN** the graph holds a clique of `max_members + 5` concepts, which Louvain keeps whole on repartition
- **THEN** the job terminates and stores a community of the first `max_members` concepts by sorted ID, and the remaining 5 are stored as one more community or dropped below `min_size`

### Requirement: Stable community IDs

A new run SHALL reuse a previous current community's ID for the new community with the highest member overlap, when that Jaccard overlap is at least 0.5. Each previous ID MUST be reused at most once; other communities SHALL get a new random ID.

#### Scenario: A slightly changed community keeps its ID

- **WHEN** a community of ten concepts gains one member between runs
- **THEN** the new run stores it under the same community ID

#### Scenario: A split gives one piece the old ID

- **WHEN** a community splits into two pieces that overlap the old one by 0.6 and 0.4
- **THEN** the first piece keeps the old ID and the second gets a new one

### Requirement: Community runs and the current assignment

Each run SHALL be recorded in `opencg.community_run` with its status, trigger, algorithm, parameters and timings. A successful run MUST become current in one transaction, a failed run SHALL leave the current assignment unchanged, and a run with an unchanged input fingerprint SHALL be recorded as `skipped` unless forced.

#### Scenario: A failed run keeps the previous assignment

- **WHEN** a run fails after writing some rows
- **THEN** the run is recorded as `failed` with its error, and reads still use the previous current run

#### Scenario: An unchanged graph is skipped

- **WHEN** the job runs on a graph whose fingerprint matches the last successful run, without `--force`
- **THEN** the run is recorded as `skipped` and no community rows change

### Requirement: One community run at a time

The job MUST hold a per-tenant Postgres advisory lock while it runs. A trigger that can't take the lock SHALL log and return without writing a run row.

#### Scenario: Concurrent triggers

- **WHEN** the CLI starts `detect-communities` while a scheduled run holds the lock
- **THEN** the CLI reports that a run is in progress and exits without writing rows

### Requirement: Community reads use the caller's connected view

Each community read SHALL decide touched members, intra-community edges and summary sources in one `graph.communities` call (or concept detail's own) using the concept and edge rules. Non-`confirmed` stored members MUST be dropped before computing components and before the whole-community summary check. A view community SHALL be a connected component of at least two remaining visible members joined by visible confirmed edges.

#### Scenario: Hidden members are never listed

- **WHEN** a reader requests a community whose member X has only `confidential:*` current sources
- **THEN** X's ID and name appear nowhere in the response

#### Scenario: Concepts joined only through hidden material are not grouped

- **WHEN** internal concepts A and B share a stored community only through confidential concept X, and a reader requests A's community
- **THEN** the response shows no community containing both A and B

#### Scenario: A visible concept left alone has no community

- **WHEN** a reader's view of a stored community leaves concept A with no visible edge to another visible member
- **THEN** `GET /graph/concepts/{A}/community` returns `200` with `community: null`

### Requirement: Community view IDs

A view community's ID SHALL be `uuid5` of a fixed namespace over the stored community ID and the sorted visible member IDs. Routes MUST NOT return a stored community ID, so a caller can't tell that two view communities came from one stored community.

#### Scenario: Pieces of one stored community are unlinkable

- **WHEN** a reader's view splits a stored community into two view communities
- **THEN** their IDs differ, and neither equals the stored community ID nor shares a prefix derived from it

### Requirement: Community labels from the caller's projection

A view community's label SHALL be the projected names of up to three members with the highest degree inside it, ties broken by name, joined by " · ". The label MUST use only names projected for the caller.

#### Scenario: A label never shows a hidden name

- **WHEN** the stored name of a member was written by a confidential source and a reader's projected name for it comes from a public source
- **THEN** the reader's label uses the public name

### Requirement: Community list route

`GET /graph/communities` (action `graph.read`) SHALL scan the first `graph.communities.list_scan_communities` stored communities of the current run in `community_id` order, sort the window's view communities by visible size, and page them, with `id`, `label`, `size`, `member_ids`, `summary`, `has_more` and `run.finished_at`. `has_more` SHALL count only visible view communities left in the window. Stored size MUST NOT affect order, presence or `has_more`, and no total is returned.

#### Scenario: The list carries no totals

- **WHEN** a reader requests `GET /graph/communities`
- **THEN** the response has no `total`, `community_count`, `concept_count` or `modularity` field, and each `size` counts only that view community's visible members

#### Scenario: No run yet

- **WHEN** no successful run exists
- **THEN** the route returns `200` with an empty `items` list and `run: null`

#### Scenario: Hidden members don't shape the list

- **WHEN** stored communities P and Q each show the reader 3 visible members, P has 400 hidden members and Q none, and both are among the first `list_scan_communities` stored communities
- **THEN** both are listed, and their order and `has_more` are the same as if P had no hidden members

### Requirement: Concept community route and fields

`GET /graph/concepts/{id}/community` (action `graph.read`) SHALL return the concept's view community with projected `nodes`, `edges`, `id`, `label` and `summary`. Traversal nodes and concept detail SHALL carry `community_id`, the view ID or null; traversal SHALL also return `communities` with `id`, `label` and `size` for each referenced view community. Once `communities` reaches `traverse_community_cap`, remaining returned nodes carry `community_id: null` with no cap flag (accepted residual).

#### Scenario: A hidden concept looks missing

- **WHEN** a reader requests the community of a concept they can't see
- **THEN** the response is `404` with `{"detail": "concept not found"}`, the body `GET /graph/concepts/{id}` gives for a missing concept

#### Scenario: Traversal nodes carry view IDs

- **WHEN** a caller traverses from a concept whose community they see
- **THEN** each returned node carries the `community_id` of its view community, or null, and `communities` holds the label and visible size of each referenced view community

#### Scenario: Traversal bounds the extra members it loads

- **WHEN** a traversal's returned nodes touch more than `graph.communities.traverse_community_cap` stored communities
- **THEN** its second decision loads at most that many, picked by returned nodes held, and nodes in the others carry `community_id: null` with no flag

#### Scenario: Hidden material doesn't choose traversal communities

- **WHEN** a hidden candidate node or a community's hidden members would change which communities load if counted
- **THEN** the communities loaded, and every returned node's `community_id`, are the same as without that hidden material

### Requirement: Disabled communities are not read

With `graph.communities.enabled` false, every community read SHALL behave as if no run exists, even when runs are stored: the list returns empty `items` and `run: null`, and `community_id` and `community` are null. `GET /graph/concepts/{id}/community` SHALL still give `404` for a hidden or missing concept and `503` when the decision fails.

#### Scenario: A stored run is ignored when disabled

- **WHEN** a successful run is stored and `OPENCG__GRAPH__COMMUNITIES__ENABLED=false`
- **THEN** `GET /graph/communities` returns empty `items` with `run: null`, `GET /graph/concepts/{id}/community` returns `community: null` for a visible concept, and traverse nodes carry `community_id: null`

#### Scenario: Disabled reads still hide concepts

- **WHEN** communities are disabled and a reader requests the community of a concept they can't see
- **THEN** the response is the same `404` a missing concept gives

### Requirement: Community reads fail closed

A community read whose entitlement decision fails SHALL return `503` with the generic `policy_unavailable` body and no community data.

#### Scenario: OPA is down

- **WHEN** OPA is unreachable and a caller requests `GET /graph/communities`
- **THEN** the response is `503 policy_unavailable` and names no community, concept or entity

### Requirement: Optional community summaries

When `graph.communities.summaries.enabled` is true, a run SHALL summarise up to `max_per_run` of its communities before it becomes current, store each summary under its run, reuse one whose ID and input fingerprint match by copying it, include only edges between prompt members, record with hash and classification every distinct current source or prompt-edge evidence entity, and store `source_count` as the count of distinct `entity_id` rows inserted.

#### Scenario: Summaries are off by default

- **WHEN** the job runs with default configuration
- **THEN** it makes no chat-model call and every `summary` field is null

#### Scenario: Unchanged inputs reuse the summary

- **WHEN** a community's ID and input fingerprint are unchanged since its summary was written
- **THEN** the run makes no chat call for it and counts `outcome="reused"`

### Requirement: Summary visibility

A summary SHALL be returned only when summaries are enabled, it belongs to the current run, the caller's view of its stored community is one view community holding every stored member, its loaded `community_summary_source` rows equal `source_count`, and every source is entitled and current. Otherwise `summary` MUST be null with no flag or count.

#### Scenario: One hidden source hides the summary

- **WHEN** one recorded source of a summary is `confidential:payments` and a reader lacks that role
- **THEN** the reader's response has `summary: null` and no field saying a summary exists

#### Scenario: A changed source hides the summary

- **WHEN** a recorded source entity's content hash changes after the summary was written
- **THEN** no caller sees that summary until a run writes a new one

#### Scenario: Visible names over hidden edge evidence

- **WHEN** a reader is entitled to every member's name source, but an edge line in the summary's prompt has only `confidential:*` evidence entities
- **THEN** the reader's response has `summary: null`

#### Scenario: A removed member hides the summary

- **WHEN** a member whose only sources are `confidential:legal` is tombstoned or demoted after the summary was written
- **THEN** neither a reader nor a caller holding the `legal` role sees that summary until a run writes a new one

#### Scenario: An entity serving as both contribution and evidence is counted once

- **WHEN** one entitled, current entity is both a member's `concept_source` and an intra-community edge's evidence in the prompt
- **THEN** `source_count` counts that `entity_id` once, matches the loaded `community_summary_source` rows, and the summary is returned

#### Scenario: An owner-set member's sources still gate the summary

- **WHEN** a prompt member has an owner-set name and description and only `confidential:*` current sources
- **THEN** a reader without that role gets `summary: null`

#### Scenario: A summary never outlives its run

- **WHEN** a new run reuses a community ID but writes no summary for it, or summaries are disabled while a summary is stored
- **THEN** every caller gets `summary: null` for that community

#### Scenario: A deleted source entity hides the summary

- **WHEN** a recorded source entity is deleted and its source row cascades away
- **THEN** the loaded sources no longer number `source_count`, and `summary` is null

### Requirement: Summary token accounting

Every summary chat call SHALL increment `opencg_tokens_total{stage="graph_community_summary",model,provider,tenant,direction}` and set the input and output token counts and model on its OTel span.

#### Scenario: A summary call is counted

- **WHEN** the job generates one summary
- **THEN** `opencg_tokens_total{stage="graph_community_summary",direction="in"}` and `direction="out"` both increase, and the span carries both token counts

### Requirement: Summaries are best-effort

A summary error or empty answer MUST NOT fail the run. The job SHALL log it, increment `opencg_community_summaries_total{outcome="error"}`, and continue with the next community.

#### Scenario: The chat model fails

- **WHEN** the chat model returns an error for one community
- **THEN** the run still succeeds, other communities are summarised, and the error counter increases by one

### Requirement: Community schema readiness

`/readyz` SHALL name `140_graph_communities.sql` when the community tables are missing.

#### Scenario: Migration not applied

- **WHEN** the pipeline starts against a database without `opencg.community_run`
- **THEN** `/readyz` fails and names `140_graph_communities.sql`
