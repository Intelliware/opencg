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
  - `auth.spec.ts` checks the banner, the signed-in principal (by the label "Signed in as <principal>") and a visible Sign out button;
  - `queries.spec.ts` and `navigation.spec.ts` find the audit detail by its "Audit #N" heading, and `EntityDetail.test.tsx` renders the entity title.
- **Requirements in changes that have shipped but aren't archived yet.** `add-identity-and-opa` and `upgrade-admin-ui-next-16` own OIDC sign-in, sign-out and user display, the unauthenticated-mode banner, permission-denied handling, and the hydration check.
  - This change keeps their behaviour.
  - It modifies two of `add-identity-and-opa`'s requirements, "Sign-out and signed-in user display" and "Unauthenticated-mode banner" (D9), so it's archived after that change.
- **The UI does not know what a role may do.** OPA decides, in the pipeline. Showing allowed actions ahead of time needs a pipeline route, which is the `add-permission-aware-admin-actions` item, not this change.

## Goals / Non-Goals

**Goals:**

- A calm, dense, keyboard-first interface in the manner of Linear, defined by the measurable criteria in the spec, not by taste.
- One token set that every surface reads: Tailwind, Tremor, the graph canvas and Storybook.
- A shell and page frame that the follow-up slices fill in without restyling the frame again.
- Gates in CI that keep it that way: axe, token contrast, layout shift, phone width, reduced motion and palette coverage.
- Guidance that works offline: a `/help` page instead of links into `docs/`, which the image doesn't ship.

**Non-Goals:**

- Redesigning the bodies of the entity, query, ingestion, graph and vector pages. They get tokens, the page frame and the small accessibility and width fixes in D10 only, and the follow-up slices do the rest.
- Hiding actions by role (`add-permission-aware-admin-actions`).
- Any pipeline, ingestion, MCP or wire-type change. The only configuration change is passing the optional `OPENCG__MCP__PUBLIC_URL` to the admin UI.
- Tailwind 4, replacing Tremor, or a component-library migration.
- Copying Linear's logo, name, illustrations, icons or screens. Linear publishes no UI kit, and its brand assets are proprietary.

## Decisions

### D1. Linear is a reference for qualities, which the spec turns into numbers

What the owner asked for, and how this design meets it:

| Linear quality | What openCG does | How it's checked |
|---|---|---|
| Dense but calm | 13 px table text, 14 px body, 32 px rows, neutral surfaces, one brand colour, 1 px borders | Foundations story; visual review |
| Keyboard-first | `⌘K` palette, `G`-then-letter navigation, `/`, `?`, `[` and `Esc` | e2e drives each with the keyboard; palette coverage test |
| Slim sidebar | 224 px, collapsing to a 52 px icon rail | e2e at 1440 px and 360 px |
| Subtle borders and elevation | Hairline borders; three shadow levels, and in dark mode elevation by surface tint, not shadow | Token contrast test (borders of input controls at 3:1 or more) |
| Quiet motion | 120–200 ms ease-out; nothing moves under `prefers-reduced-motion` | Reduced-motion e2e |
| First-class themes | Light, Dark and System, with no flash | Theme e2e; axe on both themes |

The brand colour, the logo, the illustrations and the copy are openCG's own.

### D2. Evolve the current stack; add three small runtime packages

We keep Tailwind 3.4 with CSS-variable tokens, the Radix primitives we own as shadcn/ui-style components in `src/components/ui/`, `lucide-react`, `next-themes`, `sonner` and Tremor. That already matches how Linear-like interfaces are built in the open, so this needs no new framework.

| New package | Why | Rejected alternatives |
|---|---|---|
| `cmdk` (runtime, about 1.1.x, MIT) | The command palette: fuzzy filtering, grouping, and combobox and listbox ARIA with keyboard handling. It renders inside our Radix Dialog, so it's the pattern shadcn/ui uses for its "Command" component, and it supports React 19. | **kbar**: heavier, ships its own animation and portal, and is less actively maintained. **Hand-rolled combobox**: the accessibility details (active descendant, announcements) are easy to get wrong. **Radix alone**: it has no command or combobox primitive. |
| `@fontsource-variable/inter` (runtime, OFL-1.1) | Inter Variable, self-hosted from `node_modules`, so no network at build time. **The app** loads its single Latin `wght` file through `next/font/local` with `variable: "--font-sans"`. That generates a metric-matched fallback, so text doesn't shift when the font loads. Only one file is used, because Fontsource splits Latin and Latin Extended by `unicode-range`, which `next/font/local` can't express per source; characters outside Latin use the fallback. **Storybook** (react-vite, with no `next/font` transform) imports `@fontsource-variable/inter/wght.css` in `preview.tsx` and sets `--font-sans: "Inter Variable"`. Both resolve the same `font-sans` token. | **`next/font/google`**: fetches at build time, which fails in air-gapped bank builds and egress-less Docker builds. **A vendored `.woff2`**: works, but adds a binary that someone has to update by hand. **The system font stack**: different metrics on each OS, which defeats the density and the layout-shift target. |
| `@radix-ui/react-tooltip` (runtime, MIT) | Shortcut hints on the nav and icon buttons, and disabled-state reasons later (`add-permission-aware-admin-actions`). It's the same family and versioning as our other Radix packages, and works with keyboard focus. One `TooltipProvider` wraps the app in `layout.tsx` and the stories in `.storybook/preview.tsx`. | **`title` attributes**: no keyboard or touch access and no delay control. **A custom tooltip**: positioning and collision handling would be ours to maintain. |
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
- **Text:** `--fg`, `--fg-muted`, `--fg-subtle`, `--fg-dimmed` (tombstoned and unsupported rows, replacing `opacity-55` and `opacity-70`; it still meets 4.5:1), `--fg-on-brand`.
- **Lines:** `--border`, `--border-strong` (input outlines, 3:1 or more), `--ring` (focus, 3:1 or more).
- **Brand:** `--brand`, `--brand-hover`, `--brand-subtle`. `--primary` is an alias of `--brand`. The brand colour is deliberately not called `--accent`: shadcn's `--accent` is the neutral hover and focus surface used by `button.tsx` (outline and ghost), every `dropdown-menu.tsx` item, `dialog.tsx`'s close button, and the hover state of `EntityRow`, `QueryRow`, `ConceptRow` and `ConceptSearch`. It stays neutral, or every hovered row and menu item would turn brand-coloured.
- **Status:** `--success`, `--warning`, `--danger` and `--info`, each with `-fg` and `-subtle` pairs. These replace the 27 lines of raw palette classes and the canvas hex values.
- **Charts:** `--chart-1` to `--chart-5`.
- **Shape and motion:** radius (`--radius-sm` 4 px, `--radius` 6 px, `--radius-lg` 8 px), elevation (`--shadow-1` to `--shadow-3`), and motion (`--duration-fast` 120 ms, `--duration-base` 180 ms, `--ease-out`). Both durations are `0ms` under `prefers-reduced-motion: reduce`.
- **Motion in the vendored primitives.** Tokens alone don't stop animations that hard-code their own timing. `sheet.tsx` uses `duration-500` and `duration-300`; `dialog.tsx` and `dropdown-menu.tsx` use `tailwindcss-animate`'s `animate-in` and `animate-out`; `skeleton.tsx` uses `animate-pulse`. So:
  - Tailwind's `transitionDuration` and `animationDuration` defaults map to the tokens, and the sheet's 500 ms and 300 ms become `duration-base`;
  - `globals.css` adds a `@media (prefers-reduced-motion: reduce)` rule that sets `animation: none !important` and `transition-duration: 0ms !important` on every element.
- **Type scale:** 12, 13, 14, 16, 20 and 24 px, on Inter Variable.

The existing shadcn names (`--background`, `--foreground`, `--primary`, `--muted`, `--accent`…) keep their meanings and become aliases of the new tokens, so vendored primitives keep working.

Each consumer reads the tokens its own way:

- **Tailwind:** colours map to `hsl(var(--token) / <alpha-value>)`.
- **Tremor:** its `tremor.*` and `dark-tremor.*` keys point at the same variables.
  - For a colour that isn't one of Tailwind's base palette names, Tremor 3.18.7 (`getColorClassNames` in `dist/lib/utils.js`) emits shade-less classes such as `fill-chart-1`. So Tailwind gets flat colours `chart-1` to `chart-5`, each `hsl(var(--chart-N) / <alpha-value>)`.
  - Charts pass `colors={["chart-1"]}`, in `src/app/page.tsx`, `StatCard.tsx` and `BreakdownCard.stories.tsx`.
  - The `safelist` shrinks to `(bg|text|border|ring|stroke|fill)-chart-[1-5]`, with the hover and `ui-selected` variants Tremor uses.
- **The graph canvas:** reads tokens with `getComputedStyle` when the theme changes.

An ESLint rule (`no-restricted-syntax`) checks every string `Literal` and `TemplateElement` in authored `.ts` and `.tsx`, not just `className`. About half of today's raw colours sit in helper return strings (`EntityRow.tsx` `freshnessClass`, `ConceptDetail.tsx`), status objects (`IngestionRunRow.tsx`) and canvas constants (`GraphExplorer.tsx` `COLORS`).
- **It fails on:**
  - raw palette classes, `\b(?:[a-z-]+:)*(text|bg|border|ring|fill|stroke|from|to|via|outline|decoration|divide|placeholder|caret|accent|shadow)-(slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)-\d{2,3}\b`;
  - hex colours, matched only as a whole literal (`^#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$`) or in an arbitrary class value (`\[#[0-9a-fA-F]{3,8}\]`).
- **It doesn't flag** `#run-now`, or `#418` in a comment or a longer string.
- **Out of scope:** `src/components/ui/**`, `*.stories.tsx` and tests.
- **Proof:** a vitest runs the rule on fixtures that must and must not match.

A vitest suite computes WCAG contrast for every token pair the UI uses, in both themes: text 4.5:1, large text and UI boundaries 3:1, the focus ring 3:1 against its neighbours. Axe only sees what's on screen; this test covers states and themes axe never renders.

`--brand` stays at today's indigo hue until the owner picks a brand colour (Open Questions). The token names don't change when it does.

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
  - **The mark:** `docs/assets/opencg-mark-white.png` is copied to `public/brand/opencg-mark-white.png` and shown on a dark tile in both themes. `src/proxy.ts`'s matcher exempts `brand/`, so it loads before sign-in, as `opencg-logo.png` does today; `proxy.test.ts` covers it.
  - **Navigation:** the six links keep today's order, now grouped: Overview, then **Explore** (Graph, Vectors, Entities), then **Operate** (Queries, Ingestion). Each has a lucide icon, a shortcut hint on hover and focus, and `aria-current="page"` when active.
  - **Footer:** the user menu.
- **Collapsing:** `[` or the collapse control shrinks the sidebar to a 52 px icon rail. Link names stay the accessible names, and the tooltips show them.
  - The state lives in a cookie (`opencg_sidebar`) that the root layout reads on the server, so the server render matches the client. A `localStorage` read would mismatch on hydration.
- **User menu** (Radix dropdown; it replaces `UserBadge`'s footer row and the loose buttons):
  - **The trigger** shows the avatar, the principal and their roles.
    - In `oidc` mode its accessible name stays "Signed in as <principal>", which `e2e/auth.spec.ts` (lines 39, 84 and 103) and `Sidebar.test.tsx` find it by.
    - In `none` mode it reads "Local mode, not signed in".
  - **Items:** a theme radio group (Light, Dark, System), "Keyboard shortcuts ?", "Help and status", and Sign out in `oidc` mode only.
  - **Sign out stays a form post.** `POST /api/auth/signout` answers with a cross-origin 303 to the identity provider's end-session endpoint (`src/app/api/auth/signout/route.ts:29`). A `fetch()` can't follow that (CORS), and a `<button>` nested inside a menu item is a nested-interactive axe violation.
    - So the shell renders one hidden `<form id="signout-form" method="post" action="/api/auth/signout">`.
    - The menu item's `onSelect` and the palette's Sign out command call `form.requestSubmit()`.
    - The browser follows the redirect as it does today, and the same-origin check in `src/proxy.ts` passes.
  - **Tests change with it:**
    - `auth.spec.ts:57` opens the user menu, then clicks the "Sign out" menu item;
    - `auth.spec.ts:134` (`none` mode) opens the menu and asserts that it has no Sign out, so the check no longer passes vacuously;
    - `Sidebar.test.tsx` opens the menu and asserts the item and the form's `action`.
- **Below 768 px:** a 48 px top bar (menu button, mark, palette button) and the sidebar as a Radix sheet drawer, as today.
- **Content:** a 1280 px maximum width with 24 px gutters (16 px below 768 px). Wide tables scroll inside their own container, never the page.
- **Skip link:** "Skip to content" is the first focusable element and targets `main`.

### D5. The command palette: a static registry, no network

`src/lib/commands.ts` exports the command registry: `{ id, title, group, keywords, shortcut?, href? | run?, when? }`. The palette (`CommandPalette`, which is `cmdk` in our Radix Dialog) renders the registry filtered by `when` (the auth mode). It's loaded lazily on first open, so it adds nothing to the first-load bundle and can't cause a hydration mismatch.

Commands in this slice:

| Group | Commands |
|---|---|
| Navigation | Go to Overview, Graph, Vectors, Entities, Queries, Ingestion (with their `G` shortcuts); Help and status `G H` |
| With the typed text | Search vectors for "…" → `/vectors?q=…` (the vector page runs it); Find concept "…" → `/graph?tab=concepts&search=…` (the Concepts tab already takes `search`) |
| Actions | Start a git ingestion run → `/ingestion#run-now`, focusing the repository field; Switch to light, dark or system theme; Collapse or expand sidebar `[`; Keyboard shortcuts `?`; Sign out (`oidc` only, submits the sign-out form) |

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
| `G` then `O`, `G`, `V`, `E`, `Q`, `I` or `H` | Go to Overview, Graph, Vectors, Entities, Queries, Ingestion or Help (1 s window) |
| `/` | Focus the page's search field (`[data-page-search]`: the vector query, the map's `ConceptSearch` on `/graph`'s default tab, and the Concepts tab's search); does nothing where there is none |
| `[` | Collapse or expand the sidebar |
| `?` | Open the shortcuts dialog |
| `Esc` | Close the open dialog, palette or drawer |

- **Single-key shortcuts** (everything except `⌘K` and `Esc`) never fire while focus is in an `input`, `textarea`, `select` or `contenteditable` element, or during IME composition.
- **They can be turned off** in the shortcuts dialog (stored in `localStorage`), to meet WCAG 2.1.4 (Character Key Shortcuts) for speech-input and screen-reader users.
- **One source:** the `?` dialog, the `/help` page, the tooltips and the palette hints all render from the map.
- **Docs:** the full table goes in a new `docs/ADMIN_UI.md`, which a vitest checks against the map. The README's Admin UI section gets one sentence (press `⌘K` / `Ctrl+K`, or `?` for every shortcut) and a link. That keeps the README clear of `check-docs`' 12-row table limit when later slices add shortcuts, and it follows `docs/STYLE.md` (reference material in `docs/`).
- **No hydration mismatch from the OS.** The modifier label (`⌘` or `Ctrl`) depends on the client's platform, so it can't be rendered differently on the server and the client.
  - A small inline script in `layout.tsx`, the same technique `next-themes` uses, sets `data-platform="mac"` or `"other"` on `<html>` before hydration (`<html>` already has `suppressHydrationWarning`).
  - `Kbd` renders both labels, in equal-width boxes, and CSS shows the matching one, so nothing shifts.
  - React never sees platform-dependent text.

### D7. One page frame: header, loading, error and not-found

- **`PageHeader`:** breadcrumbs (detail pages only), an `h1`, a one-line description, and an actions slot on the right. Each page also sets `metadata.title` (`"<Page> · openCG"`; detail pages use a `generateMetadata` such as "Audit #12 · openCG").
  - Existing heading text is kept exactly ("Knowledge graph", "Vector search", "Audit #N"…), so the e2e suite and the hydration check keep working.
  - **Detail pages hand their title to the header, so there's no duplicate:**
    - `AuditRecordView` drops its `<h2>Audit #{id}</h2>` (`AuditRecordView.tsx:51`) and its outcome badge moves into the header's actions slot. `getByRole("heading", { name: "Audit #N" })` in `navigation.spec.ts:43` and `queries.spec.ts:33,70` then matches exactly one `h1`.
    - `EntityDetail` drops its `h2` title (`EntityDetail.tsx:49`). The header's `h1` is the entity title, and its description is the `source_uri`, shown only when it differs from the title. The tombstone badge moves into the actions slot.
    - Both components promote their section headings (`h3` Lineage, Body, Metadata, audit appearances) to `h2`, so there's no skipped level.
    - A `showTitle` prop, defaulting to `true`, keeps the stories and `EntityDetail.test.tsx` rendering the title when the component is used alone.
    - `navigation.spec.ts`'s entity detail check moves from "first `h2`" to "the `h1`".
- **A `loading.tsx` in each route segment** (`graph/`, `vectors/`, `entities/`, `entities/[id]/`, `queries/`, `queries/[id]/`, `ingestion/`, `help/`).
  - **List pages** render the real `PageHeader` (their titles are static) and a `PageSkeleton` shaped like the body: a table with N rows, a canvas.
  - **Detail pages** (`[id]/loading.tsx`) get no route params and their title comes from the read, so they render a header skeleton: the static breadcrumb parent ("Entities ›" or "Queries ›"), and an `h1`-height title placeholder and description line at the final header's height.
  - **No root `src/app/loading.tsx`.** It wraps every route. In `upgrade-admin-ui-next-16`'s investigation (its design, Context table), it made 3 of 30 row clicks to `/queries/<id>` hang on Next 15.5, and it was never stress-tested on 16. The overview streams per card instead (D8).
  - **`make hydration-stress` runs as soon as the page frame lands** (task 5.6), not only at the end. A segment that reproduces a hang loses its `loading.tsx` (see Risks).
  - Skeleton blocks have the final element's height, so swapping in content doesn't move anything. That's what keeps layout shift under the 0.01 target.
  - Shimmer is off under reduced motion.
- **`error.tsx`** (root and per segment): an `ErrorState` with "Couldn't load this page", Retry, "Check service status" and a reference ID.
  - **Retry has to re-fetch.** A bare `reset()` only re-renders the client boundary with the cached failed server payload, so it doesn't recover from a Server Component error. Retry runs `startTransition(() => { router.refresh(); reset(); })`.
  - **Service status** links to `/help`, not to `docs/`, because the admin UI image ships no `docs/` (see `services/admin-ui/Dockerfile`), and GitHub links break in air-gapped deployments.
  - **The reference ID** is `error.digest`, which matches the server log line. When there's no digest (a client-side error), the boundary shows a short random ID and logs it with the error to the browser console, so a support conversation still has something to quote.
  - Next hides server error messages in production, so the boundary can't name the failing service. Where a page catches a failure itself (the overview cards, D8), the message does name the service.
  - Turning silent `[]` returns into "could not load" states on the list pages is `redesign-admin-data-pages`.
- **`not-found.tsx`:** "We couldn't find that page", with links to Overview, Help and the palette. `forbidden.tsx` moves into the same frame and keeps `PermissionDenied`.
- **`EmptyState`:** an icon, a title, one sentence and a primary action. It's the pattern the follow-up slices use, and the overview uses it now.

### D8. The overview page

```text
EMPTY STACK (no entities, no audits)
┌ Overview ───────────────────────────────────────────────────────────┐
│ What's in your catalogue and how it's being used.                   │
│ ┌ Get started ────────────────────────────────────────────── 0 of 2 ┐ │
│ │ ○ Ingest a repository        Add a git repository on Ingestion  › │ │
│ │ ○ Connect an AI tool         Point Claude Code, Claude Desktop  › │ │
│ │                              or Cursor at openCG and ask it a     │ │
│ │                              question                             │ │
│ │   Meanwhile: try a vector search                                › │ │
│ └───────────────────────────────────────────────────────────────────┘ │
│ ┌Entities┐┌Queries┐┌Candidates┐┌Connectors┐   (zeros, still linked)   │
└─────────────────────────────────────────────────────────────────────┘
```

- **Cards:** each card is its own async server component inside a `Suspense` boundary with its own skeleton. A failed read renders that card's `ErrorState` ("Couldn't reach ingestion"), and the other cards render normally. That's today's "degrades gracefully" behaviour, applied to every card.
- **Reads that report failure.** Today every list read in `src/lib/api.ts` turns a non-OK answer into `[]` or `{ items: [], total: 0 }`: `listRecentAudits`, `listEntities`, `listConnectors`, `listRecentRuns` and `listGraphEdges`. So a `try/catch` around them would never see a 502 from a stopped ingestion service.
  - The overview gets its own read helpers in `src/lib/overview-reads.ts`, each returning `{ ok: true, data } | { ok: false, service, status }`. They map a non-OK status or a refused connection to `ok: false`, and the existing functions keep their behaviour for the other pages.
  - Each helper is wrapped in React's `cache()`, so the stat card, the chart and "Recent queries" share one `/audit/recent` read per request, and the entity card and top sources share one `/entities` read. There are no duplicate requests.
  - **Auth interrupts still work.** The helpers still go through `pageRead()`, so a 401 still becomes `redirect()` to sign in and a 403 becomes `forbidden()`. Any `catch` calls `unstable_rethrow(error)` from `next/navigation` first, so those navigation errors are never swallowed into a card error.
  - vitest covers a 502, a refused connection, a 401 (redirect thrown) and a 403 (`forbidden` thrown), and checks that two cards make one request.
- **No shift as cards resolve.** The card grid and the chart have fixed heights, and the variable-length panels (recent queries, recent runs, top sources) reserve a `min-height` for their row count in the skeleton and the loaded state. So a region that resolves early doesn't push one that resolves later.
- **Honest labels:** "Entities" (the total), "Queries · last 100 audited", "Candidate relationships" and "Connectors · supported of configured". "Top sources" says "among the latest 200 entities". Each card links to its page with a filter where one exists.
- **New panels from existing reads:** "Recent queries", the five newest rows from the same `/audit/recent` read, and "Recent ingestion runs", the three newest from `/ingestion/runs/recent`, which already exists.
- **Getting started:** shown while there are no entities or no audit rows. It has two steps, both tracked from server data:
  1. **Ingest a repository:** done when entities > 0. Links to `/ingestion#run-now`.
  2. **Connect an AI tool and ask it a question:** done when an audit row exists. Only `POST /retrieve`, which MCP tools call, writes audit rows. Links to `/help#connect`.

  A vector search isn't a tracked step, because `POST /search/vector` writes no audit row (`src/app/vectors/page.tsx` and `docs/OPERATIONS.md`, "Vector search"), so the step could never complete. It's offered as "Meanwhile: try a vector search". There's no `make` command and no link into `docs/` in the UI copy.
- **First-run measure:** from an empty stack, a new user reaches a vector-search result in four clicks or fewer without opening a terminal. The e2e stack is always seeded (smoke runs first), so this is a manual walkthrough on an empty stack in a separate compose project, recorded in the pull request (task 6.3), not an automated test.

### D9. Mode and identity display

- **`ModeBanner`** replaces `UnauthenticatedBanner`. It's one line, `role="status"`, stays on every page in `none` mode, and has a "Why?" disclosure with today's full explanation. The text "Unauthenticated mode — local use only." stays, so the existing banner e2e and the in-flight requirement hold.
- **User display.** `oidc` shows the principal's initial avatar, name and roles. They're role names only; what each role allows comes with `add-permission-aware-admin-actions`. Sign out submits the existing sign-out form (D4).
- **Spec changes.** These are MODIFIED deltas of `add-identity-and-opa`'s "Sign-out and signed-in user display" and "Unauthenticated-mode banner" requirements, not new requirements beside them. `openspec validate --strict` passes now. Archiving is refused until `add-identity-and-opa` is archived and those requirements are in the baseline, which is the order tasks.md already sets.
- **Permission messages.** `PermissionDenied` moves to the status tokens and keeps its text.

### D9a. Help and status page (`/help`)

The UI's guidance has to work where the admin UI runs. That can be an air-gapped deployment, and the image ships no `docs/`. So the error states, the getting-started checklist and the user menu link to an in-app page rather than to files. It's a server component built only from existing reads:

- **Service status:** the pipeline's `/readyz` (as `getReadyz` does today), and ingestion through `/ingestion/connectors`. Each shows "Answering" or "Not answering", using the same result-returning reads as the overview.
- **Connect an AI tool** (`#connect`):
  - When `OPENCG__MCP__PUBLIC_URL` is set (it's in `.env.example`; compose passes it to the admin UI), the MCP server URL with a copy button.
  - Otherwise, where to find it.
  - Short steps for Claude Code, Claude Desktop and Cursor, written to match `docs/MCP.md`.
- **Keyboard shortcuts:** rendered from the shortcut map.
- **Optional external links:** the hosted `docs/DEMO.md#3-connect-an-ai-tool` and `docs/OPERATIONS.md#running-stack`. Both anchors were checked against today's headings, and they're marked as external.

It's reached from the user menu, the palette (`G H`), the error states and the checklist. It isn't in the main navigation, so the six links and their order don't change.

### D9b. Hydration-safe dates and platform labels

`make hydration-stress` runs its browsers in `Pacific/Auckland`, so any text that depends on the clock, the time zone or the OS differs between the server and the client.

- **Timestamps:**
  - New timestamps, including relative ones such as "2m ago", are formatted in server components only. Server components aren't re-rendered on the client.
  - Client components receive the formatted string, or keep the existing pattern (`suppressHydrationWarning` on the date element, as `EntityDetail.tsx` does).
  - The page frame adds no client-rendered dates.
- **Platform labels:** the modifier key comes from the `data-platform` attribute (D6), never from React state on the first render.

### D10. Accessibility, layout and responsive gates

| Gate | Where | Pass condition |
|---|---|---|
| Axe on WCAG 2.2 A and AA rules (`wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa`, `wcag22aa`) | `e2e/a11y.spec.ts`: every route, `/help`, an error state and a not-found page × light and dark | No `serious` or `critical` violations outside `e2e/a11y-exceptions.ts` (below); others reported in the test output |
| Token contrast | vitest `tokens.test.ts` | Every used pair meets its ratio in both themes |
| Layout shift | `e2e/layout.spec.ts`: a `PerformanceObserver` (`layout-shift`, buffered, excluding input-driven shifts) on every route, at desktop and 360 px | Cumulative score below 0.01 after the page settles |
| Phone width | the same spec at 360 × 740 | `scrollWidth <= clientWidth` on the page; the drawer opens and navigates |
| Keyboard | `e2e/keyboard.spec.ts` | Skip link, palette, each `G` shortcut, `/`, `?`, `[` and `Esc` work with no mouse; focus is always visible |
| Target size | axe `target-size` (WCAG 2.5.8) | Icon buttons at least 24 × 24 px |
| Reduced motion | e2e with `reducedMotion: "reduce"` | `--duration-*` resolve to `0ms`; there are no running animations |

Below the Core Web Vitals "good" limit of 0.1, a layout shift under 0.01 isn't visible. We hold the stricter number because the owner asked for no layout shift.

**How the gates apply to pages this slice doesn't redesign.** The other pages keep their bodies until the follow-up slices, so the gates are scoped honestly instead of quietly relaxed.

- **Small fixes that land here,** because each is mechanical and changes no layout or behaviour:
  - labels for `VectorExplorer`'s query and `top_k` inputs (`VectorExplorer.tsx:95-110`), the entity filters and freshness select (`entities/page.tsx:49-70`) and the Concepts search (`graph/page.tsx:74`). The `top_k` label is removed from `redesign-admin-graph-and-vectors`' Problem;
  - `dialog.tsx:47` and `sheet.tsx:67` close buttons enlarged to 24 × 24 px or more;
  - a visible focus ring on `FilterChipBar.tsx:32`, replacing `focus-visible:outline-none`;
  - `--fg-dimmed` replacing `opacity-55` (`EntityRow.tsx:23`) and `opacity-70` (`ConnectorCard.tsx:13`);
  - overflow containment: `AuditRecordView.tsx:64` (`grid-cols-1 sm:grid-cols-3`), `CandidateEdgeRow.tsx:53`, the graph tab bar (`graph/page.tsx:35`, scrolling horizontally), the vocabulary form (`GraphActions.tsx:85`, wrapping), and `VectorExplorer.tsx:94` and `:123` (wrapping), plus the wide lists.
- **Phone width and layout shift** are strict on every route. With the fixes above, no route needs an exception.
- **Axe** is strict on the shell landmarks (every route), the overview, `/help`, the error state and the not-found page.
  - On the other routes, a `serious` or `critical` violation inside the page body whose fix needs that page's redesign may be listed in `e2e/a11y-exceptions.ts`, as `{ route, rule, target, roadmapItem }`.
  - The spec fails on any violation not listed, and on any listed entry that no longer occurs, so the file only shrinks.
  - `redesign-admin-data-pages` and `redesign-admin-graph-and-vectors` must empty their routes' entries before they ship.
  - The file is expected to be empty or close to it after the fixes above; the pull request lists any entries with a reason each.

### D11. Storybook

- Every new component has stories for its states: default, empty, loading, error, collapsed and signed-in, as each applies.
- The existing theme toolbar renders each one in both themes.
- A `Foundations.stories.tsx` (title "Foundations/Tokens") shows the colour, type, spacing, radius, elevation and motion tokens from the CSS variables, so it can't drift.
  - It's a stories file, not MDX, so the existing `stories` glob in `.storybook/main.ts` (`../src/**/*.stories.@(ts|tsx|mdx)`) picks it up.
  - The `WithTheme` decorator toggles `.dark` for it like any story. A plain MDX page would be neither matched nor themed.
- `@storybook/addon-a11y` runs in the panel.
- `.storybook/preview.tsx` imports the Fontsource CSS and wraps stories in the `TooltipProvider` (D2).

### How this change is measured

It isn't part of the benchmark programme and adds no benchmark rows. It's kept when:

- every gate in D10 passes in CI, with the exceptions file as described;
- the palette coverage test passes;
- `make e2e`, `make smoke` and the full `make hydration-stress` (7 × 30) are green, after the page frame lands and again at the end;
- the owner accepts a walkthrough of the shell, palette, overview and help page in both themes and at phone width.

### Slices

```mermaid
flowchart LR
  A["redesign-admin-ui<br/>tokens · shell · palette · page frame · overview · help"] --> B["redesign-admin-data-pages<br/>entities · queries · ingestion"]
  A --> C["redesign-admin-graph-and-vectors<br/>graph · vectors"]
  A --> D["add-permission-aware-admin-actions<br/>allowed actions from OPA"]
  E["add-identity-and-opa (shipped)"] --> D
```

## Risks / Trade-offs

- **[Selectors in e2e and hydration-stress break with the new markup]** → Keep heading text, link names, banner text and the "Signed in as <principal>" label exactly. The tests that do change are listed in D4 (theme menu, Sign out in the menu) and D7 (detail headings). Run the full `make hydration-stress` after phase 5 and before merging.
- **[A segment `loading.tsx` brings back the Next 15.5 navigation hang]** (`upgrade-admin-ui-next-16`'s design: a root `loading.tsx` hung 3 of 30 `/queries/<id>` clicks) → There's no root `loading.tsx`, and the stress run happens right after the frame lands. If a segment reproduces a stuck navigation, remove that segment's `loading.tsx`, keep its static header in the page, record the result in this design, and file it against Next.
- **[The map's detail panel shifts the toolbar]** `GraphExplorer.tsx:296` mounts `<aside className="lg:w-80">` only after the detail fetch resolves, which narrows the canvas column by 320 px. → When there is an initial focus, the 320 px column is reserved from the first render, with a panel skeleton until the detail arrives.
- **[The layout-shift target is flaky on chart pages]** → Tremor renders charts after mount, so the skeletons reserve their final heights and the chart containers have fixed heights. Fonts load through `next/font/local` with metric-matched fallbacks. Measure after `networkidle` plus one animation frame. If 0.01 proves unstable on CI hardware, the proposal comes back to the owner rather than quietly loosening the threshold.
- **[Tremor's class names change in a later 3.x]** → The flat `chart-N` colours rely on Tremor's shade-less path for non-base colours (3.18.7). A Storybook story and the overview e2e check that a chart's bars carry a `fill-chart-1` class. If an upgrade breaks that, the fallback is to point Tailwind's `indigo` shades at the chart tokens for this app only.
- **[Single-key shortcuts clash with assistive technology or browser keys]** (screen-reader browse mode, Firefox's `/` quick find) → They never fire in fields, they can be turned off (WCAG 2.1.4), and `/` only takes effect on pages that declare a search field.
- **[A Linear-like look reads as copying]** → We use only general patterns (palette, sidebar, density). We take no Linear assets, screens, icons or copy, and the accent and logo are openCG's.
- **[Bundle weight]** → `cmdk` is loaded lazily on first palette open, and Inter is loaded as one Latin variable file. Compare `next build`'s first-load JS per route before and after, and say in the pull request if it grows more than 10%.
- **[Scope creep into page bodies]** → Non-overview pages get tokens, the frame and the small fixes listed in D10 only. Anything more goes to the follow-up slices, through the accessibility exceptions file if it blocks a gate.
- **[Characters outside Latin render in the fallback font]** → This affects only text such as names in other scripts in catalogue data, which is acceptable for an admin tool. If it matters, Latin Extended becomes a second `next/font/local` family later.

## Migration Plan

There is no data or API change. One optional setting, `OPENCG__MCP__PUBLIC_URL`, is now passed to the admin UI; without it, `/help` explains where to find the MCP URL. The new cookie (`opencg_sidebar`) and `localStorage` keys (`opencg.shortcuts`, and the existing `theme`) are optional, and their absence means the defaults. Roll back by reverting the pull request. Operators see the new UI on the next admin UI image.

## Open Questions

These don't change the specs or the task list; the token names, logo slot and palette stay the same whatever the answers.

1. **Brand colour.** Keep today's indigo, or use an openCG or Electric Mind colour? Only the `--brand*` values change.
2. **Logo.** Is there a vector (SVG) source for the openCG mark? The repository has only PNGs (`docs/assets/opencg-logo.png`, a dark tile, and `docs/assets/opencg-mark-white.png`). Until there is one, the sidebar uses the white mark, copied to `public/brand/`, on a dark tile in both themes.
3. **Product name in the UI.** "openCG" (as in the docs) or "Open Context Graph" in the sidebar header?
4. **Other reference products** besides Linear (for example Vercel's dashboard or Raycast) whose details the owner likes, for the follow-up slices.
5. **Density.** One density for now. Does the owner want a "comfortable" option later?
