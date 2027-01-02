# background-enrichment Specification

## Purpose
Keep the catalogue and the knowledge graph fresh between ingests: a separate enrichment worker reads ingest events from a Valkey stream, marks documents stale when they are not re-verified in time, optionally asks the chat model for relationships across the sections of a changed document as candidate edges, and turns usage feedback into a per-document usage score, all without slowing ingest down or failing it.

## Requirements

### Requirement: Enrichment worker service

The system SHALL run an `enrichment-worker` compose service that starts `opencg-ingest worker` from the ingestion image. The worker MUST serve `GET /healthz` (200 when Postgres and Valkey are reachable, 503 otherwise) and `GET /metrics` on port 8190, published to the host on `127.0.0.1` only. When `enrichment.enabled` is false the worker MUST stay up and healthy but run no job.

#### Scenario: Worker reports health

- **WHEN** the stack is up and Postgres and Valkey are healthy
- **THEN** `GET /healthz` on the worker returns 200
- **AND** `GET /metrics` returns the `opencg_enrichment_jobs_total` family

#### Scenario: Valkey unavailable

- **WHEN** Valkey stops responding
- **THEN** `GET /healthz` returns 503
- **AND** the worker process keeps running and resumes consuming when Valkey returns

#### Scenario: Port is loopback only

- **WHEN** the stack is up
- **THEN** the worker's host port is bound to `127.0.0.1` and not to other interfaces

### Requirement: Stream consumers with at-least-once delivery

The worker runtime SHALL let code register stream consumers as `(stream, group, handler, on_dead_letter)`. It MUST read through a Valkey consumer group, ack an entry only after its handler returns, and reclaim entries left pending longer than `enrichment.stream.visibility_timeout_seconds`.

#### Scenario: Handler succeeds

- **WHEN** an entry is delivered and its handler returns
- **THEN** the entry is acked
- **AND** `opencg_enrichment_jobs_total{job,outcome}` increments once

#### Scenario: Worker dies mid-job

- **WHEN** a worker reads an entry and exits before acking it
- **AND** the visibility timeout passes
- **THEN** a running worker reclaims the entry and runs its handler again

### Requirement: Retry limit for stream entries

An entry whose handler raises SHALL be left pending for redelivery. After `enrichment.stream.max_attempts` deliveries without success, the runtime MUST ack it and call the consumer's `on_dead_letter` with the entry, the last error and the attempt count. The runtime MUST NOT write job state itself; the callback records the failure.

#### Scenario: Poison entry stops retrying

- **WHEN** a handler raises on every delivery of one entry and `max_attempts` is 3
- **THEN** the handler runs exactly three times for that entry
- **AND** the entry is acked after the third failure
- **AND** `on_dead_letter` is called once with `attempts = 3`
- **AND** for the ingest-events consumer, the job-state row for that document has `status = 'failed'` and `attempts = 3`

### Requirement: Interval schedules run once across workers

The runtime SHALL let code register schedules as `(name, interval, handler)`. A schedule MUST run only when its last start in `opencg.enrichment_schedule` is at least one interval old, and only while its worker holds the Valkey lock for that name. Start, finish, status and error MUST be recorded in that table.

#### Scenario: Two workers, one run

- **WHEN** two worker replicas find the freshness schedule due at the same time
- **THEN** exactly one of them runs it
- **AND** one `enrichment_schedule` row records the run's start and finish

#### Scenario: Restart does not re-run early

- **WHEN** the hourly freshness schedule finished ten minutes ago and the worker restarts
- **THEN** the schedule does not run again until an hour after its last start

### Requirement: Idempotent jobs through job state

Every enrichment job handler SHALL compare the document's current `content_hash` and the job's version with its `opencg.enrichment_job_state` row before doing work. When both match a row with status `ok` or `skipped`, the handler MUST do nothing and count the outcome as `skipped`.

#### Scenario: Duplicate event is skipped

- **WHEN** the same `document_updated` event is delivered twice for an unchanged document
- **THEN** the second delivery makes no model call and writes no graph row
- **AND** `opencg_enrichment_jobs_total{job="relationship_inference",outcome="skipped"}` increments

### Requirement: Freshness sweep

A `freshness_sweep` schedule, every `enrichment.freshness.interval_minutes` (default 60), SHALL set `freshness_state = 'stale'` on live entities whose `last_verified_at` is older than their source's threshold, and `'fresh'` on live `stale` entities verified within it. The threshold is `per_source[source]`, else `stale_after_days` (default 30). It MUST NOT change tombstoned rows or `unknown` rows.

#### Scenario: Old row goes stale

- **WHEN** a live entity from source `git` has `last_verified_at` 45 days ago and no `git` override is set
- **THEN** after the next sweep its `freshness_state` is `stale`
- **AND** `opencg_freshness_transitions_total{to_state="stale"}` increases by the number of rows changed

#### Scenario: Re-verified row returns to fresh

- **WHEN** an entity marked `stale` is re-ingested, which sets `last_verified_at` to now
- **THEN** it is `fresh` immediately after the ingest, and stays `fresh` after the next sweep

#### Scenario: Per-source threshold

- **WHEN** `per_source` sets `git: 14` and a git entity was last verified 20 days ago
- **THEN** the sweep marks it `stale`

#### Scenario: Tombstoned rows are untouched

- **WHEN** a tombstoned entity has `last_verified_at` a year ago
- **THEN** the sweep leaves its `freshness_state` unchanged

### Requirement: Change-driven relationship inference

The worker SHALL always register a consumer on `opencg:enrichment:ingest-events`, whatever `enrichment.inference.enabled` says. When inference is enabled, it MUST run the `relationship_inference` job for the entity of each `document_created` or `document_updated` event. When it is disabled, the consumer MUST ack these events without a model call or job-state write.

#### Scenario: Changed document is inferred

- **WHEN** inference is enabled and a `document_updated` event arrives for a document whose chunks produced concepts in two different chunks
- **THEN** the job calls the chat model once for that document
- **AND** its job-state row records the document's current `content_hash` with `status = 'ok'`

#### Scenario: Inference disabled

- **WHEN** inference is disabled and a `document_created` event arrives
- **THEN** the event is acked
- **AND** no chat call is made and no job-state row is written

### Requirement: Scheduled inference over recent documents

When inference is enabled, a `relationship_inference_recent` schedule SHALL run every `interval_hours` (default 24). It MUST select live parent documents updated within `recent_hours` (default 48) that lack an `ok` or `skipped` job-state row at their current hash and version, oldest first, at most `max_documents_per_run` (default 200), and run the job on each.

#### Scenario: Lost event is recovered

- **WHEN** a document changed yesterday but its event was never published
- **THEN** the next scheduled run infers that document

#### Scenario: Run is capped

- **WHEN** 350 documents qualify and `max_documents_per_run` is 200
- **THEN** the run processes the 200 least recently updated
- **AND** the rest qualify for the next run

### Requirement: Inference is best-effort

On a timeout, provider error or unparseable reply, `relationship_inference` SHALL write no graph rows and raise. The stream retries it, then its dead-letter callback records the failure; the scheduled loop catches it per document and records it. Both MUST use one helper that writes `status = 'failed'`, increments `opencg_enrichment_errors_total{job,reason}` once per failed document and logs the entity ID. Nothing MUST stop the worker or an ingest.

#### Scenario: Model unreachable during a scheduled run

- **WHEN** the chat endpoint times out for one of ten documents in a scheduled run
- **THEN** the other nine are processed
- **AND** the failed document has a `failed` job-state row and no new edges
- **AND** the schedule's row records status `ok` with one error counted

#### Scenario: Stream failure is counted once

- **WHEN** the chat endpoint times out on all three deliveries of one `document_updated` event
- **THEN** no graph rows are written
- **AND** `opencg_enrichment_errors_total{job="relationship_inference"}` increases by exactly one

### Requirement: Inference token accounting

Every chat call made by `relationship_inference` SHALL run inside a span carrying `tokens_in`, `tokens_out`, the model and the provider, and MUST increment `opencg_tokens_total{stage="relationship_inference",model,provider,tenant,direction}` through `record_stage_tokens`, including calls whose reply is later rejected.

#### Scenario: Tokens are counted

- **WHEN** one inference call reports 1,200 input and 150 output tokens
- **THEN** `opencg_tokens_total{stage="relationship_inference",direction="in"}` increases by 1,200 and `direction="out"` by 150
- **AND** the job's span carries `tokens_in = 1200` and `tokens_out = 150`

### Requirement: Enrichment metrics

The shared metrics module SHALL define `opencg_enrichment_events_total{event,outcome}`, `opencg_enrichment_jobs_total{job,outcome}`, `opencg_enrichment_errors_total{job,reason}`, `opencg_enrichment_job_duration_seconds{job}` and `opencg_freshness_transitions_total{to_state}`, all counters or histograms. The observability overlay's Prometheus MUST scrape the worker.

#### Scenario: Metric names come from the shared module

- **WHEN** `make check-dashboards` runs
- **THEN** every `opencg_enrichment_*` and `opencg_freshness_*` name is found in `opencg_shared.metrics`

### Requirement: Usage score schedule

The enrichment worker SHALL register a `usage-score` schedule (default every 15 minutes) that, for every tenant with `usage_feedback` or `usage_score` rows, deletes then inserts that tenant's `opencg.usage_score` rows in one transaction. It MUST count only each principal's latest rating per entity within `window_days`, at the entity's current content hash, and only live entities.

#### Scenario: Re-rating counts once

- **WHEN** one principal rates an entity `useful` three times and the job runs
- **THEN** the entity's rater count includes that principal once

#### Scenario: Edited content starts afresh

- **WHEN** an entity was rated at content hash `h1` and is re-ingested with hash `h2`
- **THEN** the next run counts none of the ratings made at `h1`

#### Scenario: Out-of-window and old-hash ratings leave no row

- **WHEN** an entity's only ratings are three older than `window_days`, or three at a content hash that is no longer current, and the job runs
- **THEN** the entity has no `usage_score` row, even if it had one before

### Requirement: Usage score formula and rater floor

For an entity with `n` distinct raters, the score SHALL be `(Σ values + 0.5 × 5) / (n + 5)` with `useful` = 1, `partially_useful` = 0.5 and `not_useful` = 0. An entity with fewer than `min_raters` (default 3) raters, or tombstoned, MUST have no `usage_score` row.

#### Scenario: Too few raters

- **WHEN** two principals rate an entity `useful` and the job runs with `min_raters = 3`
- **THEN** the entity has no `usage_score` row

#### Scenario: Three unanimous raters

- **WHEN** three principals rate an entity `useful` and the job runs
- **THEN** its score is 5.5 / 8 = 0.6875 and `raters` is 3

### Requirement: Usage score job failures

A failed run MUST leave the previous `usage_score` rows in place. The handler MUST raise so that the runtime records the run's failed status and error in `opencg.enrichment_schedule`; it MUST NOT call the per-document `state.record_failure`.

#### Scenario: Database error mid-run

- **WHEN** the job's insert fails partway through a tenant
- **THEN** the transaction rolls back and the tenant's earlier scores are unchanged
