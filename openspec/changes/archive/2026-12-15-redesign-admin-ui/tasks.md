## 0. Roadmap

- [x] 0.1 Add `redesign-admin-ui` to the Now band of `ROADMAP.md` as `proposed`, with Owner `emphilip`, and add the `ready` follow-ups `redesign-admin-data-pages`, `redesign-admin-graph-and-vectors` and `add-permission-aware-admin-actions` after the benchmark programme items. Remove the `top_k` label from `redesign-admin-graph-and-vectors`' Problem, because it lands here. Give that item the `tokens_in` and "candidate edges" copy, and give `redesign-admin-data-pages` the "RIP" badge copy. Set the item's `Depends on` to `add-identity-and-opa, upgrade-admin-ui-next-16`. Verify with `make check-roadmap`
- [x] 0.2 On the owner's approval (2026-12-02), set the item to `in-progress`, and record the owner's decisions (brand colour, logo, references, density, layout-shift gate, slice size) in design.md. Verify with `make check-roadmap`
- [x] 0.3 Split the overview rebuild into a new `ready` roadmap item, `redesign-admin-overview` (owner decision 6), and remove it from this change's proposal, design, spec delta and tasks. Set this item's Size to M and narrow its Scope. Verify with `make check-roadmap` and `openspec validate redesign-admin-ui --strict`

## 1. Dependencies and font

- [x] 1.1 Add `cmdk`, `@fontsource-variable/inter` and `@radix-ui/react-tooltip` to `dependencies`, and `@axe-core/playwright` and `@storybook/addon-a11y` (the same 8.6.x as Storybook) to `devDependencies`, pinned exactly after checking advisories. Verify that `pnpm install --frozen-lockfile` succeeds and the `dependency-review` check is green
- [x] 1.2 In `layout.tsx`, load the single Fontsource Latin `wght` `.woff2` through `next/font/local` with `weight: "100 900"`, `variable: "--font-sans"` and the generated fallback. Put `inter.variable` on `<html>`, and point Tailwind's `fontFamily.sans` at `var(--font-sans)`. Verify that:
  - `next build` (Turbopack) resolves the relative, pnpm-symlinked `src` path, or else switch to the `src/fonts/` copy in design D2;
  - it builds with the network off;
  - the emitted `@font-face` has a `font-weight: 100 900` range;
  - the page's computed font is Inter.
- [x] 1.3 In `.storybook/preview.tsx`, import `@fontsource-variable/inter/wght.css`, set `--font-sans: "Inter Variable"`, and wrap stories in `TooltipProvider` (also added in `layout.tsx`). Verify that `build-storybook` exits 0 and a story renders in Inter

## 2. Design tokens, motion and themes

- [x] 2.1 Define the semantic tokens in `globals.css` for `:root` and `.dark`: surfaces, text (including `--fg-dimmed`), spacing (`--space-1` to `--space-8` on a 4 px base, mapped to Tailwind's spacing scale), lines, `--brand*`, status, `chart-1` to `chart-5`, radius, elevation, motion and type scale. Keep the shadcn names with their meanings: `--accent` stays the neutral hover surface, and `--primary` aliases `--brand`. Verify that a vitest parses `globals.css` and finds every colour token in both themes
- [x] 2.2 Map Tailwind colours, radius, shadows and font to the tokens in `tailwind.config.ts`.
  - Point Tremor's `tremor.*` and `dark-tremor.*` keys at the tokens.
  - Add the flat colours `chart-1` to `chart-5`.
  - Replace the `safelist` with `(bg|text|border|ring|stroke|fill)-chart-[1-5]` and the `hover:` and `data-[selected]:` variants Tremor 3.18.7 emits.
  - Pass `colors={["chart-1"]}` in `src/app/page.tsx`, `StatCard.tsx` and `BreakdownCard.stories.tsx`.

  Verify in Storybook that the chart's bars carry `fill-chart-1` and change colour with the theme
- [x] 2.3 Motion (design D3):
  - map Tailwind's `transitionDuration` default and the `duration-*` classes to the motion tokens;
  - change `sheet.tsx`'s `duration-500` and `duration-300`, and `dialog.tsx:41`'s literal `duration-200`, to the tokens;
  - check that the enter and exit animations in `dialog.tsx`, `dropdown-menu.tsx` and `select.tsx:78` resolve to 200 ms or less;
  - give `skeleton.tsx` an `animate-shimmer` keyframe at 1.6 s, replacing `animate-pulse`;
  - add the `@media (prefers-reduced-motion: reduce)` rule (`animation: none !important; transition-duration: 0ms !important`) to `globals.css`.

  Verified by 6.4
- [x] 2.4 Add `src/lib/tokens.test.ts` (with a small HSL-to-contrast helper) that checks every used token pair against WCAG 2.2 AA in both themes, including `--fg-dimmed` and the neutral `--accent` hover surface behind text. Tune values until it passes. Verify that `pnpm --filter @opencg/admin-ui test` is green, and that the test fails when a muted-text value is darkened on purpose
- [x] 2.5 Add the ESLint rule from design D3, which checks string `Literal` and `TemplateElement` nodes in authored `.ts` and `.tsx` (excluding `src/components/ui/**`, stories and tests), with a vitest over must-match and must-not-match fixtures (`#run-now`, `#418` in a longer string).
  - Replace every current hit with tokens: 30 lines in 17 files, all but `GraphExplorer.tsx`'s six handled here: `EntityRow`, `QueryRow`, `ConnectorCard`, `StatCard`, `PermissionDenied`, `UnauthenticatedBanner`, `VectorExplorer`, `RunNowPanel`, `EntityDetailView`, `IngestionRunRow`, `ConceptDetail`, `AuditRecordView`, `EntityDetail.tsx:177`, `CostValue.tsx:11`, `TokenBar.tsx:28` and `ConceptRow.tsx:19-22`. `GraphExplorer.tsx` is in 2.6.
  - Replace `opacity-55` and `opacity-70` on dimmed rows with `--fg-dimmed`.

  Verify that `pnpm lint` is green and the existing vitest suites pass
- [~] 2.6 Make the graph map read its node, edge, label and ring colours from tokens with `getComputedStyle`, replacing `COLORS`, and redraw on theme change. When there is an initial focus, reserve the `lg:w-80` detail column from the first render, with a panel skeleton. Under reduced motion, call `zoomToFit` with a 0 ms duration. Verify by hand on `/graph` in both themes, by the unchanged `graph.spec.ts`, and by the layout gate (6.2)
- [x] 2.7 Add `ThemeMenu` (Light, Dark, System radio group) as a standalone component with stories for each choice. The existing `ThemeToggle` stays in the sidebar until 3.3 replaces it. Verify with `build-storybook` and a vitest that each choice calls `setTheme`
- [x] 2.8 Add `src/components/Foundations.stories.tsx` (title "Foundations/Tokens"), rendering the swatches and scales from the CSS variables through the existing `WithTheme` decorator. Verify that it appears in `build-storybook` and re-renders when you flip the theme toolbar

## 3. App shell

- [x] 3.1 Copy `docs/assets/opencg-mark-white.png` to `public/brand/`, and exempt `brand/` in `src/proxy.ts`'s matcher. Verify with a `proxy.test.ts` case that tests `config.matcher` directly (`proxy()` calls bypass the matcher): `/brand/opencg-mark-white.png` doesn't match, and `/help` and `/e2e-fault` do
- [x] 3.2 Rebuild `Sidebar`:
  - a non-link brand header, with the mark as an `<img>` with explicit `width` and `height` on a dark tile, and "openCG";
  - the "Search or jump to… ⌘K" control;
  - grouped links in today's order, with `aria-current`, and shortcut hints in a tooltip outside the link text;
  - a collapse control shown at 768 px and wider only;
  - the desktop container stays an `<aside>`.

  Keep the link names unchanged. Verify with `Sidebar.stories.tsx` (expanded, collapsed, signed in, local mode) and `Sidebar.test.tsx`: order, `aria-current`, and `getAllByRole("link")` returning exactly the six page names
- [x] 3.3 Add `AppShell` (client), with `AppShell.stories.tsx` (expanded, collapsed, phone, `none`, `oidc`).
  - `layout.tsx` reads the `opencg_sidebar` cookie, the session and the mode, and passes `initialCollapsed`, `user` and `open`.
  - `AppShell` owns the collapsed state and sets the content offset (224 px, 52 px, or 0 below 768 px).
  - It renders the sidebar, the phone top bar and drawer (always labelled), `ModeBanner`, `<main id="main" tabIndex={-1}>` and `#signout-form`. The shortcut handler, palette and shortcuts dialog are mounted in phase 4 (4.4, 4.5), once they exist.
  - Remove `md:ml-56` from `layout.tsx`.

  Verify with:
  - a vitest of the cookie parse and the offsets;
  - an e2e check that a collapsed reload at 1440 px has no gap and no hydration warning;
  - an e2e check that the drawer at 360 px is labelled after a desktop collapse (4.7, 6.3).
- [x] 3.4 Add `UserMenu` (design D4):
  - **Trigger:** a `<button>` with `aria-label="Signed in as <principal>"` in `oidc` mode, or "Local mode, not signed in", whose visible content is `UserBadge`.
    - Remove `aria-label` from `UserBadge`'s `div` (it was an axe `aria-prohibited-attr` violation), and update `UserBadge.test.tsx:9` to assert the visible text.
    - Add `UserBadge`'s `compact` mode (avatar only) for the 52 px rail, with a story.
  - **Items:** principal and roles, `ThemeMenu`, Keyboard shortcuts, Help and status, and Sign out (`oidc` only), which calls `requestSubmit()` on a single hidden `<form id="signout-form" method="post" action="/api/auth/signout">` rendered by the shell.
  - Remove `ThemeToggle`.
  - Write stories for both modes.

  Verify with vitest for the mode-specific items and the form `action`
- [x] 3.5 Update the tests for the user menu: (Done: the tests are updated, and `auth.spec.ts`, `navigation.spec.ts` and `Sidebar.test.tsx` passed in `oidc` mode in CI run 49646261738; the `none`-mode e2e run is carried with 8.2.)
  - `e2e/auth.spec.ts:39,84,103` and `e2e/global-setup.ts:44` keep `getByLabel("Signed in as …")`, now matching only the trigger. Check that each resolves to exactly one element;
  - `Sidebar.test.tsx` opens the menu before asserting Sign out and the form;
  - `e2e/auth.spec.ts:57` opens the user menu, then chooses Sign out;
  - `auth.spec.ts:134` opens the menu in `none` mode and asserts that there is no Sign out;
  - `navigation.spec.ts`'s theme test uses the menu and adds the "return to system" case.

  Verify that `make e2e` passes in `oidc` mode and with `OPENCG_TEST_AUTH_MODE=none`
- [x] 3.6 Replace `UnauthenticatedBanner` with `ModeBanner`: one line, the same lead text, `role="status"`, and a "Why?" disclosure that names `OPENCG__AUTH__MODE=oidc` and links to `/help`, with no `docs/` path. Add stories, and update its test. Verify that the `none`-mode banner e2e passes
- [x] 3.7 Add the skip link as the first focusable element, and fill in the phone top bar (menu, mark, palette button) inside `AppShell`. Verify with a vitest render (the skip link focuses `main`) and the phone gate (6.3)

## 4. Command palette and keyboard shortcuts

- [x] 4.1 Add `src/lib/shortcuts.ts` (the map, including `G H`) and the `useShortcuts` hook:
  - sequences with a 1 s window;
  - ignored in fields and during IME composition;
  - `⌘K`/`Ctrl+K` and `Esc` always active;
  - a single-key off switch stored in `localStorage`, with reads wrapped in try/catch.

  Verify with vitest for sequences, field suppression, IME and the off switch
- [x] 4.2 Add the `data-platform` inline script to `layout.tsx`, and `Kbd`, which renders both modifier labels in equal-width boxes and shows one through CSS. Add `Kbd` stories for both platforms. Verify with a vitest that the server render is identical whatever the platform
- [x] 4.3 Add `src/lib/commands.ts`, the registry of every command in design D5, filtered by auth mode. Add a vitest asserting that every nav item, Help, and every action in the spec's "Every primary action" requirement has a command, and that `none` mode has no Sign out
- [x] 4.4 Add `CommandPalette` (`cmdk` in the Radix Dialog), imported statically and mounted by `AppShell` with its contents unmounted until opened (design D5). Its items navigate with `router.push()`, not `Link`, so nothing is prefetched. After a command, `onCloseAutoFocus` calls `preventDefault()`; `Esc`, outside clicks and its Close button (for touch and screen-reader users) restore focus; "Keyboard shortcuts" hands the palette's opener to the shortcuts dialog. It has groups, hand-off commands from the typed text and `Kbd` hints. Sign out submits `#signout-form`. Write stories (empty query, typed query, `none` mode, `oidc` mode). Verify that `build-storybook` builds and the a11y panel shows no violations
- [x] 4.5 Add `ShortcutsDialog` and mount it and the shortcut handler in `AppShell`. `ShortcutsDialog` is generated from the map and has the single-key toggle, and is capped at the viewport's height and scrolls inside itself; add its stories. The single-key setting is read only after mount (design D6). Verify with vitest that it lists every map entry, and that the off setting survives a simulated reload without a server-rendered difference
- [x] 4.6 Hand-off targets:
  - `vectors/page.tsx` reads `q` and, when present, runs the first search on the server through `vectorSearch` inside `pageRead()`. It turns a 403 into `initialDenied`, leaves a 401 to `pageRead()`, and renders `<VectorExplorer key={crypto.randomUUID()} initialQuery initialHeld initialResult initialError initialDenied />`, with no client effect (design D5). It searches only when `Sec-Fetch-Site` is `same-origin` or `none`; otherwise it fills in the field and says the search hasn't run. A vitest checks one `vectorSearch` call and results in the server output, the held search for `cross-site`, `same-site` and a missing header, and a new key on every render;
  - `RunNowPanel`: `id="run-now"` on its section and `id="run-now-repo-url"` on its input. It focuses the input in a mount effect when `location.hash` is `#run-now`, and the palette command focuses it directly when already on `/ingestion`;
  - `data-page-search` goes on the vector query input, the map's `ConceptSearch` input and the Concepts tab's search.

  Verified by 4.7
- [x] 4.7 Add `e2e/keyboard.spec.ts`, verified with `make e2e`. It checks: (Done: all of `keyboard.spec.ts`, including Sign out from the palette, passed in `oidc` mode in CI run 49646261738; the `none`-mode run is carried with 8.2.)
  - **the palette:** open, filter and run; `Esc` restores focus; `⌘K` works in a field; no network request of any kind (document, script, fetch or prefetch) when it opens and filters; focus isn't returned to the opener after a command; "Start a git ingestion run" focuses the field from another page and from `/ingestion`; two vector hand-offs in a row from `/vectors` each show their own results; a repeated hand-off replaces a search typed in the form since; the palette's Close button closes it and restores focus; "Keyboard shortcuts" from the palette, then `Esc`, returns focus to the sidebar button; each hand-off lands as the spec says; Sign out from the palette (`oidc`);
  - **shortcuts:** each `G` sequence, including `G H`; `/` on `/vectors` and on `/graph` (map tab); `?`; `[`, with a collapsed reload and no hydration warning;
  - **safety:** typing `ge` in a field doesn't navigate; the off switch survives a reload.

  Written; its `make e2e` run is left for phase 8 (8.2), with 3.5's, because the shared stack is in use for the owner's hands-on checks. Every check except Sign out from the palette, which needs `oidc` mode and the identity provider, was run by hand against the production build on a private port with a stub pipeline.

## 5. Page frame and help page

- [x] 5.1 Add `PageHeader` (breadcrumbs, one `h1`, description, actions) with stories.
  - Use it on every route with today's heading text, and set `metadata.title` or `generateMetadata` to "`<title>` · openCG".
  - **Detail pages** (design D7):
    - `AuditRecordView` drops its `h2`, its outcome badge moves to the header's actions, and its four section labels (`div`s at lines 78, 83, 88 and 96) become `h2`s;
    - `EntityDetail` drops its `h2` title and promotes its four `h3`s to `h2`;
    - the entity header's description is "`<source>` · `<classification>`", and the `source_uri` `Pair` stays, so `entities.spec.ts:38,44` are unchanged;
    - the entity `h1` wraps and is clamped to two lines visually;
    - the tombstone badge is rendered by the server page in the header's actions;
    - add a `showTitle` prop, defaulting to `true`, for standalone use;
    - wrap `PageHeader` and the body in a fragment, not a `section`, so `e2e/entities.spec.ts:39`'s Lineage locator still matches one element;
    - wrap `getEntity` and `getAudit` in React's `cache()`, so `generateMetadata` and the page share one read. A vitest checks one fetch per render.
  - Update `navigation.spec.ts` (the entity detail check finds the `h1`), `queries.spec.ts:33,70` (still one "Audit #N" heading), and `EntityDetail.test.tsx` and `AuditRecordView.test.tsx`.

  Verify with vitest and `make e2e`
- [x] 5.2 Add `PageSkeleton` variants (table, canvas, detail, header placeholder) with stories, and a `loading.tsx` in each route segment: `graph`, `vectors`, `entities`, `entities/[id]`, `queries`, `queries/[id]`, `ingestion` and `help`. **Don't add a root `src/app/loading.tsx`.** The overview (`/`) instead renders its `PageHeader` and wraps its existing body in one `<Suspense>` with a skeleton of the current stat row and cards (design D8). List pages render their real header; `[id]` segments render the static breadcrumb parent and a two-line title placeholder. Shimmer is off under reduced motion. Verify by throttling the pipeline on your own stack (header or placeholder, then skeleton, before the data), and with the layout gate (6.2)
- [x] 5.3 Add `ErrorState` and `EmptyState`, each with stories (default, with action, long text).
  - Add one root `src/app/error.tsx` (no per-segment copies: no route has its own layout). Retry runs `startTransition(() => { router.refresh(); reset(); })`. "Check service status" links to `/help`. `ErrorState` has a `page` variant (an `h1`) for the boundary and not-found page; `redesign-admin-overview` adds its card variant.
  - The reference ID is `error.digest`, or, with no digest, an ID from `crypto.randomUUID()` generated in a `useEffect` (never during render) and logged with the error to the console.
  - Add the test-only `src/app/e2e-fault/page.tsx`. It throws only when `OPENCG__ADMIN_UI__TEST_ROUTES` is `"1"` and `OPENCG__ENVIRONMENT` is `dev` or `test`, using `config.ts`'s rule that unset means `production`; otherwise it calls `notFound()`. Set the flag in `infra/compose/docker-compose.e2e.yml`. Make sure `make e2e`'s setup recreates the admin UI with the overlay, and that teardown restores it.
  - Add vitest for the fault route: it throws in `dev` with the flag, and answers 404 with no flag, an unset environment, `staging` or `production`. The `config.matcher` case in 3.1 keeps it behind the session check.
  - Add `not-found.tsx` (Overview, Help and palette links), and restyle `forbidden.tsx` into the frame.

  Verify with vitest renders (with and without a digest, and no randomness during render), an e2e that `/e2e-fault` shows the error state in the shell, an e2e for `/entities/does-not-exist`, and this check on your own local stack, never the shared one: `docker compose stop pipeline` shows the error state, and Retry recovers after a restart without a reload. Note the result in the pull request
- [x] 5.4 Add `/help` (design D9a) with the `serviceStatus()` helper in `src/lib/api.ts` (following `runGit`'s pattern, rethrowing `PipelineAuthError`), `ServiceStatus`, the `#connect` section (showing and copying `<base>/mcp`, with trailing slashes normalised) and the shortcut list, plus stories for `ServiceStatus` (answering, not answering, unknown). Pass the admin UI `OPENCG__MCP__PUBLIC_URL: ${OPENCG__MCP__PUBLIC_URL:-http://localhost:${OPENCG__MCP__HOST_PORT:-8181}}` in `infra/compose/docker-compose.yml`, the MCP server's own expression. Verify with an e2e that `/help` renders both services' status and the MCP URL when it is set, and with vitest of the unset URL, the `/mcp` normalisation, and a failing ingestion read with a healthy pipeline read ("Not answering" and "Answering"), with no compose service stopped
- [x] 5.5 Small fixes on the pages this slice doesn't redesign (design D10):
  - labels for the vector query and `top_k`, the entity filters and freshness select, and the Concepts search;
  - 24 × 24 px or larger close buttons in `dialog.tsx` and `sheet.tsx`;
  - a visible focus ring on `FilterChipBar`;
  - overflow containment for `AuditRecordView`'s grid, `CandidateEdgeRow`, the graph tab bar, the vocabulary form, the `VectorExplorer` form and metadata line, the vector page's status values (`vectors/page.tsx:12`, moved to a wrapping line at the top of the body, while the explanatory sentence becomes the header's description), the run form (`RunNowPanel.tsx:59`, stacked below 640 px), and the wide entity, query, ingestion-run and vocabulary lists;
  - an `overflow-x-auto` container around each fixed-track list (`EntityRow.tsx:22`, `QueryRow.tsx:26`), with `min-w-0` on every ancestor up to `main`;
  - on `/graph`, reserve the `lg:w-80` detail column only at `lg` and wider; below that the panel stays in normal flow;
  - the queries empty state (`queries/page.tsx:19`): an `EmptyState` linking to `/ingestion#run-now` and `/help#connect` instead of `make ingest-git`.

  Verify with the gates in 6.1 and 6.3
- [ ] 5.6 Checkpoint: add `/help` to `scripts/hydration-stress.cjs`'s route list (line 120), and start half its browsers with the `opencg_sidebar=collapsed` cookie. Then run the full `make hydration-stress` (7 × 30) against the production image now that the frame and segment `loading.tsx` files exist. If a segment reproduces a stuck navigation, replace its `loading.tsx` with the in-page `Suspense` fallback (design D7: same header and skeleton), rerun, and record it in design.md's Risks. Verify that it exits 0, and attach the JSON summary to the pull request

  The script changes are in. The full 7 × 30 run passed against the production build on a private port with a stub pipeline: 1,890 loads, no hydration or console error, no stuck navigation, with three of the seven browsers collapsed. The run against the production image on a seeded stack, and the summary for the pull request, are left for phase 8 (8.3).

Left for phase 8 (8.2), because the shared stack is in use for the owner's hands-on checks: `make e2e` for 5.1, 5.3 and 5.4 (`e2e/frame.spec.ts`, and the updated `navigation.spec.ts` and `queries.spec.ts`). Each check was run by hand against the production build on a private port with a stub pipeline, as was 5.3's outage check: with the stub stopped, `/queries` shows the error state, and Retry recovers without a reload once it is back.

## 6. Cross-route quality gates (integration)

- [x] 6.1 Add `e2e/a11y.spec.ts` and `e2e/a11y-exceptions.ts`. Axe runs with `wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa` and `wcag22aa`, in light and dark, on:
  - all eight routes, each graph tab, and `/help`;
  - `/e2e-fault` (the error state) and a not-found page;
  - the open palette with a typed query, the open user menu, the open shortcuts dialog and the open phone drawer.
  - It fails on `serious` or `critical` violations not listed in the exceptions file, and on listed entries that no longer occur.
  - The exceptions file may hold entries only for page bodies on routes owned by `redesign-admin-overview` (`/`), `redesign-admin-data-pages` or `redesign-admin-graph-and-vectors`, each with a reason. A vitest (`src/lib/a11y-exceptions.test.ts`) refuses shell, header, `/help` and wrongly owned entries.

  Verify with `make e2e` in `oidc` and `none` modes
- [~] 6.2 Add `e2e/layout.spec.ts`: a buffered `layout-shift` observer, excluding input-driven shifts, on all eight routes and `/help` × both themes × 1440 × 900 and 360 × 740. It fails at 0.1 or more, prints every score, and flags each one at 0.01 or more. Include an entity whose title wraps to three lines at 360 px: `beforeAll` sets one current-run chunk's title to 200 characters with the `sql()` helper (`e2e/fixture-cli.ts:20`), and `afterAll` restores it. Browser projects (`E2E_ALL_BROWSERS=1`) take turns at that entity through a lock directory named after the suite run. Fix the shifts it finds. Verify that it is green three runs in a row on CI hardware, and list any flagged routes with their causes in the pull request
- [x] 6.3 In the same spec at 360 × 740: no horizontal page scroll on any route, and the drawer opens, navigates and closes. Verify with `make e2e`
- [x] 6.4 Add a reduced-motion e2e (`e2e/motion.spec.ts`), verified with `make e2e`. With `reducedMotion: "reduce"`:
  - the motion tokens are `0ms`;
  - the palette, the drawer (at 360 px) and the user menu each open with `document.getAnimations()` empty, close with `Esc`, and are gone from the DOM;
  - the skeleton doesn't animate.

  With motion allowed, each one's enter and exit lasts 200 ms or less, and the skeleton's shimmer cycle lasts at least 1.5 s.
- [x] 6.5 Enable `@storybook/addon-a11y` in `.storybook/main.ts`, with the gates' WCAG tags, and check every story in both themes:
  - `e2e/stories-a11y.spec.ts` runs axe on every story of the static build (`make storybook-a11y`, `playwright.storybook.config.ts`), and joins CI's `static` job;
  - fix `EntityDetail`'s findings (lineage link target size, and the audit appearance link in a line of text);
  - list `BreakdownCard`'s two findings (Tremor's legend markup) as story entries for `redesign-admin-overview`, which the roadmap item now removes.

  Verify that `pnpm --filter @opencg/admin-ui build-storybook` exits 0 with no new warnings, and `make storybook-a11y` passes

Each gate was run against the production build on a private port with a stub pipeline, in `none` mode:
- 6.1: every route and state, and the four open surfaces, with no unlisted finding in either theme; a deliberately stale entry failed the run.
- 6.2 and 6.3: every score was 0 at both widths, in both themes, with the pipeline fast and slowed by 2.5 s per read. No page scrolled sideways, and the drawer opened, closed and navigated. The long-title test, whose setup needs the database, ran as a copy against the stub's long-titled entity.
- 6.4: everything passed three times in a row.
- 6.5: all 144 stories passed in both themes.

Left for phase 8 (8.2), because the shared stack is in use for the owner's hands-on checks: `make e2e` for 6.1–6.4 in both auth modes, and 6.2's three green CI runs.

## 7. Documentation

- [x] 7.1 Add `docs/ADMIN_UI.md`, "Using the admin UI": the pages, the command palette, the full keyboard shortcut table, themes, the help page and the two auth modes, following `docs/STYLE.md`.
  - Add its row to the README's Documentation table.
  - Replace the README's Admin UI closing paragraph with one sentence on `⌘K` / `Ctrl+K` and `?`, and the link.
  - Point the shortcut documentation vitest at `docs/ADMIN_UI.md`.
  - Add `/help` to the admin UI pages line in `AGENTS.md`, `CLAUDE.md`, `.cursor/rules/opencg.mdc` and `.github/copilot-instructions.md`. Add a project-conventions bullet: colours come from tokens, and lint rejects raw palette classes and hex.

  Verify with `make check-docs`, `make check-agent-guides` and vitest

  Done. The shortcut documentation vitest is `src/lib/shortcuts-docs.test.ts`. It checks that the table lists exactly the map, in order, and it fails if the doc drifts. The README's page table also gained a `/help` row, `docs/STYLE.md` lists the admin UI among what `docs/` holds, and the agent guides' "Where stuff lives" entry names the new file. No screenshots: neither the task nor `docs/STYLE.md` asks for them, and the style guide prefers diagrams. The owner's walkthrough (8.5) checks the page against the running UI.

## 8. Verification

- [x] 8.1 `pnpm --filter @opencg/admin-ui lint`, `typecheck`, `test` and `build-storybook`, and `next build`, all succeed from a clean checkout. Compare `.next/diagnostics/route-bundle-stats.json` with the same file built from `main` (Next 16 no longer prints per-route First Load JS), and explain any route's growth over 10% in the pull request (Done: lint, typecheck, test and `build-storybook` (via `storybook-a11y`) passed in CI run 49646261738, and `next build` succeeded from a clean checkout on 2026-12-15. Against `main` just before the redesign merged (`bf51fb78`), first-load JS grew on every route by about 130 KB uncompressed, 44 KB gzipped (`/entities` 554 to 684 KB, +23%; `/` 957 to 1087 KB, +14%; `/graph` 628 to 741 KB, +18%). The growth is the shell itself: the statically imported command palette (`cmdk` in a Radix Dialog, about 67 KB, imported statically by design D5 so that opening it makes no network request, which `keyboard.spec.ts` asserts), the user menu (Radix DropdownMenu with its popper, about 50 KB), the shortcuts dialog and the shell components. The rest of `development` adds under 1% beyond current `main`.)
- [ ] 8.2 `make smoke` and `make e2e` pass against a live stack in the default `oidc` test mode and with `OPENCG_TEST_AUTH_MODE=none`
- [ ] 8.3 The full `make hydration-stress` (7 browsers × 30 cycles) exits 0 against the production admin UI image again: no hydration or console errors, and no stuck sidebar or row navigations
- [x] 8.4 `make check-docs`, `make check-roadmap`, `make check-agent-guides` and `openspec validate redesign-admin-ui --strict` pass (Done: `check-docs`, `check-roadmap`, `check-agent-guides` and `openspec-validate` passed in CI run 49646261738.)
- [ ] 8.5 The owner walks through the shell, palette, shortcuts, page frame and help page in both themes and at phone width, and accepts it, or the findings are fixed or moved to a follow-up item

## Workflow follow-up

- Archive this change after `add-identity-and-opa` and `upgrade-admin-ui-next-16` are archived. This change modifies two of `add-identity-and-opa`'s admin-ui requirements and `upgrade-admin-ui-next-16`'s e2e-suite requirement, and `openspec archive` refuses it until they are in the baseline.
- The pull request that runs `openspec archive redesign-admin-ui` deletes the `redesign-admin-ui` item from `ROADMAP.md`.
- After it ships, `redesign-admin-overview`, `redesign-admin-data-pages`, `redesign-admin-graph-and-vectors` and `add-permission-aware-admin-actions` can start, in any order. The three redesign slices empty their routes from `e2e/a11y-exceptions.ts`, and `redesign-admin-overview` also removes `BreakdownCard`'s story entries.

## Disposition at archive (2026-12-15)

| Task | Disposition |
|---|---|
| 3.5 User-menu test updates | The tests are updated, and `auth.spec.ts`, `navigation.spec.ts` and `Sidebar.test.tsx` passed in `oidc` mode in CI run 49646261738; the `none`-mode e2e run is carried with 8.2 |
| 4.7 `e2e/keyboard.spec.ts` | All of `keyboard.spec.ts`, including Sign out from the palette, passed in `oidc` mode in CI run 49646261738; the `none`-mode run is carried with 8.2 |
| 5.6 Hydration-stress checkpoint on the production image | Script changes done and the 7 × 30 run passed on a stub; the run against the production image on a seeded stack is carried to roadmap `run-live-stack-checks` with 8.3 |
| 8.1 Clean-checkout builds and bundle comparison | Lint, typecheck, test and `build-storybook` (via `storybook-a11y`) passed in CI run 49646261738, and `next build` succeeded from a clean checkout on 2026-12-15. Against `main` just before the redesign merged (`bf51fb78`), first-load JS grew on every route by about 130 KB uncompressed, 44 KB gzipped (`/entities` 554 to 684 KB, +23%; `/` 957 to 1087 KB, +14%; `/graph` 628 to 741 KB, +18%). The growth is the shell itself: the statically imported command palette (`cmdk` in a Radix Dialog, about 67 KB, imported statically by design D5 so that opening it makes no network request, which `keyboard.spec.ts` asserts), the user menu (Radix DropdownMenu with its popper, about 50 KB), the shortcuts dialog and the shell components. The rest of `development` adds under 1% beyond current `main` |
| 8.2 Smoke and e2e in `oidc` and `none` modes | `oidc` mode covered by CI run 49646261738; `OPENCG_TEST_AUTH_MODE=none make smoke` and `make e2e` carried to roadmap `run-live-stack-checks` |
| 8.3 Full `make hydration-stress` against the production image | Carried to roadmap `run-live-stack-checks` |
| 8.4 Docs, roadmap, guides and strict validation | `check-docs`, `check-roadmap`, `check-agent-guides` and `openspec-validate` passed in CI run 49646261738 |
| 8.5 Owner walkthrough | Carried to roadmap `run-live-stack-checks` |
