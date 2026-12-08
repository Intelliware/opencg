## ADDED Requirements

### Requirement: Concept kinds

The system SHALL keep concept kinds in `opencg.concept_kind`, each with a name unique per tenant, a definition, aliases, an optional parent kind, an origin and a `candidate`, `confirmed` or `tombstoned` state. A concept SHALL have at most one kind, through a nullable `concept.kind_id`. Code-graph concepts MUST get the built-in, confirmed `Module`, `Class`, `Function` or `Method` kind from their symbol kind.

#### Scenario: Code concepts are kinded on extraction

- **WHEN** the code-graph writer stores a symbol whose `symbol_kind` is `function`
- **THEN** the concept's `kind_id` is the built-in `Function` kind
- **AND** that kind's `state` is `confirmed` and its `origin` is `code`

#### Scenario: A concept is reassigned to another kind

- **WHEN** an admin sends `PATCH /graph/concepts/{id}` with a `kind_id`
- **THEN** the concept's kind changes
- **AND** a `graph_audit_log` row with `target_kind = "concept"` records the old and new `kind_id`
- **AND** a lineage row with activity `edit` names the admin as agent

#### Scenario: Concepts are browsed by kind

- **WHEN** a caller sends `GET /graph/concepts?kind_id=<K>`
- **THEN** only concepts of kind `K` are returned
- **AND** `GET /graph/concepts?unkinded=true` returns only concepts without a kind

### Requirement: Kind induction from newly connected content

The system SHALL induce candidate kinds from a sample of a source's newly ingested chunks and their extracted concepts, with one capped chat call per source per run. Each proposed kind MUST be matched to an existing kind by dedupe key or by embedding similarity at or above the configured threshold before it is created. Induction MUST be best-effort, and its tokens MUST be accounted under stage `kind_induction`.

#### Scenario: A new domain yields candidate kinds

- **WHEN** induction runs for a source with no matching kinds and the model proposes `Payment rail` and `Settlement window`
- **THEN** two `concept_kind` rows exist with `state = "candidate"` and `origin = "induced"`
- **AND** the concepts the model gave as examples have those kinds
- **AND** each kind has a lineage row with activity `kind_induction`

#### Scenario: A similar kind is reused, not duplicated

- **WHEN** the model proposes `Payment network` and a kind `Payment rail` exists whose embedding similarity to it is at or above `kind_similarity`
- **THEN** no new kind is created
- **AND** `Payment network` is added to `Payment rail`'s aliases

#### Scenario: Induction failure leaves the run intact

- **WHEN** the chat model returns invalid JSON during induction
- **THEN** no kind rows are written for that pass
- **AND** `opencg_kind_induction_total{outcome="error"}` increments
- **AND** the ingestion run's status is unchanged

#### Scenario: Induction tokens are accounted

- **WHEN** an induction call completes
- **THEN** `opencg_tokens_total{stage="kind_induction"}` increases by the call's input and output tokens
- **AND** the call's span carries the token counts as attributes

### Requirement: Kind-aware extraction with grounding modes

The text extractor SHALL include the configured number of kinds nearest the chunk's embedding in its prompt and MAY return a kind per concept. In `annotate` mode, an unknown kind name SHALL go through consolidation and may become a candidate kind. In `strict` mode, only confirmed kinds MUST be assigned, and the concept MUST still be written without a kind otherwise.

#### Scenario: Annotate mode grows a kind

- **WHEN** grounding is `annotate` and the extractor returns concept `Interac e-Transfer` with kind `Payment product`, which matches no existing kind
- **THEN** a candidate kind `Payment product` exists
- **AND** the concept's `kind_id` refers to it

#### Scenario: Strict mode rejects an unconfirmed kind

- **WHEN** grounding is `strict` and the extractor returns a concept whose kind is a candidate or unknown
- **THEN** the concept is written with no `kind_id`
- **AND** `opencg_kind_assignments_total{outcome="rejected"}` increments

#### Scenario: The prompt carries a bounded kind subset

- **WHEN** a tenant has 120 kinds and `kinds_per_chunk` is 8
- **THEN** the extraction prompt for a chunk names at most 8 kinds

### Requirement: Graph lineage

The system SHALL record, in the append-only `opencg.graph_provenance` table, one row per activity that creates, reinforces, merges or edits a concept, kind, edge or link. Each row MUST name the activity, its agent (model and prompt version, extractor, or principal), and the catalogue entity or graph element it was derived from. A trigger MUST forbid `UPDATE` and `DELETE`.

#### Scenario: Re-seeing a concept adds lineage

- **WHEN** an existing concept is extracted again from a second chunk
- **THEN** no new concept is created
- **AND** a second `extraction` lineage row cites the second chunk's `entity_id`

#### Scenario: A merge keeps the absorbed concepts' lineage

- **WHEN** an admin merges concept `B` into concept `A`
- **THEN** a `merge` lineage row on `A` has `derived_from_target_id = B`
- **AND** `A`'s lineage trail includes `B`'s earlier rows

#### Scenario: Lineage rows cannot be changed

- **WHEN** any code path attempts to `UPDATE` or `DELETE` a `graph_provenance` row
- **THEN** the database raises an error and the operation fails

#### Scenario: Existing graph rows are backfilled

- **WHEN** the ontology migration runs on a database with existing concepts and edges
- **THEN** each concept has a `backfill` lineage row citing its `source_entity_id`
- **AND** each edge has one `backfill` row per `relationship_evidence` row

### Requirement: Lineage API

The system SHALL expose `GET /graph/lineage/{target_kind}/{target_id}` returning the element's lineage rows, newest first, with each cited entity's source URI, revision, content hash, title and parent document, and following merges to the absorbed elements. Rows citing entities the caller isn't entitled to MUST be withheld and counted.

#### Scenario: A concept traces back to its documents

- **WHEN** a caller requests the lineage of a concept extracted from two chunks of one document
- **THEN** the response lists two `extraction` rows
- **AND** each names the document's source URI and revision, and the model and prompt version that extracted it

#### Scenario: Unentitled sources are withheld

- **WHEN** a reader requests the lineage of a concept also extracted from a confidential chunk they can't see
- **THEN** that row is absent from the response
- **AND** the response's `withheld` count is 1

### Requirement: Concept links

The system SHALL keep typed links in `opencg.concept_link` from a concept to exactly one target: a catalogue entity or an external IRI. Link types come from `opencg.concept_link_vocab`, seeded with `implemented_by`, `documented_in`, `defined_in`, `owned_by` and `mentioned_in`. Links SHALL have the candidate, confirmed and tombstoned lifecycle. `implemented_by` and `implements` MUST join the relationship vocabulary for concept-to-code-symbol edges.

#### Scenario: Extraction proposes a mentioned-in link

- **WHEN** the text extractor creates or reinforces a concept from a chunk
- **THEN** a candidate `mentioned_in` link exists from the concept to the chunk's parent document

#### Scenario: An admin links a concept to an external service

- **WHEN** an admin sends `POST /graph/concepts/{id}/links` with `link_type = "implemented_by"` and a `target_iri`
- **THEN** a confirmed link is stored with that IRI and no `entity_id`
- **AND** a `graph_audit_log` row with `target_kind = "link"` is written

#### Scenario: A link has exactly one target

- **WHEN** a request sets both `entity_id` and `target_iri`, or neither
- **THEN** the request is rejected with `422 Unprocessable Entity`

#### Scenario: A code symbol matching a concept is proposed

- **WHEN** code extraction stores a symbol whose name's dedupe key exactly matches a domain concept's name or alias of at least 4 characters
- **THEN** a candidate `implemented_by` edge exists from the domain concept to the symbol's concept

### Requirement: Entitlement for kinds, links and lineage

Kinds, links and lineage SHALL follow the entitlement rule for concepts. A link MUST be shown only when its concept is shown and its target entity, if any, is entitled to the caller. A candidate kind MUST be shown only when the caller can see at least one concept of that kind. A confirmed kind is shown to every caller with `graph.read`.

#### Scenario: A candidate kind from confidential content is hidden

- **WHEN** a reader lists kinds and a candidate kind's concepts all come from confidential entities they can't see
- **THEN** that kind is absent from the response

#### Scenario: A confirmed kind is visible to every reader

- **WHEN** an owner confirms that kind and the reader lists kinds again
- **THEN** the kind is present, without its concepts

## MODIFIED Requirements

### Requirement: Review, promote, edit, and delete

The admin API SHALL expose endpoints to list, promote, edit, and delete both candidate concepts and candidate edges. Every state transition MUST write a row to `opencg.graph_audit_log` (separate from the retrieval audit log) capturing `actor`, `target_id`, `target_kind ∈ {concept, edge, vocab, kind, link}`, `from_state`, `to_state`, `reason`, `at`, and a JSONB `before` / `after` snapshot. Kinds and links SHALL support the same promote, demote, edit and tombstone operations.

Promotion changes `state` from `candidate` to `confirmed`. Demotion (`confirmed → candidate`) MUST also be supported. Soft-delete (`* → tombstoned`) MUST be supported. `tombstoned` rows MUST NOT appear in traversal or browse responses by default.

#### Scenario: Admin promotes a candidate edge

- **WHEN** an admin posts `POST /graph/edges/{id}/promote` with a reason
- **THEN** the edge's `state` becomes `confirmed`
- **AND** a `graph_audit_log` row is written with `from_state = "candidate"`, `to_state = "confirmed"`, `actor`, `reason`, and the before/after snapshots

#### Scenario: Admin edits an edge type

- **WHEN** an admin posts `PATCH /graph/edges/{id}` with `{type:"defined_in"}` (assume the original type was `mentions`)
- **THEN** the edge's type changes to `defined_in`
- **AND** a `graph_audit_log` row is written with `target_kind = "edge"` and a `before` snapshot containing the old type

#### Scenario: Admin tombstones a concept

- **WHEN** an admin posts `DELETE /graph/concepts/{id}`
- **THEN** the concept's `state` becomes `tombstoned`
- **AND** subsequent `GET /graph/concepts` and `GET /graph/traverse` calls exclude it by default

#### Scenario: Admin confirms a candidate kind

- **WHEN** an admin posts `POST /graph/kinds/{id}/promote` with a reason
- **THEN** the kind's `state` becomes `confirmed`
- **AND** a `graph_audit_log` row is written with `target_kind = "kind"`, `from_state = "candidate"` and `to_state = "confirmed"`

#### Scenario: Admin merges two kinds

- **WHEN** an admin posts `POST /graph/kinds/merge` merging kind `B` into kind `A`
- **THEN** every concept of kind `B` now has kind `A`, and `B` is tombstoned
- **AND** `B`'s name is added to `A`'s aliases
- **AND** a `graph_audit_log` row with `target_kind = "kind"` is written for each kind
