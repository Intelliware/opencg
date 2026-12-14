## ADDED Requirements

### Requirement: Append-only usage feedback log

The catalogue SHALL store feedback in `opencg.usage_feedback`, one row per rated entity, created by `infra/postgres/init/160_usage_feedback.sql`. Each row MUST record the tenant, principal, correlation ID, the audit row's ID and time, the entity ID, its content hash when rated, the rating, notes and channel. A trigger MUST refuse every `UPDATE` and `DELETE`.

#### Scenario: Feedback rows cannot be changed

- **WHEN** any role runs `UPDATE opencg.usage_feedback SET rating = 'useful'` or `DELETE FROM opencg.usage_feedback`
- **THEN** the statement fails and no row changes

#### Scenario: Re-rating adds a row

- **WHEN** a principal rates an entity `not_useful` and later rates it `useful` from another retrieval
- **THEN** both rows exist, and the later one is the principal's current rating

### Requirement: Derived usage score table

The catalogue SHALL keep `opencg.usage_score (tenant, entity_id, score, raters, computed_at)` with primary key `(tenant, entity_id)`, rewritten by the usage score job. `score` MUST lie between 0 and 1, with 0.5 as neutral. The pipeline's schema check MUST name both tables, so `/readyz` fails on a volume missing the script.

#### Scenario: Readiness without the script

- **WHEN** the pipeline starts against a volume where `160_usage_feedback.sql` was never applied
- **THEN** `GET /readyz` reports the missing tables and is not ready
