## ADDED Requirements

### Requirement: Upsert reports the previous content hash

`CatalogStore.insert_entity`, an upsert, SHALL return an `EntityWrite` whose `previous_hash` is the row's `content_hash` as it was before the write, or null when the row is new, read under the same row lock as the upsert, and whose `changed` says whether content or classification changed. Callers MUST be able to tell a new, changed and unchanged document apart without a second query.

#### Scenario: Three cases

- **WHEN** an entity is upserted for the first time, then again with the same body, then with a new body
- **THEN** the calls report `previous_hash` as null, the original hash, and the original hash respectively

### Requirement: Freshness transitions

`freshness_state` SHALL take the values `fresh`, `stale` and `unknown`. Ingest upserts MUST set `fresh` and `last_verified_at = now()`. Only the freshness sweep MUST move a live row between `fresh` and `stale`, in one statement per direction, returning the number of rows changed.

#### Scenario: Sweep updates in bulk

- **WHEN** the sweep runs with a 30-day threshold and 12 live `fresh` rows are older than that
- **THEN** one statement sets those 12 rows to `stale` and reports 12

#### Scenario: Ingest wins over sweep

- **WHEN** a `stale` row is re-ingested
- **THEN** it is `fresh` with a new `last_verified_at`, without waiting for a sweep

### Requirement: Enrichment bookkeeping tables

The init script `infra/postgres/init/150_enrichment.sql` SHALL create, idempotently, `opencg.enrichment_job_state` keyed by `(tenant, entity_id, job)` and `opencg.enrichment_schedule` keyed by `(tenant, name)`. The pipeline's schema check MUST name the script when either table is missing.

#### Scenario: Missing table is reported

- **WHEN** the pipeline starts against a volume created before this change
- **THEN** `/readyz` reports `opencg.enrichment_job_state` missing and names `150_enrichment.sql`

#### Scenario: Re-applying is safe

- **WHEN** `make db-apply SQL=150_enrichment.sql` runs twice
- **THEN** the second run succeeds and changes nothing
