## ADDED Requirements

### Requirement: Accessible graph tabs

The `/graph` views SHALL be a tab list with tab and tab panel roles. Arrow keys, Home and End MUST move focus between tabs, and Enter or Space MUST activate one, navigating to `/graph?tab=<view>`. Each view MUST stay reachable by URL. At 360 px the tab list MUST fit its container without scrolling.

#### Scenario: Keyboard moves between tabs

- **WHEN** focus is on the Map tab and the user presses Right Arrow, then Enter
- **THEN** focus moves to the Concepts tab and the browser opens `/graph?tab=concepts` with Concepts selected

#### Scenario: Tabs fit a phone

- **WHEN** `/graph` renders at 360 px or 390 px wide
- **THEN** the tab list's `scrollWidth` is no greater than its `clientWidth` and all four tabs are visible

### Requirement: Map opens on a connected concept

With no `focus` in the URL, the Map SHALL focus the concept that appears most often among the first 50 confirmed relationships. With none, it MUST use candidate relationships, turn candidates on and say so. With no relationships but some concepts, it MUST list concepts to start from instead of an empty canvas.

#### Scenario: Seed from confirmed relationships

- **WHEN** an operator opens `/graph` and confirmed relationships exist
- **THEN** the map's focus is the concept appearing most often in `GET /graph/edges?state=confirmed&limit=50`, and the map shows at least one relationship

#### Scenario: Only candidate relationships exist

- **WHEN** an operator opens `/graph` and every relationship is a candidate
- **THEN** the map focuses the concept appearing most often among candidate relationships, with candidates shown and a note saying no confirmed relationships exist yet

#### Scenario: Concepts but no relationships

- **WHEN** concepts exist but no relationships do
- **THEN** the Map shows "No relationships yet" with concepts listed as links that focus the map, and a link to the Concepts tab

### Requirement: Map text alternative and keyboard list

The Map SHALL list every concept on the map as a button with its name, state and connection count, and activating one MUST focus it as a node click does. The canvas MUST have an image role and a label summarising the concepts and relationships shown. A legend MUST explain confirmed and candidate relationships, and candidates MUST be toggled by a labelled switch.

#### Scenario: Focus a concept without a pointer

- **WHEN** a keyboard user tabs to "Ledger" in the map's concept list and presses Enter
- **THEN** Ledger becomes the focus, the URL's `focus` changes, the traversal reloads and Ledger's detail panel opens

#### Scenario: Screen reader summary

- **WHEN** the map shows 12 concepts and 15 relationships around "Catalogue"
- **THEN** the canvas's accessible name states those counts and the focused concept

### Requirement: Candidate relationships read as sentences

Each candidate SHALL read as "<from name> <relationship phrase> <to name>", with the type's vocabulary description as a one-line explanation, and both concepts' descriptions clamped to two lines beneath. No UUID MUST be visible by default. Below 768 px rows MUST stack with every action visible. The tab MUST explain what a candidate is and what Promote and Reject do.

#### Scenario: A candidate as a sentence

- **WHEN** the Candidates tab renders a `depends_on` edge from "Transaction Monitoring Threshold Tuning" to "AML/ATF Policy"
- **THEN** the row reads "Transaction Monitoring Threshold Tuning depends on AML/ATF Policy", with `depends_on`'s description and both concepts' descriptions beneath

#### Scenario: No UUIDs by default

- **WHEN** the Candidates tab renders a page of candidates
- **THEN** no text in the tab panel matches a UUID

#### Scenario: Phone width

- **WHEN** the Candidates tab renders at 390 px wide
- **THEN** no row is wider than its container and Promote, Reject and the "More actions" menu are visible on every row

### Requirement: Candidate evidence shown inline

Each candidate SHALL show its evidence inline: the source document's title linked to its entity page, the section heading when the chunk has one, and the extracted passage (`span`) quoted, clamped to three lines with a control to expand. With no passage, it MUST show the title and heading alone. More than one source MUST collapse behind "+N more sources".

#### Scenario: Evidence with a passage

- **WHEN** a candidate's evidence chunk is in "AML Programme Manual", under "Monitoring › Thresholds", with a stored span
- **THEN** the row shows the title as a link, "Monitoring › Thresholds" and the quoted span

#### Scenario: Evidence without a passage

- **WHEN** a candidate's evidence has no stored span
- **THEN** the row shows the source title and heading, and no empty quotation

### Requirement: Candidate review grouped by document

The Candidates tab SHALL group candidates under their source document by default, each heading showing the document title and its candidate count. It MUST offer filters by relationship type, source document and extractor, each listing counts, and sorts by document, confidence, newest and type. Filters and sort MUST live in the URL.

#### Scenario: Group heading with count

- **WHEN** 14 visible candidates come from "AML Programme Manual"
- **THEN** their group heading reads "AML Programme Manual" with "14 candidates"

#### Scenario: Filter by type

- **WHEN** a reviewer picks `depends_on` in the type filter
- **THEN** the URL gains `type=depends_on`, the list shows only `depends_on` candidates, and the filter shows the count beside each type

### Requirement: Confidence shown only when it varies

When every visible candidate has the same confidence, the Candidates tab SHALL hide confidence and state once that every candidate has that value. Otherwise each row MUST show confidence as a labelled bar with its value as text.

#### Scenario: Identical confidence

- **WHEN** every visible candidate has confidence 1.00
- **THEN** no row shows a confidence, and one line says every candidate here has confidence 1.00

#### Scenario: Varying confidence

- **WHEN** visible candidates have confidences 0.62 and 0.91
- **THEN** each row shows a bar with its value as text, labelled "Confidence"

### Requirement: Bulk candidate review

A reviewer SHALL select candidates by checkbox, by Shift-click or Shift+X for a range, and by "Select all" per group, and then Promote or Reject the selection. Bulk Reject MUST ask for one confirmation. Writes MUST go through the shared write helper, at most four at a time, and end in one summary toast that names failures.

#### Scenario: Bulk promote with a failure

- **WHEN** a reviewer selects 13 candidates and presses "Promote selected", and one write fails
- **THEN** one toast reads "12 promoted, 1 failed", the failed row stays selected with its error, and the 12 leave the list

#### Scenario: Bulk reject confirms once

- **WHEN** a reviewer presses "Reject selected" with 8 candidates selected
- **THEN** one confirmation dialog names 8 candidates, and nothing is sent until it is confirmed

### Requirement: Candidate review actions

Each candidate row SHALL show Promote as the primary action and Reject as a secondary one, and put Edit type, Open in map and Copy IDs in a "More actions" menu. Reject MUST tombstone the edge with the reason "rejected in candidate review" after confirmation. Candidate rows MUST NOT offer Demote, which leaves a candidate unchanged.

#### Scenario: Reject one candidate

- **WHEN** a reviewer presses Reject on a row and confirms
- **THEN** the UI sends `DELETE /graph/edges/{id}` with reason "rejected in candidate review", and the row leaves the list

### Requirement: Keyboard candidate review

On the Candidates tab, J and K SHALL move between rows, P promote the current row, R reject it, and X toggle its selection. They MUST be single-key shortcuts in the shortcut registry, listed in the shortcuts dialog and on `/help`, inactive in fields and when single-key shortcuts are off. The current row MUST hold focus.

#### Scenario: Review by keyboard

- **WHEN** a reviewer on the Candidates tab presses J twice, then P
- **THEN** focus moves to the second row and that candidate is promoted

#### Scenario: Shortcuts are discoverable

- **WHEN** a user opens the shortcuts dialog
- **THEN** it lists J, K, P, R and X under "Candidate review"

### Requirement: Finished candidate review

When no candidates match, the Candidates tab SHALL say "Nothing to review", with a link to the map, and, when filters are set, a control that clears them.

#### Scenario: Queue emptied

- **WHEN** a reviewer resolves the last visible candidate
- **THEN** the tab shows "Nothing to review" and a link to the map

### Requirement: Evidence links name their source

Every evidence link on the graph pages SHALL be labelled with the source entity's title, else the last segment of its `source_uri`, else "Untitled source", and MUST link to `/entities/<entity_id>`. More than three links MUST collapse behind a "+N more" control.

#### Scenario: Evidence on the detail panel

- **WHEN** the map's detail panel shows a neighbour whose evidence entity is titled "Settlement runbook"
- **THEN** its evidence link reads "Settlement runbook" and opens that entity's page

### Requirement: Concept picker and relationship type dialog

Merging concepts SHALL use a dialog with a searchable, multi-select list of concepts by name that excludes the target and tombstoned concepts, and whose submit button names the result. Editing a relationship's type MUST use a dialog listing the vocabulary's non-deprecated types. The admin UI MUST NOT call `window.prompt()`.

#### Scenario: Merge by name

- **WHEN** an admin opens "Merge into…" on "Ledger", searches "ledg", selects "General ledger" and presses "Merge 1 concept into Ledger"
- **THEN** the UI posts `/graph/concepts/merge` with `into_id` of Ledger and `from_ids` of General ledger, and no concept ID was typed

#### Scenario: Edit a relationship type

- **WHEN** an admin chooses Edit type on a candidate row and picks `depends_on` from the dialog's list
- **THEN** the UI patches the edge with `type = depends_on`; deprecated types are not offered

### Requirement: Paged graph lists

The Concepts and Candidates tabs SHALL page 50 rows at a time through a `page` URL parameter, with Previous and Next controls driven by `has_more` and a "Showing 51–100" range. A page past the end MUST say there are no more results and link to the first page.

#### Scenario: Next page of candidates

- **WHEN** an operator on `/graph?tab=candidates` presses Next and the first page reported `has_more = true`
- **THEN** the browser opens `/graph?tab=candidates&page=2`, which calls `GET /graph/edges?state=candidate&limit=50&offset=50`

#### Scenario: Last page

- **WHEN** a page's response has `has_more = false`
- **THEN** Next is disabled

### Requirement: Shared concept panel

The admin UI SHALL show concept detail in one shared `ConceptPanel`, a right-side slide-over: header with name, state and close; description, aliases, kind when the API gives one, source documents, relationships as sentences with evidence, extractor and date; and a sticky footer of actions. It MUST trap focus, close on Esc, return focus to the opener, and be full width below 768 px.

#### Scenario: Open and close by keyboard

- **WHEN** a keyboard user activates the concept name "Ledger" and then presses Esc
- **THEN** the panel opens with focus inside it showing Ledger's detail, and after Esc it closes and focus returns to the "Ledger" name

#### Scenario: Full width on a phone

- **WHEN** the panel opens at 390 px wide
- **THEN** it covers the full width over a dimmed background, and the page doesn't scroll sideways

### Requirement: Concept panel opens from every concept name

On the graph pages, activating a concept name SHALL open `ConceptPanel` for it: map nodes and the map's concept list, Concepts tab rows, both names in a candidate sentence, and relationship names inside the panel, which swap the panel to that concept with a Back control keeping up to 10 previous concepts.

#### Scenario: From a candidate sentence

- **WHEN** a reviewer clicks "AML/ATF Policy" in a candidate sentence
- **THEN** the panel opens for AML/ATF Policy, and the candidate list keeps its scroll position, selection and filters

#### Scenario: Walk and go back inside the panel

- **WHEN** the panel shows Ledger, and the user clicks "General ledger" in its relationships and then the panel's Back control
- **THEN** the panel shows General ledger, then Ledger again, without closing

### Requirement: Concept panel URL state

An open panel SHALL be in the current page's URL as `concept=<id>`, set without a navigation or a server re-render, so a link opens the page with the panel open and browser Back closes it. Swapping concepts inside the panel MUST replace the parameter. `/graph?concept_id=<id>`, with or without `tab=concepts`, MUST open the Concepts list with the panel open.

#### Scenario: Back closes the panel

- **WHEN** a user on `/graph?tab=candidates&type=uses` opens a concept and presses the browser's Back
- **THEN** the URL returns to `/graph?tab=candidates&type=uses`, the panel closes, and the list isn't reloaded

#### Scenario: Shared link

- **WHEN** a user opens `/graph?tab=concepts&concept=<Ledger's id>`
- **THEN** the Concepts list renders with the panel open on Ledger

#### Scenario: Old detail URL

- **WHEN** a user opens `/graph?concept_id=<Ledger's id>`
- **THEN** the Concepts tab renders with the panel open on Ledger, and the URL shows `tab=concepts&concept=<Ledger's id>`

### Requirement: Concept panel unavailable and error states

While loading, the panel SHALL show a skeleton. A missing or hidden concept MUST show "Concept not available" without any name, as for an ID that doesn't exist. A `503 policy_unavailable` or other failure MUST show an error state with Retry, and no concept data.

#### Scenario: Hidden concept

- **WHEN** `bob` opens a link with `concept=<legal concept id>`
- **THEN** the panel says "Concept not available" and shows no name, description or relationships

#### Scenario: Policy outage

- **WHEN** the concept read returns `503 policy_unavailable`
- **THEN** the panel says the access policy is unavailable and offers Retry

### Requirement: Concept panel actions

The panel footer SHALL offer Promote, Demote, Edit and Tombstone for the concept, with Merge into… and Open in map, and Open full page only when the ontology concept page exists. Writes MUST use the shared write helper, Tombstone MUST confirm first, and Edit MUST edit name, description and aliases inside the panel.

#### Scenario: Tombstone from the panel

- **WHEN** an admin presses Tombstone in the panel and confirms
- **THEN** the UI sends `DELETE /graph/concepts/{id}`, the panel closes on success, and the page refreshes

#### Scenario: Open in map

- **WHEN** a user presses "Open in map" in the panel on the Concepts tab
- **THEN** the browser opens `/graph?tab=map&focus=<id>&concept=<id>`

### Requirement: Vector searches are in the URL

Every search on `/vectors` SHALL navigate to `/vectors?q=<text>&k=<top_k>` and run on the server, under the same origin check as the palette hand-off. Back and Forward MUST show earlier searches without running them again. `k` MUST default to 10 and be clamped to 1–100.

#### Scenario: Share a search

- **WHEN** an operator searches "fee schedule" with 20 results from the form
- **THEN** the URL becomes `/vectors?q=fee%20schedule&k=20`, and opening that URL from the address bar shows the same search

#### Scenario: Back returns to the previous search

- **WHEN** an operator searches "fee schedule", then "card limits", then presses Back
- **THEN** the page shows "fee schedule" and its results, and no new query-log row is written

### Requirement: Vector results grouped by document

The vector page SHALL group hits sharing a `parent_entity_id` into one result, ordered by each group's best hit, showing its best passage and its other passages behind a disclosure. Document titles MUST link to `/entities/<parent>` and passages to `/entities/<entity_id>`. A count line MUST give passages and documents.

#### Scenario: Two passages from one document

- **WHEN** hits 1 and 4 are passages of document D and the other eight come from seven documents
- **THEN** D appears once, first, with "1 more passage from this document", and the count line reads "10 passages from 8 documents"

### Requirement: Plain-language search usage

The vector page SHALL label a search's usage as "Embedding model", "Provider", "Query tokens" and "Estimated cost", with a short explanation of what the search spent, and MUST NOT show raw field names such as `tokens_in`.

#### Scenario: Usage after a search

- **WHEN** a search completes
- **THEN** the usage line shows the four labels with their values and no text `tokens_in`

### Requirement: Graph and vector pages pass the gates without exceptions

The accessibility, layout-shift and phone-width gates SHALL cover each graph tab, concept detail in its tab, a second page of candidates and `/vectors` with results. `e2e/a11y-exceptions.ts` MUST have no entry for these routes or their components, and MUST NOT accept `redesign-admin-graph-and-vectors` as a roadmap item.

#### Scenario: Gates on the redesigned routes

- **WHEN** `make e2e` and `make storybook-a11y` run
- **THEN** no serious or critical axe finding, layout shift of 0.1 or more, or page wider than 360 px occurs on those routes or stories

### Requirement: Source documents in the concept panel

The concept panel's source documents SHALL each show the document's title, linked to its entity page, its description when it has one, and its quality badge. The first SHALL show its understanding with the rating control, and an admin SHALL be able to edit its description in the panel. Entity fields MUST come from the entity read routes, under the entity's entitlement; a source document the viewer may not see MUST NOT be shown.

#### Scenario: Admin edits a description from the panel

- **WHEN** an admin opens a concept's panel, edits its first source document's description and saves
- **THEN** the panel shows the new description
- **AND** the document's entity page shows the same text

#### Scenario: Reader rates from the panel

- **WHEN** a reader rates the first source document's understanding in the panel
- **THEN** the rating is saved and the panel shows the updated quality score

#### Scenario: Hidden source document

- **WHEN** a concept's second source document is `confidential:legal` and `bob` opens the concept's panel
- **THEN** the panel lists only the documents `bob` may read, with no title, count or marker for the hidden one

## MODIFIED Requirements

### Requirement: Every primary action is in the command palette

The palette SHALL offer, from one command registry: go to each of the six pages, to Connect ("Go to Connect", found also by "MCP" and "AI tool") and to Help and status, search vectors for the typed text, find a concept by the typed text, browse concepts (`/graph?tab=concepts`), review candidate relationships (`/graph?tab=candidates`), manage relationship types (`/graph?tab=vocabulary`), start a git ingestion run, switch theme to light, dark or system, collapse or expand the sidebar, show keyboard shortcuts, and sign out in `oidc` mode. Page actions such as tombstone, promote and merge are added by the follow-up page redesigns.

#### Scenario: Registry covers navigation and declared actions

- **WHEN** the command registry unit test runs
- **THEN** every sidebar navigation item and every action listed in this requirement has a command
- **AND** the test fails naming any listed action without a command

#### Scenario: Hand-off commands carry the typed text

- **WHEN** a user types `fee schedule` in the palette and runs "Search vectors for “fee schedule”"
- **THEN** the browser opens `/vectors?q=fee%20schedule` and the vector search runs for that text without another click
- **AND** the results are part of the page's first render, so nothing moves after it loads

#### Scenario: A second hand-off while on the vector page

- **WHEN** a user on `/vectors?q=fee%20schedule` runs "Search vectors for “card limits”" from the palette
- **THEN** the page shows the results for `card limits`, not the previous query's

#### Scenario: A repeated hand-off replaces a search typed since

- **WHEN** a user on `/vectors?q=fee%20schedule` searches for `card limits` in the page's form, so the URL becomes `/vectors?q=card%20limits&k=10`, and then runs "Search vectors for “fee schedule”" from the palette
- **THEN** the form shows `fee schedule` and its results, not `card limits`

#### Scenario: A hand-off link from another site does not search

- **WHEN** the browser opens `/vectors?q=fee%20schedule` from a page on another origin, including a sibling subdomain or another localhost port, or sends no `Sec-Fetch-Site` header
- **THEN** the page fills in the search field and says the search hasn't run, and no embedding or vector search request is made until the user presses Search
- **AND** opening the same URL from the admin UI, the address bar or a bookmark runs the search as above

#### Scenario: Find a concept by name

- **WHEN** a user types `catalogue` in the palette and runs "Find concept “catalogue”"
- **THEN** the browser opens `/graph?tab=concepts&search=catalogue`

#### Scenario: Review candidates from the palette

- **WHEN** a user runs "Review candidate relationships" from the palette
- **THEN** the browser opens `/graph?tab=candidates`

#### Scenario: Start an ingestion run

- **WHEN** a user runs "Start a git ingestion run" from another page, or while already on `/ingestion`
- **THEN** `/ingestion` shows with the repository URL field of the Run-now form focused, and focus is not returned to the control that opened the palette

#### Scenario: Mode-specific commands

- **WHEN** the auth mode is `none`
- **THEN** the palette lists no "Sign out" command
- **AND** in `oidc` mode it does, and running it signs the user out exactly as the user menu's Sign out does

#### Scenario: Connect is found by what it is for

- **WHEN** a user types `MCP` or `AI tool` in the palette
- **THEN** "Go to Connect" is listed, and running it opens `/connect`

### Requirement: Vector neighbourhood exploration

The admin UI SHALL expose vector search at `/vectors`. An operator MUST be able to enter free text and get the top-K nearest catalogue entities by score, each with title, `source`, `source_uri`, `classification`, a snippet and its score to four decimal places, plus the model and provider used. Each passage MUST offer "More like this", which searches for its text. A status line MUST show the embedding model and dimension.

#### Scenario: Free-text vector search

- **WHEN** an operator submits a query string with `top_k = 20`
- **THEN** the page calls `POST /search/vector` on the pipeline and renders up to 20 hits with the required fields
- **AND** each hit shows the score formatted to four decimal places

#### Scenario: Show neighbours of an entity

- **WHEN** an operator chooses "More like this" (formerly "show neighbours") on a passage
- **THEN** the browser opens `/vectors?q=<the passage's text>&k=<top_k>` and shows that search's results

#### Scenario: Status header reflects active model

- **WHEN** the page loads
- **THEN** the status line shows the embedding model and vector size from the pipeline

### Requirement: Graph relationship management

The admin UI SHALL manage the graph at `/graph` through the Map, Concepts, Candidates and Vocabulary tabs. Concepts lists concepts filtered by `state` (default `confirmed,candidate`) and name search. Candidates lists `candidate` edges, grouped by source document, with promote, reject and edit type. The concept panel offers promote, demote, edit, merge and tombstone. Vocabulary lets admins add a type, edit its description or deprecate it.

#### Scenario: Concept browser default filter

- **WHEN** an operator opens `/graph?tab=concepts` with no other parameters
- **THEN** the page calls `GET /graph/concepts?state=confirmed,candidate&limit=50&offset=0`

#### Scenario: Candidate review queue lists by confidence

- **WHEN** an operator opens the Candidates tab and chooses the confidence sort
- **THEN** the page calls `GET /graph/edges?state=candidate&sort=confidence&limit=50&offset=0`
- **AND** rows render ordered by `confidence DESC`

#### Scenario: Promote a candidate edge from the review queue

- **WHEN** an operator clicks "Promote" on a row in the Candidates tab
- **THEN** the UI posts `/graph/edges/{id}/promote` with the reason field
- **AND** on success the row leaves the list and a success toast appears

#### Scenario: Edit a vocabulary entry's description

- **WHEN** an admin edits the description of `depends_on` in the Vocabulary tab
- **THEN** the UI patches `/graph/vocab/depends_on`
- **AND** subsequent reads show the new description

#### Scenario: Storybook covers the new components

- **WHEN** `pnpm --filter @opencg/admin-ui build-storybook` runs
- **THEN** at least one story exists for each of `ConceptRow`, `CandidateEdgeRow`, `RelationshipTypeBadge`, `VocabRow`, `GraphTabs`, `MapConceptList`, `ListPager`, `ConceptPicker`, `EditTypeDialog`, `CandidateGroup`, `CandidateFilters`, `BulkActionBar`, `ConfidenceBar`, `EvidenceQuote` and `ConceptPanel`

### Requirement: Interactive graph exploration view

The Map tab SHALL be the default `/graph` view and render concepts as nodes and relationships as edges from `GET /graph/traverse`, seeded from a focused concept. It MAY read the community fields and routes of the knowledge graph through the same proxy. Selecting a node MUST refocus the map and open its detail. The canvas MUST settle by force simulation and support drag, pan, zoom and hover spotlight. Focused and core nodes MUST stay labelled. Candidates MUST be toggleable and styled distinctly in both themes.

#### Scenario: Map is the default graph view

- **WHEN** an operator opens `/graph` with no `tab` query parameter
- **THEN** the Map view renders, and the Concepts, Candidates and Vocabulary tabs remain reachable

#### Scenario: Map tab renders the focused neighbourhood

- **WHEN** an operator opens `/graph?tab=map` with a `focus` concept ID
- **THEN** the client calls `GET /graph/traverse` for that concept and renders the returned nodes and edges as a force-directed layout

#### Scenario: Clicking a node re-centers the graph and opens its detail

- **WHEN** an operator clicks a node in the Map view
- **THEN** that concept becomes the focus in the URL, the traversal is refetched around it, and its detail panel is shown

#### Scenario: Obsidian-style interaction

- **WHEN** an operator interacts with the Map canvas
- **THEN** the layout settles by force simulation, nodes can be dragged, the canvas can be panned and zoomed, the view fits the neighbourhood after a refocus, and hovering a node spotlights its cluster

#### Scenario: Core nodes are always labelled

- **WHEN** the Map view renders any neighbourhood
- **THEN** the focused node and nodes at or above the core degree threshold show their names

#### Scenario: A selected node's neighbours are labelled

- **WHEN** an operator selects or hovers a node
- **THEN** that node and its direct neighbours show their names, updating as selection, hover or zoom change

#### Scenario: Candidate inclusion is toggleable and visually distinct

- **WHEN** an operator turns the "Show candidate relationships" switch on or off
- **THEN** the traversal is refetched with `include_candidates` set accordingly, and candidate concepts and edges are styled distinctly from confirmed ones in both themes

#### Scenario: Empty or unreachable graph degrades gracefully

- **WHEN** there is no concept to focus on, or the traverse request fails or returns no nodes
- **THEN** the Map view shows a clear empty or error state instead of a blank canvas or an unhandled error

#### Scenario: Nodes show their community

- **WHEN** the traversal returns nodes with a `community_id`
- **THEN** each such node is filled with that community's colour, and nodes with a null `community_id` keep the neutral fill

### Requirement: Map detail panel content and navigation

The Map SHALL show the selected concept's detail in `ConceptPanel`, including source documents, neighbour degree and a Community section read from the `community_id` and `community` fields on `ConceptDetail`. Neighbours MUST be split by a Confirmed/Candidate switch with counts, each a sentence naming the peer with confidence and evidence; selecting a peer MUST swap the panel and refocus the map behind it. Concept actions MUST be in the panel footer, with no per-neighbour edit controls.

#### Scenario: Neighbours show names, not UUIDs

- **WHEN** the detail panel renders a concept with neighbours
- **THEN** each neighbour reads as a sentence with the peer's name, shows its confidence and evidence labelled by source title, and shows no raw concept UUID

#### Scenario: Selecting a neighbour navigates the graph

- **WHEN** an operator selects a neighbour in the detail panel
- **THEN** the peer becomes the focus, the traversal is refetched around it, and the panel updates to that peer

#### Scenario: Confirmed and candidate neighbours are segmented

- **WHEN** a concept has both confirmed and candidate neighbours
- **THEN** the panel shows a Confirmed/Candidate switch with each group's count and lists the selected group

#### Scenario: Concept actions are available without per-neighbour controls

- **WHEN** an operator looks at the panel's footer
- **THEN** promote, demote, edit, merge and tombstone are available for the concept, and no neighbour row has promote, demote, edit or delete controls

#### Scenario: The panel shows the concept's community

- **WHEN** the selected concept's `ConceptDetail` carries a non-null `community`
- **THEN** the panel's Community section shows its label and visible size, read from that payload

### Requirement: Graph page tab order

The `/graph` tab list SHALL show its tabs in the order Map, Concepts, Candidates, Vocabulary, and Map MUST remain the view for `/graph` with no `tab` parameter.

#### Scenario: Map is the first graph tab

- **WHEN** an operator opens the `/graph` page
- **THEN** the tab list shows Map, Concepts, Candidates and Vocabulary in that order
- **AND** opening `/graph` with no `tab` parameter renders the Map view
