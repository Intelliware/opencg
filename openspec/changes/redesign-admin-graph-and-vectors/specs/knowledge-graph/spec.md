## ADDED Requirements

### Requirement: Edge lists name their concepts

Each `GET /graph/edges` item SHALL carry `from_concept_name` and `to_concept_name`, the names of its two concepts as projected for the caller. The names MUST come from the same projection as the concept routes, so a caller never sees a name that `GET /graph/concepts/{id}` would not show them.

#### Scenario: Names on a candidate edge

- **WHEN** a caller lists candidate edges and one links "Payments API" to "Ledger"
- **THEN** that item has `from_concept_name = "Payments API"` and `to_concept_name = "Ledger"`

#### Scenario: Projected name

- **WHEN** a concept's stored name came from a `confidential:legal` source and a reader without the `legal` role can see the concept through a public source
- **THEN** the edge item carries the name that reader's `GET /graph/concepts/{id}` shows, not the stored one

### Requirement: Evidence carries source titles

Edge list items and concept-detail neighbours SHALL carry `evidence`, one `{entity_id, title, source_uri}` per ID in `evidence_entity_ids`, in the same order. `title` and `source_uri` MUST be read from the catalogue for exactly those entitled IDs, and `title` MAY be null. `evidence_entity_ids` MUST stay.

#### Scenario: Evidence titles on a neighbour

- **WHEN** a caller reads a concept whose neighbour edge has evidence entity E titled "Settlement runbook"
- **THEN** the neighbour's `evidence` includes `{entity_id: E, title: "Settlement runbook", source_uri: <E's URI>}`

#### Scenario: Hidden evidence stays hidden

- **WHEN** an edge has one public and one `confidential:legal` evidence entity and a reader without the `legal` role lists it
- **THEN** `evidence` and `evidence_entity_ids` each hold only the public entity
