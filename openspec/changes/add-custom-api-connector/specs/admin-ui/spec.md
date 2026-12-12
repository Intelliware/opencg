## MODIFIED Requirements

### Requirement: Content ingestion control

The admin UI SHALL expose `/ingestion`. The page MUST list configured connectors with `name`, `supported`, `last_run_at`, `last_run_status`, `last_run_error` if any, and recent runs (last 20) with `started_at`, `finished_at`, `status`, `parents`, `chunks`, and `error`. The page MUST include a "Run now" form for the git connector accepting a `repo_url` field, which POSTs `/ingestion/git/run` to the pipeline.

#### Scenario: Trigger a git ingest from the UI

- **WHEN** an operator submits `repo_url = https://github.com/<owner>/<repo>` in the Run-now form
- **THEN** the UI calls `POST /ingestion/git/run` and renders a row in the recent-runs list for the new run with `status = queued` or `status = running`
- **AND** the row updates to `succeeded` (with `parents` and `chunks` counts) or `failed` (with `error`) as the run completes

#### Scenario: Connector listing surfaces deferred connectors

- **WHEN** the page renders the connector list
- **THEN** the git and custom-api connectors appear with `supported = true`
- **AND** the deferred connectors (`confluence`, `web`) appear with `supported = false` and their reason, naming the follow-up change, shown on the card
