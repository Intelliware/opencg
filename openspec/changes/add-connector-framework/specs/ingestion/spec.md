## MODIFIED Requirements

### Requirement: Connector framework

The ingestion service SHALL continue to expose connectors through both a CLI binary AND an HTTP surface as established by prior changes. Every connector SHALL implement one interface, `opencg_ingestion.connectors.base.Connector`, constructed per run with its source, tenant and resolved secrets and used as a context manager, with these methods:

- `discover()` MUST list every current item of the source as item references whose `uri` is the item's stable `source_uri`;
- `list_changes(cursor)` MUST return a change set with the items changed since `cursor`, the source URIs deleted since it, the next cursor, and whether the listing is complete; with `cursor = None` it MUST return a complete listing. Its default implementation returns `discover()` as a complete listing;
- `fetch(ref)` MUST return the item as a `Document` whose `source_uri` equals `ref.uri`, whose `source` equals the connector's name and whose `entity_id` equals `uuid5(tenant:source_uri)`, or `None` to skip the item;
- `chunk(document)` MUST return a chunk plan naming exactly one of the two chunkers below;
- `metadata(document)` MUST return the catalogue metadata stored on the document and its chunks, and an optional classification key.

Every connector MUST also declare the source URI prefix it owns. A registry SHALL map each connector name to its class, and the name SHALL be the `source` of every entity it creates, the Qdrant collection its chunks are written to, and the `connector` label of its metrics.

File discovery for git delegates to `graphify.collect_files(target_path)`, and chunking is **type-aware**: code files use symbol-level chunking via `graphify.extract([path])`, non-code files use the existing paragraph chunker. The connector framework MUST NOT bypass either path. Every newly-ingested document MUST be dispatched by its chunk plan to exactly one of the two chunkers; the default plan dispatches by extension, or to the paragraph chunker when the source sets `force_text`.

#### Scenario: Code file is dispatched to symbol chunker

- **WHEN** the git connector processes a file whose extension is in the graphifyy code-extensions set (Python, TypeScript, Go, Rust, Java, etc.)
- **THEN** chunking calls `chunk_code_by_symbols(path, body)` which invokes graphifyy's extractor
- **AND** one chunk is produced per symbol (class, function, method)

#### Scenario: Markdown file is dispatched to paragraph chunker

- **WHEN** the git connector processes a `.md` file
- **THEN** chunking calls the existing `chunk_text(body)` paragraph chunker
- **AND** graphifyy's extractor is not invoked

#### Scenario: Forced text chunking

- **WHEN** a configured source sets `force_text: true` and its connector yields a `.py` document
- **THEN** the document is chunked by the paragraph chunker
- **AND** no code graph is written for it

#### Scenario: A registered connector writes under its own name

- **WHEN** a connector registered as `fixture` ingests one document with two chunks
- **THEN** the parent and both chunk entities have `source = "fixture"`
- **AND** both chunk points are upserted into the `<prefix>fixture` Qdrant collection with payload `source = "fixture"`

## ADDED Requirements

### Requirement: Configured sources

The ingestion service SHALL read configured sources from `ingestion.sources` in `opencg.yaml`. Each source MUST have a unique `name` of lowercase letters, digits and hyphens (at most 63 characters) and a `connector`. It MAY have `classification` (default `internal`), `classification_map`, `force_text`, `schedule`, `retry`, `secrets` and `options`. The `ingestion.git.repos` setting SHALL be removed.

#### Scenario: Valid source loads

- **WHEN** `ingestion.sources` holds a git source named `handbook` with `options.repo_url` set and `schedule.every_minutes: 60`
- **THEN** the ingestion service starts
- **AND** `GET /connectors` lists `handbook` under `git`

#### Scenario: Duplicate names are rejected

- **WHEN** two sources are both named `handbook`
- **THEN** the configuration fails to load, naming `handbook`

#### Scenario: Invalid name is rejected

- **WHEN** a source is named `Hand Book`
- **THEN** the configuration fails to load, naming the source

### Requirement: Source settings are checked at startup

The config loader MUST reject a source whose `classification` or a `classification_map` value is not `public`, `internal` or `confidential:<domain>`, whose `schedule.every_minutes` is below 5, or whose `retry` is out of range. The ingestion service and the CLI MUST refuse to start, naming the source and field, when its connector is unknown, its `options` fail the connector's options model, or a secret the connector needs is not referenced.

#### Scenario: Unknown connector stops startup

- **WHEN** a source names `connector: gopher`
- **THEN** the ingestion service and the CLI fail to start with an error naming the source and `connector`

#### Scenario: Invalid options stop startup

- **WHEN** a git source has no `options.repo_url`
- **THEN** startup fails with an error naming the source and `options.repo_url`

#### Scenario: Invalid classification is rejected

- **WHEN** a source has `classification: Top Secret`, or a `classification_map` value `secret`
- **THEN** the configuration fails to load, naming the source

#### Scenario: Interval too short

- **WHEN** a source has `schedule.every_minutes: 1`
- **THEN** the configuration fails to load, naming the source and `every_minutes`

### Requirement: Source secrets are references

A source's `secrets` SHALL map each secret name to a reference with exactly one of `env` (an environment variable name) or `file` (a file path). A plain string value, or a reference with both or neither key, MUST fail the configuration check. References MUST be resolved at the start of every run, and a file's trailing newline MUST be stripped.

#### Scenario: Secret read from the environment

- **WHEN** a source references `api_key: {env: OPENCG_SOURCE_TEST_KEY}` and the variable is set
- **THEN** the connector receives the value at the start of the run

#### Scenario: Secret read from a file

- **WHEN** a source references `api_key: {file: <path>}` and the file holds the value followed by a newline
- **THEN** the connector receives the value without the newline

#### Scenario: Literal secret is rejected

- **WHEN** a source has `secrets: {api_key: "<API_KEY>"}`
- **THEN** the configuration fails to load, naming the source and `api_key`

### Requirement: Secret values never leave the run

A missing secret variable or unreadable secret file MUST fail the run with an error naming the secret and the variable or path, never a value. Secret values MUST NOT be written to Postgres, run records, logs, metrics or spans, nor returned by any endpoint. Before a run error is logged or stored, every resolved secret value of four characters or more in its text MUST be replaced with `***`.

#### Scenario: Missing secret fails the run without a value

- **WHEN** a run starts and the referenced environment variable is unset
- **THEN** the run fails with an error naming the secret and the variable

#### Scenario: Secret in an error is redacted

- **WHEN** a connector raises an error whose message contains a resolved secret value
- **THEN** the stored `last_error`, the run record's `error` and the logged message contain `***` in its place and not the value

### Requirement: Source state is saved in Postgres

The ingestion service SHALL keep one row per tenant and configured source in `opencg.connector_state`, created by the re-runnable `infra/postgres/init/110_connector_state.sql`, holding the cursor, the settings fingerprint, the last run's finish time, status and error, the last success time and the count of consecutive failures. The row MUST be upserted at the end of every run of the source. One-off runs (`POST /run/git`, `opencg-ingest git`) MUST NOT read or write it.

#### Scenario: State saved after a run

- **WHEN** a run of the `handbook` source succeeds
- **THEN** its `connector_state` row has `last_status = "succeeded"`, `consecutive_failures = 0` and `last_success_at` set

#### Scenario: One-off runs keep no state

- **WHEN** `POST /run/git` ingests a repository
- **THEN** no `connector_state` row is read or written

#### Scenario: Missing table reported by readiness

- **WHEN** the table does not exist on an existing volume
- **THEN** `/readyz` responds `503` naming `110_connector_state.sql`

### Requirement: Incremental sync cursor

Each run of a configured source SHALL pass its stored cursor to `list_changes`. It MUST save the cursor the change set returns only when every changed item was fetched without an error, the run was not truncated and the deletion pass committed; otherwise it MUST keep the previous cursor.

#### Scenario: Cursor advances after a clean run

- **WHEN** a configured source's run fetches every changed item and its change set returns cursor `c2`
- **THEN** `connector_state.cursor` for the source becomes `c2`
- **AND** the next run calls `list_changes("c2")`

#### Scenario: A failed item holds the cursor

- **WHEN** a run starts from cursor `c1` and fetching one changed item raises
- **THEN** the other items are ingested
- **AND** the stored cursor stays `c1`

#### Scenario: A failed run holds the cursor

- **WHEN** a run starts from cursor `c1` and raises before it finishes
- **THEN** the stored cursor stays `c1`, `last_status` is `failed` and `consecutive_failures` increases by one

### Requirement: Settings changes force a full run

The settings fingerprint MUST cover the connector, options, classification, classification map, `force_text`, the embedding model, the embedding profile's name and document fingerprint, and `retrieval.basics.document_profile`. It MUST NOT cover secrets, schedule or retry settings. When the stored fingerprint differs from the current one, the run MUST start with no cursor and save the new fingerprint.

#### Scenario: A classification change forces a full run

- **WHEN** a source's classification changes from `internal` to `confidential:legal` and its stored cursor is `c1`
- **THEN** the next run calls `list_changes(None)`
- **AND** every document it ingests has `classification = "confidential:legal"`

#### Scenario: A schedule change keeps the cursor

- **WHEN** only a source's `schedule.every_minutes` changes
- **THEN** the next run calls `list_changes` with the stored cursor

### Requirement: Classification per source

Every document a configured source ingests SHALL carry the source's `classification`, unless the source has a `classification_map`. With a map, a document whose connector-supplied classification key is in the map MUST carry the mapped classification. The resolved classification MUST be written on the parent entity, every chunk entity and every vector payload.

#### Scenario: Source classification applies

- **WHEN** a source with `classification: confidential:hr` and no map ingests a document
- **THEN** the document, its chunks and their vector payloads have `classification = "confidential:hr"`

#### Scenario: Mapped key

- **WHEN** a source has `classification_map: {finance: "confidential:finance"}` and a document's key is `finance`
- **THEN** the document and its chunks have `classification = "confidential:finance"`

### Requirement: Unmapped classification keys are skipped

When a source has a `classification_map`, a document whose classification key is missing from the map or `None` MUST NOT be ingested under any classification. It MUST be logged with its source URI and counted in `opencg_ingestion_skipped_total{reason="unmapped_classification"}`.

#### Scenario: Unmapped key is skipped

- **WHEN** a source has a classification map and a document's key is not in it
- **THEN** no entity or vector is written for the document
- **AND** `opencg_ingestion_skipped_total{reason="unmapped_classification"}` increases by one

### Requirement: Reported deletions are tombstoned

After a run ingests its changed items, the ingestion service SHALL tombstone every source URI in the change set's `deleted` list that is not also among its changed items: first the document's live chunks, then the document, each through `CatalogStore.tombstone`. A URI with no catalogue row MUST be a no-op. The count MUST be reported as `tombstoned` in the run summary and run record, and counted in `opencg_ingestion_tombstoned_total{connector}`.

#### Scenario: Deleted document and its chunks are tombstoned

- **WHEN** a connector reports `fixture://docs/a.md` deleted and that document has two live chunks
- **THEN** the two chunks and the document are tombstoned
- **AND** the run's `tombstoned` is 3

#### Scenario: Re-created item is not deleted

- **WHEN** a change set lists the same URI as both changed and deleted
- **THEN** the item is ingested and not tombstoned

#### Scenario: Unknown URI

- **WHEN** a connector reports a deleted URI that has no catalogue row
- **THEN** nothing is tombstoned and the run succeeds

### Requirement: Deletion tombstones are audited and confined

Each tombstone from a reported deletion MUST insert one `opencg.access_audit_log` row in its transaction: `service = ingestion`, `action = entity.tombstone`, `resource` = the entity ID, `decision = allow`, `reason = source_deleted`, `correlation_id` = the run ID, and the run's actor as principal, roles and auth method. A failed tombstone or audit insert MUST fail the run. A deleted URI outside the connector's prefix MUST fail the run before anything is tombstoned.

#### Scenario: One audit row per tombstone

- **WHEN** a reported deletion tombstones a document and its two chunks during a scheduled run
- **THEN** three `access_audit_log` rows are written with `reason = "source_deleted"` and `principal = "opencg-scheduler"`

#### Scenario: Deletion outside the prefix is refused

- **WHEN** a connector whose prefix is `fixture://docs/` reports `git://other/README.md` deleted
- **THEN** the run fails and no entity is tombstoned

#### Scenario: Audit failure fails the run

- **WHEN** inserting a tombstone's audit row fails
- **THEN** that tombstone is rolled back, the run fails, and the stored cursor is unchanged

### Requirement: Scheduled runs

When `ingestion.scheduler.enabled` is true (the default), the ingestion service SHALL run each configured source that has a schedule, one run at a time. A source that has never run MUST be due at once; after a success it MUST be due `every_minutes` after its last run finished. Due times MUST be computed from `connector_state`, so a restart does not re-run a source that is not due. A scheduler error other than cancellation MUST be logged and MUST NOT stop the scheduler.

#### Scenario: A never-run source runs at startup

- **WHEN** the service starts with a scheduled source that has no `connector_state` row
- **THEN** the scheduler starts a run of it with `trigger = "schedule"`

#### Scenario: Restart keeps the schedule

- **WHEN** the service restarts 10 minutes after a source with `every_minutes: 60` succeeded
- **THEN** the source is next due 50 minutes later, not at startup

#### Scenario: Scheduler disabled

- **WHEN** `ingestion.scheduler.enabled` is false
- **THEN** no source runs on a schedule
- **AND** every source reports status `manual` with no next run

#### Scenario: A run error does not stop the scheduler

- **WHEN** a scheduled run raises
- **THEN** the scheduler records the failure and keeps running the other sources

### Requirement: Retry with backoff

After a failed run with `n` consecutive failures and `n` below `max_attempts`, the source MUST be due after `min(initial_backoff_seconds × 2^(n−1), max_backoff_seconds) × j`, where `j` is a random factor between 0.5 and 1, with `trigger = "retry"`. After `max_attempts` consecutive failures it MUST be due `every_minutes` after the last failure. A success MUST reset the count.

#### Scenario: A failure is retried with backoff

- **WHEN** a source with `initial_backoff_seconds: 60` and `max_attempts: 3` fails its first run
- **THEN** a retry with `trigger = "retry"` is due between 30 and 60 seconds after the failure
- **AND** `opencg_ingestion_retries_total` increases by one when it starts

#### Scenario: Backoff doubles and is capped

- **WHEN** the same source fails a second time
- **THEN** the next retry is due between 60 and 120 seconds later, and never later than `max_backoff_seconds`

#### Scenario: Retries exhausted

- **WHEN** a source has failed `max_attempts` times in a row
- **THEN** its next run is due `every_minutes` after the last failure
- **AND** its status is `failed`

### Requirement: Connector and source status

Each `GET /connectors` entry SHALL keep `name`, `supported` and `reason`, and carry `sources`: for each configured source of that connector, `name`, `classification`, `every_minutes` (or `null`), `status`, `last_run_at`, `last_status`, `last_error`, `next_run_at` and `error_count` (the consecutive failures). Deferred connectors MUST have an empty `sources` list. A source's options and secrets MUST NOT appear in the response.

#### Scenario: Source status listed

- **WHEN** a client with `ingestion.read` calls `GET /connectors` and the `handbook` git source last succeeded
- **THEN** the `git` entry's `sources` include `handbook` with `status = "scheduled"`, its `last_run_at`, `last_status = "succeeded"`, `error_count = 0` and a `next_run_at`

#### Scenario: No options in the response

- **WHEN** a git source's `options.repo_url` is `https://git.internal.example/handbook`
- **THEN** the `/connectors` response does not contain that URL

#### Scenario: Deferred connectors have no sources

- **WHEN** a client calls `GET /connectors`
- **THEN** `confluence`, `custom-api` and `web` have `supported = false`, a `reason` and `sources = []`

### Requirement: Source status values

A source's `status` MUST be `running` while a run of it is in progress, `manual` when it has no schedule or the scheduler is disabled, `retrying` while a retry is pending, `failed` after `max_attempts` consecutive failures, and `scheduled` otherwise. When `connector_state` can't be read, `GET /connectors` MUST still return `200` with every source, its state fields `null`.

#### Scenario: Retrying source

- **WHEN** a source's last run failed and a retry is pending
- **THEN** its status is `retrying`, `error_count` is the number of consecutive failures and `last_error` is the redacted error

#### Scenario: Source without a schedule

- **WHEN** a source has no `schedule`
- **THEN** its status is `manual` and `next_run_at` is `null`

#### Scenario: State unavailable

- **WHEN** Postgres is unreachable and a client calls `GET /connectors`
- **THEN** the response is `200` and lists every configured source with `last_run_at`, `last_status` and `next_run_at` set to `null`

### Requirement: Run records name their source

Every `GET /runs/recent` entry SHALL carry `source` (the configured source's name, or `null` for a one-off run), `trigger` (`manual` for `POST /run/git`, `schedule` for a scheduled run, `retry` for a retry) and `tombstoned` (the entities the run tombstoned, or `null`). Runs the scheduler starts MUST be added to the run history with `requested_by = "opencg-scheduler"`.

#### Scenario: Scheduled run is listed

- **WHEN** the scheduler runs the `handbook` source
- **THEN** `GET /runs/recent` lists the run with `source = "handbook"`, `trigger = "schedule"`, `requested_by = "opencg-scheduler"` and the connector `git`

#### Scenario: One-off run is unchanged

- **WHEN** a client posts `POST /run/git`
- **THEN** its run has `source = null` and `trigger = "manual"`

### Requirement: Git connector on the framework

The git connector SHALL implement the interface as `GitConnector`, registered as `git`, with prefix `git://<repo-name>/`. With a cursor, `list_changes` MUST compare it to the remote `HEAD` SHA (`git ls-remote`) and, when they match, return an empty, incomplete change set with the same cursor without cloning. Otherwise it MUST clone and walk the repository with the existing `clone` and `walk_repo`, returning every walked document as a complete change set whose cursor is the cloned SHA.

#### Scenario: Unchanged repository is not cloned

- **WHEN** a configured git source's stored cursor equals the repository's current `HEAD` SHA
- **THEN** the run does not clone, ingests nothing, keeps the cursor and succeeds

#### Scenario: New commit is ingested

- **WHEN** the repository gains a commit after the stored cursor
- **THEN** the run clones and ingests every file, and stores the new SHA as the cursor

#### Scenario: Git passes the contract

- **WHEN** the ingestion tests run `check_connector_contract` on a `GitConnector` over a fixture repository
- **THEN** the check passes

### Requirement: One-off git runs go through the framework

`pipeline_runner.run`, the CLI's `git` command and `POST /run/git` MUST ingest through the framework as a one-off git source, producing the same source URIs, entity IDs, chunks, vector payloads and CLI summary as before this change. Blocking connector calls MUST run off the service's event loop.

#### Scenario: One-off output is identical

- **WHEN** `opencg-ingest git <fixture repo>` runs before and after this change against the same repository
- **THEN** the parent and chunk entity IDs, source URIs and classifications are identical, and the summary line has the same form

#### Scenario: Health stays responsive during a clone

- **WHEN** a run is cloning a repository in the ingestion service
- **THEN** `GET /healthz` still responds

### Requirement: Git source URLs are checked

A configured git source whose `repo_url` contains a password MUST fail the configuration check, and so MUST two git sources whose URLs end in the same repository name, because they would share source URIs.

#### Scenario: Password in a source URL is rejected

- **WHEN** a git source has `repo_url: https://user:<token>@host/repo.git`
- **THEN** startup fails, naming the source and `repo_url`

#### Scenario: Colliding repository names are rejected

- **WHEN** two git sources point at `https://host/a/docs` and `https://host/b/docs`
- **THEN** startup fails, naming both sources

### Requirement: Run a configured source from the CLI

The CLI SHALL provide `opencg-ingest source <name> [--full]`, which runs the named configured source once with its stored cursor (or with none when `--full` is given) and saves its state. An unknown name MUST exit with an error before any run. The summary line MUST report files, chunks, `source=<name>`, `tombstoned=<n>` and `skipped=<n>`, and `unchanged` when the change set was empty.

#### Scenario: Run a source once

- **WHEN** the operator runs `opencg-ingest source handbook`
- **THEN** the source is ingested and its `connector_state` row updated
- **AND** the summary line names `source=handbook`

#### Scenario: Unknown source

- **WHEN** the operator runs `opencg-ingest source nope`
- **THEN** the CLI exits non-zero naming `nope`, and nothing is ingested

### Requirement: Connector metrics

The shared metrics module SHALL define the counters `opencg_ingestion_retries_total{connector}`, for each retry the scheduler starts, and `opencg_ingestion_skipped_total{connector,reason}`, for each skipped item, with `reason` one of `unsupported`, `fetch_error`, `unmapped_classification` or `outside_prefix`. Reported-deletion tombstones MUST count in `opencg_ingestion_tombstoned_total{connector}`, and the run metrics MUST carry the connector's registry name.

#### Scenario: Skip reasons are counted

- **WHEN** a fixture connector's run skips one item because `fetch` returned `None` and one because `fetch` raised
- **THEN** `opencg_ingestion_skipped_total{connector="fixture",reason="unsupported"}` and `{reason="fetch_error"}` each increase by one

#### Scenario: Item outside the prefix is skipped

- **WHEN** a connector's change set lists an item whose URI is outside its prefix
- **THEN** the item is not fetched and `opencg_ingestion_skipped_total{reason="outside_prefix"}` increases by one

### Requirement: Reusable connector contract tests

The ingestion package SHALL provide `opencg_ingestion.connectors.testing` with an in-memory `FixtureConnector`, a fixture git repository builder and `check_connector_contract(connector, tenant=...)`. The check MUST fail on duplicate URIs or URIs outside the prefix from `discover`, an incomplete `list_changes(None)`, changes reported for an unchanged cursor, or a fetched document with the wrong `source_uri`, `entity_id`, `source` or `content_hash`. Every connector's tests MUST call it.

#### Scenario: A correct connector passes

- **WHEN** `check_connector_contract` runs on a correctly configured `FixtureConnector`
- **THEN** the check passes

#### Scenario: A broken connector fails the contract

- **WHEN** `check_connector_contract` runs on a fixture connector whose `fetch` returns a document with a different `source_uri` from its ref
- **THEN** the check fails naming the URI
