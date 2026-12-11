## MODIFIED Requirements

### Requirement: Connector framework

The ingestion service SHALL continue to expose connectors through both a CLI binary AND an HTTP surface as established by prior changes. This change MODIFIES the file-discovery and chunking layer used by every connector: discovery delegates to `graphify.collect_files(target_path)`, and chunking is **type-aware** — code files (where `is_code_path(path)` is true) use symbol-level chunking over the file's single extraction from `graphifyy_adapter.extract_code_graph`, non-code files use the existing paragraph chunker.

The connector framework MUST NOT bypass either path. Every newly-ingested file MUST be dispatched by extension (or by an explicit `force_text` override on the connector configuration) to exactly one of the two chunkers.

#### Scenario: Code file is dispatched to symbol chunker

- **WHEN** the git connector processes a file for which `is_code_path` is true (Python, TypeScript, Go, Rust, Java, etc.)
- **THEN** the file is extracted once with `graphifyy_adapter.extract_code_graph`
- **AND** chunking calls `chunk_code_by_symbols(path, body, graph=<that extraction>)`
- **AND** one chunk is produced per symbol (class, function, method)

#### Scenario: Markdown file is dispatched to paragraph chunker

- **WHEN** the git connector processes a `.md` file
- **THEN** chunking calls the existing `chunk_text(body)` paragraph chunker
- **AND** graphifyy's extractor is not invoked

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
