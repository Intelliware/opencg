## ADDED Requirements

### Requirement: Concept sources

The system SHALL keep one `opencg.concept_source` row per concept and per catalogue entity that contributed to it, holding that entity's description and aliases. The text graph writer MUST upsert a row for every concept a chunk yields, including relation-only endpoints. The code graph writer MUST upsert a row for every symbol concept and external target against the file entity. A concept merge MUST move the merged concepts' rows onto the target.

#### Scenario: Two chunks mention one concept

- **WHEN** a public chunk and a `confidential:legal` chunk both yield the concept "Payments API" with different descriptions
- **THEN** the concept has two `concept_source` rows, one per chunk entity
- **AND** each row holds the description that chunk produced

#### Scenario: Re-ingesting a chunk replaces its contribution

- **WHEN** a chunk that contributed "Payments API" is re-ingested and now yields a different description
- **THEN** that chunk's `concept_source` row holds the new description and a later `last_seen_at`
- **AND** no second row is created for the same concept and entity

#### Scenario: Merge carries sources

- **WHEN** an admin merges concept B into concept A
- **THEN** every `concept_source` row of B is attached to A

### Requirement: Concept source backfill

The migration that creates `opencg.concept_source` SHALL backfill rows from `concept.source_entity_id` and from the evidence entities of every edge touching each concept, and MUST be safe to re-run.

#### Scenario: Backfill on an existing stack

- **WHEN** the migration runs twice on a database with existing concepts and edges
- **THEN** every concept has a source row for its `source_entity_id` and for each evidence entity of its edges
- **AND** the second run adds no rows and raises no error

### Requirement: Graph reads follow entity entitlement

Every `/graph` read except `GET /graph/vocab` SHALL decide which concepts and edges to return from the entitlement of the entities behind them, using the `opencg.entitlement` decision the entity routes use, requested once per request and not cached across requests. When the decision is unavailable or incomplete the route MUST respond `503` with `code = "policy_unavailable"` and return no graph data. Principals with the `admin` role MUST NOT bypass the decision.

#### Scenario: OPA down blocks graph reads

- **WHEN** OPA is stopped and a reader calls `GET /graph/concepts`
- **THEN** the response is `503` with `code = "policy_unavailable"`

#### Scenario: One decision per request

- **WHEN** a reader calls `GET /graph/traverse` for a concept whose subgraph cites 40 entities
- **THEN** the pipeline sends exactly one entitlement request, listing those entities

#### Scenario: Admin without the domain role

- **WHEN** a principal with roles `["admin","reader"]` lists concepts
- **THEN** concepts whose only live sources are `confidential:legal` are not returned

### Requirement: Concept visibility

A concept SHALL be visible to a caller when at least one of its live sources (sources whose entity is not tombstoned) is entitled to the caller. A concept with no live sources MUST be visible only when its state is `confirmed`. A hidden concept MUST NOT appear in `GET /graph/concepts`, as a peer in `GET /graph/concepts/{id}`, or in `GET /graph/traverse`, and `GET /graph/concepts/{id}` for a hidden concept MUST respond `404` exactly as for a missing one.

#### Scenario: Concept only in confidential content

- **WHEN** a concept's only source is classified `confidential:legal` and a principal with roles `["reader"]` searches for it
- **THEN** it is not listed and `GET /graph/concepts/{id}` returns `404`
- **AND** a principal with roles `["reader","legal"]` gets it

#### Scenario: Concept with all sources tombstoned

- **WHEN** every entity behind a candidate concept has been tombstoned
- **THEN** the concept is hidden from every caller
- **AND** once an owner confirms it, it is visible to every caller with `graph.read`

### Requirement: Concepts with mixed sources

A caller entitled to every source of a visible concept, live or tombstoned, SHALL get the concept as stored. Any other caller MUST get a partial view: `description` is the owner-set description, else the description of the most recently seen entitled live source; `aliases` are the owner-set aliases plus those of entitled live sources; `source_entity_id` is null unless entitled. The response MUST NOT indicate that anything was withheld.

#### Scenario: Reader sees only the public description

- **WHEN** "Payments API" has a public source with description "Public REST API for payments" and a later `confidential:legal` source with description "Subject to the pending settlement"
- **AND** a principal with roles `["reader"]` opens the concept
- **THEN** its description is "Public REST API for payments" and its aliases include none contributed only by the legal source
- **AND** the response has no field counting or flagging withheld sources

#### Scenario: Fully entitled caller sees the stored concept

- **WHEN** a principal with roles `["reader","legal"]` opens the same concept
- **THEN** its description, aliases and `source_entity_id` equal the stored values

### Requirement: Owner-set concept text

`PATCH /graph/concepts/{id}` SHALL store a new description and aliases as owner-set values as well as updating the stored concept. Every caller who can see the concept MUST get the owner-set values, including callers with a partial view.

#### Scenario: Owner-set description reaches partial viewers

- **WHEN** an admin patches the concept's description to "Payments platform API"
- **THEN** a principal with roles `["reader"]` sees "Payments platform API"

### Requirement: Edge visibility

An edge SHALL be visible when both of its concepts are visible to the caller and either at least one of its live evidence entities is entitled or it has no evidence. `evidence_entity_ids` MUST list only entitled entities. This rule MUST apply to `GET /graph/edges`, to the neighbour lists of `GET /graph/concepts/{id}` and to traversal. List routes MUST subtract the hidden rows on the returned page from `total`.

#### Scenario: Edge evidenced only by confidential content

- **WHEN** an edge joins two public concepts and its only evidence is a `confidential:legal` chunk
- **THEN** it is absent from `GET /graph/edges` and from both concepts' neighbour lists for a principal with roles `["reader"]`

#### Scenario: Evidence list is filtered

- **WHEN** an edge has one public and one `confidential:legal` evidence entity
- **THEN** a principal with roles `["reader"]` sees the edge with only the public entity in `evidence_entity_ids`

### Requirement: Entitled traversal

`GET /graph/traverse` SHALL compute reachability over visible concepts and visible edges only, so a hidden concept never connects two visible ones. When the start concept is hidden the route MUST respond `404` with `code = "concept_not_found"`, as for a missing concept.

#### Scenario: Hidden concept does not bridge

- **WHEN** visible concept A links only to hidden concept H, which links to visible concept B
- **AND** a caller who cannot see H traverses from A with `depth = 2`
- **THEN** the response contains A and not H or B

#### Scenario: Traversal from a hidden concept

- **WHEN** a principal with roles `["reader"]` traverses from a concept whose only source is `confidential:legal`
- **THEN** the response is `404` with `code = "concept_not_found"`

### Requirement: Writes on hidden graph items

Every `graph.write` route SHALL respond `404`, change nothing and write no `graph_audit_log` row when its target concept or edge is hidden from the caller. A merge MUST require `into_id` and every `from_ids` entry to be visible, and an edge patch that changes an endpoint MUST require the new concept to be visible.

#### Scenario: Reader-admin promotes a hidden edge

- **WHEN** a principal with roles `["admin","reader"]` posts `POST /graph/edges/{id}/promote` for an edge evidenced only by `confidential:legal` content
- **THEN** the response is `404` and the edge's state is unchanged
- **AND** no `graph_audit_log` row is written for the edge

#### Scenario: Merge with a hidden concept

- **WHEN** an admin merges a visible concept and a hidden concept
- **THEN** the response is `404` and neither concept changes
