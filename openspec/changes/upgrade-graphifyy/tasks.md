## 0. Roadmap and approval

- [x] 0.1 Set the `upgrade-graphifyy` item in `ROADMAP.md` to `proposed`, with Owner `emphilip`, and reword its Scope as the proposal's Impact says (design D4)
- [x] 0.2 `openspec validate upgrade-graphifyy --strict` and `make check-roadmap` pass
- [ ] 0.3 Blind proposal review; address every finding
- [ ] 0.4 Record approval and set the item to `in-progress`

## 1. Negative control and the adapter

- [ ] 1.1 Add the advisory regression test (design D11) to `services/ingestion/tests/test_graphifyy_advisory.py`:
  - a canary file outside a fixture repository, both under `tmp_path`;
  - `.F90` files with absolute and traversal includes;
  - the stand-in `cpp` on `PATH`, plus a real-GNU-`cpp` variant that is skipped otherwise;
  - `walk_repo`, `_extract_code` and `write_code_graph` against the recording fake connection;
  - checks that the canary is absent from nodes, edges, chunk text, chunk metadata and SQL arguments, and that each fixture file produced Fortran symbols
- [ ] 1.2 Run the test against graphifyy 0.8.38, before the upgrade, and confirm it fails because the canary reaches a concept label. Record the output in the pull request. Don't commit the failing state
- [ ] 1.3 Move `services/ingestion/pyproject.toml` to `graphifyy>=0.9.70,<0.10` and run `uv lock --upgrade-package graphifyy`. Check that the lock diff only touches graphifyy (design D1)
- [ ] 1.4 Add `opencg_ingestion/graphifyy_adapter.py` (design D2, D3, D5, D8, D10):
  - `extract_code_graph(path, *, repo_root=None)`, with a fresh `cache_root`, `root=path.parent`, `parallel=False`, stdout captured to a debug log and the prefix stripped;
  - `extractor_version()`;
  - the warning filter
- [ ] 1.5 Unit tests for the adapter:
  - two extractions of the same body from two temporary directories in one process give identical node ids and edges;
  - extraction succeeds with a read-only working directory and leaves no `graphify-out` there, and its cache directory is gone afterwards;
  - pinned expected IDs for the `evals/checks.py` sample (the established IDs);
  - a TypeScript file importing `./server.js` yields the repository-relative target and no materialisation directory name;
  - `extractor_version()` equals `graphifyy/` plus the installed version from package metadata, and gives `graphifyy/unknown` when the metadata is missing;
  - nothing is printed to stdout

## 2. Wire it in

- [ ] 2.1 `chunking.py`: `chunk_code_by_symbols(..., graph=None)` uses the passed graph or calls `extract_code_graph` (design D6); add `.css`, `.scss` and `.sass` to the text-extension exclusion (design D9); use `extractor_version()`
- [ ] 2.2 `pipeline_runner._extract_code`: one `extract_code_graph(use_path, repo_root=<materialisation root>)` call, passed to the chunker; the span's `extractor_version` from the adapter. Pass `repo_root=None` for a real on-disk file
- [ ] 2.3 `graph_writer.py`: skip nodes without a `source_location`; name an on-the-fly stub concept by the stub's label (design D7); use `extractor_version()`. Give the existing writer tests' fixture nodes a `source_location`, as real output has
- [ ] 2.4 Tests:
  - `_extract_code` calls graphifyy's extractor once per file, and every chunk `symbol_id` is a node id in its graph;
  - the passed-graph path makes no extractor call;
  - `.css` routes to the paragraph chunker;
  - an unreferenced stub isn't stored, and a stub behind `imports_from` becomes a concept named by its label;
  - concept, edge and evidence rows and chunk metadata carry `graphifyy/<installed version>`;
  - the smoke fixture `context_tools.py`, run through `_extract_code` and `write_code_graph`, gives at least two concepts, one mapped edge and one symbol chunk (the offline form of the smoke code-graph check)
- [ ] 2.5 `make test-ingestion` and `make test-pipeline` pass, including `test_extract_code_symbol_ids_are_stable`; the advisory test passes with the stand-in `cpp`

## 3. Docs

- [ ] 3.1 CHANGELOG `[Unreleased]`:
  - Security: alert 109 fixed;
  - Fixed: `extractor_version` and the temporary-path shell-script IDs;
  - Changed: more languages discovered, stub concepts, the one-time chunk effects on re-ingest
- [ ] 3.2 `SECURITY.md`: remove the graphifyy row from the advisory table
- [ ] 3.3 `docs/OPERATIONS.md`: list stylesheets with the paragraph-chunked types. README and `connectors/git.py`: drop the fixed language count
- [ ] 3.4 `make check-docs` passes

## 4. Offline checks

- [ ] 4.1 `make lint typecheck`
- [ ] 4.2 `make test-ingestion test-pipeline test-shared test-scripts`
- [ ] 4.3 `make check-agent-guides check-docs check-dashboards check-roadmap check-bench-workflows`
- [ ] 4.4 `openspec validate upgrade-graphifyy --strict`
- [ ] 4.5 Build the ingestion image alone (`docker build -f services/ingestion/Dockerfile .`). Inside it, as the runtime user, run the advisory test's real-`cpp` variant and one extraction with `/app` as the working directory

## 5. Live stack (owner)

- [ ] 5.1 `make up-d` to rebuild ingestion with graphifyy 0.9.129
- [ ] 5.2 `make smoke`: the "code graph populated" check passes and the code-graph edges carry `graphifyy/0.9.129`
- [ ] 5.3 `make e2e`
- [ ] 5.4 Ingest the same repository twice (`make ingest-git REPO=<repo-url>` twice). Check that the second run adds no code-chunk rows: `SELECT count(*) FROM opencg.entity WHERE metadata ? 'symbol_id'` is unchanged

## 6. Archive

- [ ] 6.1 `openspec archive upgrade-graphifyy` and delete the item from `ROADMAP.md` in the same pull request
