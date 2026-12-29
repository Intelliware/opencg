# Admin UI

## Purpose

Provide operators with review and management surfaces for vectors, catalogue entities, ingestion, and retrieval activity.

## Requirements

### Requirement: Vector neighbourhood exploration

The admin UI SHALL expose a vector search surface at `/vectors`. Operators MUST be able to enter free-text and receive the top-K nearest catalog entities ordered by score, with `entity_id`, `source`, `source_uri`, `title`, `classification`, a text snippet, and the model + provider used. From any result the operator MUST be able to drill into "show neighbours of this entity" which re-runs the search keyed on the entity's stored vector.

The page MUST display the currently configured embedding model + dimension in a small status header so operators recognise which index they are searching.

#### Scenario: Free-text vector search

- **WHEN** an operator submits a query string with `top_k = 20`
- **THEN** the page calls `POST /search/vector` on the pipeline and renders an ordered list of up to 20 hits with the required fields
- **AND** each hit shows the score formatted to four decimal places

#### Scenario: Show neighbours of an entity

- **WHEN** an operator clicks "show neighbours" on a hit for `entity_id = E1`
- **THEN** the page calls `POST /search/vector` with the stored vector keyed on `E1` (or, in v0+1, re-embeds the entity's text)
- **AND** the first hit is `E1` itself with the highest score

#### Scenario: Status header reflects active model

- **WHEN** the page loads
- **THEN** the status header shows `embedding_model` and `vector_size` sourced from `GET /readyz` or a dedicated `/config` endpoint on the pipeline

### Requirement: Content management

The admin UI SHALL expose an entity browser at `/entities` and an entity detail page at `/entities/[id]`. The browser MUST support filtering by `source`, `classification`, and `freshness_state`, and MUST paginate with `limit` and `offset`. The detail page MUST show entity title, `source`, `source_uri`, `classification`, `freshness_state`, `last_verified_at`, `content_hash`, metadata JSON, lineage (parent entity if present + listing of chunks if this is a parent), the body text (first 50 KB with a "show full" toggle), and the audit appearances of this entity in the last N retrievals.

The detail page MUST expose a "Tombstone" action that posts `DELETE /entities/{id}` to the pipeline. Tombstoned entities MUST render with a visible banner indicating their state and the tombstone timestamp.

#### Scenario: Browse entities by source

- **WHEN** an operator filters the entity browser by `source=git, classification=internal`
- **THEN** the response calls `GET /entities?source=git&classification=internal&limit=50&offset=0`
- **AND** the list renders the returned rows with `title`, `source_uri`, `classification`, `freshness_state`, and `updated_at`

#### Scenario: Inspect entity detail

- **WHEN** an operator opens `/entities/{id}`
- **THEN** the page shows the required fields and the lineage block
- **AND** the body section is collapsed to the first 50 KB with a "Show full body" toggle that fetches the rest

#### Scenario: Tombstone an entity

- **WHEN** an operator confirms the tombstone dialog for `entity_id = E1`
- **THEN** the page issues `DELETE /entities/E1` to the pipeline
- **AND** on success the page shows a "Tombstoned at …" banner
- **AND** subsequent calls to `GET /entities/E1` return the entity with a non-null `tombstoned_at`

### Requirement: Content ingestion control

The admin UI SHALL expose `/ingestion`. The page MUST list configured connectors with `name`, `supported`, `last_run_at`, `last_run_status`, `last_run_error` if any, and the durable run history (see `Run history on the ingestion page`) with `started_at`, `finished_at`, `status`, `parents`, `chunks`, and `error`. The page MUST include a "Run now" form for the git connector accepting a `repo_url` field, which POSTs `/ingestion/git/run` to the pipeline.

#### Scenario: Trigger a git ingest from the UI

- **WHEN** an operator submits `repo_url = https://github.com/<owner>/<repo>` in the Run-now form
- **THEN** the UI calls `POST /ingestion/git/run` and renders a row in the run history for the new run with `status = queued` or `status = running`
- **AND** the row updates to `succeeded` (with `parents` and `chunks` counts) or `failed` (with `error`) as the run completes

#### Scenario: Connector listing surfaces deferred connectors

- **WHEN** the page renders the connector list
- **THEN** the git, custom-api and web connectors appear with `supported = true`
- **AND** the deferred connector (`confluence`) appears with `supported = false` and its reason, naming the follow-up change, shown on the card

### Requirement: Graph relationship management

The admin UI SHALL expose a graph management surface at `/graph` containing three sub-views:

1. **Concept browser** — filter by `state` (default: `confirmed,candidate`), free-text name search, paginated list with `state` badge, `aliases`, last `updated_at`. Clicking a row opens the concept detail.
2. **Concept detail** — header with the concept name and editable description + aliases; "Tombstone" and "Merge into…" actions; two neighbour tables (confirmed + candidate) each listing the edge `type`, peer concept name, `confidence`, and the evidence chunk(s). Per-edge actions: promote, demote, edit type, delete.
3. **Candidate review queue** — paginated list of `candidate` edges ordered by `confidence DESC`. Per-row actions: promote, demote, edit type, delete. Each row links the edge to its evidence chunk via the existing `/entities/[id]` page.

A small "Vocabulary" panel within `/graph` lists relationship types from the API; admins can add a new type, edit its `description`, or mark it deprecated. The UI MUST NOT include a visual graph rendering in this change (tabular only — visual rendering is a follow-up).

Storybook coverage is mandatory for every new component (`ConceptRow`, `ConceptDetail`, `CandidateEdgeRow`, `RelationshipTypeBadge`, `VocabRow`).

#### Scenario: Concept browser default filter

- **WHEN** an operator navigates to `/graph` with no query parameters
- **THEN** the page renders the concept browser with `state = confirmed,candidate`, no search filter, `limit = 50`
- **AND** the page calls `GET /graph/concepts?state=confirmed,candidate&limit=50&offset=0`

#### Scenario: Candidate review queue lists by confidence

- **WHEN** an operator opens the candidate review queue tab
- **THEN** the page calls `GET /graph/edges?state=candidate&limit=50`
- **AND** rows render ordered by `confidence DESC`

#### Scenario: Promote a candidate edge from the review queue

- **WHEN** an operator clicks "Promote" on a row in the candidate review queue
- **THEN** the UI posts `/graph/edges/{id}/promote` with the reason field
- **AND** on success the row is removed from the queue
- **AND** a "promoted" toast appears

#### Scenario: Edit a vocabulary entry's description

- **WHEN** an admin edits the description of `depends_on` in the vocabulary panel
- **THEN** the UI patches `/graph/vocab/depends_on`
- **AND** subsequent reads show the new description

#### Scenario: Storybook covers the new components

- **WHEN** `pnpm --filter @opencg/admin-ui build-storybook` is run after this change ships
- **THEN** at least one story exists for each of `ConceptRow`, `ConceptDetail`, `CandidateEdgeRow`, `RelationshipTypeBadge`, `VocabRow`
- **AND** Storybook builds without warnings

### Requirement: Storybook coverage for every new component

Every new shared component introduced by this capability (`EntityRow`, `EntityDetail`, `VectorHit`, `ConnectorCard`, `IngestionRunRow`) MUST have a neighbour `*.stories.tsx` file with at least three stories covering the canonical, empty, and error states.

#### Scenario: Stories exist alongside components

- **WHEN** the components above are added under `services/admin-ui/src/components/`
- **THEN** each component has a `<Name>.stories.tsx` neighbour file in the same directory
- **AND** Storybook builds without error under `pnpm --filter @opencg/admin-ui build-storybook`

### Requirement: Design system and styling conventions

The admin UI SHALL use Tailwind CSS (v3.4, `darkMode: "class"`) as its styling system, with shadcn/ui-style primitives on Radix vendored under `src/components/ui/` and Tremor (`@tremor/react`) for all chart and KPI visuals. Authored app code MUST NOT use inline `style={{...}}` objects for visual styling (dynamic values such as computed bar widths are exempt) and MUST NOT import `recharts` directly. Every colour in authored code, Tremor charts and the graph canvas MUST come from the semantic design tokens in `globals.css`; authored code MUST NOT use raw Tailwind palette colour classes or hex colour literals.

Vendored files under `src/components/ui/**` are exempt from the `*.stories.tsx` neighbour rule; every authored component directly in `src/components/` retains it.

#### Scenario: No inline styles remain in authored code

- **WHEN** `grep -rn "style={{" services/admin-ui/src/app services/admin-ui/src/components --include "*.tsx"` is run after this change ships, excluding `src/components/ui/`
- **THEN** the only matches (if any) are dynamic computed values (e.g., percentage widths), not static visual styling

#### Scenario: Charts use Tremor only

- **WHEN** `grep -rn "from \"recharts\"" services/admin-ui/src` is run
- **THEN** there are no matches in authored app code

#### Scenario: No raw palette colours in authored code

- **WHEN** `pnpm --filter @opencg/admin-ui lint` runs on authored `.ts` or `.tsx` code containing `text-emerald-600` or `#10b981`, whether in a `className`, a helper's return string, a status object or a canvas constant
- **THEN** lint fails naming the file and the class or literal
- **AND** strings such as `#run-now`, and `#418` inside a longer string or a comment, are not flagged
- **AND** files under `src/components/ui/`, `*.stories.tsx` and tests are not checked by this rule

#### Scenario: Charts and the graph canvas follow the theme

- **WHEN** a user switches from the light to the dark theme on `/` and on `/graph`
- **THEN** the overview's existing chart and the map's nodes, edges and labels redraw with the dark theme's token colours without a reload

### Requirement: Dark and light themes with a persistent toggle

The admin UI SHALL support light and dark themes via `next-themes` (class strategy), defaulting to the operator's system preference and persisting an explicit choice across sessions. The user MUST be able to choose Light, Dark or System from the user menu and from the command palette on every page. Every authored component and every vendored primitive in use MUST render legibly in both themes.

#### Scenario: Default follows system preference

- **WHEN** an operator with OS-level dark mode visits any admin UI page with no stored preference
- **THEN** the page renders with the dark theme (`dark` class on the document element) without a flash of the wrong theme

#### Scenario: Explicit choice persists

- **WHEN** an operator chooses Light in the user menu's theme choice while in the dark theme and then reloads the page
- **THEN** the page renders with the light theme

#### Scenario: Returning to the system preference

- **WHEN** an operator who chose Light runs "Use system theme" from the command palette while the OS is in dark mode
- **THEN** the page switches to the dark theme and follows later OS changes

### Requirement: App shell with sidebar navigation

The admin UI SHALL present a persistent left sidebar with the openCG logo and name, a control that opens the command palette, navigation links in the order **Overview, Graph, Vectors, Entities, Queries, Ingestion, Connect**, each with a lucide icon, an active-route highlight and a shortcut hint, and the user menu. The sidebar SHALL collapse to an icon rail on request and become a drawer on narrow viewports.

#### Scenario: Navigation links appear in the defined order

- **WHEN** the sidebar renders
- **THEN** its navigation links appear top-to-bottom as Overview, Graph, Vectors, Entities, Queries, Ingestion, Connect

#### Scenario: Active route is highlighted

- **WHEN** an operator is on `/entities`
- **THEN** the sidebar renders the Entities item in its active state and all other items in their inactive state

#### Scenario: Sidebar collapses on narrow viewports

- **WHEN** the viewport is narrower than the configured breakpoint
- **THEN** the sidebar is hidden behind a menu button that opens it as a drawer

#### Scenario: Collapsed rail keeps names and survives reload

- **WHEN** an operator at 1440 px wide presses `[` and then reloads the page
- **THEN** the sidebar is still an icon rail, each link keeps its page name as its accessible name and tooltip, the content starts beside the 52 px rail with no gap, and the page logs no hydration warning

#### Scenario: Collapse does not apply to the phone drawer

- **WHEN** an operator who collapsed the sidebar on a desktop opens the admin UI at 360 px wide and opens the menu
- **THEN** the drawer shows every link with its label, and the content uses the full width

#### Scenario: Product identity

- **WHEN** any route renders
- **THEN** the sidebar shows the openCG logo and the name "openCG"

#### Scenario: Connect is reached from the sidebar

- **WHEN** a user clicks "Connect" in the sidebar
- **THEN** the browser shows `/connect`

### Requirement: Overview dashboard at /

The admin UI home page SHALL be an overview dashboard composed from pipeline read endpoints: a row of `StatCard`s (recent query count, entity total, candidate-edge count, supported-connector count), a `BreakdownCard` with a Tremor chart of recent query activity from `/audit/recent`, and a `RankedList` of the top five sources by visible entity count from `GET /entities/sources`. A card whose value can't be derived is omitted.

#### Scenario: Dashboard renders from existing endpoints

- **WHEN** an operator opens `/` with the stack running
- **THEN** the page issues reads only to pipeline read endpoints (audit, entities, entity sources, graph edges, ingestion connectors)
- **AND** stat cards, the activity chart, and the ranked list render with live values

#### Scenario: Dashboard degrades gracefully

- **WHEN** one of the underlying reads fails
- **THEN** the affected card renders an error/empty state
- **AND** the remaining cards render normally

#### Scenario: Top sources count the whole visible catalogue

- **WHEN** an operator opens `/` and their visible catalogue holds 5,600 entities, all from source `git`
- **THEN** the top-sources card shows `git` with 5,600
- **AND** the "Entities" stat card shows 5,600

### Requirement: Authored dashboard components with stories

The admin UI SHALL provide four new authored components, each with a `*.stories.tsx` neighbour covering both themes: `StatCard` (label, value, optional delta and sparkline), `RankedList` (top-N rows with proportional value bars), `FilterChipBar` (toggleable chips that drive URL query parameters), and `BreakdownCard` (titled card wrapping a Tremor chart with legend).

#### Scenario: Stories exist for the new components

- **WHEN** `pnpm --filter @opencg/admin-ui build-storybook` is run after this change ships
- **THEN** at least one story exists for each of `StatCard`, `RankedList`, `FilterChipBar`, `BreakdownCard`
- **AND** the Storybook build completes without errors

### Requirement: Storybook theme switching

The Storybook instance SHALL compile Tailwind styles and provide a global toolbar control that switches stories between light and dark themes by toggling the `dark` class, replacing the previous hard-coded background presets.

#### Scenario: A story is viewable in both themes

- **WHEN** a reviewer opens any component story and flips the theme toolbar control
- **THEN** the story re-renders with the selected theme's tokens applied

### Requirement: Existing pages and components restyled without behavioural change

All existing routes (`/`, `/queries`, `/queries/[id]`, `/entities`, `/entities/[id]`, `/ingestion`, `/vectors`, `/graph`) and all existing authored components SHALL be restyled with Tailwind + kit primitives. Data fetching, proxy routes, filters, pagination and write actions MUST keep their endpoints and behaviour. URL parameters keep their meaning; this change adds only `q` on `/vectors`. Tests MAY change only where the page frame changes markup: headings, the user menu, the theme menu, and class or label assertions.

#### Scenario: Graph review workflow unchanged

- **WHEN** an operator promotes a candidate edge from the restyled `/graph` review queue
- **THEN** the UI posts `/graph/edges/{id}/promote` with a reason, removes the row on success, and shows a confirmation toast, exactly as specified in `add-knowledge-graph`

#### Scenario: Entity filters unchanged

- **WHEN** an operator applies source and classification filters on the restyled `/entities` page
- **THEN** the same query parameters are sent to the same proxy route as before this change

#### Scenario: Only frame-related tests change

- **WHEN** the pull request for this change is reviewed
- **THEN** changed test assertions are limited to `navigation.spec.ts`, `auth.spec.ts`, `global-setup.ts`, `queries.spec.ts`, `Sidebar.test.tsx`, `UserBadge.test.tsx`, `UnauthenticatedBanner.test.tsx` (replaced by `ModeBanner`'s), `EntityDetail.test.tsx` and `AuditRecordView.test.tsx`, plus new test files

### Requirement: Interactive graph exploration view

The `/graph` page SHALL provide a force-directed graph exploration view ("Map" tab) that renders concepts as nodes and relationships as edges, seeded from a focused concept and expandable by navigation. The Map view SHALL be the **default** view of the `/graph` page when no `tab` query parameter is given. The view SHALL consume `GET /graph/traverse` via the graph proxy, and MAY read the community fields and routes of the knowledge graph through the same proxy. The existing Concepts, Candidate review, and Vocabulary tabs and their behaviour MUST remain unchanged and reachable.

#### Scenario: Map is the default graph view

- **WHEN** an operator opens `/graph` with no `tab` query parameter
- **THEN** the Map view is rendered (seeded from a default concept) rather than the Concepts list, while the Concepts, Candidate review, and Vocabulary tabs remain reachable via their tab links

#### Scenario: Map tab renders the focused neighbourhood

- **WHEN** an operator opens `/graph?tab=map` with a `focus` concept id (or a default seed when none is given)
- **THEN** the client calls `GET /graph/traverse` for that concept and renders the returned `nodes` as a force-directed layout with `edges` drawn between them, labelled relationship by type

#### Scenario: Clicking a node re-centers the graph and opens its detail

- **WHEN** an operator clicks a node in the Map view
- **THEN** that concept becomes the new focus (reflected in the URL query), the traversal is refetched and re-rendered around it, AND the concept's detail card is shown, so the operator can both walk the graph node by node and inspect the selected concept

#### Scenario: Obsidian-style interaction

- **WHEN** an operator interacts with the Map canvas
- **THEN** the layout settles via force simulation, nodes can be dragged, the canvas can be panned and zoomed, the view fits the current neighbourhood after a refocus, and hovering a node spotlights its local cluster

#### Scenario: Core nodes are always labelled

- **WHEN** the Map view renders any neighbourhood
- **THEN** the focused node and "core" nodes (degree at or above the core threshold) display their concept name label at all times

#### Scenario: A selected node's neighbours are labelled

- **WHEN** an operator selects or hovers a node
- **THEN** that node and its directly connected neighbour nodes display their name labels, and the labelling updates dynamically as the selection, hover, or zoom changes

#### Scenario: Candidate inclusion is toggleable and visually distinct

- **WHEN** an operator toggles "include candidates"
- **THEN** the traversal is refetched with `include_candidates` set accordingly, and candidate concepts/edges are rendered with a visually distinct style (e.g. amber / dashed) from confirmed ones in both light and dark themes

#### Scenario: Empty or unreachable graph degrades gracefully

- **WHEN** there is no concept to focus on, or the traverse request fails or returns no nodes
- **THEN** the Map view shows a clear empty/error state (e.g. a prompt to pick a concept) instead of a blank canvas or an unhandled error

#### Scenario: Nodes show their community

- **WHEN** the traversal returns nodes with a `community_id`
- **THEN** each such node is filled with that community's colour, and nodes with a null `community_id` keep the neutral fill

### Requirement: Map concept search

The Map view SHALL provide a concept search control in its toolbar so an operator can jump to any concept without clicking through the graph. The control MUST query the existing `GET /graph/concepts?search=` endpoint (debounced) via the graph proxy and MUST NOT require any new pipeline route or wire-type change. Selecting a result SHALL make that concept the focus — refetching the traversal, re-centering the graph, and loading its detail — exactly as clicking a node does.

#### Scenario: Searching lists matching concepts

- **WHEN** an operator types into the Map search box
- **THEN** the client issues a debounced `GET /graph/concepts?search=<query>` request and renders the matches as a results list showing each concept's name and state

#### Scenario: Selecting a search result focuses the graph

- **WHEN** an operator chooses a concept from the search results
- **THEN** that concept becomes the focus (reflected in the URL query), the traversal is refetched and re-centered around it, and its detail panel loads

#### Scenario: No matches degrades gracefully

- **WHEN** the search query returns no concepts
- **THEN** the control shows a clear empty-results state and the current graph and detail panel are left unchanged

### Requirement: Map detail panel content and navigation

The Map detail panel SHALL present the selected concept with a readable, information-rich layout sourced from the existing `GET /graph/concepts/{id}` (`ConceptDetail`) payload, and MUST NOT require a new pipeline route or wire-type change other than the `community_id` and `community` fields on `ConceptDetail` and the `GET /graph/concepts/{id}/community` route that the Community section and "Show community" use. The panel MUST show the concept name, state, and description, a metadata block (aliases, a link to the source entity when `source_entity_id` is present, and neighbour degree), a Community section, and a footer with `extractor_version` and creation date when present. Confirmed and candidate neighbours MUST be presented under a segmented Confirmed/Candidate switch with per-group counts.

Each neighbour MUST be rendered by its **peer concept name** (from `Neighbour.peer`), never a raw concept UUID, alongside its relationship type, confidence, and evidence link(s) to the supporting entities. Selecting a neighbour SHALL re-focus the graph on that peer concept, so the operator can walk the graph from the panel.

Concept-level review actions (promote, demote, merge, tombstone) SHALL be available from an actions menu in the panel header. The panel MUST NOT render per-neighbour promote/demote/edit/delete controls; that candidate-edge review workflow remains on the Candidate review tab and is unchanged.

#### Scenario: Neighbours show names, not UUIDs

- **WHEN** the detail panel renders a concept that has confirmed or candidate neighbours
- **THEN** each neighbour row displays the peer concept's name, its relationship type, its confidence, and evidence link(s), and no raw concept UUID is shown

#### Scenario: Selecting a neighbour navigates the graph

- **WHEN** an operator selects a neighbour in the detail panel
- **THEN** the peer concept becomes the new focus, the traversal is refetched and re-centered around it, and the detail panel updates to that peer

#### Scenario: Confirmed and candidate neighbours are segmented

- **WHEN** a concept has both confirmed and candidate neighbours
- **THEN** the panel shows a Confirmed/Candidate switch with each group's count, and the selected group's neighbours are listed

#### Scenario: Concept actions are available without per-neighbour controls

- **WHEN** an operator opens the detail panel's actions menu
- **THEN** promote, demote, merge, and tombstone actions for the selected concept are available, AND no neighbour row exposes promote/demote/edit/delete controls

#### Scenario: The panel shows the concept's community

- **WHEN** the selected concept's `ConceptDetail` carries a non-null `community`
- **THEN** the panel's Community section shows its label and visible size, read from that payload

### Requirement: Graph page tab order

The `/graph` page's tab bar SHALL list its tabs in the order **Map, Concepts, Candidate review, Vocabulary**, so the Map (the default view) is the first tab. Reordering the tab bar MUST NOT change which view is the default for `/graph` with no `tab` query parameter (Map remains the default).

#### Scenario: Map is the first graph tab

- **WHEN** an operator opens the `/graph` page
- **THEN** the tab bar lists Map first, followed by Concepts, Candidate review, and Vocabulary
- **AND** opening `/graph` with no `tab` query parameter still renders the Map view by default

### Requirement: End-to-end browser test suite

The admin UI SHALL have a Playwright end-to-end suite under `services/admin-ui/e2e/` that drives every route in a real browser against the running compose stack. The suite MUST seed its own data from the committed smoke fixture with a unique run identifier, and every assertion and mutation MUST target only entities, candidate relationships and vocabulary entries created by the current run. The suite MUST be runnable with `make e2e` and MUST NOT call an external chat provider.

#### Scenario: Every route renders against live services

- **WHEN** `make e2e` runs against a healthy stack
- **THEN** `/`, `/queries`, `/queries/[id]`, `/vectors`, `/entities`, `/entities/[id]`, `/ingestion`, `/graph` and `/help` each load without an error boundary, an uncaught console error or a failed same-origin request
- **AND** sidebar navigation reaches each of the six pages, and the user menu reaches `/help`

#### Scenario: Hydration errors are never tolerated

- **WHEN** any route logs a React hydration error (including minified error #418) during the suite
- **THEN** the test fails on that load
- **AND** the suite does not reload, retry or annotate its way past the error

#### Scenario: Vector search finds seeded content

- **WHEN** the test searches `/vectors` for the fixture's unique retrieval phrase
- **THEN** a result from the current run's `source_uri` prefix appears with a score and snippet

#### Scenario: Retrieval appears in the query log

- **WHEN** the test issues a retrieval through the pipeline and then opens `/queries`
- **THEN** a row with the test's correlation ID is listed
- **AND** its detail page shows token counts and fragments

#### Scenario: Entity browse, detail and tombstone

- **WHEN** the test filters `/entities` to the current run, opens a chunk and confirms the tombstone action
- **THEN** the detail page shows the entity as tombstoned
- **AND** a subsequent vector search no longer returns that chunk

#### Scenario: Ingestion run from the UI

- **WHEN** the test submits the "Run now" form on `/ingestion` with the run's local fixture repository
- **THEN** a new run appears in the run list and reaches a terminal success state within the suite timeout

#### Scenario: Graph review flows

- **WHEN** the test searches a fixture concept on `/graph`, opens its detail, promotes one current-run candidate relationship, rejects another and adds a vocabulary entry
- **THEN** each change is reflected in the UI after reload
- **AND** no candidate or vocabulary entry outside the current run is modified

#### Scenario: Theme toggle persists

- **WHEN** the test chooses a theme in the user menu and reloads
- **THEN** the selected theme is still applied

#### Scenario: Failures leave evidence

- **WHEN** an e2e test fails in CI
- **THEN** the Playwright HTML report, trace and screenshot are uploaded as build artifacts

### Requirement: Clean-checkout build

The admin UI's production image, `next build`, `tsc --noEmit`, the ESLint CLI (`pnpm lint`) and `build-storybook` SHALL all succeed from a clean checkout with no untracked files, and none of them MAY prompt for interactive input. None of them MAY modify a tracked file.

#### Scenario: Storybook builds from a clean clone

- **WHEN** a contributor clones the repo, runs `make bootstrap` and then `pnpm --filter @opencg/admin-ui build-storybook`
- **THEN** the build exits 0

#### Scenario: Lint is non-interactive

- **WHEN** `pnpm --filter @opencg/admin-ui lint` runs in a non-TTY environment
- **THEN** it uses the committed ESLint configuration and exits without prompting

#### Scenario: Build leaves the tree clean

- **WHEN** a contributor runs `pnpm --filter @opencg/admin-ui build` on a clean checkout
- **THEN** `git status --porcelain` reports no modified tracked files afterwards (in particular `tsconfig.json` and `next-env.d.ts` are already in the form Next writes)

### Requirement: OIDC sign-in

In `oidc` mode, the admin UI SHALL require a signed-in session for every page and every `/api/proxy/**` route. Sign-in MUST use the authorization code flow with PKCE, `state` and `nonce`, with the code exchanged server-side. Unauthenticated page requests MUST redirect to sign-in and return to the requested same-origin path; `/api/**` requests MUST get `401`. `/api/auth/*`, `/api/healthz` and `public/` MUST stay open.

#### Scenario: Unauthenticated visit goes to the IdP

- **WHEN** a browser without a session opens `/graph` in `oidc` mode
- **THEN** it is redirected to the configured IdP's authorization endpoint
- **AND** after signing in it lands on `/graph`

#### Scenario: Proxy calls need a session

- **WHEN** a request without a session calls `DELETE /api/proxy/entities/<id>`
- **THEN** the response is `401` and no request reaches the pipeline

#### Scenario: Open redirect is refused

- **WHEN** the sign-in flow is started with `next=//evil.example`
- **THEN** after sign-in the user lands on `/`

### Requirement: Server-side session

The admin UI session SHALL be stored server-side in Valkey and referenced by a random identifier in an HttpOnly, SameSite=Lax cookie that is Secure when the request (or `x-forwarded-proto`) is HTTPS. Access, refresh and ID tokens MUST NOT reach the browser. The session MUST refresh the access token before it expires. It MUST end when the IdP rejects the refresh token (`invalid_grant`), unless the stored session already holds a newer refresh token (another request or instance refreshed first), which MUST then be used. When the IdP is unreachable, the session MUST be kept while its access token is valid, and requests MUST fail with `503` after that without ending the session.

#### Scenario: Tokens stay on the server

- **WHEN** a signed-in user's browser storage and cookies are inspected
- **THEN** they contain only the session identifier, no token

#### Scenario: Failed refresh ends the session

- **WHEN** the refresh token has been revoked at the IdP and the access token expires
- **THEN** the next page request redirects to sign-in

#### Scenario: Concurrent refresh with rotating refresh tokens

- **WHEN** two admin UI instances refresh the same session at once and the IdP rotates refresh tokens
- **THEN** the user stays signed in

#### Scenario: Brief IdP outage

- **WHEN** the IdP is unreachable while a user's access token is still valid
- **THEN** the user's requests keep working and the session is not ended

### Requirement: Cross-origin writes refused

In both auth modes, the admin UI SHALL refuse a `POST`, `PUT`, `PATCH` or `DELETE` to `/api/**` (including sign-out) with `403` and `error = "cross_origin"` when the browser reports it as not same-origin (`Sec-Fetch-Site`), or, without that header, when its `Origin` is neither the request's host nor `OPENCG__ADMIN_UI__PUBLIC_URL`.

#### Scenario: Sibling-subdomain page cannot start ingestion

- **WHEN** a page on another subdomain of the same site posts to `/api/proxy/ingestion/git/run` with the user's cookie
- **THEN** the response is `403` with `error = "cross_origin"` and no run starts

### Requirement: Sign-out and signed-in user display

The sidebar SHALL hold a user menu. In `oidc` mode its trigger is labelled "Signed in as <principal>" and shows the principal and roles, and the menu offers Sign out. In `none` mode the trigger reads "Local mode, not signed in" and there is no Sign out. In both modes the menu offers the theme choice, keyboard shortcuts and help. Sign-out, from the menu or the palette, MUST delete the server-side session and redirect to the IdP's end-session endpoint.

#### Scenario: Sign-out ends the session

- **WHEN** a signed-in user opens the user menu, chooses Sign out and then opens `/ingestion`
- **THEN** they are sent to sign in again

#### Scenario: Signed-in user

- **WHEN** `alice` with roles `admin` and `reader` opens the user menu in `oidc` mode
- **THEN** the trigger's accessible name is "Signed in as alice", and the menu shows `alice`, both roles, the theme choice, Keyboard shortcuts, Help and status, and Sign out

#### Scenario: Local mode

- **WHEN** the auth mode is `none` and a user opens the user menu
- **THEN** it shows "Local mode, not signed in" and no Sign out

#### Scenario: Sign-out follows the identity provider's redirect

- **WHEN** a signed-in user runs Sign out from the command palette
- **THEN** the browser posts the sign-out form from the admin UI's own origin and follows the redirect to the IdP's end-session endpoint

### Requirement: Pipeline calls carry the user's identity

In `oidc` mode, every server-side call from the admin UI to the pipeline (server components and `/api/proxy/**` route handlers) SHALL carry the signed-in user's access token as `Authorization: Bearer`. A `403` from the pipeline MUST render a permission-denied message naming the action, not an error boundary, and a `401` MUST send the user to sign in.

#### Scenario: Reader sees a permission message

- **WHEN** a user with only the `reader` role confirms a tombstone on `/entities/[id]`
- **THEN** the page shows a "You don't have permission" message
- **AND** the entity is not tombstoned

#### Scenario: Actions are attributed to the user

- **WHEN** `alice` promotes a candidate edge from `/graph`
- **THEN** the resulting `graph_audit_log` row has `actor = "alice"`

### Requirement: Unauthenticated-mode banner

In `none` mode, every page SHALL show a persistent banner stating that the UI is unauthenticated and for local use only, and the admin UI MUST log a startup warning. No sign-out control is shown in this mode. The banner MUST be a single line above the page header reading "Unauthenticated mode — local use only.", with a "Why?" disclosure that names the setting to change and links to the help page, and MUST NOT be dismissible.

#### Scenario: Unauthenticated mode is visible

- **WHEN** the auth mode is `none`
- **THEN** every page shows the unauthenticated-mode banner, and no sign-out control appears in the sidebar, the user menu or the command palette

#### Scenario: One line, full detail on request

- **WHEN** a user in `none` mode opens any route and activates "Why?"
- **THEN** the banner shows the full explanation naming `OPENCG__AUTH__MODE=oidc`, with a link to `/help` and no path into the repository's `docs/`
- **AND** before that it occupies a single line at desktop width

### Requirement: End-to-end coverage of sign-in and authorization

When the test auth mode is `oidc`, the Playwright suite SHALL sign in through the bundled IdP's login page as an admin user and as a reader-only user in global setup, and save one storage state per user. It MUST cover: an unauthenticated visit redirected to the IdP and back, a wrong password refused by the IdP, a reader's denied tombstone, an admin action attributed to that user, and sign-out. Direct API calls from tests MUST use a service-account token.

#### Scenario: Auth flows pass against the bundled IdP

- **WHEN** `make e2e` runs with the default test auth mode
- **THEN** the sign-in, reader-denial, attribution and sign-out tests pass against the bundled Keycloak
- **AND** no request is made to an IdP outside the compose stack

### Requirement: E2E in open mode

When the test auth mode is `none`, the sign-in and authorization tests SHALL be skipped with a stated reason, and the unauthenticated-mode banner test MUST run instead.

#### Scenario: Open-mode run skips auth tests visibly

- **WHEN** `OPENCG_TEST_AUTH_MODE=none make e2e` runs
- **THEN** the sign-in tests are reported as skipped with a reason and the banner test passes

### Requirement: Estimated cost shown beside token usage

Every admin UI view that shows a request's token usage (the queries list, the audit detail page and the vector search result) SHALL also show its estimated cost in US dollars. The detail page and the vector search result SHALL also break usage down by provider and model. An unpriced provider MUST be labelled "unpriced", and rows written before cost was recorded MUST show "—". The cost components MUST have stories for the priced, partly unpriced and missing cases.

#### Scenario: Priced query shows its cost

- **WHEN** an operator opens `/queries/<id>` for a retrieval made with the default price table
- **THEN** the page shows the token counts, the estimated cost in US dollars and one breakdown row per provider and model used

#### Scenario: Queries list shows cost per row

- **WHEN** an operator opens `/queries`
- **THEN** each row shows an estimated cost next to its token counts

#### Scenario: Unpriced provider is labelled

- **WHEN** a retrieval used a provider and model with no price entry
- **THEN** its detail page labels that breakdown row "unpriced"
- **AND** the total is marked as excluding unpriced usage

#### Scenario: Older audit rows

- **WHEN** an operator opens an audit row written before cost was recorded
- **THEN** the cost is shown as "—" and the page renders without errors

#### Scenario: Vector search shows cost

- **WHEN** an operator runs a search on `/vectors`
- **THEN** the result shows the query's embedding tokens, provider, model and estimated cost

### Requirement: Hydration stability under load

The admin UI SHALL provide a hydration stress check, runnable with `make hydration-stress` against a production build on a seeded stack. It MUST load every admin route from several concurrent browsers and count React hydration errors, other console errors, pages left unhydrated and client navigations that do not commit. It MUST print a summary and exit non-zero when any count is above zero.

#### Scenario: No hydration errors under concurrent load

- **WHEN** `make hydration-stress` runs with its defaults (7 concurrent Chromium browsers, 30 cycles over `/`, `/queries`, `/queries/[id]`, `/vectors`, `/entities`, `/entities/[id]`, `/ingestion` and `/graph`, 1,680 page loads) against the production admin UI image
- **THEN** no load logs React error #418 or any other console error
- **AND** every load leaves the page's `main h1` hydrated
- **AND** the command exits 0

#### Scenario: Client navigations always commit

- **WHEN** the stress check clicks a sidebar link after each load, and a `/queries` row link once per cycle in each browser
- **THEN** every click reaches its target URL within 5 seconds
- **AND** the summary reports zero stuck sidebar navigations and zero stuck row navigations

#### Scenario: Missing seed data fails clearly

- **WHEN** the stress check starts and `/queries` or `/entities` has no rows to take a detail id from
- **THEN** it exits non-zero with a message saying to seed the stack (for example with `make smoke`) first, without running any load cycles

#### Scenario: Nightly regression guard

- **WHEN** the CI `stack` job runs on its nightly schedule
- **THEN** it runs the stress check with 4 browsers and 10 cycles after the e2e suite and fails the job if any counter is above zero
- **AND** it uploads the JSON summary as an artifact

### Requirement: Supported framework baseline

The admin UI SHALL run on an exact-pinned Next.js 16 release that includes the fixes for every Next.js security advisory fixed in the release it replaces. It SHALL declare `react`, `react-dom`, `@types/react` and `@types/react-dom` at major version 19, and the workspace SHALL require Node.js 20.9.0 or later. Request-time APIs MUST be accessed asynchronously.

#### Scenario: Versions are declared

- **WHEN** `services/admin-ui/package.json` and the root `package.json` are read
- **THEN** `next` and `eslint-config-next` are pinned to the same exact 16.x version, the four React packages are at major version 19, and `engines.node` is `>=20.9.0`

#### Scenario: Proxy file convention

- **WHEN** the production build runs
- **THEN** the access gate is defined in `src/proxy.ts` with an exported `proxy` function, no `src/middleware.ts` exists, and the build prints no `middleware` deprecation warning

### Requirement: Graph entitlement e2e coverage

In `oidc` mode the e2e suite SHALL ingest a `confidential:legal` copy of the fixture and check the graph pages as a reader without the `legal` role (`bob`) and a reader with it (`carol`). Searching for the legal run's ID MUST show `bob` no concepts and `carol` the run's concepts. In `none` mode these tests MUST be skipped with a stated reason.

#### Scenario: Reader without the legal role

- **WHEN** `bob` searches `/graph?tab=concepts` for the legal run's ID
- **THEN** the page lists no concepts

#### Scenario: Reader with the legal role

- **WHEN** `carol` searches for the same run ID
- **THEN** the legal run's "Smoke catalogue" and "Context windows" concepts are listed and their detail opens

### Requirement: Hidden concepts by URL

Opening a hidden concept by URL, either `/graph?concept_id=<id>` or the map's `/graph?tab=map&focus=<id>`, SHALL render the page as for a concept ID that does not exist: no concept name, detail or neighbourhood, and no error. The e2e suite MUST check both URLs as `bob` in `oidc` mode.

#### Scenario: Detail URL for a hidden concept

- **WHEN** `bob` opens `/graph?concept_id=<legal concept id>`
- **THEN** the page renders without the concept's name or detail, and without an error

#### Scenario: Map focus URL for a hidden concept

- **WHEN** `bob` opens `/graph?tab=map&focus=<legal concept id>`
- **THEN** the map shows the same state as for a missing concept ID, with no node or label from the legal run

### Requirement: Graph pages during a policy outage

When a graph read returns `503` with `code = "policy_unavailable"`, the graph pages SHALL show that the access policy is unavailable and show no graph data. They MUST NOT present the outage as an empty result such as "No concepts".

#### Scenario: OPA unavailable

- **WHEN** the pipeline answers `GET /graph/concepts` and `GET /graph/traverse` with `503 policy_unavailable`
- **THEN** the concepts tab and the map each show a policy-unavailable message and no concepts, edges or nodes

### Requirement: Admin writes report their outcome

Every admin UI write to `/api/proxy/**` SHALL go through one shared client helper. A 2xx response MUST show a success toast naming the action and then refresh the page. Any other response, or no response, MUST show an error toast with the pipeline's message (or a fallback naming the action and status), clear the busy state, and leave the page as it was. A 401 MUST still start sign-in, and a 403 MUST show the permission-denied message.

#### Scenario: Successful promote is confirmed

- **WHEN** an operator clicks "Promote" on a candidate relationship and the proxy answers 200
- **THEN** a "Relationship promoted" toast appears
- **AND** the page refreshes and the row leaves the candidate queue

#### Scenario: Pipeline error message is shown

- **WHEN** a write is answered 400 or 404 with `{"detail": "edge not found"}`, or 409 or 422 with `{"detail": {"code": "invalid_arguments", "message": "type is required"}}`
- **THEN** an error toast shows the pipeline's message
- **AND** the page does not refresh and the row stays

#### Scenario: Validation error from the request schema

- **WHEN** a write is answered 422 with a FastAPI validation body `{"detail": [{"loc": ["body", "reason"], "msg": "Field required"}]}`
- **THEN** the error toast shows the field name and "Field required"

#### Scenario: Server error without a JSON body

- **WHEN** a write is answered 500 with an HTML error page, or the request fails before any response
- **THEN** the error toast reads "Couldn't <action>" with the status, or says the server didn't respond
- **AND** the control's busy state is cleared

#### Scenario: Expired session on a write

- **WHEN** a write is answered 401
- **THEN** the browser is sent to sign in and returns to the same page

#### Scenario: Permission denied on a write

- **WHEN** a write is answered 403
- **THEN** an error toast reads "You don't have permission to <action>."
- **AND** the page does not refresh

### Requirement: Policy outage message on writes

When a write is answered 503 with `detail.code` equal to `policy_unavailable`, the admin UI SHALL show a fixed message saying permissions couldn't be checked because the policy service is unavailable, that nothing was changed, and to try again. It MUST NOT show the pipeline's `detail.message` for this code. Other 503 responses MUST follow the normal error message rules.

#### Scenario: OPA is down during a promote

- **WHEN** an operator promotes a candidate relationship and the proxy answers 503 `{"detail": {"code": "policy_unavailable", "message": "ConnectError: opa:8181"}}`
- **THEN** the error toast says the policy service is unavailable and nothing was changed
- **AND** the toast does not contain "opa:8181"
- **AND** the row stays in the candidate queue

### Requirement: Proxy routes keep the pipeline's write errors

Admin UI route handlers under `src/app/api/proxy/**` that forward a write SHALL answer with the pipeline's status and JSON body when the pipeline answers a non-2xx other than 401 or 403. They MUST NOT replace it with a generic status. If the pipeline can't be reached, the handler MUST answer 502 with a JSON `error` message.

#### Scenario: Entity tombstone during a policy outage

- **WHEN** the pipeline answers `DELETE /entities/E1` with 503 `policy_unavailable`
- **THEN** the admin UI route `DELETE /api/proxy/entities/E1` answers 503 with the same JSON body
- **AND** the entity page shows the policy-outage message

### Requirement: Destructive admin actions are confirmed

Deleting a relationship, tombstoning a concept or an entity, and deprecating a relationship type SHALL first open a shared `ConfirmDialog` built on the vendored Radix dialog, naming what will change. Focus MUST start on Cancel; Cancel, Esc and the close button MUST send nothing. Where the API takes a reason, the dialog MUST offer an optional reason, defaulting to today's fixed text. The browser's `confirm()` MUST NOT be used, and `ConfirmDialog` MUST have stories.

#### Scenario: Cancelling a delete sends nothing

- **WHEN** an operator clicks "Delete" on a candidate relationship and then presses Esc
- **THEN** the dialog closes and no request is sent
- **AND** the row stays

#### Scenario: Deprecating with a reason

- **WHEN** an admin clicks "Deprecate" on a relationship type, types "replaced by depends_on" and confirms
- **THEN** the UI posts `/graph/vocab/{name}/deprecate` with that reason
- **AND** a "Relationship type deprecated" toast appears

#### Scenario: Confirming with no reason keeps the default

- **WHEN** an operator confirms a concept tombstone with the reason field left empty
- **THEN** the request carries the existing default reason, so the audit row's reason is never empty

#### Scenario: Entity tombstone uses the dialog

- **WHEN** an operator clicks "Tombstone" on an entity page
- **THEN** the shared confirmation dialog opens instead of a browser dialog
- **AND** confirming issues `DELETE /api/proxy/entities/{id}`

### Requirement: Write failure test coverage

The admin UI SHALL have vitest coverage of the shared write helper for 200, 400, 401, 403, 404, 409, 422 (both body shapes), 500 (JSON and non-JSON), 503 `policy_unavailable`, another 503, and a network failure. The Playwright suite MUST include a test that stubs a failed promote and checks the error is shown and the relationship is unchanged.

#### Scenario: Failed promote in the browser

- **WHEN** the e2e test stubs `POST /api/proxy/graph/edges/{id}/promote` to answer 503 `policy_unavailable` and clicks "Promote" on one of the current run's candidates
- **THEN** the policy-outage toast is visible
- **AND** the row is still listed
- **AND** the pipeline still reports the edge as a candidate

### Requirement: Entity descriptions in the entity browser and page

The entity list SHALL show an entity's description as one truncated line under its title, with the full text as a tooltip, and nothing extra when it is null. The entity page SHALL show a Description row, and Document type and Owner rows when present, above the metadata, and SHALL show descriptions under lineage entries. `EntityRow` and `EntityDetail` stories MUST cover both cases.

#### Scenario: Description under the title

- **WHEN** an operator opens `/entities` and a listed entity has a description
- **THEN** its row shows the title with the description on a muted line beneath it

#### Scenario: No description

- **WHEN** a listed entity's description is null
- **THEN** its row shows the title only, with no empty placeholder line

#### Scenario: Entity page fields

- **WHEN** an operator opens `/entities/{id}` for a document with a description, `doc_type` `policy` and an owner
- **THEN** the page shows Description, Document type `policy` and Owner rows above the metadata JSON
- **AND** each chunk listed under the document shows its own description when it has one

#### Scenario: Stories cover both states

- **WHEN** Storybook builds
- **THEN** `EntityRow` and `EntityDetail` each have a story with a description and one without

### Requirement: Editing a description on the entity page

For an admin, the entity page's Description row SHALL offer Edit, which turns it into a text area with a 300-character counter, Save and Cancel, and SHALL offer "Reset to the document's own text" when the description was edited. The row SHALL note who edited it and when. Saving MUST go through the shared admin write helper and a proxy route, and MUST show the helper's error on failure. Readers MUST NOT see Edit.

#### Scenario: Admin edits and saves

- **WHEN** an admin edits a document's description on `/entities/{id}` and saves
- **THEN** the row shows the new text and "Edited by <principal> on <date>"
- **AND** a reload shows the same text

#### Scenario: Reader sees no edit control

- **WHEN** a reader opens the same page
- **THEN** the Description row has no Edit button

#### Scenario: Edited description differs from the document

- **WHEN** an edited description differs from `metadata.description_derived`
- **THEN** the row shows the document's own text beneath it, labelled, with "Reset to the document's own text"

### Requirement: Source status on the ingestion page

Each connector card on `/ingestion` SHALL list the connector's configured sources from `GET /ingestion/connectors`, each with its name, a status badge, its last run time and status, its next run time, and, when its error count is above zero, the count with the last error as a tooltip. A connector with no sources MUST render as before. `ConnectorCard` MUST keep a `*.stories.tsx` neighbour with stories for healthy, retrying and failed sources.

#### Scenario: Sources shown on the card

- **WHEN** `/ingestion` renders and the git connector has a `handbook` source with `status = "scheduled"` and a `next_run_at`
- **THEN** the git card lists `handbook` with a `scheduled` badge and its next run time

#### Scenario: Failing source shows its errors

- **WHEN** a source has `status = "failed"`, `error_count = 3` and a `last_error`
- **THEN** its row shows a `failed` badge and `3 errors`, with the last error as the tooltip

#### Scenario: Connector without sources

- **WHEN** a connector has `sources = []`
- **THEN** its card shows its name, its supported or deferred badge and its reason or last-run summary, as before

### Requirement: Scheduled runs in the recent-runs list

A run in the `/ingestion` recent-runs list that has no repository MUST show its source name where the repository would be.

#### Scenario: Scheduled run without a repository

- **WHEN** the recent-runs list contains a run with `source = "handbook"` and no `repo`
- **THEN** its row shows `handbook` where the repository would be

### Requirement: Signed-in caller's tenant is shown

The admin UI SHALL map the tenant claim named by `OPENCG__AUTH__OIDC__TENANT_CLAIM` (else the deployment tenant) from the signed-in user's token, and the sidebar and the vectors page MUST show that tenant instead of the deployment tenant reported by `/readyz`. In `none` mode (no session), the UI SHALL continue to show the deployment tenant reported by `/readyz`.

#### Scenario: Second-tenant admin sees its own tenant

- **WHEN** an admin whose token's tenant claim is `acme` signs in while the deployment tenant is `default`
- **THEN** the sidebar and the vectors page show tenant `acme`

### Requirement: Map community colours and legend

The Map SHALL fill each node with one of eight token-based community colours chosen from its `community_id`, keep candidate styling on top, and show a `CommunityLegend` listing the communities in view with label and visible size, read from the response's `communities` list. Choosing a legend entry SHALL highlight its nodes. `CommunityLegend` MUST have a story.

#### Scenario: Legend lists communities in view

- **WHEN** the Map renders nodes from two communities
- **THEN** the legend shows two entries with each community's label and visible size, and choosing one highlights its nodes

#### Scenario: Colours work in both themes

- **WHEN** the Map renders community colours in light and dark themes
- **THEN** a vitest asserts that each of the eight community token pairs (fill and label/border colour) has a WCAG contrast ratio of at least 3:1 in both themes

### Requirement: Community in the map detail panel

The Map detail panel SHALL show a Community section with the selected concept's community label, visible size and summary when present, and a "Show community" control. When the concept has no community, the section SHALL say so.

#### Scenario: Summary shown only when returned

- **WHEN** the concept's community response has `summary: null`
- **THEN** the panel shows the label and size with no summary text and no hint that one exists

#### Scenario: No community

- **WHEN** the selected concept's `community` is null
- **THEN** the Community section says the concept is not in a community yet

### Requirement: Show community view

"Show community" SHALL load `GET /graph/concepts/{id}/community` through the graph proxy, render its nodes and edges on the Map, and put `community=<concept id>` in the URL so the view can be shared.

#### Scenario: Opening a shared community link

- **WHEN** an operator opens `/graph?tab=map&community=<concept id>`
- **THEN** the Map renders that concept's community as returned for the operator

#### Scenario: Community unavailable

- **WHEN** the community request returns `503 policy_unavailable`
- **THEN** the Map shows "Access policy unavailable" instead of an empty community

### Requirement: Sandbox page

The admin UI SHALL serve the sandbox at `/chat`, titled "Chat", as the first link in a **Test** group of the sidebar after the Operate group, with the palette entry "Ask a question" and the shortcut `G T`. `/sandbox` MUST redirect permanently to `/chat`, and the Explore group MUST NOT list the page. The page MUST reach the pipeline only through a route handler under `src/app/api/proxy/sandbox/` that streams events without buffering.

#### Scenario: Asking from the page

- **WHEN** `bob` opens `/chat` and submits a question
- **THEN** steps appear in the Reasoning tab before the answer appears

#### Scenario: Chat is in the Test section

- **WHEN** a signed-in user opens any page
- **THEN** the sidebar shows a Test group after Operate with a Chat link to `/chat`
- **AND** the Explore group lists Graph, Vectors and Entities only

#### Scenario: Old address redirects

- **WHEN** a user opens `/sandbox`
- **THEN** the browser lands on `/chat`

#### Scenario: Shortcut

- **WHEN** a user presses `G` then `T` outside a text field
- **THEN** the browser navigates to `/chat`

### Requirement: Sandbox inspector

The page SHALL show, for the selected answer, an inspector with four tabs: Reasoning (model turns, tool calls and results in order), Context window (each block with its token count and a bar of tokens by kind), Sources (fragments by tool call, each with label, title, source, URI, classification, score, tokens and a cited or unused marker), and Graph (the nodes and edges involved in the answer).

#### Scenario: Citation opens its source

- **WHEN** a user selects the `F2` chip in an answer
- **THEN** the Sources tab opens with fragment `F2` highlighted

#### Scenario: Links to the catalogue and audit

- **WHEN** the Sources tab shows a fragment from a retrieval
- **THEN** it links to `/entities/<entity_id>` and to `/queries/<audit_id>`

#### Scenario: Reasoning text is labelled

- **WHEN** a `model_turn` event carries reasoning text
- **THEN** the Reasoning tab shows it under the label "The model's own account; not verified"

### Requirement: Sandbox states

The page SHALL show distinct states for not configured (503 `sandbox_unavailable`), rate limited (with the time to retry), busy, provider error, and a first visit with example questions. Model and fragment text MUST be rendered as plain text, never as HTML.

#### Scenario: Not configured

- **WHEN** the route returns 503 `sandbox_unavailable`
- **THEN** the page explains that a chat provider must be configured and links to the help page

#### Scenario: Markup in an answer

- **WHEN** an answer contains `<img src=x onerror=alert(1)>`
- **THEN** the text is shown literally and no element is created from it

### Requirement: Sandbox page coverage

Every new shared component on the Chat page SHALL have a story, including `ContextGraph` (with an empty retrieval role and a capped graph), `ContextFunnel` and `SelectionReason`. The page MUST pass the accessibility and layout gates with no exception for `/chat`. An e2e spec MUST ask a question as `alice` and as `bob` against the chat stub, checking the answer, a resolved citation, the Sources links, a reason under each source, the funnel, and the Graph tab's roles and list.

#### Scenario: e2e

- **WHEN** `make e2e` runs
- **THEN** the Chat spec passes for `alice` and `bob`, and `bob`'s Graph tab contains no concept that has only confidential evidence

### Requirement: Chat graph view

The Chat inspector SHALL have a **Graph** tab that draws the selected answer's latest `graph_context`, with nodes coloured and patterned by role and a legend naming each role: used by the model, added by retrieval, and linked to your sources. Linked nodes MUST be labelled as not used to build the answer. When no node has the retrieval role, the tab MUST say that retrieval doesn't add graph context yet. When nodes were left out, it MUST say how many.

#### Scenario: Roles are drawn with a legend

- **WHEN** an answer's trace has two `used` nodes and five `linked` nodes
- **THEN** the Graph tab draws seven nodes in two role styles with a legend

#### Scenario: Retrieval doesn't use the graph yet

- **WHEN** no node has the `retrieval` role
- **THEN** the tab says that retrieval doesn't add graph context yet

### Requirement: Chat graph node list

The Graph tab SHALL list the drawn nodes grouped by role, reachable by keyboard, each item giving the node's reason and linking to the concept on `/graph`. Choosing a node MUST highlight the fragments it is linked to, and choosing a fragment MUST highlight its linked nodes.

#### Scenario: Grouped and labelled

- **WHEN** an answer's trace has two `used` nodes and five `linked` nodes
- **THEN** the list groups them under "Used by the model" and "Linked to your sources (not used to build this answer)"

#### Scenario: Keyboard path

- **WHEN** a keyboard user tabs into the Graph tab
- **THEN** focus reaches the node list, and each item names its role and reason and links to `/graph`

#### Scenario: Fragment and node highlight each other

- **WHEN** a user selects node `Wire transfer`, linked to `F2`
- **THEN** `F2` is highlighted in the Sources tab

### Requirement: Chat source reasons

The Sources tab SHALL show, under each fragment, one plain-language sentence built from retrieval's explanation, for example "2nd by meaning, 1st by keywords; kept within the budget", with the ranks and scores behind it on demand. The reasons MUST be labelled as computed by openCG, separately from the model's own reasoning text.

#### Scenario: A reason under each source

- **WHEN** an answer's retrieval returned four fragments with explanations
- **THEN** each of the four fragments in Sources shows a reason sentence, and expanding it shows its dense and keyword ranks and scores

### Requirement: Chat context funnel

The Context window tab SHALL open with "How this context was built": the explanation's funnel as a row of stages with their counts, including the budget cuts by title. The entitlement step MUST appear only when the trace contains it.

#### Scenario: The funnel heads the context window

- **WHEN** a user opens the Context window tab
- **THEN** it begins with "How this context was built" and the funnel's stages and counts

#### Scenario: Readers see no entitlement step

- **WHEN** `bob` (role `reader`) asks a question
- **THEN** the funnel shows no entitlement step

### Requirement: Agent page

The admin UI SHALL serve `/agent`, titled "Agent", as the second link of the sidebar's Test group after Chat, with the palette entry "Run an agent" and the shortcut `G A`. It MUST show the report as an orchestration plan of work items, and reach the pipeline only through a route handler under `src/app/api/proxy/sandbox/agent/` that streams events without buffering.

#### Scenario: Agent is in the Test section

- **WHEN** a signed-in user opens any page
- **THEN** the sidebar's Test group lists Chat, then Agent

#### Scenario: Running from the page

- **WHEN** `bob` enters a goal and an input and selects Run
- **THEN** the plan appears, then steps one by one, then the orchestration plan

#### Scenario: Stopping a run

- **WHEN** a user selects Stop during a run
- **THEN** the stream is closed and the page shows the steps so far and that the run was stopped

### Requirement: Agent run form

The page SHALL say that it simulates an orchestrator: openCG lookups run for real and actions are simulated, never executed. The form MUST offer a goal field, an input field, an editable list of downstream agents (each a name and a description) prefilled with examples, example goals, and Run and Stop buttons.

#### Scenario: Simulation is stated

- **WHEN** a user opens `/agent`
- **THEN** the page says that openCG lookups are real and actions are simulated, not executed

#### Scenario: Downstream agents are editable

- **WHEN** a user removes an example agent and adds `kyc-agent` with a description
- **THEN** the next run sends the edited list

### Requirement: Agent inspector

The page SHALL show an inspector with four tabs: Context gathered, Plan and steps, Navigation and Context window. Plan and steps MUST show each plan revision and each step with its intent, tool call, result and dead-end marker, and show simulated actions as "Simulated, not executed" with the downstream agent. Navigation MUST draw the run's graph with the path numbered over it and list the visits in order by keyboard. Context window MUST show the blocks of the model call the user selects.

#### Scenario: Simulated action is marked

- **WHEN** a step is a simulated action for `payments-agent`
- **THEN** Plan and steps shows it as "Simulated, not executed" with `payments-agent`

#### Scenario: Path on the graph

- **WHEN** a run's path has five visits
- **THEN** the Navigation tab numbers them 1 to 5 on the graph and lists them in that order

#### Scenario: Citation opens its source or node

- **WHEN** a user selects `F2` or `N4` in the report
- **THEN** Context gathered highlights `F2`, or the Navigation tab highlights `N4`

### Requirement: Agent context gathered

The Context gathered tab SHALL list every fragment and graph node the run retrieved, grouped by the step that retrieved it, each with its selection reason and the work items that rely on it, and mark context that no work item or finding uses.

#### Scenario: Context gathered for the goal

- **WHEN** a run retrieved `F1` to `F4` and its work items rely on `F1` and `F3`
- **THEN** Context gathered lists all four with reasons, shows which work items use `F1` and `F3`, and marks `F2` and `F4` as unused

### Requirement: Agent words are labelled

The page SHALL label the agent's plan, intents and report as "The agent's own account; not verified", and show what openCG computed (sources, selection reasons, graph roles, the path) under "Computed by openCG". Goal, input, model and fragment text MUST be rendered as plain text, never as HTML.

#### Scenario: Labels

- **WHEN** a run completes
- **THEN** the plan, each intent and the report carry the "not verified" label, and the path and selection reasons carry "Computed by openCG"

#### Scenario: Markup in the input

- **WHEN** the input contains `<img src=x onerror=alert(1)>`
- **THEN** the text is shown literally and no element is created from it

### Requirement: Agent states

The page SHALL show distinct states for not configured, rate limited (with the time to retry), busy, provider error, a run stopped by its budget, and a first visit with example goals taken from the demo packs when they are seeded.

#### Scenario: Budget reached

- **WHEN** a run stops at its tool-call budget
- **THEN** the page says the budget was reached and shows the report the agent submitted

### Requirement: Agent page coverage

`AgentRunForm`, `AgentReport`, `StepTimeline` and `NavigationPath` SHALL each have a story with the states they render. The page MUST pass the accessibility and layout gates with no exception for `/agent`. An e2e spec MUST run a scripted goal as `alice` and as `bob` against the chat stub and check the plan, the steps, the path, the report and a resolved citation.

#### Scenario: e2e

- **WHEN** `make e2e` runs
- **THEN** the Agent spec passes for `alice` and `bob`, and `bob`'s run contains no fragment or concept that has only confidential evidence

### Requirement: Semantic design tokens for both themes

The admin UI SHALL define semantic design tokens as CSS variables for surfaces, text, borders, focus ring, a brand colour, the status colours `success`, `warning`, `danger` and `info`, and chart series, plus typography, spacing, radius, elevation and motion. Every colour token MUST have a light and a dark value. Hover and focus surfaces MUST stay neutral, never the brand colour. Storybook MUST render the tokens from the CSS variables.

#### Scenario: Every colour token has both theme values

- **WHEN** `globals.css` is parsed
- **THEN** every colour token defined under `:root` is also defined under `.dark`, and vice versa

#### Scenario: Foundations page shows the live tokens

- **WHEN** a reviewer opens the Foundations story in Storybook and flips the theme toolbar
- **THEN** the colour, type, spacing, radius, elevation and motion samples re-render with the selected theme's values

#### Scenario: Hover stays neutral

- **WHEN** a user hovers an entity row, a ghost button or a menu item in either theme
- **THEN** its background is the neutral hover surface, not the brand colour

### Requirement: Colour contrast meets WCAG 2.2 AA in both themes

Every foreground and background token pair the UI uses MUST meet WCAG 2.2 AA contrast in both themes: 4.5:1 for body text, 3:1 for large text, and 3:1 for input boundaries, icons that carry meaning, and the focus indicator against adjacent colours. A unit test MUST compute these ratios from the tokens.

#### Scenario: Token pairs pass in light and dark

- **WHEN** the token contrast test runs
- **THEN** every listed pair meets its required ratio in the light theme and in the dark theme
- **AND** the test fails naming the pair, theme and ratio when one does not

#### Scenario: Muted text stays readable

- **WHEN** `fg-muted` text is drawn on the `bg`, `panel` or `elevated` surface in either theme
- **THEN** its contrast ratio is at least 4.5:1

### Requirement: Command palette

The admin UI SHALL provide a command palette, opened from every page with `⌘K` on macOS and `Ctrl+K` elsewhere, or from a "Search or jump to…" control in the sidebar. It MUST filter commands as the user types, be fully operable by keyboard, close with `Esc` and return focus to where it was, and make no network request to open or filter.

#### Scenario: Open, filter and run from the keyboard

- **WHEN** a user on `/queries` presses `Ctrl+K`, types `ent` and presses `Enter`
- **THEN** the palette opens with the search field focused, "Go to Entities" is the active result, and the browser navigates to `/entities`

#### Scenario: Shortcut hints match the platform without a hydration warning

- **WHEN** a page loads on macOS and on another platform
- **THEN** the palette control shows `⌘K` on macOS and `Ctrl K` elsewhere
- **AND** the console shows no hydration warning and the hint causes no layout shift

#### Scenario: Escape restores focus

- **WHEN** a user opens the palette from a focused button and presses `Esc`
- **THEN** the palette closes and focus returns to that button

#### Scenario: A Close button for touch screens

- **WHEN** a screen-reader or touch user opens the palette
- **THEN** it contains a button named "Close", and activating it closes the palette and returns focus to the control that opened it

#### Scenario: Keyboard shortcuts from the palette keeps the opener

- **WHEN** a user opens the palette from the sidebar's "Search or jump to…" button, runs "Keyboard shortcuts" and then presses `Esc` in the shortcuts dialog
- **THEN** the dialog closes and focus returns to the sidebar button, not to `main`

#### Scenario: Opening is instant and offline

- **WHEN** the palette is opened and a query is typed
- **THEN** no request of any kind leaves the browser, including document, script and prefetch requests for the pages its commands lead to

#### Scenario: The shortcut works inside a text field

- **WHEN** focus is in the vector search field and the user presses `⌘K` or `Ctrl+K`
- **THEN** the palette opens

### Requirement: Every primary action is in the command palette

The palette SHALL offer, from one command registry: go to each of the six pages, to Connect ("Go to Connect", found also by "MCP" and "AI tool") and to Help and status, search vectors for the typed text, find a concept by the typed text, start a git ingestion run, switch theme to light, dark or system, collapse or expand the sidebar, show keyboard shortcuts, and sign out in `oidc` mode. Page actions such as tombstone, promote and merge are added by the follow-up page redesigns.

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

- **WHEN** a user on `/vectors?q=fee%20schedule` searches for `card limits` in the page's form, so the URL keeps `?q=fee%20schedule`, and then runs "Search vectors for “fee schedule”" from the palette
- **THEN** the form shows `fee schedule` and its results, not `card limits`

#### Scenario: A hand-off link from another site does not search

- **WHEN** the browser opens `/vectors?q=fee%20schedule` from a page on another origin, including a sibling subdomain or another localhost port, or sends no `Sec-Fetch-Site` header
- **THEN** the page fills in the search field and says the search hasn't run, and no embedding or vector search request is made until the user presses Search
- **AND** opening the same URL from the admin UI, the address bar or a bookmark runs the search as above

#### Scenario: Find a concept by name

- **WHEN** a user types `catalogue` in the palette and runs "Find concept “catalogue”"
- **THEN** the browser opens `/graph?tab=concepts&search=catalogue`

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

### Requirement: Documented keyboard shortcuts

The admin UI SHALL provide these shortcuts: `G` then `O`, `G`, `V`, `E`, `Q`, `I`, `C` or `H` to go to Overview, Graph, Vectors, Entities, Queries, Ingestion, Connect or Help; `/` to focus the page's search field; `[` to collapse or expand the sidebar; `?` to open a shortcuts dialog; and `Esc` to close the open overlay. The dialog, the help page, palette hints and `docs/ADMIN_UI.md` MUST list the same shortcuts.

#### Scenario: Go-to sequence navigates

- **WHEN** a user on `/` with focus outside any field presses `G` and then `E` within one second
- **THEN** the browser navigates to `/entities`

#### Scenario: Slash focuses the page search

- **WHEN** a user on `/vectors` presses `/`
- **THEN** the vector search field is focused and no `/` is typed into it
- **AND** on `/graph` with no `tab` parameter, `/` focuses the map's concept search

#### Scenario: Shortcuts dialog lists every shortcut

- **WHEN** a user presses `?`
- **THEN** a dialog lists every shortcut in the shortcut map with its keys and effect

#### Scenario: The shortcuts dialog fits a short viewport

- **WHEN** the shortcuts dialog opens on a landscape phone or at high zoom, where its content is taller than the viewport
- **THEN** the dialog is no taller than the viewport and scrolls inside itself, so its Close button and the single-key switch can be reached

#### Scenario: Documentation matches the shortcut map

- **WHEN** the shortcut documentation unit test runs
- **THEN** the keyboard shortcut table in `docs/ADMIN_UI.md` lists exactly the shortcuts in the shortcut map

#### Scenario: Go-to sequence reaches Connect

- **WHEN** a user with focus outside any field presses `G` and then `C` within one second
- **THEN** the browser navigates to `/connect`

### Requirement: Single-key shortcuts are safe and can be turned off

Shortcuts made of character keys alone MUST NOT fire while focus is in an `input`, `textarea`, `select` or editable element, or during IME composition. The shortcuts dialog MUST offer a control that turns single-key shortcuts off, remembered in the browser, to meet WCAG 2.2 success criterion 2.1.4. `⌘K`/`Ctrl+K` and `Esc` stay active.

#### Scenario: Typing does not trigger shortcuts

- **WHEN** a user types `ge` into the entity source filter
- **THEN** the field contains `ge` and no navigation happens

#### Scenario: Turning single-key shortcuts off

- **WHEN** a user turns single-key shortcuts off in the shortcuts dialog, reloads the page and presses `G` then `E`
- **THEN** no navigation happens
- **AND** `Ctrl+K` still opens the palette

### Requirement: Consistent page header and document title

Every route SHALL render one page header inside `main` with exactly one `h1`, a one-line description, breadcrumbs on detail pages, and an optional actions area. The document title MUST be `<page title> · openCG`. Existing page titles keep their text: Overview, Knowledge graph, Vector search, Entities, Queries, Ingestion and `Audit #<id>`.

#### Scenario: One h1 per route

- **WHEN** each of `/`, `/graph`, `/vectors`, `/entities`, `/entities/[id]`, `/queries`, `/queries/[id]`, `/ingestion` and `/help` loads
- **THEN** `main` contains exactly one `h1`, at the same font size on every route

#### Scenario: Detail pages show where you are

- **WHEN** a user opens `/entities/<id>`
- **THEN** the header shows breadcrumbs "Entities › <entity title>", an `h1` with the entity title, and the document title `<entity title> · openCG`
- **AND** the entity title appears as a heading only once

#### Scenario: One heading per audit record

- **WHEN** a user opens `/queries/<id>`
- **THEN** exactly one heading named `Audit #<id>` exists, and it is the `h1`

#### Scenario: No skipped heading levels

- **WHEN** axe checks `/entities/<id>` and `/queries/<id>`
- **THEN** the section headings below the `h1` are `h2`, with no level skipped

### Requirement: Loading skeletons on every route

Every route SHALL show its page header and a skeleton shaped like its content while its server data loads, starting on the same frame as the navigation. Skeleton blocks MUST reserve the final content's height. Skeleton shimmer MUST stop under `prefers-reduced-motion: reduce`.

#### Scenario: Navigation gives immediate feedback

- **WHEN** a user clicks the Entities link while the pipeline is slow to answer
- **THEN** the Entities page header and a table skeleton appear before the data arrives

#### Scenario: Detail pages show a header placeholder

- **WHEN** a user clicks an entity row while the entity read is slow
- **THEN** the breadcrumb "Entities ›" and a two-line title placeholder appear before the entity data
- **AND** a title of one or two lines replaces it without moving the content below, because longer titles are clamped to two lines

### Requirement: Error and not-found states

An uncaught error while rendering a route SHALL show an error state inside the app shell, with a plain-language title, a Retry action that fetches the route's data again, a link to the help page's service status, and a reference ID: the server's error digest, or a generated ID logged to the browser console when there is none. An unknown path or missing record MUST show a not-found state in the shell.

#### Scenario: Pipeline unreachable

- **WHEN** the pipeline refuses connections and a user opens `/queries`
- **THEN** the sidebar stays usable and the content area shows "Couldn't load this page" with Retry and a reference ID, not the framework's default error page

#### Scenario: Retry recovers

- **WHEN** the pipeline comes back and the user clicks Retry
- **THEN** the route's server data is fetched again and the page renders it without a full browser reload

#### Scenario: Unknown entity

- **WHEN** a user opens `/entities/does-not-exist`
- **THEN** the not-found state renders inside the shell with links to Overview, Help and the command palette

#### Scenario: Client-side error without a digest

- **WHEN** an error thrown in the browser reaches the error boundary
- **THEN** the error state shows a reference ID, and the same ID is written to the browser console with the error
- **AND** the ID is generated after render, so rendering the boundary never differs between server and client

### Requirement: No layout shift on load

Pages SHALL load without visible layout shift, with a target cumulative layout shift below 0.01 (excluding shifts within 500 ms of user input) on every route, in both themes, at 1440 × 900 and 360 × 740, measured after the page settles. The e2e suite MUST fail at 0.1 or more, and MUST report every score and flag any route at 0.01 or more.

#### Scenario: Every route stays within the gate

- **WHEN** the layout e2e test loads each route in each theme at each viewport
- **THEN** every measured cumulative layout shift is below 0.1
- **AND** the report lists every score and flags each one at 0.01 or more as missing the target

#### Scenario: Detail titles don't move the page

- **WHEN** `/entities/<id>` loads for an entity whose title wraps to three or more lines at 360 px
- **THEN** the title shows at most two lines, the full title remains the `h1`'s text, and the content below the header does not move

#### Scenario: Font loading does not move text

- **WHEN** a route loads with an empty browser cache
- **THEN** swapping from the fallback font to Inter adds no measurable layout shift

### Requirement: Responsive layout down to 360 px

Every route SHALL be usable from 360 px wide upwards without horizontal page scrolling. Below 768 px the sidebar MUST become a drawer opened from a top bar that also offers the command palette. Content wider than the viewport, such as tables, MUST scroll inside its own container.

#### Scenario: No horizontal page scroll on a phone

- **WHEN** each route is loaded at 360 × 740
- **THEN** the document's scroll width is not greater than its client width

#### Scenario: Drawer navigation on a phone

- **WHEN** a user at 360 px wide opens the menu and taps Ingestion
- **THEN** the drawer closes and `/ingestion` renders

### Requirement: Quiet motion that respects reduced-motion settings

Enter, exit and interactive CSS transitions and animations SHALL last no more than 200 ms and use the motion tokens, including in the vendored dialog, drawer, menu and select primitives. The loading shimmer MUST cycle no faster than once every 1.5 s. Under reduced motion, every motion token MUST resolve to `0ms` and no CSS or Web Animations may run.

#### Scenario: Reduced motion turns animation off without breaking dismissal

- **WHEN** a route is loaded with `prefers-reduced-motion: reduce`, and the palette, the drawer and the user menu are each opened and then closed with `Esc`
- **THEN** every motion token resolves to `0ms`, the browser reports no running CSS or Web Animations while each is open, and each is removed from the page after `Esc`

#### Scenario: Standard motion is short

- **WHEN** the palette, the drawer or the user menu opens and closes with motion allowed
- **THEN** each enter and exit animation or transition lasts at most 200 ms

#### Scenario: Loading shimmer does not flash

- **WHEN** a skeleton is shown with motion allowed
- **THEN** its shimmer cycle lasts at least 1.5 s
- **AND** under reduced motion it does not animate

### Requirement: Keyboard and screen-reader access

Every page SHALL start with a "Skip to content" link targeting `main`, use landmarks for navigation and main content, and mark the current sidebar link with `aria-current="page"`. Every interactive element MUST show a visible focus indicator and be at least 24 by 24 CSS pixels or have equivalent spacing (WCAG 2.5.8).

#### Scenario: Skip link

- **WHEN** a keyboard user loads any route and presses `Tab` once and then `Enter`
- **THEN** focus moves to `main`

#### Scenario: Focus is always visible

- **WHEN** a keyboard user tabs through the sidebar, the user menu and the page header
- **THEN** every focused element shows the focus ring

#### Scenario: Current page is announced

- **WHEN** a user is on `/entities/<id>`
- **THEN** the Entities sidebar link has `aria-current="page"` and no other link does

### Requirement: Automated accessibility checks

The e2e suite SHALL run axe (WCAG 2.2 A and AA) in both themes on every route, the help page, an error state, a not-found page, and the open palette, user menu and shortcuts dialog. A Storybook check SHALL run the same rules in both themes on every story. Both MUST fail on any `serious` or `critical` violation not listed in one checked-in exceptions file, which may list only page bodies awaiting a redesign and components a follow-up item replaces.

#### Scenario: Every route passes axe in both themes

- **WHEN** `make e2e` runs the accessibility spec
- **THEN** no route in either theme has a `serious` or `critical` axe violation that is not listed in the exceptions file

#### Scenario: Shell and help have no exceptions

- **WHEN** the exceptions file is read
- **THEN** it lists no entry for `/help`, the error or not-found states, the shortcuts dialog, or any element of the sidebar, user menu, palette, banner or page header
- **AND** it lists no story of a shell, page-frame or help component: the app shell, sidebar, user menu, theme menu, command palette, shortcuts dialog, keyboard key label, page header, empty state, error state, page skeleton, mode banner, service status, permission message or token foundations
- **AND** each route entry names the follow-up item that redesigns its page body: `redesign-admin-overview` for `/`, `redesign-admin-data-pages` or `redesign-admin-graph-and-vectors` for the others
- **AND** each story entry names the follow-up item that replaces its component
- **AND** every entry gives its rule, the element it covers and a reason: a route entry its route, a story entry its story and component

#### Scenario: Every story passes axe in both themes

- **WHEN** `make storybook-a11y` builds Storybook and runs axe on every story in the light and dark themes, as CI's `static` job does
- **THEN** no story has a `serious` or `critical` violation that is not listed in the exceptions file

#### Scenario: Open surfaces are checked

- **WHEN** the accessibility spec opens the palette with a typed query, the user menu and the shortcuts dialog in each theme
- **THEN** axe reports no `serious` or `critical` violation in any of them

#### Scenario: The error state is checked through a test-only route

- **WHEN** the e2e suite opens `/e2e-fault` on a stack started with the e2e overlay
- **THEN** the error state renders inside the shell and axe reports no `serious` or `critical` violation
- **AND** `/e2e-fault` answers with the not-found page unless `OPENCG__ADMIN_UI__TEST_ROUTES` is `1` and `OPENCG__ENVIRONMENT` is `dev` or `test`, so an unset environment, `staging` and `production` all answer 404

#### Scenario: Exceptions only shrink

- **WHEN** a listed exception no longer occurs on its route or in its story
- **THEN** the check that reads it fails until the entry is removed from the file

#### Scenario: A violation fails the build

- **WHEN** a change adds an icon-only button without an accessible name
- **THEN** the accessibility spec fails naming the rule, route, theme and element

#### Scenario: Form fields on unredesigned pages are labelled

- **WHEN** axe checks `/vectors`, `/entities` and `/graph?tab=concepts`
- **THEN** the vector query, `top_k`, entity filter, freshness select and concept search fields each have an accessible name

### Requirement: Help and status page

The admin UI SHALL serve `/help`, which works without internet access and shows whether the pipeline and ingestion services are answering, where AI tools connect over MCP (the MCP endpoint when `OPENCG__MCP__PUBLIC_URL` is set, and a link to `/connect` for each client's set-up), and every keyboard shortcut. In-app guidance MUST link to this page rather than to repository documents the admin UI cannot serve.

#### Scenario: Service status

- **WHEN** ingestion is stopped and a user opens `/help`
- **THEN** the pipeline shows as answering and ingestion as not answering

#### Scenario: MCP connection details

- **WHEN** `OPENCG__MCP__PUBLIC_URL` is `http://localhost:8181` or `http://localhost:8181/` and a user opens `/help#connect`
- **THEN** the page shows `http://localhost:8181/mcp`, the Streamable HTTP endpoint, with a copy control and a link to `/connect`, and no client's configuration
- **AND** when the setting is unset, the page says where to find the URL instead

#### Scenario: Guidance links stay inside the app

- **WHEN** the error state and the not-found state render
- **THEN** their guidance links point to `/help` or other admin UI routes, and any link to hosted documentation is marked as external

### Requirement: Storybook coverage for the shell

Every new shell and page-frame component SHALL have a `*.stories.tsx` neighbour with stories for each state it supports: default, collapsed, signed in, local mode, empty, loading and error, as they apply. Each story MUST render in both themes through the theme toolbar.

#### Scenario: Shell stories build

- **WHEN** `pnpm --filter @opencg/admin-ui build-storybook` runs
- **THEN** stories exist for the app shell, the sidebar, user menu, theme menu, command palette, shortcuts dialog, keyboard key label, page header, empty state, error state, page skeleton, mode banner, service status and the token foundations
- **AND** the build exits 0

### Requirement: MCP connection page

The admin UI SHALL serve `/connect`, titled "Connect an AI tool", which works without internet access and shows this deployment's MCP endpoint with a copy button, then instructions for Claude Code, Claude Desktop, Cursor, VS Code, claude.ai, ChatGPT and other MCP clients. Each client's instructions MUST include its configuration with the endpoint filled in and a copy button, where its configuration file lives, and how to check that it connected.

#### Scenario: Endpoint filled in

- **WHEN** `OPENCG__MCP__PUBLIC_URL` is `https://mcp.example.com` and a user opens `/connect?client=cursor`
- **THEN** the page shows `https://mcp.example.com/mcp` with a copy button
- **AND** the Cursor tab shows `{ "mcpServers": { "opencg": { "url": "https://mcp.example.com/mcp" } } }` with a copy button

#### Scenario: No endpoint configured

- **WHEN** `OPENCG__MCP__PUBLIC_URL` is unset
- **THEN** the page says the admin UI hasn't been told the MCP server's address, names the setting, and shows the snippets with `<mcp-url>` in its place

### Requirement: One-click install from the connection page

The connection page SHALL lead each client that has an install link with a button that opens the client with openCG filled in: "Add to Claude" (claude.ai's add-custom-connector link), "Install in VS Code" and "Install in VS Code Insiders" (`mcp/install` links), and "Add to Cursor" (Cursor's `mcp/install` deeplink). ChatGPT's tab SHALL open `https://chatgpt.com/plugins` with the name and endpoint beside it to copy.

#### Scenario: Install in VS Code

- **WHEN** the endpoint is `https://mcp.example.com/mcp` and a user opens the VS Code tab
- **THEN** "Install in VS Code" links to `vscode:mcp/install?` followed by the URL-encoded `{"name":"opencg","type":"http","url":"https://mcp.example.com/mcp"}`

#### Scenario: Add to Claude

- **WHEN** the endpoint is `https://mcp.example.com/mcp` and a user opens the claude.ai tab
- **THEN** "Add to Claude" links to `https://claude.ai/customize/connectors?modal=add-custom-connector&connectorName=openCG&connectorUrl=https%3A%2F%2Fmcp.example.com%2Fmcp`

#### Scenario: Not reachable from the cloud

- **WHEN** the endpoint is `http://localhost:8181/mcp`
- **THEN** "Add to Claude" and the ChatGPT button are disabled and say the address isn't public HTTPS, while "Install in VS Code" and "Add to Cursor" stay enabled

### Requirement: Install links are safe to follow

Install links SHALL use the clients' own schemes, not third-party redirect pages, and MUST NOT carry a secret. A button MUST be disabled, with the reason announced, when the endpoint isn't configured, and for claude.ai and ChatGPT when the endpoint isn't public HTTPS.

#### Scenario: No endpoint

- **WHEN** `OPENCG__MCP__PUBLIC_URL` is unset
- **THEN** every install button is disabled and says to set `OPENCG__MCP__PUBLIC_URL` first

#### Scenario: Dev API key stays out of links

- **WHEN** the page offers the dev API key variant in open mode
- **THEN** no install link contains an `Authorization` header or a key

### Requirement: Connection instructions follow the sign-in mode

The connection page SHALL match the deployment's `OPENCG__AUTH__MODE` and `OPENCG__ENVIRONMENT`. In `none` mode it MUST say the stack must stay on this machine and MUST NOT show sign-in steps; with `OPENCG__ENVIRONMENT=dev` it MUST offer the API key header. In `oidc` mode each client MUST show its sign-in step.

#### Scenario: Open mode

- **WHEN** the admin UI runs with `OPENCG__AUTH__MODE=none` and `OPENCG__ENVIRONMENT=dev`
- **THEN** the page warns that the stack is unauthenticated and local-only, shows no sign-in step, and offers `make api-key` with an `Authorization: Bearer <api-key>` variant

#### Scenario: Signed-in mode

- **WHEN** the admin UI runs with `OPENCG__AUTH__MODE=oidc` and a user opens the Claude Code tab
- **THEN** the steps end with running `/mcp`, choosing opencg → Authenticate, and signing in

### Requirement: Client ID variants on the connection page

The connection page SHALL offer fields for a client ID and a callback port that rewrite every client's configuration in the browser, and SHALL name each client's redirect URI. The values MUST NOT leave the browser: not in the URL, not stored and not sent. The fields MUST start open when `OPENCG__ENVIRONMENT` is neither `dev` nor `test`.

#### Scenario: Filling in a client ID

- **WHEN** a user enters client ID `opencg-claude-code` and port `33418`
- **THEN** the Claude Code command reads `claude mcp add --transport http --client-id opencg-claude-code --callback-port 33418 opencg <endpoint>`, the redirect URI reads `http://localhost:33418/callback`, and no request carries either value

#### Scenario: Production starts with the fields open

- **WHEN** the admin UI runs with `OPENCG__ENVIRONMENT=production`
- **THEN** the client ID section is open when the page loads

### Requirement: Cloud clients need a public HTTPS endpoint

The claude.ai and ChatGPT instructions SHALL say, before any steps, that the client can't reach the endpoint when it is not `https://`, is `localhost` or a loopback or private address, or is not configured, and SHALL name the settings to change. In `oidc` mode their instructions MUST say a client from the administrator is needed.

#### Scenario: Local endpoint

- **WHEN** the endpoint is `http://localhost:8181/mcp` and a user opens the claude.ai tab
- **THEN** the tab says claude.ai can't reach this address and names `OPENCG__MCP__PUBLIC_URL`

### Requirement: Connection page client in the URL

The connection page's client tabs SHALL be a keyboard-accessible tab list whose selected client is `?client=<id>` in the URL, updated without adding history. An unknown or missing `client` MUST select Claude Code.

#### Scenario: A link to one client

- **WHEN** a user opens `/connect?client=vscode`
- **THEN** the VS Code tab is selected, and choosing the Cursor tab changes the URL to `/connect?client=cursor` without a new history entry

### Requirement: Connection page passes the gates

`/connect` SHALL pass the same checks as every route, with no entry in the accessibility exceptions file: axe (WCAG 2.2 A and AA) in both themes, no layout shift on load, no sideways scrolling at 360 px, and the hydration stress check. Each new component MUST have stories.

#### Scenario: Phone width

- **WHEN** `/connect` is opened at 360 px with the Claude Desktop tab selected
- **THEN** the page doesn't scroll sideways, and long snippets scroll inside their own box

### Requirement: Run history on the ingestion page

`/ingestion` SHALL list runs from `GET /ingestion/runs`, newest first, 50 per page, with an "Older runs" link while `next_before` is not `null` and a "Newest" link when paged back. It SHALL offer a source filter (the configured sources) and a status filter, kept in the URL. It MUST NOT say that run history clears on restart.

#### Scenario: Paging back

- **WHEN** the tenant has 70 runs and an operator opens `/ingestion` and follows "Older runs"
- **THEN** the first view lists the 50 newest runs and the second lists the remaining 20 with no "Older runs" link

#### Scenario: Filtered view is linkable

- **WHEN** an operator filters by source `handbook` and status `failed`
- **THEN** the URL carries `source=handbook&status=failed` and opening it lists only that source's failed runs

#### Scenario: No in-memory notice

- **WHEN** `/ingestion` renders
- **THEN** the page doesn't say run history is in-memory or clears on restart

### Requirement: Interrupted runs are shown

A run with `status = interrupted` SHALL render with its own status badge, distinct from `failed`, and its `error` as the badge's tooltip. `IngestionRunRow` MUST keep a `*.stories.tsx` neighbour with an `Interrupted` story.

#### Scenario: Interrupted run row

- **WHEN** the history contains a run with `status = "interrupted"` and an `error`
- **THEN** its row shows an `interrupted` badge with the error as the tooltip

### Requirement: Sandbox model picker

The Chat page and the Agent page SHALL each load the caller's models through the same route handler under `src/app/api/proxy/sandbox/` and SHALL show the same shared model picker (beside the question box on Chat, in the run form on Agent), preselecting the tenant default when it is available, otherwise the first available model, and showing unavailable models disabled with their reason. The picker MUST be a shared component in `src/components/` with a `*.stories.tsx` neighbour.

#### Scenario: Unavailable model

- **WHEN** one of the caller's models is unavailable
- **THEN** its option is disabled and shows the reason

#### Scenario: Default model unavailable

- **WHEN** the tenant default is unavailable and a second model is available
- **THEN** the picker preselects the second model

### Requirement: Sandbox model per question

The Chat page SHALL send the chosen model with each question, and the Agent page with each run, keep the choice only in the tab's state, and show the answering model's label on each answer and agent report. With exactly one model it SHALL show that model's label instead of a picker.

#### Scenario: Choosing a model

- **WHEN** `bob` selects a non-default model and asks a question
- **THEN** the request carries that model's ID and the answer's header shows its label

#### Scenario: Choosing a model on the Agent page

- **WHEN** `bob` selects a non-default model in the agent run form and starts a run
- **THEN** the request carries that model's ID and the report's header shows its label

#### Scenario: One model

- **WHEN** exactly one model is offered to the caller
- **THEN** the page shows its label as text and no select control

### Requirement: Model picker coverage

The model picker SHALL have stories for one model, several models, and an unavailable model, SHALL pass the Storybook accessibility gate in both themes, and SHALL be used by both pages without a second implementation, and SHALL be exercised by e2e tests that asks a question on a non-default model, and by one that starts an agent run on a non-default model.

#### Scenario: e2e on a second model

- **WHEN** the e2e suite runs against a stack whose chat stub serves two model names
- **THEN** a question asked on the non-default model shows that model's label on its answer
