# Add a connector framework

Status: approved for implementation under the owner's instruction (2026-12-08) to execute the whole roadmap; the owner's final approval is the merge of this PR.

## Why

Roadmap item `add-connector-framework` (Next band; from `add-foundation` tasks 10.1 and 10.7, split from `add-confluence-connector`). Git is hard-wired as the only source. `pipeline_runner.run` clones a repository and feeds `GitDocument`s straight into the ingest loop; there is no notion of a configured source, no schedule, no retry, no saved position, and `GET /connectors` is a fixed list. Every new connector would reinvent fetching, change detection, scheduling and status.

Four later items build on this one: `add-custom-api-connector` and `add-web-indexer` (Next), and `add-sharepoint-connector` and `add-confluence-connector` (Later). Between them they need an incremental sync position (SharePoint's delta token, Confluence's last-modified time), classification taken from the source (per site, library or space, optionally from sensitivity labels), deletions reported by the source, credentials (app-only tokens, API keys), and per-connector metrics. This change builds the framework that serves them, and moves git onto it, without building any of them.

The item is in Next, not Now, and is not a benchmark row: it changes how content gets in, not how it is retrieved, and the benchmark ingests fixed corpus releases through the same git path, whose source URIs, entity IDs and chunks this change keeps byte-for-byte. It is worked on now under the owner's instruction to execute the whole roadmap. It depends on nothing.

## What Changes

- **A connector interface.** `opencg_ingestion.connectors.base` defines `Connector` with the five methods named in the Scope:
  - `discover()` lists every current item;
  - `list_changes(cursor)` returns a change set: the items changed since the cursor, the source URIs deleted since it, the next cursor, and whether the list is complete;
  - `fetch(ref)` returns the item as a `Document`, or nothing to skip it;
  - `chunk(document)` picks one of the two existing chunkers (symbol or paragraph) and never bypasses them;
  - `metadata(document)` returns the catalogue metadata and a classification key.
  
  A registry maps connector names to classes, and `GET /connectors` is built from it. `GitDocument` becomes an alias of the shared `Document`.
- **Configured sources.** `ingestion.sources` in `opencg.yaml` names each source, its connector and its options (checked by the connector at startup), its classification, an optional classification map, an optional schedule, retry settings and secret references. An invalid source, or two sources whose URI prefixes overlap, stops the ingestion service (and the CLI's `source` command) from starting, naming the source and the field.
- **Secrets from the environment or files, never the database.** A source's secrets are references, `{env: VAR}` or `{file: /path}`, resolved at the start of each run. Values are never written to Postgres, run records, logs, metrics, spans or `/connectors`, and a value that shows up in an error message is replaced with `***` before the error is stored. A literal secret in the YAML is rejected.
- **An incremental sync cursor, saved in Postgres.** A new table, `opencg.connector_state` (one row per tenant and source, `infra/postgres/init/110_connector_state.sql`), holds the cursor and the source's last-run state. The cursor advances only after a run that finished every item; a change to the source's settings or to the embedding profile discards it, so the next run is a full one.
- **Classification per source.** Every document gets its source's classification, or, when the source has a classification map, the classification its key maps to. A document whose key is not in the map is skipped and counted, never ingested at a weaker label.
- **Deletions reported by a connector are tombstoned.** Each deleted source URI tombstones its document and every live chunk under it through the existing `CatalogStore.tombstone`, with one append-only `access_audit_log` row per entity (`action = entity.tombstone`, `reason = source_deleted`). A connector can only delete under its own source URI prefix. Sweeping a complete git listing for removed files stays with `tombstone-deleted-git-files`.
- **Scheduled runs with retry and backoff.** The ingestion service runs a scheduler that starts each source with a schedule every `every_minutes`, one run at a time. A failed run is retried with exponential backoff and jitter, up to `max_attempts`; after that the source waits for its next interval. Timing survives a restart, because it is computed from the saved state. Each scheduled run writes one `ingestion.run` allow row to the access audit log, as an HTTP run does.
- **Connector and source status.** `GET /connectors` entries gain `sources`: for each configured source, its status (`scheduled`, `running`, `retrying`, `failed` or `manual`), last run time, status and error, next run time and consecutive error count. `GET /runs/recent` entries gain `source` and `trigger`. The admin UI's connector cards show the sources.
- **Git moved onto the framework.** `GitConnector` wraps the existing clone and walk; `pipeline_runner.run`, the CLI's `git` command and `POST /run/git` go through the framework as a one-off source with no saved state, so they behave as today. A configured git source's cursor is the commit SHA, so a scheduled run of an unchanged repository is a cheap `git ls-remote` and nothing else. Blocking connector work runs off the event loop.
- **A CLI command for configured sources.** `opencg-ingest source <name> [--full]` runs one configured source once, saving its state.
- **Per-connector metrics.** Two new counters in `opencg_shared.metrics`: `opencg_ingestion_retries_total{connector}` and `opencg_ingestion_skipped_total{connector,reason}`. Reported deletions count in `opencg_ingestion_tombstoned_total{connector}`, the counter `tombstone-deleted-git-files` adds, with the same name and labels.
- **Fixture-based tests every connector reuses.** `opencg_ingestion.connectors.testing` has an in-memory `FixtureConnector`, a fixture git repository builder, and `check_connector_contract`, which every connector's tests call. The git connector passes it.
- **Docs:** `docs/OPERATIONS.md` (configuring sources, schedules, secrets and what the status means), `docs/API.md` (the new response fields), `docs/ARCHITECTURE.md` (the ingestion flow and the new table), and a CHANGELOG entry. The how-to-write-a-connector guide, `docs/CONNECTORS.md`, stays with `add-contributor-guides`.

Out of scope: any new connector; rate limiting; a durable run history (`add-durable-ingestion-runs`); an HTTP route or admin UI button to run a configured source; the git removal sweep (`tombstone-deleted-git-files`); deleting the Qdrant points of reported deletions; Grafana panels for the new counters (see design, Open questions).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `ingestion`: the `Connector framework` requirement is rewritten around the interface and registry, keeping its chunker rule; `Git connector` gains the unchanged-`HEAD` exception; `Ingestion HTTP surface` lists the new response fields. New requirements cover configured sources and their startup checks, secret references and redaction, saved source state, the sync cursor and full runs after a settings change, per-source classification and unmapped keys, reported deletions and their audit rows, scheduled runs, retry with backoff, connector and source status, run records naming their source, the audit row for each source run, git on the framework (and one-off git runs, and git URL checks), the `source` CLI command, connector metrics, and the reusable contract tests.
- `admin-ui`: new requirements for showing each connector's sources on `/ingestion`, and for scheduled runs in the recent-runs list.

## Impact

- **Code:**
  - `services/ingestion/src/opencg_ingestion/`: new `connectors/base.py`, `connectors/registry.py`, `connectors/testing.py`, `sources.py` (source settings, secrets and classification), `source_state.py` (the cursor table), `sync.py` (one run of one source), `scheduler.py`; `connectors/git.py` gains `GitConnector` (`walk_repo` and `clone` are unchanged); `pipeline_runner.py` (`run` goes through `sync`; `ingest_documents` takes the connector name, a chunk plan and per-document classification); `server.py` (scheduler lifecycle, `/connectors`); `runs.py`; `cli.py`;
  - `services/pipeline/src/opencg_pipeline/storage/catalog.py`: `live_child_ids`; `storage/schema.py`: the new table in `REQUIRED`;
  - `packages/shared-py` (`config.py`, `types.py`, `metrics.py`) and `packages/shared/src/index.ts`;
  - `services/admin-ui`: `ConnectorCard` (and its stories and test), `IngestionRunRow`.
- **Schema:** one new table, `opencg.connector_state`, in a re-runnable `110_connector_state.sql` with its own grants. An existing volume needs `make db-apply SQL=110_connector_state.sql`; until then `/readyz` on the pipeline and ingestion services reports the missing table and names the script, as for earlier scripts.
- **API:** additive only. `GET /connectors` and `GET /runs/recent` gain fields; no route, action or OPA policy changes.
- **Behaviour:** none for a deployment without `ingestion.sources`: ad-hoc git runs produce the same entities, vectors and summaries as before, and the scheduler has nothing to run.
- **Overlap with `tombstone-deleted-git-files`** (built in parallel on its own branch, not yet merged): both touch `pipeline_runner.run`, `IngestionSummary`, `IngestionRun`, `metrics.py` and `types.py`. This change reuses that change's names (`tombstoned`, `opencg_ingestion_tombstoned_total`, `record_ingestion_run(tombstoned=...)`) and leaves `walk_repo` alone. Whichever merges second moves the git removal sweep into `sync.run_source` after a complete listing (design D13).
- **Overlap with the admin UI redesign** (PR #19): both edit `ConnectorCard.tsx`; the edits are in different parts of the component.
- **Roadmap:** the item's Status becomes `proposed`, then `in-progress`, and the archive pull request deletes it. Its Capabilities add `admin-ui`, and its Scope is widened to name what the four later connector items need from the framework and that this change therefore builds: secret references, classification maps, tombstoning of deletions a source reports, a saved cursor, and a CLI command to run one source. Without them, each of those items would add its own version, which is the duplication the item exists to prevent.
