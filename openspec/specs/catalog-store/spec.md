# Catalog Store

## Purpose

Store and manage tenant-scoped knowledge entities, including indexed administration queries and soft deletion.

## Requirements

### Requirement: Direct query

The catalog store SHALL accept structured filter queries from the admin UI via the pipeline's `GET /entities` endpoint and MUST evaluate them using existing indexes (`entity_classification_ix`, `entity_freshness_ix`, the `entity_source_uri_uq` covering source). No body-text scan is permitted for the admin list query.

#### Scenario: Admin list filters use indexed columns

- **WHEN** the pipeline queries the catalog with filters `(source, classification, freshness_state)` and pagination `(limit, offset)`
- **THEN** the query plan touches indexed columns only (`EXPLAIN` shows index scans, no sequential scan over `entity`)

### Requirement: Tombstone (soft delete)

The catalog store SHALL support a soft-delete operation that sets `tombstoned_at = now()` on the targeted row. Tombstoning MUST be idempotent: re-tombstoning a row preserves the original `tombstoned_at`. The operation MUST NOT remove the row, MUST NOT mutate any other column, and MUST NOT cascade.

The catalog store SHALL expose a live-subset lookup that, given a tenant and a list of entity IDs, returns the IDs whose rows exist and are not tombstoned. Every caller that serves content from the vector index MUST pass its hits through this lookup and drop the rest, because tombstoning does not modify the Qdrant payload.

#### Scenario: Tombstone is idempotent

- **WHEN** a caller tombstones an already-tombstoned row
- **THEN** the row's `tombstoned_at` is unchanged
- **AND** no other column is modified

#### Scenario: Tombstoned rows are excluded from retrieval

- **WHEN** an entity is tombstoned
- **THEN** subsequent calls to `lexical_search` from the retrieval pipeline do not return it
- **AND** the dense (Qdrant) leg of hybrid retrieval does not return it, even though its Qdrant point is unchanged
- **AND** `POST /retrieve` does not include it in `fragments`

#### Scenario: Live-subset lookup

- **WHEN** the lookup is called with IDs `[A, B, C]`, where `B` is tombstoned and `C` does not exist
- **THEN** it returns `{A}`
- **AND** a call with an empty list returns an empty set without querying the database

#### Scenario: Re-ingest restores a tombstoned entity

- **WHEN** a tombstoned entity's source is re-ingested
- **THEN** its `tombstoned_at` is cleared
- **AND** it is returned by retrieval again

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

### Requirement: Symbol-aware chunk id derivation

For chunks produced by the symbol chunker (code files processed by `chunk_code_by_symbols`), the catalog store SHALL derive the chunk `entity_id` as `uuid5(_SYMBOL_NS, f"{parent_entity_id}:{symbol_id}")` where `symbol_id` is graphifyy's stable per-symbol identifier. For oversized symbols that get paragraph-split, the seed MUST include the sub-chunk index: `uuid5(_SYMBOL_NS, f"{parent_entity_id}:{symbol_id}:{sub_index}")`.

For chunks produced by the paragraph chunker (text, markdown, future PDF / HTML / MDX), the catalog store SHALL continue to derive the chunk `entity_id` as `uuid5(_CHUNK_NS, f"{parent_entity_id}:{chunk_index}")` as established by `bootstrap-thin-mvp`.

Both schemes MUST be deterministic: re-ingest of an unchanged input MUST produce the same chunk id.

#### Scenario: Stable symbol-chunk id across re-ingest

- **WHEN** a Python file with three functions is ingested twice without changes
- **THEN** the same three `entity_id` values appear in `opencg.entity` both times
- **AND** the upsert path is taken (no duplicate rows)

#### Scenario: Adding a function above existing ones does not renumber

- **WHEN** a developer adds a new function `helper_a` at the top of a Python file that previously had `existing_b` and `existing_c`
- **THEN** the chunks for `existing_b` and `existing_c` retain their original `entity_id` values
- **AND** a new chunk row is created for `helper_a`
- **AND** the vector index does not require re-upserting the unchanged chunks

#### Scenario: Oversized symbol sub-chunks share the parent symbol id

- **WHEN** a function whose body exceeds the symbol size limit is paragraph-split into N sub-chunks
- **THEN** each sub-chunk row carries the same parent symbol id in metadata
- **AND** each sub-chunk's entity_id is distinct via the sub_index seed

### Requirement: Evidence linkage between chunks and edges

The catalog store SHALL host a join table `opencg.relationship_evidence(edge_id, entity_id, span TEXT, extractor_version TEXT, confidence FLOAT, created_at TIMESTAMPTZ)` linking each candidate edge to the chunk(s) it was extracted from. `entity_id` MUST be a FK into `opencg.entity`. Cascading delete of a tombstoned chunk MUST NOT remove evidence rows; tombstoning is soft, and evidence is retained for audit replay.

The catalog store SHALL expose a helper `get_evidence_chunks(edge_id) -> list[EntityRef]` used by the admin UI to render evidence per edge.

#### Scenario: Evidence is written alongside a candidate edge

- **WHEN** the extractor inserts a candidate edge derived from chunk `C1`
- **THEN** a `relationship_evidence` row is written linking that edge to `C1`

#### Scenario: Tombstoning a chunk preserves evidence

- **WHEN** an admin tombstones a chunk that supports a candidate edge
- **THEN** the `relationship_evidence` row is preserved
- **AND** the chunk's body is still fetchable via `GET /entities/{id}` (which already returns tombstoned rows)

### Requirement: Entity counts per source

The catalog store SHALL expose a function that returns, for a tenant and a set of entitled classifications, the number of entities per source whose classification is in the set, in one query. It MUST count the same rows as the admin list query with no filters, tombstoned rows included.

#### Scenario: Counts cover the whole visible catalogue

- **WHEN** a tenant has 5,600 `public` or `internal` entities and 2,040 confidential ones, all from source `git`, and the function is called with `{"public","internal"}`
- **THEN** it returns one row, `git` with count 5,600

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

### Requirement: Tenant-scoped catalogue routes

`GET /entities`, `GET /entities/{id}`, `DELETE /entities/{id}` and `POST /search/vector` SHALL read and change only entities in the caller's tenant. Lists and counts MUST include only that tenant's rows.

#### Scenario: Entity list contains only the caller's tenant

- **WHEN** tenants `default` and `acme` each hold an entity with source URI `README.md` and an `acme` caller calls `GET /entities`
- **THEN** the response holds only the `acme` entity and `total` counts only `acme` entities

### Requirement: Another tenant's entity is answered as missing

A request naming an entity ID that belongs to another tenant MUST get the same status, body and audit outcome as an unknown ID (`404 {"detail": "entity not found"}`), and MUST change nothing. A tombstone attempt on it, like one on an unknown ID, MUST NOT write an `access_audit_log` row.

#### Scenario: Detail by another tenant's ID

- **WHEN** an `acme` caller calls `GET /entities/{id}` with the ID of a `default` entity
- **THEN** the response is `404` with the same body as for a random UUID

#### Scenario: Tombstone of another tenant's entity

- **WHEN** an `acme` admin calls `DELETE /entities/{id}` with the ID of a `default` entity
- **THEN** the response is `404` with the same body as for a random UUID, the `default` entity is not tombstoned, and no `access_audit_log` row is written, as for a random UUID

### Requirement: Classification-guarded tombstone

The catalogue tombstone operation SHALL accept an optional expected classification. When one is given, the operation MUST change the row only if its current `classification` equals it, and MUST otherwise change nothing and report the row as not found. The idempotency rule of the baseline tombstone requirement still applies.

#### Scenario: Reclassified entity is not tombstoned

- **WHEN** an entity is reclassified from `internal` to `confidential:legal` after the policy judged it as `internal`, and the tombstone is called with expected classification `internal`
- **THEN** the row is unchanged and the operation returns not found
- **AND** the route answers `404` and writes no `allow` row

#### Scenario: Matching classification tombstones as before

- **WHEN** the tombstone is called with the entity's current classification
- **THEN** `tombstoned_at` is set (or kept, if already set) and the row is returned

### Requirement: Entitlement fields lookup

The catalogue SHALL expose a lookup that returns an entity's `entity_id`, `classification`, `source` and `source_uri` for a tenant and ID, including tombstoned rows, and `None` when no row exists. It MUST NOT return the title or body.

#### Scenario: Tombstoned entity is found

- **WHEN** the lookup is called for an entity that is already tombstoned
- **THEN** it returns the four fields

#### Scenario: Missing entity

- **WHEN** the lookup is called for an ID with no row in the tenant
- **THEN** it returns `None`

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
