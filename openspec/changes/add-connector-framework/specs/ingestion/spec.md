## MODIFIED Requirements

### Requirement: Connector framework

The ingestion service SHALL continue to expose connectors through both a CLI binary AND an HTTP surface as established by prior changes. Every connector SHALL implement one interface, `opencg_ingestion.connectors.base.Connector`, constructed per run with its source, the loaded configuration (which carries the tenant) and resolved secrets and used as a context manager, with these methods:

- `discover()` MUST list every current item of the source as item references whose `uri` is the item's stable `source_uri`;
- `list_changes(cursor)` MUST return a change set with the items changed since `cursor`, the source URIs deleted since it, the next cursor, and whether the listing is complete; with `cursor = None` it MUST return a complete listing. Its default implementation returns `discover()` as a complete listing;
- `fetch(ref)` MUST return the item as a `Document` whose `source_uri` equals `ref.uri`, whose `source` equals the connector's name and whose `entity_id` equals `uuid5(6e3a4d1e-0000-0000-0000-000000000001, "<tenant>:<source_uri>")` (today's git namespace and key, so existing IDs don't change), or `None` to skip the item;
- `chunk(document)` MUST return a chunk plan naming exactly one of the two chunkers below;
- `metadata(document)` MUST return the catalogue metadata stored on the document and its chunks, and an optional classification key.

Every connector MUST also declare, from its source's settings alone, the source URI prefix it owns: it MUST be `<connector name>://`, then at least one character other than `/`, ending in `/`. The framework MUST refuse to run a connector whose prefix breaks this, and MUST fail a run when a fetched document breaks the `fetch` rules above. A registry SHALL map each connector name to its class, and the name SHALL be the `source` of every entity it creates, the Qdrant collection its chunks are written to, and the `connector` label of its metrics.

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

#### Scenario: Invalid prefix is refused

- **WHEN** a connector registered as `fixture` declares the prefix `fixture:///` or `other://docs/`
- **THEN** its run fails before `list_changes` is called

#### Scenario: Document breaking the fetch rules fails the run

- **WHEN** a connector's `fetch` returns a document whose `entity_id` is not the stable ID of its `source_uri`
- **THEN** the run fails and its cursor is not advanced

#### Scenario: A registered connector writes under its own name

- **WHEN** a connector registered as `fixture` ingests one document with two chunks
- **THEN** the parent and both chunk entities have `source = "fixture"`
- **AND** both chunk points are upserted into the `<prefix>fixture` Qdrant collection with payload `source = "fixture"`

### Requirement: Git connector

The git connector SHALL clone the repo, derive stable entity IDs from `(tenant, source_uri)`, compute content hashes, and emit `GitDocument`s (an alias of the framework's `Document`). The one exception is a configured git source whose stored cursor equals the repository's current `HEAD` SHA: that run MUST NOT clone, and MUST return an empty change set (see `Git connector on the framework`). One-off runs, and configured runs whose `HEAD` has moved, clone and walk as before.

File discovery MUST use `graphify.collect_files(repo_path)` and honour `.graphifyignore`. Code files MUST use symbol-aware graphifyy chunking; non-code files MUST use the paragraph chunker. Per-file discovery or parse failures MUST log a structured warning and allow the ingest to continue. A failure to list the repository's files at all MUST fail the run, because an empty listing would look like an empty tree.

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

- **WHEN** graphifyy's discovery or extraction raises on a single corrupted file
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

### Requirement: Ingestion HTTP surface

The ingestion service SHALL expose the following HTTP endpoints on port `8100`:

- `GET /healthz` - liveness, returns `{"status":"ok"}`.
- `GET /readyz` - readiness; returns `200` once the underlying storage (Postgres + Qdrant + Ollama embeddings) is reachable.
- `GET /connectors` - returns a JSON array of `{name, supported, reason?, sources}` entries, built from the connector registry. `git` MUST have `supported = true`. `confluence`, `custom-api`, and `web` MUST have `supported = false` with a `reason` naming the change that will implement them, and `sources = []`. `sources` lists the connector's configured sources with their status (see `Connector and source status`).
- `POST /run/git` - body `{"repo_url": <string>, "classification"?: <string>}`. MUST return `{run_id, status}` immediately and execute the git ingest in a background task using the same `pipeline_runner.run` code path as the CLI, which runs a one-off git source through the connector framework.
- `GET /runs/recent` - returns the most recent 100 runs as `[{run_id, connector, repo, source, trigger, started_at, finished_at, status, parents, chunks, tombstoned, error, classification, requested_by}]`, in-memory, including the runs the scheduler starts.

Run history MAY be in-memory only. Durability across container restarts is deferred to a follow-up change.

`classification` MUST default to `internal` and MUST match `public`, `internal` or `confidential:<domain>` where `<domain>` is lowercase letters, digits and hyphens; any other value MUST be rejected with `400`. Every parent and chunk entity created by the run MUST carry that classification in the catalogue and in the vector payload. The CLI MUST accept the same value through a `--classification` option.

In `oidc` mode, every endpoint except `/healthz` and `/readyz` MUST require a valid access token, `GET /connectors` and `GET /runs/recent` MUST be authorized as `ingestion.read`, and `POST /run/git` MUST be authorized as `ingestion.run` through the shared OPA client, with denials recorded in `opencg.access_audit_log`. `requested_by` MUST be the authenticated principal (the stub principal in `none` mode).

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
- **AND** the final entry carries the populated `parents` and `chunks` counts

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

The config loader MUST reject a source with a `classification` or map value that is not `public`, `internal` or `confidential:<domain>`, `every_minutes` below 5, or retry settings outside `1 <= max_attempts <= 10` and `1 <= initial_backoff_seconds <= max_backoff_seconds <= 86400`. The ingestion service, and the CLI's `source` command, MUST refuse to start, naming the source and field, on an unknown connector, invalid `options` or an unreferenced required secret.

#### Scenario: Unknown connector stops startup

- **WHEN** a source names `connector: gopher`
- **THEN** the ingestion service and `opencg-ingest source` fail to start with an error naming the source and `connector`

#### Scenario: Invalid options stop startup

- **WHEN** a git source has no `options.repo_url`
- **THEN** startup fails with an error naming the source and `options.repo_url`

#### Scenario: Invalid classification is rejected

- **WHEN** a source has `classification: Top Secret`, or a `classification_map` value `secret`
- **THEN** the configuration fails to load, naming the source

#### Scenario: Interval too short

- **WHEN** a source has `schedule.every_minutes: 1`
- **THEN** the configuration fails to load, naming the source and `every_minutes`

#### Scenario: Retry settings out of range

- **WHEN** a source has `retry: {max_attempts: 0}`, or `initial_backoff_seconds: 600` with `max_backoff_seconds: 60`
- **THEN** the configuration fails to load, naming the source and the retry field

#### Scenario: One-off git runs ignore the sources

- **WHEN** `ingestion.sources` names an unknown connector and the operator runs `opencg-ingest git <url>`
- **THEN** the one-off run proceeds as before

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

A missing secret MUST fail the run with an error naming the secret and its variable or path, never a value. Secret values MUST NOT reach Postgres, run records, logs, metrics, spans or any endpoint. Before an error is logged, stored or raised, every resolved value of four or more characters in it MUST become `***`. When the run resolved a secret, the raised error MUST NOT chain the original; the run span MUST NOT record the raw exception.

#### Scenario: Missing secret fails the run without a value

- **WHEN** a run starts and the referenced environment variable is unset
- **THEN** the run fails with an error naming the secret and the variable

#### Scenario: Secret in an error is redacted

- **WHEN** a connector raises an error whose message contains a resolved secret value
- **THEN** the stored `last_error`, the run record's `error` and the logged message contain `***` in its place and not the value
- **AND** the exception the caller receives has the redacted message and no `__cause__` or `__context__`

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

Each run of a configured source SHALL pass its stored cursor to `list_changes`. It MUST save the cursor the change set returns only when every changed item was inside the prefix and fetched without an error, every chunk was embedded without an error, the run was not truncated and the deletion pass committed; otherwise it MUST keep the previous cursor.

#### Scenario: Cursor advances after a clean run

- **WHEN** a configured source's run fetches every changed item and its change set returns cursor `c2`
- **THEN** `connector_state.cursor` for the source becomes `c2`
- **AND** the next run calls `list_changes("c2")`

#### Scenario: A failed item holds the cursor

- **WHEN** a run starts from cursor `c1` and fetching one changed item raises
- **THEN** the other items are ingested
- **AND** the stored cursor stays `c1`

#### Scenario: An item outside the prefix holds the cursor

- **WHEN** a run starts from cursor `c1` and its change set lists an item outside the connector's prefix
- **THEN** the item is not fetched and the stored cursor stays `c1`

#### Scenario: An embedding failure holds the cursor

- **WHEN** a run starts from cursor `c1` and the embedding call fails for one chunk
- **THEN** the run succeeds with `embed_errors = 1`
- **AND** the stored cursor stays `c1`

#### Scenario: A failed run holds the cursor

- **WHEN** a run starts from cursor `c1` and raises before it finishes
- **THEN** the stored cursor stays `c1`, `last_status` is `failed` and `consecutive_failures` increases by one

### Requirement: Settings changes force a full run

The settings fingerprint MUST cover the connector, options, classification settings, `force_text`, the embedding model and profile, and `retrieval.basics.document_profile`, and MUST NOT cover secrets, schedule or retry. When the stored fingerprint differs from the current one, the run MUST start with no cursor. The fingerprint MUST be saved only together with an advanced cursor, so a run that holds the cursor also keeps the old fingerprint.

#### Scenario: A classification change forces a full run

- **WHEN** a source's classification changes from `internal` to `confidential:legal` and its stored cursor is `c1`
- **THEN** the next run calls `list_changes(None)`
- **AND** every document it ingests has `classification = "confidential:legal"`

#### Scenario: A failed full run keeps the old fingerprint

- **WHEN** a run after a classification change fails part-way
- **THEN** the stored cursor and fingerprint are the old ones
- **AND** the next run again calls `list_changes(None)`

#### Scenario: A schedule change keeps the cursor

- **WHEN** only a source's `schedule.every_minutes` changes
- **THEN** the next run calls `list_changes` with the stored cursor

### Requirement: Classification per source

Every document a configured source ingests SHALL carry the source's `classification`, unless the source has a non-empty `classification_map` (an empty map counts as none). With a map, a document whose connector-supplied classification key is in the map MUST carry the mapped classification. The resolved classification MUST be written on the parent entity, every chunk entity and every vector payload.

#### Scenario: Source classification applies

- **WHEN** a source with `classification: confidential:hr` and no map ingests a document
- **THEN** the document, its chunks and their vector payloads have `classification = "confidential:hr"`

#### Scenario: Empty map counts as none

- **WHEN** a source has `classification: internal` and `classification_map: {}`
- **THEN** every document it ingests has `classification = "internal"`

#### Scenario: Mapped key

- **WHEN** a source has `classification_map: {finance: "confidential:finance"}` and a document's key is `finance`
- **THEN** the document and its chunks have `classification = "confidential:finance"`

### Requirement: Unmapped classification keys are skipped

When a source has a non-empty `classification_map`, a document whose classification key is missing from the map or `None` MUST NOT be ingested under any classification. It MUST be logged with its source URI and counted in `opencg_ingestion_skipped_total{reason="unmapped_classification"}`, and any live copy ingested earlier MUST be tombstoned through the audited path with `reason = unmapped_classification`.

#### Scenario: Unmapped key is skipped

- **WHEN** a source has a classification map and a document's key is not in it
- **THEN** no entity or vector is written for the document
- **AND** `opencg_ingestion_skipped_total{reason="unmapped_classification"}` increases by one

#### Scenario: A copy from before the map is withdrawn

- **WHEN** a document was ingested before its source had a map, and the new map doesn't cover its key
- **THEN** its live document and chunks are tombstoned, each with an audit row whose `reason` is `unmapped_classification`

### Requirement: Reported deletions are tombstoned

After a run ingests its changed items, the ingestion service SHALL tombstone every source URI in the change set's `deleted` list that is not also among its changed items: first the document's live chunks, then the document if live, each through `CatalogStore.tombstone`. A URI with no live catalogue row MUST be a no-op. The count MUST be reported as `tombstoned` in the run summary and run record, and counted in `opencg_ingestion_tombstoned_total{connector}`.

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

#### Scenario: Repeated deletion

- **WHEN** a URI whose document and chunks are already tombstoned is reported deleted again
- **THEN** no audit row is written and the run's `tombstoned` is 0

### Requirement: Deletion tombstones are audited and confined

Each tombstone from a reported deletion MUST insert one `opencg.access_audit_log` row in its transaction: `service = ingestion`, the configured `tenant`, `action = entity.tombstone`, `resource` = the entity ID, `decision = allow`, `reason = source_deleted`, `correlation_id` = the run ID, and the run's actor as principal, roles and auth method. A failed tombstone or audit insert MUST fail the run. A deleted URI outside the connector's prefix MUST fail the run before anything is tombstoned.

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

#### Scenario: A source whose state can't be saved

- **WHEN** a source's runs keep failing and its `connector_state` write fails each time
- **THEN** the scheduler starts it at most once every 60 seconds

#### Scenario: A run error does not stop the scheduler

- **WHEN** a scheduled run raises
- **THEN** the scheduler records the failure and keeps running the other sources

### Requirement: Retry with backoff

After a failed run with `n` consecutive failures and `n` below `max_attempts`, the source MUST be due after `min(initial_backoff_seconds × 2^(n−1), max_backoff_seconds) × j`, with `trigger = "retry"`, where `j` is between 0.5 and 1, derived from a hash of the tenant, source name, last run time and `n`. After `max_attempts` consecutive failures it MUST be due `every_minutes` after the last failure, as a `schedule` run not counted as a retry. A success MUST reset the count.

#### Scenario: A failure is retried with backoff

- **WHEN** a source with `initial_backoff_seconds: 60` and `max_attempts: 3` fails its first run
- **THEN** a retry with `trigger = "retry"` is due between 30 and 60 seconds after the failure
- **AND** `opencg_ingestion_retries_total` increases by one when it starts

#### Scenario: Backoff doubles and is capped

- **WHEN** the same source fails a second time
- **THEN** the next retry is due between 60 and 120 seconds later, and never later than `max_backoff_seconds`

#### Scenario: The retry time is stable

- **WHEN** the scheduler and `GET /connectors` compute a failed source's next run several times before it is due
- **THEN** they get the same time each time

#### Scenario: Retries exhausted

- **WHEN** a source has failed `max_attempts` times in a row
- **THEN** its next run is due `every_minutes` after the last failure
- **AND** its status is `failed`

### Requirement: Connector and source status

Each `GET /connectors` entry SHALL keep `name`, `supported` and `reason`, and carry `sources`: for each configured source of that connector, `name`, `classification`, `every_minutes` (or `null`), `status`, `last_run_at`, `last_status`, `last_error`, `next_run_at`, `error_count` (the consecutive failures) and `embed_errors` (the last run's failed embeddings). Deferred connectors MUST have an empty `sources` list. A source's options and secrets MUST NOT appear in the response.

#### Scenario: Source status listed

- **WHEN** a client with `ingestion.read` calls `GET /connectors` and the `handbook` git source last succeeded
- **THEN** the `git` entry's `sources` include `handbook` with `status = "scheduled"`, its `last_run_at`, `last_status = "succeeded"`, `error_count = 0` and a `next_run_at`

#### Scenario: No options in the response

- **WHEN** a git source's `options.repo_url` is `https://git.internal.example/handbook`
- **THEN** the `/connectors` response does not contain that URL

#### Scenario: A failed run's error doesn't expose the URL

- **WHEN** that source's clone fails with a git error whose text contains the URL
- **THEN** its `last_error` on `/connectors`, and the run's `error` on `/runs/recent`, show `<options.repo_url>` in place of the URL

#### Scenario: Embedding failures are shown

- **WHEN** a source's last run had two chunks whose embedding failed
- **THEN** its `/connectors` entry has `embed_errors = 2` and the run record has `embed_errors = 2`

#### Scenario: Deferred connectors have no sources

- **WHEN** a client calls `GET /connectors`
- **THEN** `confluence`, `custom-api` and `web` have `supported = false`, a `reason` and `sources = []`

### Requirement: Source errors don't expose options

Before an error of a configured source is stored, logged or returned, every string option value of four or more characters in it MUST be replaced with `<options.NAME>`. One-off runs MUST keep their messages as before.

#### Scenario: One-off error unchanged

- **WHEN** a one-off `POST /run/git` run fails to clone
- **THEN** its run record's `error` is the git error as before this change

### Requirement: Source status values

A source's `status` MUST be `running` while a run of it is in progress, `manual` when it has no schedule or the scheduler is disabled, `retrying` while a retry is pending, `failed` after `max_attempts` consecutive failures, and `scheduled` otherwise. When `connector_state` can't be read, `GET /connectors` MUST still return `200` with every source, its state fields (including `error_count`) `null`.

#### Scenario: Retrying source

- **WHEN** a source's last run failed and a retry is pending
- **THEN** its status is `retrying`, `error_count` is the number of consecutive failures and `last_error` is the redacted error

#### Scenario: Source without a schedule

- **WHEN** a source has no `schedule`
- **THEN** its status is `manual` and `next_run_at` is `null`

#### Scenario: State unavailable

- **WHEN** Postgres is unreachable and a client calls `GET /connectors`
- **THEN** the response is `200` and lists every configured source with `last_run_at`, `last_status`, `last_error`, `next_run_at` and `error_count` set to `null`

### Requirement: Run records name their source

Every `GET /runs/recent` entry SHALL carry `source` (the configured source's name, or `null` for a one-off run; a configured source's run has `repo = null`), `trigger` (`manual` for `POST /run/git`, `schedule` for a scheduled run, `retry` for a retry) and `tombstoned` (the entities the run tombstoned, or `null`). Runs the scheduler starts MUST be added to the run history with `requested_by = "opencg-scheduler"`.

#### Scenario: Scheduled run is listed

- **WHEN** the scheduler runs the `handbook` source
- **THEN** `GET /runs/recent` lists the run with `source = "handbook"`, `trigger = "schedule"`, `requested_by = "opencg-scheduler"` and the connector `git`

#### Scenario: One-off run is unchanged

- **WHEN** a client posts `POST /run/git`
- **THEN** its run has `source = null` and `trigger = "manual"`

### Requirement: Source runs are audited

Each scheduled run, and each `opencg-ingest source` run, MUST write one `ingestion.run` allow row to `opencg.access_audit_log` before it starts: `service = ingestion`, the configured `tenant`, `resource` = the source name, `correlation_id` = the run ID, the run's actor (`opencg-scheduler` with auth method `scheduler`, or `opencg-ingest` with `cli`), `reason` = `scheduled` or `cli`, and `NULL` policy columns. A failed audit insert MUST stop the run before it starts.

#### Scenario: Scheduled run is audited

- **WHEN** the scheduler starts a run of `handbook`
- **THEN** one `access_audit_log` row records `action = ingestion.run`, `decision = allow`, `principal = opencg-scheduler` and `resource = handbook`

#### Scenario: Audit failure stops a scheduled run

- **WHEN** the `ingestion.run` audit insert fails
- **THEN** the run does not start, and the scheduler records it as failed

### Requirement: Git connector on the framework

The git connector SHALL implement the interface as `GitConnector`, registered as `git`, with prefix `git://<repo-name>/`. With a cursor, `list_changes` MUST compare it to the remote `HEAD` SHA (`git ls-remote`) and, when they match, return an empty, incomplete change set with the same cursor without cloning. Otherwise it MUST clone and walk the repository with the existing `clone` and `walk_repo`, returning every walked document as a complete change set whose cursor is the cloned SHA.

#### Scenario: Unchanged repository is not cloned

- **WHEN** a configured git source's stored cursor equals the repository's current `HEAD` SHA
- **THEN** the run does not clone, ingests nothing, keeps the cursor and succeeds
- **AND** it opens no embedding or vector-store client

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
- **THEN** the parent and chunk entity IDs, source URIs, titles, classifications and vector payloads are identical, and the summary line has the same form

#### Scenario: Content titles follow the profile switch

- **WHEN** `retrieval.basics.document_profile` is false and a one-off git run ingests a Markdown file with a front-matter title
- **THEN** the document is titled by its path, as before this change

#### Scenario: Health stays responsive during a clone

- **WHEN** a run is cloning a repository in the ingestion service
- **THEN** `GET /healthz` still responds

### Requirement: Git source URLs are checked

A configured git source whose `repo_url` contains a password MUST fail the startup check. So MUST any two configured sources whose URI prefixes are equal or one starts with the other, such as two git sources whose URLs end in the same repository name, because they would share source URIs. Every run of a configured git source MUST pass its `repo_url` through `validate_repo_url` with `ingestion.git.allowed_hosts` and `local_roots` before running any git command (`ls-remote` or `clone`).

#### Scenario: Password in a source URL is rejected

- **WHEN** a git source has `repo_url: https://user:<token>@host/repo.git`, or `https://example.com/.git` (prefix `git:///`)
- **THEN** startup fails, naming the source and `repo_url`

#### Scenario: A scheduled clone is guarded like an HTTP one

- **WHEN** a configured git source's `repo_url` resolves to a private address and its host is not in `ingestion.git.allowed_hosts`
- **THEN** the run fails before any git command runs, with the URL guard's reason

#### Scenario: An unchanged poll is guarded too

- **WHEN** a configured git source's cursor equals `HEAD` and its host now resolves to a private address not in `ingestion.git.allowed_hosts`
- **THEN** the run fails before `git ls-remote` runs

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

The ingestion package SHALL provide `opencg_ingestion.connectors.testing` with an in-memory `FixtureConnector`, a fixture git repository builder and `check_connector_contract(connector, tenant=...)`. It MUST fail on duplicate or out-of-prefix URIs from `discover`, an incomplete `list_changes(None)`, changes reported again for a non-null cursor it returned, or a fetched document with the wrong `source_uri`, `entity_id`, `source` or `content_hash`. Every connector's tests MUST call it.

#### Scenario: A correct connector passes

- **WHEN** `check_connector_contract` runs on a correctly configured `FixtureConnector`
- **THEN** the check passes

#### Scenario: A connector without an incremental API passes

- **WHEN** a connector implements only `discover` and `fetch`, so `list_changes` returns full listings with no cursor
- **THEN** the check passes

#### Scenario: A broken connector fails the contract

- **WHEN** `check_connector_contract` runs on a fixture connector whose `fetch` returns a document with a different `source_uri` from its ref
- **THEN** the check fails naming the URI
