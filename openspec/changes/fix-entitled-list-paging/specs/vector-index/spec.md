## ADDED Requirements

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
