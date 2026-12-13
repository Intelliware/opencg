# Tombstone deleted git files

Status: approved for implementation under the owner's instruction (2026-12-08) to execute the whole roadmap; the owner's final approval is the merge of this PR.

## Why

Roadmap item `tombstone-deleted-git-files` (Next band; from `add-foundation` task 10.2 and the PR #7 review). Re-ingesting a git repository adds and updates documents but never tombstones those whose files were deleted or renamed. Their catalogue rows stay live, so `/retrieve`, MCP and `/search/vector` keep serving content that no longer exists in the source. A renamed file is worse: the old and the new path both stay live with the same text, so retrieval returns the file twice.

The same gap applies inside a file that still exists. A changed file that now produces fewer chunks, or a code file that lost a function, leaves the old chunk rows live with text the file no longer contains. This change covers that case too, because the mechanism and the harm are the same; the roadmap item's Scope is widened to say so in this pull request (see Impact).

The item is in Next, not Now. It is not a benchmark row: the benchmark ingests fixed corpus releases once, so stale content never arises there. It is size S and depends on nothing.

## What Changes

- **A removal sweep after every complete git run.** When a run has written every file in the clone, it tombstones each live entity under that repository's `git://<repo-name>/` source URI prefix that the run did not write: a file no longer in the tree, every chunk under it, and any chunk a still-present file no longer produces. A file the run skips as larger than 1 MB or not UTF-8 counts as not written, because its content changed and its stored text is no longer what the source holds. A file the walk finds but can't read keeps its rows, because the error may be transient.
- **A failed or partial run never tombstones anything.**
  - A run that raises before the loop finishes, or that stops early at `--max-documents` or `--max-chunks`, skips the sweep.
  - A failure to list the repository's files now fails the run. Today the walker logs it and yields no files, so the run "succeeds" with zero documents; with a sweep, that would tombstone the whole repository.
  - A row written after the run started, read from the database clock before the clone, is never tombstoned. That covers a concurrent run of the same repository, including one that writes while this run is still cloning.
- **Through the existing audited tombstone path.** Each entity is tombstoned with `CatalogStore.tombstone`, which writes its `opencg.access_audit_log` row in the same transaction: `service = "ingestion"`, `action = "entity.tombstone"`, `resource = <entity_id>`, `decision = "allow"`, `reason = "source_removed"`, `correlation_id = <run_id>`, and the run's requester as principal. The audit log stays append-only; nothing is updated or deleted there. The sweep is authorised by the run's `ingestion.run` permission, which already lets the same principal overwrite those rows.
- **Vector points of swept chunks are deleted, best-effort.** After the Postgres tombstones commit, the run deletes the Qdrant points of every tombstoned chunk under the prefix, which also retries points an earlier failed cleanup left behind. A failure is logged and the run still succeeds, because every vector hit is checked against the catalogue anyway. Without this, each rename would leave another identical dead vector in front of the live one, crowding the dense leg's overfetch window. A later re-ingest of the same file re-creates the points, as it re-embeds every chunk.
- **The count is reported.**
  - The CLI summary adds `tombstoned=<n>`, or `tombstoned=skipped` for a truncated run.
  - `GET /runs/recent` entries gain `tombstoned` (and the TypeScript `IngestionRun` mirror).
  - The `ingestion.run` span gets a `tombstoned` attribute, or `tombstone_skipped` when the sweep was skipped.
  - A new counter, `opencg_ingestion_tombstoned_total{connector}`, lives in the shared metrics module.
- **Docs:** `docs/OPERATIONS.md` (what re-ingest does with removed files, how to find the audit rows, how to restore), `docs/ARCHITECTURE.md` (the Qdrant note), `docs/API.md` (the new run field), and a CHANGELOG entry.

Out of scope:

- Knowledge-graph concepts and edges extracted from a removed file. They keep their state; reviewers handle them through the graph review routes, and `add-graph-entitlement` decides how graph reads treat their source entities.
- The admin UI's ingestion table. It shows no new column until the admin UI redesign lands (see design Open questions).
- Repository identity beyond the existing `git://<repo-name>/` prefix, which belongs to `add-connector-framework`.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `ingestion`: five new requirements (the removal sweep, its safety rules, its audit rows, its vector cleanup and its reporting), the `Git connector` requirement fails the run when the whole file listing fails, and the `Ingestion HTTP surface` requirement gains the `tombstoned` run field and the sweep's audit attribution.
- `observability`: the `Ingestion and MCP metric families` requirement lists `opencg_ingestion_tombstoned_total{connector}`.

## Impact

- **Code:**
  - `services/ingestion/src/opencg_ingestion/pipeline_runner.py`: the sweep, the summary field and the run actor;
  - `connectors/git.py`: a shared `repo_prefix()` helper, and discovery failure raises;
  - `server.py`, `cli.py` and `runs.py`: pass the actor and report the count;
  - `services/pipeline/src/opencg_pipeline/storage/catalog.py`: a database-clock read, a stale-row query and an optional guard on `tombstone`;
  - `storage/vector.py`: `delete`;
  - `packages/shared-py` (`metrics.py`, `types.py`) and `packages/shared/src/index.ts`.
- **Schema:** no migration. The sweep uses existing columns and the existing `access_audit_log` table.
- **Behaviour change:** after this ships, the first complete re-ingest of each repository tombstones every file deleted since it was last ingested, and every stale chunk. `make demo-seed` and smoke are unaffected: smoke ingests a fresh, run-named copy of its fixture (its stub-mode limits of 10 documents and 20 chunks are not reached, so the sweep runs but finds nothing), and the demo re-ingests whole packs.
- **Roadmap:** the item's Capabilities add `observability` (the new counter), its Status becomes `proposed` with `Owner`, and its Scope adds every chunk a still-present file no longer produces, every file the run no longer yields (too large, not UTF-8, newly ignored), and deleting tombstoned chunks' vector points, for the reasons in Why and What Changes.
- **Merge order:** builds on `roadmap-next-band` (PR #24). It touches the same ingestion files as `add-domain-ontology` (PR #27), so whichever merges second needs a small rebase in `pipeline_runner.py`, `server.py`, `runs.py` and `types.py`.
