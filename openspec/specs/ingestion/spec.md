# Ingestion

## Purpose

Ingest external knowledge through shared CLI and HTTP connector implementations with observable run status.

## Requirements

### Requirement: Connector framework

The ingestion service SHALL continue to expose connectors through both a CLI binary AND an HTTP surface as established by prior changes. Every connector SHALL implement one interface, `opencg_ingestion.connectors.base.Connector`, constructed per run with its source, the loaded configuration (which carries the tenant) and resolved secrets and used as a context manager, with these methods:

- `discover()` MUST list every current item of the source as item references whose `uri` is the item's stable `source_uri`;
- `list_changes(cursor)` MUST return a change set with the items changed since `cursor`, the source URIs deleted since it, the next cursor, and whether the listing is complete; with `cursor = None` it MUST return a complete listing. Its default implementation returns `discover()` as a complete listing;
- `fetch(ref)` MUST return the item as a `Document` whose `source_uri` equals `ref.uri`, whose `source` equals the connector's name and whose `entity_id` equals `uuid5(6e3a4d1e-0000-0000-0000-000000000001, "<tenant>:<source_uri>")` (today's git namespace and key, so existing IDs don't change), or `None` to skip the item;
- `chunk(document)` MUST return a chunk plan naming exactly one of the two chunkers below;
- `metadata(document)` MUST return the catalogue metadata stored on the document and its chunks, and an optional classification key.

Every connector MUST also declare, from its source's settings alone, the source URI prefix it owns: it MUST be `<connector name>://`, then at least one character other than `/`, ending in `/`. The framework MUST refuse to run a connector whose prefix breaks this, and MUST fail a run when a fetched document breaks the `fetch` rules above. A registry SHALL map each connector name to its class, and the name SHALL be the `source` of every entity it creates, the Qdrant collection its chunks are written to, and the `connector` label of its metrics.

File discovery for git delegates to `graphify.collect_files(target_path)`, and chunking is **type-aware**: code files (where `is_code_path(path)` is true) use symbol-level chunking over the file's single extraction from `graphifyy_adapter.extract_code_graph`, non-code files use the existing paragraph chunker. The connector framework MUST NOT bypass either path. Every newly-ingested document MUST be dispatched by its chunk plan to exactly one of the two chunkers; the default plan dispatches by extension, or to the paragraph chunker when the source sets `force_text`.

#### Scenario: Code file is dispatched to symbol chunker

- **WHEN** the git connector processes a file for which `is_code_path` is true (Python, TypeScript, Go, Rust, Java, etc.)
- **THEN** the file is extracted once with `graphifyy_adapter.extract_code_graph`
- **AND** chunking calls `chunk_code_by_symbols(path, body, graph=<that extraction>)`
- **AND** one chunk is produced per symbol (class, function, method)

#### Scenario: Markdown file is dispatched to paragraph chunker

- **WHEN** the git connector processes a `.md` file
- **THEN** chunking calls the existing `chunk_text(body)` paragraph chunker
- **AND** graphifyy's extractor is not invoked

#### Scenario: Forced text chunking

- **WHEN** a configured source sets `force_text: true` and its connector yields a `.py` document
- **THEN** the document is chunked by the paragraph chunker
- **AND** no code graph is written for it

#### Scenario: Invalid prefix is refused

- **WHEN** a connector registered as `fixture` declares the prefix `fixture:///` or `other://docs/`
- **THEN** its run fails before `list_changes` is called

#### Scenario: Document breaking the fetch rules fails the run

- **WHEN** a connector's `fetch` returns a document whose `entity_id` is not the stable ID of its `source_uri`
- **THEN** the run fails and its cursor is not advanced

#### Scenario: A registered connector writes under its own name

- **WHEN** a connector registered as `fixture` ingests one document with two chunks
- **THEN** the parent and both chunk entities have `source = "fixture"`
- **AND** both chunk points are upserted into the `<prefix>fixture` Qdrant collection with payload `source = "fixture"`

### Requirement: Git connector

The git connector SHALL clone the repo, derive stable entity IDs from `(tenant, source_uri)`, compute content hashes, and emit `GitDocument`s (an alias of the framework's `Document`). The one exception is a configured git source whose stored cursor equals the repository's current `HEAD` SHA: that run MUST NOT clone, and MUST return an empty change set (see `Git connector on the framework`). One-off runs, and configured runs whose `HEAD` has moved, clone and walk as before.

File discovery MUST use `graphify.collect_files(repo_path)` and honour `.graphifyignore`. Code files MUST use symbol-aware graphifyy chunking; non-code files MUST use the paragraph chunker. Per-file read or parse failures MUST log a structured warning and allow the ingest to continue. A failure to list the repository's files at all (`collect_files` or the text-file walk raising) MUST fail the run, because an empty file list would make the removal sweep tombstone the whole repository.

The git connector's per-chunk pipeline SHALL gain a final step that calls `extract_for_chunk` after the chunk's vector is upserted into Qdrant. The extraction step MUST run synchronously in the same chunk loop and MUST be wrapped in try/except so a single failure does not abort the ingest.

The connector MUST NOT block on extraction longer than the configured `extraction.timeout_seconds` (default 30). Exceeding the timeout cancels the extractor call, logs the timeout, and proceeds to the next chunk.

#### Scenario: Discovery uses graphifyy's language-aware filter

- **WHEN** the git connector ingests a repo that contains `.kt` (Kotlin) and `.swift` files
- **THEN** the Kotlin and Swift files appear in the document stream
- **AND** the connector code contains no extension allow-list

#### Scenario: `.graphifyignore` is respected

- **WHEN** the cloned repo contains a `.graphifyignore` file listing `vendor/`
- **THEN** files under `vendor/` are not yielded by the connector

#### Scenario: Per-file parse failure does not abort the ingest

- **WHEN** reading or extracting a single corrupted file raises
- **THEN** the connector logs a structured warning naming the path
- **AND** the surrounding files in the same repo are still ingested

#### Scenario: Extraction runs after vector upsert

- **WHEN** the git connector processes a chunk that produces an embedding successfully
- **THEN** the embedding is upserted to Qdrant
- **AND** `extract_for_chunk` is then called for the same chunk

#### Scenario: Extraction timeout does not stop the ingest

- **WHEN** the chat model hangs and the extractor times out on chunk N
- **THEN** chunk N's catalog row and Qdrant point remain in place
- **AND** the connector continues to chunk N+1
- **AND** a structured warning is logged naming the chunk's `entity_id`

#### Scenario: A failed file listing fails the run

- **WHEN** listing a configured git source's files raises
- **THEN** the run fails and the source's stored cursor is unchanged

#### Scenario: Unchanged configured source skips the clone

- **WHEN** a configured git source's stored cursor equals the remote `HEAD` SHA
- **THEN** the git connector does not clone and yields no documents

#### Scenario: Whole-repository discovery failure fails the run

- **WHEN** `collect_files` raises for the cloned repository
- **THEN** the connector raises instead of yielding an empty document stream
- **AND** the run fails with an error

### Requirement: Ingestion HTTP surface

The ingestion service SHALL expose the following HTTP endpoints on port `8100`:

- `GET /healthz` - liveness, returns `{"status":"ok"}`.
- `GET /readyz` - readiness; returns `200` once the underlying storage (Postgres + Qdrant + Ollama embeddings) is reachable.
- `GET /connectors` - returns a JSON array of `{name, supported, reason?, sources}` entries, built from the connector registry. `git`, `custom-api` and `web` MUST have `supported = true`. `confluence` MUST have `supported = false` with a `reason` naming the change that will implement them, and `sources = []`. `sources` lists the connector's configured sources with their status (see `Connector and source status`).
- `POST /run/git` - body `{"repo_url": <string>, "classification"?: <string>}`. MUST return `{run_id, status}` immediately and execute the git ingest in a background task in the caller's tenant using the same `pipeline_runner.run` code path as the CLI, which runs a one-off git source through the connector framework.
- `GET /runs/recent` - returns the caller's tenant's 100 most recent runs, newest first, as `[{run_id, connector, repo, source, trigger, started_at, finished_at, status, parents, chunks, tombstoned, embed_errors, error, classification, requested_by}]`, read from the durable run history, including the runs the scheduler starts. It MUST NOT return another tenant's runs. `tombstoned` MUST be the number of entities the run's removal sweep tombstoned, and null until the run succeeds or when the sweep was skipped.
- `GET /runs` - the paged run history (see `Paged run history`).

`classification` MUST default to `internal` and MUST match `public`, `internal` or `confidential:<domain>` where `<domain>` is lowercase letters, digits and hyphens; any other value MUST be rejected with `400`. Every parent and chunk entity created by the run MUST carry that classification in the catalogue and in the vector payload. The CLI MUST accept the same value through a `--classification` option.

In `oidc` mode, every endpoint except `/healthz` and `/readyz` MUST require a valid access token, `GET /connectors`, `GET /runs/recent` and `GET /runs` MUST be authorized as `ingestion.read`, and `POST /run/git` MUST be authorized as `ingestion.run` through the shared OPA client, with denials recorded in `opencg.access_audit_log`. `requested_by` MUST be the authenticated principal (the stub principal in `none` mode). The run's removal-sweep audit rows MUST carry that principal, its roles and its authentication method.

#### Scenario: Health endpoints

- **WHEN** the ingestion service is up
- **THEN** `GET /healthz` returns `200` with `{"status":"ok"}`
- **AND** `GET /readyz` returns `200` only when the storage backends are reachable

#### Scenario: Connectors enumeration

- **WHEN** a client calls `GET /connectors`
- **THEN** the response contains `git`, `custom-api` and `web` with `supported = true` and a `sources` list
- **AND** the response contains `confluence` with `supported = false`, a `reason` field and `sources = []`

#### Scenario: Run lifecycle observable via /runs/recent

- **WHEN** a `POST /run/git` triggers a background run that eventually succeeds
- **THEN** `GET /runs/recent` shows the run progressing through `queued → running → succeeded`
- **AND** the final entry carries the populated `parents`, `chunks` and `tombstoned` counts

#### Scenario: Run failure surfaces error

- **WHEN** a `POST /run/git` triggers a background run that fails (e.g. unreachable repo)
- **THEN** the `/runs/recent` entry for that run reaches `status = failed`
- **AND** the entry carries a non-empty `error` string

#### Scenario: Classified run

- **WHEN** a client with `ingestion.run` permission posts `{"repo_url": "<fixture>", "classification": "confidential:legal"}`
- **THEN** every entity created by the run has `classification = "confidential:legal"` in the catalogue and in its Qdrant payload

#### Scenario: Invalid classification is rejected

- **WHEN** a client posts `{"repo_url": "<fixture>", "classification": "Top Secret"}`
- **THEN** the response is `400` and no run is queued

#### Scenario: Direct call without permission is refused

- **WHEN** in `oidc` mode a reader-only principal calls `POST /run/git` on port 8100 directly
- **THEN** the response is `403`, no run is queued, and an `access_audit_log` row records the denial

#### Scenario: Sweep audit rows name the requester

- **WHEN** principal `alice` with role `admin` in `oidc` mode posts a run that tombstones a removed file
- **THEN** each of the run's `entity.tombstone` audit rows records `principal = "alice"`, `roles` containing `admin`, `auth_method = "oidc"` and `service = "ingestion"`

#### Scenario: Run lands in the caller's tenant

- **WHEN** an `acme` admin posts `{"repo_url": "<fixture>"}` to `POST /run/git`
- **THEN** every catalogue row, vector payload, concept and edge written by the run carries tenant `acme`

#### Scenario: Run history is scoped to the caller's tenant

- **WHEN** `acme` triggers a run and a `default` caller calls `GET /runs/recent`
- **THEN** the `acme` run does not appear in the `default` caller's response

### Requirement: Symbol-level code chunking

The ingestion service SHALL provide `chunk_code_by_symbols(path, source_text, *, graph=None) -> list[Chunk]`. The function MUST:

1. Use `graph`, the file's `{nodes, edges}` from graphifyy, when the caller passes it. Only when `graph` is omitted, call `graphifyy_adapter.extract_code_graph(path)` to obtain it.
2. For each symbol node, extract the source-text span between the symbol's start and end lines.
3. Yield one `Chunk` per symbol, in document order, with chunk metadata including the symbol's stable id (`<file stem>_<class>_<method>` shape, e.g. `checks_greeter_greet`), the symbol kind (`class` / `function` / `method`), and the start/end line numbers.

Edge handling:
- Symbols smaller than the configured `min_symbol_chars` (default 50) MUST be merged with adjacent symbols in the same scope, up to `target_chars` (default 2000).
- Symbols larger than the configured `max_symbol_chars` (default 8000) MUST be split by the paragraph chunker, with each sub-chunk carrying the parent symbol's id.
- Files that produce zero symbols (e.g., a config-heavy YAML script that ended up in the code path by extension) MUST fall back to the paragraph chunker for the whole file. A symbol here is a node with a line number: stub nodes and other nodes without one don't count, and a file whose symbol pass yields no chunk also falls back.

`is_code_path` MUST return false for every extension the git connector ingests as text: Markdown, reStructuredText, plain text, YAML, TOML, JSON, INI, HTML and stylesheets (`.css`, `.scss`, `.sass`). It MUST compare these case-insensitively, as the git connector does. This holds even when graphifyy's extractor table lists the extension.

#### Scenario: One chunk per Python function

- **WHEN** the symbol chunker processes a Python file with three top-level functions
- **THEN** three chunks are yielded, each spanning exactly one function's source range

#### Scenario: Tiny adjacent symbols merge

- **WHEN** a class has five getter methods of less than 50 characters each
- **THEN** the chunker merges them into one or two chunks that stay under `target_chars`
- **AND** the merged chunk's metadata lists all included symbol ids

#### Scenario: Oversized symbol is paragraph-split

- **WHEN** a single function body exceeds 8000 characters
- **THEN** the chunker emits multiple chunks, each tagged with the parent symbol's id
- **AND** each sub-chunk stays at or under 2000 characters

#### Scenario: File with no symbols falls back

- **WHEN** the symbol chunker is invoked on a Python file that contains only top-level statements (no defs, no classes)
- **THEN** the paragraph chunker is invoked on the whole file body
- **AND** no symbol metadata is attached to the resulting chunks

#### Scenario: File with only stub nodes falls back

- **WHEN** the symbol chunker is given a graph for `consts.py` whose only nodes are the module node at `L1` and a stub node `{"label": "Path", "source_file": "", "source_location": ""}`
- **THEN** the paragraph chunker is invoked on the whole file body
- **AND** at least one chunk is returned

#### Scenario: A passed graph is not extracted again

- **WHEN** the caller passes `graph` to `chunk_code_by_symbols`
- **THEN** graphifyy's extractor is not called
- **AND** the chunks' symbol ids are ids of nodes in `graph`

#### Scenario: Stylesheet stays on the paragraph chunker

- **WHEN** the git connector processes `src/app/globals.css` or `docs/Site.CSS`
- **THEN** `is_code_path` returns false and the paragraph chunker handles it

### Requirement: Re-extract CLI subcommand

The `opencg-ingest` CLI SHALL gain a `re-extract` subcommand that walks every chunk in the catalog (filtered optionally by `--source` and `--since`) and runs `extract_for_chunk` against each. The subcommand SHALL be idempotent: it MUST skip a chunk only when `opencg.entity_graph_state` holds a record for the chunk's current `content_hash` and `classification` with the current or a newer extractor version. A `--force` option MUST re-extract every selected chunk regardless. It SHALL respect the same `extraction.timeout_seconds` and best-effort error handling as the connector hook.

#### Scenario: Re-extract uses latest version filtering

- **WHEN** the operator runs `opencg-ingest re-extract --source git` and the configured `extractor_version` is `v2`
- **THEN** chunks with an `entity_graph_state` record at `v2` for their current content and classification are skipped
- **AND** chunks with no record, an older version, or a record for other content or classification are re-extracted

#### Scenario: Legacy chunks without edges are re-extracted

- **WHEN** a chunk extracted before graph extraction records existed yielded concepts but no edges
- **THEN** a plain `re-extract` processes it

#### Scenario: Forced re-extract

- **WHEN** the operator runs `opencg-ingest re-extract --force`
- **THEN** every selected chunk is re-extracted, including chunks with a current record

#### Scenario: Re-extract is best-effort

- **WHEN** the chat model fails on a single chunk during re-extract
- **THEN** the CLI continues with the next chunk
- **AND** logs a summary at the end with succeeded / failed / skipped counts

### Requirement: Bounded Git ingestion

The Git ingestion CLI SHALL accept optional positive integer limits for maximum documents and maximum chunks. With neither limit supplied, ingestion MUST retain its existing unlimited behavior.

Document selection MUST follow deterministic connector discovery order. Once the document limit is reached, no additional parent entity may be inserted. Once the chunk limit is reached, no additional chunk entity may be inserted, embedded, vector-upserted, or graph-extracted. The CLI summary MUST report the applied limits and whether the run was truncated.

#### Scenario: Default ingestion remains unlimited

- **WHEN** the operator runs the Git ingestion CLI without document or chunk limits
- **THEN** every discovered document and chunk is processed according to the existing connector contract
- **AND** the summary does not report truncation

#### Scenario: Document limit stops new files

- **WHEN** the operator ingests a repository with `--max-documents 1`
- **THEN** exactly one parent document is processed
- **AND** no parent or chunk from a second document is inserted
- **AND** the summary reports document truncation

#### Scenario: Chunk limit stops all downstream work

- **WHEN** the operator ingests a repository with `--max-chunks 2`
- **THEN** at most two chunk entities are inserted
- **AND** at most two embedding, vector-upsert, and text-extraction operations occur
- **AND** the summary reports chunk truncation

#### Scenario: Invalid limits are rejected

- **WHEN** the operator supplies zero or a negative document or chunk limit
- **THEN** the CLI exits before cloning with a validation error naming the invalid option

### Requirement: Embedded document text

When `retrieval.basics.document_profile` is on, ingestion SHALL embed each text chunk as `embeddings.profile.document_prefix` followed by `embeddings.profile.document_template`, filled with the document title, the chunk's heading path and the chunk text. It SHALL leave out template lines whose fields all come out empty, and blank lines before any text, and keep literal lines. The catalogue `body` and the Qdrant payload `text` MUST remain the raw chunk text.

#### Scenario: Chunk with a title and headings

- **WHEN** a chunk of a document titled "Learning and Development: Unit Overview" starts under the headings `Learning and Development: Unit Overview > Services`, with profile `nomic-v1`
- **THEN** the embedded input begins with `search_document: Learning and Development: Unit Overview`, followed by the heading path line and the chunk text
- **AND** the stored body and payload text equal the chunk text alone
- **AND** the payload's `embed_profile` is `nomic-v1`

#### Scenario: Chunk with no headings

- **WHEN** a chunk has no heading path
- **THEN** the embedded input contains the prefix, the title and the chunk text, with no empty heading line

#### Scenario: Literal template text

- **WHEN** the template is `Passage:` on one line and `{text}` on the next
- **THEN** the embedded input contains `Passage:` followed by the chunk text

### Requirement: Embedding profile recorded on every point

When `retrieval.basics.document_profile` is on, every point's payload MUST carry `embed_profile` set to `embeddings.profile.name`, and `embed_profile_fingerprint` set to a hash of the document prefix and template.

#### Scenario: Profile and fingerprint in the payload

- **WHEN** a chunk is ingested with profile `nomic-v1`
- **THEN** the payload's `embed_profile` is `nomic-v1`
- **AND** its `embed_profile_fingerprint` changes when the document prefix or template changes, and not otherwise

### Requirement: Document template fields

The document template MUST use only the fields `{title}`, `{heading_path}` and `{text}`, each without a conversion or format spec, and MUST contain `{text}`. The configuration loader MUST reject any other template, so ingestion never starts with it.

#### Scenario: Unknown template field

- **WHEN** the template contains `{section}`
- **THEN** the configuration fails to load, naming the unknown field
- **AND** no ingest starts

#### Scenario: Template field with a conversion or format spec

- **WHEN** the template contains `{text!x}`, `{text:d}`, `{text:.0}` or `{text:{missing}}`
- **THEN** the configuration fails to load, naming the field
- **AND** no ingest starts

### Requirement: Markdown heading path on text chunks

The text chunker SHALL record, for each chunk of a Markdown file, the path of Markdown ATX headings (levels 1 to 4) in force at the chunk's start, joined with ` > `, in the chunk's `heading_path` metadata. Code chunks, including text chunks of a code file, and chunks of other text files MUST NOT get a heading path.

#### Scenario: Nested headings

- **WHEN** a chunk starts in a section under `# Policy`, `## Limits` and `### Wire transfers`
- **THEN** its `heading_path` is `Policy > Limits > Wire transfers`

#### Scenario: A heading resets its level

- **WHEN** a `## Exceptions` heading follows `### Wire transfers` under `## Limits`
- **THEN** a chunk starting after it has `heading_path` `Policy > Exceptions`

#### Scenario: Comments in code and configuration files

- **WHEN** a Python or YAML file contains a line starting with `# `
- **THEN** none of its chunks has a heading path

### Requirement: Heading path through code fences and long paragraphs

The heading tracker MUST ignore headings inside fenced code blocks and YAML front matter. A fence MUST close only on a fence of the same character that is at least as long, with nothing after it. When a paragraph longer than the chunk size is sliced, each slice MUST take the path in force at its own start.

#### Scenario: Heading-like line in a code block

- **WHEN** a fenced code block contains a line starting with `# `
- **THEN** the heading path is unchanged by it

#### Scenario: A longer fence holds a shorter one

- **WHEN** a four-backtick fence contains a three-backtick fence and, after it, a line starting with `## `
- **THEN** the heading path is unchanged by that line

#### Scenario: Heading inside a sliced paragraph

- **WHEN** a paragraph longer than the chunk size contains a `## Exceptions` line under `# Policy`
- **THEN** a slice starting after that line has `heading_path` `Policy > Exceptions`

### Requirement: Document title from content

When `retrieval.basics.document_profile` is on, the git connector SHALL set a Markdown document's title to its YAML front-matter `title`, or else its first level-1 heading, or else its relative path. Front matter MUST be recognised with LF or CRLF line endings, and front matter that does not parse MUST NOT stop the ingest. When the switch is off, every document's title SHALL be its relative path. Chunk titles SHALL be the document title followed by ` (chunk <n>)`. Source URIs MUST NOT change.

#### Scenario: Front-matter title

- **WHEN** a Markdown file at `procedures/nsf.md` has front matter `title: "NSF Fee Procedure"`
- **THEN** its catalogue title is `NSF Fee Procedure`
- **AND** its source URI still ends with `procedures/nsf.md`

#### Scenario: No title anywhere

- **WHEN** a file has no front matter and no level-1 heading
- **THEN** its catalogue title is its relative path

#### Scenario: Impossible date in front matter

- **WHEN** a Markdown file's front matter has `updated: 2025-02-30` and a `title`
- **THEN** its catalogue title is that `title`
- **AND** the rest of the repository is ingested

#### Scenario: Switch off

- **WHEN** `retrieval.basics.document_profile` is off and a Markdown file has a front-matter `title`
- **THEN** its catalogue title is its relative path

### Requirement: Entity description precedence

Ingestion SHALL set each document's `description`, with no model call, from the first of: front-matter `summary`; front-matter `description`; for Markdown, `.txt` and `.rst`, the first prose paragraph; for code and configuration files, the docstring or leading comment. Otherwise it MUST be null. `metadata.description_source` MUST record `front_matter`, `first_paragraph`, `docstring` or `comment`, and be absent when null.

#### Scenario: Front-matter summary wins

- **WHEN** a Markdown file has front matter with `summary: "How employees report suspected wrongdoing in confidence."` and a prose paragraph after its heading
- **THEN** the document's `description` is `How employees report suspected wrongdoing in confidence.`
- **AND** `metadata.description_source` is `front_matter`

#### Scenario: Description key used when there is no summary

- **WHEN** a Markdown file's front matter has `description: "Runbook for wire repairs."` and no `summary`
- **THEN** the document's `description` is `Runbook for wire repairs.`

#### Scenario: No source gives null

- **WHEN** a `.json` file is ingested
- **THEN** its `description` is null
- **AND** its metadata has no `description_source` key

### Requirement: First prose paragraph

The first prose paragraph SHALL be the first blank-line-separated paragraph after any front matter that is not a heading, fenced or indented code, a list, a table, a blockquote or HTML, and is at least 40 characters once made plain. A paragraph whose every line is a `Label: value` or `**Label:** value` line MUST be skipped. Front matter MUST be skipped even when its YAML does not parse.

#### Scenario: Label block skipped

- **WHEN** a Markdown file has no front matter and reads `# Sanctions Screening Tuning`, then the lines `Owner: Head of Compliance Systems` and `Version: 3.1`, then a paragraph starting `This document records the match-score thresholds`
- **THEN** its `description` starts with `This document records the match-score thresholds`
- **AND** `metadata.description_source` is `first_paragraph`

#### Scenario: Short and structural paragraphs skipped

- **WHEN** a Markdown file's body is a heading, the paragraph `Draft.`, a table, a fenced code block, then a 90-character prose paragraph
- **THEN** its `description` is that prose paragraph

#### Scenario: Unparseable front matter

- **WHEN** a Markdown file's front matter is invalid YAML and a prose paragraph follows it
- **THEN** its `description` is that paragraph, not any text from the front matter

### Requirement: Code and configuration descriptions

For Python, the description SHALL be the module docstring, else the docstring of the text's single top-level function or class. For other code and configuration files with a comment syntax, it SHALL be the first comment block at the top (consecutive `//`, `#` or `--` lines, or one `/* */` block) after any shebang. A block containing `Copyright`, `SPDX-License-Identifier` or `Licensed under` MUST be skipped.

#### Scenario: Python module docstring

- **WHEN** a Python file starts with the docstring `"""Small code fixture for deterministic Graphifyy extraction."""`
- **THEN** its `description` is `Small code fixture for deterministic Graphifyy extraction.`
- **AND** `metadata.description_source` is `docstring`

#### Scenario: Licence header skipped

- **WHEN** a TypeScript file starts with a `/* Copyright … Licensed under … */` block followed directly by `// Retries pipeline calls with backoff.`
- **THEN** its `description` is `Retries pipeline calls with backoff.`
- **AND** `metadata.description_source` is `comment`

### Requirement: Description is plain and at most 300 characters

A description SHALL be one line of plain text: inline Markdown removed (emphasis, backticks, link targets, images) and whitespace collapsed. It MUST be at most 300 characters. Longer text MUST be cut after the last sentence end within 300 characters when that keeps at least 120 characters, else at the last word boundary, ending with `…`.

#### Scenario: Clipped at a sentence

- **WHEN** the chosen paragraph is 460 characters with sentence ends at characters 150 and 280
- **THEN** the description is the first 280 characters, ending with the second sentence's full stop

#### Scenario: Inline Markdown removed

- **WHEN** the chosen paragraph is `It applies the *AML Programme Summary* to [payment flows](flows.md).`
- **THEN** the description is `It applies the AML Programme Summary to payment flows.`

### Requirement: Chunk descriptions

Each chunk SHALL get a description derived from its own text by the first-paragraph rule (text chunks) or the code rule (code chunks), with the same 300-character limit. A chunk's description MUST NOT come from front matter or from its parent's description, and is null when its text yields none.

#### Scenario: Chunk with prose

- **WHEN** a Markdown chunk under heading path `Runbook > Escalation` starts with a prose paragraph
- **THEN** the chunk's `description` is that paragraph, made plain and clipped

#### Scenario: Chunk that is only a table

- **WHEN** a Markdown chunk contains only a heading and a table
- **THEN** the chunk's `description` is null

### Requirement: Parsed front matter in metadata

Ingestion SHALL store, on document rows only, `metadata.front_matter` with these front-matter keys when present: `id`, `doc_type`, `division`, `version`, `effective`, `review`, `related`, `refers_to`, `supersedes`, `superseded_by`, `policies`, `systems`, `products`, `committees`. Each value MUST be a string of at most 200 characters or a flat list of at most 50 such strings; others are dropped. The object MUST be at most 4 KB.

#### Scenario: Corpus front matter

- **WHEN** a document's front matter has `doc_type: policy`, `version: "2.0"`, `effective: 2026-04-01` and `related: [a, b]`
- **THEN** `metadata.front_matter` is `{"doc_type": "policy", "version": "2.0", "effective": "2026-04-01", "related": ["a", "b"]}`

#### Scenario: Unknown and nested keys dropped

- **WHEN** a document's front matter has `audience: staff` and `approvals: {cfo: yes}`
- **THEN** `metadata.front_matter` has neither key

#### Scenario: Chunks carry no front matter

- **WHEN** a document with front matter is chunked
- **THEN** no chunk row's metadata has a `front_matter` key

### Requirement: Front-matter classification is never used

Ingestion MUST NOT store front-matter `classification` in metadata or use it for the entity's classification; the run's classification SHALL remain the only one. `metadata.front_matter` MUST NOT contain `title`, `summary`, `description` or `owner`, which are stored in their own fields.

#### Scenario: Declared classification differs from the run

- **WHEN** a document declaring `classification: confidential:hr` in front matter is ingested with `--classification internal`
- **THEN** the entity's `classification` is `internal`
- **AND** `metadata.front_matter` has no `classification` key

### Requirement: Front-matter owner

When a document's front matter has a string `owner` of at most 200 characters, ingestion SHALL write it to the entity's `owner` column on the document row and on each of its chunk rows. Otherwise `owner` MUST be null.

#### Scenario: Owner on document and chunks

- **WHEN** a document with front matter `owner: "Chief Human Resources Officer"` is ingested into three chunks
- **THEN** the document row and all three chunk rows have `owner = 'Chief Human Resources Officer'`

### Requirement: Description work never fails an ingest

An error while deriving a description or parsing front matter MUST NOT fail the ingest. The affected entity SHALL get a null description and no `metadata.front_matter`, ingestion SHALL log a warning with its source URI, and the run SHALL continue.

#### Scenario: Derivation error

- **WHEN** the description function raises for one file in a run of ten
- **THEN** that file's entity has a null `description`
- **AND** the run succeeds with ten documents

### Requirement: Description backfill subcommand

The ingestion CLI SHALL provide `backfill-descriptions [--dry-run]`, exposed as `make backfill-descriptions`, which recomputes description, `description_source`, `front_matter` and owner from each stored row's `body`, tombstoned rows included. It MUST update only rows whose values differ, MUST NOT change any other column, and SHALL print rows read, rows changed and counts by source.

#### Scenario: Backfill is idempotent

- **WHEN** `make backfill-descriptions` runs twice on the same catalogue
- **THEN** the second run reports 0 rows changed

#### Scenario: Backfill leaves other columns alone

- **WHEN** the backfill updates a row's description
- **THEN** that row's `updated_at`, `content_hash`, `body`, `title`, `classification` and `tombstoned_at` are unchanged

#### Scenario: Missing column

- **WHEN** the backfill runs before `096_entity_description.sql` is applied
- **THEN** it exits non-zero naming `096_entity_description.sql` and writes nothing

#### Scenario: Dry run

- **WHEN** the backfill runs with `--dry-run`
- **THEN** it prints the counts and writes no row

### Requirement: Retrieval inputs unchanged by descriptions

Descriptions, `metadata.front_matter` and `owner` MUST NOT change the embedded text, the Qdrant payload, the keyword-search column or `content_hash`, which SHALL remain the SHA-256 of the file's bytes.

#### Scenario: Same embedded text and hash

- **WHEN** a Markdown file with front matter is ingested before and after this change
- **THEN** each chunk's embedded text and Qdrant payload are byte-for-byte identical
- **AND** the document's `content_hash` is identical

### Requirement: Configured sources

The ingestion service SHALL read configured sources from `ingestion.sources` in `opencg.yaml`. Each source MUST have a unique `name` of lowercase letters, digits and hyphens (at most 63 characters) and a `connector`. It MAY have `classification` (default `internal`), `classification_map`, `force_text`, `schedule`, `retry`, `secrets` and `options`. The `ingestion.git.repos` setting SHALL be removed.

#### Scenario: Valid source loads

- **WHEN** `ingestion.sources` holds a git source named `handbook` with `options.repo_url` set and `schedule.every_minutes: 60`
- **THEN** the ingestion service starts
- **AND** `GET /connectors` lists `handbook` under `git`

#### Scenario: Duplicate names are rejected

- **WHEN** two sources are both named `handbook`
- **THEN** the configuration fails to load, naming `handbook`

#### Scenario: Invalid name is rejected

- **WHEN** a source is named `Hand Book`
- **THEN** the configuration fails to load, naming the source

### Requirement: Source settings are checked at startup

The config loader MUST reject a source with a `classification` or map value that is not `public`, `internal` or `confidential:<domain>`, `every_minutes` below 5, or retry settings outside `1 <= max_attempts <= 10` and `1 <= initial_backoff_seconds <= max_backoff_seconds <= 86400`. The ingestion service, and the CLI's `source` command, MUST refuse to start, naming the source and field, on an unknown connector, invalid `options` or an unreferenced required secret.

#### Scenario: Unknown connector stops startup

- **WHEN** a source names `connector: gopher`
- **THEN** the ingestion service and `opencg-ingest source` fail to start with an error naming the source and `connector`

#### Scenario: Invalid options stop startup

- **WHEN** a git source has no `options.repo_url`
- **THEN** startup fails with an error naming the source and `options.repo_url`

#### Scenario: Invalid classification is rejected

- **WHEN** a source has `classification: Top Secret`, or a `classification_map` value `secret`
- **THEN** the configuration fails to load, naming the source

#### Scenario: Interval too short

- **WHEN** a source has `schedule.every_minutes: 1`
- **THEN** the configuration fails to load, naming the source and `every_minutes`

#### Scenario: Retry settings out of range

- **WHEN** a source has `retry: {max_attempts: 0}`, or `initial_backoff_seconds: 600` with `max_backoff_seconds: 60`
- **THEN** the configuration fails to load, naming the source and the retry field

#### Scenario: One-off git runs ignore the sources

- **WHEN** `ingestion.sources` names an unknown connector and the operator runs `opencg-ingest git <url>`
- **THEN** the one-off run proceeds as before

### Requirement: Source secrets are references

A source's `secrets` SHALL map each secret name to a reference with exactly one of `env` (an environment variable name) or `file` (a file path). A plain string value, or a reference with both or neither key, MUST fail the configuration check. References MUST be resolved at the start of every run, and a file's trailing newline MUST be stripped.

#### Scenario: Secret read from the environment

- **WHEN** a source references `api_key: {env: OPENCG_SOURCE_TEST_KEY}` and the variable is set
- **THEN** the connector receives the value at the start of the run

#### Scenario: Secret read from a file

- **WHEN** a source references `api_key: {file: <path>}` and the file holds the value followed by a newline
- **THEN** the connector receives the value without the newline

#### Scenario: Literal secret is rejected

- **WHEN** a source has `secrets: {api_key: "<API_KEY>"}`
- **THEN** the configuration fails to load, naming the source and `api_key`

### Requirement: Secret values never leave the run

A missing secret MUST fail the run with an error naming the secret and its variable or path, never a value. Secret values MUST NOT reach Postgres, run records, logs, metrics, spans or any endpoint. Before an error is logged, stored or raised, every resolved value of four or more characters in it MUST become `***`. When the run resolved a secret, the raised error MUST NOT chain the original; the run span MUST NOT record the raw exception.

#### Scenario: Missing secret fails the run without a value

- **WHEN** a run starts and the referenced environment variable is unset
- **THEN** the run fails with an error naming the secret and the variable

#### Scenario: Secret in an error is redacted

- **WHEN** a connector raises an error whose message contains a resolved secret value
- **THEN** the stored `last_error`, the run record's `error` and the logged message contain `***` in its place and not the value
- **AND** the exception the caller receives has the redacted message and no `__cause__` or `__context__`

### Requirement: Source state is saved in Postgres

The ingestion service SHALL keep one row per tenant and configured source in `opencg.connector_state`, created by the re-runnable `infra/postgres/init/110_connector_state.sql`, holding the cursor, the settings fingerprint, the last run's finish time, status and error, the last success time and the count of consecutive failures. The row MUST be upserted at the end of every run of the source. One-off runs (`POST /run/git`, `opencg-ingest git`) MUST NOT read or write it.

#### Scenario: State saved after a run

- **WHEN** a run of the `handbook` source succeeds
- **THEN** its `connector_state` row has `last_status = "succeeded"`, `consecutive_failures = 0` and `last_success_at` set

#### Scenario: One-off runs keep no state

- **WHEN** `POST /run/git` ingests a repository
- **THEN** no `connector_state` row is read or written

#### Scenario: Missing table reported by readiness

- **WHEN** the table does not exist on an existing volume
- **THEN** `/readyz` responds `503` naming `110_connector_state.sql`

### Requirement: Incremental sync cursor

Each run of a configured source SHALL pass its stored cursor to `list_changes`. It MUST save the cursor the change set returns only when every changed item was inside the prefix and fetched without an error, every chunk was embedded without an error, the run was not truncated and the deletion pass committed; otherwise it MUST keep the previous cursor.

#### Scenario: Cursor advances after a clean run

- **WHEN** a configured source's run fetches every changed item and its change set returns cursor `c2`
- **THEN** `connector_state.cursor` for the source becomes `c2`
- **AND** the next run calls `list_changes("c2")`

#### Scenario: A failed item holds the cursor

- **WHEN** a run starts from cursor `c1` and fetching one changed item raises
- **THEN** the other items are ingested
- **AND** the stored cursor stays `c1`

#### Scenario: An item outside the prefix holds the cursor

- **WHEN** a run starts from cursor `c1` and its change set lists an item outside the connector's prefix
- **THEN** the item is not fetched and the stored cursor stays `c1`

#### Scenario: An embedding failure holds the cursor

- **WHEN** a run starts from cursor `c1` and the embedding call fails for one chunk
- **THEN** the run succeeds with `embed_errors = 1`
- **AND** the stored cursor stays `c1`

#### Scenario: A failed run holds the cursor

- **WHEN** a run starts from cursor `c1` and raises before it finishes
- **THEN** the stored cursor stays `c1`, `last_status` is `failed` and `consecutive_failures` increases by one

### Requirement: Settings changes force a full run

The settings fingerprint MUST cover the connector, options, classification settings, `force_text`, the embedding model and profile, and `retrieval.basics.document_profile`, and MUST NOT cover secrets, schedule or retry. When the stored fingerprint differs from the current one, the run MUST start with no cursor. The fingerprint MUST be saved only together with an advanced cursor, so a run that holds the cursor also keeps the old fingerprint.

#### Scenario: A classification change forces a full run

- **WHEN** a source's classification changes from `internal` to `confidential:legal` and its stored cursor is `c1`
- **THEN** the next run calls `list_changes(None)`
- **AND** every document it ingests has `classification = "confidential:legal"`

#### Scenario: A failed full run keeps the old fingerprint

- **WHEN** a run after a classification change fails part-way
- **THEN** the stored cursor and fingerprint are the old ones
- **AND** the next run again calls `list_changes(None)`

#### Scenario: A schedule change keeps the cursor

- **WHEN** only a source's `schedule.every_minutes` changes
- **THEN** the next run calls `list_changes` with the stored cursor

### Requirement: Classification per source

Every document a configured source ingests SHALL carry the source's `classification`, unless the source has a non-empty `classification_map` (an empty map counts as none). With a map, a document whose connector-supplied classification key is in the map MUST carry the mapped classification. The resolved classification MUST be written on the parent entity, every chunk entity and every vector payload.

#### Scenario: Source classification applies

- **WHEN** a source with `classification: confidential:hr` and no map ingests a document
- **THEN** the document, its chunks and their vector payloads have `classification = "confidential:hr"`

#### Scenario: Empty map counts as none

- **WHEN** a source has `classification: internal` and `classification_map: {}`
- **THEN** every document it ingests has `classification = "internal"`

#### Scenario: Mapped key

- **WHEN** a source has `classification_map: {finance: "confidential:finance"}` and a document's key is `finance`
- **THEN** the document and its chunks have `classification = "confidential:finance"`

### Requirement: Unmapped classification keys are skipped

When a source has a non-empty `classification_map`, a document whose classification key is missing from the map or `None` MUST NOT be ingested under any classification. It MUST be logged with its source URI and counted in `opencg_ingestion_skipped_total{reason="unmapped_classification"}`, and any live copy ingested earlier MUST be tombstoned through the audited path with `reason = unmapped_classification`.

#### Scenario: Unmapped key is skipped

- **WHEN** a source has a classification map and a document's key is not in it
- **THEN** no entity or vector is written for the document
- **AND** `opencg_ingestion_skipped_total{reason="unmapped_classification"}` increases by one

#### Scenario: A copy from before the map is withdrawn

- **WHEN** a document was ingested before its source had a map, and the new map doesn't cover its key
- **THEN** its live document and chunks are tombstoned, each with an audit row whose `reason` is `unmapped_classification`

### Requirement: Reported deletions are tombstoned

After a run ingests its changed items, the ingestion service SHALL tombstone every source URI in the change set's `deleted` list that is not also among its changed items: first the document's live chunks, then the document if live, each through `CatalogStore.tombstone`. A URI with no live catalogue row MUST be a no-op. The count MUST be reported as `tombstoned` in the run summary and run record, and counted in `opencg_ingestion_tombstoned_total{connector}`.

#### Scenario: Deleted document and its chunks are tombstoned

- **WHEN** a connector reports `fixture://docs/a.md` deleted and that document has two live chunks
- **THEN** the two chunks and the document are tombstoned
- **AND** the run's `tombstoned` is 3

#### Scenario: Re-created item is not deleted

- **WHEN** a change set lists the same URI as both changed and deleted
- **THEN** the item is ingested and not tombstoned

#### Scenario: Unknown URI

- **WHEN** a connector reports a deleted URI that has no catalogue row
- **THEN** nothing is tombstoned and the run succeeds

#### Scenario: Repeated deletion

- **WHEN** a URI whose document and chunks are already tombstoned is reported deleted again
- **THEN** no audit row is written and the run's `tombstoned` is 0

### Requirement: Deletion tombstones are audited and confined

Each tombstone from a reported deletion MUST insert one `opencg.access_audit_log` row in its transaction: `service = ingestion`, the configured `tenant`, `action = entity.tombstone`, `resource` = the entity ID, `decision = allow`, `reason = source_deleted`, `correlation_id` = the run ID, and the run's actor as principal, roles and auth method. A failed tombstone or audit insert MUST fail the run. A deleted URI outside the connector's prefix MUST fail the run before anything is tombstoned.

#### Scenario: One audit row per tombstone

- **WHEN** a reported deletion tombstones a document and its two chunks during a scheduled run
- **THEN** three `access_audit_log` rows are written with `reason = "source_deleted"` and `principal = "opencg-scheduler"`

#### Scenario: Deletion outside the prefix is refused

- **WHEN** a connector whose prefix is `fixture://docs/` reports `git://other/README.md` deleted
- **THEN** the run fails and no entity is tombstoned

#### Scenario: Audit failure fails the run

- **WHEN** inserting a tombstone's audit row fails
- **THEN** that tombstone is rolled back, the run fails, and the stored cursor is unchanged

### Requirement: Scheduled runs

When `ingestion.scheduler.enabled` is true (the default), the ingestion service SHALL run each configured source that has a schedule, one run at a time. A source that has never run MUST be due at once; after a success it MUST be due `every_minutes` after its last run finished. Due times MUST be computed from `connector_state`, so a restart does not re-run a source that is not due. A scheduler error other than cancellation MUST be logged and MUST NOT stop the scheduler.

#### Scenario: A never-run source runs at startup

- **WHEN** the service starts with a scheduled source that has no `connector_state` row
- **THEN** the scheduler starts a run of it with `trigger = "schedule"`

#### Scenario: Restart keeps the schedule

- **WHEN** the service restarts 10 minutes after a source with `every_minutes: 60` succeeded
- **THEN** the source is next due 50 minutes later, not at startup

#### Scenario: Scheduler disabled

- **WHEN** `ingestion.scheduler.enabled` is false
- **THEN** no source runs on a schedule
- **AND** every source reports status `manual` with no next run

#### Scenario: A source whose state can't be saved

- **WHEN** a source's runs keep failing and its `connector_state` write fails each time
- **THEN** the scheduler starts it at most once every 60 seconds

#### Scenario: A run error does not stop the scheduler

- **WHEN** a scheduled run raises
- **THEN** the scheduler records the failure and keeps running the other sources

### Requirement: Retry with backoff

After a failed run with `n` consecutive failures and `n` below `max_attempts`, the source MUST be due after `min(initial_backoff_seconds × 2^(n−1), max_backoff_seconds) × j`, with `trigger = "retry"`, where `j` is between 0.5 and 1, derived from a hash of the tenant, source name, last run time and `n`. After `max_attempts` consecutive failures it MUST be due `every_minutes` after the last failure, as a `schedule` run not counted as a retry. A success MUST reset the count.

#### Scenario: A failure is retried with backoff

- **WHEN** a source with `initial_backoff_seconds: 60` and `max_attempts: 3` fails its first run
- **THEN** a retry with `trigger = "retry"` is due between 30 and 60 seconds after the failure
- **AND** `opencg_ingestion_retries_total` increases by one when it starts

#### Scenario: Backoff doubles and is capped

- **WHEN** the same source fails a second time
- **THEN** the next retry is due between 60 and 120 seconds later, and never later than `max_backoff_seconds`

#### Scenario: The retry time is stable

- **WHEN** the scheduler and `GET /connectors` compute a failed source's next run several times before it is due
- **THEN** they get the same time each time

#### Scenario: Retries exhausted

- **WHEN** a source has failed `max_attempts` times in a row
- **THEN** its next run is due `every_minutes` after the last failure
- **AND** its status is `failed`

### Requirement: Connector and source status

Each `GET /connectors` entry SHALL keep `name`, `supported` and `reason`, and carry `sources`: for each configured source of that connector, `name`, `classification`, `every_minutes` (or `null`), `status`, `last_run_at`, `last_status`, `last_error`, `next_run_at`, `error_count` (the consecutive failures) and `embed_errors` (the last run's failed embeddings). Deferred connectors MUST have an empty `sources` list. A source's options and secrets MUST NOT appear in the response.

#### Scenario: Source status listed

- **WHEN** a client with `ingestion.read` calls `GET /connectors` and the `handbook` git source last succeeded
- **THEN** the `git` entry's `sources` include `handbook` with `status = "scheduled"`, its `last_run_at`, `last_status = "succeeded"`, `error_count = 0` and a `next_run_at`

#### Scenario: No options in the response

- **WHEN** a git source's `options.repo_url` is `https://git.internal.example/handbook`
- **THEN** the `/connectors` response does not contain that URL

#### Scenario: A failed run's error doesn't expose the URL

- **WHEN** that source's clone fails with a git error whose text contains the URL
- **THEN** its `last_error` on `/connectors`, and the run's `error` on `/runs/recent`, show `<options.repo_url>` in place of the URL

#### Scenario: Embedding failures are shown

- **WHEN** a source's last run had two chunks whose embedding failed
- **THEN** its `/connectors` entry has `embed_errors = 2` and the run record has `embed_errors = 2`

#### Scenario: Deferred connectors have no sources

- **WHEN** a client calls `GET /connectors`
- **THEN** `confluence` has `supported = false`, a `reason` and `sources = []`
- **AND** `custom-api` and `web` have `supported = true`

#### Scenario: Web sources are listed

- **WHEN** a `web` source named `handbook-site` is configured and a client calls `GET /connectors`
- **THEN** the `web` entry has `supported = true` and its `sources` include `handbook-site`
- **AND** the response contains none of the source's start URLs or allowed prefixes

### Requirement: Source errors don't expose options

Before an error of a configured source is stored, logged or returned, every string option value of four or more characters in it MUST be replaced with `<options.NAME>`. One-off runs MUST keep their messages as before.

#### Scenario: One-off error unchanged

- **WHEN** a one-off `POST /run/git` run fails to clone
- **THEN** its run record's `error` is the git error as before this change

### Requirement: Source status values

A source's `status` MUST be `running` while a run of it is in progress, `manual` when it has no schedule or the scheduler is disabled, `retrying` while a retry is pending, `failed` after `max_attempts` consecutive failures, and `scheduled` otherwise. When `connector_state` can't be read, `GET /connectors` MUST still return `200` with every source, its state fields (including `error_count`) `null`.

#### Scenario: Retrying source

- **WHEN** a source's last run failed and a retry is pending
- **THEN** its status is `retrying`, `error_count` is the number of consecutive failures and `last_error` is the redacted error

#### Scenario: Source without a schedule

- **WHEN** a source has no `schedule`
- **THEN** its status is `manual` and `next_run_at` is `null`

#### Scenario: State unavailable

- **WHEN** Postgres is unreachable and a client calls `GET /connectors`
- **THEN** the response is `200` and lists every configured source with `last_run_at`, `last_status`, `last_error`, `next_run_at` and `error_count` set to `null`

### Requirement: Run records name their source

Every `GET /runs/recent` entry SHALL carry `source` (the configured source's name, or `null` for a one-off run; a configured source's run has `repo = null`), `trigger` (`manual` for `POST /run/git`, `schedule` for a scheduled run, `retry` for a retry) and `tombstoned` (the entities the run tombstoned, or `null`). Runs the scheduler starts MUST be added to the run history with `requested_by = "opencg-scheduler"`.

#### Scenario: Scheduled run is listed

- **WHEN** the scheduler runs the `handbook` source
- **THEN** `GET /runs/recent` lists the run with `source = "handbook"`, `trigger = "schedule"`, `requested_by = "opencg-scheduler"` and the connector `git`

#### Scenario: One-off run is unchanged

- **WHEN** a client posts `POST /run/git`
- **THEN** its run has `source = null` and `trigger = "manual"`

### Requirement: Source runs are audited

Each scheduled run, and each `opencg-ingest source` run, MUST write one `ingestion.run` allow row to `opencg.access_audit_log` before it starts: `service = ingestion`, the configured `tenant`, `resource` = the source name, `correlation_id` = the run ID, the run's actor (`opencg-scheduler` with auth method `scheduler`, or `opencg-ingest` with `cli`), `reason` = `scheduled` or `cli`, and `NULL` policy columns. A failed audit insert MUST stop the run before it starts.

#### Scenario: Scheduled run is audited

- **WHEN** the scheduler starts a run of `handbook`
- **THEN** one `access_audit_log` row records `action = ingestion.run`, `decision = allow`, `principal = opencg-scheduler` and `resource = handbook`

#### Scenario: Audit failure stops a scheduled run

- **WHEN** the `ingestion.run` audit insert fails
- **THEN** the run does not start, and the scheduler records it as failed

### Requirement: Git connector on the framework

The git connector SHALL implement the interface as `GitConnector`, registered as `git`, with prefix `git://<repo-name>/`. With a cursor, `list_changes` MUST compare it to the remote `HEAD` SHA (`git ls-remote`) and, when they match, return an empty, incomplete change set with the same cursor without cloning. Otherwise it MUST clone and walk the repository with the existing `clone` and `walk_repo`, returning every walked document as a complete change set whose cursor is the cloned SHA.

#### Scenario: Unchanged repository is not cloned

- **WHEN** a configured git source's stored cursor equals the repository's current `HEAD` SHA
- **THEN** the run does not clone, ingests nothing, keeps the cursor and succeeds
- **AND** it opens no embedding or vector-store client

#### Scenario: New commit is ingested

- **WHEN** the repository gains a commit after the stored cursor
- **THEN** the run clones and ingests every file, and stores the new SHA as the cursor

#### Scenario: Git passes the contract

- **WHEN** the ingestion tests run `check_connector_contract` on a `GitConnector` over a fixture repository
- **THEN** the check passes

### Requirement: One-off git runs go through the framework

`pipeline_runner.run`, the CLI's `git` command and `POST /run/git` MUST ingest through the framework as a one-off git source, producing the same source URIs, entity IDs, chunks, vector payloads and CLI summary as before this change. Blocking connector calls MUST run off the service's event loop.

#### Scenario: One-off output is identical

- **WHEN** `opencg-ingest git <fixture repo>` runs before and after this change against the same repository
- **THEN** the parent and chunk entity IDs, source URIs, titles, classifications and vector payloads are identical, and the summary line has the same form

#### Scenario: Content titles follow the profile switch

- **WHEN** `retrieval.basics.document_profile` is false and a one-off git run ingests a Markdown file with a front-matter title
- **THEN** the document is titled by its path, as before this change

#### Scenario: Health stays responsive during a clone

- **WHEN** a run is cloning a repository in the ingestion service
- **THEN** `GET /healthz` still responds

### Requirement: Git source URLs are checked

A configured git source whose `repo_url` contains a password MUST fail the startup check. So MUST any two configured sources whose URI prefixes are equal or one starts with the other, such as two git sources whose URLs end in the same repository name, because they would share source URIs. Every run of a configured git source MUST pass its `repo_url` through `validate_repo_url` with `ingestion.git.allowed_hosts` and `local_roots` before running any git command (`ls-remote` or `clone`).

#### Scenario: Password in a source URL is rejected

- **WHEN** a git source has `repo_url: https://user:<token>@host/repo.git`, or `https://example.com/.git` (prefix `git:///`)
- **THEN** startup fails, naming the source and `repo_url`

#### Scenario: A scheduled clone is guarded like an HTTP one

- **WHEN** a configured git source's `repo_url` resolves to a private address and its host is not in `ingestion.git.allowed_hosts`
- **THEN** the run fails before any git command runs, with the URL guard's reason

#### Scenario: An unchanged poll is guarded too

- **WHEN** a configured git source's cursor equals `HEAD` and its host now resolves to a private address not in `ingestion.git.allowed_hosts`
- **THEN** the run fails before `git ls-remote` runs

#### Scenario: Colliding repository names are rejected

- **WHEN** two git sources point at `https://host/a/docs` and `https://host/b/docs`
- **THEN** startup fails, naming both sources

### Requirement: Run a configured source from the CLI

The CLI SHALL provide `opencg-ingest source <name> [--full]`, which runs the named configured source once with its stored cursor (or with none when `--full` is given) and saves its state. An unknown name MUST exit with an error before any run. The summary line MUST report files, chunks, `source=<name>`, `tombstoned=<n>` and `skipped=<n>`, and `unchanged` when the change set was empty.

#### Scenario: Run a source once

- **WHEN** the operator runs `opencg-ingest source handbook`
- **THEN** the source is ingested and its `connector_state` row updated
- **AND** the summary line names `source=handbook`

#### Scenario: Unknown source

- **WHEN** the operator runs `opencg-ingest source nope`
- **THEN** the CLI exits non-zero naming `nope`, and nothing is ingested

### Requirement: Connector metrics

The shared metrics module SHALL define the counters `opencg_ingestion_retries_total{connector}`, for each retry the scheduler starts, and `opencg_ingestion_skipped_total{connector,reason}`, for each skipped item, with `reason` one of `unsupported`, `fetch_error`, `unmapped_classification` or `outside_prefix`. Reported-deletion tombstones MUST count in `opencg_ingestion_tombstoned_total{connector}`, and the run metrics MUST carry the connector's registry name.

#### Scenario: Skip reasons are counted

- **WHEN** a fixture connector's run skips one item because `fetch` returned `None` and one because `fetch` raised
- **THEN** `opencg_ingestion_skipped_total{connector="fixture",reason="unsupported"}` and `{reason="fetch_error"}` each increase by one

#### Scenario: Item outside the prefix is skipped

- **WHEN** a connector's change set lists an item whose URI is outside its prefix
- **THEN** the item is not fetched and `opencg_ingestion_skipped_total{reason="outside_prefix"}` increases by one

### Requirement: Reusable connector contract tests

The ingestion package SHALL provide `opencg_ingestion.connectors.testing` with an in-memory `FixtureConnector`, a fixture git repository builder and `check_connector_contract(connector, tenant=...)`. It MUST fail on duplicate or out-of-prefix URIs from `discover`, an incomplete `list_changes(None)`, changes reported again for a non-null cursor it returned, or a fetched document with the wrong `source_uri`, `entity_id`, `source` or `content_hash`. Every connector's tests MUST call it.

#### Scenario: A correct connector passes

- **WHEN** `check_connector_contract` runs on a correctly configured `FixtureConnector`
- **THEN** the check passes

#### Scenario: A connector without an incremental API passes

- **WHEN** a connector implements only `discover` and `fetch`, so `list_changes` returns full listings with no cursor
- **THEN** the check passes

#### Scenario: A broken connector fails the contract

- **WHEN** `check_connector_contract` runs on a fixture connector whose `fetch` returns a document with a different `source_uri` from its ref
- **THEN** the check fails naming the URI

### Requirement: Removed-source sweep

After a complete git run, the ingestion service SHALL tombstone every live `git` entity of the tenant under the repository prefix `git://<repo-name>/` that the run did not write. `<repo-name>` MUST come from the function that builds the run's source URIs. A run is complete when its file walk finished and no document or chunk limit stopped it. A file the walk skips as too large or not UTF-8, or no longer discovers, counts as not written, except an unreadable one (`Sweep safety`).

#### Scenario: Deleted file and its chunks are tombstoned

- **WHEN** a repository with `a.md` and `b.md` has been ingested, `b.md` is deleted upstream, and the repository is ingested again without limits
- **THEN** the parent entity for `b.md` and every chunk under it have `tombstoned_at` set
- **AND** `a.md` and its chunks stay live
- **AND** `POST /retrieve` and `POST /search/vector` no longer return `b.md`'s chunks

#### Scenario: Renamed file

- **WHEN** `guide.md` is renamed to `docs/guide.md` upstream and the repository is ingested again
- **THEN** the entities under `git://<repo>/guide.md` are tombstoned
- **AND** live entities exist under `git://<repo>/docs/guide.md`

#### Scenario: Unchanged re-run tombstones nothing

- **WHEN** a repository is ingested twice with no upstream change
- **THEN** the second run tombstones no entity and writes no `entity.tombstone` audit row

#### Scenario: Chunk a changed file no longer produces

- **WHEN** a Markdown file that produced three chunks is edited to produce two, and the repository is ingested again
- **THEN** its third chunk is tombstoned
- **AND** the file's parent entity and first two chunks stay live

#### Scenario: Skipped file counts as removed

- **WHEN** a previously ingested file grows past the 1 MB size cap, or stops being valid UTF-8, and the repository is ingested again
- **THEN** that file's parent entity and chunks are tombstoned

#### Scenario: Unreadable file keeps its rows

- **WHEN** a previously ingested file is discovered but reading it raises an `OSError` during a re-ingest
- **THEN** that file's parent entity and chunks stay live

#### Scenario: Newly ignored file is tombstoned

- **WHEN** a previously ingested code file `vendor/lib.py` becomes covered by a `.graphifyignore` entry `vendor/` and the repository is ingested again
- **THEN** that file's parent entity and chunks are tombstoned

#### Scenario: Other repositories are untouched

- **WHEN** repositories `alpha` and `alpha_beta` have both been ingested, and `alpha` is re-ingested with a file removed
- **THEN** no entity under `git://alpha_beta/` is tombstoned

### Requirement: Sweep safety

The sweep MUST NOT run when the run raised before every discovered file was processed, or when a document or chunk limit stopped the run. The run's start MUST be read from the database clock before the repository is cloned, and an entity whose row was written at or after that start MUST NOT be tombstoned by that run, whenever the write happened. The rows of a discovered file whose read raised `OSError` MUST NOT be tombstoned either.

#### Scenario: Failed run tombstones nothing

- **WHEN** a re-ingest raises part-way through the files, for example on a catalogue write
- **THEN** the run fails
- **AND** no entity is tombstoned and no `entity.tombstone` audit row is written

#### Scenario: Truncated run skips the sweep

- **WHEN** a repository is re-ingested with `--max-documents 1` and has more than one file
- **THEN** no entity is tombstoned

#### Scenario: File discovery failure fails the run

- **WHEN** listing the cloned repository's files raises
- **THEN** the run fails with an error
- **AND** no entity from that repository is tombstoned

#### Scenario: Row rewritten by a concurrent run is kept

- **WHEN** another run writes an entity's row while this run is cloning, and this run's tree lacks that file
- **THEN** this run's sweep leaves the row live

#### Scenario: Row rewritten between the candidate query and the tombstone is kept

- **WHEN** an entity is a sweep candidate, and another run rewrites its row before the sweep's tombstone
- **THEN** the sweep leaves the row live and writes no audit row for it

### Requirement: Audited sweep tombstones

Each sweep tombstone MUST use the catalogue's soft-delete operation and MUST insert one `opencg.access_audit_log` row in the same transaction: `service = "ingestion"`, `action = "entity.tombstone"`, `resource = <entity_id>`, `decision = "allow"`, `reason = "source_removed"`, `correlation_id = <run_id>`, the requester's principal, roles and auth method, and null policy columns. A failed audit insert MUST roll its tombstone back and fail the run. Chunks MUST be tombstoned before their parent.

#### Scenario: CLI runs are attributed to the CLI

- **WHEN** a sweep runs from the `opencg-ingest` CLI
- **THEN** its audit rows record `principal = "opencg-ingest"`, an empty `roles` list and `auth_method = "cli"`

#### Scenario: One audit row per tombstoned entity

- **WHEN** a CLI re-ingest sweeps a removed file with two chunks
- **THEN** three `access_audit_log` rows are written, one per entity, each with `action = "entity.tombstone"`, `reason = "source_removed"`, `principal = "opencg-ingest"`, `auth_method = "cli"` and the run's ID as `correlation_id`
- **AND** both chunks are tombstoned before the parent

#### Scenario: Audit insert failure fails the run

- **WHEN** the `access_audit_log` insert for a swept entity fails
- **THEN** that entity stays live
- **AND** the run fails with an error

### Requirement: Sweep vector cleanup

After the sweep's Postgres tombstones commit, the run SHALL delete the Qdrant points of every chunk under the repository prefix that is tombstoned at that moment, so points left by an earlier failed cleanup are retried. The step is best-effort: a failure of its catalogue query or of the Qdrant delete MUST be logged as a warning and MUST NOT fail the run.

#### Scenario: Swept chunks lose their points

- **WHEN** a re-ingest sweeps a renamed file's old chunks
- **THEN** those chunks' Qdrant points are deleted
- **AND** the new path's points remain

#### Scenario: Points left by an earlier failure are removed

- **WHEN** an earlier run tombstoned a chunk but its Qdrant delete failed, and the repository is ingested again with no change
- **THEN** that chunk's point is deleted by the new run

#### Scenario: Restored chunk keeps its point

- **WHEN** a swept chunk is live again by the time the vector cleanup runs
- **THEN** its Qdrant point is not deleted

#### Scenario: Vector delete failure does not fail the run

- **WHEN** the Qdrant delete for swept chunks raises
- **THEN** the Postgres tombstones stay committed
- **AND** the run succeeds and a warning is logged

### Requirement: Sweep reporting

The run SHALL report the number of entities its sweep tombstoned: in the CLI summary as `tombstoned=<n>`, or `tombstoned=skipped` when a limit stopped the run; as the integer `tombstoned` attribute of the `ingestion.run` span, set only when the sweep ran (a skipped sweep sets `tombstone_skipped = true` instead); and as an increment of the counter `opencg_ingestion_tombstoned_total{connector}`, defined in the shared metrics module.

#### Scenario: Count in the CLI summary and the metric

- **WHEN** a CLI re-ingest tombstones five entities
- **THEN** the summary line ends with `tombstoned=5`
- **AND** `opencg_ingestion_tombstoned_total{connector="git"}` rises by five
- **AND** the `ingestion.run` span has `tombstoned = 5`

#### Scenario: Skipped sweep is reported

- **WHEN** a limit stops a CLI run early
- **THEN** the summary line ends with `tombstoned=skipped`
- **AND** the `ingestion.run` span has `tombstone_skipped = true` and no `tombstoned` attribute

#### Scenario: Unchanged re-run reports zero

- **WHEN** a repository is ingested twice with no upstream change
- **THEN** the second summary line ends with `tombstoned=0`

### Requirement: Custom API connector

The ingestion service SHALL register a connector named `custom-api`. Per run it MUST read one JSON response with one `GET` to the configured URL, select records with the JSONPath expression `options.records` (default `$[*]`), and turn each record into one document with the URI `custom-api://<source name>/<id>`, the ID percent-encoded as one path segment. The source's URI prefix MUST be `custom-api://<source name>/`, and `fetch` MUST NOT make further requests.

#### Scenario: Records become documents

- **WHEN** a `custom-api` source named `policies` has `records: "$.items[*]"`, `fields: {id: "$.id", title: "$.title", body: "$.content"}` and the response is `{"items": [{"id": "P-1", "title": "Leave", "content": "Take it."}, {"id": "P-2", "title": "Travel", "content": "Book early."}]}`
- **THEN** the run ingests two documents with URIs `custom-api://policies/P-1` and `custom-api://policies/P-2`, titles `Leave` and `Travel`, and `source = "custom-api"`
- **AND** their chunks are upserted into the `<prefix>custom-api` Qdrant collection

#### Scenario: An ID with a slash stays one segment

- **WHEN** a record's ID is `hr/leave?v=2`
- **THEN** its URI is `custom-api://policies/hr%2Fleave%3Fv%3D2`

#### Scenario: The connector meets the framework contract

- **WHEN** `check_connector_contract` runs on a `custom-api` connector against a fixture response
- **THEN** the check passes

### Requirement: Custom API source options are checked at startup

A `custom-api` source's `options` MUST be validated when the ingestion service (or the CLI's `source` command) starts. Startup MUST fail, naming the source and the field, on an unknown option; a `url` that is not an absolute `https` URL with a host (`http` needs `allow_http: true`) or that has a user, password or fragment; a `records` or `fields` expression that is not valid JSONPath or that calls `match()` or `search()`; or a missing `fields.id` or `fields.body`.

#### Scenario: Invalid JSONPath stops startup

- **WHEN** a `custom-api` source has `fields.body: "$.content["`
- **THEN** startup fails, naming the source and `options.fields.body`

#### Scenario: Plain http needs an opt-in

- **WHEN** a `custom-api` source's `url` is `http://api.example.com/items` and `allow_http` is not set
- **THEN** startup fails, naming the source and `options.url`

### Requirement: Custom API network options are checked

Startup MUST fail, naming the source and the field, when an `allow_private_hosts` entry is not a bare hostname (no scheme, port, path, wildcard or CIDR), when `ca_file` is not an absolute path, or when a source sets both `auth` and `allow_http: true`, so a credential is only ever sent over `https`.

#### Scenario: Auth over plain http refused

- **WHEN** a `custom-api` source sets `auth` and `allow_http: true`
- **THEN** startup fails, naming the source and `options.auth`

#### Scenario: CIDR in the allow-list refused

- **WHEN** a `custom-api` source sets `allow_private_hosts: ["10.0.0.0/8"]`
- **THEN** startup fails, naming the source and `options.allow_private_hosts`

### Requirement: Custom API limits are bounded

Startup MUST fail, naming the source and the field, when `timeout_seconds` is outside `1..120`, `max_response_bytes` outside `1024..50000000`, or `max_records` outside `1..50000`.

#### Scenario: Limit out of range

- **WHEN** a `custom-api` source sets `timeout_seconds: 600`
- **THEN** startup fails, naming the source and `options.timeout_seconds`

### Requirement: Custom API headers can't hold credentials

Startup MUST fail, naming the source and the field, when a static `headers` name (case-insensitive) is `Authorization`, `Proxy-Authorization` or `Cookie`, contains `auth`, `token`, `key`, `secret`, `password` or `session`, is a routing or framing header (`Host`, `Content-Length`, `Transfer-Encoding`, `Connection`, `Accept-Encoding`, `proxy-*` and the like) or equals `auth.header`; when a header value has a control character; or when `auth.secret` names no entry of `secrets`.

#### Scenario: Credential header refused

- **WHEN** a `custom-api` source has `headers: {X-Api-Key: "<API_KEY>"}`
- **THEN** startup fails, naming the source and `options.headers`

#### Scenario: Routing header refused

- **WHEN** a `custom-api` source has `headers: {Host: internal.example}`
- **THEN** startup fails, naming the source and `options.headers`

#### Scenario: Auth secret must be referenced

- **WHEN** a `custom-api` source has `auth: {header: Authorization, secret: api_token}` and no `api_token` in `secrets`
- **THEN** startup fails, naming the source and `secrets.api_token`

### Requirement: Custom API metadata keys are checked

Startup MUST fail, naming the source and the field, when a `fields.metadata` key is not lowercase letters, digits and underscores starting with a letter, or is one of the keys the pipeline writes itself: `record_id`, `path`, `chunk_index`, `heading_path` or `symbol_id`.

#### Scenario: Reserved metadata key refused

- **WHEN** a `custom-api` source maps `metadata: {path: "$.path"}`
- **THEN** startup fails, naming the source and `options.fields.metadata`

### Requirement: Custom API record IDs

`fields.id` MUST yield exactly one string or integer of 1 to 512 characters, not blank and without control characters, for each record. A record without one, or whose ID repeats an earlier record's, MUST be left out of the listing and logged with its index. It MUST be counted in `opencg_ingestion_skipped_total{connector="custom-api",reason="unsupported"}` only when the listing is returned as changed, never on an unchanged poll.

#### Scenario: Missing ID is counted and left out

- **WHEN** the response holds three records and one has no `id`
- **THEN** two documents are ingested and `opencg_ingestion_skipped_total{connector="custom-api",reason="unsupported"}` increases by one
- **AND** a second, unchanged run doesn't increase it again

### Requirement: Custom API record bodies

`fields.body` MUST be a string, or a list of strings joined with blank lines. A record whose body is missing, blank, not text or over 1,000,000 UTF-8 bytes MUST be skipped by `fetch` returning `None`.

#### Scenario: Binary-looking body is skipped

- **WHEN** a record's body contains a NUL character
- **THEN** the record is not ingested and the run's `skipped` count includes it

### Requirement: Custom API values are storable and free of credentials

A listed record MUST be skipped by `fetch` returning `None` when any string it maps to (title, body, revision, classification key, or a metadata key or value) contains a NUL character or can't be encoded as UTF-8, when its mapped metadata serialises to more than 64 KB, or when any mapped string contains a resolved secret value of four or more characters. The log MUST name only the record's index.

#### Scenario: Echoed token not ingested

- **WHEN** a record's body contains the value of the source's `api_token` secret
- **THEN** the record is not ingested and the log line doesn't contain the value

#### Scenario: Lone surrogate in a title

- **WHEN** a record's title is the JSON string `"\ud800"`
- **THEN** that record is skipped and the other records are ingested

### Requirement: Custom API document fields

A document's `title` SHALL be the first non-blank string match of `fields.title`, trimmed to 500 characters, or else the ID. Its `revision` SHALL be the first string or finite number match of `fields.revision` (at most 200 characters), or else the content hash. Its classification key SHALL be the first string or finite number match of `fields.classification_key` (at most 200 characters), put through the source's `classification_map`.

#### Scenario: Classification from a record field

- **WHEN** a source has `fields.classification_key: "$.sensitivity"` and `classification_map: {restricted: "confidential:hr"}`, and a record has `sensitivity: "restricted"`
- **THEN** that record's document and chunks have `classification = "confidential:hr"`
- **AND** a record with `sensitivity: "unknown"` is skipped as `unmapped_classification`

### Requirement: Custom API document metadata

Each `fields.metadata.<key>` SHALL be stored as the single match, the list of matches when there are several (more than 100 skips the record), or left out when there is none. A document's metadata MUST be `record_id` plus the mapped keys and MUST NOT contain the source URL. Its `content_hash` MUST be the SHA-256 of the canonical JSON of its selected title, body, metadata and classification key, computed for every listed record.

#### Scenario: Metadata mapping

- **WHEN** a source maps `metadata: {owner: "$.owner.name", tags: "$.tags[*]"}` and a record has `owner: {name: "Ana"}` and `tags: ["a", "b"]`
- **THEN** the document's metadata is `{record_id, owner: "Ana", tags: ["a", "b"]}`

### Requirement: Custom API content is never executed

Every custom API document MUST be chunked by the paragraph chunker, with Markdown heading paths only when `body_format` is `markdown`, whatever its title or ID. The response MUST be parsed with a JSON parser and walked with a JSONPath library that evaluates no code, and the connector MUST NOT run any external program or preprocessor on it.

#### Scenario: A code-like title is still text

- **WHEN** a record's title is `setup.py` and its body is Python source
- **THEN** it is chunked by the paragraph chunker and no code graph is written

### Requirement: Custom API auth from secret references

A `custom-api` source MAY set `auth: {header, secret, prefix}`. The connector SHALL send the header `<header>: <prefix><value of the named secret>` with the listing request. The value MUST come only from the source's secret references. A value containing an ASCII control character MUST fail the run without naming the value. The header MUST NOT be sent after a redirect to another origin.

#### Scenario: Token sent from a secret

- **WHEN** a source has `auth: {header: Authorization, secret: api_token, prefix: "Bearer "}` and `secrets.api_token: {env: OPENCG_SOURCE_POLICY_TOKEN}`
- **THEN** the request carries `Authorization: Bearer <value of OPENCG_SOURCE_POLICY_TOKEN>`

#### Scenario: Secret redacted from a stored error

- **WHEN** that source's request fails with an error whose text contains the token
- **THEN** its `connector_state.last_error` shows `***` in place of the token

#### Scenario: Token not forwarded across origins

- **WHEN** the API redirects the request to another host
- **THEN** the redirected request carries no `Authorization` header

### Requirement: Safe HTTP address checks

Connectors that fetch configured URLs, `custom-api` and `web`, SHALL fetch them through `opencg_ingestion.safe_http`. It MUST allow only the schemes the caller allows and refuse a URL with a user or password. It MUST refuse a request when any address the host resolves to is loopback, link-local, in `0.0.0.0/8`, unspecified, multicast, reserved or a cloud metadata address (`169.254.169.254`, `169.254.170.2`, `fd00:ec2::254`, `100.100.100.200`), even for an allow-listed host, and when any resolved address is otherwise non-global and the host is not allow-listed. IPv4 addresses inside IPv6 forms MUST be checked too.

#### Scenario: Metadata address refused

- **WHEN** a host resolves to `169.254.169.254`, even if the host is in `allow_private_hosts`
- **THEN** no connection is made and the error names the host but not the address

#### Scenario: This-network address refused

- **WHEN** an allow-listed host resolves to `0.0.0.1` or `::ffff:0.0.0.1`
- **THEN** the request is refused

#### Scenario: Private address needs the allow-list

- **WHEN** a host resolves to `10.0.0.5`
- **THEN** the request is refused unless the host is in the allow-list, in which case it proceeds

#### Scenario: Loopback refused even when allow-listed

- **WHEN** an allow-listed host resolves to `127.0.0.1`
- **THEN** the request is refused

#### Scenario: Mixed DNS answer refused

- **WHEN** a host resolves to one public and one private address and is not allow-listed
- **THEN** the request is refused

#### Scenario: Embedded IPv4 refused

- **WHEN** a host resolves to `::ffff:127.0.0.1` or `64:ff9b::a9fe:a9fe`
- **THEN** the request is refused

### Requirement: Safe HTTP private addresses

`safe_http` MUST refuse a request when any address the host resolves to is not global (RFC 1918, carrier-grade NAT, unique-local IPv6 and other special ranges) unless the host is in `allow_private_hosts`. It MUST apply these checks and the always-blocked ones to the IPv4 address embedded in an IPv4-mapped, NAT64, 6to4 or Teredo address too.

#### Scenario: Private address needs the allow-list

- **WHEN** a source's host resolves to `10.0.0.5`
- **THEN** the run fails unless the host is in the source's `allow_private_hosts`

#### Scenario: Embedded loopback refused

- **WHEN** a host resolves to `::ffff:127.0.0.1` or `64:ff9b::7f00:1`
- **THEN** the request is refused as loopback

### Requirement: Safe HTTP pinned connections

`safe_http` MUST resolve a host once per TCP connection, check every address in that answer, and connect only to those addresses, trying each in order until one connects. It MUST verify TLS against the URL's hostname, and MUST ignore proxy and credential settings from the environment.

#### Scenario: DNS rebinding can't redirect the connection

- **WHEN** a host resolves to a public address when checked and to `127.0.0.1` on a later lookup
- **THEN** the connection is opened to the checked public address, or refused, and never to `127.0.0.1`

#### Scenario: Falls through to a reachable address

- **WHEN** a host resolves to an IPv6 and an IPv4 public address and the IPv6 connection fails
- **THEN** the request is sent over the IPv4 address

### Requirement: Safe HTTP redirects

`safe_http` MUST follow at most 3 redirects, checking each target as for the first URL, MUST refuse an `https` to `http` redirect, MUST drop credential headers when the origin changes, and MUST NOT store or send cookies.

#### Scenario: Redirect to a private address refused

- **WHEN** the API answers with a redirect to `http://127.0.0.1:8100/connectors` or to a host resolving to a private address
- **THEN** the run fails and no request is sent to that address

### Requirement: Safe HTTP limits

`safe_http` MUST request `identity` encoding and refuse a compressed response. One deadline MUST bound the whole call: name resolution, connection, TLS, headers and body, redirects included. It MUST treat a redirect status first (followed, or returned unfollowed), then report any other non-2xx status by its code, never its body, and only for a 2xx response check the accepted media types and the size cap, by `Content-Length` and while streaming, before reading past it.

#### Scenario: Oversize response refused

- **WHEN** the response is larger than the size cap, with or without a `Content-Length`
- **THEN** the call fails as soon as the cap is passed, without reading more than the cap plus one chunk

#### Scenario: Slow response cut off

- **WHEN** the server keeps sending bytes past `timeout_seconds`, or sends its headers one byte at a time, or the resolver stalls
- **THEN** the call fails with a timeout no later than shortly after `timeout_seconds`

#### Scenario: Compressed response refused

- **WHEN** the server answers with `Content-Encoding: gzip`
- **THEN** the call fails and the body is not decompressed

#### Scenario: An error status wins over the media type

- **WHEN** a caller accepts only `text/html` and the response is `503` with `Content-Type: application/json`
- **THEN** the call fails with a status error naming `503`, not an unexpected-content-type error

#### Scenario: Unaccepted media type refused

- **WHEN** a caller accepts only `text/html` and the response is `application/pdf`
- **THEN** the call fails with an unexpected-content-type error before the body is read

#### Scenario: Non-JSON response refused

- **WHEN** a `custom-api` source's response has `Content-Type` `application/pdf` or `text/html`
- **THEN** the run fails as "not JSON" and the body is not parsed

### Requirement: Safe HTTP errors carry no server text

`safe_http` errors MUST name the host but never a resolved address, MUST report a non-2xx status by its number only (no reason phrase, no body), and MUST replace transport exceptions with a fixed message per kind (timed out, connection failed, TLS verification failed, too large).

#### Scenario: Reason phrase not stored

- **WHEN** the API answers `401` with a reason phrase and body that contain the request's token
- **THEN** the stored error says the request failed with status 401 and contains neither

### Requirement: Custom API response limits

A custom API run MUST fail, saving no cursor, when the response is not valid JSON, contains `NaN`, `Infinity` or `-Infinity`, or nests too deeply to parse, or when `records` selects more than `max_records` records. It MUST NOT ingest a truncated listing.

#### Scenario: Too many records

- **WHEN** `max_records` is 2 and the response holds three records
- **THEN** the run fails, nothing is ingested and the cursor is unchanged

### Requirement: Unchanged custom API responses are not re-ingested

The connector's cursor SHALL be a digest of every listed record's URI, content hash and revision. When `list_changes` is given a cursor equal to the current digest, it MUST return no changed items, so the run ingests nothing.

#### Scenario: Unchanged poll

- **WHEN** a scheduled `custom-api` source runs twice against the same response
- **THEN** the second run writes no entity, makes no embedding call and saves the same cursor

#### Scenario: CLI reports an unchanged source

- **WHEN** the operator runs `opencg-ingest source <name>` twice against the same response
- **THEN** the second summary line says `unchanged`

#### Scenario: A changed record re-ingests

- **WHEN** one record's body changes between two runs
- **THEN** the second run ingests the listing again and saves a new cursor

### Requirement: Web connector

The ingestion service SHALL provide a connector registered as `web` that crawls web pages from a source's start URLs and ingests each HTML, XHTML or plain-text page as one document. Its URI prefix MUST be `web://<source name>/`, and a page's source URI MUST be `web://<source name>/<canonical URL>`. It MUST pass `check_connector_contract`.

#### Scenario: A page becomes a document

- **WHEN** a `web` source named `handbook` with start URL `https://docs.example.com/handbook/` crawls a page whose canonical URL is `https://docs.example.com/handbook/leave`
- **THEN** a document is ingested with `source = "web"` and source URI `web://handbook/https://docs.example.com/handbook/leave`
- **AND** its entity ID is the framework's stable ID of that URI

#### Scenario: The web connector passes the contract

- **WHEN** the ingestion tests run `check_connector_contract` on a `WebConnector` over a fake site
- **THEN** the check passes

### Requirement: Web pages use the paragraph chunker

The web connector MUST send every page to the paragraph chunker, with Markdown heading paths for HTML pages, and never to the code chunker.

#### Scenario: A code-looking URL is chunked as text

- **WHEN** a crawled HTML page's URL ends in `/setup.py`
- **THEN** the page is chunked by the paragraph chunker and no code graph is written for it

### Requirement: Web source URLs are checked at startup

A `web` source's options SHALL be checked when the ingestion service, or the CLI's `source` command, starts; an invalid option MUST stop startup naming the source and the field. `start_urls` (1 to 20) and `allowed_prefixes` MUST be absolute, with scheme `https` (or `http` when `allow_http` is true), a host, no user name or password, no fragment, and at most 2,000 characters. An allowed prefix MUST have no query and a path ending in `/`. Every start URL MUST fall under an allowed prefix.

#### Scenario: A start URL with a password is rejected

- **WHEN** a `web` source has start URL `https://user:<PASSWORD>@docs.example.com/`
- **THEN** startup fails, naming the source and `options.start_urls`

#### Scenario: A start URL outside the prefixes is rejected

- **WHEN** a `web` source has start URL `https://docs.example.com/a/` and `allowed_prefixes: [https://docs.example.com/b/]`
- **THEN** startup fails, naming the source and `options.start_urls`

#### Scenario: A prefix without a trailing slash is rejected

- **WHEN** a `web` source has `allowed_prefixes: [https://docs.example.com/docs]`
- **THEN** startup fails, naming the source and `options.allowed_prefixes`

#### Scenario: Plain http needs opting in

- **WHEN** a `web` source has start URL `http://docs.example.com/` and `allow_http` is false
- **THEN** startup fails, naming the source and `options.start_urls`

### Requirement: Web source limits and defaults

`allowed_prefixes` SHALL default to each start URL cut after the last `/` of its path. `max_depth` MUST be 0 to 10, `max_pages` 1 to 5,000, `max_run_minutes` 1 to 720, `delay_seconds` 0.5 to 60, `timeout_seconds` 1 to 120 and `max_page_bytes` 1,024 to 20,000,000; a value outside its range, or an unknown option key, MUST stop startup naming the source and the field.

#### Scenario: A limit out of range is rejected

- **WHEN** a `web` source has `max_pages: 0`
- **THEN** startup fails, naming the source and `options.max_pages`

#### Scenario: The default scope is the start URL's directory

- **WHEN** a `web` source has start URL `https://docs.example.com/handbook/index.html` and no `allowed_prefixes`
- **THEN** pages under `https://docs.example.com/handbook/` are crawled and `https://docs.example.com/blog/` is not requested

### Requirement: Web crawl stays inside its allow-list

The web connector MUST request a URL only when its normalised form starts with one of the source's allowed prefixes. It MUST NOT follow a link, a redirect or a canonical URL outside them; such a URL MUST NOT be requested. The connector MUST follow redirects itself, one hop at a time, applying the allow-list and robots.txt to each hop, and MUST NOT follow a redirect from `https` to `http`.

#### Scenario: A link outside the prefix is not requested

- **WHEN** a crawled page links to `https://docs.example.com/handbook-secret/x` and the only allowed prefix is `https://docs.example.com/handbook/`
- **THEN** that URL is never requested

#### Scenario: A redirect out of scope is not followed

- **WHEN** an in-scope page answers `301` with `Location: https://other.example.com/`
- **THEN** `https://other.example.com/` is not requested and the redirecting URL produces no document

#### Scenario: A downgrade redirect is not followed

- **WHEN** a source with `allow_http: true` and both `https` and `http` prefixes has an `https` page that answers `301` to its `http` twin
- **THEN** the `http` URL is not requested

#### Scenario: A redirect inside the scope is followed

- **WHEN** an in-scope page answers `302` with `Location` pointing to another in-scope URL
- **THEN** the target is requested and its page is identified by the target URL

### Requirement: Web crawler obeys robots.txt

Before requesting any page of an origin, the web connector SHALL read that origin's `/robots.txt` once per run and MUST NOT request a page or follow a redirect to a URL that robots.txt disallows for the product token `opencg-web-indexer`, applying RFC 9309 rule matching (the longest matching rule wins, `Allow` wins a tie, `*` and `$` wildcards). A `4xx` robots.txt response MUST mean no restrictions.

#### Scenario: A disallowed page is not requested

- **WHEN** robots.txt has `User-agent: *` and `Disallow: /handbook/private/`
- **THEN** no URL under `/handbook/private/` is requested

#### Scenario: Longest match wins

- **WHEN** robots.txt has `Allow: /` followed by `Disallow: /handbook/private/`
- **THEN** `/handbook/private/x` is not requested and `/handbook/public` is

#### Scenario: Missing robots.txt allows everything

- **WHEN** `/robots.txt` answers `404`
- **THEN** the crawl proceeds with no robots restrictions

### Requirement: Unavailable robots.txt stops the site

A robots.txt `5xx` response, timeout or connection error, or a robots.txt larger than 512 KiB, MUST make the origin unavailable for the run: none of its pages is requested, and each of its queued pages is recorded as a failed item.

#### Scenario: Unavailable robots.txt stops one site

- **WHEN** a source has start URLs on two origins, the first origin's `/robots.txt` answers `503` and the second origin's pages are fetched
- **THEN** no page of the first origin is requested
- **AND** the first origin's queued pages are counted as `skipped{reason="fetch_error"}` and the stored cursor is unchanged

#### Scenario: Unavailable robots.txt for every start URL fails the run

- **WHEN** a source's only start URL is on an origin whose `/robots.txt` answers `503`
- **THEN** the run fails, its status is `failed`, and the stored cursor is unchanged

### Requirement: Web crawler is polite

Every request the web connector makes SHALL carry the `User-Agent` `opencg-web-indexer/1.0 (+https://github.com/Intelliware/opencg)`. Requests to one origin MUST be at least `max(delay_seconds, Crawl-delay)` apart, where `Crawl-delay` is the robots.txt value for `opencg-web-indexer`. The connector MUST make one request at a time.

#### Scenario: Requests carry the User-Agent

- **WHEN** the web connector requests robots.txt and a page
- **THEN** both requests carry `User-Agent: opencg-web-indexer/1.0 (+https://github.com/Intelliware/opencg)`

#### Scenario: Crawl-delay is honoured

- **WHEN** a source has `delay_seconds: 1` and the origin's robots.txt sets `Crawl-delay: 5`
- **THEN** consecutive page requests to that origin are at least 5 seconds apart on the connector's clock

### Requirement: Web crawler obeys nofollow and noindex

The web connector MUST read the `X-Robots-Tag` response header and every `<meta name="robots">` element. A page marked `nofollow` MUST NOT have any of its links followed. A page marked `noindex` MUST NOT be ingested; its links MAY be followed unless it is also `nofollow`. `none` MUST mean `noindex, nofollow`. Directives targeted at another crawler MUST be ignored; untargeted ones and those targeted at `opencg-web-indexer` apply. A link whose `rel` includes `nofollow` MUST NOT be followed.

#### Scenario: Meta nofollow stops link-following

- **WHEN** a page has `<meta name="robots" content="nofollow">` and links to an in-scope page linked from nowhere else
- **THEN** the page is ingested and the linked page is not requested

#### Scenario: A nofollow link is not followed

- **WHEN** a page's only link to an in-scope URL has `rel="nofollow"`
- **THEN** that URL is not requested

#### Scenario: none means noindex and nofollow

- **WHEN** a page has `<meta name="robots" content="none">` and links to an in-scope page linked from nowhere else
- **THEN** no document is ingested for it and the linked page is not requested

#### Scenario: A directive for another crawler is ignored

- **WHEN** a page answers with `X-Robots-Tag: otherbot: noindex`
- **THEN** the page is ingested

#### Scenario: noindex keeps a page out

- **WHEN** a page answers with `X-Robots-Tag: noindex`
- **THEN** no document is ingested for it
- **AND** its in-scope links are followed

### Requirement: Web URLs are normalised

The web connector SHALL normalise every URL before using it: lowercase scheme and host, no default port, no dot segments, `/` for an empty path, no fragment and no empty query.

#### Scenario: Equivalent spellings normalise to one URL

- **WHEN** links point to `HTTPS://Docs.Example.com:443/handbook/./a#top` and `https://docs.example.com/handbook/a`
- **THEN** the page is requested once

### Requirement: Canonical URLs decide web page identity

A page's `<link rel="canonical">` URL is usable when it is inside an allowed prefix and allowed by robots.txt. A page whose usable canonical URL differs from its own MUST produce no document, and the canonical URL MUST be requested so its own response gives the document. Otherwise a page's identity is its URL after redirects; one identity MUST give one document.

#### Scenario: Two URLs, one page

- **WHEN** `https://docs.example.com/handbook/leave?ref=nav` and `https://docs.example.com/handbook/leave` both declare the canonical URL `https://docs.example.com/handbook/leave`
- **THEN** one document is ingested, with source URI `web://<source>/https://docs.example.com/handbook/leave`

#### Scenario: An alias doesn't mask its canonical page

- **WHEN** the crawl reaches the alias `https://docs.example.com/handbook/leave?ref=nav` first, and the canonical page `https://docs.example.com/handbook/leave` is `noindex`
- **THEN** the canonical page is requested and no document is ingested for either URL

#### Scenario: A canonical URL outside the scope is ignored

- **WHEN** an in-scope page declares a canonical URL on another site
- **THEN** the page is identified by its own URL

### Requirement: Web crawler skips binaries

The web connector MUST NOT request a link whose path ends in a known binary file extension. A response whose media type is not `text/html`, `application/xhtml+xml` or `text/plain` MUST be refused before its body is read and counted as `skipped{reason="unsupported"}`. A page whose body contains a NUL byte, whose extracted text is empty, or whose extracted text exceeds 1,000,000 UTF-8 bytes MUST be skipped as unsupported.

#### Scenario: A PDF link is not requested

- **WHEN** a page links to an in-scope `report.pdf`
- **THEN** that URL is not requested

#### Scenario: A binary content type is refused

- **WHEN** an in-scope URL with no extension answers `Content-Type: image/png`
- **THEN** its body is not read, no document is ingested, and `opencg_ingestion_skipped_total{connector="web",reason="unsupported"}` increases by one

### Requirement: Web page content stays data

The web connector SHALL extract page text with the standard library's HTML parser. It MUST NOT execute, render or evaluate page content, MUST NOT request any resource a page references other than links it follows and robots.txt, and MUST NOT pass page content to any external program or preprocessor.

#### Scenario: Scripts are dropped

- **WHEN** a page contains `<script>alert('x')</script>` and a paragraph `Annual leave is 20 days.`
- **THEN** the document body contains `Annual leave is 20 days.` and does not contain `alert`

#### Scenario: Images are not requested

- **WHEN** a crawled page contains `<img src="/handbook/logo.png">` and `<link rel="stylesheet" href="/handbook/site.css">`
- **THEN** neither URL is requested

### Requirement: Web page text and title

The web connector MUST drop `script`, `style`, `noscript`, `template`, `svg`, `math`, `iframe`, `object`, `embed` and `canvas` elements with their content, separate blocks with a blank line, and turn `h1` to `h6` into Markdown heading lines that end with a single line break, so a heading stays in one paragraph with the block after it. A document's title MUST be the page's `<title>`, else its first `h1`, else its URL path.

#### Scenario: Title fallback

- **WHEN** a page has no `<title>` and its first `h1` is `Leave policy`
- **THEN** the document's title is `Leave policy`

#### Scenario: Headings become heading paths

- **WHEN** a page has `<h1>Leave</h1><h2>Annual</h2><p>20 days</p>`
- **THEN** the chunk holding `20 days` has the heading path `Leave > Annual`

### Requirement: Web crawl is bounded

A web crawl SHALL start from the start URLs at depth 0 and queue a page's links only below `max_depth`. It MUST stop after `max_pages` page requests (robots.txt not counted) or at `max_run_minutes`, never sleeping past that deadline. A response over `max_page_bytes` or slower than `timeout_seconds` MUST be a failed item. When no start URL yields an ingested page, a `noindex` page, an in-scope canonical URL or an in-scope redirect, the run MUST fail.

#### Scenario: Depth limit

- **WHEN** a source has `max_depth: 1` and the start page links to page A, which links to page B
- **THEN** A is requested and B is not

#### Scenario: Page budget

- **WHEN** a source has `max_pages: 3` and the site has ten linked in-scope pages
- **THEN** exactly three page requests are made

#### Scenario: A huge Crawl-delay doesn't hold the run

- **WHEN** a source has `max_run_minutes: 5` and robots.txt sets `Crawl-delay: 86400`
- **THEN** the crawl stops after its first page request without sleeping, and the run finishes

#### Scenario: A start URL redirecting out of scope fails the run

- **WHEN** a source's only start URL answers `301` to a URL outside its allowed prefixes
- **THEN** the run fails

#### Scenario: Unreachable start URL fails the run

- **WHEN** a source's only start URL times out
- **THEN** the run fails, its status is `failed`, and the stored cursor is unchanged

### Requirement: Web change detection

The web connector's cursor SHALL record a digest of the documents a crawl produced and the source URIs of the pages the source holds. When a crawl has no failed items and no deletions, and its digest equals the cursor's, `list_changes` MUST return no changed items with the same cursor. A cursor that can't be decoded MUST be treated as no cursor.

#### Scenario: An unchanged site ingests nothing

- **WHEN** a scheduled run crawls a site whose pages and text are the same as at the stored cursor
- **THEN** the run ingests nothing, opens no embedding client, and records the run as unchanged

#### Scenario: A changed page re-ingests

- **WHEN** one page's text changes after the stored cursor
- **THEN** the run ingests the crawled pages and stores a new cursor

#### Scenario: A corrupt cursor means a full run

- **WHEN** the stored cursor is not a valid web cursor
- **THEN** the run crawls as a full run and nothing is reported deleted

### Requirement: Web pages that are gone are tombstoned

For each page source URI in the previous cursor, the web connector SHALL take an outcome from the crawl, or, when the crawl did not request its URL, from a direct request after the crawl that follows no links. It MUST report the URI in the change set's `deleted` list when the page answers `404` or `410`, is `noindex`, is disallowed by robots.txt, answers `301` or `308`, declares a canonical URL other than its own, answers an unsupported content type, or duplicates another page.

#### Scenario: A removed page is tombstoned

- **WHEN** a page ingested by the previous run now answers `404`
- **THEN** its document and chunks are tombstoned, each with an `access_audit_log` row whose `reason` is `source_deleted`

#### Scenario: A page newly disallowed is withdrawn

- **WHEN** a page ingested by the previous run is now disallowed by robots.txt
- **THEN** it is not requested, and its document and chunks are tombstoned

### Requirement: Web pages that fail are kept

The web connector MUST NOT report a remembered page deleted when its request failed (another status, a timeout, a connection error, an oversized response), its origin's robots.txt was unavailable, it answered a temporary redirect, or the budget ran out before it was checked; such a page MUST stay in the new cursor's pages. A remembered page that is still indexable MUST be ingested even when no crawled page links to it.

#### Scenario: A failing page is kept

- **WHEN** a page ingested by the previous run now answers `500`
- **THEN** it is not tombstoned, the run counts it as `skipped{reason="fetch_error"}`, and the stored cursor is unchanged

#### Scenario: An unlinked page is kept

- **WHEN** a page ingested by the previous run is no longer linked from any crawled page but still answers `200`
- **THEN** it is ingested again and not tombstoned

#### Scenario: A page past the budget is kept

- **WHEN** the run reaches `max_pages` before checking a page ingested by the previous run
- **THEN** the page is not tombstoned and stays in the new cursor's pages

### Requirement: Web classification by host

The web connector's `metadata` SHALL give each page the attributes `url` (the canonical URL) and `content_type`, and the canonical URL's host as its classification key, so a source's `classification_map` can map hosts to classifications.

#### Scenario: A host maps to a classification

- **WHEN** a `web` source has `classification_map: {"hr.intranet.example.com": "confidential:hr"}` and crawls a page on that host
- **THEN** the page and its chunks have `classification = "confidential:hr"`

#### Scenario: An unmapped host is skipped

- **WHEN** the same source crawls an in-scope page on a host not in the map
- **THEN** no document is ingested for it and `opencg_ingestion_skipped_total{reason="unmapped_classification"}` increases by one

### Requirement: Web errors don't expose hosts

Before an error of a `web` source is stored, logged or returned, each start URL and allowed prefix MUST be replaced with `<options.start_urls>` or `<options.allowed_prefixes>`, each of their hosts with `<options host>`, and each `allow_private_hosts` entry with `<allowed host>`, both as written and in normalised (lowercase) form.

#### Scenario: A failed run's error hides the host

- **WHEN** a `web` source with start URL `https://Intranet.Example.com/handbook/` fails because its start URL times out
- **THEN** its `last_error` on `/connectors` and the run's `error` on `/runs/recent` do not contain `intranet.example.com`

### Requirement: Safe HTTP connections and redirects

`safe_http` MUST connect only to an address it checked, verify TLS against the URL's host, and ignore proxy and `.netrc` settings. It MUST check each redirect target before requesting it, refuse `https` to `http`, drop sensitive headers when the origin changes, and follow at most the caller's limit, returning the redirect unfollowed when the limit is 0. Errors MUST name the host, never a resolved address.

#### Scenario: Connection is pinned to the checked address

- **WHEN** a request is made to a host that passed the check
- **THEN** the TCP connection is opened to the checked address, and the request's `Host` header names the host

#### Scenario: The next checked address is tried

- **WHEN** a host resolves to a public IPv6 and a public IPv4 address and connecting to the IPv6 one fails
- **THEN** the connection is opened to the IPv4 address

#### Scenario: Redirect to a private address refused

- **WHEN** a public URL redirects to `http://10.0.0.5/`
- **THEN** the redirect is not followed and the call fails

#### Scenario: Unfollowed redirect

- **WHEN** a caller with a redirect limit of 0 requests a URL that answers `301`
- **THEN** the call returns the `301` response with its resolved `Location`, and no second request is made

### Requirement: CLI tenant flag

The ingestion CLI (`git` and `re-extract`) SHALL accept `--tenant` defaulting to the configured `tenant`, and MUST exit non-zero without writing if the value is not in `tenancy.tenants`.

#### Scenario: Unlisted CLI tenant is rejected

- **WHEN** an operator runs `opencg-ingest git --tenant globex ...` and `tenancy.tenants` is `[default, acme]`
- **THEN** the command exits non-zero naming `globex` and writes no rows

### Requirement: Scheduled community detection

The ingestion service SHALL run community detection every `graph.communities.every_minutes` minutes, first one interval after start-up, on the event loop with one dedicated database connection, running only the Louvain computation in a worker thread. A value of 0 or `enabled: false` MUST NOT start the schedule. Each run SHALL increment `opencg_community_runs_total{tenant,outcome}`.

#### Scenario: The schedule runs the job

- **WHEN** the ingestion service has run for one interval with the default configuration
- **THEN** a `community_run` row with `trigger = 'schedule'` exists and the runs counter has increased

#### Scenario: The schedule is off

- **WHEN** `OPENCG__GRAPH__COMMUNITIES__EVERY_MINUTES=0`
- **THEN** the service starts no community loop

#### Scenario: Detection doesn't block requests

- **WHEN** a scheduled run is in progress
- **THEN** `GET /healthz` on the ingestion service still answers within its usual time

### Requirement: Community job connection discipline

The job SHALL take its advisory lock, do every read and write, and release the lock on one dedicated connection on the event loop, unlocking in a `finally` before the connection returns to the pool. The worker thread MUST NOT use the connection pool.

#### Scenario: A failed run releases its lock

- **WHEN** a run fails after taking the advisory lock
- **THEN** the lock is released on the same connection, and the next trigger takes it

### Requirement: detect-communities CLI subcommand

The CLI SHALL provide `detect-communities [--force]`, which runs the job once with `trigger = 'cli'` and prints the run's status and operator counts. With `graph.communities.enabled` false it MUST exit non-zero with a clear message.

#### Scenario: A forced run

- **WHEN** an operator runs `detect-communities --force` on an unchanged graph
- **THEN** the run is recorded as `succeeded`, not `skipped`, and the command prints its status and community count

#### Scenario: Communities disabled

- **WHEN** `graph.communities.enabled` is false and an operator runs `detect-communities`
- **THEN** the command exits non-zero, says communities are disabled, and writes no run row

### Requirement: Ingest events for new and changed documents

After a parent document and all its chunks are written, ingestion SHALL publish one `IngestEvent` to the Valkey stream `opencg:enrichment:ingest-events`: `document_created` when the document is new, `document_updated` when its `content_hash` changed. It MUST publish nothing for an unchanged document or for a chunk.

#### Scenario: New document

- **WHEN** a git ingest writes a document that was not in the catalogue
- **THEN** one `document_created` event with its `tenant`, `entity_id`, `source`, `source_uri` and `content_hash` is added to the stream

#### Scenario: Unchanged re-ingest

- **WHEN** the same repository is ingested twice with no file changes
- **THEN** the second ingest adds no event to the stream

#### Scenario: Edited document

- **WHEN** a re-ingest finds a document whose content hash differs from the stored one
- **THEN** one `document_updated` event is added for the parent document and none for its chunks

### Requirement: Event publishing is best-effort

A failure to publish an ingest event SHALL NOT fail or slow the ingest beyond one bounded attempt (timeout at most 2 seconds). It MUST log a warning naming the entity ID and increment `opencg_enrichment_events_total{event,outcome="error"}`; a successful publish increments it with `outcome="published"`.

#### Scenario: Valkey down during ingest

- **WHEN** Valkey is unreachable while a repository is ingested
- **THEN** the ingest run finishes with every document written
- **AND** `opencg_enrichment_events_total{outcome="error"}` increases once per new or changed document

### Requirement: Run history is stored in Postgres

The ingestion service SHALL store every run it records, one-off and scheduled, as a row of `opencg.ingestion_run` keyed by `run_id` and scoped to the configured tenant, and SHALL update that row in place as the run's status and counts change. Run history MUST survive a restart of the ingestion service or of Postgres. The table MUST be created by a re-runnable init script.

#### Scenario: History survives a restart

- **WHEN** a `POST /run/git` run reaches `succeeded` and the ingestion service is then restarted
- **THEN** `GET /runs/recent` after the restart still lists that run with its `status`, `parents` and `chunks`

#### Scenario: Scheduled run is stored

- **WHEN** the scheduler runs the `handbook` source
- **THEN** an `opencg.ingestion_run` row exists with `source = 'handbook'`, `trigger = 'schedule'` and `requested_by = 'opencg-scheduler'`

#### Scenario: Reads are scoped to the tenant

- **WHEN** `opencg.ingestion_run` holds rows for tenants `default` and `other` and the service runs as tenant `default`
- **THEN** `GET /runs/recent` and `GET /runs` return only the `default` rows

### Requirement: A run is never started without a record

The ingestion service MUST create a run's record before it starts the run. If the record can't be created, `POST /run/git` SHALL return `503` and start nothing, and the scheduler SHALL skip that tick for the source. Failing to update a record after the run started MUST NOT fail the run; it SHALL be logged with the run ID and counted in `opencg_ingestion_run_record_errors_total{op}`.

#### Scenario: Postgres unavailable at submission

- **WHEN** inserting the run record fails and a client posts `POST /run/git`
- **THEN** the ingestion service answers `503`, no ingest starts, and `opencg_ingestion_run_record_errors_total{op="add"}` increases by one
- **AND** the pipeline's `POST /ingestion/git/run` answers `503`, not `502`

#### Scenario: Update failure doesn't fail the ingest

- **WHEN** the run record's update to `succeeded` fails after the catalogue writes committed
- **THEN** the ingested entities stay in the catalogue and `opencg_ingestion_run_record_errors_total{op="update"}` increases by one

#### Scenario: Restart after a failed final update

- **WHEN** a source run's update to `succeeded` failed and the ingestion service then restarts
- **THEN** the run's row is `interrupted` with an `error` saying no terminal status was recorded
- **AND** its entities remain in the catalogue and the source's `connector_state` still records the run as succeeded

### Requirement: Interrupted runs are marked at startup

On startup, before it accepts requests or starts the scheduler, the ingestion service SHALL attempt to set every `queued` or `running` run of its tenant to `interrupted`, with a `finished_at` and an `error` saying no terminal status was recorded. It SHALL count them per connector in `opencg_ingestion_runs_total{connector,status="interrupted"}` and MUST NOT change `opencg.connector_state`. A failed attempt MUST NOT stop startup.

#### Scenario: Run cut short by a restart

- **WHEN** the ingestion service stops while a run is `running` and then starts again
- **THEN** `GET /runs/recent` shows that run with `status = interrupted`, a `finished_at` and a non-empty `error`
- **AND** the source's `connector_state` row is unchanged

#### Scenario: Recovery fails at startup

- **WHEN** the recovery update fails at startup
- **THEN** the failure is logged, `opencg_ingestion_run_record_errors_total{op="recover"}` increases by one and the service still starts
- **AND** the `queued` and `running` rows are unchanged until a later startup's recovery succeeds

#### Scenario: Finished runs are left alone

- **WHEN** the service starts and its history holds `succeeded` and `failed` runs
- **THEN** those runs keep their status, `finished_at` and `error`

### Requirement: Run history retention

The ingestion service SHALL delete its tenant's runs that started more than `ingestion.runs.retention_days` days ago (default `90`, allowed `1` to `3650`) and are in a terminal status, at startup and after each run finishes. It MUST NOT delete a `queued` or `running` run. A failed prune MUST be logged and counted with `op="prune"` and MUST NOT fail a run.

#### Scenario: Old runs are pruned

- **WHEN** `retention_days = 30` and a `succeeded` run started 31 days ago
- **THEN** after the next run finishes, that run is no longer in `opencg.ingestion_run`

#### Scenario: Active runs are kept

- **WHEN** a run started 31 days ago is still `running` and `retention_days = 30`
- **THEN** a prune leaves it in place

#### Scenario: Out-of-range retention is refused

- **WHEN** `ingestion.runs.retention_days` is `0`
- **THEN** loading the configuration fails with an error naming `ingestion.runs.retention_days`

### Requirement: Paged run history

`GET /runs` SHALL return `{runs, next_before}` with the tenant's runs newest first by `started_at` then `run_id`. It SHALL accept `limit` (1 to 200, default 50), `before` (the cursor from a previous `next_before`), `source` and `status`. `next_before` MUST be `null` when no older run matches. A malformed `before`, an unknown `status` or an out-of-range `limit` MUST return `400`.

#### Scenario: Paging back through history

- **WHEN** the tenant has 120 runs and a client calls `GET /runs?limit=50`, then follows `next_before` twice
- **THEN** the three pages hold 50, 50 and 20 runs with no run repeated or skipped, and the last page has `next_before = null`

#### Scenario: Stable while new runs arrive

- **WHEN** a new run starts between a client's first and second page requests
- **THEN** the second page neither repeats a run from the first page nor includes the new run

#### Scenario: Filter by source and status

- **WHEN** a client calls `GET /runs?source=handbook&status=failed`
- **THEN** every returned run has `source = "handbook"` and `status = "failed"`

#### Scenario: Bad cursor

- **WHEN** a client calls `GET /runs?before=not-a-cursor`
- **THEN** the response is `400`

### Requirement: Run history through the pipeline

The pipeline SHALL proxy `GET /ingestion/runs` to the ingestion service's `GET /runs`, passing the query string through, and SHALL authorize it as `ingestion.read`.

#### Scenario: Reader sees history

- **WHEN** in `oidc` mode a principal allowed `ingestion.read` calls `GET /ingestion/runs?limit=10` on the pipeline
- **THEN** the response is the ingestion service's page of at most 10 runs

#### Scenario: Unauthorized caller

- **WHEN** in `oidc` mode a principal without `ingestion.read` calls `GET /ingestion/runs`
- **THEN** the response is `403` and an `access_audit_log` row records the denial

### Requirement: Kind induction after an ingestion run

When a run finishes with text extraction enabled and ontology induction enabled, the ingestion service SHALL run kind induction for the run's source once per chunk classification from which the run first created at least `min_new_concepts` concepts. Induction MUST NOT change the run's status, and the run summary MUST report the number of kinds created and reused, and the number of concepts kinded.

#### Scenario: A run with enough new concepts triggers induction

- **WHEN** a git run first creates 35 concepts, all from `public` chunks, and `min_new_concepts` is 20
- **THEN** induction runs once for that run's source
- **AND** the run summary reports kinds created, kinds reused and concepts kinded

#### Scenario: A small run skips induction

- **WHEN** a run first creates 5 concepts and `min_new_concepts` is 20
- **THEN** no induction call is made
- **AND** `opencg_kind_induction_total{outcome="skipped"}` increments

#### Scenario: Extraction off means no induction

- **WHEN** a run finishes with `providers.extraction.enabled = false`
- **THEN** no induction call is made

### Requirement: Ontology subcommands

The ingestion CLI SHALL provide `induce-kinds --source <uri-prefix>`, which runs kind induction over already-ingested content from that source, and `classify-concepts [--source <uri-prefix>] [--limit N]`, which assigns kinds to unkinded concepts in batches, obeying the grounding mode. Both MUST print a summary and record tokens under their own stages.

#### Scenario: Existing content gets kinds

- **WHEN** an operator runs `opencg-ingest induce-kinds --source git://opencg-corpus-retail-internal/` on a seeded stack
- **THEN** candidate kinds are created or reused from that source's concepts
- **AND** the command prints kinds created, kinds reused and concepts kinded

#### Scenario: Classification fills in unkinded concepts

- **WHEN** an operator runs `opencg-ingest classify-concepts --limit 100` and 100 unkinded concepts exist
- **THEN** each is assigned a kind or left unkinded according to the grounding mode
- **AND** each assignment has a lineage row with activity `classification`
- **AND** `opencg_tokens_total{stage="concept_classify"}` increases

#### Scenario: Strict classification leaves candidate kinds unassigned

- **WHEN** grounding is `strict` and the best kind for a concept is a candidate
- **THEN** the concept stays unkinded

### Requirement: Re-extraction with kinds and lineage

`re-extract` SHALL give the extractor each chunk's embedding for kind selection, read from the vector store by the chunk's point ID, or computed with the configured embedder and token-accounted when the point is missing. It MUST write the same lineage, kind assignment and link rows as the connector hook.

#### Scenario: A missing vector is recomputed

- **WHEN** `re-extract` reaches a chunk whose point is missing from the vector store
- **THEN** the chunk is embedded with the configured embedder and extracted with a kind subset
- **AND** the embedding's tokens are accounted

#### Scenario: Re-extraction records lineage

- **WHEN** `re-extract` extracts a concept from a chunk
- **THEN** an `extraction` lineage row cites the chunk with its current revision
