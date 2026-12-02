## 0. Roadmap

- [x] 0.1 Add `redesign-admin-ui` to the Now band of `ROADMAP.md` as `proposed`, with Owner `emphilip`, and add the `ready` follow-ups `redesign-admin-data-pages`, `redesign-admin-graph-and-vectors` and `add-permission-aware-admin-actions` after the benchmark programme items. Verify with `make check-roadmap`
- [ ] 0.2 On the owner's approval, set the item to `in-progress`, and record the answers to design.md's Open Questions (accent colour, logo source, product name) in design.md. Verify with `make check-roadmap`

## 1. Dependencies and font

- [ ] 1.1 Add `cmdk`, `@fontsource-variable/inter` and `@radix-ui/react-tooltip` to `dependencies`, and `@axe-core/playwright` and `@storybook/addon-a11y` (the same 8.6.x as Storybook) to `devDependencies`, pinned exactly after checking advisories. Verify that `pnpm install --frozen-lockfile` succeeds and the `dependency-review` check is green
- [ ] 1.2 Load Inter Variable (Latin and Latin Extended) through `next/font/local` from the fontsource files, with the generated fallback, in `layout.tsx` and `.storybook/preview.tsx`. Verify that `next build` makes no network request for fonts: it builds with the network off

## 2. Design tokens and themes

- [ ] 2.1 Define the semantic tokens in `globals.css` for `:root` and `.dark`: surfaces, text, lines, accent, status, chart, radius, elevation, motion (`0ms` under reduced motion) and type scale. Keep the shadcn names as aliases. Verify that a vitest parses `globals.css` and finds every colour token in both themes
- [ ] 2.2 Map Tailwind colours, radius, shadows, durations and font to the tokens in `tailwind.config.ts`, point Tremor's `tremor.*` and `dark-tremor.*` keys at them, and add the `chart` colour scale, shrinking the `safelist` to it. Verify that the overview chart renders in token colours in both themes (Storybook `BreakdownCard`)
- [ ] 2.3 Add `src/lib/tokens.test.ts` (with a tiny HSL-to-contrast helper) that checks every used token pair against WCAG 2.2 AA in both themes, and tune token values until it passes. Verify that `pnpm --filter @opencg/admin-ui test` is green and that the test fails when a muted-text value is darkened on purpose
- [ ] 2.4 Add the ESLint rule that rejects raw palette classes and hex literals in authored `.tsx` (excluding `src/components/ui/` and stories). Replace the 27 current uses with status tokens: `EntityRow`, `QueryRow`, `ConnectorCard`, `StatCard`, `PermissionDenied`, `UnauthenticatedBanner`, `VectorExplorer`, `RunNowPanel`, `EntityDetailView` and the rest. Verify that `pnpm lint` is green and that the existing vitest suites pass unchanged
- [ ] 2.5 Make the graph map read node, edge, label and ring colours from tokens with `getComputedStyle`, and redraw on theme change. Verify by hand on `/graph` in both themes, and by the unchanged `graph.spec.ts`
- [ ] 2.6 Replace `ThemeToggle` with `ThemeMenu` (Light, Dark, System radio group) with stories for each choice. Update `e2e/navigation.spec.ts`'s theme test to use the menu, and add the "return to system" case. Verify with `make e2e` (navigation spec)
- [ ] 2.7 Add `src/stories/Foundations.mdx`, which renders the tokens from the CSS variables. Verify with `build-storybook`, and flip the theme toolbar

## 3. App shell

- [ ] 3.1 Rebuild `Sidebar`:
  - the openCG mark (white mark on a dark tile until there is an SVG) and name;
  - a "Search or jump to… ⌘K" control;
  - grouped links in today's order, with `aria-current` and shortcut tooltips;
  - a collapse control.

  Keep the link names unchanged. Verify with the updated `Sidebar.stories.tsx` (expanded, collapsed, signed in, local mode) and `Sidebar.test.tsx` (order, `aria-current`)
- [ ] 3.2 Persist the collapsed state in the `opencg_sidebar` cookie, read in `layout.tsx` on the server. Verify that a vitest covers the cookie parse, and that reloading collapsed logs no hydration warning in e2e
- [ ] 3.3 Add `UserMenu`, which replaces the footer's `UserBadge` row and loose buttons: the principal and roles, or "Local mode, not signed in", then the theme, keyboard shortcuts, and Sign out in `oidc` only. Add stories for both modes and a vitest for mode-specific items. Verify that `auth.spec.ts` (sign-out, principal shown) passes in `oidc` mode
- [ ] 3.4 Replace `UnauthenticatedBanner` with `ModeBanner`: one line, the same lead text, a "Why?" disclosure, `role="status"`. Add stories, and update the existing test. Verify that `OPENCG_TEST_AUTH_MODE=none make e2e` passes the banner test
- [ ] 3.5 Add the skip link and `main` landmark target in `layout.tsx`, and a phone top bar (menu, mark, palette button) with the drawer. Verify with a vitest render, and in e2e at 360 px (task 7.3)

## 4. Command palette and keyboard shortcuts

- [ ] 4.1 Add `src/lib/shortcuts.ts` (the map) and the `useShortcuts` hook:
  - sequences with a 1 s window;
  - ignored in fields and during IME composition;
  - `⌘K`/`Ctrl+K` and `Esc` always active;
  - a single-key off switch stored in `localStorage`, with reads wrapped in try/catch.

  Verify with vitest for sequences, field suppression, IME and the off switch
- [ ] 4.2 Add `src/lib/commands.ts`, the registry of every command in design D5, filtered by auth mode. Add a vitest asserting that every nav item and every action in the spec's "Every primary action" requirement has a command, and that `none` mode has no Sign out
- [ ] 4.3 Add `CommandPalette` (`cmdk` in the Radix Dialog), lazily loaded on first open, with groups, hand-off commands from the typed text, shortcut hints and focus return. Add `Kbd`. Write stories (empty query, typed query, `none` mode, `oidc` mode). Verify that `build-storybook` builds and the a11y panel shows no violations
- [ ] 4.4 Add `ShortcutsDialog`, generated from the map, with the single-key toggle, and stories. Verify with vitest that it lists every map entry
- [ ] 4.5 Hand-off targets:
  - `/vectors` reads `q`, fills the field and runs the search once;
  - `/ingestion#run-now` focuses the repository field;
  - the vector query input and the Concepts search get `data-page-search`.

  Verify with e2e that each palette hand-off lands as the spec says
- [ ] 4.6 Add `e2e/keyboard.spec.ts`: open, filter and run the palette; `Esc` restores focus; `⌘K` in a field; each `G` sequence; `/`; `?`; `[`; typing `ge` in a field doesn't navigate; the off switch survives a reload; no network request on palette open. Verify with `make e2e`
- [ ] 4.7 Add a "Keyboard shortcuts and command palette" subsection to the README's Admin UI section with the shortcut table, following `docs/STYLE.md`. Add a vitest that compares that table with the shortcut map. Verify with `make check-docs` and vitest

## 5. Page frame

- [ ] 5.1 Add `PageHeader` (breadcrumbs, one `h1`, description, actions) with stories. Use it on every route with today's heading text, and give `/entities/[id]` an `h1` with the entity title. Set `metadata.title` or `generateMetadata` to "`<title>` · openCG". Verify that `navigation.spec.ts` passes unchanged apart from the entity detail heading, which now checks for an `h1`
- [ ] 5.2 Add `PageSkeleton` variants (stat grid, table, canvas, detail) with stories, and a `loading.tsx` for every route that renders the real header and a skeleton of final height, with shimmer off under reduced motion. Verify by throttling the pipeline locally (header and skeleton appear before the data), and with the CLS gate (7.2)
- [ ] 5.3 Add `ErrorState` and `EmptyState`, each with stories (default, with action, long text). Add the root and segment `error.tsx` (Retry via `reset()`, an operations link, the digest as a reference ID) and `not-found.tsx` (Overview and palette links). Restyle `forbidden.tsx` into the frame. Verify with vitest renders, an e2e for `/entities/does-not-exist`, and, on your own local stack (not the shared one), `docker compose stop pipeline` showing the error state and Retry recovering after a restart, noted in the pull request
- [ ] 5.4 Wrap the existing wide lists (entities, queries, ingestion runs, vocabulary) in horizontally scrolling containers without changing their columns. Verify with the phone-width gate (7.3)

## 6. Overview page

- [ ] 6.1 Split the overview into per-card async server components, each in its own `Suspense` boundary with a skeleton, and catch each read so a failing card shows `ErrorState` naming its service. Verify with vitest: one rejected read renders that card's error and the others' data
- [ ] 6.2 Apply the honest labels and card links (design D8), and add the Recent queries (5) and Recent ingestion runs (3) panels from the existing reads. Verify with an e2e overview spec: the cards link to their pages, and the panels list current-run rows
- [ ] 6.3 Add `GettingStarted`, with step completion from data, links to `/ingestion#run-now`, `/vectors` and the DEMO guide, and no `make` text. Add stories (0, 1, 2 and 3 of 3 done) and vitest for the completion rules. Verify by hand on an empty stack started as a separate compose project, never the shared stack: count the clicks from the overview to the first vector result (four or fewer), and note it in the pull request
- [ ] 6.4 Replace the remaining Tremor `colors={["indigo"]}` with the `chart` scale. Verify with lint and visually in both themes

## 7. Cross-route quality gates (integration)

- [ ] 7.1 Add `e2e/a11y.spec.ts`: axe with `wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa` and `wcag22aa` on all eight routes, in light and dark, failing on `serious` or `critical` and printing the rest. Fix what it finds. Verify with `make e2e` in `oidc` and `none` modes
- [ ] 7.2 Add `e2e/layout.spec.ts`: buffered `layout-shift` observer, excluding input-driven shifts, on all eight routes × both themes × 1440 × 900 and 360 × 740; the cumulative score must be below 0.01 after settling. Fix the shifts it finds. Verify that it is green three runs in a row on CI hardware, or bring the threshold back to the owner (design Risks)
- [ ] 7.3 In the same spec at 360 × 740: no horizontal page scroll on any route, and the drawer opens, navigates and closes. Verify with `make e2e`
- [ ] 7.4 Add a reduced-motion e2e: with `reducedMotion: "reduce"`, the motion tokens are `0ms` and `document.getAnimations()` is empty after the palette and drawer open; with motion allowed, the palette's transition is 200 ms or less. Verify with `make e2e`
- [ ] 7.5 Enable `@storybook/addon-a11y` in `.storybook/main.ts`, and check that every new story shows no violations in both themes. Verify that `pnpm --filter @opencg/admin-ui build-storybook` exits 0 with no new warnings

## 8. Verification

- [ ] 8.1 `pnpm --filter @opencg/admin-ui lint`, `typecheck`, `test` and `build-storybook`, and `next build` all succeed from a clean checkout. Compare first-load JS per route with `main`, and explain any growth over 10% in the pull request
- [ ] 8.2 `make smoke` and `make e2e` pass against a live stack in the default `oidc` test mode and with `OPENCG_TEST_AUTH_MODE=none`
- [ ] 8.3 The full `make hydration-stress` (7 browsers × 30 cycles) exits 0 against the production admin UI image: no hydration or console errors, and no stuck sidebar or row navigations
- [ ] 8.4 `make check-docs`, `make check-roadmap` and `openspec validate redesign-admin-ui --strict` pass
- [ ] 8.5 The owner walks through the shell, palette, shortcuts and overview in both themes and at phone width, and accepts it, or the findings are fixed or moved to a follow-up item

## Workflow follow-up

- Archive this change after `add-identity-and-opa` and `upgrade-admin-ui-next-16` are archived, because their admin-ui requirements must be in the baseline first.
- The pull request that runs `openspec archive redesign-admin-ui` deletes the `redesign-admin-ui` item from `ROADMAP.md`.
- After it ships, `redesign-admin-data-pages`, `redesign-admin-graph-and-vectors` and `add-permission-aware-admin-actions` can start, in any order.
