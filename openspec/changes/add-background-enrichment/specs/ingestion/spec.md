## ADDED Requirements

### Requirement: Ingest events for new and changed documents

After a parent document and all its chunks are written, ingestion SHALL publish one `IngestEvent` to the Valkey stream `opencg:enrichment:ingest-events`: `document_created` when the document is new, `document_updated` when its `content_hash` changed. It MUST publish nothing for an unchanged document or for a chunk.

#### Scenario: New document

- **WHEN** a git ingest writes a document that was not in the catalogue
- **THEN** one `document_created` event with its `tenant`, `entity_id`, `source`, `source_uri` and `content_hash` is added to the stream

#### Scenario: Unchanged re-ingest

- **WHEN** the same repository is ingested twice with no file changes
- **THEN** the second ingest adds no event to the stream

#### Scenario: Edited document

- **WHEN** a re-ingest finds a document whose content hash differs from the stored one
- **THEN** one `document_updated` event is added for the parent document and none for its chunks

### Requirement: Event publishing is best-effort

A failure to publish an ingest event SHALL NOT fail or slow the ingest beyond one bounded attempt (timeout at most 2 seconds). It MUST log a warning naming the entity ID and increment `opencg_enrichment_events_total{event,outcome="error"}`; a successful publish increments it with `outcome="published"`.

#### Scenario: Valkey down during ingest

- **WHEN** Valkey is unreachable while a repository is ingested
- **THEN** the ingest run finishes with every document written
- **AND** `opencg_enrichment_events_total{outcome="error"}` increases once per new or changed document
