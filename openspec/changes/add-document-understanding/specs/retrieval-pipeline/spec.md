## ADDED Requirements

### Requirement: Rating an understanding

`POST /entities/{entity_id}/understanding/rating` SHALL record the caller's rating of the document's current understanding, with `score` an integer from 1 to 5 and an optional `comment` of at most 500 characters, and SHALL return the updated `quality_score`, `quality_rating_count` and `my_rating`. The route MUST be authorised as the action `entity.rate`, granted to `reader` and `admin`, and MUST apply the entity's entitlement, returning 404 for an entity the caller may not see. Any other key or value MUST be rejected with 422 `invalid_arguments`. A document with no understanding MUST return 409 `no_understanding`, a chunk 409 `not_a_document`, and a tombstoned document 409 `tombstoned`.

#### Scenario: Reader rates

- **WHEN** a principal with roles `["reader"]` rates an internal document's understanding 4
- **THEN** the response has `my_rating.score = 4` and the updated `quality_score`
- **AND** `opencg_understanding_ratings_total{score="4"}` increases by 1

#### Scenario: Hidden document

- **WHEN** a principal without the `legal` role rates a `confidential:legal` document
- **THEN** the response is 404 and no rating is stored

#### Scenario: Invalid score

- **WHEN** the body is `{"score": 0}` or `{"score": 3, "stars": 3}`
- **THEN** the response is 422 with `code = "invalid_arguments"`

### Requirement: Understanding and quality on entity reads

`GET /entities/{id}` SHALL include `understanding`, `understanding_meta` (model, prompt version, generated time, `input_truncated`, `clipped`), `quality_score`, `quality_rating_count` and the caller's own `my_rating` on the current understanding, or null. `GET /entities` items SHALL include `quality_score` and `quality_rating_count`, and the list SHALL accept `sort=quality` (highest first, unrated last) and `quality_max`. Other users' ratings and comments MUST NOT be returned. All fields MUST follow the entity's existing entitlement.

#### Scenario: Detail with my rating

- **WHEN** a user who rated a document 3 opens `GET /entities/{id}`
- **THEN** the response has `my_rating.score = 3`, the `quality_score` and the count

#### Scenario: Sorted by quality

- **WHEN** a caller lists `GET /entities?sort=quality`
- **THEN** documents are ordered by `quality_score` descending with unrated documents last

#### Scenario: Low-quality filter

- **WHEN** a caller lists `GET /entities?quality_max=2.5`
- **THEN** only documents with a `quality_score` at or below 2.5 are returned

### Requirement: Readiness checks the understanding schema

The pipeline's and the ingestion service's `/readyz` SHALL respond `503` naming `097_document_understanding.sql` when `opencg.entity.understanding` or `opencg.understanding_rating` is missing.

#### Scenario: Unapplied script

- **WHEN** an existing volume lacks `opencg.understanding_rating`
- **THEN** `/readyz` responds `503` naming `097_document_understanding.sql`
