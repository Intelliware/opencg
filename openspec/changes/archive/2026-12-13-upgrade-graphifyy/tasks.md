## 0. Roadmap and approval

- [x] 0.1 Set the `upgrade-graphifyy` item in `ROADMAP.md` to `proposed`, with Owner `emphilip`, and reword its Scope as the proposal's Impact says (design D4)
- [x] 0.2 `openspec validate upgrade-graphifyy --strict` and `make check-roadmap` pass
- [x] 0.3 Blind proposal review; address every finding (three rounds, logged in the pull request)
- [x] 0.4 Record approval and set the item to `in-progress` (approved under the owner's instruction of 2026-12-08 to execute the whole roadmap; the merge is the owner's final approval)

## 1. Negative control and the adapter

- [x] 1.1 Add the advisory fixture and test (design D11):
  - `services/ingestion/tests/advisory_fixture.py`, with no pytest import, builds a canary file outside a fixture repository and the `.F90` files with absolute and traversal includes, runs them through `walk_repo`, `_extract_code` and `write_code_graph` against a recording fake connection, and reports where the canary appears and which of the expected subroutines (`s()`, `t()`) were stored. It also holds the stand-in `cpp` (which logs every file it opens) and the logging wrapper for the real `cpp` (which records its arguments, its stdin and the contents of every regular file its arguments name). Run as a script, it uses the wrapper around the real `cpp`, prints the result and exits non-zero on a leak, on a wrapper record that shows `cpp` could open a file (a regular-file argument other than `/dev/null`, or an `#include` directive in what it was given), or on a missing subroutine;
  - `services/ingestion/tests/test_graphifyy_advisory.py` calls it under `tmp_path` with the stand-in `cpp` first on `PATH`, plus a real-GNU-`cpp` variant, behind a logging wrapper, that is skipped otherwise. It asserts:
    - the canary is absent from nodes, edges, chunk text, chunk metadata and SQL arguments;
    - the stand-in's open log doesn't contain the canary path; with the real `cpp`, the wrapper's record shows no regular-file argument except `/dev/null` and no `#include` directive in the input or argument files;
    - subroutines `s()` and `t()`, defined in the fixture files' own bodies, are stored
- [x] 1.2 Run the test against graphifyy 0.8.38, before the upgrade, and confirm it fails because the canary reaches a concept label. Record the output in the pull request. Don't commit the failing state (done: the stand-in opened the canary, and its token reached the graph, chunk metadata and four SQL arguments, including as a concept name)
- [x] 1.3 Move `services/ingestion/pyproject.toml` to `graphifyy>=0.9.70,<0.10` and run `uv lock --upgrade-package graphifyy`. Check that the lock diff only touches graphifyy (design D1)
- [x] 1.4 Add `opencg_ingestion/graphifyy_adapter.py` (design D2, D3, D5, D8, D10):
  - `extract_code_graph(path, *, repo_root=None)`, with a fresh `cache_root`, `root=path.parent`, `parallel=False`, stdout captured to a debug log, and the copy's root stripped (empty slugs dropped, longest prefix first; an exact match drops the node and its edges);
  - `has_extractor(path)`;
  - `extractor_version()`;
  - the warning filter, inside `warnings.catch_warnings()` around the call
- [x] 1.5 Unit tests for the adapter:
  - two extractions of the same body from two temporary directories in one process give identical node ids and edges;
  - extraction succeeds with a read-only working directory and leaves no `graphify-out` there. Neither the first call's cache directory nor the second's exists after a second extraction;
  - pinned expected IDs for the `evals/checks.py` sample (the established IDs);
  - a TypeScript file importing `./server.js` yields the repository-relative target and no materialisation directory name;
  - an endpoint equal to the copy's root slug is dropped with its edges;
  - `extractor_version()` equals `graphifyy/` plus the installed version from package metadata, and gives `graphifyy/unknown` when the metadata is missing;
  - nothing is printed to stdout, and consecutive extractions raise no `RuntimeWarning`

## 2. Wire it in

- [x] 2.1 `chunking.py` (design D6, D9):
  - `chunk_code_by_symbols(..., graph=None)` uses the passed graph or calls `extract_code_graph`;
  - it drops nodes without a line number before the zero-symbol check, and falls back to the paragraph chunker when no located symbol remains or no chunk results (design D7);
  - `is_code_path` uses `has_extractor` and compares the text exclusions on the lower-cased suffix, with `.css`, `.scss` and `.sass` added;
  - `extractor_version()` replaces the local helper;
  - update `test_chunking.py::test_code_fallback_chunks_get_no_heading_path`, which monkeypatches `chunking.gex.extract`, to pass `graph={"nodes": []}`
- [x] 2.2 `pipeline_runner._extract_code`: one `extract_code_graph(use_path, repo_root=<materialisation root>)` call, passed to the chunker; the span's `extractor_version` from the adapter. Pass `repo_root=None` for a real on-disk file. `_materialised_code_path` keeps yielding a single `Path`, so its tests are unchanged
- [x] 2.3 `graph_writer.py` (design D7):
  - skip stub nodes, those with neither `source_file` nor `source_location`;
  - check that an edge's source is stored before creating its target's concept, and skip an empty normalised target;
  - name an on-the-fly stub concept by the stub's label;
  - use `extractor_version()`.
  Give the existing writer tests' fixture nodes a `source_file` and `source_location`, as real output has
- [x] 2.4 Tests:
  - `_extract_code` calls graphifyy's extractor once per file, and every chunk `symbol_id` is a node id in its graph;
  - the passed-graph path makes no extractor call;
  - a graph holding only the module node and a stub falls back to the paragraph chunker and returns chunks;
  - `.css` and `.CSS` route to the paragraph chunker, and `.F90` still routes to the symbol chunker;
  - an unreferenced stub isn't stored, and a stub behind `imports_from` becomes a concept named by its label;
  - a file node with `source_file` and `source_location: None` is stored with its `contains` edge;
  - an edge from a node that isn't stored creates no concept and no edge;
  - concept, edge and evidence rows and chunk metadata carry `graphifyy/<installed version>`;
  - the smoke fixture `context_tools.py`, run through `_extract_code` and `write_code_graph`, gives at least two concepts, one mapped edge and one symbol chunk (the offline form of the smoke code-graph check)
- [x] 2.5 `make test-ingestion` and `make test-pipeline` pass, including `test_extract_code_symbol_ids_are_stable`; the advisory test passes with the stand-in `cpp` (the GNU-`cpp` variant is skipped on macOS and runs on CI's Ubuntu runner)

- [x] 2.6 Design D12, added after code review round 1: the adapter replaces graphifyy's Fortran `_cpp_preprocess` with its no-`cpp` path and refuses to load if the hook is gone. The advisory checks require zero `cpp` calls from extraction, plus a potency check that the same `cpp` run directly inlines the canary from both fixture files. A test covers the fail-closed import. Verified in the ingestion image with GNU `cpp`, including the review's bypass forms (kept out of the repository)

## 3. Docs

- [x] 3.1 CHANGELOG `[Unreleased]`:
  - Security: alert 109 fixed, and the ingestion image must be rebuilt;
  - Fixed: `extractor_version` and the temporary-path shell-script IDs;
  - Changed: more languages discovered, stub concepts, the one-time chunk effects on re-ingest
- [x] 3.2 `SECURITY.md`: remove the graphifyy row from the advisory table
- [x] 3.3 `docs/OPERATIONS.md`: list stylesheets with the paragraph-chunked types, say how to rebuild the ingestion image after a dependency upgrade, and update the "Moderate and low dependency advisories" line to match what remains in `SECURITY.md`. README and `connectors/git.py`: drop the fixed language count
- [x] 3.4 `make check-docs` passes

## 4. Offline checks

- [x] 4.1 `make lint typecheck`
- [x] 4.2 `make test-ingestion test-pipeline test-shared test-scripts`
- [x] 4.3 `make check-agent-guides check-docs check-dashboards check-roadmap check-bench-workflows`
- [x] 4.4 `openspec validate upgrade-graphifyy --strict`
- [x] 4.5 Build the ingestion image alone, under a tag Compose doesn't use (`docker build -f services/ingestion/Dockerfile -t opencg-ugg-check:local .`). In a throwaway container with no network, as the image's runtime user with `/app` as the working directory, run `uv run --package opencg-ingestion python services/ingestion/tests/advisory_fixture.py` with the image's real GNU `cpp` behind the logging wrapper. Expect no leak, a wrapper record that shows `cpp` could open no file, and both subroutines. Remove the image afterwards (done: GNU cpp 14.2.0, exit 0, no `graphify-out` in `/app`; the same script in an image built from the base branch, on 0.8.38, exits 1 with the canary stored)

## 5. Live stack (owner)

- [x] 5.1 Rebuild and restart ingestion with graphifyy 0.9.129: `docker compose -f infra/compose/docker-compose.yml --env-file .env --profile dev build ingestion`, then `make up-d` (`make up-d` alone reuses the old image) (Done: the combined `development` stack builds ingestion with graphifyy 0.9.)
- [ ] 5.2 `make smoke`: the "code graph populated" check passes. Its `LIKE 'graphifyy/%'` also matches the old `graphifyy/0.0.0`, so also run `SELECT DISTINCT extractor_version FROM opencg.relationship_edge WHERE updated_at > now() - interval '1 hour' AND extractor_version LIKE 'graphifyy/%'` (`docker compose -f infra/compose/docker-compose.yml --env-file .env exec -T postgres psql -U opencg -d opencg -Atc "<query>"`) and expect only `graphifyy/0.9.129`
- [x] 5.3 `make e2e` (Done: covered by the combined `development` stack, which includes this change. `make smoke` and `make e2e` passed in `oidc` and `none` modes (`add-mcp-connect-page` task 4.3, 2026-12-13), and smoke, e2e and smoke again passed after `make down-v` (`fix-legal-fixture-prune` task 3.3, 2026-12-12).)
- [ ] 5.4 Ingest the same repository twice (`make ingest-git REPO=<repo-url>` twice). Check that the second run adds no code-chunk rows: `SELECT count(*) FROM opencg.entity WHERE metadata ? 'symbol_id'` is unchanged

## 6. Archive

- [x] 6.1 `openspec archive upgrade-graphifyy` and delete the item from `ROADMAP.md` in the same pull request (Done: archived on 2026-12-13.)

## Disposition at archive (2026-12-13)

| Task | Disposition |
|---|---|
| 5.1 Rebuild ingestion | Done |
| 5.2 Smoke's code-graph check | Smoke covered (and #44's `stack` job was green); the `extractor_version` query is Carried to roadmap `run-live-stack-checks` |
| 5.3 e2e | Covered by the combined `development` stack runs (smoke and e2e, both auth modes) |
| 5.4 Ingest the same repository twice | Carried to roadmap `run-live-stack-checks` |
| 6.1 Archive | Done |
