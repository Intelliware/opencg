## Context

See `proposal.md` (Why) for the audit findings. The constraints that shape the approach:

- **Stack today** (`services/admin-ui/`):
  - Next.js 16.4.5 App Router and React 19.3, every page a dynamic server component;
  - Tailwind CSS 3.4 with shadcn/ui-style primitives vendored in `src/components/ui/`, on Radix (dialog, dropdown-menu, select, tabs, label, separator, slot);
  - `lucide-react` icons, `next-themes`, `sonner` toasts;
  - Tremor 3 for the overview chart and stat sparkline, and `react-force-graph-2d` for the map;
  - Storybook 8.6 with `@storybook/react-vite`.
- **Project rules:**
  - every shared component in `src/components/` has a `*.stories.tsx` neighbour;
  - client calls go through `src/app/api/proxy/`;
  - no `.js` extensions on app imports;
  - no inline visual styles;
  - no direct `recharts` import.
- **Tests that pin the current UI:**
  - `e2e/navigation.spec.ts` finds headings by name ("Overview", "Knowledge graph", "Vector search", "Entities", "Queries", "Ingestion", "Audit #N"), sidebar links by name, and a "Toggle theme" button;
  - `make hydration-stress` waits for `main h1, main h2` on every route and clicks sidebar links;
  - `auth.spec.ts` checks the banner, the signed-in principal and Sign out.
- **Requirements this change must keep but does not own.** These live in the in-flight `add-identity-and-opa` and `upgrade-admin-ui-next-16` changes: OIDC sign-in, sign-out and user display, the unauthenticated-mode banner on every page, permission-denied handling, and the hydration check. This change restyles their surfaces and keeps their behaviour; it modifies none of their requirements.
- **The UI does not know what a role may do.** OPA decides, in the pipeline. Showing allowed actions ahead of time needs a pipeline route, which is the `add-permission-aware-admin-actions` item, not this change.

## Goals / Non-Goals

**Goals:**

- A calm, dense, keyboard-first interface in the manner of Linear, defined by the measurable criteria in the spec, not by taste.
- One token set that every surface reads: Tailwind, Tremor, the graph canvas and Storybook.
- A shell and page frame that the follow-up slices fill in without restyling the frame again.
- Gates in CI that keep it that way: axe, token contrast, layout shift, phone width, reduced motion and palette coverage.

**Non-Goals:**

- Redesigning the bodies of the entity, query, ingestion, graph and vector pages. They get tokens, the page frame and overflow containment only, and the follow-up slices do the rest.
- Hiding actions by role (`add-permission-aware-admin-actions`).
- Any pipeline, ingestion, MCP or wire-type change.
- Tailwind 4, replacing Tremor, or a component-library migration.
- Copying Linear's logo, name, illustrations, icons or screens. Linear publishes no UI kit, and its brand assets are proprietary.

## Decisions

### D1. Linear is a reference for qualities, which the spec turns into numbers

What the owner asked for, and how this design meets it:

| Linear quality | What openCG does | How it's checked |
|---|---|---|
| Dense but calm | 13 px table text, 14 px body, 32 px rows, neutral surfaces, one accent colour, 1 px borders | Foundations story; visual review |
| Keyboard-first | `⌘K` palette, `G`-then-letter navigation, `/`, `?`, `[` and `Esc` | e2e drives each with the keyboard; palette coverage test |
| Slim sidebar | 224 px, collapsing to a 52 px icon rail | e2e at 1440 px and 360 px |
| Subtle borders and elevation | Hairline borders; three shadow levels, and in dark mode elevation by surface tint, not shadow | Token contrast test (borders of input controls at 3:1 or more) |
| Quiet motion | 120–200 ms ease-out; nothing moves under `prefers-reduced-motion` | Reduced-motion e2e |
| First-class themes | Light, Dark and System, with no flash | Theme e2e; axe on both themes |

The accent colour, the logo, the illustrations and the copy are openCG's own.

### D2. Evolve the current stack; add three small runtime packages

We keep Tailwind 3.4 with CSS-variable tokens, the Radix primitives we own as shadcn/ui-style components in `src/components/ui/`, `lucide-react`, `next-themes`, `sonner` and Tremor. That already matches how Linear-like interfaces are built in the open, so this needs no new framework.

| New package | Why | Rejected alternatives |
|---|---|---|
| `cmdk` (runtime, about 1.1.x, MIT) | The command palette: fuzzy filtering, grouping, and combobox and listbox ARIA with keyboard handling. It renders inside our Radix Dialog, so it's the pattern shadcn/ui uses for its "Command" component, and it supports React 19. | **kbar**: heavier, ships its own animation and portal, and is less actively maintained. **Hand-rolled combobox**: the accessibility details (active descendant, announcements) are easy to get wrong. **Radix alone**: it has no command or combobox primitive. |
| `@fontsource-variable/inter` (runtime, OFL-1.1) | Inter Variable, self-hosted from `node_modules` through `next/font/local`, which also generates a metric-matched fallback so text doesn't shift when the font loads. No network at build time. | **`next/font/google`**: fetches at build time, which fails in air-gapped bank builds and egress-less Docker builds. **A vendored `.woff2`**: works, but adds a binary that someone has to update by hand. **The system font stack**: different metrics on each OS, which defeats the density and the layout-shift target. |
| `@radix-ui/react-tooltip` (runtime, MIT) | Shortcut hints on the nav and icon buttons, and disabled-state reasons later (`add-permission-aware-admin-actions`). It's the same family and versioning as our other Radix packages, and works with keyboard focus. | **`title` attributes**: no keyboard or touch access and no delay control. **A custom tooltip**: positioning and collision handling would be ours to maintain. |
| `@axe-core/playwright` (dev only, MPL-2.0) | The WCAG 2.2 A and AA rules on every route and theme inside the existing e2e suite. | **Lighthouse CI** and **pa11y**: a separate runner and server, and slower; neither adds rules beyond axe. |
| `@storybook/addon-a11y` (dev only, MIT, 8.6.x to match Storybook) | An accessibility panel on every story for authors and reviewers. It doesn't gate CI; e2e axe and the token test do. | **`@storybook/test-runner`** to gate stories: another runner and a Playwright browser in the `static` job, for checks the e2e axe pass already makes on the real pages. |

We also rejected, and don't add:

- **framer-motion:** about 30 kB+ for transitions that CSS and `tailwindcss-animate`, which we already have, handle.
- **react-hotkeys-hook and tinykeys:** our shortcut handler is about 80 lines with sequence support, unit-tested, with no global key map to fight.
- **Radix Themes, MUI, Mantine and Chakra:** each brings its own theme layer or CSS-in-JS runtime that would duplicate our tokens and fight Tailwind.
- **A Tailwind 4 upgrade:** its CSS-first configuration is a migration of its own, and Tremor 3 expects the v3 configuration. If wanted, it's a separate change.
- **Replacing Tremor:** charts aren't the problem. Binding Tremor to our tokens (D3) fixes the drift.

Versions are pinned exactly when the change is implemented, after checking advisories, as with the rest of `package.json`.

### D3. Semantic tokens as CSS variables, read by everything

`globals.css` defines HSL-channel variables (the shadcn convention we already use) under `:root` and `.dark`:

- **Surfaces:** `--bg`, `--bg-subtle`, `--panel`, `--elevated`, `--overlay`.
- **Text:** `--fg`, `--fg-muted`, `--fg-subtle`, `--fg-on-accent`.
- **Lines:** `--border`, `--border-strong` (input outlines, 3:1 or more), `--ring` (focus, 3:1 or more).
- **Accent:** `--accent`, `--accent-hover`, `--accent-subtle`.
- **Status:** `--success`, `--warning`, `--danger` and `--info`, each with `-fg` and `-subtle` pairs. These replace the 27 lines of raw palette classes and the canvas hex values.
- **Charts:** `--chart-1` to `--chart-5`.
- **Shape and motion:** radius (`--radius-sm` 4 px, `--radius` 6 px, `--radius-lg` 8 px), elevation (`--shadow-1` to `--shadow-3`), and motion (`--duration-fast` 120 ms, `--duration-base` 180 ms, `--ease-out`). Both durations are `0ms` under `prefers-reduced-motion: reduce`.
- **Type scale:** 12, 13, 14, 16, 20 and 24 px, on Inter Variable.

The existing shadcn names (`--background`, `--primary`, `--muted`…) stay as aliases of the new tokens, so vendored primitives keep working unchanged.

Each consumer reads the tokens its own way:

- **Tailwind:** colours map to `hsl(var(--token) / <alpha-value>)`.
- **Tremor:** its `tremor.*` and `dark-tremor.*` keys point at the same variables, and charts pass `colors={["chart"]}`. We define a `chart` colour scale in Tailwind whose shades resolve to `--chart-*`, because Tremor builds class names like `fill-<colour>-500`. The `safelist` shrinks to that scale.
- **The graph canvas:** reads tokens with `getComputedStyle` when the theme changes.

An ESLint rule (`no-restricted-syntax` on `className` strings) fails on raw palette classes (`(text|bg|border|ring|fill|stroke)-(slate|gray|…|rose)-\d+`) and hex literals in authored `.tsx`. `src/components/ui/` and stories are excluded.

A vitest suite computes WCAG contrast for every token pair the UI uses, in both themes: text 4.5:1, large text and UI boundaries 3:1, the focus ring 3:1 against its neighbours. Axe only sees what's on screen; this test covers states and themes axe never renders.

The accent stays at today's indigo hue until the owner picks a brand colour (Open Questions). The token names don't change when it does.

### D4. The app shell

```text
BEFORE (1440 px, none mode)
┌────────────┬──────────────────────────────────────────────────┐
│ ⬡ opencg   │ ┌──────────────────────────────────────────────┐ │
│            │ │ ⚠ Unauthenticated mode — local use only.     │ │
│ Overview   │ │ Anyone who can reach this page can delete    │ │
│ Graph      │ │ content and start ingestion runs. Set …      │ │
│ Vectors    │ └──────────────────────────────────────────────┘ │
│ Entities   │ Overview                                         │
│ Queries    │ ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐              │
│ Ingestion  │ │ 100  │ │  0   │ │  12  │ │  1   │  (no links)  │
│            │ └──────┘ └──────┘ └──────┘ └──────┘              │
│            │ [query chart]          [top sources]             │
│────────────│                                                  │
│ Admin    ☾ │  (click a link: nothing happens until data loads)│
└────────────┴──────────────────────────────────────────────────┘

AFTER (1440 px, none mode)
┌──────────────────┬────────────────────────────────────────────────┐
│ [mark] openCG    │ ⚠ Unauthenticated mode — local use only. Why? ›│
│ ⌕ Search…     ⌘K ├────────────────────────────────────────────────┤
│                  │ Overview                                       │
│ ◻ Overview       │ What's in your catalogue and how it's used.    │
│ EXPLORE          │                                                │
│ ◇ Graph          │ ┌Entities ─┐┌Queries ──┐┌Candidates┐┌Connectors┐│
│ ⌕ Vectors        │ │ 1,524  › ││ 87     › ││ 12     › ││ 1 of 4 › ││
│ ▤ Entities       │ └──────────┘└──────────┘└──────────┘└──────────┘│
│ OPERATE          │ ┌Query activity ───────┐┌Top sources ──────────┐│
│ ≡ Queries        │ │ ▂▃▅▂▇▃▅▆             ││ git      █████   812 ││
│ ⑂ Ingestion      │ └──────────────────────┘└──────────────────────┘│
│                  │ ┌Recent queries ───────┐┌Recent runs ──────────┐│
│                  │ │ 10:42 alice "fee…" ✓ ││ ✓ juniper-bay  2m ago ││
│──────────────────│ └──────────────────────┘└──────────────────────┘│
│ (L) Local mode ⋯ │                                                │
└──────────────────┴────────────────────────────────────────────────┘
  hover or focus a nav item: tooltip "Graph  G G";  [ collapses to a 52 px icon rail

AFTER (360 px)
┌──────────────────────────────┐
│ ☰  [mark] openCG          ⌕  │
├──────────────────────────────┤
│ ⚠ Unauthenticated mode. Why? │
│ Overview                     │
│ What's in your catalogue…    │
│ ┌Entities ─────────────────┐ │
│ │ 1,524                  › │ │
│ └──────────────────────────┘ │
│ ┌Queries ──────────────────┐ │
│ │ 87                     › │ │
│ └──────────────────────────┘ │
│ ┌Query activity ───────────┐ │
│ │ ▂▃▅▂▇▃▅                  │ │
│ └──────────────────────────┘ │
└──────────────────────────────┘
```

- **Sidebar:** 224 px wide.
  - **Top:** the openCG mark and name, then a "Search or jump to… ⌘K" button that opens the palette, so a mouse user can find it.
  - **Navigation:** the six links keep today's order, now grouped: Overview, then **Explore** (Graph, Vectors, Entities), then **Operate** (Queries, Ingestion). Each has a lucide icon, a shortcut hint on hover and focus, and `aria-current="page"` when active.
  - **Footer:** the user menu.
- **Collapsing:** `[` or the collapse control shrinks the sidebar to a 52 px icon rail. Link names stay the accessible names, and the tooltips show them.
  - The state lives in a cookie (`opencg_sidebar`) that the root layout reads on the server, so the server render matches the client. A `localStorage` read would mismatch on hydration.
- **User menu** (Radix dropdown; it replaces `UserBadge`'s footer row and the loose buttons):
  - In `oidc` mode: the principal, roles and "Signed in with your identity provider".
  - In `none` mode: "Local mode, not signed in".
  - Then a theme radio group (Light, Dark, System), "Keyboard shortcuts ?", and Sign out in `oidc` mode only.
- **Below 768 px:** a 48 px top bar (menu button, mark, palette button) and the sidebar as a Radix sheet drawer, as today.
- **Content:** a 1280 px maximum width with 24 px gutters (16 px below 768 px). Wide tables scroll inside their own container, never the page.
- **Skip link:** "Skip to content" is the first focusable element and targets `main`.

### D5. The command palette: a static registry, no network

`src/lib/commands.ts` exports the command registry: `{ id, title, group, keywords, shortcut?, href? | run?, when? }`. The palette (`CommandPalette`, which is `cmdk` in our Radix Dialog) renders the registry filtered by `when` (the auth mode). It's loaded lazily on first open, so it adds nothing to the first-load bundle and can't cause a hydration mismatch.

Commands in this slice:

| Group | Commands |
|---|---|
| Navigation | Go to Overview, Graph, Vectors, Entities, Queries, Ingestion (with their `G` shortcuts) |
| With the typed text | Search vectors for "…" → `/vectors?q=…` (the vector page runs it); Find concept "…" → `/graph?tab=concepts&search=…` (the Concepts tab already takes `search`) |
| Actions | Start a git ingestion run → `/ingestion#run-now`, focusing the repository field; Switch to light, dark or system theme; Collapse or expand sidebar `[`; Keyboard shortcuts `?`; Sign out (`oidc` only) |

"Primary action" has a fixed meaning: an entry in the registry that a page or the shell declares. The follow-up slices add their pages' actions, such as "Tombstone this entity" and "Promote candidate", to the same file. A unit test asserts that every navigation item and every declared page action is in the registry, and e2e runs each navigation command from the keyboard.

Opening the palette makes no network request. Its commands are static, which keeps it instant and safe in both auth modes.

```text
┌─────────────────────────────────────────────────────┐
│ ⌕  fee sched                                    esc │
├─────────────────────────────────────────────────────┤
│ WITH "fee sched"                                    │
│ › Search vectors for "fee sched"                  ↵ │
│   Find concept "fee sched"                          │
│ NAVIGATION                                          │
│   Go to Entities                                G E │
│ ACTIONS                                             │
│   Start a git ingestion run                         │
├─────────────────────────────────────────────────────┤
│ ↑↓ to move · ↵ to run · ? for all shortcuts         │
└─────────────────────────────────────────────────────┘
```

### D6. Keyboard shortcuts: one map, one handler, and an off switch

`src/lib/shortcuts.ts` holds the shortcut map, and `useShortcuts` is one `keydown` listener on `document`.

| Keys | Does |
|---|---|
| `⌘K` / `Ctrl+K` | Open or close the palette (works in fields too) |
| `G` then `O`, `G`, `V`, `E`, `Q` or `I` | Go to Overview, Graph, Vectors, Entities, Queries or Ingestion (1 s window) |
| `/` | Focus the page's search field (`[data-page-search]`); does nothing where there is none |
| `[` | Collapse or expand the sidebar |
| `?` | Open the shortcuts dialog |
| `Esc` | Close the open dialog, palette or drawer |

- **Single-key shortcuts** (everything except `⌘K` and `Esc`) never fire while focus is in an `input`, `textarea`, `select` or `contenteditable` element, or during IME composition.
- **They can be turned off** in the shortcuts dialog (stored in `localStorage`), to meet WCAG 2.1.4 (Character Key Shortcuts) for speech-input and screen-reader users.
- **One source:** the `?` dialog, the tooltips and the palette hints all render from the map. The README's table is checked against it by a vitest.

### D7. One page frame: header, loading, error and not-found

- **`PageHeader`:** breadcrumbs (detail pages only), an `h1`, a one-line description, and an actions slot on the right. Each page also sets `metadata.title` (`"<Page> · openCG"`; detail pages use a `generateMetadata` such as "Audit #12 · openCG").
  - Existing heading text is kept exactly ("Knowledge graph", "Vector search", "Audit #N"…), so the e2e suite and the hydration check keep working.
  - The entity detail page gets an `h1` with the entity title, and its current `h2` becomes the subtitle.
- **`loading.tsx` for every route.** It renders the real `PageHeader` (titles are static) and a `PageSkeleton` shaped like the page body: stat cards, a table with N rows, a canvas.
  - Skeleton blocks have the final element's height, so swapping in content doesn't move anything. With the static header, that's what keeps layout shift under the 0.01 target.
  - Shimmer is off under reduced motion.
- **`error.tsx`** (root and per segment). An `ErrorState` with "Couldn't load this page", Retry (`reset()`), "Check service health" (links to `docs/OPERATIONS.md`) and the error `digest` as a reference ID.
  - Next hides server error messages in production, so the boundary can't name the failing service. Where a page catches a failure itself (the overview cards, D8), the message does name the service.
  - Turning silent `[]` returns into "could not load" states on the list pages is `redesign-admin-data-pages`.
- **`not-found.tsx`:** "We couldn't find that page", with links to Overview and the palette. `forbidden.tsx` moves into the same frame and keeps `PermissionDenied`.
- **`EmptyState`:** an icon, a title, one sentence and a primary action. It's the pattern the follow-up slices use, and the overview uses it now.

### D8. The overview page

```text
EMPTY STACK (no entities, no audits)
┌ Overview ───────────────────────────────────────────────────────────┐
│ What's in your catalogue and how it's being used.                   │
│ ┌ Get started ────────────────────────────────────────────── 0 of 3 ┐ │
│ │ ○ Ingest a repository        Add a git repository on Ingestion  › │ │
│ │ ○ Search the catalogue       Try a vector search                › │ │
│ │ ○ Connect an AI tool         Claude Code, Claude Desktop, Cursor › │ │
│ └───────────────────────────────────────────────────────────────────┘ │
│ ┌Entities┐┌Queries┐┌Candidates┐┌Connectors┐   (zeros, still linked)   │
└─────────────────────────────────────────────────────────────────────┘
```

- **Cards:** each card is its own async server component inside a `Suspense` boundary with its own skeleton. A failed read renders that card's `ErrorState` ("Couldn't reach ingestion"), and the other cards render normally. That's today's "degrades gracefully" behaviour, applied to every card.
- **Honest labels:** "Entities" (the total), "Queries · last 100 audited", "Candidate relationships" and "Connectors · supported of configured". "Top sources" says "among the latest 200 entities". Each card links to its page with a filter where one exists.
- **New panels from existing reads:** "Recent queries", the five newest rows from the same `/audit/recent` read, and "Recent ingestion runs", the three newest from `/ingestion/runs/recent`, which already exists.
- **Getting started:** shown while there are no entities or no audits. Each step is done when its data exists:
  - entities > 0 completes the first step;
  - an audit row completes the second and third (any retrieval means a tool or a search ran).
  
  The links go to `/ingestion#run-now`, `/vectors` and `docs/DEMO.md`'s "connect your AI tools" section. There's no `make` command in the UI copy.
- **First-run measure:** from an empty stack, a new user reaches a vector-search result in four clicks or fewer without opening a terminal. This is an e2e scenario on a run-scoped fixture repository.

### D9. Mode and identity display

- **`ModeBanner`** replaces `UnauthenticatedBanner`. It's one line, `role="status"`, stays on every page in `none` mode, and has a "Why?" disclosure with today's full explanation. The text "Unauthenticated mode — local use only." stays, so the existing banner e2e and the in-flight requirement hold.
- **User display.** `oidc` shows the principal's initial avatar, name and roles (as role names; what each role allows comes with `add-permission-aware-admin-actions`), and Sign out posts to `/api/auth/signout` as today.
- **Permission messages.** `PermissionDenied` moves to the status tokens and keeps its text.

### D10. Accessibility, layout and responsive gates

| Gate | Where | Pass condition |
|---|---|---|
| Axe on WCAG 2.2 A and AA rules (`wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa`, `wcag22aa`) | `e2e/a11y.spec.ts`: every route × light and dark | No `serious` or `critical` violations; others reported in the test output |
| Token contrast | vitest `tokens.test.ts` | Every used pair meets its ratio in both themes |
| Layout shift | `e2e/layout.spec.ts`: a `PerformanceObserver` (`layout-shift`, buffered, excluding input-driven shifts) on every route, at desktop and 360 px | Cumulative score below 0.01 after the page settles |
| Phone width | the same spec at 360 × 740 | `scrollWidth <= clientWidth` on the page; the drawer opens and navigates |
| Keyboard | `e2e/keyboard.spec.ts` | Skip link, palette, each `G` shortcut, `/`, `?`, `[` and `Esc` work with no mouse; focus is always visible |
| Target size | axe `target-size` (WCAG 2.5.8) | Icon buttons at least 24 × 24 px |
| Reduced motion | e2e with `reducedMotion: "reduce"` | `--duration-*` resolve to `0ms`; there are no running animations |

Below the Core Web Vitals "good" limit of 0.1, a layout shift under 0.01 isn't visible. We hold the stricter number because the owner asked for no layout shift.

### D11. Storybook

- Every new component has stories for its states: default, empty, loading, error, collapsed and signed-in, as each applies.
- The existing theme toolbar renders each one in both themes.
- A `Foundations.mdx` page shows the colour, type, spacing, radius, elevation and motion tokens from the CSS variables, so it can't drift.
- `@storybook/addon-a11y` runs in the panel.
- `.storybook/preview.tsx` loads Inter the same way the app does.

### How this change is measured

It isn't part of the benchmark programme and adds no benchmark rows. It's kept when every gate in D10 passes in CI, the palette coverage test passes, `make e2e`, `make smoke` and the full `make hydration-stress` (7 × 30) are green, and the owner accepts a walkthrough of the shell, palette and overview in both themes and at phone width.

### Slices

```mermaid
flowchart LR
  A["redesign-admin-ui<br/>tokens · shell · palette · page frame · overview"] --> B["redesign-admin-data-pages<br/>entities · queries · ingestion"]
  A --> C["redesign-admin-graph-and-vectors<br/>graph · vectors"]
  A --> D["add-permission-aware-admin-actions<br/>allowed actions from OPA"]
  E["add-identity-and-opa (shipped)"] --> D
```

## Risks / Trade-offs

- **[Selectors in e2e and hydration-stress break with the new markup]** → Keep heading text, link names and banner text exactly. Change only the theme-toggle test, and run the full `make hydration-stress` before merging.
- **[The layout-shift target is flaky on chart pages]** → Tremor renders charts after mount, so the skeletons reserve their final heights and the chart containers have fixed heights. Fonts load through `next/font/local` with metric-matched fallbacks. Measure after `networkidle` plus one animation frame. If 0.01 proves unstable on CI hardware, the proposal comes back to the owner rather than quietly loosening the threshold.
- **[Tremor won't take a custom colour scale]** → The `chart` scale is a normal Tailwind colour with 50–950 shades, which is what Tremor's class builder expects. Fallback: keep `indigo` and point Tailwind's `indigo` shades at the chart tokens for this app only.
- **[Single-key shortcuts clash with assistive technology or browser keys]** (screen-reader browse mode, Firefox's `/` quick find) → They never fire in fields, they can be turned off (WCAG 2.1.4), and `/` only takes effect on pages that declare a search field.
- **[A Linear-like look reads as copying]** → We use only general patterns (palette, sidebar, density). We take no Linear assets, screens, icons or copy, and the accent and logo are openCG's.
- **[Bundle weight]** → `cmdk` is loaded lazily on first palette open, and Inter is loaded in its Latin and Latin Extended subsets only. Compare `next build`'s first-load JS per route before and after, and say in the pull request if it grows more than 10%.
- **[Scope creep into page bodies]** → Non-overview pages get tokens, the frame and overflow containment only. Anything more goes to the follow-up slices.

## Migration Plan

There is no data, API or configuration change. The new cookie (`opencg_sidebar`) and `localStorage` keys (`opencg.shortcuts`, and the existing `theme`) are optional, and their absence means the defaults. Roll back by reverting the pull request. Operators see the new UI on the next admin UI image.

## Open Questions

These don't change the specs or the task list; the token names, logo slot and palette stay the same whatever the answers.

1. **Brand accent colour.** Keep today's indigo, or use an openCG or Electric Mind colour? Only the `--accent*` values change.
2. **Logo.** Is there a vector (SVG) source for the openCG mark? The repository has only PNGs (`docs/assets/opencg-logo.png`, a dark tile, and `opencg-mark-white.png`). Until there is one, the sidebar uses the white mark on a dark tile in both themes.
3. **Product name in the UI.** "openCG" (as in the docs) or "Open Context Graph" in the sidebar header?
4. **Other reference products** besides Linear (for example Vercel's dashboard or Raycast) whose details the owner likes, for the follow-up slices.
5. **Density.** One density for now. Does the owner want a "comfortable" option later?
