## ADDED Requirements

### Requirement: Cross-chunk relationship inference within a document

The `relationship_inference` job SHALL send the chat model one document's title, the vocabulary and up to `max_concepts` (default 40) live concepts linked to its live chunks. It MUST keep only relations whose ends are both listed concepts from different chunks, use a vocabulary type and meet `min_confidence`. It MUST skip documents with fewer than two concepts from different chunks.

#### Scenario: Relation across sections

- **WHEN** a document's first chunk produced concept `Wire Release SOP` and its third chunk produced `Sanctions Screening Service`
- **AND** the model returns `depends_on` between them with confidence 0.8
- **THEN** a `candidate` edge `Wire Release SOP -depends_on-> Sanctions Screening Service` is written

#### Scenario: Same-chunk and unknown relations are dropped

- **WHEN** the model returns one relation between two concepts from the same chunk and one naming a concept not in the list
- **THEN** neither is written

#### Scenario: Single-chunk document is skipped

- **WHEN** every concept of a document comes from one chunk
- **THEN** no chat call is made and the job records `skipped`

### Requirement: Inferred edges create no concepts and keep reviewed state

Inference SHALL NOT create concepts. A new edge MUST be written as `candidate` with `extractor_version = relationship-inference/v1/<model>`, evidence rows for the chunks of both ends, its AGE reflection and a graph audit row with actor `enrichment-worker`. An existing edge MUST only gain evidence; its state MUST NOT change.

#### Scenario: Confirmed edge keeps its state

- **WHEN** inference returns a relation that already exists as a `confirmed` edge
- **THEN** the edge stays `confirmed`
- **AND** it gains evidence rows from this document's chunks

#### Scenario: Tombstoned edge is not revived

- **WHEN** inference returns a relation that exists as a `tombstoned` edge
- **THEN** the edge stays `tombstoned`

#### Scenario: Inferred edges appear for review

- **WHEN** inference writes a new candidate edge
- **THEN** `GET /graph/edges` with `state=candidate` returns the edge
- **AND** its row in `opencg.relationship_edge` has `extractor_version` starting with `relationship-inference/v1/`
