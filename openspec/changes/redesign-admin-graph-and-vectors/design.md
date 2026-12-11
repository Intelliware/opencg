## Context

See `proposal.md` for the audit findings. This change finishes `/graph` and `/vectors` on the design system that `redesign-admin-ui` (PR #19) built: its tokens, `PageHeader`, page frame, command registry (`src/lib/commands.ts`), shortcut map, `e2e/a11y-exceptions.ts` and the axe, layout-shift, phone-width and hydration gates. Nothing here restyles the shell.

What the code and the running stack show:

- **The map's seed** is picked in `graph/page.tsx`: `params.focus`, else the first confirmed concept in the first 50 of `GET /graph/concepts`, else the first concept. Concept lists are ordered by name, not by connections, so the seed can be an island. The canvas (`react-force-graph-2d`) already reads theme tokens (#19, D3), but it has no text alternative and no keyboard path.
- **`GET /graph/edges`** returns `from_concept_id`, `to_concept_id` and `evidence_entity_ids` only. On the local stack it reports `total: 781` and `has_more: true` for candidates. `GET /graph/concepts/{id}` already returns each neighbour's peer name, but evidence there is also IDs only.
- **`add-graph-entitlement`** (PR #25, proposed) projects every concept and edge from the caller's entitled sources and adds `has_more`, with `total` counting visible rows in a bounded scan window. Any name or title this change adds must come from that projection, or it leaks what #25 hides.
- **Vector hits** come from Qdrant points whose payload already holds `parent_entity_id` and `chunk_index` (`pipeline_runner.py`); `admin_routes.py` drops them when it builds `VectorSearchHit`.
- **The vector page** runs a `?q=` hand-off on the server (#19, D5), keyed so each server render remounts `VectorExplorer`, and only for same-origin or direct navigations (`isOwnNavigation()`). Searches typed into the form are client fetches that leave the URL alone.
- **Graph writes** go through per-component `call()` helpers that treat any non-401/403 status as success. `surface-admin-write-errors` (PR #30's roadmap item) replaces them with a shared helper and adds confirmation dialogs for destructive actions.
- **`e2e/a11y-exceptions.ts`** has no route or story entries for these pages; the `RedesignItem` type still names this item.

## Goals / Non-Goals

**Goals:**

- Every audit finding above has a fix and a check that would catch it coming back.
- The map is useful on first open, and everything it shows is reachable by keyboard and screen reader.
- Concept and document references read as names and titles, never UUIDs.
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

**`add-ontology-admin-ui` (#26)** adds an "Open concept page" link to `ConceptDetail` and `ConceptRow`, both of which this change rewrites. Neither change modifies a requirement the other modifies, so whichever lands second rebases its component edits. **`fix-entitled-list-paging`** changes how many hits come back, not their shape, so the order doesn't matter.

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
- **The reserved detail column** (#19) stays, so the list appearing doesn't shift the canvas: the list sits in the same column under the detail card at `lg`.

### D5. Names and titles come from the graph API, inside #25's projection

Two additive fields, both built by #25's projection helper for the caller:

- **Edge list items** (`GET /graph/edges`) gain `from_concept_name` and `to_concept_name`: the projected names of the two endpoints. #25 shows an edge only when both concepts are visible, so both names always exist.
- **Evidence** on edge list items and on `Neighbour` gains `evidence: [{entity_id, title, source_uri}]`, one per entitled evidence entity, in the same order as `evidence_entity_ids`, which stays for compatibility. The title and URI are joined from `opencg.entity` for exactly the IDs #25 already returns, so the caller learns nothing they couldn't read at `/entities/<id>`.

`EvidenceLinks` renders each as a link to `/entities/<id>` labelled by `title`, else the last segment of `source_uri`, else "Untitled source", with the full URI in a tooltip. More than three collapse behind "+N more".

*Alternatives:* **the UI fetches each concept** (two reads per row, 100 per page); **a batch name-lookup route** (a new route, `ROUTE_ACTIONS` entry and entitlement check for a join the edge query can do).

### D6. Candidate rows that read as sentences and fit a phone

`CandidateEdgeRow` becomes: "**Payments API** `depends_on` **Ledger**", the confidence as "Confidence 0.92", and the evidence links. Promote and Demote stay visible; Edit type and Delete move to a "More actions" menu.

- At 768 px and wider, a grid row; below, a stacked card with the actions on their own line. The `min-w-[40rem]` scroll container goes.
- The tab opens with one paragraph: what a candidate relationship is, what Promote and Demote do, and that every change is audited.
- After a write, the list refreshes in place and keeps the page (D8).

### D7. A concept picker for merge and a dialog for edit type

- **`ConceptPicker`** (in a Radix dialog, "Merge into <name>"): a `cmdk` combobox over the debounced `GET /graph/concepts?search=` (as `ConceptSearch` does), multi-select with removable chips, excluding the target and tombstoned concepts. The submit button names the result ("Merge 2 concepts into Ledger"), which is the confirmation. It posts the existing merge route through the shared write helper.
- **`EditTypeDialog`:** a select of the vocabulary's non-deprecated types with each one's description, the current type preselected. Submit is disabled until the type changes.
- Neither uses `window.prompt()`; a vitest fails if `prompt(` appears in `src/`.

### D8. Paging, and concept detail inside the Concepts tab

- **Paging:** the Concepts and Candidates tabs read `?page=` (1-based, default 1) and send `offset = (page - 1) × 50`. `ListPager` shows "Showing 51–100", Previous (disabled on page 1) and Next (disabled when `has_more` is false). No "of N": #25's `total` counts only a bounded window, so it would mislead.
- **A page past the end** shows "No more results" and a link to page 1, not an empty list without explanation.
- **Concept detail** opens at `/graph?tab=concepts&concept_id=<id>`, inside the tab panel with the tab bar and Concepts selected. A "Back to concepts" link keeps `search` and `page`, and "Open in map" goes to `/graph?tab=map&focus=<id>`. The old `/graph?concept_id=<id>` URL (used by #25's e2e) renders the same view.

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

- `e2e/routes.ts` gains `/graph?tab=concepts&concept_id=[id]`, `/graph?tab=candidates&page=2` and `/vectors?q=[fixture query]`, so axe, layout shift and phone width run on detail-in-tab, a second page and a rendered result list. The hydration-stress route list gains the same.
- `RedesignItem` loses `"redesign-admin-graph-and-vectors"`, so no entry can name this item again.
- At 390 px and 360 px, the e2e checks that no candidate row, tab list or vector result is wider than its container, and that every row action is visible.

### D15. Storybook

Every new shared component has stories for its states: `GraphTabs` (each tab, pending), `MapConceptList` (empty, many, focused), `MapLegend`, `ListPager` (first, middle, last page), `ConceptPicker` (empty, results, selected, no matches), `EditTypeDialog`, `EvidenceLinks` (title, URI fallback, untitled, overflow), `VectorResultGroup` (one passage, several), `SearchUsage` (priced, unpriced). Changed components' stories (`CandidateEdgeRow`, `ConceptRow`, `ConceptDetail`, `NeighbourRow`, `VocabRow`, `VectorHit`) gain names, titles and a phone-width viewport. The Storybook axe gate runs on all of them with no exceptions.

### How this change is judged

It adds no benchmark row. It's kept when:

- each audit finding has an e2e or vitest check that fails on today's code and passes after;
- #19's gates pass on every graph tab, concept detail and the vector results with an empty exceptions list for these routes;
- pipeline tests show the new fields carry only projected names and entitled evidence, using #25's fixtures;
- `make smoke`, `make e2e` and the full `make hydration-stress` pass;
- the owner accepts a walkthrough of both pages in both themes, at 1440 px and 390 px, by keyboard.

## Risks / Trade-offs

- **[#25 slips and blocks this change]** → The UI-only phases don't need it. Open Question 1 lets the owner land them first.
- **[New fields leak hidden names or titles]** → Built only inside #25's projection, over the IDs it already returns; pipeline tests reuse #25's `confidential:legal` fixture to check a reader sees neither.
- **[Conflicts with #26 in `ConceptDetail` and `ConceptRow`]** → Neither modifies the other's requirements; the second to land rebases (D1).
- **[Server-run searches re-run on Back]** → Next's router cache serves back and forward navigations; task 4.5 asserts one query-log row per search.
- **[Grouping hides a relevant passage]** → The group's count and disclosure are always visible, and the passage count line says how many there are.
- **[The default seed is a poor starting point]** → It is always connected, the search box and list are one keystroke away, and Open Question 3 tracks a degree-based seed.
- **[Renaming "Candidate review" breaks selectors]** → `e2e/graph.spec.ts` is updated in the same phase; #26 and #25's e2e don't use the label.

## Migration Plan

No data change. The new response fields are additive: older clients ignore them, and the admin UI and pipeline ship together. Old URLs keep working: `/graph?concept_id=<id>` opens concept detail, and `/vectors?q=` runs as before. Roll back by reverting the pull request.

## Open Questions

1. If `add-graph-entitlement` slips by more than two weeks, may the UI-only phases (2, 4 and the labels in 5) land first, with names, titles and paging after #25?
2. Should a document group show one passage by default, or two?
3. Is a degree-based map seed worth a follow-up item, once #25's projection makes per-caller degree affordable?
4. "Candidates" or "Suggestions" as the tab label? This design uses "Candidates", which matches the API's state name.
