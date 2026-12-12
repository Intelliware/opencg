## ADDED Requirements

### Requirement: Entity reference lookup

The catalog store SHALL expose a function that, given a tenant and up to 200 entity IDs, returns compact references (`entity_id`, `title`, `description`, `source`, `source_uri`, `classification`, `updated_at`, `tombstoned_at`) for the IDs that exist in that tenant, tombstoned rows included, in one query. It MUST NOT read the body and MUST NOT query the database for an empty list.

#### Scenario: Lookup returns existing rows only

- **WHEN** the lookup is called with IDs `[A, B, C]`, where `B` is tombstoned and `C` does not exist
- **THEN** it returns references for `A` and `B`, with `B`'s `tombstoned_at` set
- **AND** a call with an empty list returns nothing without querying the database

#### Scenario: Another tenant's rows are not returned

- **WHEN** the lookup is called for tenant `acme` with the ID of an entity in tenant `default`
- **THEN** it returns nothing

## MODIFIED Requirements

### Requirement: Direct query

The catalog store SHALL accept structured filter queries from the admin UI via the pipeline's `GET /entities` endpoint and MUST evaluate them using existing indexes (`entity_classification_ix`, `entity_freshness_ix`, the `entity_source_uri_uq` covering source, and `entity_title_trgm_ix` for title search). No body-text scan is permitted for the admin list query.

#### Scenario: Admin list filters use indexed columns

- **WHEN** the pipeline queries the catalog with filters `(source, classification, freshness_state)` and pagination `(limit, offset)`
- **THEN** the query plan touches indexed columns only (`EXPLAIN` shows index scans, no sequential scan over `entity`)

#### Scenario: Title search uses the trigram index

- **WHEN** the pipeline queries the catalog with a title search of at least 3 characters on a catalogue large enough for the planner to prefer an index
- **THEN** `EXPLAIN` shows `entity_title_trgm_ix` and no scan of `body`

### Requirement: Admin list query

The catalog store SHALL expose a function callable from the pipeline that lists entities with filters `(tenant, source?, classification?, freshness_state?, title_contains?)`, sorted by `updated_at DESC`, paginated by `(limit, offset)`. `title_contains` MUST match case-insensitively with `%`, `_` and `\` taken literally. Each row MUST include `parent_entity_id`, the parent's title and `heading_path`. It MUST also return a `total` count for the same filter set, in one or two queries.

#### Scenario: List with all filters

- **WHEN** the pipeline calls the list function with `tenant="default", source="git", classification="internal", freshness_state="fresh", limit=50, offset=0`
- **THEN** the function returns an ordered slice of rows plus a `total` matching the count of rows satisfying the same filters

#### Scenario: List without filters

- **WHEN** the pipeline calls the list function with only `tenant` and pagination
- **THEN** all entities for the tenant are eligible
- **AND** results are ordered by `updated_at DESC`

#### Scenario: List by title

- **WHEN** the pipeline calls the list function with `title_contains="Fee_"`
- **THEN** only rows whose title contains `fee_` in any case are returned, `_` matching only an underscore, and `total` counts the same rows
