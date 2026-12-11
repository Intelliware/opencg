## ADDED Requirements

### Requirement: Tenant filter on every vector search

Every Qdrant search (the retrieval dense leg and `POST /search/vector`) SHALL include a `must` payload condition `tenant == <caller's tenant>`. A caller-supplied filter on `tenant` MUST be rejected rather than merged.

#### Scenario: Dense leg only sees the caller's tenant

- **WHEN** both tenants hold a chunk embedding the same text and an `acme` caller retrieves it
- **THEN** the Qdrant query carries `tenant == "acme"` and only the `acme` chunk is returned

#### Scenario: Caller filter on tenant is rejected

- **WHEN** a search is called with filters `{"tenant": "default"}` for an `acme` caller
- **THEN** the search raises an error and no Qdrant query is sent

### Requirement: Tenant payload index

Every collection the pipeline or ingestion creates SHALL have a `keyword` payload index on `tenant`. At start-up the pipeline MUST add the index to existing collections under its prefix, treating "already exists" as success.

#### Scenario: Index added to an existing collection

- **WHEN** the pipeline starts against a collection created before this change
- **THEN** the collection has a `tenant` keyword payload index

### Requirement: Cross-tenant vector hits are counted

After the dense leg, the catalogue check SHALL count hits whose entity is not in the caller's tenant separately from tombstoned hits, as `wrong_tenant` in retrieval telemetry, and log an error when it is non-zero.

#### Scenario: No wrong-tenant hits in normal operation

- **WHEN** a retrieval runs against a two-tenant index
- **THEN** its telemetry reports `wrong_tenant = 0`
