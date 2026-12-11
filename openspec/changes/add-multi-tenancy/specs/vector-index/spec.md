## ADDED Requirements

### Requirement: Tenant filter on every vector search

Every Qdrant search (the retrieval dense leg and `POST /search/vector`) SHALL include a `must` payload condition `tenant == <caller's tenant>`. A caller-supplied filter on `tenant` MUST be rejected rather than merged; `POST /search/vector` MUST answer it with `422` and `code = "invalid_arguments"`, never `500`.

#### Scenario: Dense leg only sees the caller's tenant

- **WHEN** both tenants hold a chunk embedding the same text and an `acme` caller retrieves it
- **THEN** the Qdrant query carries `tenant == "acme"` and only the `acme` chunk is returned

#### Scenario: Caller filter on tenant is rejected

- **WHEN** an `acme` caller calls `POST /search/vector` with filters `{"tenant": "default"}`
- **THEN** the response is `422` with `code = "invalid_arguments"` and no Qdrant query is sent

### Requirement: Tenant payload index

Every collection the pipeline or ingestion creates SHALL have a `keyword` payload index on `tenant`. At start-up the pipeline MUST add the index to existing collections under its prefix, treating "already exists" as success.

#### Scenario: Index added to an existing collection

- **WHEN** the pipeline starts against a collection created before this change
- **THEN** the collection has a `tenant` keyword payload index

### Requirement: Cross-tenant vector hits are counted

After the dense leg, the catalogue check SHALL look up each hit's tenant and tombstone state, and count hits whose entity is in another tenant separately from tombstoned or missing ones: as a `wrong_tenant` span attribute and in the counter `opencg_wrong_tenant_hits_total{stage}`. It MUST drop those hits and log an error when the count is non-zero.

#### Scenario: No wrong-tenant hits in normal operation

- **WHEN** a retrieval runs against a two-tenant index
- **THEN** its span reports `wrong_tenant = 0` and `opencg_wrong_tenant_hits_total` does not increase
