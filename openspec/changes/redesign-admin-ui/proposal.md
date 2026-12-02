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
8. **Two colour systems.** 30 lines in 17 authored files use raw palette classes (`text-emerald-600`, `bg-amber-50`…) or hex values (the graph canvas), and Tremor has its own hard-coded indigo palette in `tailwind.config.ts`. The themes drift, and no one has checked contrast.
9. **Role feedback comes after failure.** The sidebar lists raw role names, and a reader only learns that Tombstone or Run now is not allowed by clicking it. The theme toggle has no "system" option once a choice is made.
10. **The overview misleads.** "Recent queries" is the length of a 100-row page, so it never passes 100. "Top sources" counts only the first 200 entities.
11. **The unauthenticated banner** is a four-line amber block at the top of every page in `none` mode.
12. **Narrow screens.** The lists use fixed-pixel grid columns, so they crush or overflow below tablet width.

The work is Size L, so the roadmap splits it into four slices. This change is the first: the design system, app shell, command palette, page frame, overview and a help page. The rest are `redesign-admin-data-pages`, `redesign-admin-graph-and-vectors` and `add-permission-aware-admin-actions`.

The item sits in Now but outside the benchmark programme. It changes no retrieval, ingestion or graph behaviour, so it neither blocks the programme nor waits for it. `add-comparison-demo` and `docs/DEMO.md` show audit trails in this UI, so a finished UI also helps the programme's demo.

## What Changes

- **Design tokens.** One set of semantic CSS variables in light and dark themes:
  - colour: surfaces, text, borders, the brand colour (`--brand*`), and the `success`, `warning`, `danger` and `info` status colours;
  - typography, spacing, radius, elevation and motion.

  The shadcn names keep their meaning: `--accent` stays the neutral hover surface. Tailwind, Tremor and the graph canvas read the tokens. Raw palette classes and hex colours leave authored code, enforced by lint. A Storybook "Foundations" story shows the tokens.
- **Calm, dense look, after Linear.** Neutral surfaces, one brand colour, hairline borders, low elevation, Inter Variable at 13–14 px, and quiet motion: enter, exit and interactive transitions of 200 ms or less, a slow 1.6 s loading shimmer (a fast one would flash), and no motion under reduced-motion settings. The vendored primitives' longer animations are shortened to fit. No Linear logo, name, illustration or screen is copied.
- **App shell.** A slim sidebar with the openCG logo, the six pages in today's order with shortcut hints, a collapse-to-icons control (`[`), and a footer user menu. Below 768 px the sidebar becomes a drawer. Add a skip link and `aria-current`.
- **User menu.** Shows the principal, roles and auth mode, the theme (Light, Dark, System), keyboard shortcuts, Help and status, and Sign out.
  - Its trigger keeps the accessible name "Signed in as <principal>".
  - Sign out still posts the existing `/api/auth/signout` form, so the redirect to the identity provider works as today.
- **Command palette** (`⌘K` / `Ctrl+K`):
  - go to any page, Help and status;
  - switch theme, collapse the sidebar, show shortcuts, sign out;
  - the hand-off actions, which carry the typed text: search vectors for it, find a concept by name, and start a git ingestion run.

  Every primary action of the shell and overview is in it. It's imported with the app, so the first `⌘K` makes no network request. The follow-up slices add their pages' actions (tombstone, promote, merge…).
- **Keyboard shortcuts.** `G` then a letter goes to a page, `/` focuses the page's search, `?` lists every shortcut, and `Esc` closes. Single-key shortcuts never fire while you type, and can be turned off. The `?` dialog, the Help page and `docs/ADMIN_UI.md` list them all; the README has a short summary.
- **Help and status page (`/help`).** Everything here works with no internet access, for air-gapped deployments, so the UI links to it instead of to files it can't serve:
  - whether the pipeline and ingestion answer, from existing read endpoints;
  - how to connect an AI tool, with the MCP server URL when it is configured;
  - the full shortcut list.
- **One page frame for every route:**
  - a page header with breadcrumbs on detail pages, one `h1`, a one-line description and an actions slot, and a matching document title ("Entities · openCG");
  - a loading skeleton shaped like the page, including the header on detail pages;
  - an error state whose Retry re-fetches, and a reference ID for the logs;
  - a not-found page.

  Heading text stays the same. On the detail pages, `AuditRecordView` and `EntityDetail` give their title to the header and promote their section headings, so each page keeps one `h1` and no skipped levels.
- **Compact mode banner.** In `none` mode it is a one-line persistent bar with a "Why?" disclosure, still on every page.
- **Overview rebuilt:**
  - Stat cards link to their pages and are labelled for what they count ("Queries · last 100 audited").
  - Each card loads and fails on its own, including when a service answers with an error status. Sign-in and permission redirects still work.
  - Reads are shared, so there are no duplicate requests.
  - On an empty stack, a two-step getting-started checklist (ingest a repository; connect an AI tool and ask it a question) tracks real data and links inside the UI. A vector search is offered but not tracked, because it writes no audit row.
  - The page still uses only existing pipeline read endpoints.
- **Small accessibility and width fixes on pages this slice doesn't redesign,** so the gates below can hold everywhere:
  - labels for the vector, `top_k`, entity filter and concept search fields;
  - close buttons of at least 24 px, and a visible focus ring on filter chips;
  - token colours instead of opacity for dimmed rows;
  - overflow containment for wide grids, tabs, the vector page's status line and forms such as Run now;
  - the queries empty state's `make ingest-git` copy replaced with links to Run now and `/help`.
- **Measurable quality gates:**
  - **Accessibility:** axe finds no serious or critical violations in either theme. The gate is strict on the shell, the overview, `/help`, the error and not-found pages, and the open palette, user menu and shortcuts dialog. The error state is reached through a test-only route that only the e2e overlay switches on. Elsewhere, a page-body violation that needs a redesign may be listed in a checked-in exceptions file naming its route, rule and follow-up roadmap item. That file may only shrink, and each follow-up slice must empty its routes.
  - **Contrast:** WCAG 2.2 AA in both themes.
  - **Layout shift:** a target of a cumulative score below 0.01 on every route, reported per route. The build fails at 0.1, the Core Web Vitals "good" limit, so CI jitter that no user would see doesn't block merges.
  - **Phone width:** no horizontal page scroll at 360 px on every route.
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
  - modifies "Existing pages and components restyled without behavioural change", narrowing it to the endpoints and URL parameters that stay fixed, and naming the tests this slice may change;
  - modifies "Sign-out and signed-in user display" and "Unauthenticated-mode banner", from the in-flight `add-identity-and-opa`, and "End-to-end browser test suite" (adding `/help`), as `upgrade-admin-ui-next-16` left it. So this change is archived after both (OpenSpec refuses the archive otherwise), and the roadmap item depends on them;
  - adds:
    - design tokens and contrast;
    - the command palette and keyboard shortcuts;
    - the page frame, and the loading, error and not-found states;
    - the help page;
    - responsive layout and reduced motion;
    - the accessibility and layout-stability checks.

  Graph, vector, entity, query and ingestion behaviour is unchanged.

## Impact

- **Code:** in `services/admin-ui/`, plus one compose line.
  - **Changed:** `src/app/globals.css`, `tailwind.config.ts`, `src/app/layout.tsx` and `src/proxy.ts` (it serves the logo without a session).
    - Each route segment gets a `loading.tsx`. There's no root `src/app/loading.tsx`; see the design's Risks.
    - The app gets `error.tsx`, `not-found.tsx` and a restyled `forbidden.tsx`.
    - `src/lib/api.ts` gains shared, status-reporting read helpers for the overview.
  - **Vendored primitives:** `src/components/ui/` gets motion and target-size fixes (sheet, dialog, dropdown menu, skeleton).
  - **New shared components in `src/components/`, each with stories:** `AppShell` (the client shell that owns the collapsed state and content offset), `Sidebar` (rebuilt), `UserMenu` (with `UserBadge` as its trigger), `ThemeMenu`, `CommandPalette`, `ShortcutsDialog`, `Kbd`, `PageHeader`, `EmptyState`, `ErrorState`, `PageSkeleton`, `ModeBanner` (replacing `UnauthenticatedBanner`), `GettingStarted` and `ServiceStatus`.
  - **Restyled to tokens,** with the small fixes above and no behaviour change: the existing components, including `AuditRecordView` and `EntityDetail` (heading levels).
  - **New `/help` route.** The vectors page reads a `q` parameter and runs that first search on the server. "Start a git ingestion run" focuses the repository field, whether you come from another page or are already on `/ingestion`.
  - **Configuration:**
    - `infra/compose/docker-compose.yml` passes the admin UI the MCP server's own defaulted `OPENCG__MCP__PUBLIC_URL`;
    - `infra/compose/docker-compose.e2e.yml` sets `OPENCG__ADMIN_UI__TEST_ROUTES=1`, which switches on a test-only `/e2e-fault` route. Outside that overlay, and in production, it answers 404.
  - **Pipeline, ingestion, MCP server and wire types:** unchanged.
- **Tests:**
  - **New e2e specs:** the shell, the palette, shortcuts, accessibility (axe), layout shift, a phone viewport and `/help`.
  - **Updated:**
    - `navigation.spec.ts` uses the theme menu;
    - `auth.spec.ts` and `Sidebar.test.tsx` open the user menu before checking for Sign out, in both modes. `auth.spec.ts` and `global-setup.ts` find the user by the menu button's "Signed in as <principal>" label, which moves there from `UserBadge`'s `div` (`UserBadge.test.tsx` follows);
    - `scripts/hydration-stress.cjs` adds `/help` and runs half its browsers with the sidebar collapsed;
    - `navigation.spec.ts`, `queries.spec.ts` and `EntityDetail.test.tsx` expect the detail pages' new heading levels.
  - **vitest:** the shortcut, palette, token, overview-read and lint-rule logic.
  - **Storybook:** a11y on every story.
  - **`make hydration-stress`:** runs after the page frame lands and again at the end.
- **Docs:** a new `docs/ADMIN_UI.md` (pages, palette, shortcuts, themes, help page), with a row in the README's Documentation table. The README's Admin UI section gets a short summary and the link. `AGENTS.md` and its three mirrors list `/help` among the admin UI pages. `docs/STYLE.md` rules apply.
- **Dependencies:** three runtime packages and two dev-only packages (see `design.md`, D2).
- **Roadmap neighbours:**
  - `redesign-admin-data-pages` and `redesign-admin-graph-and-vectors` restyle the remaining page bodies on this system, register their actions in the palette, and empty their routes from the accessibility exceptions file. This change edits both items:
    - the `top_k` label now lands here;
    - the plain-language copy for the "RIP" badge goes to `redesign-admin-data-pages`;
    - the copy for `tokens_in` and "candidate edges" goes to `redesign-admin-graph-and-vectors`;
  - `add-permission-aware-admin-actions` adds allowed-action data, and this change leaves room for it in the user menu and the palette;
  - `add-comparison-demo` shows the audit trail in this UI;
  - `add-identity-and-opa` and `upgrade-admin-ui-next-16` have shipped but are not archived. This change modifies two of `add-identity-and-opa`'s admin-ui requirements (above), keeps its sign-in and permission behaviour, and keeps `upgrade-admin-ui-next-16`'s hydration check, so it is archived after both.
