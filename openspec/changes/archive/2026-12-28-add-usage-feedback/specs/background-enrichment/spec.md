## ADDED Requirements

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
