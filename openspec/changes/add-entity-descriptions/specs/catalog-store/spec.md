## ADDED Requirements

### Requirement: Entity description column

`opencg.entity` SHALL have a nullable `description TEXT` column, added by the re-runnable init script `infra/postgres/init/095_entity_description.sql` (`ADD COLUMN IF NOT EXISTS`). The column MUST have no default and no index. Existing volumes SHALL apply the script with `make db-apply SQL=095_entity_description.sql`.

#### Scenario: Script is re-runnable

- **WHEN** `make db-apply SQL=095_entity_description.sql` runs twice on an existing volume
- **THEN** both runs succeed
- **AND** `opencg.entity` has exactly one `description` column

#### Scenario: New volume

- **WHEN** Postgres starts on a new volume
- **THEN** `opencg.entity.description` exists after the init scripts run

### Requirement: Upsert writes description and owner

The catalogue store's entity upsert SHALL write `description` and `owner` on insert and overwrite both on conflict, as it does `title` and `metadata`. The admin list query SHALL return `description`, `owner` and `doc_type` (from `metadata.front_matter.doc_type`) without scanning `body`, and lineage references SHALL include each entity's `description`.

#### Scenario: Re-ingest refreshes the description

- **WHEN** a document is re-ingested after its front-matter `summary` changed
- **THEN** its row's `description` holds the new summary

#### Scenario: List returns the new fields

- **WHEN** the pipeline calls the admin list function
- **THEN** each row includes `description`, `owner` and `doc_type`, null when absent
