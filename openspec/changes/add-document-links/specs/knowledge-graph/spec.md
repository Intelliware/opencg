## ADDED Requirements

### Requirement: Declared document links

The system SHALL store each declared link as one `opencg.document_link` row holding the declaring document's entity ID, a link type (`refers_to`, `related_to` or `links_to`), the target reference (`doc_id` or `uri`), where it was declared (`front_matter:<key>` or `markdown`) and the declaring document's `source_revision` when first stored. A link MUST be unique per declaring document, type and target reference, and MUST count as confirmed, with no review.

#### Scenario: A front-matter reference is stored

- **WHEN** a Markdown document with front matter `refers_to: [heloc-parameters]` is ingested at revision `abc123`
- **THEN** a `document_link` row exists with that document's entity ID, `link_type = "refers_to"`, `target_kind = "doc_id"`, `target_ref = "heloc-parameters"`, `declared_in = "front_matter:refers_to"` and `source_revision = "abc123"`

#### Scenario: A relative Markdown link is stored

- **WHEN** `git://handbook/policies/fees.md` contains `[limits](../limits/daily.md#cap)` outside fenced code
- **THEN** a `document_link` row exists with `link_type = "links_to"`, `target_kind = "uri"`, `target_ref = "git://handbook/limits/daily.md"` and `declared_in = "markdown"`

### Requirement: Document link import

On every ingest of a Markdown document with `graph.document_links.enabled` on, the system SHALL replace the document's stored links with the set it now declares, in one transaction: links still declared MUST be left unchanged, new ones inserted and withdrawn ones deleted. Re-ingesting a document whose declared set is unchanged MUST write no link row.

#### Scenario: Re-ingest with one link withdrawn and one added

- **WHEN** a document that declared `related: [a, b]` is re-ingested declaring `related: [b, c]`
- **THEN** its links are `related_to b` and `related_to c`
- **AND** the `b` row keeps its original `link_id`, `created_at` and `source_revision`

#### Scenario: Unchanged re-ingest writes nothing

- **WHEN** a document is re-ingested with the same declared links, at a new git revision
- **THEN** no `document_link` row is inserted, updated or deleted, and no `graph_audit_log` row is written for its links

#### Scenario: All links withdrawn

- **WHEN** a Markdown document that declared links is re-ingested with none
- **THEN** it has no `document_link` rows

### Requirement: Document link audit

Each document link insertion and deletion SHALL write one `opencg.graph_audit_log` row in the same transaction, with `target_kind = "document_link"` and `target_id` set to the link's ID: from `NULL` to `confirmed` for an insertion, and from `confirmed` to `withdrawn` for a deletion, with the link's fields in `after` or `before`.

#### Scenario: Audit rows for an add and a withdrawal

- **WHEN** a document that declared `related: [a, b]` is re-ingested declaring `related: [b, c]`
- **THEN** exactly two `graph_audit_log` rows are written for its links: `related_to a` from `confirmed` to `withdrawn`, and `related_to c` from `NULL` to `confirmed`

### Requirement: Document link import is best effort

The link import SHALL make no model call and MUST run whether text extraction is on or off. It MUST NOT fail the ingest: a failure rolls back that document's link transaction, logs a structured warning naming the document's `source_uri`, increments `opencg_document_link_writes_total{outcome="error"}`, and the ingest continues.

#### Scenario: Extraction off

- **WHEN** a repository is ingested with `providers.extraction.enabled = false`
- **THEN** its Markdown documents' declared links are stored

#### Scenario: Link write failure does not fail the ingest

- **WHEN** the link transaction for one document fails
- **THEN** that document's stored links are unchanged
- **AND** the run succeeds with every document's catalogue rows and vectors written, and `opencg_document_link_writes_total{outcome="error"}` is incremented

### Requirement: Document link resolution

The system SHALL resolve a link's target when it is read, never at write time, against live documents (document rows, not chunks, with no `tombstoned_at`) in the tenant: a `doc_id` reference matches documents whose `metadata.doc_id` equals it, and a `uri` reference the document whose `source_uri` equals it. A link MUST NOT be returned when it is unresolved, resolves to its declaring document, or its declaring document is tombstoned.

#### Scenario: Target ingested after the declaring document

- **WHEN** document A declaring `refers_to: [b]` is ingested in one run, and a document with `id: b` is ingested in a later run
- **THEN** reading A's links after the second run returns the link to that document, with no re-ingest of A

#### Scenario: Tombstoned target

- **WHEN** the target of a link is tombstoned
- **THEN** the link is not returned to any caller

### Requirement: Ambiguous link references

When a link's reference matches more than one live document, only the matches in the declaring document's repository SHALL count, and the link MUST resolve only if exactly one remains. Resolution MUST NOT depend on the caller.

#### Scenario: Duplicate id breaks a link but never redirects it

- **WHEN** document A in repository `r1` declares `refers_to: [x]`, and live documents with `id: x` exist in repositories `r2` and `r3`
- **THEN** A's link to `x` is not returned to any caller

#### Scenario: Duplicate id resolved within the declaring repository

- **WHEN** document A in repository `r1` declares `refers_to: [x]`, and live documents with `id: x` exist in `r1` and in `r2`
- **THEN** A's link resolves to the document in `r1`

### Requirement: Document link visibility

A resolved link SHALL be returned only when the caller is entitled to both its declaring and its target document, in the request's single `opencg.entitlement` decision. A response MUST NOT reveal the existence, entity ID, source URI, title, `doc_id` or classification of a document the caller is not entitled to, MUST NOT show that a link was withheld or unresolved, and MUST NOT include either document's classification.

#### Scenario: Internal document refers to a confidential one

- **WHEN** an `internal` document declares `refers_to: [heloc-parameters]`, which resolves to a `confidential:retail` document
- **AND** a principal with roles `["reader"]` looks up the internal document
- **THEN** the response lists no link to `heloc-parameters` and is identical to the response for the same document with that declaration removed
- **AND** a principal with roles `["reader","retail"]` sees the link with the target's `entity_id`, `source_uri`, `title` and `doc_id`

#### Scenario: Incoming link from a hidden document

- **WHEN** a `confidential:retail` document links to a `public` document, and a principal with roles `["reader"]` looks up the public document
- **THEN** the response lists no incoming link from the confidential document

### Requirement: Graph lookup

`GET /graph/lookup?q=<text>&limit=<n>` (action `graph.read`) SHALL return the caller-visible concepts whose projected name or aliases contain `q`, exact normalised matches first and at most `limit` (1 to 50, default 10), projected as other graph reads project them. It MUST also return the caller-visible live documents `q` names: by entity ID (a document's, or a chunk's document), by `source_uri` without any `#fragment`, or by `doc_id`.

#### Scenario: Name to concept ID

- **WHEN** a principal with roles `["reader"]` calls `GET /graph/lookup?q=payments%20api` and a visible concept is named "Payments API"
- **THEN** the response's `concepts` lists it first, with the `concept_id` that `GET /graph/traverse` accepts

#### Scenario: Retrieval fragment URI to its document

- **WHEN** a caller looks up `git://opencg-corpus-retail-internal/heloc-methodology.md#chunk=3`
- **THEN** the response's `documents` holds that document

#### Scenario: Chunk ID to its document

- **WHEN** a caller looks up the entity ID of a chunk
- **THEN** the response's `documents` holds the chunk's document

### Requirement: Graph lookup document details

Each document the lookup returns SHALL carry its `entity_id`, `source_uri`, `title` and `doc_id`; up to 25 visible concepts that its chunks contribute to through sources bound to their current revision; and up to 50 visible links per direction, each with its direction, type, `declared_in` and the other document's `entity_id`, `source_uri`, `title` and `doc_id`. Every cap MUST apply after entitlement.

#### Scenario: Document with concepts and links

- **WHEN** a caller entitled to everything looks up a document whose chunks contribute "HELOC" and which `refers_to` one document and is `related_to` by another
- **THEN** the document's `concepts` include "HELOC" with its `concept_id`
- **AND** its `links` hold one `outgoing` `refers_to` link and one `incoming` `related_to` link

#### Scenario: Caps ignore hidden links

- **WHEN** a document has 60 outgoing links, the first 30 in read order to documents a caller can't see
- **THEN** that caller gets the 30 visible links

### Requirement: Graph lookup entitlement

The lookup SHALL make exactly one entitlement decision per request, over its candidate concepts, documents, chunks and link endpoints. A query matching only hidden material MUST get the same `200` with empty lists as one matching nothing. A failed decision MUST get `503` with the generic `policy_unavailable` body, and a `q` that is empty or over 500 characters after stripping MUST get `400` before any lookup.

#### Scenario: Hidden document looks missing

- **WHEN** a principal with roles `["reader"]` looks up the `doc_id` of a `confidential:retail` document
- **THEN** the response is `200` with empty `concepts` and `documents`, identical to the response for an `id` no document has

#### Scenario: One decision per request

- **WHEN** a caller looks up a document with 3 contributing concepts and 6 link endpoints, some hidden
- **THEN** the pipeline sends exactly one entitlement request

#### Scenario: Policy outage

- **WHEN** OPA is stopped and a caller calls `GET /graph/lookup?q=x`
- **THEN** the response is `503` with `code = "policy_unavailable"` and no graph data

#### Scenario: Query too long

- **WHEN** a caller calls `GET /graph/lookup` with a 501-character `q`
- **THEN** the response is `400` and no lookup query or entitlement request is made

### Requirement: Document link schema readiness

`/readyz` SHALL report not ready, naming `105_document_links.sql`, when `opencg.document_link` does not exist. The script MUST be idempotent, and MUST allow `graph_audit_log.target_kind` values `concept`, `edge`, `vocab`, `kind`, `link` and `document_link`.

#### Scenario: Stack without the script

- **WHEN** the pipeline starts against a database without `opencg.document_link`
- **THEN** `/readyz` returns `503` naming `105_document_links.sql`

#### Scenario: Script applied twice

- **WHEN** `105_document_links.sql` runs twice on the same database
- **THEN** the second run raises no error and changes nothing
