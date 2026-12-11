# Design: upgrade-graphifyy

## Context

Ingestion uses graphifyy in three places:

- `connectors/git.py` calls `graphify.collect_files(repo_path)` on the clone to discover files;
- `pipeline_runner._extract_code` copies each code file's body to `<tmp>/opencg-code-XXXX/<repo-relative path>` (`_materialised_code_path`), then calls `graphify.extract([path])` and `chunk_code_by_symbols(path, body)`, which calls `graphify.extract([path])` again;
- `graph_writer.write_code_graph` stores the first call's `{nodes, edges}`.

`symbol_id` (graphifyy's node ID) keys each code chunk: `uuid5(_SYMBOL_NS, f"{parent_entity_id}:{symbol_id}")`. Concepts are keyed on the normalised label, not the ID. Re-ingest upserts by ID and never deletes a document's earlier chunks.

The probes behind this design ran graphifyy 0.8.38 (the lock), 0.9.70 (the first fixed release) and 0.9.129 (the latest, published 2026-12-09) over every code file in this repository (370 files), each copied into a fresh temporary directory the way `_materialised_code_path` does.

## Goals / Non-Goals

**Goals:**

- Take the advisory's fix and prove, with a test, that a repository can't make ingestion read a host file.
- Keep code-symbol IDs stable across ingests and checkout locations, and identical to today's for every symbol both releases recognise.
- Keep the code graph working in the ingestion image, whose working directory is read-only.
- Record the real graphifyy version on every row.

**Non-Goals:**

- Removing stale chunks when a file's symbols change. That is an existing limitation, shared with any edit to a file. Deleted files are `tombstone-deleted-git-files`.
- Mapping 0.9's new relation names (`indirect_call`, `dynamic_import`, `cites`); the baseline drops unknown relations.
- Removing `cpp` or `build-essential` from the ingestion image (open question 3).
- Cross-file resolution. Ingestion extracts one file at a time, as today.

## Decisions

### D1. Pin `graphifyy>=0.9.70,<0.10`; lock 0.9.129

0.9.70 is the first release with the fix, and GitHub lists no other graphifyy advisory. The upper bound keeps a future 0.10 behind its own review, as `<0.9` did. The lock takes the latest 0.9 release, which the tests in this change run against. Every requirement 0.9.129 adds is already in the lock (`pyyaml`), or applies only to Python below 3.11 (`tomli`).

- *Alternative: lock 0.9.70.* It has the same `extract(paths, cache_root, *, root, ...)` signature and passes the same probes. But 57 releases have come out since, and Dependabot would propose 0.9.129 straight away. Owner's call (open question 1).

### D2. One adapter module owns every extractor call

`opencg_ingestion/graphifyy_adapter.py` exposes:

- `extract_code_graph(path: Path, *, repo_root: Path | None = None) -> dict`;
- `extractor_version() -> str`.

The runner, the chunker and the graph writer use these instead of `graphify.extract` and `graphify.__version__`. `collect_files` stays in the git connector: it has no cache and writes nothing (probed). The graphifyy behaviours in D3 to D6 then live in one file of about 50 lines, which keeps the edits to `graph_writer.py` and `pipeline_runner.py` small (open PRs #25 and #27 change both).

### D3. A fresh cache directory per call

`extract_code_graph` passes `cache_root=<new TemporaryDirectory>` and removes it on return. Each extraction therefore starts with an empty cache:

- **IDs stay stable.** A 0.9 cache hit rebuilds IDs from the absolute path. This holds even with `root` set: a shared cache gave different IDs for the same content in two checkouts.
- **The image keeps working.** Nothing is written to the working directory (`/app` in the image, unwritable at runtime).
- **No state crosses files, repositories or tenants**, matching 0.8, which had no cache.

The cost is one small directory and one cache-file write per code file. That is negligible next to the embedding call each chunk makes.

- *Alternative: `GRAPHIFY_OUT` pointing at a temp directory.* It is process-wide, so the cache would still be shared and IDs unstable.
- *Alternative: `cache_root` inside the materialised tree.* It works, but it couples the adapter to the runner's temp layout and doesn't cover a connector that passes a real on-disk path.

### D4. Anchor IDs at the file's directory: today's IDs, not repository-root IDs

The adapter passes `root=path.parent`. 0.9 then builds IDs from the file name and the symbol path, just as 0.8 did for a single file: `checks`, `checks_greeter`, `checks_greeter_greet` for `evals/checks.py`. Measured over this repository:

- every symbol present in both releases has the same ID;
- 227 of 370 files have identical ID lists, and the other 143 differ only by symbols that 0.9 newly recognises;
- 0.9 output is identical across two separate checkouts, except for one file covered by D5.

- *Alternative: `root=<materialisation root>`, which gives repository-relative IDs (`evals_checks_greeter`).* This is what the roadmap Scope's wording suggests, and it makes same-named files in different folders produce different IDs. But it re-keys every code chunk: the first re-ingest after the upgrade would add a second copy of each code chunk to the catalogue and Qdrant, and leave the old ones serving. Nothing depends on uniqueness across files: chunk IDs already include the parent entity ID, and concepts are keyed on labels. Rejected. The roadmap Scope is reworded in this pull request.

0.8 put the temporary path into shell-script IDs (`var_folders_..._healthcheck_sh__entry`; 17 IDs and 204 edges across 121 files in this repository), so those chunks were new on every ingest. 0.9 with D4 gives `healthcheck_sh__entry`. That is a one-time change, and it fixes them.

### D5. Strip the checkout prefix from IDs and edge endpoints

A few edge targets are built by 0.9 from the absolute path of a file it couldn't find in the copy. One example is `import { x } from "./server.js"` in a TypeScript test, whose sibling we didn't materialise: `var_folders_..._opencg_code_zubc3hov_services_mcp_server_src_server_js`. The writer turns such a target into a concept, which would leak the temporary path and change on every ingest. In this repository it affects 3 edges in 1 file.

The runner passes `repo_root=<materialisation root>`. The adapter computes `graphify.ids.make_id(str(repo_root))` and the same for `repo_root.resolve()`, because macOS puts `/var` behind `/private/var`. It strips that prefix and its trailing `_` from every node `id` and every edge `source` and `target`. The example becomes `services_mcp_server_src_server_js`: repository-relative and stable. Using graphifyy's own slug function means the prefix matches exactly. The materialisation directory's random name makes a false match on a real symbol practically impossible. When a connector passes a real on-disk file (`repo_root=None`), nothing is stripped, because that path is stable.

- *Alternative: materialise the whole repository so imports resolve.* It is a much larger change, it would turn on cross-file resolution, and it would change the graph's shape. Out of Scope.

### D6. Extract once per file

`chunk_code_by_symbols(path, source_text, *, graph=None, ...)` uses `graph` when given, and calls `extract_code_graph(path)` only when it isn't (direct callers and tests). `_extract_code` passes the graph it got. This meets the baseline's "invoke `graphify.extract([path])` exactly once per file", which the code doesn't do today. It also halves extraction time, and it guarantees that chunk `symbol_id`s and graph node IDs come from the same result.

### D7. Sourceless stub nodes are external targets

0.9 adds a node, with empty `source_location` and `source_file`, for each name a file references but doesn't define: type annotations, decorators, base classes. In this repository there are 404 such nodes against 0.8's 30, and no stub is ever an edge source. Of the 1,201 edges into them, 1,100 are `references`, which the writer drops. The rest are `inherits` (81, also dropped), `dynamic_import` (9, dropped), `imports_from` (6) and `imports` (5).

The writer skips nodes without a `source_location` in its node loop. An edge with a mapped relation into a stub then takes the existing external-target path, which creates the concept. The concept is named by the stub's label (`Path`), not its ID (`path`), so names keep their case. The result:

- the graph keeps every concept that has an edge;
- it no longer gains roughly 370 edge-less concepts per repository like this one (`Any`, `fixture`, `parametrize`);
- it also stops storing 0.8's edge-less base-class stubs.

The chunker already ignores nodes without a line number.

- *Alternative: keep storing every node.* It fills `/graph` and the concept lists with generic names that have no edges, which would also mislead later graph-enriched retrieval. Rejected.

### D8. `extractor_version` from package metadata

`extractor_version()` returns `f"graphifyy/{importlib.metadata.version('graphifyy')}"`, cached, or `graphifyy/unknown` if the distribution metadata is missing. It is used for chunk metadata, the writer's concept, edge and evidence rows, and the `pipeline.graph_extract_code` span. Existing rows keep `graphifyy/0.0.0` until their file is re-ingested. No consumer compares graphifyy versions: `re-extract` compares text-extractor versions, and the smoke check matches `graphifyy/%`.

### D9. The connector's text extensions never use the symbol chunker

`is_code_path` already excludes Markdown, YAML, JSON and HTML, which graphifyy also dispatches. 0.9 adds `.css`, which the git connector ingests as text today. The exclusion set gains `.css`, `.scss` and `.sass`, so every stylesheet keeps the paragraph chunker, and its chunk IDs, whatever graphifyy's table holds. Probed over this repository, `globals.css` is the only file whose chunker would otherwise change. The other extensions 0.9 adds are new languages, so their files are new documents.

### D10. Keep graphifyy's progress output out of the logs

0.9 prints `AST cache: 0/1 files served from cache ...` to stdout on every call. With D3 it also emits a `RuntimeWarning` ("stat index switched from cache root ...") on every call after the first. The adapter:

- runs `extract` under `contextlib.redirect_stdout` into a buffer, which it logs at debug level;
- registers one `warnings.filterwarnings("ignore", message="stat index switched", category=RuntimeWarning)` at import.

graphifyy's stderr warnings, such as a missing optional language extra, are left alone. `redirect_stdout` swaps `sys.stdout` for the process. That is safe here because `extract` is synchronous and the ingestion service runs it on the event-loop thread (`BackgroundTasks` with an async task), so no other ingestion code writes to stdout during the call.

### D11. Prove the fix with a harmless fixture repository and a stand-in `cpp`

The test builds everything under pytest's `tmp_path`:

- a canary file holding a random lower-case token, outside the fixture repository;
- a fixture repository with two `.F90` files that splice the canary into a `use` statement, the advisory's proof-of-concept shape: one with `#include "<absolute canary path>"`, one with `#include "../../…/<canary path>"` deep enough to reach `/` from any directory.

It walks the repository with `walk_repo`, then runs each document through `_extract_code` and `write_code_graph`, against the fake asyncpg connection that records every bound argument. It asserts that the canary appears in no node, edge, chunk text, chunk metadata or SQL argument. It also checks the fixture's own validity: the files reached the code path and produced Fortran symbols. The test reads only the canary it created, which is why it is harmless.

Apple's `cpp` exits with an error on `.F90` input, so on macOS 0.8 falls back to raw bytes and wouldn't leak. To make the test catch a regression on every platform, it puts a stand-in `cpp` first on `PATH`: a short Python script, written by the test, that inlines quoted includes the way GNU `cpp` does. It reads from a file argument (0.8's call) or stdin (0.9's call). A second variant runs with the real `cpp` and is skipped unless `cpp --version` reports GNU. That is true on CI's Ubuntu runner and in the ingestion image.

Before the upgrade, both variants fail on 0.8.38: the canary becomes a concept label. That run is the negative control, recorded in tasks.md and the pull request, not committed as a failing test.

## Risks / Trade-offs

- **[0.9 moves fast: 57 releases after 0.9.70, up to 0.9.129]** → The lock pins the release. The stable-ID test, the ID-compatibility test (pinned expected IDs) and the advisory test catch a later 0.9 that changes ID building or include handling. Dependabot bumps run them in `static`.
- **[Chunks left behind on the first re-ingest]** → Most files keep their IDs (D4). Files where 0.9 recognises new symbols get new chunks. Where a merged chunk's first symbol changes, the old chunk stays in the catalogue, as it does today whenever a file is edited. The CHANGELOG says so.
- **[`redirect_stdout` is process-wide]** → D10. A stray write from another thread during the call ends up in the debug log rather than stdout. Nothing in the service writes there.
- **[A repository's `.graphifyrc` can remap extensions]** → New in 0.9. It applies per thread and is reset by every `extract` call from its `root`, which here holds only the copied file. It can change what `collect_files` discovers, as `.graphifyignore` already can. It can't make a file be read from outside the repository.
- **[New languages yield more documents]** → Expected: discovery is graphifyy's job by spec. CHANGELOG note.
- **[Stub concepts disappear on re-ingest?]** → They don't. Concepts are upserted, never deleted, by the writer, so existing stub concepts stay. New repositories simply don't gain them.

## Migration Plan

1. Merge. CI's `stack` job builds the ingestion image with 0.9.129 and runs the smoke code-graph check.
2. Rebuild and restart ingestion (`make up-d`). No SQL to apply and no setting to change.
3. Optionally re-ingest repositories to record `graphifyy/0.9.129` and pick up newly recognised symbols.

Rollback: revert the pull request and rebuild. IDs for symbols both releases recognise are the same either way, so a rollback doesn't re-key chunks.

## Open Questions

Each has a conservative default, applied in this change; the owner can change it at review.

1. **Which 0.9 release to lock?** Default: 0.9.129, the latest, the one the tests run against and the one Dependabot would propose. 0.9.70 also works (D1).
2. **Should `indirect_call` and `dynamic_import` map to `calls` and `imports`?** Default: no. They stay dropped as unknown relations, per the baseline mapping requirement. Mapping them would add edges and belongs in its own change.
3. **Remove `cpp` from the ingestion image as defence in depth?** Default: not here. It needs a multi-stage image build, because `build-essential` is there for wheel builds, and it is outside the item's Scope. Worth a follow-up roadmap item.
4. **Clean up stale code chunks after the upgrade?** Default: no. It is an existing limitation for any file edit, and it would need its own requirement.
