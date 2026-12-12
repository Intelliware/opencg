# upgrade-graphifyy: take the graphifyy 0.9 security fix without changing code-symbol IDs

Status: approved for implementation under the owner's instruction (2026-12-08) to execute the whole roadmap; the owner's final approval is the merge of this PR.

## Why

Roadmap item `upgrade-graphifyy` (Next band, size S). Dependabot alert 109, [GHSA-pcc4-rvhr-2pr8](https://github.com/advisories/GHSA-pcc4-rvhr-2pr8): graphifyy before 0.9.70 runs capital-F Fortran files (`.F`, `.F90`, `.F95`, `.F03`, `.F08`) through `cpp`, and its `-nostdinc -I /dev/null` hardening does not stop `#include "/abs/path"` or `#include "../../.."`. Indexing an untrusted repository therefore reads host files and inlines them into the code graph. The ingestion image installs `build-essential`, so GNU `cpp` is on its `PATH` and the flaw is live in `make ingest-git` and `POST /run/git`. With a stand-in `cpp` that resolves includes the way GNU `cpp` does, a two-line fixture makes 0.8.38 store a temp-file canary as a concept label, which the graph routes and MCP tools then serve.

The fix is in 0.9.70, outside today's `graphifyy>=0.8,<0.9` pin. PR #22 found that a plain bump breaks `test_extract_code_symbol_ids_are_stable`. Probing 0.9.129 and 0.9.70 against this repository shows why, and turns up two more problems:

- **0.9 moves its AST cache into the working directory.** 0.8 kept the cache next to the source file, inside our throwaway copy, so it was deleted with the copy and never reused across ingests. 0.9 writes it to `graphify-out/cache/` in the current working directory, where it outlives the copy. On a hit it rebuilds node IDs from the file's absolute path, so the same content extracted from a different temporary checkout gets IDs like `var_folders_..._opencg_code_f1viicdn_evals_checks_greeter`. Today's runner extracts every code file twice (once directly, once inside `chunk_code_by_symbols`), and the second call always hits. Every re-ingest would mint new chunk IDs.
- **The ingestion image can't write that cache.** It runs as a user who can't write to `/app`, its working directory. With 0.9's defaults every code file raises `PermissionError`, falls back to text chunking and loses its code graph, and the smoke code-graph check fails.
- **`extractor_version` is already wrong.** Neither 0.8.38 nor 0.9 exposes `graphify.__version__`, so every row is recorded as `graphifyy/0.0.0`, against the knowledge-graph spec's `graphifyy/{version}`.

This is a security fix, not a benchmark row. It sits in Next, and the roadmap programme doesn't measure it. It must still not move any benchmark result. The design keeps every code-symbol ID that 0.8 and 0.9 both produce byte-identical, so re-ingesting a repository after the upgrade doesn't re-key its chunks.

## What Changes

- **graphifyy moves to `>=0.9.70,<0.10`**, with `uv.lock` at 0.9.129. 0.9 adds no third-party packages to the lock.
- **One adapter calls graphifyy's extractor.** A new module, `opencg_ingestion/graphifyy_adapter.py`, holds `extract_code_graph(path, *, repo_root=None)`, `has_extractor(path)` and `extractor_version()`. The runner, the chunker and the graph writer all go through it, so no other module reaches into graphifyy's private extractor table. Each call:
  - gives graphifyy a fresh, throwaway cache directory, so nothing is written to the working directory and no cache entry is ever reused;
  - anchors node IDs at the file's own directory, which reproduces 0.8's IDs (`checks_greeter_greet` for method `greet` of class `Greeter` in `evals/checks.py`);
  - strips the temporary checkout's prefix from any ID or edge endpoint that 0.9 still derives from it (for example, a TypeScript import of a sibling file we didn't copy), leaving the repository-relative part;
  - keeps graphifyy's per-file progress line out of stdout (debug log) and drops its "stat index switched" warning.
- **The C preprocessor never runs on repository content** (design D12, added after code review). graphifyy 0.9's include filter doesn't catch every form `cpp` accepts, so the adapter makes graphifyy parse capital-F Fortran as it does on a host without `cpp`: `#include` lines blanked, no macro expansion. If a later graphifyy removes the hook this relies on, ingestion refuses to start.
- **Each code file is extracted once.** `chunk_code_by_symbols` accepts the graph the runner already has, as the knowledge-graph spec requires.
- **The code-graph writer follows 0.9's output.** Stub nodes, which have neither a source file nor a source location, are references to names defined elsewhere (`Path`, `RuntimeError`, `parametrize`). They are no longer stored as concepts on their own. A mapped edge that points at one still creates its concept, named by the stub's label. File nodes that carry a source file but no line (SQL, Terraform, `.csproj`) are kept. An edge whose source isn't stored no longer creates a concept for its target. 0.9 emits about 13 times as many of these as 0.8 (404 against 30 in this repository), and 1,100 of the 1,201 edges into them are `references`, which the writer drops, so they would only be orphan concepts.
- **`extractor_version` names the installed release**, read from package metadata, so rows say `graphifyy/0.9.129`.
- **Stylesheets stay on the paragraph chunker.** 0.9 adds `.css` to its extractor table; `.css`, `.scss` and `.sass` keep today's text chunking.
- **A regression test proves the host-file read is blocked.** It builds a fixture repository in a temporary directory, with Fortran files that include a canary file the test creates, by absolute path and by `../` traversal. It runs that repository through the git connector's file walk, the code extractor, the chunker and the graph writer. A stand-in `cpp` that resolves includes like GNU `cpp` makes the test meaningful on every platform. A second variant uses the real `cpp` where GNU `cpp` is installed (CI's runner, the ingestion image). Before the upgrade the test fails on 0.8.38; after it, it passes.
- **Docs:** the CHANGELOG records the fix and its effects. `SECURITY.md` drops the graphifyy row. `docs/OPERATIONS.md` adds CSS to the paragraph-chunked list and says to rebuild the ingestion image. `README.md` drops its fixed language count.

## Capabilities

### Modified Capabilities

- `knowledge-graph`: code extraction runs once per file through an isolated cache and can't read host files; symbol IDs are defined as today's, independent of the checkout location; sourceless stub nodes are external targets; `extractor_version` names the installed release.
- `ingestion`: the connector framework hands each code file's single extraction to `chunk_code_by_symbols`, which takes a precomputed graph; the git connector's text extensions never use the symbol chunker.

## Impact

- **Code:** `services/ingestion/pyproject.toml`, `uv.lock`, `services/ingestion/src/opencg_ingestion/{graphifyy_adapter,chunking,pipeline_runner,graph_writer}.py`, the `connectors/git.py` docstring, and tests in `services/ingestion/tests/`. Open PRs #25 and #27 also edit `graph_writer.py` and `pipeline_runner.py`. This change keeps its edits there to a few lines so either can rebase easily.
- **Data:** none to migrate. Code-symbol IDs that 0.8 and 0.9 both produce are unchanged; on this repository that is every symbol in 227 of 370 code files, and the other files differ only by symbols that 0.9 newly recognises. Two one-time effects on the first re-ingest:
  - shell-script symbol IDs change once, because 0.8 embedded the temporary path in them (they were new on every ingest);
  - files with newly recognised symbols gain chunks.
  Existing rows keep `extractor_version = graphifyy/0.0.0` until their file is re-ingested.
- **Discovery:** 0.9 recognises more languages (COBOL, OCaml, R, Solidity, Lisp, CommonJS and others), so repositories containing them yield more documents. The ingestion spec already makes discovery graphifyy's job (`collect_files`).
- **Roadmap:** the item's Scope says "by deriving them from repository-relative paths". Repository-root-relative IDs would re-key every code chunk on the first re-ingest after the upgrade. Re-ingest doesn't remove a document's old chunks, so every code chunk would be duplicated in the catalogue and Qdrant (design D4). This pull request rewords the Scope to "from the file's name, never the temporary checkout, keeping today's IDs".
- **Security:** closes alert 109. No route, OPA policy, classification or audit path changes.
- **Operations:** rebuild the ingestion image, because `make up-d` reuses an existing `opencg/ingestion:local` and would keep 0.8.38 running. No SQL or settings change. After deploying, re-ingest a repository to record the real `extractor_version`.
