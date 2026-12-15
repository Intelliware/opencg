# Vector Index

## Purpose

Provide filtered, cross-collection vector retrieval with deterministic result fusion.

## Requirements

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

### Requirement: Entitled classification filter

The vector-search wrapper SHALL accept an optional set of entitled classifications and apply it in every collection query as a filter on the `classification` payload, ANDed with the caller's own filters, so points outside the set are never returned and never take a result slot. Each collection MUST have a keyword payload index on `classification`, created when missing.

#### Scenario: Hidden points don't take result slots

- **WHEN** the wrapper is called with `limit = 20` and classifications `{"public","internal"}`, and 13 of the 20 nearest points are `confidential:payments`
- **THEN** it returns the 20 nearest `public` or `internal` points

#### Scenario: A caller filter on a hidden classification returns nothing

- **WHEN** the wrapper is called with filters `{classification: "confidential:legal"}` and classifications `{"public","internal"}`
- **THEN** it returns no hits

#### Scenario: Existing collections gain the index

- **WHEN** the pipeline starts against a collection with no payload index on `classification`
- **THEN** the collection has a keyword payload index on `classification` afterwards
- **AND** its points are unchanged

### Requirement: Retrieval snapshot inputs

Both `VectorIndex.search` and `VectorIndex.search_all` SHALL report, with their hits, the sorted names of the collections they actually queried, so the pipeline can record `vector_collection` and compute `vector_snapshot_id` from those names, the embedding profile fingerprint and the ordered candidate IDs and fused scores. A payload filter such as `{source: "git"}` MUST NOT narrow that list, since it filters points, not collections.

#### Scenario: search reports every collection it queried

- **WHEN** the dense leg calls `search` with `sources=None` and the collections `opencg_git` and `opencg_web` exist
- **THEN** the wrapper reports `["opencg_git", "opencg_web"]` alongside the hits

#### Scenario: A payload filter does not narrow the reported collections

- **WHEN** the dense leg calls `search` with `sources=None` and the filter `{source: "git"}` while `opencg_git` and `opencg_web` exist
- **THEN** both collections are reported, because both were queried with the filter as a payload condition

#### Scenario: search_all reports the prefix-matched collections

- **WHEN** `search_all` runs with prefix `opencg_` while `opencg_git`, `opencg_web` and `other` exist
- **THEN** the wrapper reports `["opencg_git", "opencg_web"]`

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
