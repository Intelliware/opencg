# Tasks: tombstone deleted git files

## 1. Proposal

- [x] 1.1 Proposal, design, `ingestion` spec delta and tasks; `openspec validate tombstone-deleted-git-files --strict` and `make check-roadmap` pass
- [x] 1.2 `ROADMAP.md`: Status `proposed`, `Owner`, and the Scope widened to stale chunks of surviving files, to files the run no longer yields, and to the vector point cleanup (proposal Impact)
- [x] 1.3 Blind proposal review; every finding fixed or rejected with evidence (three rounds, 2026-12-10)
- [x] 1.4 Approval recorded (Status `in-progress`)

## 2. Catalogue and vector storage (`services/pipeline`)

- [x] 2.1 `CatalogStore.now()`: the database clock (`SELECT now()`)
- [x] 2.2 `CatalogStore.stale_entities(tenant, source, uri_prefix, written_before)`: the D1 candidate query with `starts_with`, returning `(entity_id, parent_entity_id)` with chunks first
- [x] 2.3 `CatalogStore.tombstone(..., written_before=None)`: with the argument, the `UPDATE` adds `AND tombstoned_at IS NULL AND updated_at < $3`; without it, the SQL is unchanged
- [x] 2.4 `CatalogStore.tombstoned_chunk_ids(tenant, source, uri_prefix)` for the D5 cleanup; `VectorIndex.delete(source, entity_ids)`: deletes points by ID in batches of 500; an empty list makes no call
- [x] 2.5 Tests (fake `_Pool`/`_Conn`, as in `tests/test_catalog.py`): the candidate SQL and the `tombstoned_chunk_ids` SQL with their arguments, both using `starts_with` with a prefix holding `_` and `%`; the guarded and unguarded tombstone SQL; `on_conn` runs only when a row is updated; `delete` batches and skips an empty list

## 3. Metrics and wire types (`packages/`)

- [x] 3.1 `opencg_ingestion_tombstoned_total{connector}` counter in `opencg_shared.metrics`, and `record_ingestion_run(tombstoned=...)`; the module docstring lists it
- [x] 3.2 `IngestionRun.tombstoned: int | None` (Python) and `tombstoned?: number | null` (TypeScript)
- [x] 3.3 Test: the counter increments by the given amount

## 4. The sweep (`services/ingestion`)

- [x] 4.1 `connectors/git.py`: `repo_prefix(repo_url)`, used by `walk_repo` for every `source_uri`; `walk_repo` and `ingest_repo` collect the entity IDs of discovered files they could not read; a whole-repository discovery failure raises instead of returning (the modified `Git connector` requirement)
- [x] 4.2 `pipeline_runner.py`: `RunActor` (principal, roles, auth method) with the CLI default; `run()` reads `started_at` from the database clock before `ingest_repo` clones; `ingest_documents(..., sweep=None)` (prefix, `started_at`, actor, unreadable IDs) records `seen`, and after an untruncated loop runs the sweep (D1, D3, D4), then the best-effort vector delete (D5); `IngestionSummary.tombstoned`; the span attribute; `run()` passes the prefix and actor and records the metric
- [x] 4.3 `server.py`: the actor from the authenticated request; `runs.update(..., tombstoned=...)`; `runs.py` accepts it
- [x] 4.4 `cli.py`: ` tombstoned=<n>` or ` tombstoned=skipped` in the summary line
- [x] 4.5 Tests, with recording fakes for the catalogue and vector index:
  - delete: the removed file's parent and chunks are tombstoned, chunks first, one audit row each with the D4 values;
  - rename: the old path is swept, the new path is written, the chunk points are deleted;
  - unchanged re-run: nothing tombstoned, no audit row, `tombstoned == 0`;
  - stale chunk of a surviving file is swept; an oversize file, a file that stops being UTF-8 and a code file newly covered by `.graphifyignore` are swept; an unreadable file and its chunks are kept;
  - the candidate query is scoped by prefix: `git://alpha/` never selects `git://alpha_beta/` rows (and the SQL uses `starts_with`, not `LIKE`);
  - a row updated after `run()`'s clock read (during the clone) and missing from this run's documents stays live;
  - truncated run: no candidate query, `tombstoned is None`;
  - an exception in the loop: no candidate query;
  - a guarded tombstone that updates nothing: not counted, no audit row, no point delete;
  - the vector cleanup deletes the points of every chunk under the prefix that is tombstoned now, including one left from an earlier failed cleanup, and not a chunk that is live again;
  - a Qdrant delete failure: the run succeeds;
  - an audit insert failure: the run fails;
  - `ingest_documents` without `sweep` never sweeps;
  - the `ingestion.run` span gets `tombstoned` when the sweep ran and `tombstone_skipped` when it was skipped;
  - a failing cleanup query before the vector delete does not fail the run;
  - `walk_repo` raises on a discovery failure; `repo_prefix` matches `walk_repo`'s URIs;
  - HTTP: the run record carries `tombstoned` and the request's actor; CLI: the summary line

## 5. Documentation

- [x] 5.1 `docs/OPERATIONS.md`: what a complete re-ingest does with removed files and stale chunks, when it skips the sweep, the distinct-repository-name rule, how to find the audit rows (`service = 'ingestion' AND reason = 'source_removed'`), how to restore a file, and the new counter in the Metric catalogue table
- [x] 5.2 `docs/ARCHITECTURE.md`: both Qdrant notes, in the Qdrant section and in Business rules (swept chunks' points are deleted; admin tombstones keep theirs); the README Quickstart's example summary line gains `tombstoned=0`
- [x] 5.3 `docs/API.md`: `/runs/recent` carries `tombstoned`
- [x] 5.4 `CHANGELOG.md`: an Unreleased entry, including the first-run-after-upgrade behaviour
- [x] 5.5 `make check-docs`

## 6. Verify

- [x] 6.1 Offline: `make lint typecheck`, `make test-pipeline test-ingestion test-shared test-mcp test-ui`, `make check-agent-guides check-docs check-dashboards check-roadmap`, `openspec validate tombstone-deleted-git-files --strict` (Done 2026-12-10, all green, plus `make test-scripts` and `make test-bench`. `make secrets-scan` not run: it scans no commits from a git worktree; the pre-push secret grep found nothing.)
- [ ] 6.2 Live stack (owner), with a scratch repository inside the ingestion container:
  1. Create it: `docker compose -f infra/compose/docker-compose.yml exec -T ingestion sh -c 'set -e; d=/tmp/opencg-tombstone-check; rm -rf $d; mkdir -p $d; cd $d; git init -q; git config user.name t; git config user.email t@localhost; printf "# Keep\n\nkeep me\n" > keep.md; printf "# Gone\n\ndelete me\n" > gone.md; printf "# Move\n\nmove me\n" > move.md; git add .; git commit -qm one'`
  2. Ingest it twice with `make ingest-git REPO=/tmp/opencg-tombstone-check`; the second summary ends `tombstoned=0`
  3. Note the time with `tests/smoke/fixture.sh sql "SELECT now()"`. `git rm gone.md`, `git mv move.md moved.md` and commit in the same container, then ingest again; the summary reports `tombstoned=<n>` with `n` = the parents and chunks of `gone.md` and `move.md`
  4. `tests/smoke/fixture.sh sql "SELECT count(*) FROM opencg.entity WHERE source_uri LIKE 'git://opencg-tombstone-check/%' AND tombstoned_at IS NOT NULL"` prints that `n`, and the same query on `access_audit_log` (`service = 'ingestion' AND reason = 'source_removed' AND created_at >= '<the time from step 3>'`) prints `n` rows, all with one `correlation_id`
  5. Qdrant holds no point for the swept chunks: `curl -sS -X POST http://localhost:${OPENCG__QDRANT__HOST_PORT:-6333}/collections/default__git/points -H 'content-type: application/json' -d '{"ids":[<swept chunk ids>]}'` returns an empty `result` (a read-only call; take the IDs from step 4's tombstoned rows with `parent_entity_id IS NOT NULL`). `POST /search/vector` for "move me" (in `oidc` mode, send an admin bearer token piped from `demo/scripts/client-token.sh opencg-smoke`, never printed to the terminal) returns `moved.md` and not `move.md`
  6. Remove the scratch repository directory. `keep.md` and `moved.md` and their chunks stay live in the catalogue. To clean up, commit an empty tree (`git rm -q keep.md moved.md && git commit -qm empty`) and ingest once more: the sweep tombstones both files and their chunks, which also exercises the empty-tree case. `DELETE /entities/{id}` alone would not do, because it does not cascade to chunks
- [x] 6.3 Live stack (owner): `make smoke` and `make e2e` pass (regression; smoke's run-named fixture copies leave nothing to sweep) (Done: covered by the combined `development` stack, which includes this change. `make smoke` and `make e2e` passed in `oidc` and `none` modes (`add-mcp-connect-page` task 4.3, 2026-12-13), and smoke, e2e and smoke again passed after `make down-v` (`fix-legal-fixture-prune` task 3.3, 2026-12-12).)

## 7. Finish

- [ ] 7.1 Push and open the pull request; CI `static`, `stack`, `observability` and `dependency-review` pass
- [x] 7.2 When it ships: `openspec archive tombstone-deleted-git-files` and delete the item from `ROADMAP.md` in the same pull request (Done: archived on 2026-12-13.)

## Disposition at archive (2026-12-13)

| Task | Disposition |
|---|---|
| 6.2 Scratch-repository delete and rename check | Carried to roadmap `run-live-stack-checks` |
| 6.3 Smoke and e2e | Covered by the combined `development` stack runs (smoke and e2e, both auth modes) |
| 7.1 Pull request with green checks | Merged as #40 with `static` and `dependency-review` green. Carried to roadmap `run-live-stack-checks`: `stack` and `observability` are skipped on pull requests into `development` |
| 7.2 Archive | Done |
