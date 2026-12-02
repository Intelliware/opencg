## ADDED Requirements

### Requirement: Semantic design tokens for both themes

The admin UI SHALL define semantic design tokens as CSS variables for surfaces, text, borders, focus ring, accent, the status colours `success`, `warning`, `danger` and `info`, and chart series, plus typography, spacing, radius, elevation and motion. Every colour token MUST have a light and a dark value. Storybook MUST include a Foundations page that renders the tokens from the CSS variables.

#### Scenario: Every colour token has both theme values

- **WHEN** `globals.css` is parsed
- **THEN** every colour token defined under `:root` is also defined under `.dark`, and vice versa

#### Scenario: Foundations page shows the live tokens

- **WHEN** a reviewer opens the Foundations page in Storybook and flips the theme toolbar
- **THEN** the colour, type, spacing, radius, elevation and motion samples re-render with the selected theme's values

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

#### Scenario: Escape restores focus

- **WHEN** a user opens the palette from a focused button and presses `Esc`
- **THEN** the palette closes and focus returns to that button

#### Scenario: Opening is instant and offline

- **WHEN** the palette is opened and a query is typed
- **THEN** no request leaves the browser for the palette's commands

#### Scenario: The shortcut works inside a text field

- **WHEN** focus is in the vector search field and the user presses `⌘K` or `Ctrl+K`
- **THEN** the palette opens

### Requirement: Every primary action is in the command palette

Each primary action of the shell and of every page SHALL be a command in the palette, declared in one command registry. In this change those are: go to each of the six pages, search vectors for the typed text, find a concept by the typed text, start a git ingestion run, switch theme to light, dark or system, collapse or expand the sidebar, show keyboard shortcuts, and sign out in `oidc` mode.

#### Scenario: Registry covers navigation and declared actions

- **WHEN** the command registry unit test runs
- **THEN** every sidebar navigation item and every action listed in this requirement has a command
- **AND** the test fails naming any page action declared without a command

#### Scenario: Hand-off commands carry the typed text

- **WHEN** a user types `fee schedule` in the palette and runs "Search vectors for “fee schedule”"
- **THEN** the browser opens `/vectors?q=fee%20schedule` and the vector search runs for that text without another click

#### Scenario: Find a concept by name

- **WHEN** a user types `catalogue` in the palette and runs "Find concept “catalogue”"
- **THEN** the browser opens `/graph?tab=concepts&search=catalogue`

#### Scenario: Start an ingestion run

- **WHEN** a user runs "Start a git ingestion run"
- **THEN** the browser opens `/ingestion` with the repository URL field of the Run-now form focused

#### Scenario: Mode-specific commands

- **WHEN** the auth mode is `none`
- **THEN** the palette lists no "Sign out" command
- **AND** in `oidc` mode it does

### Requirement: Documented keyboard shortcuts

The admin UI SHALL provide these shortcuts: `G` then `O`, `G`, `V`, `E`, `Q` or `I` to go to Overview, Graph, Vectors, Entities, Queries or Ingestion; `/` to focus the page's search field; `[` to collapse or expand the sidebar; `?` to open a shortcuts dialog; and `Esc` to close the open overlay. The dialog, palette hints and README MUST list the same shortcuts.

#### Scenario: Go-to sequence navigates

- **WHEN** a user on `/` with focus outside any field presses `G` and then `E` within one second
- **THEN** the browser navigates to `/entities`

#### Scenario: Slash focuses the page search

- **WHEN** a user on `/vectors` presses `/`
- **THEN** the vector search field is focused and no `/` is typed into it

#### Scenario: Shortcuts dialog lists every shortcut

- **WHEN** a user presses `?`
- **THEN** a dialog lists every shortcut in the shortcut map with its keys and effect

#### Scenario: README matches the shortcut map

- **WHEN** the shortcut documentation unit test runs
- **THEN** the README's keyboard shortcut table lists exactly the shortcuts in the shortcut map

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

- **WHEN** each of `/`, `/graph`, `/vectors`, `/entities`, `/entities/[id]`, `/queries`, `/queries/[id]` and `/ingestion` loads
- **THEN** `main` contains exactly one `h1`, at the same font size on every route

#### Scenario: Detail pages show where you are

- **WHEN** a user opens `/entities/<id>`
- **THEN** the header shows breadcrumbs "Entities › <entity title>", an `h1` with the entity title, and the document title `<entity title> · openCG`

### Requirement: Loading skeletons on every route

Every route SHALL show its page header and a skeleton shaped like its content while its server data loads, starting on the same frame as the navigation. Skeleton blocks MUST reserve the final content's height. Skeleton shimmer MUST stop under `prefers-reduced-motion: reduce`.

#### Scenario: Navigation gives immediate feedback

- **WHEN** a user clicks the Entities link while the pipeline is slow to answer
- **THEN** the Entities page header and a table skeleton appear before the data arrives

#### Scenario: Each overview card loads on its own

- **WHEN** the entity read is slow and the other reads are fast
- **THEN** the other overview cards render their data while the entity card still shows its skeleton

### Requirement: Error and not-found states

An uncaught error while rendering a route SHALL show an error state inside the app shell, with a plain-language title, a Retry action that re-renders the route, a link to service-health guidance and a reference ID matching the server log. An unknown path or missing record MUST show a not-found state in the shell with links to Overview and the command palette.

#### Scenario: Pipeline unreachable

- **WHEN** the pipeline refuses connections and a user opens `/queries`
- **THEN** the sidebar stays usable and the content area shows "Couldn't load this page" with Retry and a reference ID, not the framework's default error page

#### Scenario: Retry recovers

- **WHEN** the pipeline comes back and the user clicks Retry
- **THEN** the page renders its data without a full browser reload

#### Scenario: Unknown entity

- **WHEN** a user opens `/entities/does-not-exist`
- **THEN** the not-found state renders inside the shell with links to Overview and the command palette

### Requirement: No layout shift on load

Pages SHALL load without visible layout shift. The cumulative layout shift score, excluding shifts within 500 ms of user input, MUST stay below 0.01 for every route in both themes at desktop (1440 × 900) and phone (360 × 740) viewports, measured after the page settles.

#### Scenario: Every route stays still while it loads

- **WHEN** the layout e2e test loads each route in each theme at each viewport
- **THEN** the measured cumulative layout shift is below 0.01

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

Transitions and animations SHALL last no more than 200 ms and use the motion tokens. When the user's system asks for reduced motion, every motion token MUST resolve to `0ms` and no element may animate.

#### Scenario: Reduced motion turns animation off

- **WHEN** a route is loaded with `prefers-reduced-motion: reduce` and the palette and drawer are opened
- **THEN** every motion token resolves to `0ms` and no running animations are reported by the browser

#### Scenario: Standard motion is short

- **WHEN** the palette opens with motion allowed
- **THEN** its transition duration is at most 200 ms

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

The e2e suite SHALL run axe with the WCAG 2.2 A and AA rule sets on every route in the light and dark themes and fail on any `serious` or `critical` violation, reporting lesser ones. Storybook MUST include the accessibility addon so authors see violations per story.

#### Scenario: Every route passes axe in both themes

- **WHEN** `make e2e` runs the accessibility spec
- **THEN** no route in either theme has a `serious` or `critical` axe violation

#### Scenario: A violation fails the build

- **WHEN** a change adds an icon-only button without an accessible name
- **THEN** the accessibility spec fails naming the rule, route, theme and element

### Requirement: User menu with identity, mode and preferences

The sidebar footer SHALL hold a user menu showing who is using the UI and how: in `oidc` mode the principal and roles with Sign out; in `none` mode "Local mode, not signed in" with no Sign out. The menu MUST also offer the theme choice and the keyboard shortcuts dialog.

#### Scenario: Signed-in user

- **WHEN** `alice` with roles `admin` and `reader` opens the user menu in `oidc` mode
- **THEN** it shows `alice`, both roles, the theme choice, Keyboard shortcuts and Sign out

#### Scenario: Local mode

- **WHEN** the auth mode is `none` and a user opens the user menu
- **THEN** it shows "Local mode, not signed in" and no Sign out

### Requirement: Compact unauthenticated-mode banner

In `none` mode the unauthenticated-mode banner SHALL be a single line above the page header, reading "Unauthenticated mode — local use only.", with a "Why?" disclosure that holds the full explanation and the setting to change. It MUST appear on every page and MUST NOT be dismissible.

#### Scenario: One line, full detail on request

- **WHEN** a user in `none` mode opens any route and activates "Why?"
- **THEN** the banner shows the full explanation naming `OPENCG__AUTH__MODE=oidc`
- **AND** before that it occupies a single line at desktop width

### Requirement: Storybook coverage for the shell

Every new shell and page-frame component SHALL have a `*.stories.tsx` neighbour with stories for each state it supports: default, collapsed, signed in, local mode, empty, loading and error, as they apply. Each story MUST render in both themes through the theme toolbar.

#### Scenario: Shell stories build

- **WHEN** `pnpm --filter @opencg/admin-ui build-storybook` runs
- **THEN** stories exist for the sidebar, user menu, theme menu, command palette, shortcuts dialog, page header, empty state, error state, page skeleton, mode banner and getting-started checklist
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

- **WHEN** `pnpm --filter @opencg/admin-ui lint` runs on authored code containing `text-emerald-600` or `#10b981`
- **THEN** lint fails naming the file and the class or literal
- **AND** files under `src/components/ui/` and `*.stories.tsx` are not checked by this rule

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

- **WHEN** an operator presses `[` and then reloads the page
- **THEN** the sidebar is still an icon rail, each link keeps its page name as its accessible name and tooltip, and the page logs no hydration warning

#### Scenario: Product identity

- **WHEN** any route renders
- **THEN** the sidebar shows the openCG logo and the name "openCG"

### Requirement: Overview dashboard at /

The admin UI home page SHALL be an overview dashboard composed only from existing pipeline read endpoints (no new API surface): stat cards for entity total, queries in the last 100 audits, candidate relationships and supported of configured connectors, each linking to its page; a Tremor chart of recent query activity; top sources; recent queries; and recent ingestion runs. Each card MUST load and fail on its own.

#### Scenario: Dashboard renders from existing endpoints

- **WHEN** an operator opens `/` with the stack running
- **THEN** the page issues reads only to existing endpoints (audit, entities, graph edges, ingestion connectors and runs) via the existing proxy pattern
- **AND** stat cards, the activity chart, top sources, recent queries and recent runs render with live values

#### Scenario: Dashboard degrades gracefully

- **WHEN** one of the underlying reads fails
- **THEN** the affected card renders an error state naming the service it could not reach
- **AND** the remaining cards render normally

#### Scenario: Labels say what is counted

- **WHEN** the overview renders
- **THEN** the query card is labelled as covering the last 100 audited queries, the connector card reads "<supported> of <configured>", and top sources says it counts the latest 200 entities

#### Scenario: Getting started on an empty stack

- **WHEN** the catalogue has no entities and no audit rows
- **THEN** the overview shows a getting-started checklist with "Ingest a repository" (linking to the Run-now form), "Search the catalogue" (linking to `/vectors`) and "Connect an AI tool" (linking to the demo guide), and no `make` command in its text
- **AND** each step shows as done once its data exists

#### Scenario: First search without a terminal

- **WHEN** a new user on an empty stack follows the checklist with a reachable fixture repository
- **THEN** they reach a vector search result in four clicks or fewer, plus typing the repository URL and the query
