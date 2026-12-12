## ADDED Requirements

### Requirement: Source status on the ingestion page

Each connector card on `/ingestion` SHALL list the connector's configured sources from `GET /ingestion/connectors`, each with its name, a status badge, its last run time and status, its next run time, and, when its error count is above zero, the count with the last error as a tooltip. A connector with no sources MUST render as before. `ConnectorCard` MUST keep a `*.stories.tsx` neighbour with stories for healthy, retrying and failed sources.

#### Scenario: Sources shown on the card

- **WHEN** `/ingestion` renders and the git connector has a `handbook` source with `status = "scheduled"` and a `next_run_at`
- **THEN** the git card lists `handbook` with a `scheduled` badge and its next run time

#### Scenario: Failing source shows its errors

- **WHEN** a source has `status = "failed"`, `error_count = 3` and a `last_error`
- **THEN** its row shows a `failed` badge and `3 errors`, with the last error as the tooltip

#### Scenario: Connector without sources

- **WHEN** a connector has `sources = []`
- **THEN** its card shows its name, its supported or deferred badge and its reason or last-run summary, as before

### Requirement: Scheduled runs in the recent-runs list

A run in the `/ingestion` recent-runs list that has no repository MUST show its source name where the repository would be.

#### Scenario: Scheduled run without a repository

- **WHEN** the recent-runs list contains a run with `source = "handbook"` and no `repo`
- **THEN** its row shows `handbook` where the repository would be
