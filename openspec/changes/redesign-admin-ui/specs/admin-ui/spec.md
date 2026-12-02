## ADDED Requirements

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

#### Scenario: Opening is instant and offline

- **WHEN** the palette is opened and a query is typed
- **THEN** no request of any kind leaves the browser, including document, script and prefetch requests for the pages its commands lead to

#### Scenario: The shortcut works inside a text field

- **WHEN** focus is in the vector search field and the user presses `⌘K` or `Ctrl+K`
- **THEN** the palette opens

### Requirement: Every primary action is in the command palette

The palette SHALL offer, from one command registry: go to each of the six pages and to Help and status, search vectors for the typed text, find a concept by the typed text, start a git ingestion run, switch theme to light, dark or system, collapse or expand the sidebar, show keyboard shortcuts, and sign out in `oidc` mode. Page actions such as tombstone, promote and merge are added by the follow-up page redesigns.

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

### Requirement: Documented keyboard shortcuts

The admin UI SHALL provide these shortcuts: `G` then `O`, `G`, `V`, `E`, `Q`, `I` or `H` to go to Overview, Graph, Vectors, Entities, Queries, Ingestion or Help; `/` to focus the page's search field; `[` to collapse or expand the sidebar; `?` to open a shortcuts dialog; and `Esc` to close the open overlay. The dialog, the help page, palette hints and `docs/ADMIN_UI.md` MUST list the same shortcuts.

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

#### Scenario: Documentation matches the shortcut map

- **WHEN** the shortcut documentation unit test runs
- **THEN** the keyboard shortcut table in `docs/ADMIN_UI.md` lists exactly the shortcuts in the shortcut map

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

#### Scenario: Each overview card loads on its own

- **WHEN** the entity read is slow and the other reads are fast
- **THEN** the other overview cards render their data while the entity card still shows its skeleton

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

The e2e suite SHALL run axe (WCAG 2.2 A and AA) in both themes on every route, the help page, an error state, a not-found page, and the open palette, user menu and shortcuts dialog. It MUST fail on any `serious` or `critical` violation, except page-body violations on routes awaiting a redesign listed in a checked-in exceptions file naming route, rule, element and roadmap item.

#### Scenario: Every route passes axe in both themes

- **WHEN** `make e2e` runs the accessibility spec
- **THEN** no route in either theme has a `serious` or `critical` axe violation that is not listed in the exceptions file

#### Scenario: Shell, overview and help have no exceptions

- **WHEN** the exceptions file is read
- **THEN** it lists no entry for `/` or `/help`, the error or not-found states, the shortcuts dialog, or any element of the sidebar, user menu, palette, banner or page header

#### Scenario: Open surfaces are checked

- **WHEN** the accessibility spec opens the palette with a typed query, the user menu and the shortcuts dialog in each theme
- **THEN** axe reports no `serious` or `critical` violation in any of them

#### Scenario: The error state is checked through a test-only route

- **WHEN** the e2e suite opens `/e2e-fault` on a stack started with the e2e overlay
- **THEN** the error state renders inside the shell and axe reports no `serious` or `critical` violation
- **AND** `/e2e-fault` answers with the not-found page unless `OPENCG__ADMIN_UI__TEST_ROUTES` is `1` and `OPENCG__ENVIRONMENT` is `dev` or `test`, so an unset environment, `staging` and `production` all answer 404

#### Scenario: Exceptions only shrink

- **WHEN** a listed exception no longer occurs on its route
- **THEN** the accessibility spec fails until the entry is removed from the file

#### Scenario: A violation fails the build

- **WHEN** a change adds an icon-only button without an accessible name
- **THEN** the accessibility spec fails naming the rule, route, theme and element

#### Scenario: Form fields on unredesigned pages are labelled

- **WHEN** axe checks `/vectors`, `/entities` and `/graph?tab=concepts`
- **THEN** the vector query, `top_k`, entity filter, freshness select and concept search fields each have an accessible name

### Requirement: Help and status page

The admin UI SHALL serve `/help`, which works without internet access and shows whether the pipeline and ingestion services are answering, how to connect an AI tool over MCP (with the MCP server URL when `OPENCG__MCP__PUBLIC_URL` is set), and every keyboard shortcut. In-app guidance MUST link to this page rather than to repository documents the admin UI cannot serve.

#### Scenario: Service status

- **WHEN** ingestion is stopped and a user opens `/help`
- **THEN** the pipeline shows as answering and ingestion as not answering

#### Scenario: MCP connection details

- **WHEN** `OPENCG__MCP__PUBLIC_URL` is `http://localhost:8181` or `http://localhost:8181/` and a user opens `/help#connect`
- **THEN** the page shows `http://localhost:8181/mcp`, the Streamable HTTP endpoint, with a copy control and steps for Claude Code, Claude Desktop and Cursor
- **AND** when the setting is unset, the page says where to find the URL instead

#### Scenario: Guidance links stay inside the app

- **WHEN** the error state, the not-found state and the getting-started checklist render
- **THEN** their guidance links point to `/help` or other admin UI routes, and any link to hosted documentation is marked as external

### Requirement: Storybook coverage for the shell

Every new shell and page-frame component SHALL have a `*.stories.tsx` neighbour with stories for each state it supports: default, collapsed, signed in, local mode, empty, loading and error, as they apply. Each story MUST render in both themes through the theme toolbar.

#### Scenario: Shell stories build

- **WHEN** `pnpm --filter @opencg/admin-ui build-storybook` runs
- **THEN** stories exist for the app shell, the sidebar, user menu, theme menu, command palette, shortcuts dialog, keyboard key label, page header, empty state, error state, page skeleton, mode banner, service status, getting-started checklist and the token foundations
- **AND** the build exits 0

## MODIFIED Requirements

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
- **THEN** the overview chart and the map's nodes, edges and labels redraw with the dark theme's token colours without a reload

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

The admin UI SHALL present a persistent left sidebar with the openCG logo and name, a control that opens the command palette, navigation links in the order **Overview, Graph, Vectors, Entities, Queries, Ingestion**, each with a lucide icon, an active-route highlight and a shortcut hint, and the user menu. The sidebar SHALL collapse to an icon rail on request and become a drawer on narrow viewports.

#### Scenario: Navigation links appear in the defined order

- **WHEN** the sidebar renders
- **THEN** its navigation links appear top-to-bottom as Overview, Graph, Vectors, Entities, Queries, Ingestion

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

### Requirement: Overview dashboard at /

The admin UI home page SHALL be an overview dashboard composed only from existing pipeline read endpoints (no new API surface): stat cards for entity total, queries in the last 100 audits, candidate relationships and supported of configured connectors, each linking to its page; a Tremor chart of recent query activity; top sources; recent queries; and recent ingestion runs. Each card MUST load and fail on its own, and each endpoint MUST be read at most once per page load.

#### Scenario: Dashboard renders from existing endpoints

- **WHEN** an operator opens `/` with the stack running
- **THEN** the page issues reads only to existing endpoints (audit, entities, graph edges, ingestion connectors and runs) via the existing proxy pattern
- **AND** stat cards, the activity chart, top sources, recent queries and recent runs render with live values

#### Scenario: Dashboard degrades gracefully

- **WHEN** one of the underlying reads fails, by a refused connection or by an error status such as `502` from a stopped ingestion service
- **THEN** the affected card renders an error state naming the service it could not reach, not an empty or zero value
- **AND** the remaining cards render normally

#### Scenario: Sign-in and permission interrupts still apply

- **WHEN** an overview read gets `401` in `oidc` mode
- **THEN** the browser is sent to sign in and returns to `/`, as on other pages
- **AND** when a read gets `403`, the permission-denied page renders instead of a card error

#### Scenario: Labels say what is counted

- **WHEN** the overview renders
- **THEN** the query card is labelled as covering the last 100 audited queries, the connector card reads "<supported> of <configured>", and top sources says it counts the latest 200 entities

#### Scenario: Getting started on an empty stack

- **WHEN** the catalogue has no entities and no audit rows
- **THEN** the overview shows a two-step getting-started checklist: "Ingest a repository" (linking to the Run-now form) and "Connect an AI tool and ask it a question" (linking to `/help#connect`), plus an untracked suggestion to try a vector search, and no `make` command in its text
- **AND** the first step shows as done once an entity exists
- **AND** the checklist occupies the activity chart's card, at the same size and place, so it moves nothing above or below it

#### Scenario: Checklist leaves once an AI tool has asked a question

- **WHEN** at least one audit row exists, as on the seeded e2e stack
- **THEN** the overview shows no getting-started checklist, and the activity chart is in its place

#### Scenario: A failed entity read doesn't hold up the query panels

- **WHEN** the `/entities` read fails or is slow and `/audit/recent` succeeds
- **THEN** the activity slot, the Queries card and recent queries render their data, and only the Entities card, top sources and the checklist's first-step tick show a loading or error state

#### Scenario: First search without a terminal

- **WHEN** a new user on an empty stack follows the checklist with a reachable fixture repository, in a manual walkthrough recorded in the pull request
- **THEN** they reach a vector search result in four clicks or fewer, plus typing the repository URL and the query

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

### Requirement: Unauthenticated-mode banner

In `none` mode, every page SHALL show a persistent banner stating that the UI is unauthenticated and for local use only, and the admin UI MUST log a startup warning. No sign-out control is shown in this mode. The banner MUST be a single line above the page header reading "Unauthenticated mode — local use only.", with a "Why?" disclosure that names the setting to change and links to the help page, and MUST NOT be dismissible.

#### Scenario: Unauthenticated mode is visible

- **WHEN** the auth mode is `none`
- **THEN** every page shows the unauthenticated-mode banner, and no sign-out control appears in the sidebar, the user menu or the command palette

#### Scenario: One line, full detail on request

- **WHEN** a user in `none` mode opens any route and activates "Why?"
- **THEN** the banner shows the full explanation naming `OPENCG__AUTH__MODE=oidc`, with a link to `/help` and no path into the repository's `docs/`
- **AND** before that it occupies a single line at desktop width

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
