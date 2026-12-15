## MODIFIED Requirements

### Requirement: Vector-search wrapper for admin queries

The vector index module SHALL expose a single function used by both the retrieval pipeline's stage 3 and the admin `/search/vector` endpoint: given a required `tenant`, a query vector (and optional filters), return ordered hits across all source collections fused with Reciprocal Rank Fusion. Per-collection top-K MUST be the same `top_k` value the caller passes; fused result count MUST also be `top_k`.

The wrapper MUST surface `collection` per hit, include a Qdrant `must` payload condition `tenant == <caller's tenant>` with all other caller filters pushed down beside it, and reject any caller-supplied `tenant` filter (`ValueError` in the wrapper; `422` with `code = "invalid_arguments"` on `POST /search/vector`, never `500`).

#### Scenario: Cross-collection search

- **WHEN** the pipeline calls the wrapper with `top_k = 10`, `tenant = "acme"`, and no caller filter
- **THEN** the wrapper queries every prefixed collection with `tenant == "acme"` and returns the top 10 fused hits with `collection` populated

#### Scenario: Filter pushdown via wrapper

- **WHEN** the pipeline calls the wrapper with `tenant = "acme"` and filter `{source: "git"}`
- **THEN** `source = "git"` is applied alongside the enforced `tenant == "acme"` condition and non-matching or other-tenant points are excluded

#### Scenario: Caller filter on tenant is rejected

- **WHEN** an `acme` caller calls `POST /search/vector` with filters `{"tenant": "default"}`
- **THEN** the response is `422` with `code = "invalid_arguments"` and no Qdrant query is sent

## ADDED Requirements

### Requirement: Tenant payload index

Every collection the pipeline or ingestion creates SHALL have a `keyword` payload index on `tenant`. At start-up the pipeline MUST add the index to existing collections under its prefix, treating "already exists" as success.

#### Scenario: Index added to an existing collection

- **WHEN** the pipeline starts against a collection created before this change
- **THEN** the collection has a `tenant` keyword payload index

### Requirement: Cross-tenant vector hits are counted

After the dense leg, the catalogue check (`entity_states`) SHALL look up each hit's database tenant and tombstone state, set OPA candidates' `tenant` from the database row rather than the Qdrant payload, drop wrong-tenant hits, count them as a `wrong_tenant` span attribute and in `opencg_wrong_tenant_hits_total{stage}`, and log an error when non-zero. `POST /search/vector` SHALL do the same through `_visible_hits` (see the last scenario).

#### Scenario: No wrong-tenant hits in normal operation

- **WHEN** a retrieval or `/search/vector` runs against a two-tenant index
- **THEN** its span reports `wrong_tenant = 0` and `opencg_wrong_tenant_hits_total` does not increase

#### Scenario: Vector search uses the database tenant for OPA

- **WHEN** a Qdrant hit carries a tampered `tenant` payload on `/search/vector`
- **THEN** `_visible_hits` first filters Qdrant by the caller's entitled classifications (`entitled_classifications` -> `classification_filter`), then `keep_visible_live` drops the hit when the catalogue row's tenant is not the caller's and counts it as `wrong_tenant`, and kept hits carry the catalogue row's tenant rather than the payload's
