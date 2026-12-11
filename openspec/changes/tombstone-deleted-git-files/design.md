# Design: tombstone deleted git files

## Context

How the git connector stores a repository today (verified against the code at this change's base):

- `walk_repo` (`connectors/git.py`) names the repository by the last segment of its URL, `repo_name = repo_url.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git")`, and gives each file `source_uri = git://<repo_name>/<relative path>` and `entity_id = uuid5(tenant:source_uri)`. The URL itself is not stored on the row.
- `ingest_documents` (`pipeline_runner.py`) upserts one parent row per file (`parent_entity_id IS NULL`), then one row per chunk with `parent_entity_id = <file's entity_id>` and `source_uri = <file uri>#chunk=<n>` or `#symbol=<id>`. Chunk IDs (`_chunk_id`) are `uuid5(_CHUNK_NS, "<parent_id>:<index>")` for text chunks and `uuid5(_SYMBOL_NS, "<parent_id>:<symbol_id>")` for symbol chunks, with `:<index>` appended only when a symbol was split. Every upsert sets `updated_at = now()` and clears `tombstoned_at` (`CatalogStore.insert_entity`), so re-ingesting a tombstoned file restores it.
- Only chunks have Qdrant points, in the `<prefix>git` collection, with point ID = chunk `entity_id` and a payload holding `parent_entity_id` and the parent's `source_uri`.
- `CatalogStore.tombstone(tenant, entity_id, on_conn)` sets `tombstoned_at = COALESCE(tombstoned_at, now())` on one row and runs `on_conn(conn)` in the same transaction. The pipeline's `DELETE /entities/{id}` passes `security.insert_pending_access_row`, which writes the `entity.tombstone` allow row to `opencg.access_audit_log`. It does not cascade to chunks and does not touch Qdrant; every vector hit passes through `live_entity_ids` instead (`drop_tombstoned`, overfetch of `2 × top_k`).
- `walk_repo` catches a failure of `_discover_files` (graphifyy's `collect_files` or the text-extension walk), logs it and returns, so the run yields no documents and still "succeeds".
- Bounded runs (`--max-documents`, `--max-chunks`) set `documents_truncated` or `chunks_truncated` when they stop early.

## Goals / Non-Goals

**Goals:** after a complete, successful run, nothing from that repository that the run did not write stays live; every tombstone has its own append-only audit row; a failed, partial or concurrent run never tombstones content that still exists; the count is visible in the CLI, `/runs/recent`, the run span and a metric.

**Non-goals:** changing repository identity; graph cleanup for removed files; admin UI changes; a schema migration; incremental change detection (`list_changes` belongs to `add-connector-framework`).

## Decisions

### D1. Mark and sweep, after the loop

`run()` reads the database clock once, before it clones the repository (`started_at = SELECT now()`), and passes it down. Reading it any later would let a row that a concurrent run commits during the clone or walk look older than this run, and be tombstoned. The run also records the IDs it writes (`seen`: every parent and chunk passed to `insert_entity`). After the loop finishes without truncation, it selects the candidates:

```sql
SELECT entity_id::text, parent_entity_id::text
FROM opencg.entity
WHERE tenant = $1 AND source = $2
  AND starts_with(source_uri, $3)
  AND tombstoned_at IS NULL
  AND updated_at < $4
ORDER BY (parent_entity_id IS NULL), entity_id  -- chunks first
```

It then drops any ID in `seen`, and any row belonging to a file the walk discovered but could not read (D6). A row written by this run always has `updated_at >= started_at`, so the timestamp alone excludes it; `seen` is a second guard that holds even if the database clock steps backwards during a run.

`starts_with` rather than `LIKE`, because repository names can hold `_` and `%`, which `LIKE` reads as wildcards. The query uses `entity_source_uri_uq` for `(tenant, source)`, then scans the tenant's git rows and filters them by prefix, which is fine at the sizes the connector handles (the whole bank-scale demo corpus is about 1,500 documents, loaded folder by folder).

*Alternatives:* compare paths, tombstoning only parents whose path is absent from the clone. Rejected: it misses stale chunks inside surviving files, and it needs its own chunk lookup anyway. Compare against `content_hash` or a stored revision. Rejected: both change on every edit and say nothing about absence.

### D2. The repository is its `git://<repo-name>/` prefix

`repo_prefix(repo_url)` in `connectors/git.py` returns `git://<repo_name>/`, and `walk_repo` uses the same helper to build each `source_uri`, so the two can never drift. The prefix comes from the URL, not from a document, so a run whose tree is now empty still knows its repository.

This is the catalogue's existing notion of a repository: two URLs with the same last segment (`https://host/a/docs` and `https://host/b/docs`) already share source URIs and overwrite each other's rows. With the sweep, ingesting one would also tombstone the other's files that it lacks. We accept that, documented under Risks, rather than store the URL: CLI URLs may carry credentials (`https://<token>@host/...`; only the HTTP route refuses an embedded password), and a real source identity belongs to `add-connector-framework`.

*Alternative:* add `metadata.repo_url` and match on it. Rejected for the credential reason and because legacy rows have no value, so the first run after upgrade could not clean up anything deleted earlier.

### D3. One audited tombstone per entity, guarded

Each candidate goes through the existing `CatalogStore.tombstone`, with an `on_conn` that inserts its access audit row through `security.insert_access_row` in the same transaction, the same way `DELETE /entities/{id}` does. A failed audit insert rolls the tombstone back.

`tombstone` gains an optional `written_before` argument. When it is set, the `UPDATE` adds `AND tombstoned_at IS NULL AND updated_at < $3`, so:

- a row a concurrent run rewrote after the candidate query is skipped, not tombstoned;
- a row someone else tombstoned in the meantime is not counted and gets no second audit row.

Without the argument, the SQL is exactly today's, so the admin route is unchanged.

Chunks go first, then parents. If the sweep stops part-way, content has already left the keyword leg (which reads only chunks by default), and the next complete run tombstones whatever is left, because the candidate query finds it again.

*Alternative:* one bulk `UPDATE ... WHERE entity_id = ANY(...)` and one audit row per run. Rejected: the access audit log records one resource per row, and the brief is to use the existing per-entity path. A bulk update with one audit row per entity in one transaction would be faster but is a second tombstone path to maintain; the per-entity cost (one short transaction) is small next to embedding.

### D4. The audit row

| Column | Value |
|---|---|
| `correlation_id` | the run ID (`ingest-<uuid>` from the CLI, the `/runs/recent` `run_id` from HTTP) |
| `service` | `ingestion` |
| `principal`, `roles`, `auth_method` | the run's requester: the authenticated identity and method of `POST /run/git`; for the CLI, `opencg-ingest`, `[]` and `cli` |
| `tenant` | the configured tenant |
| `action` | `entity.tombstone` |
| `resource` | the entity ID |
| `decision`, `reason` | `allow`, `source_removed` |
| `policy_package`, `policy_revision` | `NULL` |

No OPA call is made per tombstone. The authority is the run's own `ingestion.run` decision (the HTTP route's allow row is already written by the guard). That permission already lets the same principal replace every row under the prefix with different text, so the sweep grants nothing new; in the default policy both actions are `admin`-only. The policy columns are left `NULL`, rather than copying the run's decision, so no row claims a decision OPA did not make.

*Alternative:* ask OPA for `entity.tombstone` before sweeping. Rejected: the CLI has no identity to ask about, and a "deny" would leave the catalogue knowingly stale.

### D5. Delete the swept chunks' vector points, best-effort

After all Postgres tombstones commit, the run asks the catalogue for every chunk under the repository prefix that is tombstoned now (`tenant = $1 AND source = $2 AND starts_with(source_uri, $3) AND parent_entity_id IS NOT NULL AND tombstoned_at IS NOT NULL`) and deletes those points from the `git` collection with `VectorIndex.delete`, in batches of 500. Parents have no points. After a complete run, a tombstoned chunk under the prefix is one this run did not write (an upsert clears `tombstoned_at`), so its point serves nothing. Reading the current state, not the sweep's own list, means a chunk a concurrent run restored keeps its point, and points left by an earlier failed cleanup are retried; deleting an ID that has no point is a no-op in Qdrant. The step is best-effort: an error in the query or the delete is logged as a warning and the run still succeeds, because retrieval drops tombstoned hits anyway and the only cost is overfetch slots.

This differs from the admin tombstone, which keeps the point. That is fine because the sweep only removes content that no longer exists, and re-ingesting the file (the only way to restore it) re-embeds and re-upserts every chunk.

*Alternative:* leave the points, as the admin path does. Rejected: each rename adds a dead vector identical to the live one, and the overfetch of `2 × top_k` starves after two or three renames of the same file.

### D6. When the sweep runs, and what fails the run

| Situation | Sweep | Run |
|---|---|---|
| The walk finished and no limit stopped the loop | runs | succeeds, unless the sweep's Postgres or audit write fails |
| A limit stopped the run early | skipped, `tombstoned=skipped` | succeeds |
| Any exception before the loop ends (clone, a catalogue write) | not reached | fails |
| File discovery fails | not reached | fails (changed: `walk_repo` raises instead of yielding nothing) |
| A file is skipped as larger than 1 MB or not UTF-8 | runs; that file counts as not written, because its content changed | succeeds |
| A discovered file can't be read (`OSError`) | runs; that file's existing rows are kept, because the error may be transient | succeeds |
| Embedding fails for a chunk | runs; the chunk row was written, so it stays live | succeeds (unchanged) |
| Qdrant delete fails | Postgres tombstones kept | succeeds, warning logged |
| A tombstone or its audit insert fails | stops; earlier tombstones kept | fails, with the error |

A limit that was set but not reached is a complete run, so the sweep runs. For an unreadable file, `walk_repo` adds the file's entity ID (the same `uuid5` it would have yielded) to an `unreadable` set that `run()` passes to the sweep; candidates whose `entity_id` or `parent_entity_id` is in it are dropped. The sweep's own failure fails the run because a tombstone whose audit row cannot be written must not pass silently.

Raising on discovery failure narrows the existing "per-file failures continue" rule only for the whole-repository listing, which is not a per-file failure; the spec delta modifies the `Git connector` requirement to say so.

### D7. Reporting

- `IngestionSummary.tombstoned: int | None`: the number of entities (parents and chunks) tombstoned, or `None` when the sweep was skipped. `ingest_documents` without a `sweep` argument (direct callers and existing tests) never sweeps and reports `None`. `sweep` bundles the prefix, `started_at`, the actor and the unreadable IDs.
- CLI: ` tombstoned=<n>` or ` tombstoned=skipped` after the truncation suffix.
- `IngestionRun.tombstoned: int | None`, set on success; the TypeScript mirror gains `tombstoned?: number | null`.
- `ingestion.run` span: an integer `tombstoned` attribute when the sweep ran, or `tombstone_skipped = true` when it was skipped. OpenTelemetry drops `None` values and one key should keep one type, so the two never share a key.
- `opencg_ingestion_tombstoned_total{connector}`: a counter in `opencg_shared.metrics`, incremented through `record_ingestion_run(tombstoned=...)`. A counter, so it works in the ingestion container's multiprocess mode.

No dashboard panel in this change; see Open questions.

## Risks / Trade-offs

- **Name collisions tombstone another repository's files.** Ingesting `https://host/b/docs` after `https://host/a/docs` tombstones every `a/docs` file that `b/docs` lacks. It is reversible (re-ingest `a/docs`) and audited, and the two already overwrite each other's same-path rows today. `docs/OPERATIONS.md` says to give each repository a distinct last path segment. `add-connector-framework` should give sources a real identity.
- **The vector cleanup re-sends old IDs.** Every complete run deletes the points of all tombstoned chunks under the prefix, including ones already gone. Those deletes are no-ops, batched by 500; a repository with tens of thousands of historical tombstoned chunks pays a few extra Qdrant calls per run.
- **A large deletion writes many audit rows.** One per entity: deleting 1,000 files of 10 chunks each writes 11,000 rows in 11,000 short transactions. That is acceptable for a rare event and matches the per-entity admin path.
- **A concurrent run can delete a point another run just restored.** D5 reads the tombstone state just before deleting, which narrows but does not close the window. The cost is a live chunk missing from the dense leg (keyword search still finds it) until the next run.
- **The first run after upgrade can tombstone a lot.** Everything deleted since a repository was last ingested goes at once. The CHANGELOG says so.
- **Graph content from removed files stays.** Concepts and edges extracted from a removed file keep their state until a reviewer acts.

## Migration Plan

No schema change. Deploy the new ingestion image; the next complete run of each repository sweeps it. Rollback is the previous image: sweeps stop, and existing tombstones stay. A wrongly tombstoned file is restored by re-ingesting a tree that contains it.

## Open Questions

Decided by default; the owner may change them at review:

1. **CLI actor:** `principal = "opencg-ingest"`, `roles = []`, `auth_method = "cli"`. The CLI runs through `docker compose exec`, with no authenticated identity.
2. **Admin UI:** no `tombstoned` column on `/ingestion` yet, to avoid colliding with the admin UI redesign (PR #19). The field is in `/runs/recent` for it to use.
3. **Smoke coverage:** none added here. `isolate-smoke-fixtures` (PR #15) is reworking the smoke fixtures, and the live check is a manual task (tasks 6.2). A follow-up can add a smoke step once #15 lands.
4. **Dashboard:** no Grafana panel for the new counter, to avoid colliding with `add-domain-ontology` (PR #27), which edits the ingestion dashboard.
5. **Graph cleanup** for removed files stays out of scope (proposal Out of scope).
