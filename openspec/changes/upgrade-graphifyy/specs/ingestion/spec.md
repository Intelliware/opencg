## MODIFIED Requirements

### Requirement: Symbol-level code chunking

The ingestion service SHALL provide `chunk_code_by_symbols(path, source_text, *, graph=None) -> list[Chunk]`. The function MUST:

1. Use `graph`, the file's `{nodes, edges}` from graphifyy, when the caller passes it. Only when `graph` is omitted, call `graphifyy_adapter.extract_code_graph(path)` to obtain it.
2. For each symbol node, extract the source-text span between the symbol's start and end lines.
3. Yield one `Chunk` per symbol, in document order, with chunk metadata including the symbol's stable id (`<file stem>_<class>_<method>` shape, e.g. `checks_greeter_greet`), the symbol kind (`class` / `function` / `method`), and the start/end line numbers.

Edge handling:
- Symbols smaller than the configured `min_symbol_chars` (default 50) MUST be merged with adjacent symbols in the same scope, up to `target_chars` (default 2000).
- Symbols larger than the configured `max_symbol_chars` (default 8000) MUST be split by the paragraph chunker, with each sub-chunk carrying the parent symbol's id.
- Files that produce zero symbols (e.g., a config-heavy YAML script that ended up in the code path by extension) MUST fall back to the paragraph chunker for the whole file.

`is_code_path` MUST return false for every extension the git connector ingests as text: Markdown, reStructuredText, plain text, YAML, TOML, JSON, INI, HTML and stylesheets (`.css`, `.scss`, `.sass`). This holds even when graphifyy's extractor table lists the extension.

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

#### Scenario: A passed graph is not extracted again

- **WHEN** the caller passes `graph` to `chunk_code_by_symbols`
- **THEN** graphifyy's extractor is not called
- **AND** the chunks' symbol ids are ids of nodes in `graph`

#### Scenario: Stylesheet stays on the paragraph chunker

- **WHEN** the git connector processes `src/app/globals.css`
- **THEN** `is_code_path` returns false and the paragraph chunker handles it
