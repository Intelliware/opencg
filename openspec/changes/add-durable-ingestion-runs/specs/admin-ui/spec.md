## MODIFIED Requirements

### Requirement: Content ingestion control

The admin UI SHALL expose `/ingestion`. The page MUST list configured connectors with `name`, `supported`, `last_run_at`, `last_run_status`, `last_run_error` if any, and the durable run history (see `Run history on the ingestion page`) with `started_at`, `finished_at`, `status`, `parents`, `chunks`, and `error`. The page MUST include a "Run now" form for the git connector accepting a `repo_url` field, which POSTs `/ingestion/git/run` to the pipeline.

#### Scenario: Trigger a git ingest from the UI

- **WHEN** an operator submits `repo_url = https://github.com/<owner>/<repo>` in the Run-now form
- **THEN** the UI calls `POST /ingestion/git/run` and renders a row in the run history for the new run with `status = queued` or `status = running`
- **AND** the row updates to `succeeded` (with `parents` and `chunks` counts) or `failed` (with `error`) as the run completes

#### Scenario: Connector listing surfaces deferred connectors

- **WHEN** the page renders the connector list
- **THEN** the git, custom-api and web connectors appear with `supported = true`
- **AND** the deferred connector (`confluence`) appears with `supported = false` and its reason, naming the follow-up change, shown on the card

## ADDED Requirements

### Requirement: Run history on the ingestion page

`/ingestion` SHALL list runs from `GET /ingestion/runs`, newest first, 50 per page, with an "Older runs" link while `next_before` is not `null` and a "Newest" link when paged back. It SHALL offer a source filter (the configured sources) and a status filter, kept in the URL. It MUST NOT say that run history clears on restart.

#### Scenario: Paging back

- **WHEN** the tenant has 70 runs and an operator opens `/ingestion` and follows "Older runs"
- **THEN** the first view lists the 50 newest runs and the second lists the remaining 20 with no "Older runs" link

#### Scenario: Filtered view is linkable

- **WHEN** an operator filters by source `handbook` and status `failed`
- **THEN** the URL carries `source=handbook&status=failed` and opening it lists only that source's failed runs

#### Scenario: No in-memory notice

- **WHEN** `/ingestion` renders
- **THEN** the page doesn't say run history is in-memory or clears on restart

### Requirement: Interrupted runs are shown

A run with `status = interrupted` SHALL render with its own status badge, distinct from `failed`, and its `error` as the badge's tooltip. `IngestionRunRow` MUST keep a `*.stories.tsx` neighbour with an `Interrupted` story.

#### Scenario: Interrupted run row

- **WHEN** the history contains a run with `status = "interrupted"` and an `error`
- **THEN** its row shows an `interrupted` badge with the error as the tooltip
