Roadmap item: [`add-document-links`](../../../ROADMAP.md#add-document-links)

Status: approved for implementation under the owner's instruction (2026-12-08) to execute the whole roadmap; the owner's final approval is the merge of this PR.

## Why

Roadmap item `add-document-links` (Now band). Documents declare links to each other, and openCG throws them away:

- The Juniper Bay corpus's front matter declares `refers_to` (937 of 1,549 documents) and `related` (all of them) by front-matter `id`. A calculation methodology `refers_to` its parameter schedule, which is usually confidential while the methodology is internal.
- Markdown documents link to each other with relative links such as `[limits](../policies/limits.md)`.

Ingestion stores both as plain text, so as far as openCG knows a methodology and its parameter schedule are unrelated. Agents can't follow such a link, and they can't use `traverse_graph` at all, because no MCP tool turns a name or a document into a concept ID to start from.

The next item, `add-graph-enriched-retrieval`, needs these links: it adds one hop of confirmed graph context to retrieval, which is what lets a calculation question reach both the methodology and its schedule. This change builds the links and the lookup; it doesn't change retrieval.

The band's programme measures every item as a benchmark row. The link import changes no retrieval result and is judged by its tests, as `add-graph-entitlement` was. The new MCP tool does change what the benchmark's openCG arm can call, so it is measured as row `A4-document-links` and switched off by default if it isn't kept (design D12).

## What Changes

- **Declared links are imported at ingest.** For each Markdown document the git connector reads two kinds of declaration: front-matter keys that name other documents by their front-matter `id` (by default `refers_to` and `related`), and relative Markdown links to other files in the same repository. Each becomes a row in a new `opencg.document_link` table, with the link type (`refers_to`, `related_to` or `links_to`), where it was declared, and the document revision it came from. Declared links are confirmed: the author made them, so there is no review queue.
- **Idempotent and audited.** Re-ingesting a document replaces its declared set in one transaction, which writes nothing if a newer run has already upserted the document: unchanged links are kept, new ones added, withdrawn ones deleted, and each addition or removal writes an append-only `graph_audit_log` row. Re-ingesting a document whose links are already stored writes nothing, and re-ingesting existing content imports its links. Link import needs no model call, so it runs whether or not text extraction is on, and a failure is logged and counted without failing the ingest.
- **Targets are resolved when read.** A document's front-matter `id` is stored as `metadata.doc_id`, with the same key and rules as `add-supersession-aware-retrieval` uses. A link stores the target's `id` or resolved source URI, and reads resolve it against live documents. A link therefore appears as soon as its target is ingested, in any order, and disappears when either end is tombstoned. An `id` resolves only when exactly one live document holds it, so a duplicate `id` can break a link but never redirect it. A link is bound to the text it was parsed from, so a failed import never leaves an earlier revision's links on new text.
- **Links respect entitlement.** A link is shown only when the caller is entitled to both documents, in the request's single `opencg.entitlement` decision. A link never reveals the existence, title or classification of a document the caller can't read, and nothing in a response says that a link was withheld or failed to resolve.
- **A lookup route and MCP tool.** `GET /graph/lookup?q=…` (action `graph.read`) resolves a name or alias, or a document reference (entity or chunk ID, source URI or front-matter `id`), to graph IDs, deciding entitlement on the same rows it returns: the matching visible concepts, and the matching documents with the visible concepts their chunks contributed and their visible links in both directions. The MCP server adds `opencg/lookup_graph`, which forwards to it, so an agent can find a concept to traverse from and follow a document's links. `OPENCG__MCP__GRAPH_LOOKUP=false` hides the tool.
- **A seam for graph-enriched retrieval.** The store's link query and a pure visibility function take any set of documents and an entitlement decision, so `add-graph-enriched-retrieval` can add link endpoints to retrieval's one OPA call without reading the table itself.
- **Supersession stays out.** `supersedes` and `superseded_by` are left to `add-supersession-aware-retrieval`, which reads them from metadata; they can't be configured as link keys.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `knowledge-graph`: document links, their resolution and visibility, their audit rows, and the graph lookup route.
- `ingestion`: the git connector records front-matter `id` as `doc_id` and imports declared links for Markdown documents.
- `mcp-server`: the `opencg/lookup_graph` tool, and a tool surface of six tools when it is enabled.
- `entitlement-audit`: `graph_audit_log.target_kind` gains `document_link` (and keeps `add-domain-ontology`'s `kind` and `link`).

## Impact

- **Database:** new `infra/postgres/init/105_document_links.sql` adds `opencg.document_link`, an index on document rows' `metadata->>'doc_id'`, and the `document_link` target kind on `graph_audit_log`. It is idempotent; existing stacks run `make db-apply SQL=105_document_links.sql`, and `/readyz` names the script until they do. Links appear for existing content when its sources are re-ingested.
- **Ingestion:** `connectors/git.py` (`doc_id`), a new `document_links.py` (parsing and the writer), `pipeline_runner.py` (one call per Markdown document, before its chunks).
- **Pipeline:** new `storage/document_links.py` (link resolution and document lookups), `graph/document_links.py` (link visibility) and `graph/lookup_routes.py` (`GET /graph/lookup`); `graph/entitlement.py` (extra entities in the one decision, with #27's argument names), `app.py`, `security.py` (`ROUTE_ACTIONS`), `storage/schema.py`.
- **MCP server:** `tools.ts` (one config-derived tool list), `server.ts`, `pipeline-client.ts`, `config.ts`.
- **Benchmark:** `bench/src/opencg_bench/leaks.py` scores what a lookup result shows, so the tool's row can't pass the leak gate by naming a confidential document.
- **Shared:** config (`graph.document_links`), metrics (`opencg_document_link_writes_total`, `opencg_document_links_changed_total`), wire types for the lookup response and the widened `GraphAuditRow.target_kind`.
- **Tests:** shared, ingestion, pipeline and MCP unit tests, and smoke checks with a front-matter link from an internal fixture document to a confidential one and a relative Markdown link between two internal ones.
- **Docs:** `docs/API.md`, `docs/MCP.md`, `docs/ARCHITECTURE.md`, `docs/OPERATIONS.md`, `README.md` (the MCP tool list), `CHANGELOG.md`.
- **No change** to OPA policies or data, `/retrieve`, the admin UI, or the text and code extractors.
- **Neighbouring items:** `add-domain-ontology` (#27) links concepts to entities (`concept_link`, `documented_in` and so on); this change links documents to documents and reuses its vocabulary where the meaning is the same (design D1). Its migration and this one both widen `graph_audit_log`'s target kinds; this one includes its `kind` and `link` values, and whichever merges second keeps the union. `add-supersession-aware-retrieval` (#43) and this change both read front-matter `id`; whichever merges second keeps one parser. `add-graph-enriched-retrieval` builds on the seam above. `add-ossie-import` imports business terms the same way: confirmed, with their source recorded, idempotent.
