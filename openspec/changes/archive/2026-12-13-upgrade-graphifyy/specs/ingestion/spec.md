## MODIFIED Requirements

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
