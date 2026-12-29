## Context

See `proposal.md` for the audit findings. This change finishes `/graph` and `/vectors` on the design system that `redesign-admin-ui` (PR #19) built: its tokens, `PageHeader`, page frame, command registry (`src/lib/commands.ts`), shortcut map, `e2e/a11y-exceptions.ts` and the axe, layout-shift, phone-width and hydration gates. Nothing here restyles the shell.

What the code and the running stack show:

- **The map's seed** is picked in `graph/page.tsx`: `params.focus`, else the first confirmed concept in the first 50 of `GET /graph/concepts`, else the first concept. Concept lists are ordered by name, not by connections, so the seed can be an island. The canvas (`react-force-graph-2d`) already reads theme tokens (#19, D3), but it has no text alternative and no keyboard path.
- **`GET /graph/edges`** returns `from_concept_id`, `to_concept_id` and `evidence_entity_ids` only. On the local stack it reports `total: 781` and `has_more: true` for candidates. `GET /graph/concepts/{id}` already returns each neighbour's peer name, but evidence there is also IDs only.
- **`add-graph-entitlement`** (PR #25, proposed) projects every concept and edge from the caller's entitled sources and adds `has_more`, with `total` counting visible rows in a bounded scan window. Any name or title this change adds must come from that projection, or it leaks what #25 hides.
- **Vector hits** come from Qdrant points whose payload already holds `parent_entity_id` and `chunk_index` (`pipeline_runner.py`); `admin_routes.py` drops them when it builds `VectorSearchHit`.
- **The vector page** runs a `?q=` hand-off on the server (#19, D5), keyed so each server render remounts `VectorExplorer`, and only for same-origin or direct navigations (`isOwnNavigation()`). Searches typed into the form are client fetches that leave the URL alone.
- **Graph writes** go through per-component `call()` helpers that treat any non-401/403 status as success. `surface-admin-write-errors` (roadmap item from PR #30, proposal in PR #32) replaces them with `adminWrite()` in `src/lib/admin-write.ts` with a shared helper and adds confirmation dialogs for destructive actions.
- **`e2e/a11y-exceptions.ts`** has no route or story entries for these pages; the `RedesignItem` type still names this item.

## Goals / Non-Goals

**Goals:**

- Every audit finding above has a fix and a check that would catch it coming back.
- The map is useful on first open, and everything it shows is reachable by keyboard and screen reader.
- Concept and document references read as names and titles, never UUIDs.
- A reviewer can judge a candidate from its row, and clear a document's candidates at once, by mouse or keyboard.
- Both pages meet #19's gates with no exceptions, at 360 px and in both themes.

**Non-Goals:**

- Changing graph behaviour the `admin-ui` spec already settles: Map stays the default tab, the traversal, labels, hover spotlight and detail panel keep working as specified.
- Ontology screens (`add-ontology-admin-ui`), graph communities, or a document-to-concepts view (`add-document-links`).
- Error handling and confirmation dialogs for writes (`surface-admin-write-errors`); this change uses them.
- Full pages of visible vector hits (`fix-entitled-list-paging`).
- Hiding actions by role (`add-permission-aware-admin-actions`).
- A new pipeline route, OPA policy, schema or migration.

## Decisions

### D1. Sequencing: after #19, #25 and the write helper; coordinate with #26

Implementation starts when three things are in the base branch:

1. **`redesign-admin-ui` (#19)** is merged. Task 1.3 confirms it. This change's spec builds on #19's requirements (gates, palette), so it also archives after #19.
2. **`add-graph-entitlement` (#25)** is merged. Paging needs its `has_more`, and the edge names and evidence titles (D5) are built in its projection. Building them on today's unfiltered reads would ship a leak for #25 to close.
3. **`surface-admin-write-errors`** is merged. The merge picker, the edit-type dialog and the rewritten rows call its write helper, and deprecation's confirmation is its dialog. Task 1.4 adds it to the item's `Depends on` once PR #30 puts it on the roadmap in this base.

The proposal can be approved before then. If #25 slips by more than two weeks, Open Question 1 decides whether to land the UI-only parts (tabs, map list, layout, vector URL and labels) first.

**`add-ontology-admin-ui` (#26)** adds an "Open concept page" link to `ConceptDetail` and `ConceptRow`. This change retires `ConceptDetail` for `ConceptPanel`, where that link becomes the footer's Open full page, and rewrites `ConceptRow`. Neither change modifies a requirement the other modifies, so whichever lands second rebases its component edits. **`ConceptPanel`** (D24) is shared with `redesign-admin-data-pages` (#36) and #26; whichever of the three lands first adds it. **`fix-entitled-list-paging`** changes how many hits come back, not their shape, so the order doesn't matter.

*Alternative:* land everything now on today's reads and let #25 project the new fields later. Rejected because the names on candidate rows would expose confidential concept names to readers until #25 ships.

### D2. Graph tabs: Radix Tabs, driven by the URL

`GraphTabs` (client) wraps `@/components/ui/tabs` with `value` from `?tab=` and `activationMode="manual"`. Arrow keys, Home and End move focus between tabs; Enter or Space activates one, which calls `router.push("/graph?tab=<value>")`. The server page renders the active view's content as the only `TabsContent`, so each view stays a deep link and only one view's data is fetched.

- **Labels:** Map, Concepts, Candidates, Vocabulary. "Candidate review" is what made the bar overflow at 390 px; the panel's heading keeps the fuller "Candidate relationships".
- **Fit:** below 640 px the tab list is a four-column grid at full width with tighter padding, so it fits at 360 px without scrolling. The e2e checks `scrollWidth <= clientWidth` on the tab list.
- **Pending state:** while the push is in flight the new tab shows as selected and the panel shows the route's skeleton, so a click has feedback.

*Alternatives:* links with `role="tab"` (screen readers announce tabs but links navigate on arrow keys' focus, which breaks the pattern); automatic activation (each arrow press would load a view).

### D3. The map's default focus: the busiest concept in the first page of relationships

With no `focus` in the URL, the server page picks the seed:

1. Read `GET /graph/edges?state=confirmed&limit=50`. Count how often each concept appears as an endpoint, and focus the most frequent; ties go to the first seen (the list is ordered by confidence).
2. If there are no confirmed edges, do the same over `state=candidate`, and open the map with candidates on and a note: "No confirmed relationships yet, so the map shows candidates."
3. If there are no edges at all but there are concepts, show a list-first empty state: "No relationships yet", the first concepts as links that focus the map, and a link to the Concepts tab.
4. With no concepts, keep today's empty state.

This guarantees the seed has at least one visible relationship, uses a read that #25 already filters, and costs one extra call only when no focus is given.

*Alternatives:* **the highest-degree confirmed concept**, from a new `sort=degree` on `GET /graph/concepts`. That needs a degree aggregate computed over each caller's visible edges inside #25's bounded window, which is new API surface and costly per request, for a better guess than D3's. Kept as Open Question 3. **Always list-first:** rejected because the Map is the default view and should show a graph when one exists.

### D4. A text alternative and keyboard path for the map

- **`MapConceptList`:** beside the canvas at `lg` and wider, below it on narrower screens, a list headed "Concepts on this map (N)". Each row is a button with the concept's name, state and number of connections on the map, sorted by connections then name. Activating it focuses the concept exactly as a node click does. The focused concept is marked with `aria-current="true"`. The list is the canvas's text alternative.
- **The canvas** gets `role="img"` and an `aria-label` that summarises it: "Map of 12 concepts and 15 relationships around Catalogue". Canvas pointer handling is unchanged.
- **`MapLegend`:** a confirmed dot and solid line, a candidate dot and dashed line, and one sentence: "Candidate relationships were suggested by the extractor from your documents. Review them on the Candidates tab."
- **The candidates control** becomes a switch labelled "Show candidate relationships", replacing the "Candidates: on/off" button.
- **The detail column goes.** Concept detail moves to `ConceptPanel` (D24), so the column #19 reserved for the inline detail card holds `MapConceptList` instead, from the first render. Nothing appears beside the canvas after load, so nothing shifts.
- **A node click or a list row** refocuses the map and opens the panel on that concept.

### D5. Names, descriptions and evidence come from the graph API, inside #25's projection

Additive fields, all built by #25's projection helper for the caller:

- **Edge list items** (`GET /graph/edges`) gain `from_concept_name`, `to_concept_name`, `from_concept_description` and `to_concept_description`: the projected values of the two endpoints. #25 shows an edge only when both concepts are visible, so both names always exist; descriptions may be null (#25 gives relation-only endpoints a name but no description).
- **Evidence** on edge list items and on `Neighbour` gains `evidence`, one item per entitled evidence entity, in the same order as `evidence_entity_ids`, which stays for compatibility. Each item has `entity_id`, `title` and `source_uri` (from `opencg.entity`), `document_id` and `document_title` (the chunk's parent document, or the entity itself), `heading_path` (the chunk's `metadata.heading_path`, written by the Markdown chunker) and `span` (`relationship_evidence.span`, the passage the extractor quoted). All are read only for the IDs #25 already returns, and only from evidence rows #25 counts as current, so the caller learns nothing they couldn't read at `/entities/<id>`.

`EvidenceQuote` (D17) renders evidence everywhere: in candidate rows and in the concept panel's relationships. Its link label is `document_title`, else `title`, else the last segment of `source_uri`, else "Untitled source", with the full URI in a tooltip.

*Alternatives:* **the UI fetches each concept and entity** (several reads per row, hundreds per page); **a batch lookup route** (a new route, `ROUTE_ACTIONS` entry and entitlement check for joins the edge query can do); **no span, title only** (the reviewer would open every document to judge a candidate, which is what makes review slow today).

### D6. Candidate review is a reading task first

The owner's verdict on the current tab, "Candidate review also isn't as readable", and the local stack (781 candidates, one extractor, every confidence 1.00, a red Delete on every row) set the goal: a reviewer should judge a candidate from the row alone, and clear a document's worth at once. D16 to D23 describe how. In short:

- each candidate reads as a sentence, with both concepts' descriptions and the evidence passage beneath (D16, D17);
- candidates group by source document, with filters, sorts and counts (D18);
- confidence appears only when it says something (D19);
- rows can be selected and promoted or rejected in bulk (D20);
- Promote is primary, Reject secondary, the rest is in a menu (D21);
- J, K, P, R and X review from the keyboard (D22);
- an emptied queue says "Nothing to review" (D23).

Rows stack below 768 px with every action visible, and the `min-w-[40rem]` scroll container goes. After a write, the list refreshes in place and keeps its page, filters and focus position (D8).

### D7. A concept picker for merge and a dialog for edit type

- **`ConceptPicker`** (in a Radix dialog, "Merge into <name>"): a `cmdk` combobox over the debounced `GET /graph/concepts?search=` (as `ConceptSearch` does), multi-select with removable chips, excluding the target and tombstoned concepts. The submit button names the result ("Merge 2 concepts into Ledger"), which is the confirmation. It posts the existing merge route through the shared write helper.
- **`EditTypeDialog`:** a select of the vocabulary's non-deprecated types with each one's description, the current type preselected. Submit is disabled until the type changes.
- Neither uses `window.prompt()`; a vitest fails if `prompt(` appears in `src/`.

### D8. Paging, and concept detail in the panel

- **Paging:** the Concepts and Candidates tabs read `?page=` (1-based, default 1) and send `offset = (page - 1) × 50`. `ListPager` shows "Showing 51–100", Previous (disabled on page 1) and Next (disabled when `has_more` is false). No "of N": #25's `total` counts only a bounded window, so it would mislead.
- **A page past the end** shows "No more results" and a link to page 1, not an empty list without explanation.
- **Concept detail is the panel, not a view.** An earlier draft of this design rendered detail inside the Concepts tab at `concept_id=<id>`. The owner asked for a right-side panel opened from any concept name, so a Concepts row opens `ConceptPanel` (D24) over the list, which keeps its search, page and scroll. `/graph?tab=concepts&concept_id=<id>` and the old `/graph?concept_id=<id>` (used by #25's e2e) render the Concepts list with the panel open, and the page rewrites the URL to `tab=concepts&concept=<id>` with `replaceState`.

### D9. Every vector search is a URL

The form's submit calls `router.push("/vectors?q=<text>&k=<top_k>")`. The server page runs it, as #19's D5 already does for `?q=`, with the same `isOwnNavigation()` guard; an `RSC` fetch from the admin UI is `same-origin`. `k` defaults to 10 and is clamped to 1–100.

- **Back and Forward** restore earlier searches from Next's router cache without re-running them; task 4.5 checks this, because a re-run costs an embedding call and writes a query-log row.
- **"More like this"** (D11) is the same navigation with the passage text.
- **The client-side search path goes**, so there is one way a search runs. The `key` that remounts `VectorExplorer` on each server render stays, so a palette hand-off of the current `q` still shows fresh results.

**#19's palette scenario "A repeated hand-off replaces a search typed since"** assumes a typed search leaves `?q=` unchanged. Its outcome still holds, but its premise won't. That requirement ("Every primary action is in the command palette") is an ADDED requirement in #19, not yet in the baseline, so this delta can't modify it. The archive pull request, which runs after #19's archive, turns this change's palette requirement into a MODIFIED delta of it and rewrites that scenario (task 8.2).

*Alternative:* `history.replaceState` after a client search. It makes the URL shareable but gives Back nothing to return to.

### D10. Results grouped by document

`POST /search/vector` hits gain `parent_entity_id` and `chunk_index` from the Qdrant payload (both null for a whole-document point). Ranking and `top_k` don't change.

`VectorResultGroup` groups hits that share a `parent_entity_id` (a whole-document hit groups by its own ID), in the order of each group's best hit. Each group shows the document title linked to `/entities/<parent>`, its source and classification, its best passage with score, and "2 more passages from this document" as a disclosure. Each passage links to its chunk's page. The count line reads "10 passages from 7 documents".

*Alternatives:* **collapse in Qdrant** with `group_by`: it changes what `top_k` means for a wrapper shared with retrieval's stage 3. **Group only consecutive hits:** a document at ranks 1 and 5 would still appear twice.

### D11. "show neighbours" becomes "More like this"

The control's behaviour, a search for the passage's text, is useful and stays, under a name that says what it does. Showing a document's graph neighbours needs a document-to-concepts read, which `add-document-links` designs; inventing one here would pre-empt it. The spec's "Show neighbours" scenario, which already allowed re-embedding, is replaced.

### D12. Plain usage labels

`SearchUsage` replaces the usage line: "Embedding model", "Provider", "Query tokens" and "Estimated cost", with one sentence under a "What's this?" disclosure: "Each search turns your query into a vector once. This is what that cost." `CostBreakdown` stays under it. The vector page's status line (tenant, model, dimensions) from #19 stays.

### D13. Palette commands

Added to `src/lib/commands.ts`: "Browse concepts" (`/graph?tab=concepts`), "Review candidate relationships" (`/graph?tab=candidates`) and "Manage relationship types" (`/graph?tab=vocabulary`). "Search vectors for …" and "Find concept …" stay. Row actions (promote this candidate, merge this concept) aren't palette commands: #19's registry is static by design (D5 there), and they need a selected row. The registry unit test lists the three new commands.

### D14. Gates and the exceptions file

- `e2e/routes.ts` gains `/graph?tab=concepts&concept=[id]` (the panel open), `/graph?tab=candidates&page=2` and `/vectors?q=[fixture query]`, so axe, layout shift and phone width run with the panel open, a second page and a rendered result list. The hydration-stress route list gains the same.
- `RedesignItem` loses `"redesign-admin-graph-and-vectors"`, so no entry can name this item again.
- At 390 px and 360 px, the e2e checks that no candidate row, tab list or vector result is wider than its container, and that every row action is visible.

### D15. Storybook

Every new shared component has stories for its states: `GraphTabs` (each tab, pending), `MapConceptList` (empty, many, focused), `MapLegend`, `ListPager` (first, middle, last page), `ConceptPicker` (empty, results, selected, no matches), `EditTypeDialog`, `ConceptPanel` (loading, full, candidate concept, no relationships, unavailable, policy outage, editing, phone), `VectorResultGroup` (one passage, several), `SearchUsage` (priced, unpriced). `CandidateGroup` (one row, many, continued from the previous page), `CandidateFilters` (none set, several set), `BulkActionBar` (one, many, busy, partial failure), `ConfidenceBar` (low, high) and `EvidenceQuote` (span, no span, long span, several sources). Changed components' stories (`CandidateEdgeRow` in its sentence form, selected and focused, `ConceptRow`, `NeighbourRow` (as a sentence inside the panel), `VocabRow`, `VectorHit`) gain names, titles and a phone-width viewport. The Storybook axe gate runs on all of them with no exceptions.

### D16. Each candidate reads as a sentence

`CandidateEdgeRow` leads with one line: "**Transaction Monitoring Threshold Tuning** depends on **AML/ATF Policy**".

- **The phrase** comes from `src/lib/relationship-phrases.ts`, a small map for the built-in vocabulary (`depends_on` → "depends on", `defined_in` → "is defined in", `derived_from` → "is derived from", `related_to` → "is related to", `broader` → "is a narrower case of", and so on). An unmapped type falls back to its name with underscores as spaces. The type itself stays visible as the small `RelationshipTypeBadge`.
- **The explanation** under the sentence is the type's `description` from `GET /graph/vocab` (for example "A requires B to function (semantic dependency, not necessarily a code call)"), read once per page with the list.
- **Both concepts' descriptions** follow, each labelled by its concept name and clamped to two lines, so a reviewer can tell which "Policy" is meant. A missing description shows nothing rather than "No description".
- **No UUID by default.** IDs are available from "Copy IDs" in the row's menu, for debugging and support.

*Alternatives:* **a `phrase` column on the vocabulary** (a schema change and an admin form for a dozen strings; kept as Open Question 5); **the raw type name** (`related_to`, `defined_in` read as code, which is the complaint).

### D17. Evidence inline, with the passage the extractor quoted

Under the sentence, `EvidenceQuote` shows the strongest source: the document title linked to `/entities/<document_id>`, the heading path ("Monitoring › Thresholds") when the chunk has one, and the `span` as a quotation clamped to three lines with "Show more". A link on the quotation opens the chunk at `/entities/<entity_id>`. Further sources collapse behind "+N more sources". With no span (the code extractor stores none), the title and heading stand alone.

This needs the D5 evidence fields. `relationship_evidence.span` already exists and the text extractor fills it (`text_graph_writer.py`), so no ingestion change is needed. Reading it inside #25's projection, from current evidence rows of entitled entities only, keeps a confidential passage out of a reader's view, which pipeline test 3.2 checks.

*Alternative:* the chunk's opening text instead of the span. It is longer, often unrelated to the relationship, and a second read per row.

### D18. Grouped by source document, with filters, sorts and counts

The Candidates tab groups by source document by default (`sort=document`): a heading per document with its title, its candidate count and "Select all", then its candidates in chunk order.

- **Why documents, not concepts.** A reviewer checks a candidate against its source, so reading one document's candidates together means reading the source once. The text extractor works chunk by chunk, so its mistakes cluster by document and are often fixed together. Grouping by concept puts each candidate in two groups (it has two ends), and hub concepts such as "Policy" would form one huge group. The concept view is already the map's detail panel.
- **An edge with evidence from several documents** sits under its first document, by title then chunk position, and the document filter finds it under any of them.
- **Filters** (`CandidateFilters`): relationship type, source document and extractor, each a select listing counts ("depends_on · 15"), from `include=facets` on the same request. **Sorts:** by document (default), confidence, newest and type. All live in the URL (`type`, `document`, `extractor`, `sort`, `page`), so a filtered queue can be shared and Back works.
- **Paging across groups:** pages stay 50 rows (D8). A group cut by a page break shows "continued" on the next page, and its heading count comes from the facets, so it is the whole group's count, not the page's.
- **API:** `GET /graph/edges` gains `document_id`, `extractor_version`, `sort` and `include=facets`. Facets count by type, document and extractor, and give the confidence minimum and maximum, over the same visible window `total` counts (#25). It is the existing route, so `ROUTE_ACTIONS` and OPA don't change.

*Alternatives:* **a separate facets route** (another route and `ROUTE_ACTIONS` entry for counts the list query already scans); **grouping only within the loaded page in the browser** (group counts would be page counts, and filters would need every page loaded).

### D19. Confidence only when it says something

When the facets' `confidence_min` equals `confidence_max`, rows show no confidence, and one line above the list reads: "Every candidate here has confidence 1.00, so it isn't shown. Judge them by their evidence." Otherwise `ConfidenceBar` shows a short bar with the value as text, labelled "Confidence" for screen readers, and the confidence sort becomes useful. On the local stack every candidate is 1.00, so a column of identical numbers gave the reviewer nothing.

### D20. Bulk review through the shared write helper, without a bulk route

Each row has a checkbox. Shift-click or Shift+X selects a range, and each group heading has "Select all" for its rows on the page. A sticky `BulkActionBar` shows "8 selected" with "Promote selected", "Reject selected" and "Clear".

- **Writes:** the bar sends one existing call per edge (`POST …/promote`, or `DELETE …` with the review reason) through `adminWrite()` from `surface-admin-write-errors`, with per-call toasts off and at most four in flight. When all finish, one toast summarises: "12 promoted, 1 failed". Successful rows leave the list; failed rows stay selected with their error inline.
- **Bulk Reject** opens `ConfirmDialog` (from the same change) once, naming the count and the first few sentences.
- **Selection is limited to the loaded page** (at most 50), so a reviewer always sees what they act on.

*Why not a bulk route* (`POST /graph/edges/bulk`): a page is at most 50 writes, which take about two seconds at four in flight; each per-edge call already does what a bulk route would have to repeat (the OPA decision, #25's hidden-equals-missing check, one `graph_audit_log` row per edge, a per-edge result); and partial failure is natural with separate calls, where a bulk route would need its own rules for all-or-nothing versus partial success, a new `ROUTE_ACTIONS` entry and tests. If the hallway test (below) shows page-at-a-time is the bottleneck, a bulk route is a follow-up item.

### D21. Quieter actions, and what Reject means

Each row shows Promote (primary button) and Reject (outline button). "More actions" holds Edit type (D7), Open in map and Copy IDs.

- **Reject is the tombstone.** `POST /graph/edges/{id}/demote` sets the state to `candidate`, so on a candidate it changes nothing; today's Demote button is a no-op, and the only way to remove a wrong candidate is Delete. So Reject sends `DELETE /graph/edges/{id}` with the reason "rejected in candidate review", which the audit log records, and Demote and Delete leave candidate rows. A single Reject asks for confirmation through `ConfirmDialog`, as `surface-admin-write-errors` requires for every tombstone.
- **No red on every row.** Reject is an outline button; only the confirmation's button is destructive.

*Alternative:* a new `rejected` edge state that stops re-extraction recreating a rejected candidate. Worth having, but a knowledge-graph lifecycle change; Open Question 6.

### D22. Keyboard review

On the Candidates tab, rows use a roving tab index, so the current row holds focus and a screen reader reads its sentence. New single-key shortcuts in `src/lib/shortcuts.ts`, group "Candidate review":

| Key | Does |
|---|---|
| `J` / `K` | Next / previous candidate |
| `P` | Promote the current candidate |
| `R` | Reject the current candidate (opens the confirmation) |
| `X` | Select or clear the current candidate |
| `Shift+X` | Select the range from the last selected row |

They follow #19's rules: they never fire in a field, they turn off with the other single-key shortcuts, and the shortcuts dialog and `/help` list them because both render from the map. They are active only while the Candidates tab is mounted, which the shortcut handler checks through a `[data-candidate-review]` container, as `/` checks `[data-page-search]`. After a promote or reject, focus moves to the next row. None clashes with the `G` chords, whose second keys are O, G, V, E, Q, I and H.

### D23. Finished and empty states

With no candidates matching, the tab shows `EmptyState`: "Nothing to review", "Every suggested relationship here has been promoted or rejected.", a link to the map, and "Clear filters" when filters are set. When a reviewer clears the last row on a page that isn't the first, the page reloads the previous page instead.

### D24. One concept panel, opened from every concept name

The owner asked: "Clicking on any of the concepts should open a right panel (tailwind component) that shows a detailed view of the concept." `ConceptPanel` in `src/components/` is that panel, and it replaces both the map's inline `ConceptDetail` card and D8's earlier in-tab detail view. `ConceptDetail.tsx` is retired; its content moves into the panel.

**Basis.** The layout follows Tailwind Plus's "Application UI → Overlays → Drawers", after its "File details example": a header with the title, a state badge and a close button; scrollable sections; a definition list of metadata; and a sticky footer of actions. It's built on #19's Radix-based `src/components/ui/sheet.tsx` (`side="right"`), which already gives the focus trap, Esc to close, return of focus to the opener, and #19's motion tokens and reduced-motion rule. Styling is Tailwind 3.4 utilities on #19's tokens (`bg-panel`, `border`, `text-fg-muted`, `shadow-3`). No Headless UI React, Heroicons or other dependency is added; icons stay `lucide-react`. The owner approved Tailwind Plus-derived markup in this public repository on 2026-12-11, after seeing the mockup (Open Question 9).

**Layout.**

- **Width:** `max-w-md` (28 rem) from 768 px, with a transparent overlay so the page stays visible; below 768 px, full width over the dimmed overlay of the "With background overlay" variant.
- **Header:** the concept name (`h2`, wrapping, two lines at most), a state badge, the kind when the concept detail response carries one (`add-domain-ontology`; omitted otherwise), a Back control when the panel has history, and Close.
- **Body sections:** description; a definition list of aliases, kind, extractor and date added; "Source documents", titles linked to `/entities/<id>` (from the new `sources` field, below), each with its description and, once `add-document-understanding` lands, its quality badge. The first source document also shows its understanding with the rating control (`add-document-understanding`, PR #48), and admins get Edit on its description (`add-entity-descriptions`, PR #37, through the same `PATCH /entities/{id}` proxy route as the entity page); "Relationships" with the Confirmed/Candidate switch and counts, each a sentence (D16) naming the other concept, with `EvidenceQuote` beneath; and degree ("4 in · 2 out").
- **Footer (sticky):** Promote, Demote, Edit and Tombstone, with Merge into… (D7), Open in map, and Open full page in a "More" menu. Open full page shows only when the ontology concept page from `add-ontology-admin-ui` (#26) exists, which the panel reads from a constant in `src/lib/nav.ts` that #26 sets.

**Where it opens.** Map nodes and `MapConceptList` (which also refocus the map), Concepts tab rows, both names in a candidate sentence, and relationship names inside the panel. The vector page shows no concept names today (its hits are passages), so it has no trigger; it gets one when it shows concepts. `redesign-admin-data-pages` (#36, concepts on the entity page) and `add-ontology-admin-ui` (#26) reuse the panel. Whichever of the three lands first adds it, and the others rebase onto it.

**URL and history.**

- Opening sets `concept=<id>` on the current URL with `window.history.pushState`, which Next's App Router syncs with `useSearchParams` without a navigation or a server re-render. The list doesn't reload or lose scroll, selection or filters, and a link with `concept=` opens the page with the panel open.
- Browser Back closes the panel. Close and Esc call `history.back()` when the panel pushed its own entry, and otherwise `replaceState` without `concept` (a shared link opened directly).
- Clicking a relationship name inside the panel swaps the concept with `replaceState` and pushes the previous one onto an in-panel stack of up to 10, which the header's Back control walks. So browser Back still closes the panel in one step, as the owner asked. On the map, a swap also refocuses the map behind the panel.

**Data.** The panel reads `GET /graph/concepts/{id}` through the proxy when it opens, and shows a skeleton until it answers. Two additions come from the graph API, both inside #25's projection: the neighbours' `evidence` (D5), and a new `sources` list of the concept's entitled current sources, each `{entity_id, title, document_id, document_title}`, most recent first. The panel then reads the first source document's `GET /entities/{document_id}` for its description, understanding and quality, so the graph response carries no entity fields and each follows the entity's own entitlement.

**States.** A 404 (missing or hidden, which #25 makes identical) shows "Concept not available" with no name, even when the clicked name was on screen, so the panel never confirms that a hidden concept exists. A `503 policy_unavailable` shows "The access policy is unavailable" with Retry, and any other failure shows "Couldn't load this concept" with Retry.

**Actions.** Writes go through `adminWrite()` from `surface-admin-write-errors`, and Tombstone uses its `ConfirmDialog`, which opens over the panel. Edit turns the body into a form (name, description, aliases) with Save and Cancel in the footer, and notes that everyone who can see the concept will see the change (#25 stores it as owner-set text). After a write the page refreshes behind the panel; after a tombstone the panel closes.

*Alternatives:*
- **A non-modal side panel** that leaves the map clickable. The owner asked for a slide-over with focus trap and Esc; a non-modal panel needs its own focus management and returns the layout shift that the reserved column fixed. On the map, relationship names inside the panel do the walking.
- **Headless UI's `Dialog`**, as the Tailwind Plus example uses. It duplicates Radix, which #19 already ships for every overlay.
- **A full page per concept** (`/graph/concepts/<id>`). It leaves the list, which is what the owner objected to; #26's concept page covers the full-page need.
- **A route-level intercepted modal** (Next parallel routes). It re-renders the server page tree on open and adds route files for one panel.

### How this change is judged

It adds no benchmark row. It's kept when:

- each audit finding has an e2e or vitest check that fails on today's code and passes after;
- #19's gates pass on every graph tab, concept detail and the vector results with an empty exceptions list for these routes;
- pipeline tests show the new fields carry only projected names and entitled evidence, using #25's fixtures;
- `make smoke`, `make e2e` and the full `make hydration-stress` pass;
- **candidate review passes a hallway test:** three people who haven't seen the page each decide 20 candidates from the demo corpus in under five minutes, from the rows alone, and agree with the owner's decision on at least 17 of them;
- no UUID is visible on the Candidates tab by default (an e2e check over the tab panel's text);
- a reviewer can promote and reject a page of candidates by keyboard alone, and bulk actions report partial failures correctly against stubbed errors;
- clicking a concept name on each surface (map node, map list, Concepts row, both names in a candidate sentence, a relationship inside the panel) opens the panel in e2e; Esc closes it and focus returns to the name; Back closes it without reloading the list; and axe passes with the panel open on the map, the Concepts tab and the Candidates tab, in both themes and at 390 px;
- the owner accepts a walkthrough of both pages in both themes, at 1440 px and 390 px, by keyboard.

## Risks / Trade-offs

- **[#25 slips and blocks this change]** → The UI-only phases don't need it. Open Question 1 lets the owner land them first.
- **[New fields leak hidden names or titles]** → Built only inside #25's projection, over the IDs it already returns; pipeline tests reuse #25's `confidential:legal` fixture to check a reader sees neither.
- **[Conflicts with #26 in `ConceptDetail` and `ConceptRow`]** → Neither modifies the other's requirements; the second to land rebases, and #26's link moves to the panel's Open full page (D1, D24).
- **[Server-run searches re-run on Back]** → Next's router cache serves back and forward navigations; task 5.5 asserts one query-log row per search.
- **[Grouping hides a relevant passage]** → The group's count and disclosure are always visible, and the passage count line says how many there are.
- **[The default seed is a poor starting point]** → It is always connected, the search box and list are one keystroke away, and Open Question 3 tracks a degree-based seed.
- **[Renaming "Candidate review" breaks selectors]** → `e2e/graph.spec.ts` is updated in the same phase; #26 and #25's e2e don't use the label.

- **[Bulk writes are slow or overload the pipeline]** → Four in flight, at most 50 per action; the summary toast arrives in about two seconds. A bulk route is the follow-up if the hallway test shows it's needed (D20).
- **[Sorting and facets over the visible window are slow]** → They run over the same bounded window #25's `total` already scans (`graph.list_scan_limit`), in the same query; the `pipeline.graph_entitle` span shows the cost.
- **[Spans quote confidential text]** → Read only from #25's current, entitled evidence rows; test 3.2 checks a reader sees no confidential span.
- **[Single-key review shortcuts clash with assistive technology]** → #19's rules apply: not in fields, off with the other single-key shortcuts, listed in the shortcuts dialog.
- **[Rejected candidates come back on re-extraction]** → Task 3.6 checked (2026-12-15), and ingestion unit tests pin it. The text extractor, which writes almost every candidate, never revives one: its upsert doesn't touch `state`, so a rejected (tombstoned) edge stays tombstoned and only gains the chunk as evidence (`test_re_extraction_keeps_a_rejected_candidate_tombstoned`). The code graph writer does: its upsert sets `state` to the extracted one, so an `AMBIGUOUS` code relationship rejected in review returns as a candidate when its file is re-ingested, with its old `tombstoned_at` left set (`test_rewriting_an_edge_overwrites_its_state_even_when_tombstoned`). The tombstone reason makes them findable; Open Question 6 asks about a `rejected` state that both writers would respect.
- **[Scope grows past M]** → Candidate review is now the largest part. Open Question 7 offers to split it into its own item.

- **[`pushState` and Next's router disagree]** → Next documents `window.history.pushState` and `replaceState` as supported and synced with `useSearchParams`; vitest covers open, swap, Back and close, and e2e checks the list isn't refetched.
- **[The modal panel hides the map]** → It covers at most 28 rem at desktop over a transparent overlay; relationship names inside it walk the graph and refocus the map behind it.
- **[Three changes each add the panel]** → Whichever of this change, #36 and #26 lands first adds `ConceptPanel`; the others rebase onto it rather than adding their own.

## Migration Plan

No data change. The new response fields are additive: older clients ignore them, and the admin UI and pipeline ship together. Old URLs keep working: `/graph?concept_id=<id>` opens concept detail, and `/vectors?q=` runs as before. Roll back by reverting the pull request.

## Open Questions

1. If `add-graph-entitlement` slips by more than two weeks, may the UI-only phases (2, 4 and the labels in 5) land first, with names, titles and paging after #25?
2. Should a document group show one passage by default, or two?
3. Is a degree-based map seed worth a follow-up item, once #25's projection makes per-caller degree affordable?
4. "Candidates" or "Suggestions" as the tab label? This design uses "Candidates", which matches the API's state name.
5. Should relationship phrases move from the admin UI's map to a `phrase` column on the vocabulary, so admins can edit them?
6. Should rejecting a candidate set a new `rejected` state that re-extraction respects, instead of a tombstone? That's a knowledge-graph lifecycle change for its own item.
7. Candidate review (D16 to D23, phase 4b) is self-contained. Should it split into its own roadmap item to keep this one at Size M?
8. May a single Reject skip confirmation during keyboard review, with an undo instead? That would need an un-tombstone route, which doesn't exist.
9. **Resolved 2026-12-11: the owner approved Tailwind Plus-derived markup.** Original question, kept for the record. **Tailwind Plus licence:** its licence lets you use components inside an end product but not republish them as a component library or kit. `ConceptPanel` would be markup derived from the "File details example", living in this public open-source repository as part of the admin UI. Is the owner content with that, or should the panel be built from scratch with utilities to the same layout? The design doesn't depend on the answer.
