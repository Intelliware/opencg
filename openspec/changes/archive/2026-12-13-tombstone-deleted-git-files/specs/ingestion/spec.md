## ADDED Requirements

### Requirement: Removed-source sweep

After a complete git run, the ingestion service SHALL tombstone every live `git` entity of the tenant under the repository prefix `git://<repo-name>/` that the run did not write. `<repo-name>` MUST come from the function that builds the run's source URIs. A run is complete when its file walk finished and no document or chunk limit stopped it. A file the walk skips as too large or not UTF-8, or no longer discovers, counts as not written, except an unreadable one (`Sweep safety`).

#### Scenario: Deleted file and its chunks are tombstoned

- **WHEN** a repository with `a.md` and `b.md` has been ingested, `b.md` is deleted upstream, and the repository is ingested again without limits
- **THEN** the parent entity for `b.md` and every chunk under it have `tombstoned_at` set
- **AND** `a.md` and its chunks stay live
- **AND** `POST /retrieve` and `POST /search/vector` no longer return `b.md`'s chunks

#### Scenario: Renamed file

- **WHEN** `guide.md` is renamed to `docs/guide.md` upstream and the repository is ingested again
- **THEN** the entities under `git://<repo>/guide.md` are tombstoned
- **AND** live entities exist under `git://<repo>/docs/guide.md`

#### Scenario: Unchanged re-run tombstones nothing

- **WHEN** a repository is ingested twice with no upstream change
- **THEN** the second run tombstones no entity and writes no `entity.tombstone` audit row

#### Scenario: Chunk a changed file no longer produces

- **WHEN** a Markdown file that produced three chunks is edited to produce two, and the repository is ingested again
- **THEN** its third chunk is tombstoned
- **AND** the file's parent entity and first two chunks stay live

#### Scenario: Skipped file counts as removed

- **WHEN** a previously ingested file grows past the 1 MB size cap, or stops being valid UTF-8, and the repository is ingested again
- **THEN** that file's parent entity and chunks are tombstoned

#### Scenario: Unreadable file keeps its rows

- **WHEN** a previously ingested file is discovered but reading it raises an `OSError` during a re-ingest
- **THEN** that file's parent entity and chunks stay live

#### Scenario: Newly ignored file is tombstoned

- **WHEN** a previously ingested code file `vendor/lib.py` becomes covered by a `.graphifyignore` entry `vendor/` and the repository is ingested again
- **THEN** that file's parent entity and chunks are tombstoned

#### Scenario: Other repositories are untouched

- **WHEN** repositories `alpha` and `alpha_beta` have both been ingested, and `alpha` is re-ingested with a file removed
- **THEN** no entity under `git://alpha_beta/` is tombstoned

### Requirement: Sweep safety

The sweep MUST NOT run when the run raised before every discovered file was processed, or when a document or chunk limit stopped the run. The run's start MUST be read from the database clock before the repository is cloned, and an entity whose row was written at or after that start MUST NOT be tombstoned by that run, whenever the write happened. The rows of a discovered file whose read raised `OSError` MUST NOT be tombstoned either.

#### Scenario: Failed run tombstones nothing

- **WHEN** a re-ingest raises part-way through the files, for example on a catalogue write
- **THEN** the run fails
- **AND** no entity is tombstoned and no `entity.tombstone` audit row is written

#### Scenario: Truncated run skips the sweep

- **WHEN** a repository is re-ingested with `--max-documents 1` and has more than one file
- **THEN** no entity is tombstoned

#### Scenario: File discovery failure fails the run

- **WHEN** listing the cloned repository's files raises
- **THEN** the run fails with an error
- **AND** no entity from that repository is tombstoned

#### Scenario: Row rewritten by a concurrent run is kept

- **WHEN** another run writes an entity's row while this run is cloning, and this run's tree lacks that file
- **THEN** this run's sweep leaves the row live

#### Scenario: Row rewritten between the candidate query and the tombstone is kept

- **WHEN** an entity is a sweep candidate, and another run rewrites its row before the sweep's tombstone
- **THEN** the sweep leaves the row live and writes no audit row for it

### Requirement: Audited sweep tombstones

Each sweep tombstone MUST use the catalogue's soft-delete operation and MUST insert one `opencg.access_audit_log` row in the same transaction: `service = "ingestion"`, `action = "entity.tombstone"`, `resource = <entity_id>`, `decision = "allow"`, `reason = "source_removed"`, `correlation_id = <run_id>`, the requester's principal, roles and auth method, and null policy columns. A failed audit insert MUST roll its tombstone back and fail the run. Chunks MUST be tombstoned before their parent.

#### Scenario: CLI runs are attributed to the CLI

- **WHEN** a sweep runs from the `opencg-ingest` CLI
- **THEN** its audit rows record `principal = "opencg-ingest"`, an empty `roles` list and `auth_method = "cli"`

#### Scenario: One audit row per tombstoned entity

- **WHEN** a CLI re-ingest sweeps a removed file with two chunks
- **THEN** three `access_audit_log` rows are written, one per entity, each with `action = "entity.tombstone"`, `reason = "source_removed"`, `principal = "opencg-ingest"`, `auth_method = "cli"` and the run's ID as `correlation_id`
- **AND** both chunks are tombstoned before the parent

#### Scenario: Audit insert failure fails the run

- **WHEN** the `access_audit_log` insert for a swept entity fails
- **THEN** that entity stays live
- **AND** the run fails with an error

### Requirement: Sweep vector cleanup

After the sweep's Postgres tombstones commit, the run SHALL delete the Qdrant points of every chunk under the repository prefix that is tombstoned at that moment, so points left by an earlier failed cleanup are retried. The step is best-effort: a failure of its catalogue query or of the Qdrant delete MUST be logged as a warning and MUST NOT fail the run.

#### Scenario: Swept chunks lose their points

- **WHEN** a re-ingest sweeps a renamed file's old chunks
- **THEN** those chunks' Qdrant points are deleted
- **AND** the new path's points remain

#### Scenario: Points left by an earlier failure are removed

- **WHEN** an earlier run tombstoned a chunk but its Qdrant delete failed, and the repository is ingested again with no change
- **THEN** that chunk's point is deleted by the new run

#### Scenario: Restored chunk keeps its point

- **WHEN** a swept chunk is live again by the time the vector cleanup runs
- **THEN** its Qdrant point is not deleted

#### Scenario: Vector delete failure does not fail the run

- **WHEN** the Qdrant delete for swept chunks raises
- **THEN** the Postgres tombstones stay committed
- **AND** the run succeeds and a warning is logged

### Requirement: Sweep reporting

The run SHALL report the number of entities its sweep tombstoned: in the CLI summary as `tombstoned=<n>`, or `tombstoned=skipped` when a limit stopped the run; as the integer `tombstoned` attribute of the `ingestion.run` span, set only when the sweep ran (a skipped sweep sets `tombstone_skipped = true` instead); and as an increment of the counter `opencg_ingestion_tombstoned_total{connector}`, defined in the shared metrics module.

#### Scenario: Count in the CLI summary and the metric

- **WHEN** a CLI re-ingest tombstones five entities
- **THEN** the summary line ends with `tombstoned=5`
- **AND** `opencg_ingestion_tombstoned_total{connector="git"}` rises by five
- **AND** the `ingestion.run` span has `tombstoned = 5`

#### Scenario: Skipped sweep is reported

- **WHEN** a limit stops a CLI run early
- **THEN** the summary line ends with `tombstoned=skipped`
- **AND** the `ingestion.run` span has `tombstone_skipped = true` and no `tombstoned` attribute

#### Scenario: Unchanged re-run reports zero

- **WHEN** a repository is ingested twice with no upstream change
- **THEN** the second summary line ends with `tombstoned=0`

## MODIFIED Requirements

### Requirement: Git connector

The git connector SHALL clone the repo, derive stable entity IDs from `(tenant, source_uri)`, compute content hashes, and emit `GitDocument`s (an alias of the framework's `Document`). The one exception is a configured git source whose stored cursor equals the repository's current `HEAD` SHA: that run MUST NOT clone, and MUST return an empty change set (see `Git connector on the framework`). One-off runs, and configured runs whose `HEAD` has moved, clone and walk as before.

File discovery MUST use `graphify.collect_files(repo_path)` and honour `.graphifyignore`. Code files MUST use symbol-aware graphifyy chunking; non-code files MUST use the paragraph chunker. Per-file read or parse failures MUST log a structured warning and allow the ingest to continue. A failure to list the repository's files at all (`collect_files` or the text-file walk raising) MUST fail the run, because an empty file list would make the removal sweep tombstone the whole repository.

The git connector's per-chunk pipeline SHALL gain a final step that calls `extract_for_chunk` after the chunk's vector is upserted into Qdrant. The extraction step MUST run synchronously in the same chunk loop and MUST be wrapped in try/except so a single failure does not abort the ingest.

The connector MUST NOT block on extraction longer than the configured `extraction.timeout_seconds` (default 30). Exceeding the timeout cancels the extractor call, logs the timeout, and proceeds to the next chunk.

#### Scenario: Discovery uses graphifyy's language-aware filter

- **WHEN** the git connector ingests a repo that contains `.kt` (Kotlin) and `.swift` files
- **THEN** the Kotlin and Swift files appear in the document stream
- **AND** the connector code contains no extension allow-list

#### Scenario: `.graphifyignore` is respected

- **WHEN** the cloned repo contains a `.graphifyignore` file listing `vendor/`
- **THEN** files under `vendor/` are not yielded by the connector

#### Scenario: Per-file parse failure does not abort the ingest

- **WHEN** reading or extracting a single corrupted file raises
- **THEN** the connector logs a structured warning naming the path
- **AND** the surrounding files in the same repo are still ingested

#### Scenario: Extraction runs after vector upsert

- **WHEN** the git connector processes a chunk that produces an embedding successfully
- **THEN** the embedding is upserted to Qdrant
- **AND** `extract_for_chunk` is then called for the same chunk

#### Scenario: Extraction timeout does not stop the ingest

- **WHEN** the chat model hangs and the extractor times out on chunk N
- **THEN** chunk N's catalog row and Qdrant point remain in place
- **AND** the connector continues to chunk N+1
- **AND** a structured warning is logged naming the chunk's `entity_id`

#### Scenario: A failed file listing fails the run

- **WHEN** listing a configured git source's files raises
- **THEN** the run fails and the source's stored cursor is unchanged

#### Scenario: Unchanged configured source skips the clone

- **WHEN** a configured git source's stored cursor equals the remote `HEAD` SHA
- **THEN** the git connector does not clone and yields no documents

#### Scenario: Whole-repository discovery failure fails the run

- **WHEN** `collect_files` raises for the cloned repository
- **THEN** the connector raises instead of yielding an empty document stream
- **AND** the run fails with an error

### Requirement: Ingestion HTTP surface

The ingestion service SHALL expose the following HTTP endpoints on port `8100`:

- `GET /healthz` - liveness, returns `{"status":"ok"}`.
- `GET /readyz` - readiness; returns `200` once the underlying storage (Postgres + Qdrant + Ollama embeddings) is reachable.
- `GET /connectors` - returns a JSON array of `{name, supported, reason?, sources}` entries, built from the connector registry. `git` MUST have `supported = true`. `confluence`, `custom-api`, and `web` MUST have `supported = false` with a `reason` naming the change that will implement them, and `sources = []`. `sources` lists the connector's configured sources with their status (see `Connector and source status`).
- `POST /run/git` - body `{"repo_url": <string>, "classification"?: <string>}`. MUST return `{run_id, status}` immediately and execute the git ingest in a background task using the same `pipeline_runner.run` code path as the CLI, which runs a one-off git source through the connector framework.
- `GET /runs/recent` - returns the most recent 100 runs as `[{run_id, connector, repo, source, trigger, started_at, finished_at, status, parents, chunks, tombstoned, error, classification, requested_by}]`, in-memory, including the runs the scheduler starts. `tombstoned` MUST be the number of entities the run's removal sweep tombstoned, and null until the run succeeds or when the sweep was skipped.

Run history MAY be in-memory only. Durability across container restarts is deferred to a follow-up change.

`classification` MUST default to `internal` and MUST match `public`, `internal` or `confidential:<domain>` where `<domain>` is lowercase letters, digits and hyphens; any other value MUST be rejected with `400`. Every parent and chunk entity created by the run MUST carry that classification in the catalogue and in the vector payload. The CLI MUST accept the same value through a `--classification` option.

In `oidc` mode, every endpoint except `/healthz` and `/readyz` MUST require a valid access token, `GET /connectors` and `GET /runs/recent` MUST be authorized as `ingestion.read`, and `POST /run/git` MUST be authorized as `ingestion.run` through the shared OPA client, with denials recorded in `opencg.access_audit_log`. `requested_by` MUST be the authenticated principal (the stub principal in `none` mode). The run's removal-sweep audit rows MUST carry that principal, its roles and its authentication method.

#### Scenario: Health endpoints

- **WHEN** the ingestion service is up
- **THEN** `GET /healthz` returns `200` with `{"status":"ok"}`
- **AND** `GET /readyz` returns `200` only when the storage backends are reachable

#### Scenario: Connectors enumeration

- **WHEN** a client calls `GET /connectors`
- **THEN** the response contains `git` with `supported = true` and a `sources` list
- **AND** the response contains `confluence`, `custom-api`, and `web` with `supported = false`, a `reason` field and `sources = []`

#### Scenario: Run lifecycle observable via /runs/recent

- **WHEN** a `POST /run/git` triggers a background run that eventually succeeds
- **THEN** `GET /runs/recent` shows the run progressing through `queued → running → succeeded`
- **AND** the final entry carries the populated `parents`, `chunks` and `tombstoned` counts

#### Scenario: Run failure surfaces error

- **WHEN** a `POST /run/git` triggers a background run that fails (e.g. unreachable repo)
- **THEN** the `/runs/recent` entry for that run reaches `status = failed`
- **AND** the entry carries a non-empty `error` string

#### Scenario: Classified run

- **WHEN** a client with `ingestion.run` permission posts `{"repo_url": "<fixture>", "classification": "confidential:legal"}`
- **THEN** every entity created by the run has `classification = "confidential:legal"` in the catalogue and in its Qdrant payload

#### Scenario: Invalid classification is rejected

- **WHEN** a client posts `{"repo_url": "<fixture>", "classification": "Top Secret"}`
- **THEN** the response is `400` and no run is queued

#### Scenario: Direct call without permission is refused

- **WHEN** in `oidc` mode a reader-only principal calls `POST /run/git` on port 8100 directly
- **THEN** the response is `403`, no run is queued, and an `access_audit_log` row records the denial

#### Scenario: Sweep audit rows name the requester

- **WHEN** principal `alice` with role `admin` in `oidc` mode posts a run that tombstones a removed file
- **THEN** each of the run's `entity.tombstone` audit rows records `principal = "alice"`, `roles` containing `admin`, `auth_method = "oidc"` and `service = "ingestion"`
