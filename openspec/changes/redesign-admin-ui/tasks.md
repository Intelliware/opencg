## 0. Roadmap

- [x] 0.1 Add `redesign-admin-ui` to the Now band of `ROADMAP.md` as `proposed`, with Owner `emphilip`, and add the `ready` follow-ups `redesign-admin-data-pages`, `redesign-admin-graph-and-vectors` and `add-permission-aware-admin-actions` after the benchmark programme items. Remove the `top_k` label from `redesign-admin-graph-and-vectors`' Problem, because it lands here. Verify with `make check-roadmap`
- [ ] 0.2 On the owner's approval, set the item to `in-progress`, and record the answers to design.md's Open Questions (brand colour, logo source, product name) in design.md. Verify with `make check-roadmap`

## 1. Dependencies and font

- [ ] 1.1 Add `cmdk`, `@fontsource-variable/inter` and `@radix-ui/react-tooltip` to `dependencies`, and `@axe-core/playwright` and `@storybook/addon-a11y` (the same 8.6.x as Storybook) to `devDependencies`, pinned exactly after checking advisories. Verify that `pnpm install --frozen-lockfile` succeeds and the `dependency-review` check is green
- [ ] 1.2 In `layout.tsx`, load the single Fontsource Latin `wght` `.woff2` through `next/font/local` with `variable: "--font-sans"` and the generated fallback, and point Tailwind's `fontFamily.sans` at `var(--font-sans)`. Verify that `next build` succeeds with the network off and the page's computed font is Inter
- [ ] 1.3 In `.storybook/preview.tsx`, import `@fontsource-variable/inter/wght.css`, set `--font-sans: "Inter Variable"`, and wrap stories in `TooltipProvider` (also added in `layout.tsx`). Verify that `build-storybook` exits 0 and a story renders in Inter

## 2. Design tokens, motion and themes

- [ ] 2.1 Define the semantic tokens in `globals.css` for `:root` and `.dark`: surfaces, text (including `--fg-dimmed`), lines, `--brand*`, status, `chart-1` to `chart-5`, radius, elevation, motion and type scale. Keep the shadcn names with their meanings: `--accent` stays the neutral hover surface, and `--primary` aliases `--brand`. Verify that a vitest parses `globals.css` and finds every colour token in both themes
- [ ] 2.2 Map Tailwind colours, radius, shadows and font to the tokens in `tailwind.config.ts`.
  - Point Tremor's `tremor.*` and `dark-tremor.*` keys at the tokens.
  - Add the flat colours `chart-1` to `chart-5`.
  - Replace the `safelist` with `(bg|text|border|ring|stroke|fill)-chart-[1-5]` and the variants Tremor uses.
  - Pass `colors={["chart-1"]}` in `src/app/page.tsx`, `StatCard.tsx` and `BreakdownCard.stories.tsx`.

  Verify in Storybook that the chart's bars carry `fill-chart-1` and change colour with the theme
- [ ] 2.3 Motion:
  - map Tailwind's `transitionDuration` and `animationDuration` defaults to the motion tokens;
  - change `sheet.tsx`'s `duration-500` and `duration-300` to the base token;
  - check that `dialog.tsx`, `dropdown-menu.tsx` and `skeleton.tsx` resolve to 200 ms or less;
  - add the `@media (prefers-reduced-motion: reduce)` rule (`animation: none !important; transition-duration: 0ms !important`) to `globals.css`.

  Verified by 7.4
- [ ] 2.4 Add `src/lib/tokens.test.ts` (with a small HSL-to-contrast helper) that checks every used token pair against WCAG 2.2 AA in both themes, including `--fg-dimmed` and the neutral `--accent` hover surface behind text. Tune values until it passes. Verify that `pnpm --filter @opencg/admin-ui test` is green, and that the test fails when a muted-text value is darkened on purpose
- [ ] 2.5 Add the ESLint rule from design D3, which checks string `Literal` and `TemplateElement` nodes in authored `.ts` and `.tsx` (excluding `src/components/ui/**`, stories and tests), with a vitest over must-match and must-not-match fixtures (`#run-now`, `#418` in a longer string).
  - Replace every current hit with tokens: `EntityRow`, `QueryRow`, `ConnectorCard`, `StatCard`, `PermissionDenied`, `UnauthenticatedBanner`, `VectorExplorer`, `RunNowPanel`, `EntityDetailView`, `IngestionRunRow`, `ConceptDetail` and `AuditRecordView`.
  - Replace `opacity-55` and `opacity-70` on dimmed rows with `--fg-dimmed`.

  Verify that `pnpm lint` is green and the existing vitest suites pass
- [ ] 2.6 Make the graph map read its node, edge, label and ring colours from tokens with `getComputedStyle`, replacing `COLORS`, and redraw on theme change. When there is an initial focus, reserve the `lg:w-80` detail column from the first render, with a panel skeleton. Verify by hand on `/graph` in both themes, by the unchanged `graph.spec.ts`, and by the layout gate (7.2)
- [ ] 2.7 Add `ThemeMenu` (Light, Dark, System radio group) as a standalone component with stories for each choice. The existing `ThemeToggle` stays in the sidebar until 3.3 replaces it. Verify with `build-storybook` and a vitest that each choice calls `setTheme`
- [ ] 2.8 Add `src/components/Foundations.stories.tsx` (title "Foundations/Tokens"), rendering the swatches and scales from the CSS variables through the existing `WithTheme` decorator. Verify that it appears in `build-storybook` and re-renders when you flip the theme toolbar

## 3. App shell

- [ ] 3.1 Copy `docs/assets/opencg-mark-white.png` to `public/brand/`, and exempt `brand/` in `src/proxy.ts`'s matcher. Verify with a new `proxy.test.ts` case that `/brand/opencg-mark-white.png` passes without a session
- [ ] 3.2 Rebuild `Sidebar`:
  - the mark on a dark tile and "openCG";
  - the "Search or jump to… ⌘K" control;
  - grouped links in today's order, with `aria-current` and shortcut tooltips;
  - a collapse control.

  Keep the link names unchanged. Verify with `Sidebar.stories.tsx` (expanded, collapsed, signed in, local mode) and `Sidebar.test.tsx` (order and `aria-current`)
- [ ] 3.3 Persist the collapsed state in the `opencg_sidebar` cookie, read in `layout.tsx` on the server. Verify with a vitest of the cookie parse, and that a collapsed reload logs no hydration warning in e2e (4.7)
- [ ] 3.4 Add `UserMenu` (design D4):
  - **Trigger:** "Signed in as <principal>" in `oidc` mode, or "Local mode, not signed in".
  - **Items:** principal and roles, `ThemeMenu`, Keyboard shortcuts, Help and status, and Sign out (`oidc` only), which calls `requestSubmit()` on a single hidden `<form id="signout-form" method="post" action="/api/auth/signout">` rendered by the shell.
  - Remove `ThemeToggle`.
  - Write stories for both modes.

  Verify with vitest for the mode-specific items and the form `action`
- [ ] 3.5 Update the tests for the user menu:
  - `Sidebar.test.tsx` opens the menu before asserting Sign out and the form;
  - `e2e/auth.spec.ts:57` opens the user menu, then chooses Sign out;
  - `auth.spec.ts:134` opens the menu in `none` mode and asserts that there is no Sign out;
  - `navigation.spec.ts`'s theme test uses the menu and adds the "return to system" case.

  Verify that `make e2e` passes in `oidc` mode and with `OPENCG_TEST_AUTH_MODE=none`
- [ ] 3.6 Replace `UnauthenticatedBanner` with `ModeBanner`: one line, the same lead text, a "Why?" disclosure, `role="status"`. Add stories, and update its test. Verify that the `none`-mode banner e2e passes
- [ ] 3.7 Add the skip link and `main` focus target in `layout.tsx`, and the phone top bar (menu, mark, palette button) with the drawer. Verify with a vitest render and the phone gate (7.3)

## 4. Command palette and keyboard shortcuts

- [ ] 4.1 Add `src/lib/shortcuts.ts` (the map, including `G H`) and the `useShortcuts` hook:
  - sequences with a 1 s window;
  - ignored in fields and during IME composition;
  - `⌘K`/`Ctrl+K` and `Esc` always active;
  - a single-key off switch stored in `localStorage`, with reads wrapped in try/catch.

  Verify with vitest for sequences, field suppression, IME and the off switch
- [ ] 4.2 Add the `data-platform` inline script to `layout.tsx`, and `Kbd`, which renders both modifier labels in equal-width boxes and shows one through CSS. Add `Kbd` stories for both platforms. Verify with a vitest that the server render is identical whatever the platform
- [ ] 4.3 Add `src/lib/commands.ts`, the registry of every command in design D5, filtered by auth mode. Add a vitest asserting that every nav item, Help, and every action in the spec's "Every primary action" requirement has a command, and that `none` mode has no Sign out
- [ ] 4.4 Add `CommandPalette` (`cmdk` in the Radix Dialog), lazily loaded on first open, with groups, hand-off commands from the typed text, `Kbd` hints and focus return. Sign out submits `#signout-form`. Write stories (empty query, typed query, `none` mode, `oidc` mode). Verify that `build-storybook` builds and the a11y panel shows no violations
- [ ] 4.5 Add `ShortcutsDialog`, generated from the map, with the single-key toggle, and stories. Verify with vitest that it lists every map entry
- [ ] 4.6 Hand-off targets:
  - `/vectors` reads `q`, fills the field and runs the search once;
  - `/ingestion#run-now` focuses the repository field;
  - `data-page-search` goes on the vector query input, the map's `ConceptSearch` input and the Concepts tab's search.

  Verified by 4.7
- [ ] 4.7 Add `e2e/keyboard.spec.ts`, verified with `make e2e`. It checks:
  - **the palette:** open, filter and run; `Esc` restores focus; `⌘K` works in a field; no network request when it opens; each hand-off lands as the spec says; Sign out from the palette (`oidc`);
  - **shortcuts:** each `G` sequence, including `G H`; `/` on `/vectors` and on `/graph` (map tab); `?`; `[`, with a collapsed reload and no hydration warning;
  - **safety:** typing `ge` in a field doesn't navigate; the off switch survives a reload.

## 5. Page frame and help page

- [ ] 5.1 Add `PageHeader` (breadcrumbs, one `h1`, description, actions) with stories.
  - Use it on every route with today's heading text, and set `metadata.title` or `generateMetadata` to "`<title>` · openCG".
  - **Detail pages** (design D7):
    - `AuditRecordView` drops its `h2`, and its outcome badge moves to the header's actions;
    - `EntityDetail` drops its `h2` title, shows `source_uri` as the description only when it differs from the title, and moves the tombstone badge to the actions;
    - both promote their section `h3`s to `h2`;
    - add a `showTitle` prop, defaulting to `true`, for standalone use.
  - Update `navigation.spec.ts` (the entity detail check finds the `h1`), `queries.spec.ts:33,70` (still one "Audit #N" heading), and `EntityDetail.test.tsx` and `AuditRecordView.test.tsx`.

  Verify with vitest and `make e2e`
- [ ] 5.2 Add `PageSkeleton` variants (table, canvas, detail, header placeholder) with stories, and a `loading.tsx` in each route segment: `graph`, `vectors`, `entities`, `entities/[id]`, `queries`, `queries/[id]`, `ingestion` and `help`. **Don't add a root `src/app/loading.tsx`.** List pages render their real header; `[id]` segments render the static breadcrumb parent and an `h1`-height title placeholder. Shimmer is off under reduced motion. Verify by throttling the pipeline on your own stack (header or placeholder, then skeleton, before the data), and with the layout gate (7.2)
- [ ] 5.3 Add `ErrorState` and `EmptyState`, each with stories (default, with action, long text).
  - Add the root and segment `error.tsx`. Retry runs `startTransition(() => { router.refresh(); reset(); })`. "Check service status" links to `/help`. The reference ID is `error.digest`, or a generated ID logged with the error to the console.
  - Add `not-found.tsx` (Overview, Help and palette links), and restyle `forbidden.tsx` into the frame.

  Verify with vitest renders (with and without a digest), an e2e for `/entities/does-not-exist`, and this check on your own local stack, never the shared one: `docker compose stop pipeline` shows the error state, and Retry recovers after a restart without a reload. Note the result in the pull request
- [ ] 5.4 Add `/help` (design D9a) with `ServiceStatus`, the `#connect` section and the shortcut list, plus stories for `ServiceStatus` (answering, not answering, unknown). Pass `OPENCG__MCP__PUBLIC_URL` to the admin UI in `infra/compose/docker-compose.yml`. Verify with an e2e that `/help` renders both services' status and the MCP URL when it is set, and with a vitest of the unset case
- [ ] 5.5 Small fixes on the pages this slice doesn't redesign (design D10):
  - labels for the vector query and `top_k`, the entity filters and freshness select, and the Concepts search;
  - 24 × 24 px or larger close buttons in `dialog.tsx` and `sheet.tsx`;
  - a visible focus ring on `FilterChipBar`;
  - overflow containment for `AuditRecordView`'s grid, `CandidateEdgeRow`, the graph tab bar, the vocabulary form, the `VectorExplorer` form and metadata line, and the wide entity, query, ingestion-run and vocabulary lists.

  Verify with the gates in 7.1 and 7.3
- [ ] 5.6 Checkpoint: run the full `make hydration-stress` (7 × 30) against the production image now that the frame and segment `loading.tsx` files exist. If a segment reproduces a stuck navigation, remove that segment's `loading.tsx` and record it in design.md's Risks. Verify that it exits 0, and attach the JSON summary to the pull request

## 6. Overview page

- [ ] 6.1 Add `src/lib/overview-reads.ts`:
  - `cache()`-wrapped helpers that return `{ ok: true, data } | { ok: false, service, status }`, mapping non-OK statuses and refused connections to `ok: false`;
  - reads still go through `pageRead()`, and any `catch` calls `unstable_rethrow(error)` first.

  Split the overview into per-card async server components, each in its own `Suspense` boundary with a skeleton that reserves its final height. Verify with vitest that:
  - a 502 or a refused connection renders only that card's `ErrorState`;
  - a 401 throws the sign-in redirect and a 403 throws `forbidden()`;
  - two cards sharing an endpoint make one request.
- [ ] 6.2 Apply the honest labels and card links (design D8), and add the Recent queries (5) and Recent ingestion runs (3) panels from the shared reads, with a reserved `min-height`. Format timestamps in server components only. Verify with an e2e overview spec: the cards link to their pages, the panels list current-run rows, and there's no hydration warning under `Pacific/Auckland`
- [ ] 6.3 Add `GettingStarted`, with two server-tracked steps (entities > 0; an audit row exists) and an untracked "try a vector search" link. Links go to `/ingestion#run-now`, `/help#connect` and `/vectors`, with no `make` text. Add stories (0, 1 and 2 of 2 done) and vitest for the completion rules. Verify by hand on an empty stack started as a separate compose project, never the shared stack: count the clicks from the overview to the first vector result (four or fewer), and note it in the pull request

## 7. Cross-route quality gates (integration)

- [ ] 7.1 Add `e2e/a11y.spec.ts` and `e2e/a11y-exceptions.ts`. Axe runs with `wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa` and `wcag22aa` on all eight routes, `/help`, an error state and a not-found page, in light and dark.
  - It fails on `serious` or `critical` violations not listed in the exceptions file, and on listed entries that no longer occur.
  - The exceptions file may hold entries only for page bodies on routes owned by `redesign-admin-data-pages` or `redesign-admin-graph-and-vectors`, each with a reason in the pull request.

  Verify with `make e2e` in `oidc` and `none` modes
- [ ] 7.2 Add `e2e/layout.spec.ts`: a buffered `layout-shift` observer, excluding input-driven shifts, on all eight routes and `/help` × both themes × 1440 × 900 and 360 × 740. The cumulative score must be below 0.01 after settling. Fix the shifts it finds. Verify that it is green three runs in a row on CI hardware, or bring the threshold to the owner (design Risks)
- [ ] 7.3 In the same spec at 360 × 740: no horizontal page scroll on any route, and the drawer opens, navigates and closes. Verify with `make e2e`
- [ ] 7.4 Add a reduced-motion e2e: with `reducedMotion: "reduce"`, the motion tokens are `0ms` and `document.getAnimations()` is empty after the palette, drawer and user menu open. With motion allowed, each one's animation or transition is 200 ms or less. Verify with `make e2e`
- [ ] 7.5 Enable `@storybook/addon-a11y` in `.storybook/main.ts`, and check that every new story shows no violations in both themes. Verify that `pnpm --filter @opencg/admin-ui build-storybook` exits 0 with no new warnings

## 8. Documentation

- [ ] 8.1 Add `docs/ADMIN_UI.md`, "Using the admin UI": the pages, the command palette, the full keyboard shortcut table, themes, the help page and the two auth modes, following `docs/STYLE.md`.
  - Add its row to the README's Documentation table.
  - Replace the README's Admin UI closing paragraph with one sentence on `⌘K` / `Ctrl+K` and `?`, and the link.
  - Point the shortcut documentation vitest at `docs/ADMIN_UI.md`.

  Verify with `make check-docs` and vitest

## 9. Verification

- [ ] 9.1 `pnpm --filter @opencg/admin-ui lint`, `typecheck`, `test` and `build-storybook`, and `next build`, all succeed from a clean checkout. Compare first-load JS per route with `main`, and explain any growth over 10% in the pull request
- [ ] 9.2 `make smoke` and `make e2e` pass against a live stack in the default `oidc` test mode and with `OPENCG_TEST_AUTH_MODE=none`
- [ ] 9.3 The full `make hydration-stress` (7 browsers × 30 cycles) exits 0 against the production admin UI image again: no hydration or console errors, and no stuck sidebar or row navigations
- [ ] 9.4 `make check-docs`, `make check-roadmap` and `openspec validate redesign-admin-ui --strict` pass
- [ ] 9.5 The owner walks through the shell, palette, shortcuts, overview and help page in both themes and at phone width, and accepts it, or the findings are fixed or moved to a follow-up item

## Workflow follow-up

- Archive this change after `add-identity-and-opa` and `upgrade-admin-ui-next-16` are archived. This change modifies two of `add-identity-and-opa`'s admin-ui requirements, and `openspec archive` refuses it until they are in the baseline.
- The pull request that runs `openspec archive redesign-admin-ui` deletes the `redesign-admin-ui` item from `ROADMAP.md`.
- After it ships, `redesign-admin-data-pages`, `redesign-admin-graph-and-vectors` and `add-permission-aware-admin-actions` can start, in any order. The two redesign slices empty their routes from `e2e/a11y-exceptions.ts`.
