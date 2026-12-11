## Why

Roadmap item `redesign-admin-graph-and-vectors` (Now band, outside the benchmark programme). It is the slice of the admin UI redesign that `redesign-admin-ui` (PR #19) left for `/graph` and `/vectors`: those pages got the tokens, the page frame and the small width and label fixes, but not new bodies.

An audit of the running stack on 2026-12-10 (781 candidate relationships, 3 confirmed concepts) found these problems. The ones marked *(new)* are not in the item's Scope today, so this pull request extends it (see "Scope changes" below).

**The graph page**

1. **The map looks empty.** It opens on the first confirmed concept in the list, here an unconnected one ("Structuring"), with candidates switched off. A graph with 781 candidate relationships shows one dot. The canvas works only with a pointer. *(Default focus is new; the keyboard list is in Scope.)*
2. **Candidate rows are unreadable.** Each row shows two raw concept UUIDs. At 390 px the row is 651 px wide and the action buttons are cut off. `GET /graph/edges` returns concept IDs only, so the UI has no names to show. *(Names are new; the layout and the explanation of "candidate" are in Scope.)*
3. **The tabs are links without tab semantics,** and the tab bar overflows by 18 px at 390 px. *(In Scope.)*
4. **Lists stop at 50.** The Concepts and Candidates tabs show the first 50 rows with no paging. Clicking a concept replaces the page with a detail view that loses the tab bar. *(New.)*
5. **Evidence links all read "evidence".** On the map's detail panel, and on every candidate row, the links to supporting documents carry no title. *(New.)*
6. **Writes use browser prompts.** Merge asks for comma-separated UUIDs in `window.prompt()`, and editing a relationship type uses another prompt. Deprecating a type has no confirmation. *(The picker and the dialog are in Scope; the confirmation belongs to `surface-admin-write-errors`.)*

**The vector page**

7. **Searches aren't in the URL.** A typed search can't be shared or bookmarked, and Back leaves the page instead of returning to the previous search. *(New.)*
8. **"show neighbours" doesn't show neighbours.** It re-runs the search with the hit's snippet as the query, which the spec describes as a stand-in. *(New.)*
9. **Results are hard to scan.** They don't link to the entity page, two passages from one document appear as two separate results, and the usage line shows raw field names such as `tokens_in`. *(Scanning and labels are in Scope; links and grouping are new.)*

## What Changes

- **Accessible graph tabs.** The four views become a real tab list (Radix Tabs, arrow keys, manual activation) that stays deep-linkable through `?tab=` and fits at 360 px. The third tab is renamed "Candidates".
- **The map opens on something connected.** With no `focus` in the URL, the map focuses the concept that appears most often in the first page of confirmed relationships. If there are none, it uses candidate relationships and turns candidates on, saying so. If there are no relationships at all, it shows a list-first empty state.
- **A text alternative for the map.** Beside the canvas, a list of the concepts on the map, each a button that focuses it as a click does. A legend and a one-line explanation of confirmed and candidate relationships. The "Candidates: off" button becomes a labelled switch.
- **Names and titles from the API.** `GET /graph/edges` items gain `from_concept_name` and `to_concept_name`. Edges and neighbours gain `evidence`, a list of `{entity_id, title, source_uri}` beside the existing `evidence_entity_ids`. Both are built from the caller's entitled view (`add-graph-entitlement`).
- **Readable candidate review.** Rows show concept names and source titles, stack at phone width with every action reachable, and the tab explains what a candidate relationship is.
- **Paged lists that keep their place.** Concepts and Candidates page through `?page=` with Previous and Next driven by `has_more`. A concept opened from the list shows inside the Concepts tab, with a link back to the same page and search, and a link to the map.
- **A concept picker and an edit-type dialog.** Merge picks concepts by name from a searchable list. Edit type picks from the vocabulary. Both use `surface-admin-write-errors`' write helper.
- **Vector searches live in the URL.** Every search navigates to `/vectors?q=…&k=…` and runs on the server, as #19's palette hand-off already does. Back returns to the previous search.
- **Results grouped by document.** Hits carry `parent_entity_id` and `chunk_index` (already in the Qdrant payload). The page shows each document once, at its best passage's rank, with its other passages behind a disclosure. Document titles link to `/entities/<id>`, and each passage to its chunk.
- **"show neighbours" becomes "More like this".** The control keeps its behaviour, a search for the passage's text, under an honest name, as a URL navigation. Real graph neighbours for a document wait for `add-document-links`.
- **Plain usage labels.** "Embedding model", "Provider", "Query tokens" and "Estimated cost", with one sentence on what the search spent.
- **Command palette.** "Browse concepts", "Review candidate relationships" and "Manage relationship types" join the registry. The existing vector and concept hand-offs stay.
- **Gates.** `/graph` (each tab), concept detail in its tab and `/vectors` with results run the axe, layout-shift, phone-width and hydration gates with no exceptions. The item name leaves `e2e/a11y-exceptions.ts`.

## Scope changes

The roadmap item's Scope grows, in this pull request, by: the map's default focus; concept names and evidence titles in the graph API; paging and in-tab concept detail; vector searches in the URL; grouping passages by document, with `parent_entity_id` and `chunk_index` on hits; links to the entity page; and renaming "show neighbours". Each comes from the 2026-12-10 audit, and each touches the same two pages and components this item already rewrites. Splitting them into separate items would rewrite the same files twice. The item's Size stays M only if the API additions stay small, which design D5 and D10 keep them; its Capabilities gain `knowledge-graph` and `vector-index`.

The item's `Depends on` grows by `add-graph-entitlement`: paging relies on its `has_more`, and the new names and titles must come from its projection. This change also builds on `surface-admin-write-errors` (the write helper and confirmation dialogs it reuses). That item is added to the roadmap by PR #30, which isn't on this branch yet, so `make check-roadmap` would reject it in `Depends on`; task 1.4 adds it there once #30 is in the base (design D1).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `admin-ui`: the graph tabs, map focus and text alternative, candidate review layout, paged lists and in-tab detail, the merge picker and edit-type dialog, vector searches in the URL, grouped results, plain labels, palette commands and gates.
- `knowledge-graph`: concept names on edge list items, and source titles on evidence.
- `vector-index`: admin search hits name their parent document and passage position.

## Impact

- **Admin UI:** `src/app/graph/` (page, `GraphExplorer`, `GraphActions`, `loading.tsx`), `src/app/vectors/` (page, `VectorExplorer`, `loading.tsx`), `src/components/` (`CandidateEdgeRow`, `ConceptRow`, `ConceptDetail`, `NeighbourRow`, `VocabRow`, `VectorHit`, plus new `GraphTabs`, `MapConceptList`, `MapLegend`, `ListPager`, `ConceptPicker`, `EditTypeDialog`, `EvidenceLinks`, `VectorResultGroup`, `SearchUsage`, each with stories and tests), `src/lib/commands.ts`, `src/lib/api.ts`.
- **Pipeline:** `storage/graph.py` (`list_edges`, `get_concept`, through `add-graph-entitlement`'s projection) and `admin_routes.py` (`vector_search`). No new route, so no `ROUTE_ACTIONS` change, and no OPA change.
- **Shared:** additive fields on `RelationshipEdge` list items, `Neighbour` and `VectorSearchHit`, in `packages/shared` and their Python mirrors.
- **MCP server:** none; the new fields are additive and its tools don't read them.
- **Tests:** pipeline unit tests (fake `_Pool` / `_Conn`), vitest, `e2e/graph.spec.ts`, `e2e/vectors.spec.ts`, `e2e/keyboard.spec.ts` (its `tokens_in` matchers), `e2e/routes.ts`, the hydration-stress route list.
- **Docs:** `docs/ADMIN_UI.md` (graph and vector sections), `docs/API.md` (the new fields).
- **Neighbouring items:** `add-ontology-admin-ui` (#26) adds "Open concept page" links to `ConceptDetail` and `ConceptRow`; whichever lands second rebases. `fix-entitled-list-paging` makes vector search return a full `top_k` of visible hits; grouping works either way. `add-permission-aware-admin-actions` later disables the actions on these pages that a role can't take.
