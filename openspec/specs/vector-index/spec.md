# Vector Index

## Purpose

Provide filtered, cross-collection vector retrieval with deterministic result fusion.

## Requirements

### Requirement: Vector-search wrapper for admin queries

The vector index module SHALL expose a single function used by both the retrieval pipeline's stage 3 and the admin `/search/vector` endpoint: given a query vector (and optional filters), return ordered hits across all source collections fused with Reciprocal Rank Fusion. Per-collection top-K MUST be the same `top_k` value the caller passes; fused result count MUST also be `top_k`.

The wrapper MUST surface the collection name in each hit (`collection`) so the admin UI can render which Qdrant collection the hit came from.

#### Scenario: Cross-collection search

- **WHEN** the pipeline calls the wrapper with `top_k = 10` and no filter
- **THEN** the wrapper queries every Qdrant collection matching the configured prefix
- **AND** returns the top 10 fused hits with `collection` populated per hit

#### Scenario: Filter pushdown via wrapper

- **WHEN** the pipeline calls the wrapper with a filter `{source: "git"}`
- **THEN** only collections whose name resolves to `source = "git"` are queried, OR the filter is pushed down per query
- **AND** non-matching points are excluded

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
