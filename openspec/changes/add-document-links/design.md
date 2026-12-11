## Context

See proposal.md for why. The current state that shapes the approach:

- **Documents and chunks.** The git connector yields one `GitDocument` per file. `pipeline_runner.py` upserts it as a document row (`parent_entity_id IS NULL`, `source_uri = git://<repo>/<path>`) and then upserts its chunks under it with the same `content_hash` and `classification`. `CatalogStore.insert_entity` upserts on `(tenant, source, source_uri)`, so a re-ingested document keeps its entity ID and its `metadata` is overwritten. Document metadata today is `{path, ext, size}`.
- **Front matter.** `connectors/git.py` reads front matter only for the title (`document_title`, YAML `BaseLoader`, so every scalar is a string). Nothing else in it is kept.
- **The corpus.** Juniper Bay v1.0.0 (verified on the local clone, 2026-12-11) has 1,549 Markdown documents, each with a unique front-matter `id`. `refers_to` appears in 937 documents (1,499 references) and `related` in all of them (6,744 references); every reference names an existing `id`. 619 `refers_to` references go from a `public` or `internal` document to a `confidential:*` one. `policies` (2,913 references) also names documents; `systems` names systems, not documents. The corpus has no relative Markdown links, but ordinary documentation repositories do. `make demo-seed` ingests each `corpus/<division>/<class>/` folder as its own repository, so most links cross repositories.
- **Graph entitlement** (`add-graph-entitlement`, this change's base). `graph/entitlement.py` `entitle_graph` loads concept sources and edge evidence, sends every entity behind them to `opencg.entitlement` in one OPA call, and returns a `GraphView` that projects concepts and edges for the caller. Hidden items look missing, nothing says that something was withheld, and an OPA failure is the generic `503 policy_unavailable`. `policy.entitle_entities` is the shared call.
- **Domain ontology** (`add-domain-ontology`, #27, stacked on the same base). It adds `concept_link` (a concept to a catalogue entity or an external IRI: `implemented_by`, `documented_in`, `defined_in`, `owned_by`, `mentioned_in`), with candidate and confirmed states and evidence, and widens `graph_audit_log.target_kind` to `concept, edge, vocab, kind, link`. Its `entitle_graph` gains keyword arguments, one of them `entity_ids`, and `GraphView` gains `entity_entitled(entity_id)`.
- **Supersession** (`add-supersession-aware-retrieval`, #43, draft). It records front-matter `id` as `metadata.doc_id` (and `supersedes`, `superseded_by`, `version`, `effective`) with a shared `_front_matter_fields` parser, resolves supersession at query time from metadata, and leaves graph edges out (its open question 1: "Should `add-document-links` import front-matter `supersedes` links as confirmed graph edges? Default: no").
- **The MCP server** advertises five tools. `traverse_graph` needs a concept ID, and nothing an agent can call returns one: `retrieve_for_context` returns entity IDs and source URIs, not concepts.
- **Graph writes and audit.** Admin graph writes insert `graph_audit_log` rows through `storage/graph.py _insert_graph_audit`. The ingestion writers (`text_graph_writer.py`, `graph_writer.py`) write no audit rows today.
- **Schema delivery.** `infra/postgres/init/*` runs only on a new volume; `storage/schema.py REQUIRED` makes `/readyz` name a missing script. `085_` is `add-graph-entitlement`'s, `090_` grants, `095_` is #43's and `100_` is #27's.

## Goals / Non-Goals

**Goals:**

- Every link a Markdown document declares, by front-matter key or relative Markdown link, is stored once, with where it was declared and the revision it came from, and kept in step with the document on re-ingest.
- A link reaches a caller only when the caller may read both documents, and never reveals the existence, title or classification of a document the caller can't read.
- An agent can turn a concept name or a document reference into graph IDs, see a document's concepts, and follow its links, through one MCP tool.
- `add-graph-enriched-retrieval` can read links for any set of documents and decide them inside retrieval's one entitlement call, without touching the table itself.

**Non-Goals:**

- Changing `/retrieve`. Graph context in retrieval is `add-graph-enriched-retrieval`.
- Supersession. `supersedes` and `superseded_by` stay with #43 (D10).
- Links in non-Markdown files, wiki links (`[[page]]`), reference-style Markdown links, or links to external URLs.
- Inferring links from prose, or proposing links with a model. Only declared links count.
- Admin UI pages for links. The lookup route serves the MCP tool; an admin view can follow (`add-ontology-admin-ui` covers graph administration).
- Editing or deleting declared links by hand. The document is the source of truth; change it and re-ingest.

## Decisions

### D1. Document links are their own table, alongside concept edges and concept links

A declared link joins two **documents**. The graph already has two kinds of connection, and neither fits:

| Connection | Joins | Table | Origin |
|---|---|---|---|
| Relationship edge | concept → concept | `relationship_edge` (mirrored in AGE) | extracted, reviewed |
| Concept link (#27) | concept → entity or IRI | `concept_link` | proposed or manual, reviewed |
| Document link (this change) | document → document | `document_link` | declared by the author |

Making documents into concepts would duplicate thousands of catalogue rows into the graph, which #27's D9 already rejected. A concept link's subject is a concept, and a document isn't one. So declared links get `opencg.document_link`, and the lookup route (D7) is the bridge between the two worlds: it gives a document's concepts and a concept's IDs.

The link types reuse the graph's vocabulary where the meaning is the same:

- `related_to`: from front-matter `related`. Same name and meaning as the seeded, undirected `relationship_vocab` entry.
- `refers_to`: from front-matter `refers_to`. The document relies on the target for its content, as a methodology relies on its parameter schedule. No existing name means this: `depends_on` is about systems, `mentions` and #27's `mentioned_in` are about passing references, and `defined_in` is about where a concept is defined.
- `links_to`: a relative Markdown link. It says only that the author linked the file.

The three types are a `CHECK` constraint, not a foreign key to `relationship_vocab`. Adding a type needs parsing code anyway, and seeding `refers_to` and `links_to` into `relationship_vocab` would create AGE edge labels and offer them to the text extractor for concept edges, where they don't belong.

Declared links are **confirmed**. The author made them, so there is no candidate state and no review queue, as the roadmap item says. There is no `state` column: every stored row is a confirmed link, and a withdrawn one is deleted (D4).

*Alternatives:* a `relationship_edge` between per-document concepts: it needs a concept per document, which pollutes concept lists and traversal. #27's `concept_link` with a document as the target: there is no concept at the source end. Resolving links from metadata at query time only, as #43 does for supersession: it can't hold Markdown links, gives no audit trail of what was declared when, and the reverse lookup ("which documents refer to this one") needs a key per link type in a JSONB containment index.

### D2. What counts as a declaration

The parser runs on Markdown files (`.md`, `.markdown`) only. It reads two kinds of declaration.

**Front-matter keys.** `graph.document_links.front_matter_keys` maps a key to a link type; the default is `{refers_to: refers_to, related: related_to}`. The value is a string or a list of strings. Each item is stripped; an item that is not a string, is empty, longer than 200 characters, holds a control character, or is a YAML null spelling (`null`, `Null`, `NULL`, `~`, which `BaseLoader` reads as strings) is skipped. The first 100 valid items per key are kept. Each names a target by its front-matter `id`.

`policies` also names documents in the corpus, but it is not a default: an operator can add `policies: refers_to` in `opencg.yaml` (open question 2).

**Relative Markdown links.** With `graph.document_links.markdown_links` on (the default), inline links `[text](target)` and `[text](<target>)` outside front matter and fenced code are read; images (`![…](…)`) are not. A target is skipped when it:

- has a URL scheme (`https:`, `mailto:` and so on) or starts with `//`, `/` or `#`;
- after removing `#fragment` and `?query` and percent-decoding, resolves outside the repository root;
- is empty.

An unbracketed target followed by a title (`[t](a.md "Title")`, `'Title'` or `(Title)`) keeps only the target. A target that holds a control character after percent-decoding (PostgreSQL rejects NUL in text) or whose resolved URI is over 2,000 characters is skipped. The rest resolve against the declaring file's directory to `git://<repo>/<path>`, the target document's `source_uri`. The first 500 per document are kept. Any target file counts, not only Markdown, since every ingested file has a document row.

A declaration naming the declaring document itself (its own `id` or its own `source_uri`) is skipped. Two declarations with the same type and target are one link, keeping the first `declared_in`.

`declared_in` records where the link came from: `front_matter:<key>` or `markdown`.

*Alternatives:* reference-style links and wiki links are rarer in documentation repositories and need a second parser; they can be added later without a schema change. Resolving Markdown links by file name rather than path is ambiguous across folders.

### D3. Schema: `opencg.document_link`

```sql
CREATE TABLE IF NOT EXISTS opencg.document_link (
  link_id          UUID PRIMARY KEY,
  tenant           TEXT NOT NULL,
  source_entity_id UUID NOT NULL REFERENCES opencg.entity(entity_id) ON DELETE CASCADE,
  link_type        TEXT NOT NULL CHECK (link_type IN ('refers_to','related_to','links_to')),
  target_kind      TEXT NOT NULL CHECK (target_kind IN ('doc_id','uri')),
  target_ref       TEXT NOT NULL,
  declared_in      TEXT NOT NULL,
  source_revision  TEXT,
  source_content_hash TEXT NOT NULL,
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (source_entity_id, link_type, target_kind, target_ref)
);
CREATE INDEX IF NOT EXISTS document_link_target_ix
  ON opencg.document_link (tenant, target_kind, target_ref);
CREATE INDEX IF NOT EXISTS entity_doc_id_ix
  ON opencg.entity (tenant, (metadata->>'doc_id'))
  WHERE parent_entity_id IS NULL AND tombstoned_at IS NULL
    AND (metadata->>'doc_id') IS NOT NULL;
GRANT SELECT, INSERT, UPDATE, DELETE ON opencg.document_link TO CURRENT_USER;
```

The script runs in one transaction (`BEGIN; … COMMIT;`).

`link_id` is `uuid5(tenant, source_entity_id, link_type, target_kind, target_ref)`, so the same declaration always has the same ID. A link stores the **reference**, not the target's entity ID (D5). `source_revision` is the declaring document's `source_revision` when the link was first declared. `source_content_hash` is the content hash of the document text the link was parsed from (D4).

`ON DELETE CASCADE` only matters when a document row is purged. No route purges documents today; a purge removes the document and its link rows together, and is audited, if ever, by whatever purges the document. Withdrawal audit rows (D4) cover ingest-time reconciliation only. Tombstoning keeps the rows and reads ignore them (D5).

The same script widens `graph_audit_log.target_kind` to `concept, edge, vocab, kind, link, document_link`, dropping and re-adding the check as `graph_audit_log_target_kind_check` (the name PostgreSQL gave `050_`'s inline check, which #27's script also uses). The baseline `entitlement-audit` spec fixes the allowed values, so this change modifies that requirement, and `GraphAuditRow.target_kind` widens in both shared packages. It includes #27's `kind` and `link`, so applying the scripts in numeric order (`100_` then `105_`, as a new volume does) leaves both writers working, and re-applying `105_` restores the union. #27's script as it stands on its branch lists only `concept, edge, vocab, kind, link`; applied *after* `105_` on a stack that already has `document_link` audit rows, its `ADD CONSTRAINT` would fail. So whichever of the two changes merges second must make its own script keep the union of both (tasks 1.2), and `docs/OPERATIONS.md` tells operators to apply scripts in numeric order.

`storage/schema.py REQUIRED` gains `("opencg", "document_link", None): "105_document_links.sql"`, so both the pipeline's and the ingestion service's `/readyz` name the script on a stack that hasn't applied it. The script is idempotent: `IF NOT EXISTS`, and the constraint is dropped and re-added.

### D4. Import at ingest: replace the declared set, audited, best effort

For every Markdown document, after its document row is upserted and before its chunks, `pipeline_runner.py` calls `write_document_links(catalog, tenant, document_entity_id, content_hash, source_revision, links, correlation_id)` in a new `opencg_ingestion/document_links.py`. In one transaction it:

1. locks the document row (`SELECT content_hash … FOR UPDATE`), so two runs over the same document serialise;
2. checks that the row's `content_hash` is still the hash of the text the links were parsed from. If it isn't, a newer run has already upserted the document, so this run writes nothing and counts `outcome="stale"`; the newer run imports its own links;
3. loads the document's existing links;
4. inserts the declared links that aren't stored (`ON CONFLICT DO NOTHING`);
5. deletes the stored links that are no longer declared;
6. sets `source_content_hash` on links still declared whose binding differs (the text changed but kept the declaration);
7. writes one `graph_audit_log` row per insertion and deletion.

When a document's stored links already match its declared set at the same content hash, a re-ingest therefore writes nothing. A re-ingest of unchanged text whose links aren't all stored yet (the migration was just applied, the switch was just turned on, a key was added, or an earlier import failed) imports the missing ones, which is how existing content gets its links. In every case and `source_revision` keeps the revision that first declared the link. Rebinding a kept link (step 6) is not a state change and writes no audit row. A Markdown document that now declares nothing has all its links deleted. Non-Markdown documents are never touched.

Audit rows: `actor = "ingestion"`, `target_kind = "document_link"`, `target_id = link_id`; an addition is `from_state NULL → to_state "confirmed"`, `reason = "declared"`, `after` = the link's fields; a withdrawal is `"confirmed" → "withdrawn"`, `reason = "no longer declared"`, `before` = the link's fields. Both carry the run's correlation ID in their JSON. The transaction's audit writes count under `opencg_audit_writes_total{log="graph"}` (`record_audit_write`), as the admin graph writes do. `graph_audit_log` is append-only and readable only by database users; no route returns it.

The import needs no model call, so it runs whether or not text extraction is on, gated only by `graph.document_links.enabled` (default on). It is best effort, like extraction: any failure rolls back that document's transaction, logs a structured warning naming the document's `source_uri`, increments `opencg_document_link_writes_total{outcome="error"}` and lets the ingest continue. A success increments `{outcome="ok"}`, and `opencg_document_links_changed_total{change="added"|"removed"}` counts the rows. Both are counters, as ingestion's multiprocess mode requires.

**A link is current only while its `source_content_hash` equals its declaring document's present `content_hash`**, and reads ignore links that aren't (D5). The catalogue upsert commits before the link transaction, so without this binding a failed, skipped or disabled import after a content change would leave the old revision's declarations attached to the new text: a confidential revision's links would then show on a document reclassified as public with new content. With it, the old links vanish the moment the new text lands, and the new ones appear when the import succeeds.

Links aren't bound to classification, unlike `concept_source`. A reclassification with unchanged text keeps the declarations, which are in the text every newly entitled reader can read, and visibility is decided from both documents' current rows on every read (D6), so it takes effect immediately.

*Alternatives:* writing links after the chunk loop: putting them before means a chunk or extraction failure later in the document can't skip them. Invalidating links by deleting them in the catalogue upsert, as `add-graph-entitlement` does for contributions: it would put link code in `CatalogStore`, and the binding alone already hides stale rows.

### D5. Targets resolve when read, against live documents

A link stores a reference; reads resolve it, for any set of documents, in one query per direction:

- Only current links count (D4), from live declaring documents (`parent_entity_id IS NULL`, `tombstoned_at IS NULL`).
- A `doc_id` reference resolves when **exactly one** live document row in the tenant has `metadata->>'doc_id'` equal to it, whatever its source or repository. Two or more holders leave the link unresolved.
- A `uri` reference resolves to the live document row with the declaring document's `source` and that `source_uri`, which `entity_source_uri_uq` makes unique.
- A link whose target is unresolved or is the declaring document is not returned.

The result is caller-independent: who is asking never changes where a link points. A front-matter `id` is a tenant-wide name, as the corpus uses it (its links cross repositories, and no two documents share an `id`). So a second document claiming an `id` breaks every link to it rather than moving any of them: there is no preference rule for a newcomer to win. A link moves only when its one holder is tombstoned and another document then takes the `id`, which is a deliberate re-assignment.

Because nothing is resolved at write time, ingestion order doesn't matter: a link appears as soon as its target is ingested and disappears when either end is tombstoned, with no upkeep.

Outgoing links of a set are the rows declared by its documents. Incoming links are the rows whose `target_ref` is one of the set's `doc_id`s or `source_uri`s, kept only when they resolve, under the same rule, to a document in the set.

*Alternatives:* resolving at write time into a target entity ID fails when the target is ingested later, which is the normal case in the corpus (divisions are separate repositories), and goes stale on tombstoning. Preferring a match in the declaring document's repository (the first draft, and #43's scope rule) lets a later same-repository duplicate take over a cross-repository link, and depends on the repository name in the URI, which the git connector derives from the URL's last path segment, so two origins can share it. Resolving an ambiguous reference to whichever match the caller can see would never reveal a hidden duplicate, but it would let anyone who can add a document with a copied `id` redirect links for readers; see Risks.

### D6. A link is visible only when the caller may read both documents

A resolved link is visible when both its declaring and its target document are in the request's entitlement decision's allowed set. A pure function, `graph/document_links.py visible_links(links, entitled)`, applies this. The rows it takes carry both endpoints' `entity_id`, `classification`, `source` and `source_uri`, the shape `entitle_entities` takes.

Hidden and unresolved links are simply absent: no count, flag, placeholder or partial row. A visible link shows the other document's `entity_id`, `source_uri`, `title` and `doc_id`, the link type, its direction and `declared_in`; never a classification.

A caller entitled to the declaring document can already read its raw front matter, so they may know the reference string (`refers_to: [heloc-parameters]`). The API adds nothing to that: it never says whether the reference resolves, what it resolves to or who may see it.

### D7. `GET /graph/lookup` resolves names and document references

`GET /graph/lookup?q=<text>&limit=<1–50, default 10>`, action `graph.read`, in a new `graph/lookup_routes.py`. `q` must be 1 to 500 characters after stripping and hold no control characters, and `limit` an integer from 1 to 50; the handler checks both itself and answers `400` before any lookup (FastAPI's `Query` bounds would give `422`).

**Concepts.** A lookup-specific query reads up to `graph.list_scan_limit` concepts (not tombstoned) whose stored name, owner-set name, owner-set aliases, or any source's name or aliases contain `q`, case-insensitively, in the same order as `GET /graph/concepts`. `q` is whitespace-normalised and its `ILIKE` wildcards (`%`, `_`, `\`) are escaped, so it matches literally. They are projected for the caller (add-graph-entitlement D4), and only those whose *projected* name or aliases contain `q` are kept, so a term that matches only text the caller can't see gives the same result as no match. Exact matches on the normalised projected name or an alias come first, then the scan order; the first `limit` are returned as `ConceptListItem`s, with the `concept_id` that `traverse_graph` takes. The existing `list_concepts` search, which ignores aliases, is left unchanged for `GET /graph/concepts`.

**Documents.** `q` is tried as every kind of document reference at once, and the matches are combined:

- if `q` is a UUID: the live document with that entity ID, or the live document of a live chunk with that ID (retrieval returns chunk IDs). A chunk counts only when its `content_hash` and `classification` equal its document's (a chunk the latest ingest no longer emitted keeps its old values), and both the chunk and the document must be entitled, so a hidden or stale chunk ID behaves like a missing one;
- if `q` contains `://`: the live document whose `source_uri` equals `q` with any `#fragment` removed (retrieval's fragment URIs carry `#chunk=N`);
- always: live documents whose `doc_id` equals `q`, so any accepted `doc_id` is reachable, even one shaped like a UUID or a URI.

Up to `limit` matching documents are read, ordered by `source_uri`, and the visible ones are returned. A lookup by entity ID or URI matches at most one document, and a `doc_id` normally one, so the window rarely matters. Each document comes with:

- `entity_id`, `source_uri`, `title` and `doc_id`;
- `concepts`: up to 25 distinct visible concepts the document contributes to, each listed once however many of its chunks mention it. The query scans up to 100 `concept_source` rows, ordered by `last_seen_at` descending then `concept_id`, of concepts that aren't tombstoned, whose entity is either the document itself (the code writer records a code file's symbols on the file's own row) or a live chunk of it whose `content_hash` and `classification` equal the document's, and whose source row is bound to that entity's revision. A concept is listed when it is visible and its contributing entity is entitled. Each is `{concept_id, name}`, the projected name;
- `links`: up to 50 visible links per direction (D5, D6), as `{direction, type, declared_in, document: {entity_id, source_uri, title, doc_id}}`. The query reads a window of up to 100 resolved link rows per direction and document, ordered by type and the other document's `source_uri`, then filters.

**Bounded windows.** As with graph lists (add-graph-entitlement D7), every list is read in a bounded, deterministic window before entitlement and capped after it, and the response never says whether a window was cut short. Hidden rows therefore can't be counted, but a caller can miss visible rows that lie beyond a window full of hidden ones. At the windows above, the document side sends at most `limit × (2 + 100 + 200)` entities to OPA (the document, a matched chunk, contributing chunks, and link endpoints): about 3,000 at the default `limit` and 15,000 at 50, and a few hundred for a typical one-document lookup. The concept side adds every source of every candidate concept, as `GET /graph/concepts` already does over its scan window (add-graph-entitlement D13). If the OPA call becomes slow, deciding once per distinct `(classification, source, source_uri)`, which add-graph-entitlement's risks already name, applies here unchanged. The corpus's busiest document has well under 100 incoming links.

**Tracing.** The route runs in a `pipeline.graph_lookup` span (as `traverse` does with `pipeline.graph_traverse`) carrying the correlation ID and the match counts, and records `opencg_stage_latency_seconds{stage="graph_lookup"}`.

**One snapshot, one decision.** Every read the route makes runs on one connection in one read-only `REPEATABLE READ` transaction: the concept candidates, the document, chunk, link and contributing-source queries, and `load_entitlement_inputs` for the concepts' sources. OPA decides per entity ID, so if two reads could see an entity at different revisions, the decision might follow one and the response the other. With one snapshot, every entity has one row: it is both the OPA input and the source of every field shown for it. The transaction stays open across the one OPA call, which is bounded by the policy client's timeout.

The route calls `entitle_graph(tool="graph.lookup", concept_ids=…, entity_rows=…, conn=conn)` once. This change adds three things to `graph/entitlement.py` and the store: an `entity_rows` keyword argument, whose rows join the one decision as given; a `conn` keyword argument that `entitle_graph` passes to `GraphStore.load_entitlement_inputs`, which gains an optional `conn` and otherwise acquires its own connection as today; and `GraphView.entity_entitled(entity_id)`. The method has #27's name and meaning. The argument differs from #27's `entity_ids`, which reloads entity rows, because this route must decide on the rows it shows. `graph.lookup` joins `GRAPH_TOOLS`; the shipped policy doesn't read `request.tool`, so OPA is unchanged. `add-graph-entitlement`'s "Graph entitlement decisions" requirement lists the graph tool names; until it is archived this change states `graph.lookup` in its own requirement, and if it is archived first, this change's archive adds `graph.lookup` to that requirement (tasks 8.1).

A hidden document or concept is absent, so a query that matches only hidden material gets the same `200` with empty lists as one that matches nothing. An OPA failure is the generic `503`.

The route returns `ConceptListItem` for concepts, so a later projection change (#27's kinds) reaches it without edits here.

*Alternatives:* a separate route per question (`/graph/documents/{id}/links`, `/graph/concepts?name=`) is more REST-like but costs an agent several tool calls for one hop; the MCP tool would wrap them anyway. Title search for documents overlaps `retrieve_for_context`, which already finds documents by content; the lookup takes the references retrieval returns. Widening `list_concepts` to aliases would change `GET /graph/concepts`, which is outside this item.

### D8. MCP tool `opencg/lookup_graph`

`opencg/lookup_graph {query: string, limit?: integer 1–50}` forwards to `GET /graph/lookup` with the caller's own token, as `traverse_graph` does, and returns the pipeline's JSON. The tool checks the pipeline's own rules first (a `query` of 1 to 500 characters after trimming with no control characters, an integer `limit` from 1 to 50), so bad arguments are `invalid_arguments` before any pipeline call rather than a pipeline `400` reported as an error. The description tells the agent what to pass: a concept name, or a document's `entity_id`, `source_uri` or front-matter `id` from `retrieve_for_context`; and what it gets back: concept IDs for `traverse_graph`, and the document's concepts and declared links.

`OPENCG__MCP__GRAPH_LOOKUP` (default `true`, D12) controls it. `config.ts` accepts only unset or empty, `true` or `false` (any case) and refuses to start on any other value, so a typo can't silently leave the tool on during a benchmark run. The compose file passes it to `mcp-server`, and `.env.example` documents it. The tool list becomes a function of the config, used by `server.ts` for `tools/list`, by `callTool` for dispatch and by `toolLabel` for the `opencg_requests_total{tool}` label and the `mcp.<tool>` span name, so both transports list and dispatch the same set and a disabled tool is labelled `unknown`. When `false`, the tool isn't listed and a call is handled exactly like any other unknown tool name (`UnknownToolError`, counted as `rejected`, with the error code the server already gives unknown tools). With it on, the surface is six tools on both transports.

### D9. A seam for `add-graph-enriched-retrieval`

That item adds one hop of confirmed graph context to retrieval, inside retrieval's single OPA call. This change gives it two pieces and nothing more:

- `storage/document_links.py load_document_links(conn, tenant, document_ids, direction, per_document)`: current, resolved links for any set of documents (D5), each row with both endpoints' entity fields. `per_document` caps each document's window separately (`ROW_NUMBER() OVER (PARTITION BY` the document `ORDER BY` link type, the other document's `source_uri`, `link_id)`), so one highly linked document can't starve the rest of a batch.
- `graph/document_links.py visible_links(links, entitled)`: D6 as a pure function, where `entitled` is a predicate on entity IDs (`GraphView.entity_entitled`, or `allowed.__contains__` for an `Entitlement`).

Retrieval can add the link endpoints to its own candidates for its one `entitle_entities` call and apply `visible_links` to the result. It never reads `document_link` directly, and this change makes no retrieval edit.

### D10. Supersession and `doc_id` stay aligned with #43

`supersedes` and `superseded_by` are not link keys: the config loader rejects them, along with `id` and `title`, in `front_matter_keys`. #43 resolves supersession from metadata and decided (its open question 1) that graph edges aren't its source of truth.

Both changes need the front-matter `id`. This change stores it as `metadata.doc_id` with #43's rules (a string of 1 to 200 characters after stripping, YAML null spellings absent) plus one more: a value holding a control character is left out. PostgreSQL rejects `\u0000` in JSONB, so without that rule a document whose `id` contains NUL would fail its catalogue upsert. Link references (D2) get the same rule. #43's parser should adopt it; the pull request says so.

This change uses the same `_front_matter_fields` helper name and body as #43 in `connectors/git.py`, so whichever change merges second keeps one parser and one `doc_id` and drops the duplicate. Chunks inherit `doc_id` through the existing metadata copy.

### D11. Configuration

```yaml
graph:
  document_links:
    enabled: true                 # OPENCG__GRAPH__DOCUMENT_LINKS__ENABLED
    markdown_links: true          # OPENCG__GRAPH__DOCUMENT_LINKS__MARKDOWN_LINKS
    front_matter_keys:            # opencg.yaml only
      refers_to: refers_to
      related: related_to
```

A `front_matter_keys` value must be `refers_to` or `related_to` (`links_to` is reserved for Markdown links), and a key must not be `id`, `title`, `supersedes` or `superseded_by`; the loader fails with a message naming the key otherwise. Turning `enabled` off stops new imports; stored links stay readable until their document's text changes (D4).

### D12. How this change is judged

The link import and the lookup route change no retrieval result, so they are judged by their tests, as `add-graph-entitlement` was:

- the unit tests in tasks phases 2 to 5;
- `make smoke` and `make e2e` in `oidc` mode, including a smoke check where an internal fixture document `refers_to` a confidential one: `demo-reader`'s lookup of the internal document shows no link and its lookup of the confidential `id` returns nothing, while a persona with the domain role sees the link;
- on the corpus seeded with this change, a `demo-reader` lookup of every internal document that refers to a confidential one shows none of those links.

The MCP tool changes what the benchmark's openCG arm can call, so it is measured as row `A4-document-links`, with target `entitled_calculation_accuracy` recorded before the run (`make bench-target`): following `refers_to` from a methodology to its parameter schedule is what calculation questions need. The owner starts that run; it is paid. Before it:

- `bench/scorecards/LEDGER.md` must name a current reference row on the same corpus version, and the candidate stack must be seeded with this change and list `opencg/lookup_graph` (the run reads `tools/list` at start);
- the harness's leak scoring must see what the lookup shows. Today it term-matches a non-retrieval tool result as plain text and takes classifications only from retrieval fragments, so a lookup that named a confidential document's `source_uri` or title would pass the zero-leak gate. This change teaches `bench/src/opencg_bench/leaks.py` to read a `lookup_graph` result. Every document and link endpoint it names becomes a context item with its document ID and the classification its repository implies: corpus URIs (`git://opencg-corpus-<division>-<class>/…`) as corpus items, and showcase pack URIs (`git://opencg-demo-<division>-<class>/…`) as pack items (`corpus=False`, `pack:` IDs), as retrieval fragments are handled. The whole result text also stays one corpus item, so a confidential concept name or alias is still term-matched. Tests cover a corpus and a pack endpoint and a result that leaks only metadata;
- leak matching changes, so `SCORER_VERSION` goes from `2.6` to `2.7` with a note, and the reference row is re-scored on `2.7` before `A4-document-links` is compared with it, as the harness requires for any scorer change.

The default follows the result. It stays `true` only if the ledger records the row as kept. If it records "not kept" or no decision, this change sets `OPENCG__MCP__GRAPH_LOOKUP` to default `false` in the config, this design and the spec before it is archived, and the pull request reports the result.

### D13. Performance

Ingestion adds one transaction per Markdown document: a lock, one select and, only when the set changed, a few inserts or deletes. On the corpus's first seed that is about 8,200 link rows (1,499 `refers_to` and 6,744 `related` references) and as many audit rows across 1,549 documents.

A lookup makes a handful of indexed queries in one transaction (`document_link_target_ix`, the unique key, `entity_doc_id_ix`, `entity_source_uri_uq`, `concept_source_entity_ix`), the concept candidate query and one OPA call, with the windows in D7. The `pipeline.graph_entitle` span carries the entity count, and the route records `opencg_stage_latency_seconds{stage="graph_lookup"}`.

## Risks / Trade-offs

- **[A duplicate `id` breaks a link, and the break is observable]** → If a visible document and a hidden one share an `id`, links to it resolve to neither (D5). A reader who sees the visible holder of that `id` and no link from a document that declares it could infer that another document claims it. This needs an authoring error (front-matter IDs are meant to be unique; the corpus has none), and the alternative, resolving among the documents the caller can see, would let anyone who can publish a document with a copied `id` redirect links. The design takes the observable break over the redirect (open question 1).
- **[A lost race skips an import]** → A run that finds a newer `content_hash` under the lock writes nothing (D4); the newer run imports. If the newer run's import then fails, the document has no current links until its next ingest, which fails safe.
- **[Links appear only after re-ingest]** → Existing content has no `doc_id` and no link rows until its source is re-ingested. That fails safe: today's behaviour. `docs/OPERATIONS.md` says to re-ingest after applying the migration.
- **[Audit volume]** → One audit row per added or withdrawn link: about 8,200 on the corpus's first seed, then only changes. `graph_audit_log` is indexed by target and tenant; partitioning follows `add-audit-partitions`.
- **[Migration order with #27]** → Both scripts redefine the `graph_audit_log.target_kind` check. This one keeps #27's values; #27's doesn't yet keep `document_link`, so the change that merges second fixes its script to keep the union and tests applying both in numeric order and re-applying either (tasks 1.2).
- **[Conflicts with #27 and #43 in shared files]** → New code lives in new modules (`document_links.py` in ingestion and pipeline, `lookup_routes.py`, `storage/document_links.py`). The shared edits are small and deliberately shaped like theirs: `GraphView.entity_entitled` (#27), `_front_matter_fields` and `doc_id` (#43). `entitle_graph` gains `entity_rows` next to #27's `entity_ids`; merging keeps both.
- **[Agents may over-use the lookup]** → Each call is one OPA decision and a few indexed queries. The benchmark row (D12) measures tokens and latency per correct answer, and the switch turns the tool off.

## Migration Plan

1. Merge with `105_document_links.sql` in `infra/postgres/init/`; new volumes get it automatically.
2. Existing stacks: `make db-apply SQL=105_document_links.sql`. Until then `/readyz` names the script, and link writes fail and are counted without failing ingests.
3. Re-ingest sources (or `make demo-seed`) to record `doc_id` and import links.
4. Rollback: revert the images. The table, index and audit rows are additive and unused by older code; set `OPENCG__GRAPH__DOCUMENT_LINKS__ENABLED=false` and `OPENCG__MCP__GRAPH_LOOKUP=false` to stop writes and hide the tool without a revert.

## Open Questions

Each was decided by the conservative default; the owner can change any of them at merge.

1. **Ambiguous references** (Risks, first item). **Default:** an `id` held by several live documents resolves to none of them, for every caller. The alternative resolves among the documents the caller can see, which hides a duplicate's existence but lets a copied `id` redirect links.
2. **`policies` as a default key.** The corpus's `policies` field names governing policies by `id` (2,913 references). **Default:** not imported; the defaults are the roadmap's `refers_to` and `related`. An operator can add `policies: refers_to`.
3. **Approval.** The repository's rule is explicit owner approval before implementation. **Default:** the owner's instruction of 2026-12-08 to execute the whole roadmap stands in for it: blind review gates the build, and the owner's merge of this pull request is the final approval.
4. **Benchmark target.** **Default:** `entitled_calculation_accuracy` for `A4-document-links`. Multi-hop accuracy would fit as well, but the harness's keep rule offers no multi-hop target.
