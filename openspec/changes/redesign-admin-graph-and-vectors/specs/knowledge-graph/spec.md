## ADDED Requirements

### Requirement: Edge lists name and describe their concepts

Each `GET /graph/edges` item SHALL carry `from_concept_name`, `to_concept_name`, `from_concept_description` and `to_concept_description`, as projected for the caller. They MUST come from the same projection as the concept routes, so a caller never sees a name or description that `GET /graph/concepts/{id}` would not show them. Descriptions MAY be null.

#### Scenario: Names on a candidate edge

- **WHEN** a caller lists candidate edges and one links "Payments API" to "Ledger"
- **THEN** that item has `from_concept_name = "Payments API"` and `to_concept_name = "Ledger"`, with each concept's projected description

#### Scenario: Projected name

- **WHEN** a concept's stored name came from a `confidential:legal` source and a reader without the `legal` role can see the concept through a public source
- **THEN** the edge item carries the name that reader's `GET /graph/concepts/{id}` shows, not the stored one

### Requirement: Evidence carries source titles

Edge list items and concept-detail neighbours SHALL carry `evidence`, one item per ID in `evidence_entity_ids`, in the same order, with `entity_id`, `title`, `source_uri`, `document_id`, `document_title`, `heading_path` and `span`. Values MUST be read only for those entitled IDs and MAY be null. `evidence_entity_ids` MUST stay.

#### Scenario: Evidence titles on a neighbour

- **WHEN** a caller reads a concept whose neighbour edge has evidence chunk E of document D, titled "Settlement runbook", under heading "Cut-off"
- **THEN** the neighbour's `evidence` includes E with `document_id = D`, `document_title = "Settlement runbook"`, `heading_path = "Cut-off"` and the stored span

#### Scenario: Hidden evidence stays hidden

- **WHEN** an edge has one public and one `confidential:legal` evidence entity and a reader without the `legal` role lists it
- **THEN** `evidence` and `evidence_entity_ids` each hold only the public entity, and no span from the confidential one

### Requirement: Edge list filters, sort and counts

`GET /graph/edges` SHALL accept `document_id` and `extractor_version` filters, `sort` of `document`, `confidence`, `newest` or `type`, and `include=facets`. Facets MUST give counts by type, document and extractor, and the confidence minimum and maximum, over the same visible rows `total` counts. A document filter MUST match an edge with any evidence in that document.

#### Scenario: Facets for candidate review

- **WHEN** a caller lists `state=candidate&include=facets`
- **THEN** the response has counts per type, per evidence document with its title, and per extractor, plus `confidence_min` and `confidence_max`, counting only edges visible to the caller

#### Scenario: Sorted by document

- **WHEN** a caller lists `state=candidate&sort=document`
- **THEN** edges are ordered by their first evidence document's title, then chunk position, then confidence
