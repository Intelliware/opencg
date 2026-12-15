## ADDED Requirements

### Requirement: Entity descriptions on entity reads

`GET /entities` items and `GET /entities/{id}` SHALL include `description`, `owner` and `doc_type`, each null when absent, and the detail's lineage `parent` and `children` SHALL include `description`. These fields MUST follow the entity's existing entitlement: an entity the caller may not see is neither listed nor returned, so its description is never sent. No new route or action is added.

#### Scenario: Entitled reader sees the description

- **WHEN** a caller allowed to read an internal document calls `GET /entities/{id}` for it
- **THEN** the response includes its `description`, `owner` and `doc_type`
- **AND** each lineage child includes its own `description`

#### Scenario: Hidden entity hides its description

- **WHEN** a principal with roles `["reader"]` calls `GET /entities/{id}` for a `confidential:legal` document that has a description
- **THEN** the response is `404`
- **AND** `GET /entities` does not list that document or its description

#### Scenario: Older rows

- **WHEN** an entity has no description yet because the backfill has not run
- **THEN** the endpoints return it with `description: null`

### Requirement: Readiness checks the description column

The pipeline's and the ingestion service's `/readyz` SHALL respond `503` when `opencg.entity.description` is missing, naming `opencg.entity.description` and `096_entity_description.sql`.

#### Scenario: Unapplied description script

- **WHEN** an existing volume lacks `opencg.entity.description`
- **THEN** the pipeline's `/readyz` responds `503` naming `opencg.entity.description` and `096_entity_description.sql`

### Requirement: Description edit route

`PATCH /entities/{entity_id}` SHALL set an entity's description to the given text, or reset it to `metadata.description_derived` when given `null`. Text MUST be trimmed and be 1 to 300 characters with no newline; any other value or key MUST be rejected with 422 `invalid_arguments`. The route MUST be authorised as the action `entity.edit`, granted to `admin` only, and MUST apply the entity's entitlement, returning 404 for an entity the caller may not see and 409 `tombstoned` for a tombstoned one. The response SHALL be the updated entity list item.

#### Scenario: Admin edits a description

- **WHEN** an admin sends `PATCH /entities/{id}` with `{"description": "Steps for reversing an NSF fee."}`
- **THEN** the response's `description` is that text
- **AND** `GET /entities/{id}` returns it with `metadata.description_source = "edited"`, `description_edited_by` and `description_edited_at`

#### Scenario: Reset to the derived text

- **WHEN** an admin sends `{"description": null}` for an edited entity
- **THEN** its `description` equals `metadata.description_derived` and `description_source` is the derived source again

#### Scenario: Reader cannot edit

- **WHEN** a principal with roles `["reader"]` sends the `PATCH`
- **THEN** the response is 403 from the `opencg.admin` policy and nothing changes

#### Scenario: Hidden entity

- **WHEN** an admin without the `legal` role sends the `PATCH` for a `confidential:legal` document
- **THEN** the response is 404 and nothing changes

#### Scenario: Invalid text

- **WHEN** the description is empty after trimming, longer than 300 characters, or contains a newline
- **THEN** the response is 422 with `code = "invalid_arguments"`
