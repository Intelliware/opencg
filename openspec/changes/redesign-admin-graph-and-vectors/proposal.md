Roadmap item: [`redesign-admin-graph-and-vectors`](../../../ROADMAP.md#redesign-admin-graph-and-vectors)

## Why

Roadmap item `redesign-admin-graph-and-vectors` (Now band, outside the benchmark programme). It is the slice of the admin UI redesign that `redesign-admin-ui` (PR #19) left for `/graph` and `/vectors`: those pages got the tokens, the page frame and the small width and label fixes, but not new bodies.

An audit of the running stack on 2026-12-10 (781 candidate relationships, 3 confirmed concepts) found these problems. The ones marked *(new)* are not in the item's Scope today, so this pull request extends it (see "Scope changes" below).

**The graph page**

1. **The map looks empty.** It opens on the first confirmed concept in the list, here an unconnected one ("Structuring"), with candidates switched off. A graph with 781 candidate relationships shows one dot. The canvas works only with a pointer. *(Default focus is new; the keyboard list is in Scope.)*
2. **Candidate rows are unreadable.** Each row shows two raw concept UUIDs. At 390 px the row is 651 px wide and the action buttons are cut off. `GET /graph/edges` returns concept IDs only, so the UI has no names to show. *(Names are new; the layout and the explanation of "candidate" are in Scope.)*
3. **The tabs are links without tab semantics,** and the tab bar overflows by 18 px at 390 px. *(In Scope.)*
4. **Lists stop at 50, and concept detail replaces the page.** The Concepts and Candidates tabs show the first 50 rows with no paging. Clicking a concept replaces the page with a detail view that loses the tab bar, and concept names elsewhere (candidate rows, neighbours) open nothing. The owner asked for a right-side panel opened from any concept. *(New.)*
5. **Evidence links all read "evidence".** On the map's detail panel, and on every candidate row, the links to supporting documents carry no title. *(New.)*
6. **Candidate review isn't reviewable at volume.** After seeing the tab, the owner said "Candidate review also isn't as readable." Each row is `related_to | <uuid> → <uuid> | evidence | 1.00 | Promote Demote Edit Delete`. Every confidence is 1.00, so the column says nothing. A red Delete sits on every row. Demote on a candidate is a no-op, because demote sets the state to `candidate`. There is no grouping, filtering or bulk action, so 781 candidates are 781 separate decisions. *(New.)*
7. **Writes use browser prompts.** Merge asks for comma-separated UUIDs in `window.prompt()`, and editing a relationship type uses another prompt. Deprecating a type has no confirmation. *(The picker and the dialog are in Scope; the confirmation belongs to `surface-admin-write-errors`.)*

**The vector page**

8. **Searches aren't in the URL.** A typed search can't be shared or bookmarked, and Back leaves the page instead of returning to the previous search. *(New.)*
9. **"show neighbours" doesn't show neighbours.** It re-runs the search with the hit's snippet as the query, which the spec describes as a stand-in. *(New.)*
10. **Results are hard to scan.** They don't link to the entity page, two passages from one document appear as two separate results, and the usage line shows raw field names such as `tokens_in`. *(Scanning and labels are in Scope; links and grouping are new.)*

## What Changes

- **Accessible graph tabs.** The four views become a real tab list (Radix Tabs, arrow keys, manual activation) that stays deep-linkable through `?tab=` and fits at 360 px. The third tab is renamed "Candidates".
- **The map opens on something connected.** With no `focus` in the URL, the map focuses the concept that appears most often in the first page of confirmed relationships. If there are none, it uses candidate relationships and turns candidates on, saying so. If there are no relationships at all, it shows a list-first empty state.
- **A text alternative for the map.** Beside the canvas, a list of the concepts on the map, each a button that focuses it as a click does. A legend and a one-line explanation of confirmed and candidate relationships. The "Candidates: off" button becomes a labelled switch.
- **Names and titles from the API.** `GET /graph/edges` items gain `from_concept_name` and `to_concept_name`. Edges and neighbours gain `evidence`, a list of `{entity_id, title, source_uri, …}` beside the existing `evidence_entity_ids`. Both are built from the caller's entitled view (`add-graph-entitlement`).
- **Readable candidate review.** Each candidate reads as a sentence, such as "Transaction Monitoring Threshold Tuning depends on AML/ATF Policy". Beneath it are the relationship type's vocabulary description, both concepts' descriptions, and the evidence inline: the source document's title, its section heading and the passage the extractor quoted. No UUID shows by default, and rows stack at phone width.
- **Review at volume.** Candidates group by source document, with counts, filters (relationship type, document, extractor) and sorts in the URL. Confidence is hidden, with a note, when every value is the same, and shown as a labelled bar otherwise. Rows can be selected (checkbox, Shift for a range, "Select all" per group) and promoted or rejected together. Bulk Reject asks once, and a summary toast reports partial failures ("12 promoted, 1 failed").
- **Quieter actions and keyboard review.** Promote is primary and Reject secondary. Edit type, Open in map and Copy IDs sit in a menu. Reject tombstones the edge with a review reason, and the no-op Demote leaves candidate rows. J, K, P, R and X review from the keyboard and appear in the shortcuts dialog. An emptied queue says "Nothing to review" and links to the map.
- **Graph API additions for review.** Edge list items gain the concepts' descriptions. Evidence gains `document_id`, `document_title`, `heading_path` and the stored `span`. `GET /graph/edges` gains `document_id` and `extractor_version` filters, a `sort`, and `include=facets` for the counts. All are built inside #25's projection, on the existing route. Bulk actions send one existing call per edge, at most four at a time, so there is no bulk route.
- **One concept panel everywhere.** The owner asked: "Clicking on any of the concepts should open a right panel (tailwind component) that shows a detailed view of the concept." A shared `ConceptPanel` slide-over opens from every concept name on the graph pages: map nodes and the map's list, Concepts rows, both names in a candidate sentence, and relationship names inside the panel, which swap it and keep a short Back history. Its layout follows Tailwind Plus's drawer "File details example", built on #19's Radix sheet with no new dependency. It shows the name, state, kind (when present), description, aliases, source documents, relationships as sentences with evidence quotes, and the extractor and date, with Promote, Demote, Edit and Tombstone in a sticky footer. The open panel is `concept=<id>` in the URL, set without reloading the page, so links are shareable and Back closes it. A hidden concept reads "Concept not available". The panel is full width on a phone. It replaces the map's inline detail card and the in-tab detail view.
- **Paged lists that keep their place.** Concepts and Candidates page through `?page=` with Previous and Next driven by `has_more`. Old `concept_id=` links open the Concepts list with the panel open.
- **A concept picker and an edit-type dialog.** Merge picks concepts by name from a searchable list. Edit type picks from the vocabulary. Both use `surface-admin-write-errors`' write helper.
- **Vector searches live in the URL.** Every search navigates to `/vectors?q=…&k=…` and runs on the server, as #19's palette hand-off already does. Back returns to the previous search.
- **Results grouped by document.** Hits carry `parent_entity_id` and `chunk_index` (already in the Qdrant payload). The page shows each document once, at its best passage's rank, with its other passages behind a disclosure. Document titles link to `/entities/<id>`, and each passage to its chunk.
- **"show neighbours" becomes "More like this".** The control keeps its behaviour, a search for the passage's text, under an honest name, as a URL navigation. Real graph neighbours for a document wait for `add-document-links`.
- **Plain usage labels.** "Embedding model", "Provider", "Query tokens" and "Estimated cost", with one sentence on what the search spent.
- **Command palette.** "Browse concepts", "Review candidate relationships" and "Manage relationship types" join the registry. The existing vector and concept hand-offs stay.
- **Gates.** `/graph` (each tab), concept detail in its tab and `/vectors` with results run the axe, layout-shift, phone-width and hydration gates with no exceptions. The item name leaves `e2e/a11y-exceptions.ts`.

## Scope changes

The roadmap item's Scope grows, in this pull request, by: the map's default focus; a shared concept slide-over panel (owner request); readable, bulk candidate review (sentences, inline evidence, grouping, filters, bulk and keyboard review), added after the owner reviewed this proposal; concept names and evidence titles in the graph API; paging and in-tab concept detail; vector searches in the URL; grouping passages by document, with `parent_entity_id` and `chunk_index` on hits; links to the entity page; and renaming "show neighbours". Each comes from the 2026-12-10 audit, and each touches the same two pages and components this item already rewrites. Splitting them into separate items would rewrite the same files twice. Candidate review makes this the largest slice, so design Open Question 7 asks whether to split it into its own item (its phase is self-contained); the Size stays M until the owner decides, and its Capabilities gain `knowledge-graph` and `vector-index`.

The item's `Depends on` grows by `add-graph-entitlement`: paging relies on its `has_more`, and the new names and titles must come from its projection. This change also builds on `surface-admin-write-errors` (the write helper and confirmation dialogs it reuses). That item is added to the roadmap by PR #30, which isn't on this branch yet, so `make check-roadmap` would reject it in `Depends on`; task 1.4 adds it there once #30 is in the base (design D1).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `admin-ui`: the shared concept panel and its URL state, the graph tabs, map focus and text alternative, readable and bulk candidate review with keyboard shortcuts, paged lists and in-tab detail, the merge picker and edit-type dialog, vector searches in the URL, grouped results, plain labels, palette commands and gates.
- `knowledge-graph`: concept names and descriptions on edge list items; source documents on concept detail; source titles, headings and spans on evidence; filters, sort and facets on the edge list.
- `vector-index`: admin search hits name their parent document and passage position.

## Impact

- **Admin UI:** `src/app/graph/` (page, `GraphExplorer`, `GraphActions`, `loading.tsx`), `src/app/vectors/` (page, `VectorExplorer`, `loading.tsx`), `src/components/` (`CandidateEdgeRow`, `ConceptRow`, `NeighbourRow`, `VocabRow`, `VectorHit`; `ConceptDetail` is retired; plus new `ConceptPanel`, `GraphTabs`, `MapConceptList`, `MapLegend`, `ListPager`, `ConceptPicker`, `EditTypeDialog`, `EvidenceQuote`, `CandidateGroup`, `CandidateFilters`, `BulkActionBar`, `ConfidenceBar`, `VectorResultGroup`, `SearchUsage`, each with stories and tests), `src/lib/commands.ts`, `src/lib/shortcuts.ts`, `src/lib/relationship-phrases.ts`, `src/lib/api.ts`.
- **Pipeline:** `storage/graph.py` (`list_edges` with its new filters, sort and facets, and `get_concept`, through `add-graph-entitlement`'s projection), `graph/routes.py` (the new query parameters) and `admin_routes.py` (`vector_search`). No new route, so no `ROUTE_ACTIONS` change, and no OPA change.
- **Shared:** additive fields on `RelationshipEdge` list items, `Neighbour` and `VectorSearchHit`, in `packages/shared` and their Python mirrors.
- **Dependencies:** none added; the panel uses #19's Radix sheet and Tailwind utilities. The owner approved Tailwind Plus-derived markup on 2026-12-11 (design Open Question 9).
- **MCP server:** none; the new fields are additive and its tools don't read them.
- **Tests:** pipeline unit tests (fake `_Pool` / `_Conn`), vitest, `e2e/graph.spec.ts`, `e2e/vectors.spec.ts`, `e2e/keyboard.spec.ts` (its `tokens_in` matchers), `e2e/routes.ts`, the hydration-stress route list.
- **Docs:** `docs/ADMIN_UI.md` (graph and vector sections), `docs/API.md` (the new fields).
- **Neighbouring items:** `add-ontology-admin-ui` (#26) and `redesign-admin-data-pages` (#36, concepts on the entity page) will reuse `ConceptPanel`; whichever of the three lands first adds it, and #26's "Open concept page" link becomes the panel's Open full page. `fix-entitled-list-paging` makes vector search return a full `top_k` of visible hits; grouping works either way. `add-permission-aware-admin-actions` later disables the actions on these pages that a role can't take.
