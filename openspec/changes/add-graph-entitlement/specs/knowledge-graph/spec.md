## ADDED Requirements

### Requirement: Concept sources

The system SHALL keep one `opencg.concept_source` row per concept and per entity that contributed to it, holding that entity's name, description, aliases and code symbol. A graph writer MUST replace an entity's rows and evidence in one transaction, so a concept the entity no longer yields loses it. A concept merge MUST move the merged concepts' rows onto the target.

#### Scenario: Two chunks mention one concept

- **WHEN** a public chunk and a `confidential:legal` chunk both yield the concept "Payments API" with different descriptions
- **THEN** the concept has two `concept_source` rows, one per chunk entity
- **AND** each row holds the description that chunk produced

#### Scenario: Re-extracting a chunk replaces its contribution

- **WHEN** a chunk that contributed "Payments API" and one edge is re-extracted and now yields only "Payments platform"
- **THEN** the chunk has no `concept_source` row for "Payments API" and its earlier evidence row is gone
- **AND** it has one row for "Payments platform"

#### Scenario: Merge carries sources

- **WHEN** an admin merges concept B into concept A
- **THEN** every `concept_source` row of B is attached to A

### Requirement: Graph extraction records

Each graph writer SHALL record in `opencg.entity_graph_state` the entity's `content_hash` and `classification` and the extractor version it ran, in the same transaction as its rows, including when extraction yields nothing. A failed extraction MUST NOT write a record.

#### Scenario: Extraction that yields nothing is recorded

- **WHEN** the text extractor returns no concepts or relations for a chunk
- **THEN** `entity_graph_state` holds a record for that chunk's current `content_hash` and `classification`

### Requirement: Contributions are bound to the entity revision

Every `concept_source` and `relationship_evidence` row SHALL store the entity's `content_hash` and `classification` at write time. A row MUST count as current only when both match the entity's present values, and graph reads MUST ignore rows that are not current.

#### Scenario: Reclassified chunk with failed extraction

- **WHEN** a `confidential:legal` chunk that contributed "Project Falcon" is re-ingested as `public` and extraction then fails
- **THEN** no graph read treats its earlier contribution as a public source
- **AND** "Project Falcon" is hidden from a principal with roles `["reader"]` unless another current source is entitled

### Requirement: Re-ingest invalidates contributions

When a catalogue upsert changes an entity's `content_hash` or `classification`, the same transaction SHALL delete that entity's `concept_source`, `relationship_evidence` and `entity_graph_state` rows. Re-ingesting unchanged content with the same classification MUST keep them.

#### Scenario: Content change removes stale rows

- **WHEN** a document is re-ingested with different text
- **THEN** its chunks' earlier `concept_source` and evidence rows are deleted before extraction runs

#### Scenario: Unchanged re-ingest keeps rows

- **WHEN** a document is re-ingested with the same text and classification and extraction is disabled
- **THEN** its chunks' `concept_source` and evidence rows are unchanged

### Requirement: Concept source backfill

The migration that creates `opencg.concept_source` SHALL backfill rows from `concept.source_entity_id` and from evidence entities of edges touching each concept, with no description, aliases or symbol. It MUST bind a backfilled or existing evidence row to its entity's revision only when the row is no older than the entity's `updated_at`, and MUST be safe to re-run.

#### Scenario: Backfill on an existing stack

- **WHEN** the migration runs twice on a database with existing concepts and edges
- **THEN** every concept has a source row for its `source_entity_id` and for each evidence entity of its edges, with null description
- **AND** the second run adds no rows and raises no error

#### Scenario: Contributions older than the entity stay unbound

- **WHEN** an evidence row was created before its chunk was last re-ingested
- **THEN** the migration leaves its revision columns null and graph reads ignore it

### Requirement: Graph reads follow entity entitlement

Every `/graph` route that returns a concept or edge SHALL decide what to return from the entitlement of the entities behind it, using the `opencg.entitlement` decision the entity routes use, once per request and not cached across requests. Principals with the `admin` role MUST NOT bypass the decision.

#### Scenario: One decision per request

- **WHEN** a reader calls `GET /graph/traverse` for a concept whose subgraph cites 40 entities
- **THEN** the pipeline sends exactly one entitlement request, listing those entities

#### Scenario: Admin without the domain role

- **WHEN** a principal with roles `["admin","reader"]` lists concepts
- **THEN** concepts whose only current sources are `confidential:legal` are not returned

### Requirement: Graph routes fail closed with a generic body

When the entitlement decision is unavailable or leaves a candidate undecided, a graph route SHALL respond `503` with `detail` set to `{"code": "policy_unavailable", "message": "access policy unavailable"}` and no graph data, whether the action check or the entitlement decision failed. The body MUST NOT include the policy client's exception text or any entity ID.

#### Scenario: OPA down blocks graph reads

- **WHEN** OPA is stopped and a reader calls `GET /graph/concepts`
- **THEN** the response is `503` with `code = "policy_unavailable"` and the generic message

#### Scenario: Undecided candidate is not named

- **WHEN** OPA returns no decision for one candidate entity of a traversal
- **THEN** the `503` body does not contain that entity's ID

### Requirement: Concept visibility

A concept SHALL be visible when at least one current source is entitled to the caller. Tombstoned entities MUST be judged by their classification like any other, and confirmation MUST NOT make a concept visible. A concept with no current source MUST be hidden from every caller.

#### Scenario: Concept only in confidential content

- **WHEN** a concept's only source is classified `confidential:legal` and a principal with roles `["reader"]` searches for it
- **THEN** it is not listed and `GET /graph/concepts/{id}` returns `404`
- **AND** a principal with roles `["reader","legal"]` gets it

#### Scenario: Confirmed code concept from a tombstoned confidential file

- **WHEN** a code concept's only source is a tombstoned `confidential:legal` file and the concept is `confirmed`
- **THEN** a principal with roles `["reader"]` does not see it
- **AND** a principal with roles `["reader","legal"]` does

### Requirement: Hidden concepts look missing

A hidden concept MUST NOT appear in a concept list, as a neighbour peer, as a traversal node, or as an edge endpoint. `GET /graph/concepts/{id}` for a hidden concept MUST respond with the same status and body as for a missing one.

#### Scenario: Detail of a hidden concept

- **WHEN** a principal with roles `["reader"]` requests a concept whose only source is `confidential:legal`
- **THEN** the status and body equal those for a concept ID that does not exist

### Requirement: Concept projection

Every concept a graph route returns SHALL be built from the caller's entitled current sources and the owner-set fields, never from the stored merged columns. This MUST apply to list rows, detail, neighbour peers, traversal nodes and write responses, and the response MUST NOT indicate that anything was withheld.

#### Scenario: Reader sees only the public description

- **WHEN** "Payments API" has a public source with description "Public REST API for payments" and a later `confidential:legal` source with description "Subject to the pending settlement"
- **AND** a principal with roles `["reader"]` opens the concept or lists it
- **THEN** its description is "Public REST API for payments" and its aliases include none contributed only by the legal source
- **AND** the response has no field counting or flagging withheld sources

#### Scenario: Fully entitled caller sees every contribution

- **WHEN** a principal with roles `["reader","legal"]` opens the same concept
- **THEN** its description is the legal source's, the most recently seen, and its aliases are those of both sources

### Requirement: Projected concept fields

In a projection, `name` SHALL be the owner-set name, else the stored name when an entitled source's name has the concept's `dedupe_key`, else the most recently seen entitled source's name. `description` MUST be the owner-set one, else the most recent entitled source's; `aliases` the owner-set ones plus entitled sources'. `symbol_id`, `symbol_kind` and `source_entity_id` MUST come only from entitled sources.

#### Scenario: Merge does not expose the target's name

- **WHEN** an admin merges a concept named "Payments API", sourced from a public chunk, into "Project Falcon", sourced only from `confidential:legal` chunks
- **THEN** a principal with roles `["reader"]` sees the merged concept named "Payments API"
- **AND** a principal with roles `["reader","legal"]` sees "Project Falcon"

#### Scenario: Symbol from a confidential file is withheld

- **WHEN** a concept's `symbol_id` came only from a `confidential:legal` file and it also has a public text source
- **THEN** a principal with roles `["reader"]` sees `symbol_id` and `symbol_kind` as null

### Requirement: Owner-set concept text

`PATCH /graph/concepts/{id}` SHALL store a new name, description and aliases as owner-set values as well as updating the stored concept. Every caller who can see the concept MUST get the owner-set values.

#### Scenario: Owner-set description reaches partial viewers

- **WHEN** an admin patches the concept's description to "Payments platform API"
- **THEN** a principal with roles `["reader"]` sees "Payments platform API"

### Requirement: Edge visibility

An edge SHALL be visible when both of its concepts are visible and at least one current evidence entity is entitled. An edge with no current evidence MUST be hidden from every caller. This rule MUST apply to `GET /graph/edges`, neighbour lists, traversal and write responses.

#### Scenario: Edge evidenced only by confidential content

- **WHEN** an edge joins two public concepts and its only evidence is a `confidential:legal` chunk
- **THEN** it is absent from `GET /graph/edges` and from both concepts' neighbour lists for a principal with roles `["reader"]`

#### Scenario: Edge whose evidence was invalidated

- **WHEN** an edge's only evidence chunk is re-ingested with new text that no longer yields it
- **THEN** the edge is hidden from every caller

### Requirement: Edge projection

Every edge a graph route returns SHALL list only entitled current evidence entities in `evidence_entity_ids`, and MUST take `confidence` and `extractor_version` from those evidence rows only.

#### Scenario: Evidence list and confidence are filtered

- **WHEN** an edge has public evidence with confidence 0.6 and `confidential:legal` evidence with confidence 0.9
- **THEN** a principal with roles `["reader"]` sees only the public entity in `evidence_entity_ids` and `confidence = 0.6`

### Requirement: Graph lists count only visible rows

`GET /graph/concepts` and `GET /graph/edges` SHALL read at most `graph.list_scan_limit` matching rows in list order, filter them, and return the visible rows from `offset` to `offset + limit`. `total` MUST count only visible rows in that window, `has_more` MUST say whether visible rows follow the page, and the response MUST NOT say whether the window was cut short.

#### Scenario: Searching for a confidential codename

- **WHEN** "Project Falcon" appears only in `confidential:legal` concepts and a principal with roles `["reader"]` calls `GET /graph/concepts?search=falcon`
- **THEN** the response has no items, `total = 0` and `has_more = false`
- **AND** it equals the response for a search term that matches nothing

### Requirement: Entitled traversal

`GET /graph/traverse` SHALL validate `types` before it looks up the start, and compute reachability over visible concepts and edges only, so a hidden concept never connects two visible ones. A hidden start MUST get the same status and body as a missing one: `404` with `code = "concept_not_found"`.

#### Scenario: Hidden concept does not bridge

- **WHEN** visible concept A links only to hidden concept H, which links to visible concept B
- **AND** a caller who cannot see H traverses from A with `depth = 2`
- **THEN** the response contains A and not H or B

#### Scenario: Traversal from a hidden concept

- **WHEN** a principal with roles `["reader"]` traverses from a concept whose only source is `confidential:legal`
- **THEN** the response is `404` with the same body as for a concept ID that does not exist

#### Scenario: Unknown type with a hidden start

- **WHEN** a principal with roles `["reader"]` traverses with an unknown relationship type, once from a hidden concept and once from a missing ID
- **THEN** both responses are `400` with the same body

### Requirement: Writes on hidden graph items

Every `graph.write` route SHALL validate its request first, then give a hidden target the same status and body as a missing one, change nothing and write no `graph_audit_log` row. A merge MUST require `into_id` and every `from_ids` entry to be visible, and an edge patch that changes an endpoint MUST require the new concept to be visible.

#### Scenario: Reader-admin promotes a hidden edge

- **WHEN** a principal with roles `["admin","reader"]` posts `POST /graph/edges/{id}/promote` for an edge evidenced only by `confidential:legal` content
- **THEN** the response is `404` and the edge's state is unchanged
- **AND** no `graph_audit_log` row is written for the edge

#### Scenario: Merge with a hidden concept

- **WHEN** an admin merges a visible concept with a hidden concept in `from_ids`
- **THEN** the response equals the one for a `from_ids` entry that does not exist, and neither concept changes

### Requirement: Write responses are projected

A successful `graph.write` on a concept or edge SHALL return the item projected for the caller, as the matching read would, and MUST NOT return the stored row.

#### Scenario: Promoting a mixed-source concept

- **WHEN** a principal with roles `["admin","reader"]` promotes a concept with a public and a `confidential:legal` source
- **THEN** the response's description and aliases are those a `GET` by the same principal returns

## MODIFIED Requirements

### Requirement: Evidence linkage

Every candidate edge SHALL have at least one row in `opencg.relationship_evidence` when written, linking it to the source chunk's `entity_id` (`opencg.entity`), with a `span TEXT` (optional, the supporting text fragment), `extractor_version`, `confidence`, and the entity's `content_hash` and `classification` at write time. Promotion to `confirmed` MUST preserve all evidence rows. Evidence rows MAY be removed only when their chunk is re-extracted or its content or classification changes.

#### Scenario: Evidence row written alongside candidate edge

- **WHEN** the extractor inserts a candidate edge from a specific chunk
- **THEN** a row in `relationship_evidence` is written with the chunk's `entity_id`, the edge's `edge_id`, the `extractor_version`, the `confidence`, and the chunk's current `content_hash` and `classification`

#### Scenario: Multiple chunks support the same edge

- **WHEN** the same `(from, type, to)` triple is extracted from two different chunks
- **THEN** the edge is deduped (one row in `relationship_edge`)
- **AND** two rows exist in `relationship_evidence`, one per chunk

#### Scenario: Re-extracting a chunk does not duplicate evidence

- **WHEN** a chunk is re-extracted and yields the same edge again
- **THEN** that chunk still has exactly one evidence row for the edge
