## ADDED Requirements

### Requirement: Admin search hits name their document

Each `POST /search/vector` hit SHALL carry `parent_entity_id` and `chunk_index` from the point's payload, both null for a whole-document point. Adding them MUST NOT change which hits are returned, their order or their count.

#### Scenario: A passage names its document

- **WHEN** an admin search returns a passage that is chunk 3 of document D
- **THEN** the hit has `parent_entity_id = D` and `chunk_index = 3`

#### Scenario: A whole-document point

- **WHEN** a hit's point has no `parent_entity_id` in its payload
- **THEN** the hit has `parent_entity_id = null` and `chunk_index = null`
