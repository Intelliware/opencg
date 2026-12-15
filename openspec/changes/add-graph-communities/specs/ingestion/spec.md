## ADDED Requirements

### Requirement: Scheduled community detection

The ingestion service SHALL run community detection every `graph.communities.every_minutes` minutes, first one interval after start-up, on the event loop with one dedicated database connection, running only the Louvain computation in a worker thread. A value of 0 or `enabled: false` MUST NOT start the schedule. Each run SHALL increment `opencg_community_runs_total{tenant,outcome}`.

#### Scenario: The schedule runs the job

- **WHEN** the ingestion service has run for one interval with the default configuration
- **THEN** a `community_run` row with `trigger = 'schedule'` exists and the runs counter has increased

#### Scenario: The schedule is off

- **WHEN** `OPENCG__GRAPH__COMMUNITIES__EVERY_MINUTES=0`
- **THEN** the service starts no community loop

#### Scenario: Detection doesn't block requests

- **WHEN** a scheduled run is in progress
- **THEN** `GET /healthz` on the ingestion service still answers within its usual time

### Requirement: Community job connection discipline

The job SHALL take its advisory lock, do every read and write, and release the lock on one dedicated connection on the event loop, unlocking in a `finally` before the connection returns to the pool. The worker thread MUST NOT use the connection pool.

#### Scenario: A failed run releases its lock

- **WHEN** a run fails after taking the advisory lock
- **THEN** the lock is released on the same connection, and the next trigger takes it

### Requirement: detect-communities CLI subcommand

The CLI SHALL provide `detect-communities [--force]`, which runs the job once with `trigger = 'cli'` and prints the run's status and operator counts. With `graph.communities.enabled` false it MUST exit non-zero with a clear message.

#### Scenario: A forced run

- **WHEN** an operator runs `detect-communities --force` on an unchanged graph
- **THEN** the run is recorded as `succeeded`, not `skipped`, and the command prints its status and community count

#### Scenario: Communities disabled

- **WHEN** `graph.communities.enabled` is false and an operator runs `detect-communities`
- **THEN** the command exits non-zero, says communities are disabled, and writes no run row
