## ADDED Requirements

### Requirement: Understanding and quality columns

`opencg.entity` SHALL have nullable `understanding TEXT`, `understanding_meta JSONB` and `quality_score NUMERIC(3,2)` columns and `quality_rating_count INTEGER NOT NULL DEFAULT 0`, added by the re-runnable init script `infra/postgres/init/097_document_understanding.sql`, which SHALL also index parent documents by tenant and quality score.

#### Scenario: Script is re-runnable

- **WHEN** `make db-apply SQL=097_document_understanding.sql` runs twice on an existing volume
- **THEN** both runs succeed and each column exists once

### Requirement: Understanding rating table

The same script SHALL create `opencg.understanding_rating` with tenant, entity ID, the SHA-256 of the rated understanding text, principal ID, a score from 1 to 5, an optional comment of at most 500 characters, correlation ID and time. `UPDATE` and `DELETE` on it MUST fail.

#### Scenario: Out-of-range score

- **WHEN** a row with score 6 is inserted
- **THEN** the insert fails

#### Scenario: Ratings are append-only

- **WHEN** any role runs `UPDATE` or `DELETE` on `opencg.understanding_rating`
- **THEN** the statement fails

### Requirement: Quality score maintained with each rating

Inserting a rating SHALL, in the same transaction and under a row lock on the entity, set the entity's `quality_score` to the mean of each principal's latest score for the entity's current understanding hash, rounded to two decimals, and `quality_rating_count` to the number of those principals. Storing an understanding whose hash differs from the current one SHALL recompute both from ratings of the new hash, giving `null` and 0 when there are none.

#### Scenario: Rating replaced

- **WHEN** one user rates a document 2 and later 4, and a second user rates it 5
- **THEN** its `quality_score` is 4.50 and `quality_rating_count` is 2
- **AND** all three rating rows remain in the table

#### Scenario: Regeneration resets the score

- **WHEN** a rated document's understanding is regenerated with different text
- **THEN** its `quality_score` is null and `quality_rating_count` is 0
- **AND** the earlier ratings remain in the table
