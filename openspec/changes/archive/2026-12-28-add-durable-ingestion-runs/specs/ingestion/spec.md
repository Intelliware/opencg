## MODIFIED Requirements

### Requirement: Ingestion HTTP surface

The ingestion service SHALL expose the following HTTP endpoints on port `8100`:

- `GET /healthz` - liveness, returns `{"status":"ok"}`.
- `GET /readyz` - readiness; returns `200` once the underlying storage (Postgres + Qdrant + Ollama embeddings) is reachable.
- `GET /connectors` - returns a JSON array of `{name, supported, reason?, sources}` entries, built from the connector registry. `git`, `custom-api` and `web` MUST have `supported = true`. `confluence` MUST have `supported = false` with a `reason` naming the change that will implement them, and `sources = []`. `sources` lists the connector's configured sources with their status (see `Connector and source status`).
- `POST /run/git` - body `{"repo_url": <string>, "classification"?: <string>}`. MUST return `{run_id, status}` immediately and execute the git ingest in a background task in the caller's tenant using the same `pipeline_runner.run` code path as the CLI, which runs a one-off git source through the connector framework.
- `GET /runs/recent` - returns the caller's tenant's 100 most recent runs, newest first, as `[{run_id, connector, repo, source, trigger, started_at, finished_at, status, parents, chunks, tombstoned, embed_errors, error, classification, requested_by}]`, read from the durable run history, including the runs the scheduler starts. It MUST NOT return another tenant's runs. `tombstoned` MUST be the number of entities the run's removal sweep tombstoned, and null until the run succeeds or when the sweep was skipped.
- `GET /runs` - the paged run history (see `Paged run history`).

`classification` MUST default to `internal` and MUST match `public`, `internal` or `confidential:<domain>` where `<domain>` is lowercase letters, digits and hyphens; any other value MUST be rejected with `400`. Every parent and chunk entity created by the run MUST carry that classification in the catalogue and in the vector payload. The CLI MUST accept the same value through a `--classification` option.

In `oidc` mode, every endpoint except `/healthz` and `/readyz` MUST require a valid access token, `GET /connectors`, `GET /runs/recent` and `GET /runs` MUST be authorized as `ingestion.read`, and `POST /run/git` MUST be authorized as `ingestion.run` through the shared OPA client, with denials recorded in `opencg.access_audit_log`. `requested_by` MUST be the authenticated principal (the stub principal in `none` mode). The run's removal-sweep audit rows MUST carry that principal, its roles and its authentication method.

#### Scenario: Health endpoints

- **WHEN** the ingestion service is up
- **THEN** `GET /healthz` returns `200` with `{"status":"ok"}`
- **AND** `GET /readyz` returns `200` only when the storage backends are reachable

#### Scenario: Connectors enumeration

- **WHEN** a client calls `GET /connectors`
- **THEN** the response contains `git`, `custom-api` and `web` with `supported = true` and a `sources` list
- **AND** the response contains `confluence` with `supported = false`, a `reason` field and `sources = []`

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

#### Scenario: Run lands in the caller's tenant

- **WHEN** an `acme` admin posts `{"repo_url": "<fixture>"}` to `POST /run/git`
- **THEN** every catalogue row, vector payload, concept and edge written by the run carries tenant `acme`

#### Scenario: Run history is scoped to the caller's tenant

- **WHEN** `acme` triggers a run and a `default` caller calls `GET /runs/recent`
- **THEN** the `acme` run does not appear in the `default` caller's response

## ADDED Requirements

### Requirement: Run history is stored in Postgres

The ingestion service SHALL store every run it records, one-off and scheduled, as a row of `opencg.ingestion_run` keyed by `run_id` and scoped to the configured tenant, and SHALL update that row in place as the run's status and counts change. Run history MUST survive a restart of the ingestion service or of Postgres. The table MUST be created by a re-runnable init script.

#### Scenario: History survives a restart

- **WHEN** a `POST /run/git` run reaches `succeeded` and the ingestion service is then restarted
- **THEN** `GET /runs/recent` after the restart still lists that run with its `status`, `parents` and `chunks`

#### Scenario: Scheduled run is stored

- **WHEN** the scheduler runs the `handbook` source
- **THEN** an `opencg.ingestion_run` row exists with `source = 'handbook'`, `trigger = 'schedule'` and `requested_by = 'opencg-scheduler'`

#### Scenario: Reads are scoped to the tenant

- **WHEN** `opencg.ingestion_run` holds rows for tenants `default` and `other` and the service runs as tenant `default`
- **THEN** `GET /runs/recent` and `GET /runs` return only the `default` rows

### Requirement: A run is never started without a record

The ingestion service MUST create a run's record before it starts the run. If the record can't be created, `POST /run/git` SHALL return `503` and start nothing, and the scheduler SHALL skip that tick for the source. Failing to update a record after the run started MUST NOT fail the run; it SHALL be logged with the run ID and counted in `opencg_ingestion_run_record_errors_total{op}`.

#### Scenario: Postgres unavailable at submission

- **WHEN** inserting the run record fails and a client posts `POST /run/git`
- **THEN** the ingestion service answers `503`, no ingest starts, and `opencg_ingestion_run_record_errors_total{op="add"}` increases by one
- **AND** the pipeline's `POST /ingestion/git/run` answers `503`, not `502`

#### Scenario: Update failure doesn't fail the ingest

- **WHEN** the run record's update to `succeeded` fails after the catalogue writes committed
- **THEN** the ingested entities stay in the catalogue and `opencg_ingestion_run_record_errors_total{op="update"}` increases by one

#### Scenario: Restart after a failed final update

- **WHEN** a source run's update to `succeeded` failed and the ingestion service then restarts
- **THEN** the run's row is `interrupted` with an `error` saying no terminal status was recorded
- **AND** its entities remain in the catalogue and the source's `connector_state` still records the run as succeeded

### Requirement: Interrupted runs are marked at startup

On startup, before it accepts requests or starts the scheduler, the ingestion service SHALL attempt to set every `queued` or `running` run of its tenant to `interrupted`, with a `finished_at` and an `error` saying no terminal status was recorded. It SHALL count them per connector in `opencg_ingestion_runs_total{connector,status="interrupted"}` and MUST NOT change `opencg.connector_state`. A failed attempt MUST NOT stop startup.

#### Scenario: Run cut short by a restart

- **WHEN** the ingestion service stops while a run is `running` and then starts again
- **THEN** `GET /runs/recent` shows that run with `status = interrupted`, a `finished_at` and a non-empty `error`
- **AND** the source's `connector_state` row is unchanged

#### Scenario: Recovery fails at startup

- **WHEN** the recovery update fails at startup
- **THEN** the failure is logged, `opencg_ingestion_run_record_errors_total{op="recover"}` increases by one and the service still starts
- **AND** the `queued` and `running` rows are unchanged until a later startup's recovery succeeds

#### Scenario: Finished runs are left alone

- **WHEN** the service starts and its history holds `succeeded` and `failed` runs
- **THEN** those runs keep their status, `finished_at` and `error`

### Requirement: Run history retention

The ingestion service SHALL delete its tenant's runs that started more than `ingestion.runs.retention_days` days ago (default `90`, allowed `1` to `3650`) and are in a terminal status, at startup and after each run finishes. It MUST NOT delete a `queued` or `running` run. A failed prune MUST be logged and counted with `op="prune"` and MUST NOT fail a run.

#### Scenario: Old runs are pruned

- **WHEN** `retention_days = 30` and a `succeeded` run started 31 days ago
- **THEN** after the next run finishes, that run is no longer in `opencg.ingestion_run`

#### Scenario: Active runs are kept

- **WHEN** a run started 31 days ago is still `running` and `retention_days = 30`
- **THEN** a prune leaves it in place

#### Scenario: Out-of-range retention is refused

- **WHEN** `ingestion.runs.retention_days` is `0`
- **THEN** loading the configuration fails with an error naming `ingestion.runs.retention_days`

### Requirement: Paged run history

`GET /runs` SHALL return `{runs, next_before}` with the tenant's runs newest first by `started_at` then `run_id`. It SHALL accept `limit` (1 to 200, default 50), `before` (the cursor from a previous `next_before`), `source` and `status`. `next_before` MUST be `null` when no older run matches. A malformed `before`, an unknown `status` or an out-of-range `limit` MUST return `400`.

#### Scenario: Paging back through history

- **WHEN** the tenant has 120 runs and a client calls `GET /runs?limit=50`, then follows `next_before` twice
- **THEN** the three pages hold 50, 50 and 20 runs with no run repeated or skipped, and the last page has `next_before = null`

#### Scenario: Stable while new runs arrive

- **WHEN** a new run starts between a client's first and second page requests
- **THEN** the second page neither repeats a run from the first page nor includes the new run

#### Scenario: Filter by source and status

- **WHEN** a client calls `GET /runs?source=handbook&status=failed`
- **THEN** every returned run has `source = "handbook"` and `status = "failed"`

#### Scenario: Bad cursor

- **WHEN** a client calls `GET /runs?before=not-a-cursor`
- **THEN** the response is `400`

### Requirement: Run history through the pipeline

The pipeline SHALL proxy `GET /ingestion/runs` to the ingestion service's `GET /runs`, passing the query string through, and SHALL authorize it as `ingestion.read`.

#### Scenario: Reader sees history

- **WHEN** in `oidc` mode a principal allowed `ingestion.read` calls `GET /ingestion/runs?limit=10` on the pipeline
- **THEN** the response is the ingestion service's page of at most 10 runs

#### Scenario: Unauthorized caller

- **WHEN** in `oidc` mode a principal without `ingestion.read` calls `GET /ingestion/runs`
- **THEN** the response is `403` and an `access_audit_log` row records the denial
