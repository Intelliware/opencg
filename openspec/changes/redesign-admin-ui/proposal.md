## Why

Roadmap item `redesign-admin-ui` (Now band), from the owner's request: "make sure the UI for the admin is modern, sleek, and intuitive to use. It should be a delightful experience for anyone that uses it." The owner named Linear as the reference: "Linear UI is a great ui kit to use for the admin interface."

The admin UI works, but it does not feel finished, and a first-time user or an operator runs into these problems (from an audit of `services/admin-ui/` at `7a492c2`):

**A first-time user**

1. **Pages look unrelated.** Overview's title is `text-xl` and Graph's and Entities' are `text-2xl`. Vectors, Queries and Ingestion use a bare `<h1>`, which Tailwind's reset renders as 14 px body text. The entity and query detail pages have no `h1` at all.
2. **Nothing happens on click.** Every page is a dynamic server component with no `loading.tsx`, so a sidebar click shows no feedback until the data arrives. The vendored `Skeleton` primitive is never used.
3. **A stopped service looks like an empty catalogue.** `src/lib/api.ts` turns any non-OK pipeline answer into `[]`, so a failing pipeline shows "No queries yet". A refused connection reaches Next's default "Application error" page, because there is no `error.tsx` or `not-found.tsx`.
4. **Empty states point to the terminal.** The overview and queries pages say `make ingest-git REPO=…`, although the Ingestion page has a Run-now form. A fresh stack's overview is four zeros with no next step.
5. **The product isn't named.** The sidebar shows a generic hexagon icon and "opencg"; the openCG logo is only the favicon.
6. **Jargon without help.** "RIP" badges, "candidate edges", `tokens_in` and an unlabelled `top_k` box.

**An operator**

7. **No keyboard path.** There's no command palette, no shortcuts and no skip link. Sidebar links don't set `aria-current`. Filter chips remove their focus outline, so focus is invisible.
8. **Two colour systems.** 27 lines of authored code use raw palette classes (`text-emerald-600`, `bg-amber-50`…) or hex values (the graph canvas), and Tremor has its own hard-coded indigo palette in `tailwind.config.ts`. The themes drift, and no one has checked contrast.
9. **Role feedback comes after failure.** The sidebar lists raw role names, and a reader only learns that Tombstone or Run now is not allowed by clicking it. The theme toggle has no "system" option once a choice is made.
10. **The overview misleads.** "Recent queries" is the length of a 100-row page, so it never passes 100. "Top sources" counts only the first 200 entities.
11. **The unauthenticated banner** is a four-line amber block at the top of every page in `none` mode.
12. **Narrow screens.** The lists use fixed-pixel grid columns, so they crush or overflow below tablet width.

The work is Size L, so the roadmap splits it into four slices. This change is the first: the design system, app shell, command palette, page frame and overview. The rest are `redesign-admin-data-pages`, `redesign-admin-graph-and-vectors` and `add-permission-aware-admin-actions`.

The item sits in Now but outside the benchmark programme. It changes no retrieval, ingestion or graph behaviour, so it neither blocks the programme nor waits for it. `add-comparison-demo` and `docs/DEMO.md` show audit trails in this UI, so a finished UI also helps the programme's demo.

## What Changes

- **Design tokens.** One set of semantic CSS variables for colour (surfaces, text, borders, accent, and `success`, `warning`, `danger`, `info` status colours), typography, spacing, radius, elevation and motion, in light and dark themes. Tailwind, Tremor and the graph canvas all read them. Raw palette classes and hex colours leave authored code. A Storybook "Foundations" page shows them.
- **Calm, dense look, after Linear.** Neutral surfaces, one accent colour, hairline borders, low elevation, Inter Variable at 13–14 px, quiet motion of 200 ms or less, and none with reduced motion. No Linear logo, name, illustration or screen is copied.
- **App shell.** A slim sidebar with the openCG logo, the six pages in today's order with shortcut hints, a collapse-to-icons control (`[`), and a footer with the user menu. The user menu shows the principal, roles, auth mode, theme (Light, Dark, System), keyboard shortcuts and Sign out. Below 768 px the sidebar becomes a drawer. Add a skip link and `aria-current`.
- **Command palette** (`⌘K` / `Ctrl+K`). Go to any page, switch theme, collapse the sidebar, show shortcuts, sign out, and the hand-off actions: search vectors for the typed text, find a concept by name, and start a git ingestion run. Every primary action of the shell and overview is in it; the follow-up slices add their pages' actions.
- **Keyboard shortcuts.** `G` then a letter goes to a page, `/` focuses the page's search, `?` lists every shortcut, and `Esc` closes. Shortcuts never fire while you type in a field. The `?` dialog and the README list them.
- **One page frame for every route.** A page header with an `h1`, a one-line description, breadcrumbs on detail pages and an actions slot, plus a matching document title ("Entities · openCG"). Each route gets a loading skeleton shaped like the page, an error state with Retry and a reference ID for the logs, and a not-found page. Heading text stays the same, so e2e and `make hydration-stress` keep working. The detail pages gain an `h1`.
- **Compact mode banner.** In `none` mode it is a one-line persistent bar with a "Why?" disclosure. It still appears on every page.
- **Overview rebuilt.**
  - Stat cards link to their pages, are labelled for what they count ("Queries in the last 100 audits"), and load and fail one by one.
  - On an empty stack, a getting-started checklist (ingest a repository, run a search, connect an AI tool) links into the UI and to `docs/DEMO.md`.
  - It still uses only existing pipeline read endpoints.
- **Measurable quality gates:**
  - **Accessibility:** axe-core finds no serious or critical violations on every route in both themes, and the Storybook a11y addon runs on every story.
  - **Contrast:** WCAG 2.2 AA in both themes.
  - **Layout shift:** cumulative layout shift below 0.01 on every route.
  - **Phone width:** no horizontal page scroll at 360 px.
  - **Keyboard:** the shell and palette work with the keyboard alone, and single-key shortcuts can be turned off (WCAG 2.1.4).
- **Dependencies:**
  - `cmdk`, for the palette;
  - `@fontsource-variable/inter`, a self-hosted font with no build-time fetch;
  - `@radix-ui/react-tooltip`, for shortcut and disabled-state hints;
  - dev-only `@axe-core/playwright` and `@storybook/addon-a11y`.

  `design.md` justifies each one and lists the alternatives it rejected.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `admin-ui`:
  - modifies the "Design system and styling conventions", "Dark and light themes with a persistent toggle", "App shell with sidebar navigation" and "Overview dashboard at /" requirements;
  - adds design tokens, contrast, the command palette, keyboard shortcuts, the page frame, loading, error and not-found states, the mode and user display, responsive layout, reduced motion, and the accessibility and layout-stability checks.

  Graph, vector, entity, query and ingestion behaviour is unchanged.

## Impact

- **Code:** all in `services/admin-ui/`.
  - **Changed:** `src/app/globals.css`, `tailwind.config.ts` and `src/app/layout.tsx`. Every route gets a `loading.tsx`, and the app gets `error.tsx`, `not-found.tsx` and `forbidden.tsx` restyled.
  - **Shared components in `src/components/`, each with stories:** `AppShell`, `Sidebar`, `UserMenu`, `ThemeMenu`, `CommandPalette`, `ShortcutsDialog`, `Kbd`, `PageHeader`, `EmptyState`, `ErrorState`, `PageSkeleton`, `ModeBanner` (replacing `UnauthenticatedBanner`), and `GettingStarted`.
  - **Restyled to tokens:** the existing components, with no behaviour change.
  - **Vectors page:** reads a `q` parameter for the palette hand-off.
  - **Pipeline, ingestion, MCP server and wire types:** unchanged.
- **Tests:**
  - new e2e specs for the shell, the palette, shortcuts, accessibility (axe), layout shift and a phone viewport;
  - `navigation.spec.ts` changes from the "Toggle theme" button to the theme menu;
  - vitest for the shortcut and palette logic;
  - Storybook a11y on every story;
  - `make hydration-stress` runs unchanged.
- **Docs:** the README's Admin UI section gains the palette and shortcuts. `docs/STYLE.md` rules apply.
- **Dependencies:** three runtime packages and two dev-only packages (see `design.md`, D2).
- **Roadmap neighbours:**
  - `redesign-admin-data-pages` and `redesign-admin-graph-and-vectors` restyle the remaining page bodies on this system, and register their actions in the palette;
  - `add-permission-aware-admin-actions` adds allowed-action data, and this change leaves room for it in the user menu and the palette;
  - `add-comparison-demo` shows the audit trail in this UI;
  - `add-identity-and-opa` and `upgrade-admin-ui-next-16` have shipped but are not archived. This change keeps their admin-ui requirements (sign-in, the unauthenticated banner, the hydration check) and modifies none of them, so it should be archived after them.
