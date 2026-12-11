## ADDED Requirements

### Requirement: Usage score schedule

The enrichment worker SHALL register a `usage-score` schedule (default every 15 minutes) that, per tenant, replaces `opencg.usage_score` in one transaction. It MUST count only each principal's latest rating per entity within `window_days`, at the entity's current content hash, and only live entities.

#### Scenario: Re-rating counts once

- **WHEN** one principal rates an entity `useful` three times and the job runs
- **THEN** the entity's rater count includes that principal once

#### Scenario: Edited content starts afresh

- **WHEN** an entity was rated at content hash `h1` and is re-ingested with hash `h2`
- **THEN** the next run counts none of the ratings made at `h1`

### Requirement: Usage score formula and rater floor

For an entity with `n` distinct raters, the score SHALL be `(Σ values + 0.5 × 5) / (n + 5)` with `useful` = 1, `partially_useful` = 0.5 and `not_useful` = 0. An entity with fewer than `min_raters` (default 3) raters, or tombstoned, MUST have no `usage_score` row.

#### Scenario: Too few raters

- **WHEN** two principals rate an entity `useful` and the job runs with `min_raters = 3`
- **THEN** the entity has no `usage_score` row

#### Scenario: Three unanimous raters

- **WHEN** three principals rate an entity `useful` and the job runs
- **THEN** its score is 5.5 / 8 = 0.6875 and `raters` is 3

### Requirement: Usage score job failures

A failed run MUST leave the previous `usage_score` rows in place, record the schedule's failure in `opencg.enrichment_schedule` and increment `opencg_enrichment_jobs_total{job="usage_score",outcome="error"}`.

#### Scenario: Database error mid-run

- **WHEN** the job's insert fails partway through a tenant
- **THEN** the transaction rolls back and the tenant's earlier scores are unchanged
