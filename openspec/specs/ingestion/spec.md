# Ingestion

## Purpose

Ingest external knowledge through shared CLI and HTTP connector implementations with observable run status.

## Requirements

### Requirement: Connector framework

The ingestion service SHALL continue to expose connectors through both a CLI binary AND an HTTP surface as established by prior changes. This change MODIFIES the file-discovery and chunking layer used by every connector: discovery delegates to `graphify.collect_files(target_path)`, and chunking is **type-aware** — code files use symbol-level chunking via `graphify.extract([path])`, non-code files use the existing paragraph chunker.

The connector framework MUST NOT bypass either path. Every newly-ingested file MUST be dispatched by extension (or by an explicit `force_text` override on the connector configuration) to exactly one of the two chunkers.

#### Scenario: Code file is dispatched to symbol chunker

- **WHEN** the git connector processes a file whose extension is in the graphifyy code-extensions set (Python, TypeScript, Go, Rust, Java, etc.)
- **THEN** chunking calls `chunk_code_by_symbols(path, body)` which invokes graphifyy's extractor
- **AND** one chunk is produced per symbol (class, function, method)

#### Scenario: Markdown file is dispatched to paragraph chunker

- **WHEN** the git connector processes a `.md` file
- **THEN** chunking calls the existing `chunk_text(body)` paragraph chunker
- **AND** graphifyy's extractor is not invoked

### Requirement: Git connector

The git connector SHALL clone the repo, derive stable entity IDs from `(tenant, source_uri)`, compute content hashes, and emit `GitDocument`s.

File discovery MUST use `graphify.collect_files(repo_path)` and honour `.graphifyignore`. Code files MUST use symbol-aware graphifyy chunking; non-code files MUST use the paragraph chunker. Per-file discovery or parse failures MUST log a structured warning and allow the ingest to continue.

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

- **WHEN** graphifyy's discovery or extraction raises on a single corrupted file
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

### Requirement: Ingestion HTTP surface

The ingestion service SHALL expose the following HTTP endpoints on port `8100`:

- `GET /healthz` - liveness, returns `{"status":"ok"}`.
- `GET /readyz` - readiness; returns `200` once the underlying storage (Postgres + Qdrant + Ollama embeddings) is reachable.
- `GET /connectors` - returns a JSON array of `{name, supported, reason?}` entries. `git` MUST have `supported = true`. `confluence`, `custom-api`, and `web` MUST have `supported = false` with a `reason` naming the change that will implement them.
- `POST /run/git` - body `{"repo_url": <string>, "classification"?: <string>}`. MUST return `{run_id, status}` immediately and execute the git ingest in a background task using the same `pipeline_runner.run` code path as the CLI.
- `GET /runs/recent` - returns the most recent 100 runs as `[{run_id, connector, repo, started_at, finished_at, status, parents, chunks, error, classification, requested_by}]`, in-memory.

Run history MAY be in-memory only. Durability across container restarts is deferred to a follow-up change.

`classification` MUST default to `internal` and MUST match `public`, `internal` or `confidential:<domain>` where `<domain>` is lowercase letters, digits and hyphens; any other value MUST be rejected with `400`. Every parent and chunk entity created by the run MUST carry that classification in the catalogue and in the vector payload. The CLI MUST accept the same value through a `--classification` option.

In `oidc` mode, every endpoint except `/healthz` and `/readyz` MUST require a valid access token, `GET /connectors` and `GET /runs/recent` MUST be authorized as `ingestion.read`, and `POST /run/git` MUST be authorized as `ingestion.run` through the shared OPA client, with denials recorded in `opencg.access_audit_log`. `requested_by` MUST be the authenticated principal (the stub principal in `none` mode).

#### Scenario: Health endpoints

- **WHEN** the ingestion service is up
- **THEN** `GET /healthz` returns `200` with `{"status":"ok"}`
- **AND** `GET /readyz` returns `200` only when the storage backends are reachable

#### Scenario: Connectors enumeration

- **WHEN** a client calls `GET /connectors`
- **THEN** the response contains `git` with `supported = true`
- **AND** the response contains `confluence`, `custom-api`, and `web` with `supported = false` and a `reason` field

#### Scenario: Run lifecycle observable via /runs/recent

- **WHEN** a `POST /run/git` triggers a background run that eventually succeeds
- **THEN** `GET /runs/recent` shows the run progressing through `queued → running → succeeded`
- **AND** the final entry carries the populated `parents` and `chunks` counts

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

### Requirement: Symbol-level code chunking

The ingestion service SHALL provide `chunk_code_by_symbols(path, source_text) -> list[Chunk]`. The function MUST:

1. Call `graphify.extract([path])` to obtain the file's symbol nodes.
2. For each node, extract the source-text span between the symbol's start and end lines.
3. Yield one `Chunk` per symbol, in document order, with chunk metadata including the symbol's stable id (`module.path.ClassName.method_name` shape), the symbol kind (`class` / `function` / `method`), and the start/end line numbers.

Edge handling:
- Symbols smaller than the configured `min_symbol_chars` (default 50) MUST be merged with adjacent symbols in the same scope, up to `target_chars` (default 2000).
- Symbols larger than the configured `max_symbol_chars` (default 8000) MUST be split by the paragraph chunker, with each sub-chunk carrying the parent symbol's id.
- Files that produce zero symbols (e.g., a config-heavy YAML script that ended up in the code path by extension) MUST fall back to the paragraph chunker for the whole file.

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

### Requirement: Re-extract CLI subcommand

The `opencg-ingest` CLI SHALL gain a `re-extract` subcommand that walks every chunk in the catalog (filtered optionally by `--source` and `--since`) and runs `extract_for_chunk` against each. The subcommand SHALL be idempotent (skip chunks whose latest evidence row was written by the current or newer extractor version) and SHALL respect the same `extraction.timeout_seconds` and best-effort error handling as the connector hook.

#### Scenario: Re-extract uses latest version filtering

- **WHEN** the operator runs `opencg-ingest re-extract --source git` and the configured `extractor_version` is `v2`
- **THEN** chunks whose latest `relationship_evidence` row already has `extractor_version = "v2"` are skipped
- **AND** chunks with no evidence row OR an older version are re-extracted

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
