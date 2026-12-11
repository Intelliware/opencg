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

The pipeline's and the ingestion service's `/readyz` SHALL respond `503` when `opencg.entity.description` is missing, naming `opencg.entity.description` and `095_entity_description.sql`.

#### Scenario: Unapplied description script

- **WHEN** an existing volume lacks `opencg.entity.description`
- **THEN** the pipeline's `/readyz` responds `503` naming `opencg.entity.description` and `095_entity_description.sql`
