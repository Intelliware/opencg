## MODIFIED Requirements

### Requirement: Admin list query

The catalog store SHALL expose a function callable from the pipeline that lists entities with filters `(tenant, source?, classification?, freshness_state?)` and the caller's entitled classifications, sorted by `updated_at DESC, entity_id`, paginated by `(limit, offset)`. Only rows whose classification is in the entitled set are eligible. It MUST also return a `total` count of eligible rows for the same filters; a second SELECT count is acceptable.

#### Scenario: List with all filters

- **WHEN** the pipeline calls the list function with `tenant="default", source="git", classification="internal", freshness_state="fresh", classifications={"public","internal"}, limit=50, offset=0`
- **THEN** the function returns an ordered slice of rows plus a `total` matching the count of rows satisfying the same filters

#### Scenario: List without filters

- **WHEN** the pipeline calls the list function with only `tenant`, the entitled classifications and pagination
- **THEN** every entity for the tenant whose classification is in the set is eligible
- **AND** results are ordered by `updated_at DESC, entity_id`

#### Scenario: Hidden classifications are not eligible

- **WHEN** the 60 newest entities are `confidential:compliance` and the list function is called with `classifications={"public","internal"}, limit=50, offset=0`
- **THEN** it returns the 50 newest `public` or `internal` rows
- **AND** `total` counts only `public` and `internal` rows

#### Scenario: Equal timestamps page stably

- **WHEN** 120 eligible rows share one `updated_at` and the pipeline reads them with `limit=50` at offsets 0, 50 and 100
- **THEN** the three pages together return each of the 120 rows exactly once

## ADDED Requirements

### Requirement: Entity counts per source

The catalog store SHALL expose a function that returns, for a tenant and a set of entitled classifications, the number of entities per source whose classification is in the set, in one query. It MUST count the same rows as the admin list query with no filters, tombstoned rows included.

#### Scenario: Counts cover the whole visible catalogue

- **WHEN** a tenant has 5,600 `public` or `internal` entities and 2,040 confidential ones, all from source `git`, and the function is called with `{"public","internal"}`
- **THEN** it returns one row, `git` with count 5,600
