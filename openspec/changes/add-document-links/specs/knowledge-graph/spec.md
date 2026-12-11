## ADDED Requirements

### Requirement: Declared document links

The system SHALL store each declared link as one `opencg.document_link` row holding the declaring document's entity ID, a link type (`refers_to`, `related_to` or `links_to`), the target reference (`doc_id` or `uri`), where it was declared (`front_matter:<key>` or `markdown`), the `source_revision` when first stored, and the content hash of the text it was parsed from. A link MUST be unique per declaring document, type and target reference, and MUST count as confirmed, with no review.

#### Scenario: A front-matter reference is stored

- **WHEN** a Markdown document with front matter `refers_to: [heloc-parameters]` is ingested at revision `abc123`
- **THEN** a `document_link` row exists with that document's entity ID, `link_type = "refers_to"`, `target_kind = "doc_id"`, `target_ref = "heloc-parameters"`, `declared_in = "front_matter:refers_to"` and `source_revision = "abc123"`

#### Scenario: A relative Markdown link is stored

- **WHEN** `git://handbook/policies/fees.md` contains `[limits](../limits/daily.md#cap)` outside fenced code
- **THEN** a `document_link` row exists with `link_type = "links_to"`, `target_kind = "uri"`, `target_ref = "git://handbook/limits/daily.md"` and `declared_in = "markdown"`

### Requirement: Document link import

On every ingest of a Markdown document with `graph.document_links.enabled` on, the system SHALL replace the document's stored links with the set it now declares, in one transaction that locks the document row and writes nothing if the row's `content_hash` is no longer that of the parsed text. Links still declared MUST be kept, new ones inserted and withdrawn ones deleted. When the stored links already match the declared set at the same content hash, the import MUST write no link or audit row.

#### Scenario: Re-ingest with one link withdrawn and one added

- **WHEN** a document that declared `related: [a, b]` is re-ingested declaring `related: [b, c]`
- **THEN** its links are `related_to b` and `related_to c`
- **AND** the `b` row keeps its original `link_id`, `created_at` and `source_revision`

#### Scenario: Unchanged re-ingest writes nothing

- **WHEN** a document whose declared links are all stored is re-ingested with the same text, at a new git revision
- **THEN** no `document_link` row is inserted, updated or deleted, and no `graph_audit_log` row is written for its links

#### Scenario: Unchanged text with links not yet stored

- **WHEN** a document ingested before `105_document_links.sql` was applied is re-ingested with the same text
- **THEN** its declared links are inserted, each with an audit row

#### Scenario: Edited text with the same declarations

- **WHEN** a document's body text changes but it declares the same links
- **THEN** its links keep their `link_id` and `source_revision`, are bound to the new content hash, and no `graph_audit_log` row is written for them

#### Scenario: A newer run has already upserted the document

- **WHEN** a link import finds, under its lock, that the document's `content_hash` differs from the hash of the text it parsed
- **THEN** it writes no `document_link` or `graph_audit_log` row, and counts `opencg_document_link_writes_total{outcome="stale"}`

#### Scenario: All links withdrawn

- **WHEN** a Markdown document that declared links is re-ingested with none
- **THEN** it has no `document_link` rows

### Requirement: Document link audit

Each document link insertion and deletion made by the ingest-time import SHALL write one `opencg.graph_audit_log` row in the same transaction, with `target_kind = "document_link"` and `target_id` set to the link's ID: from `NULL` to `confirmed` for an insertion, and from `confirmed` to `withdrawn` for a deletion, with the link's fields in `after` or `before`.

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

### Requirement: Current document links

A link SHALL count only while its stored content hash equals its declaring document's present `content_hash`; reads MUST ignore other links. A link MUST NOT be returned when its declaring document is tombstoned.

#### Scenario: Failed import after a content change

- **WHEN** a `confidential:retail` document declaring `refers_to: [x]` is re-ingested as `public` with new text, and its link import fails
- **THEN** no caller is shown its link to `x`

#### Scenario: Reclassified with the same text

- **WHEN** a document is re-ingested with the same text and a new classification
- **THEN** its links stay current, and their visibility follows the new classification

### Requirement: Document link resolution

The system SHALL resolve a link's target when it is read, never at write time, against live documents (document rows, not chunks, with no `tombstoned_at`) in the tenant: a `doc_id` reference resolves only when exactly one live document has that `metadata.doc_id`, and a `uri` reference to the live document with the declaring document's `source` and that `source_uri`. Resolution MUST NOT depend on the caller, and an unresolved or self link MUST NOT be returned.

#### Scenario: Target ingested after the declaring document

- **WHEN** document A declaring `refers_to: [b]` is ingested in one run, and a document with `id: b` is ingested in a later run
- **THEN** reading A's links after the second run returns the link to that document, with no re-ingest of A

#### Scenario: Tombstoned target

- **WHEN** the target of a link is tombstoned
- **THEN** the link is not returned to any caller

#### Scenario: Cross-repository link

- **WHEN** document A in repository `r1` declares `refers_to: [x]`, and the only live document with `id: x` is in repository `r2`
- **THEN** A's link resolves to that document

#### Scenario: Duplicate id breaks a link but never redirects it

- **WHEN** document A in repository `r1` declares `refers_to: [x]`, resolved to a document in `r2`, and a second live document with `id: x` is then ingested in `r1`
- **THEN** A's link to `x` is not returned to any caller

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

`GET /graph/lookup?q=<text>&limit=<n>` (action `graph.read`) SHALL return the caller-visible concepts whose projected name or aliases contain `q`, exact normalised matches first and at most `limit` (1 to 50, default 10), projected as other graph reads project them. It MUST also return, at most `limit`, the caller-visible live documents `q` names, combining every match: by entity ID (a document's, or a chunk's document), by `source_uri` without any `#fragment`, and always by `doc_id`.

#### Scenario: Alias-only match

- **WHEN** a visible concept has the alias "HELOC" from an entitled source, and its name does not contain "heloc"
- **THEN** a lookup of `heloc` lists it, and a caller who can see the concept but not that source does not get it for that term

#### Scenario: Name to concept ID

- **WHEN** a principal with roles `["reader"]` calls `GET /graph/lookup?q=payments%20api` and a visible concept is named "Payments API"
- **THEN** the response's `concepts` lists it first, with the `concept_id` that `GET /graph/traverse` accepts

#### Scenario: Retrieval fragment URI to its document

- **WHEN** a caller looks up `git://opencg-corpus-retail-internal/heloc-methodology.md#chunk=3`
- **THEN** the response's `documents` holds that document

#### Scenario: Chunk ID to its document

- **WHEN** a caller looks up the entity ID of a live chunk whose `content_hash` and `classification` equal its document's
- **THEN** the response's `documents` holds the chunk's document

#### Scenario: Hidden or stale chunk ID looks missing

- **WHEN** a caller looks up the ID of a chunk they are not entitled to under a document they are entitled to, or of a chunk left with an older `content_hash` than its document
- **THEN** the response equals the one for a UUID no entity has

#### Scenario: UUID-shaped doc id

- **WHEN** a document's front-matter `id` is a UUID that is no entity's ID, and a caller entitled to it looks that UUID up
- **THEN** the response's `documents` holds that document

### Requirement: Graph lookup document details

Each returned document SHALL carry its `entity_id`, `source_uri`, `title` and `doc_id`; up to 25 distinct visible, non-tombstoned concepts contributed by the document itself or its live, entitled chunks at its revision; and up to 50 visible links per direction, each with direction, type, `declared_in` and the other document's `entity_id`, `source_uri`, `title` and `doc_id`. Each list MUST be read in a bounded window and capped after entitlement.

#### Scenario: Document with concepts and links

- **WHEN** a caller entitled to everything looks up a document whose chunks contribute "HELOC" and which `refers_to` one document and is `related_to` by another
- **THEN** the document's `concepts` include "HELOC" with its `concept_id`
- **AND** its `links` hold one `outgoing` `refers_to` link and one `incoming` `related_to` link

#### Scenario: Caps ignore hidden links

- **WHEN** a document has 60 outgoing links, the first 30 in read order to documents a caller can't see
- **THEN** that caller gets the 30 visible links

#### Scenario: Code file concepts

- **WHEN** a caller looks up a code file whose symbols the code writer recorded on the file's own entity
- **THEN** the document's `concepts` list those symbols' visible concepts

#### Scenario: A removed chunk no longer contributes

- **WHEN** a document re-ingested with shorter text leaves an old chunk with the previous `content_hash`, whose source row contributed "Legacy Rate"
- **THEN** the document's `concepts` do not list "Legacy Rate" on account of that chunk

### Requirement: Graph lookup entitlement

The lookup SHALL make one entitlement decision per request (`request.tool = "graph.lookup"`) over its candidate concepts, documents, chunks and link endpoints, reading all of them in one database snapshot so each entity is decided on the row its response fields come from. A query matching only hidden material MUST get the same `200` with empty lists as one matching nothing, and a failed decision `503` with the generic `policy_unavailable` body.

#### Scenario: Hidden material only

- **WHEN** a principal with roles `["reader"]` looks up a term that only `confidential:retail` sources use
- **THEN** the response is `200` with empty `concepts` and `documents`

#### Scenario: Hidden document looks missing

- **WHEN** a principal with roles `["reader"]` looks up the `doc_id` of a `confidential:retail` document
- **THEN** the response is `200` with empty `concepts` and `documents`, identical to the response for an `id` no document has

#### Scenario: Reclassification during a lookup

- **WHEN** a chunk is re-ingested from `confidential:retail` to `public` with new text while a `reader`'s lookup is reading
- **THEN** the response shows either the chunk's old revision with the old decision or its new revision with the new decision, never the old revision's concept or document text with the new decision

#### Scenario: One decision per request

- **WHEN** a caller looks up a document with 3 contributing concepts and 6 link endpoints, some hidden
- **THEN** the pipeline sends exactly one entitlement request

#### Scenario: Policy outage

- **WHEN** OPA is stopped and a caller calls `GET /graph/lookup?q=x`
- **THEN** the response is `503` with `code = "policy_unavailable"` and no graph data

### Requirement: Graph lookup query validation

`GET /graph/lookup` SHALL respond `400`, before any lookup query or entitlement request, to a `q` that is empty or over 500 characters after stripping or holds a control character, and to a `limit` outside 1 to 50.

#### Scenario: Query too long

- **WHEN** a caller calls `GET /graph/lookup` with a 501-character `q`
- **THEN** the response is `400` and no lookup query or entitlement request is made

#### Scenario: Limit out of range

- **WHEN** a caller calls `GET /graph/lookup?q=x&limit=0` or `limit=51`
- **THEN** the response is `400`, not `422`

### Requirement: Document link schema readiness

`/readyz` SHALL report not ready, naming `105_document_links.sql`, when `opencg.document_link` does not exist. The script MUST be idempotent, and MUST allow `graph_audit_log.target_kind` values `concept`, `edge`, `vocab`, `kind`, `link` and `document_link`.

#### Scenario: Stack without the script

- **WHEN** the pipeline starts against a database without `opencg.document_link`
- **THEN** `/readyz` returns `503` naming `105_document_links.sql`

#### Scenario: Script applied twice

- **WHEN** `105_document_links.sql` runs twice on the same database
- **THEN** the second run raises no error and changes nothing
