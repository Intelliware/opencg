## ADDED Requirements

### Requirement: Data tables on the data pages

The entity, query and ingestion run lists SHALL each render as a table with column headers, where each row's title is a link to its detail page. At 360 px wide, each list MUST fit without horizontal scrolling, with less important columns folded into a second line of the first cell. Each table MUST be one tab stop, with the arrow keys, `Home` and `End` moving between rows and `Enter` opening the row.

#### Scenario: Lists fit a phone

- **WHEN** `/entities`, `/queries` and `/ingestion` are loaded at 360 × 740 with at least one row each
- **THEN** neither the page nor any list container scrolls horizontally
- **AND** each row still shows its title and, on a second line, the values of the folded columns

#### Scenario: Column headers and dates

- **WHEN** a user opens `/queries`
- **THEN** the table has column headers, and each row shows the query's date and time, user, tool, query text, tokens and cost, latency and outcome

#### Scenario: Keyboard movement between rows

- **WHEN** a keyboard user tabs into the entity table, presses `↓` twice and then `Enter`
- **THEN** focus moves to the third row's link and the browser opens that entity's page
- **AND** one more `Tab` from any row leaves the table

### Requirement: URL-driven filter bars

The `/entities` and `/queries` pages SHALL filter through a form whose fields are URL parameters, with a visible label on each field. The search field MUST take focus on `/`, applying a filter MUST return to the first page, and active filters MUST be shown with a way to clear them. Entities filter by `q` (title), `source`, `classification` and `freshness_state`; queries by `q` (query text), `principal`, `outcome` and `correlation_id`.

#### Scenario: A filtered view is a shareable URL

- **WHEN** a user filters `/queries` by outcome Error on the second page of results
- **THEN** the browser opens `/queries?outcome=error`, with no cursor, showing the newest failed queries
- **AND** opening that URL in a new tab shows the same results in its first render

#### Scenario: Search is one key away

- **WHEN** a user on `/entities` with focus outside any field presses `/`
- **THEN** the title search field is focused

#### Scenario: Too-short search

- **WHEN** a user searches `/queries` for `ab`
- **THEN** the field says to type at least 3 characters and no request with `q=ab` reaches the pipeline

### Requirement: Empty and could-not-load states on the data pages

The entity, query and ingestion pages and the entity and query detail pages SHALL tell an empty result from a failed read. A failed read MUST show an inline error naming the service, with Retry and a link to `/help`, while keeping the page header and filters. An empty list MUST say whether nothing exists yet or no row matches the filters. A detail page MUST show "not found" only for a 404.

#### Scenario: Pipeline down is not an empty catalogue

- **WHEN** the pipeline refuses connections and a user opens `/entities`
- **THEN** the page says the pipeline isn't answering, with Retry and "Check service status", and does not say that no entities match

#### Scenario: Policy outage is named

- **WHEN** a list read answers `503` with `code = "policy_unavailable"`
- **THEN** the page says the access policy service isn't answering

#### Scenario: No matches versus nothing yet

- **WHEN** a filtered `/entities` view returns no rows, and separately an unfiltered view of an empty catalogue does
- **THEN** the first shows "No entities match these filters" with "Clear filters", and the second shows how to ingest a repository

#### Scenario: Detail outage is not "not found"

- **WHEN** the pipeline answers `500` to `GET /audit/{id}`
- **THEN** `/queries/<id>` shows the could-not-load state, not the not-found page

### Requirement: Query log paging and search

The `/queries` page SHALL page through the whole query log with "Older" and "Newest" controls built on the pipeline's cursor, and SHALL search and filter it through the filter bar. A paging control with nowhere to go MUST be disabled and MUST NOT be a link.

#### Scenario: Paging past the newest page

- **WHEN** the query log holds 120 rows and a user on `/queries` activates "Older"
- **THEN** the page shows the next 50 rows, none of them repeated from the first page, even if new queries arrived in between

#### Scenario: Find a query by correlation ID

- **WHEN** a user filters `/queries` by a correlation ID from the current test run
- **THEN** only that request's rows are listed

#### Scenario: Disabled controls are not links

- **WHEN** a user is on the first page of `/entities` or `/queries`
- **THEN** "Previous" or "Newest" is a disabled control with no `href`, and "Next" or "Older" is a link only when there is another page

### Requirement: Audit record shows its context as catalogue entities

The `/queries/[id]` page SHALL list the final context in order, each entity with its title, description when it has one, source and classification, linked to `/entities/<id>`, and every candidate with its decision and reason in plain words. It MUST get titles from `POST /entities/lookup`, MUST show an entity the viewer may not see exactly as a missing one, and MUST NOT show fragment text. Labels MUST be plain words, and the correlation ID MUST be copyable.

#### Scenario: Context entities are links with titles

- **WHEN** a user opens the audit record of a retrieval from the current run
- **THEN** each context entity shows its title, source and classification and links to its entity page, and no context row shows a bare UUID as its only text

#### Scenario: Context entities show their descriptions

- **WHEN** a context entity has a description, and another has none
- **THEN** the first row shows the description under its title, and the second shows only its title, with no placeholder text

#### Scenario: Hidden and missing entities look the same

- **WHEN** `bob`, who may not read `confidential:legal`, opens a record whose context includes one `confidential:legal` entity and one deleted entity
- **THEN** both rows read "Unavailable" with their IDs, in the same style and with no link, and the page says nothing about permissions

#### Scenario: Candidates and their decisions

- **WHEN** a record has 10 candidates, of which the policy denied 2 and the token budget dropped 3
- **THEN** the page lists all 10, marked Included, "Denied by policy" with the reason, or "Dropped: token budget"

#### Scenario: Changed since the query

- **WHEN** a context entity was re-ingested or tombstoned after the record was written
- **THEN** its row says "Changed since this query" or "Tombstoned"

#### Scenario: The body has a keyboard path

- **WHEN** a keyboard user tabs through the record's body
- **THEN** focus reaches the correlation ID's copy control and every available context entity's link

### Requirement: Plain-language labels on the data pages

The data pages SHALL use plain words for states and fields: "Tombstoned" instead of "RIP", sentence-case column headers, and "When", "User", "Correlation ID", "Latency", "Context fingerprint" and "Error" instead of field names. A status or outcome MUST be shown as a word with an icon, not by colour alone.

#### Scenario: Tombstoned label

- **WHEN** a tombstoned entity appears in the `/entities` list
- **THEN** its row shows "Tombstoned", and no page shows "RIP"

#### Scenario: Field names are not labels

- **WHEN** a user opens `/queries/<id>`
- **THEN** no label reads `created_at`, `correlation_id`, `latency_ms`, `final_context_hash` or `error_code`

### Requirement: Data page actions in the command palette

The command palette SHALL offer, everywhere, "Search entities for “…”" and "Search queries for “…”" with the typed text. It SHALL offer route-scoped actions only on their page and only when they apply: "Tombstone this entity" and "Copy entity ID" on an entity page, "Copy correlation ID" on an audit record, and "Refresh runs" on `/ingestion`. Opening or filtering the palette MUST still make no network request.

#### Scenario: Search entities from anywhere

- **WHEN** a user on `/graph` types `fee schedule` in the palette and runs "Search entities for “fee schedule”"
- **THEN** the browser opens `/entities?q=fee%20schedule` with the matching entities in its first render

#### Scenario: Tombstone from the palette

- **WHEN** a user on the page of an entity that isn't tombstoned runs "Tombstone this entity"
- **THEN** the tombstone confirmation dialog opens, and nothing is tombstoned until the user confirms

#### Scenario: Actions that don't apply are not offered

- **WHEN** a user opens the palette on a tombstoned entity's page, and separately on `/queries`
- **THEN** neither lists "Tombstone this entity"

### Requirement: No accessibility exceptions on the data pages

The accessibility exceptions file SHALL list no entry for `/entities`, `/entities/[id]`, `/queries`, `/queries/[id]` or `/ingestion`, nor for a story of a component this change adds or rebuilds, and MUST NOT accept `redesign-admin-data-pages` as an entry's roadmap item. The axe check MUST cover a filtered entity list, a second query page and the open run-now dialog in both themes.

#### Scenario: The exceptions file cannot name these pages

- **WHEN** the exceptions unit test runs
- **THEN** it fails on any entry for these routes or components, and the type check fails on an entry naming `redesign-admin-data-pages`

#### Scenario: The run-now dialog passes axe

- **WHEN** the accessibility spec opens the run-now dialog on `/ingestion` in each theme
- **THEN** axe reports no `serious` or `critical` violation

### Requirement: Storybook coverage for the data-page components

Every component this change adds or rebuilds SHALL have a `*.stories.tsx` neighbour with a story for each state it supports, such as default, empty, loading, error, narrow, active filters, first and last page, unavailable entities and each run status, and each story MUST pass the Storybook accessibility check in both themes.

#### Scenario: Data-page stories build

- **WHEN** `pnpm --filter @opencg/admin-ui build-storybook` and `make storybook-a11y` run
- **THEN** stories exist for the data table, filter bar, pagination, run-now dialog, run status, audit context list, live region, entity summary, document details, entity concepts and the error state's section variant
- **AND** both commands exit 0

### Requirement: Entity descriptions and document details

Each entity list row SHALL show the entity's description as a second line clamped to two lines, its front-matter document type as a badge, and for a chunk its parent's title and heading path. The entity page SHALL show the description under the title and a "Document details" block with the type, owner, version, effective and review dates present in front matter. A null description or absent field MUST render nothing, not a placeholder.

#### Scenario: List rows describe their entities

- **WHEN** `/entities` lists a document with a description and `doc_type: policy`, and one of its chunks under the heading "Wire transfers"
- **THEN** the document's row shows the description on a second line, clamped to two lines, and a "policy" badge
- **AND** the chunk's row shows "<document title> › Wire transfers"

#### Scenario: Document details show only what is present

- **WHEN** an entity's front matter has `owner` and `effective` but no `version` or `review`
- **THEN** its page's "Document details" lists Owner and Effective only
- **AND** an entity with no front matter shows no "Document details" block

#### Scenario: Older rows without a description

- **WHEN** an entity written before descriptions existed appears in the list and on its page
- **THEN** neither shows a description line or any "no description" text, and the page renders without error

### Requirement: Concepts in this document

The entity page SHALL list, under "Concepts in this document", up to 50 graph concepts found in the entity or its chunks, read through `GET /graph/concepts?source_entity_id=`. Activating a concept MUST open the shared concept panel, with `?concept=<id>` in the URL and the page's scroll position kept. With none it MUST say so, and a failed read MUST show the section's could-not-load state. A concept the viewer may not see MUST be absent, with nothing indicating that it was withheld.

#### Scenario: A document lists its concepts

- **WHEN** a user opens the page of a document whose chunks yielded the concepts "Wire transfer" and "Cut-off time"
- **THEN** "Concepts in this document" lists both

#### Scenario: A concept opens in the side panel

- **WHEN** a user scrolled down an entity page activates "Wire transfer" under "Concepts in this document"
- **THEN** the concept panel opens on the right with that concept's details, the URL gains `?concept=<id>`, and the page doesn't navigate or scroll
- **AND** `Esc` closes the panel, removes the parameter and returns focus to the "Wire transfer" button

#### Scenario: No concepts yet

- **WHEN** a user opens the page of an entity that yielded no concepts
- **THEN** the section says no concepts were found in this document yet

#### Scenario: Concept read fails

- **WHEN** the concepts read answers `503`
- **THEN** the section shows its could-not-load state with Retry, and the rest of the page renders

### Requirement: Related documents section waits for declared links

The entity page SHALL render a "Related documents" section only when the entity has declared links to show. Until declared links are available, the section MUST NOT render at all: no heading, no empty state and no "coming soon" text.

#### Scenario: No links, no section

- **WHEN** a user opens any entity page before declared links are available
- **THEN** the page has no "Related documents" heading or text

## MODIFIED Requirements

### Requirement: Content management

The admin UI SHALL expose an entity browser at `/entities` and an entity detail page at `/entities/[id]`. The browser MUST filter by title search (`q`), `source`, `classification` and `freshness_state`, and paginate with `limit` and `offset`. The detail page MUST show the entity's fields, metadata, lineage, body (first 50 KB, with "Show full body") and recent audit appearances. Tombstone MUST be confirmed in an in-page dialog, and a tombstoned entity MUST show "Tombstoned" with its timestamp.

#### Scenario: Browse entities by source

- **WHEN** an operator filters the entity browser by `source=git, classification=internal`
- **THEN** the page calls `GET /entities?source=git&classification=internal&limit=50&offset=0`
- **AND** the list renders the returned rows with title, `source_uri`, classification, freshness and when each was updated

#### Scenario: Search entities by title

- **WHEN** an operator searches the entity browser for `fee schedule`
- **THEN** the page calls `GET /entities?q=fee%20schedule&limit=50&offset=0` and lists only entities whose title contains that text, ignoring case

#### Scenario: Inspect entity detail

- **WHEN** an operator opens `/entities/{id}`
- **THEN** the page shows the entity's title, `source`, `source_uri`, `classification`, `freshness_state`, `last_verified_at`, `content_hash`, metadata and the lineage block
- **AND** the body section is collapsed to the first 50 KB with a "Show full body" toggle that fetches the rest

#### Scenario: Tombstone an entity

- **WHEN** an operator activates Tombstone for `entity_id = E1` and confirms the in-page dialog
- **THEN** the page issues `DELETE /entities/E1` to the pipeline, and no browser `confirm()` dialog appears
- **AND** on success the page shows "Tombstoned" with the time
- **AND** subsequent calls to `GET /entities/E1` return the entity with a non-null `tombstoned_at`

#### Scenario: Cancelling the dialog changes nothing

- **WHEN** an operator activates Tombstone and then cancels the dialog or presses `Esc`
- **THEN** no request is sent and focus returns to the Tombstone button

### Requirement: Content ingestion control

The admin UI SHALL expose `/ingestion`, listing connectors (name, supported, last run status and error) and the durable run history (see `Run history on the ingestion page`), each run with start, finish, status, files, chunks and error. A "Run now" button in the page header MUST open a dialog with a git `repo_url` form that POSTs `/ingestion/git/run`. While a run is queued or running and the tab is visible, the page MUST update run status without a reload and announce when a run finishes.

#### Scenario: Trigger a git ingest from the UI

- **WHEN** an operator opens the Run now dialog and submits `repo_url = https://github.com/<owner>/<repo>`
- **THEN** the UI calls `POST /ingestion/git/run`, closes the dialog and shows a row for the new run with status Queued or Running
- **AND** without a reload, the row changes to Succeeded (with file and chunk counts) or Failed (with the error) as the run completes

#### Scenario: The finish is announced

- **WHEN** a run the page is watching reaches Succeeded or Failed
- **THEN** a polite status message names the repository and the result, once

#### Scenario: Polling stops when nothing is running

- **WHEN** no run is queued or running, or the tab is hidden
- **THEN** the page sends no run-status requests until a run starts or the tab is visible again

#### Scenario: Live updates fail visibly

- **WHEN** the run-status read fails while a run is active
- **THEN** the page says live updates are paused because the ingestion service isn't answering, offers Retry, and retries with back-off

#### Scenario: Palette and link open the dialog

- **WHEN** a user runs "Start a git ingestion run" from the palette, on `/ingestion` or another page, or opens `/ingestion#run-now`
- **THEN** the Run now dialog is open with the repository URL field focused

#### Scenario: Connector listing surfaces deferred connectors

- **WHEN** the page renders the connector list
- **THEN** the git, custom-api and web connectors appear with `supported = true`
- **AND** the deferred connector (`confluence`) appears with `supported = false` and its reason, naming the follow-up change, shown on the card

### Requirement: Editable description and understanding on the entity page

When `add-entity-descriptions` has landed, an admin SHALL be able to edit an entity's description in place on the redesigned entity page. When `add-document-understanding` has landed, a document's page SHALL show its understanding with the rating control and its quality badge in the header, and the entity list SHALL show quality badges and offer a Quality sort. Before those changes land, nothing for them MUST be rendered.

#### Scenario: Admin edits in place

- **WHEN** an admin selects Edit beside a document's description on its redesigned page and saves new text
- **THEN** the header shows the new description without a full reload

#### Scenario: Reader rates the understanding

- **WHEN** a reader opens a document's page and rates its understanding 4
- **THEN** the header's quality badge updates
