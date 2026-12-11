## ADDED Requirements

### Requirement: Entity description column

`opencg.entity` SHALL have a nullable `description TEXT` column, added by the re-runnable init script `infra/postgres/init/096_entity_description.sql` (`ADD COLUMN IF NOT EXISTS`). The column MUST have no default and no index. The same script SHALL create `opencg.entity_edit_log` (`CREATE TABLE IF NOT EXISTS`), append-only by trigger like `opencg.audit_log`. Existing volumes SHALL apply the script with `make db-apply SQL=096_entity_description.sql`.

#### Scenario: Script is re-runnable

- **WHEN** `make db-apply SQL=096_entity_description.sql` runs twice on an existing volume
- **THEN** both runs succeed
- **AND** `opencg.entity` has exactly one `description` column

#### Scenario: New volume

- **WHEN** Postgres starts on a new volume
- **THEN** `opencg.entity.description` exists after the init scripts run

### Requirement: Upsert writes description and owner

The catalogue store's entity upsert SHALL write `description` and `owner` on insert and overwrite both on conflict, as it does `title` and `metadata`, except that a row whose `metadata.description_source` is `edited` MUST keep its `description` and its edit metadata, while `metadata.description_derived` is refreshed. The admin list query SHALL return `description`, `owner` and `doc_type` (from `metadata.front_matter.doc_type`) without scanning `body`, and lineage references SHALL include each entity's `description`.

#### Scenario: Re-ingest refreshes the description

- **WHEN** a document is re-ingested after its front-matter `summary` changed
- **THEN** its row's `description` holds the new summary

#### Scenario: List returns the new fields

- **WHEN** the pipeline calls the admin list function
- **THEN** each row includes `description`, `owner` and `doc_type`, null when absent

#### Scenario: Re-ingest keeps an edited description

- **WHEN** an admin has edited a document's description and the document is re-ingested with a changed front-matter `summary`
- **THEN** its `description` is still the admin's text and `description_source` is still `edited`
- **AND** `metadata.description_derived` holds the new summary

### Requirement: Entity edit log

`opencg.entity_edit_log` SHALL record every description edit and reset, with tenant, entity ID, field, old value, new value, principal ID, correlation ID and time, in the same transaction as the entity update. `UPDATE` and `DELETE` on it MUST fail.

#### Scenario: Edit is logged

- **WHEN** an admin changes a description from "A" to "B"
- **THEN** one `entity_edit_log` row records field `description`, old value "A", new value "B" and the admin's principal ID

#### Scenario: Log is append-only

- **WHEN** any role runs `UPDATE` or `DELETE` on `opencg.entity_edit_log`
- **THEN** the statement fails
