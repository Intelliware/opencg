## ADDED Requirements

### Requirement: Concept kinds

The system SHALL keep concept kinds in `opencg.concept_kind`, each unique per tenant by name, with an optional parent kind, an origin and a `candidate`, `confirmed` or `tombstoned` state. A kind's name, definition and aliases SHALL be `opencg.kind_label` rows. A concept SHALL have at most one kind, through a nullable `concept.kind_id`. Code-graph concepts MUST get the built-in, confirmed `Module`, `Class`, `Function` or `Method` kind from their symbol kind.

#### Scenario: Code concepts are kinded on extraction

- **WHEN** the code-graph writer stores a symbol whose `symbol_kind` is `function`
- **THEN** the concept's `kind_id` is the built-in `Function` kind
- **AND** that kind's `state` is `confirmed` and its `origin` is `code`
- **AND** the assignment's lineage row cites the code file entity

#### Scenario: A concept is reassigned to another kind

- **WHEN** an admin sends `PATCH /graph/concepts/{id}` with a `kind_id`
- **THEN** the concept's kind changes
- **AND** a `graph_audit_log` row with `target_kind = "concept"` records the old and new `kind_id`
- **AND** a lineage row with activity `edit` names the admin as agent

#### Scenario: Concepts are browsed by kind

- **WHEN** a caller sends `GET /graph/concepts?kind_id=<K>`
- **THEN** only concepts whose kind, as visible to that caller, is `K` are returned
- **AND** `GET /graph/concepts?unkinded=true` returns only concepts with no kind visible to that caller

### Requirement: Kind label provenance

Every kind label SHALL record the lineage row that produced it, or none when an owner wrote it or it was seeded with code kinds. A concept's kind assignment SHALL record its lineage row in `concept.kind_provenance_id`. Renaming a kind MUST keep the old name as an alias, and merging kinds MUST move the absorbed kind's labels as confirmed aliases that keep their lineage rows.

#### Scenario: An induced kind's labels cite the induction sample

- **WHEN** induction creates the kind `Payment rail`
- **THEN** its name and definition labels point at the pass's `kind_induction` lineage row
- **AND** that row cites every sampled chunk

#### Scenario: Merging kinds keeps label lineage

- **WHEN** an admin merges kind `B` into kind `A`
- **THEN** `B`'s labels are `A`'s confirmed aliases
- **AND** each keeps the `provenance_id` it had on `B`

### Requirement: Induced alias review

An alias proposed by induction SHALL be stored as a `candidate` label, whatever the kind's state, and MUST NOT appear in the kind's `aliases`, be used for matching, or enter a prompt until an owner promotes it. Promoting or rejecting an alias MUST write a `graph_audit_log` row with `target_kind = "kind"`. A rejected alias MUST NOT be proposed again for that kind.

#### Scenario: An induced alias waits for review on a confirmed kind

- **WHEN** induction proposes `Payment network` and it matches the confirmed kind `Payment rail`
- **THEN** `Payment rail`'s `aliases` don't include `Payment network`
- **AND** a caller with `graph.write` sees it under `candidate_aliases`

#### Scenario: An owner publishes an alias

- **WHEN** an owner sends `POST /graph/kinds/{kind_id}/aliases/{label_id}/promote`
- **THEN** the alias appears in the kind's `aliases` for callers entitled to its inputs
- **AND** a `graph_audit_log` row with `target_kind = "kind"` is written

### Requirement: Kind induction from newly connected content

The system SHALL induce candidate kinds from a sample of a source's newly ingested chunks and the concept text they contributed, with one capped chat call per source and chunk classification per run. Each proposed kind MUST be matched to an existing kind by dedupe key or by embedding similarity at or above the configured threshold before it is created. Induction MUST be best-effort, and its tokens MUST be accounted under stage `kind_induction`.

#### Scenario: A new domain yields candidate kinds

- **WHEN** induction runs in `annotate` mode for a source with no matching kinds and the model proposes `Payment rail` and `Settlement window`
- **THEN** two `concept_kind` rows exist with `state = "candidate"` and `origin = "induced"`
- **AND** the concepts the model gave as examples have those kinds
- **AND** each kind has a lineage row with activity `kind_induction`

#### Scenario: Strict mode assigns no candidate kinds

- **WHEN** induction runs in `strict` mode and the model proposes a new kind `Payment rail`
- **THEN** a candidate kind `Payment rail` exists
- **AND** none of its example concepts has a `kind_id`

#### Scenario: Each classification is induced separately

- **WHEN** a run first creates 25 concepts from `public` chunks and 25 from `confidential:payments` chunks
- **THEN** induction makes two chat calls, one per classification
- **AND** each call's sample contains chunks of one classification only

#### Scenario: A similar kind is reused, not duplicated

- **WHEN** the model proposes `Payment network` and a kind `Payment rail` exists whose embedding similarity to it is at or above `kind_similarity`
- **THEN** no new kind is created
- **AND** `Payment network` is a candidate alias label on `Payment rail`

#### Scenario: Induction failure leaves the run intact

- **WHEN** the chat model returns invalid JSON during induction
- **THEN** no kind rows are written for that pass
- **AND** `opencg_kind_induction_total{outcome="error"}` increments
- **AND** the ingestion run's status is unchanged

#### Scenario: On-demand induction runs where the chat key is

- **WHEN** an admin calls `POST /graph/kinds/induce` with `{"source": "handbook"}` and text extraction is on
- **THEN** the pipeline forwards the request with the caller's credentials to the ingestion service's `POST /ontology/induce`
- **AND** ingestion authorises it as `graph.write`, starts induction for `git://handbook/` in the background and returns `202`
- **AND** the pipeline is given no `OPENCG__PROVIDERS__CHAT__API_KEY`

#### Scenario: On-demand induction without a chat model is refused

- **WHEN** an admin calls `POST /graph/kinds/induce` and extraction is off or no chat model is configured
- **THEN** the response is `409` with `code: extraction_disabled`
- **AND** no induction starts

#### Scenario: Induction tokens are accounted

- **WHEN** an induction call completes
- **THEN** `opencg_tokens_total{stage="kind_induction"}` increases by the call's input and output tokens
- **AND** the call's span carries the token counts as attributes

### Requirement: Kind-aware extraction with grounding modes

The text extractor SHALL include the configured number of eligible kinds nearest the chunk's embedding in its prompt and MAY return a kind per concept. A kind is eligible when its name and definition have no source inputs or cite only chunks of the chunk's classification. In `annotate` mode, an unknown kind name SHALL go through consolidation. In `strict` mode, only confirmed kinds MUST be assigned, and the concept MUST still be written.

#### Scenario: Annotate mode grows a kind

- **WHEN** grounding is `annotate` and the extractor returns concept `Interac e-Transfer` with kind `Payment product`, which matches no existing kind
- **THEN** a candidate kind `Payment product` exists, whose labels cite the chunk
- **AND** the concept's `kind_id` refers to it

#### Scenario: Strict mode rejects an unconfirmed kind

- **WHEN** grounding is `strict` and the extractor returns a concept whose kind is a candidate or unknown
- **THEN** the concept is written with no `kind_id`
- **AND** `opencg_kind_assignments_total{outcome="rejected"}` increments

#### Scenario: The prompt carries a bounded kind subset

- **WHEN** a tenant has 120 kinds and `kinds_per_chunk` is 8
- **THEN** the extraction prompt for a chunk names at most 8 kinds

#### Scenario: Confidential kind text stays out of public prompts

- **WHEN** a kind's name was induced from `confidential:payments` chunks and a `public` chunk is extracted
- **THEN** that kind is not in the chunk's prompt

### Requirement: Graph lineage

The system SHALL record, in the append-only `opencg.graph_provenance` table, one row per activity that creates, reinforces, merges or edits a concept, kind, kind label, edge or link. Each row MUST name the activity and its agent (model and prompt version, extractor, matcher or principal), with its inputs in `opencg.graph_provenance_input`. Triggers MUST forbid `UPDATE` and `DELETE` on both tables.

#### Scenario: Re-seeing a concept adds lineage

- **WHEN** an existing concept is extracted again from a second chunk
- **THEN** no new concept is created
- **AND** a second `extraction` lineage row cites the second chunk's `entity_id`

#### Scenario: A merge keeps the absorbed concepts' lineage

- **WHEN** an admin merges concept `B` into concept `A`
- **THEN** a `merge` lineage row on `A` cites `B` and the source entities `B` had at merge time
- **AND** `A`'s lineage trail includes `B`'s earlier rows

#### Scenario: Lineage rows cannot be changed

- **WHEN** any code path attempts to `UPDATE` or `DELETE` a `graph_provenance` or `graph_provenance_input` row
- **THEN** the database raises an error and the operation fails

#### Scenario: Existing graph rows are backfilled

- **WHEN** the ontology migration runs on a database with existing concepts and edges
- **THEN** each concept has a `backfill` lineage row citing its `source_entity_id`
- **AND** each edge has one `backfill` row per `relationship_evidence` row

### Requirement: Lineage source snapshots

Each lineage input that cites a catalogue entity SHALL copy, when written, the entity's ID, source, source URI, revision, content hash, classification, title and parent document. Lineage MUST report these copies, not the entity's current values, and MUST outlive the entity. Edit rows MUST hold references, not old or new text.

#### Scenario: Lineage keeps the revision it was derived from

- **WHEN** a concept is extracted from a document at revision `r1` and the document is re-ingested at `r2` without mentioning it
- **THEN** the concept's `extraction` row still reports revision `r1` and `r1`'s content hash

### Requirement: Lineage API

The system SHALL expose `GET /graph/lineage/{target_kind}/{target_id}` returning the element's lineage rows, newest first, with each input's snapshot and following merges to the absorbed elements. A target the caller can't see MUST return `404` as if missing. A row MUST be returned only when the caller is entitled to every cited entity and can see every referenced element. The response MUST NOT signal that rows were withheld.

#### Scenario: A concept traces back to its documents

- **WHEN** a caller requests the lineage of a concept extracted from two chunks of one document
- **THEN** the response lists two `extraction` rows
- **AND** each names the document's source URI and revision, and the model and prompt version that extracted it

#### Scenario: Unentitled sources are withheld without a trace

- **WHEN** a reader requests the lineage of a concept also extracted from a confidential chunk they can't see
- **THEN** that row is absent from the response
- **AND** the response has no withheld count or flag, and any total counts only returned rows

#### Scenario: A merge row naming a hidden concept is withheld

- **WHEN** a reader requests the lineage of concept `A`, into which an admin merged concept `B` whose sources were all confidential
- **THEN** the `merge` row naming `B`, and `B`'s earlier rows, are absent from the response

#### Scenario: Old classification still counts

- **WHEN** a chunk was `confidential:payments` when a concept was extracted from it and was later reclassified `public`
- **THEN** a reader without the `payments` role doesn't see that `extraction` row

### Requirement: Concept links

The system SHALL keep typed links in `opencg.concept_link` from a concept to exactly one target: a catalogue entity or an external IRI. Link types come from `opencg.concept_link_vocab`, seeded with `implemented_by`, `documented_in`, `defined_in`, `owned_by` and `mentioned_in`. Links SHALL have the candidate, confirmed and tombstoned lifecycle, and `PATCH /graph/links/{link_id}` SHALL edit a link's type, label or target. Automatic links MUST have evidence rows.

#### Scenario: Extraction proposes a mentioned-in link

- **WHEN** the text extractor creates or reinforces a concept from a chunk
- **THEN** a candidate `mentioned_in` link exists from the concept to the chunk's parent document
- **AND** a `concept_link_evidence` row cites the chunk

#### Scenario: An admin links a concept to an external service

- **WHEN** an admin sends `POST /graph/concepts/{id}/links` with `link_type = "implemented_by"` and a `target_iri`
- **THEN** a confirmed link is stored with that IRI and no `entity_id`
- **AND** a `graph_audit_log` row with `target_kind = "link"` is written

#### Scenario: An admin edits a link

- **WHEN** an admin sends `PATCH /graph/links/{link_id}` with `link_type = "documented_in"`
- **THEN** the link's type changes
- **AND** a `graph_audit_log` row with `target_kind = "link"` holds the before and after snapshots
- **AND** a lineage row with activity `edit` names the admin as agent

#### Scenario: A link has exactly one target

- **WHEN** a create or edit request sets both `entity_id` and `target_iri`, or neither
- **THEN** the request is rejected with `422 Unprocessable Entity`

### Requirement: Name-match implemented-by edges

After code extraction, the system SHALL propose a candidate `implemented_by` edge when a code symbol's name and a domain concept's name or published alias share a dedupe key of at least 4 characters. Each edge MUST have a `symbol` evidence row citing the code file and a `concept` evidence row per source entity whose name or alias matched, plus a `name_match` lineage row. `implemented_by` and `implements` MUST join the relationship vocabulary.

#### Scenario: A code symbol matching a concept is proposed

- **WHEN** code extraction stores a symbol whose name's dedupe key exactly matches an alias that a chunk contributed to a domain concept
- **THEN** a candidate `implemented_by` edge exists from the domain concept to the symbol's concept
- **AND** it has a `symbol` evidence row for the code file and a `concept` evidence row for that chunk

#### Scenario: A match through a confidential alias stays hidden

- **WHEN** the only matching alias came from a confidential chunk and a reader who can see both concepts and the code file lists edges
- **THEN** that `implemented_by` edge is absent from the response

### Requirement: Entitlement for kinds

Kind labels written by a model SHALL be shown only to callers entitled to every entity input of their lineage row; owner-written and code labels follow the kind. A kind MUST be shown only when its name or a confirmed alias is visible, with a hidden parent shown as none. A kind assignment MUST be shown only when the kind is visible and the caller is entitled to every input of its lineage row. Confirming a kind MUST NOT widen who sees it.

#### Scenario: A kind induced from confidential content is hidden

- **WHEN** a reader lists kinds and a kind's name was induced only from confidential chunks they can't see
- **THEN** that kind is absent from the response

#### Scenario: Confirmation doesn't publish a kind

- **WHEN** an owner confirms that kind and the reader lists kinds again
- **THEN** the kind is still absent

#### Scenario: A public concept doesn't reveal its kind

- **WHEN** a reader can see a concept whose kind was induced from confidential chunks
- **THEN** the concept is returned with no `kind_id`

#### Scenario: A published alias makes a kind visible

- **WHEN** an owner promotes an alias induced from public chunks onto that kind
- **THEN** the reader sees the kind under that alias, without the confidential name or definition

### Requirement: Entitlement for links and lineage

Kinds, links and lineage SHALL reuse the concept and edge entitlement rule of `add-graph-entitlement`. A link MUST be shown only when its concept is shown, its target entity, if any, is entitled, and it has no evidence rows or at least one entitled live evidence row. A name-match edge MUST be shown only with an entitled live evidence row in each role. Reads and writes of a hidden kind, link or lineage target MUST respond as for a missing one.

#### Scenario: A link to a hidden document is hidden

- **WHEN** a reader lists the links of a visible concept and one link targets a confidential document
- **THEN** that link is absent from the response

#### Scenario: Editing a hidden kind looks like a missing kind

- **WHEN** a caller with `graph.write` sends `PATCH /graph/kinds/{kind_id}` for a kind hidden from them
- **THEN** the response is `404` with the same body as for a missing kind
- **AND** nothing changes

### Requirement: Ontology schema readiness

The pipeline's `/readyz` SHALL respond `503` when Postgres lacks a table or column that `100_ontology.sql` adds and a graph write depends on, naming the missing objects and `100_ontology.sql`.

#### Scenario: Unapplied ontology script makes the pipeline unready

- **WHEN** an existing volume lacks `opencg.graph_provenance`
- **THEN** the pipeline's `/readyz` responds `503` naming `opencg.graph_provenance` and `100_ontology.sql`

### Requirement: Broader and narrower relationships

The relationship vocabulary SHALL include `broader` and `narrower`, each the other's inverse, after SKOS `broader` and `narrower`, so a concept can be placed under a more general concept. They MUST be created as Apache AGE edge labels in the same migration.

#### Scenario: Vocabulary lists broader and narrower

- **WHEN** a caller sends `GET /graph/vocab` after the migration
- **THEN** the response includes `broader` with inverse `narrower`, and `narrower` with inverse `broader`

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
- **THEN** the kind's `state` becomes `confirmed`, with its name and definition labels but not its candidate aliases
- **AND** a `graph_audit_log` row is written with `target_kind = "kind"`, `from_state = "candidate"` and `to_state = "confirmed"`

#### Scenario: Admin merges two kinds

- **WHEN** an admin posts `POST /graph/kinds/merge` merging kind `B` into kind `A`
- **THEN** every concept of kind `B` now has kind `A`, and `B` is tombstoned
- **AND** `B`'s labels become confirmed aliases of `A`
- **AND** a `graph_audit_log` row with `target_kind = "kind"` is written for each kind
