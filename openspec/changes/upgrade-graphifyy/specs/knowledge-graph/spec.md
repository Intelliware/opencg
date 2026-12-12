## ADDED Requirements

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

## MODIFIED Requirements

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
