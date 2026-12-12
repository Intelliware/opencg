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
- Any pipeline, ingestion, MCP or wire-type change. The only configuration changes are:
  - passing `OPENCG__MCP__PUBLIC_URL` to the admin UI, with the MCP server's default;
  - a test-only flag in the e2e overlay (D10).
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
| `cmdk` (runtime, about 1.1.x, MIT) | The command palette: fuzzy filtering, grouping, and combobox and listbox ARIA with keyboard handling. It renders inside our Radix Dialog, so it's the pattern shadcn/ui uses for its "Command" component, and it supports React 19. It is imported statically (D5). | **kbar**: heavier, ships its own animation and portal, and is less actively maintained. **Hand-rolled combobox**: the accessibility details (active descendant, announcements) are easy to get wrong. **Radix alone**: it has no command or combobox primitive. |
| `@fontsource-variable/inter` (runtime, OFL-1.1) | Inter Variable, self-hosted from `node_modules`, so no network at build time. **The app** loads its single Latin `wght` file through `next/font/local` with `weight: "100 900"` and `variable: "--font-sans"`, and puts the variable class on `<html>`. Without `weight`, no `font-weight` range is emitted. `src` is a relative path, which in this pnpm workspace goes through a symlink into the root `node_modules`; task 1.2 confirms that Turbopack's `next build` resolves it, and the fallback is copying the file into `src/fonts/` at install time. That generates a metric-matched fallback, so text doesn't shift when the font loads. Only one file is used, because Fontsource splits Latin and Latin Extended by `unicode-range`, which `next/font/local` can't express per source; characters outside Latin use the fallback. **Storybook** (react-vite, with no `next/font` transform) imports `@fontsource-variable/inter/wght.css` in `preview.tsx` and sets `--font-sans: "Inter Variable"`. Both resolve the same `font-sans` token. | **`next/font/google`**: fetches at build time, which fails in air-gapped bank builds and egress-less Docker builds. **A vendored `.woff2`**: works, but adds a binary that someone has to update by hand. **The system font stack**: different metrics on each OS, which defeats the density and the layout-shift target. |
| `@radix-ui/react-tooltip` (runtime, MIT) | Shortcut hints on the nav and icon buttons, and disabled-state reasons later (`add-permission-aware-admin-actions`). It's the same family and versioning as our other Radix packages, and works with keyboard focus. One `TooltipProvider` wraps the app in `layout.tsx` and the stories in `.storybook/preview.tsx`. | **`title` attributes**: no keyboard or touch access and no delay control. **A custom tooltip**: positioning and collision handling would be ours to maintain. |
| `@axe-core/playwright` (dev only, MPL-2.0) | The WCAG 2.2 A and AA rules on every route and theme inside the existing e2e suite. | **Lighthouse CI** and **pa11y**: a separate runner and server, and slower; neither adds rules beyond axe. |
| `@storybook/addon-a11y` (dev only, MIT, 8.6.x to match Storybook) | An accessibility panel on every story for authors and reviewers, set to the gates' WCAG tags. The gate itself is `make storybook-a11y` (D10): the existing Playwright and `@axe-core/playwright` against the static build, served by a small Node script, in CI's `static` job with the stack job's cached Chromium. | **`@storybook/test-runner`** to gate stories: another runner and dependency for what Playwright and axe, already in the repository, do against the static build. **No story gate**, as first planned: Tremor's legend findings render on no page, so only a story gate can track them in the exceptions file (D10). |

We also rejected, and don't add:

- **framer-motion:** about 30 kB+ for transitions that CSS and `tailwindcss-animate`, which we already have, handle.
- **react-hotkeys-hook and tinykeys:** our shortcut handler is about 80 lines with sequence support, unit-tested, with no global key map to fight.
- **Radix Themes, MUI, Mantine and Chakra:** each brings its own theme layer or CSS-in-JS runtime that would duplicate our tokens and fight Tailwind.
- **A Tailwind 4 upgrade:** its CSS-first configuration is a migration of its own, and Tremor 3 expects the v3 configuration. If wanted, it's a separate change.
- **Replacing Tremor:** charts aren't the problem. Binding Tremor to our tokens (D3) fixes the drift.

Versions are pinned exactly when the change is implemented, after checking advisories, as with the rest of `package.json`. The pinned set is `cmdk@1.1.1`, `@fontsource-variable/inter@5.3.0`, `@radix-ui/react-tooltip@1.4.1`, `@axe-core/playwright@4.14.1` and `@storybook/addon-a11y@8.6.19`. `pnpm audit` reports no advisory that these introduce: the two findings whose paths run through `@storybook/addon-a11y` reach `esbuild@0.21.5` and `ws@8.21.0` by way of `@storybook/core@8.6.19`, which the existing `storybook` devDependency already pins at the same versions in the base lockfile.

Two things that task 1.2 left open resolved in favour of the simpler option:

- **Turbopack resolves the relative, pnpm-symlinked `src` path.** `next build` emits the font with `font-weight: 100 900` and an `Arial`-matched fallback, offline as well as online, so the `src/fonts/` copy is not needed.
- **Storybook sets `--font-sans` in CSS, not JavaScript.** Setting it from the theme decorator's effect left `font-family: var(--font-sans), …` invalid for the first paint, which drops the whole declaration and renders the story in the browser default. A three-line `.storybook/preview.css` sets the token at parse time instead, and covers docs pages and portals too.

### D3. Semantic tokens as CSS variables, read by everything

`globals.css` defines HSL-channel variables (the shadcn convention we already use) under `:root` and `.dark`:

- **Surfaces:** `--bg`, `--bg-subtle`, `--panel`, `--elevated`, `--overlay`.
- **Text:** `--fg`, `--fg-muted`, `--fg-subtle`, `--fg-dimmed` (tombstoned and unsupported rows, replacing `opacity-55` and `opacity-70`; it still meets 4.5:1), `--fg-on-brand`.
- **Lines:** `--border`, `--border-strong` (input outlines, 3:1 or more), `--ring` (focus, 3:1 or more).
- **Brand:** `--brand`, `--brand-hover`, `--brand-subtle`. `--primary` is an alias of `--brand`. The brand colour is deliberately not called `--accent`: shadcn's `--accent` is the neutral hover and focus surface used by `button.tsx` (outline and ghost), every `dropdown-menu.tsx` item, `dialog.tsx`'s close button, and the hover state of `EntityRow`, `QueryRow`, `ConceptRow` and `ConceptSearch`. It stays neutral, or every hovered row and menu item would turn brand-coloured.
- **Status:** `--success`, `--warning`, `--danger` and `--info`, each with `-fg` and `-subtle` pairs. These replace the 30 lines of raw palette classes and hex values in 17 authored files, the graph canvas included.
- **Charts:** `--chart-1` to `--chart-5`.
- **Shape and motion:** radius (`--radius-sm` 4 px, `--radius` 6 px, `--radius-lg` 8 px), elevation (`--shadow-1` to `--shadow-3`), and motion (`--duration-fast` 120 ms, `--duration-base` 180 ms, `--ease-out`). Both durations are `0ms` under `prefers-reduced-motion: reduce`.
- **Motion in the vendored primitives.** Tokens alone don't stop animations that hard-code their own timing. `sheet.tsx` uses `duration-500` and `duration-300`. `dialog.tsx:41` hard-codes `duration-200`. `dialog.tsx`, `dropdown-menu.tsx` and `select.tsx:78` use `tailwindcss-animate`'s `animate-in` and `animate-out`, and `skeleton.tsx` uses `animate-pulse`. Two kinds of motion are treated differently:
  - **Enter, exit and interactive transitions** (overlays, menus, the drawer, the palette, hover and focus) take at most 200 ms.
    - Tailwind's `transitionDuration` default and the `duration-*` classes used by the sheet, dialog, dropdown menu and select are mapped to the motion tokens; `tailwindcss-animate` reads its duration from those classes.
    - The sheet's 500 ms and 300 ms become `duration-base`, and `dialog.tsx`'s literal `duration-200` becomes the token.
  - **Ambient loading motion** (the skeleton shimmer) stays slow: one cycle every 1.5–2 s.
    - Capping it at 200 ms would make it flash at 5 Hz or more, against WCAG 2.3.1 (Three Flashes).
    - Tailwind's `animate-pulse` shorthand ignores `animationDuration`, so `skeleton.tsx` uses its own `animate-shimmer` keyframes at 1.6 s.
  - **Under `prefers-reduced-motion: reduce`,** `globals.css` sets `animation: none !important` and `transition-duration: 0ms !important` on every element. Radix's `Presence` treats `animation-name: none` as "no exit animation" and unmounts at once. The reduced-motion e2e checks that dismissal still works by opening and `Esc`-closing each overlay (D10).
  - **Scope:** "motion" here means CSS transitions and animations and the Web Animations API, which `document.getAnimations()` can see. The map's force simulation is a canvas loop that settles the layout, not decoration, and it stays. Under reduced motion, `zoomToFit` runs with a 0 ms duration instead of 400 ms.
- **Type scale:** 12, 13, 14, 16, 20 and 24 px, on Inter Variable.

The existing shadcn names (`--background`, `--foreground`, `--primary`, `--muted`, `--accent`…) keep their meanings and become aliases of the new tokens, so vendored primitives keep working.

Each consumer reads the tokens its own way:

- **Tailwind:** colours map to `hsl(var(--token) / <alpha-value>)`.
- **Tremor:** its `tremor.*` and `dark-tremor.*` keys point at the same variables.
  - For a colour that isn't one of Tailwind's base palette names, Tremor 3.18.7 (`getColorClassNames` in `dist/lib/utils.js`) emits shade-less classes such as `fill-chart-1`. So Tailwind gets flat colours `chart-1` to `chart-5`, each `hsl(var(--chart-N) / <alpha-value>)`.
  - Charts pass `colors={["chart-1"]}`, in `src/app/page.tsx`, `StatCard.tsx` and `BreakdownCard.stories.tsx`.
  - The `safelist` shrinks to `(bg|text|border|ring|stroke|fill)-chart-[1-5]`, with the `hover:` and `data-[selected]:` variants Tremor 3.18.7's `getColorClassNames` emits (not `ui-selected:`).
- **The graph canvas:** reads tokens with `getComputedStyle` when the theme changes.

An ESLint rule (`no-restricted-syntax`) checks every string `Literal` and `TemplateElement` in authored `.ts` and `.tsx`, not just `className`. About half of today's raw colours sit in helper return strings (`EntityRow.tsx` `freshnessClass`, `ConceptDetail.tsx`), status objects (`IngestionRunRow.tsx`) and canvas constants (`GraphExplorer.tsx` `COLORS`).
- **It fails on:**
  - raw palette classes, `\b(?:[a-z-]+:)*(text|bg|border|ring|fill|stroke|from|to|via|outline|decoration|divide|placeholder|caret|accent|shadow)-(slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)-\d{2,3}\b`;
  - hex colours, matched only as a whole literal (`^#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$`) or in an arbitrary class value (`\[#[0-9a-fA-F]{3,8}\]`).
- **It doesn't flag** `#run-now`, or `#418` in a comment or a longer string.
- **Out of scope:** `src/components/ui/**`, `*.stories.tsx` and tests.
- **Proof:** a vitest runs the rule on fixtures that must and must not match.

A vitest suite computes WCAG contrast for every token pair the UI uses, in both themes: text 4.5:1, large text and UI boundaries 3:1, the focus ring 3:1 against its neighbours. Axe only sees what's on screen; this test covers states and themes axe never renders.

`--brand` stays at today's indigo hue, as the owner decided (Decisions by the owner, 1). The token names stay the same if the colour ever changes.

Two values moved when the contrast test was written:

- **Light `--warning` is a deeper amber than amber-500.** A status dot carries meaning, so it needs 3:1 against the surface, and no amber light enough to read as amber at 50% lightness reaches 2.2:1 on white. `--warning-fg`, the text colour, was already darker and did not move.
- **`--border-strong` is a mid grey, not a light hairline.** WCAG 1.4.11 asks 3:1 of an input outline, which the shadcn default (`240 6% 90%`) misses by a wide margin. `--border` keeps the light hairline for decorative separators, which the rule does not cover.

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

AFTER (1440 px, none mode; the overview body shown is the one `redesign-admin-overview` builds)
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
    - The brand header is not a link, so `Sidebar.test.tsx:12` (`getAllByRole("link")` returns the six page names) still holds; Overview is one keystroke (`G O`) or one click away.
    - The mark is an `<img>` with explicit `width` and `height`, so it reserves its box before it loads.
  - **The mark:** `docs/assets/opencg-mark-white.png` is copied to `public/brand/opencg-mark-white.png` and shown on a dark tile in both themes. `src/proxy.ts`'s matcher exempts `brand/`, so it loads before sign-in, as `opencg-logo.png` does today; `proxy.test.ts` covers it.
  - **Navigation:** the six links keep today's order, now grouped: Overview, then **Explore** (Graph, Vectors, Entities), then **Operate** (Queries, Ingestion). Each has a lucide icon and `aria-current="page"` when active.
    - Shortcut hints live only in a Radix tooltip outside the link, never in its text, so the link's accessible name is exactly the page name.
    - `e2e/navigation.spec.ts:61` and `scripts/hydration-stress.cjs:169` (`{ name, exact: true }`) still match.
    - The desktop sidebar stays an `<aside>`, which `hydration-stress.cjs:168` scopes its clicks to.
  - **Footer:** the user menu.
- **Collapsing:** `[` or the collapse control shrinks the sidebar to a 52 px icon rail. Link names stay the accessible names, and the tooltips show them.
  - The state lives in a cookie (`opencg_sidebar`) that the root layout reads on the server, so the server render matches the client. A `localStorage` read would mismatch on hydration.
  - Collapsing applies at 768 px and wider only. Below that there's no rail: the sidebar is the drawer, which always shows labels, whatever the cookie says. `[` does nothing on a phone.
- **`AppShell`, a client component.** `layout.tsx` is a server component, and today it hard-codes `md:ml-56` on `<main>`, so a client-side collapse couldn't move the content.
  - `layout.tsx` reads the session, the auth mode and the cookie, and passes `initialCollapsed`, `user` and `open` (`none` mode) to `AppShell`.
  - `AppShell` owns the collapsed state. It sets the content offset from it: 224 px expanded, 52 px collapsed, 0 below 768 px.
  - It renders the sidebar, the phone top bar and drawer, `ModeBanner`, `<main id="main" tabIndex={-1}>` (the skip link's focus target) and the hidden `#signout-form`.
  - From phase 4 it also mounts the shortcut handler, the palette and the shortcuts dialog. Phase 3 lands the shell without them, so its tests don't depend on components that don't exist yet.
  - `AppShell.stories.tsx` covers expanded, collapsed, phone, `none` and `oidc`.
- **User menu** (Radix dropdown; it replaces the footer row's loose buttons). `UserBadge` becomes the trigger's visible content:
  - **The accessible name moves to the trigger.** Today `UserBadge.tsx:14` puts `aria-label="Signed in as <principal>"` on a role-less `div`. That's an axe `aria-prohibited-attr` violation (serious, WCAG A) on every page, and inside a button it wouldn't name the button.
    - So the `aria-label` moves to the `<button>` trigger: "Signed in as <principal>" in `oidc` mode, or "Local mode, not signed in".
    - `UserBadge` loses its `aria-label` and becomes presentational (avatar, name and roles), with `UserBadge.test.tsx:9` updated to find the text.
    - `getByLabel("Signed in as …")` in `e2e/auth.spec.ts` (lines 39, 84 and 103) and `e2e/global-setup.ts:44` then match exactly one element, the button.
  - **In the 52 px rail,** `UserBadge` has a `compact` mode: the avatar only, with the name and roles in the trigger's tooltip. The trigger keeps its `aria-label`.
  - **Items:** a theme radio group (Light, Dark, System), "Keyboard shortcuts ?", "Help and status", and Sign out in `oidc` mode only.
  - **Sign out stays a form post.** `POST /api/auth/signout` answers with a cross-origin 303 to the identity provider's end-session endpoint (`src/app/api/auth/signout/route.ts:29`). A `fetch()` can't follow that (CORS), and a `<button>` nested inside a menu item is a nested-interactive axe violation.
    - So the shell renders one hidden `<form id="signout-form" method="post" action="/api/auth/signout">`.
    - The menu item's `onSelect` and the palette's Sign out command call `form.requestSubmit()`.
    - The browser follows the redirect as it does today, and the same-origin check in `src/proxy.ts` passes.
  - **Tests change with it:**
    - `auth.spec.ts:57` opens the user menu, then clicks the "Sign out" menu item;
    - `auth.spec.ts:134` (`none` mode) opens the menu and asserts that it has no Sign out, so the check no longer passes vacuously;
    - `auth.spec.ts:39,84,103` and `global-setup.ts:44` keep their `getByLabel` calls, which now resolve to the trigger;
    - `Sidebar.test.tsx` opens the menu and asserts the item and the form's `action`;
    - `UserBadge.test.tsx` asserts the visible text, not a label.
  - **The trigger sits over the badge, not around it** (changed in task 4.4, when axe ran on the built stories). A name must contain the visible text inside its control (WCAG 2.5.3, axe `label-content-name-mismatch`), and axe counts text marked `aria-hidden` as visible. So "Signed in as alice" could not wrap an avatar letter and a roles line. The trigger is an empty button stretched over the row, with the badge beside it in the DOM. The name stays exactly as specified, the whole row still opens the menu, and the badge reads as text the button sits on.
  - **The menu is not modal.** A modal Radix menu hides the rest of the page with `aria-hidden` while its trigger stays focusable (axe `aria-hidden-focus`), on a surface D10's gate may not exempt. Esc and an outside click still close it; Radix keeps Tab inside a menu, modal or not.
  - **The focused item carries the `--ring` colour.** The hover surface alone is about 1.1:1 against the menu, so a keyboard user arrowing through it saw nothing move. Items add an inset ring (`focus:`, inset so the menu's overflow cannot clip it), and the token test checks `--ring` against the menu surface. Radix focuses the item under the pointer as well, so the ring marks the current item for mouse users too, as the palette's ring does for its active result.
- **Below 768 px:** a 48 px top bar (menu button, mark, palette button) and the sidebar as a Radix sheet drawer, as today.
- **Content:** a 1280 px maximum width with 24 px gutters (16 px below 768 px). Wide tables scroll inside their own container, never the page.
- **Skip link:** "Skip to content" is the first focusable element and moves focus to `<main id="main" tabIndex={-1}>`. It handles its own click rather than leaving the jump to the browser, which moves focus to a `tabindex="-1"` fragment target in Chrome but not everywhere, and which would leave `#main` in the history.

Three things settled while the shell was built:

- **`src/lib/nav.ts` is the one list of pages.** The six items, their icons, their groups and the second key of their `G` chord live there, and the sidebar reads it. D6's shortcut map and D5's command registry read the same file, so a seventh page cannot reach one of the three and miss the others.
- **The `⌘K` hint in the sidebar was a literal until D6's `Kbd` existed.** Task 4.2 replaced it. `Kbd`'s box is as wide as "Ctrl K" on every platform, so the control's padding and gaps were tightened to keep "Search or jump to…" whole at 224 px.
- **The user menu's and the banner's links to `/help` are not prefetched.** Each is one choice among several that a reader rarely takes, so the request would usually be wasted. It also keeps the e2e suite's "no failed requests" check honest between this slice and D9a, which is what creates the page.

### D5. The command palette: a static registry, no network

`src/lib/commands.ts` exports the command registry: `{ id, title, group, keywords, shortcut?, href? | run?, when? }`. The palette (`CommandPalette`, which is `cmdk` in our Radix Dialog) renders the registry filtered by `when` (the auth mode).

- **Static import, not lazy loading.** The reviewers differed: one asked for a static import, the other for keeping lazy loading and narrowing the test to API requests. We import `CommandPalette` statically.
  - **Why:** a lazily loaded palette fetches a JavaScript chunk on the first `⌘K`. That's a visible delay on a slow link, and a failure if the admin UI's origin hiccups mid-session. The palette is the keyboard user's main way around, so it should work the first time from what's already loaded.
  - **The cost:** `cmdk` adds a few kB gzipped to the shared first-load bundle (measured in task 8.1 against the 10% budget).
  - **No hydration risk:** the dialog's contents aren't mounted until it opens.
  - So the spec can keep its strict promise: opening and filtering the palette makes no network request at all.

Commands in this slice:

| Group | Commands |
|---|---|
| Navigation | Go to Overview, Graph, Vectors, Entities, Queries, Ingestion (with their `G` shortcuts); Help and status `G H` |
| With the typed text | Search vectors for "…" → `/vectors?q=…` (the vector page runs it); Find concept "…" → `/graph?tab=concepts&search=…` (the Concepts tab already takes `search`) |
| Actions | Start a git ingestion run → `/ingestion#run-now`, focusing the repository field (see below); Switch to light, dark or system theme; Collapse or expand sidebar `[`; Keyboard shortcuts `?` (opens the shortcuts dialog); Sign out (`oidc` only, submits the sign-out form) |

"Primary action" has a fixed meaning: an entry in the registry that a page or the shell declares. The follow-up slices add their pages' actions, such as "Tombstone this entity" and "Promote candidate", to the same file. A unit test asserts that every navigation item and every declared page action is in the registry, and e2e runs each navigation command from the keyboard.

Its commands are static, which keeps it instant and safe in both auth modes.

**Focus after a command.** The palette is a Radix `Dialog`, whose `onCloseAutoFocus` returns focus to the opener. That's right for `Esc` and outside clicks, but wrong after a command that moves focus on purpose.
- When the palette closes because a command ran, `onCloseAutoFocus` calls `event.preventDefault()`, so focus goes where the command put it: the shortcuts dialog, the repository field, or the new page's `main`.
- `Esc`, outside clicks and the palette's own Close button (for touch and screen-reader users, who may have no `Esc` key) keep the default restore.
- "Keyboard shortcuts" closes the palette to open another dialog, and by the time that dialog looks for its opener the palette is gone and focus is on the body. So the command first hands the palette's saved opener over (`handOver()` from `useReturnFocus`), and `Esc` in the shortcuts dialog returns focus to the sidebar button.

**Navigation without prefetch.** Palette items aren't `next/link` `Link`s. A `Link` in the open dialog would be prefetched as soon as it renders, which is a network request. Items navigate with `router.push()` in `onSelect`, so opening and filtering the palette loads nothing.

**"Start a git ingestion run" focuses the field in both cases.**
- `RunNowPanel`'s input gets `id="run-now-repo-url"`, and its section has `id="run-now"`.
- **From another page,** the command runs `router.push("/ingestion#run-now")`. An App Router transition doesn't reliably focus a hash target, so `RunNowPanel` focuses its input in a mount effect when `location.hash === "#run-now"`.
- **Already on `/ingestion`,** a push to the same path doesn't remount the panel or fire `hashchange`, so the command focuses `#run-now-repo-url` directly and replaces the hash.
- `e2e/keyboard.spec.ts` covers both, plus the shortcuts-dialog focus.

**Scope of "every primary action".** In this slice the registry holds the shell's actions, navigation to every page, and the hand-offs listed above. Page actions such as tombstone, promote and merge are added by `redesign-admin-data-pages` and `redesign-admin-graph-and-vectors`, each with its own spec delta.

**The vector hand-off runs its first search on the server.** The reviewers offered two ways to fix the first design's client effect. Under `reactStrictMode: true` (`next.config.mjs:3`), its ref latch plus an aborting cleanup sent no search at all, and it ignored a second hand-off while already on `/vectors`. One reviewer suggested a keyed client effect; the other, a server search. We search on the server.
- **How it works:**
  - `vectors/page.tsx` reads `q`. When it's present, it runs the search through `vectorSearch` (`src/lib/api.ts:154`) inside `pageRead()`.
  - A 403 is caught inside the read's callback and returned as `initialDenied`, so it shows the inline `PermissionDenied`, not the forbidden page. A 401 is left to `pageRead()`, which sends the user to sign in.
  - Other failures become `initialError`.
  - The page renders `<VectorExplorer key={crypto.randomUUID()} initialQuery={q} initialHeld={…} initialResult={…} initialError={…} initialDenied={…} />`. The key is new on every server render, not the query: a search typed in the form leaves `?q=` unchanged, so a palette hand-off of that same `q` (a same-page navigation, which Next 16 refetches) would otherwise keep the typed search. A router refresh on `/vectors` also remounts it, with the server's results for `q`.
- **Only the admin UI or the user starts it.** A page GET carries no `Origin`, so the proxy's origin check passes it, and the `SameSite=Lax` cookie rides along on a cross-site top-level navigation (in `none` mode there is no cookie at all). A link on another site could otherwise make the admin UI spend an embedding call and write a query log row as the user. So the page searches only when `Sec-Fetch-Site` is `same-origin` (the palette's `router.push()`) or `none` (address bar, bookmark, reload), through `isOwnNavigation()` in `src/lib/auth/request.ts`. Otherwise, including `same-site` and a missing header, it passes `initialHeld`: the field is filled in, a line says the search hasn't run, and Search runs it through the proxy's checked POST.
  - *Alternative considered:* moving the hand-off to a POST (a form action or route handler). It would give up the server-rendered first results, or need a redirect carrying them, for no more protection than the header check gives the GET.
- **Why the server:**
  - There's no client effect, so StrictMode's double mount, abort races and `react-hooks/set-state-in-effect` don't apply.
  - The results are in the first render, so nothing shifts after mount. A client search would insert the results below a rendered page.
  - The route's `loading.tsx` skeleton covers the wait.
  - A second hand-off from the palette while on `/vectors` is a navigation to a new `q`. It re-renders the server page, and the new `key` remounts `VectorExplorer` with the new results.
  - A keyed client effect would fix the double request, but not the post-mount shift.
- **Later searches typed on the page** stay client-side through `/api/proxy/search/vector`, as today.
- **Tests:**
  - vitest renders the page with `q`, and checks one `vectorSearch` call and the results in the server output; that a `cross-site`, `same-site` or missing `Sec-Fetch-Site` only fills in the field; and that two renders give the explorer different keys;
  - e2e runs two palette searches in a row from `/vectors` and checks that each shows its own results, and repeats a hand-off after a search typed in the form.

The open palette:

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
│ ↑↓ to move · ↵ to run · esc to close               │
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
- **They can be turned off** in the shortcuts dialog (stored in `localStorage`), to meet WCAG 2.1.4 (Character Key Shortcuts) for speech-input and screen-reader users. The setting is read only after mount, inside the effect that attaches the `keydown` listener and in the dialog's toggle (`useSyncExternalStore` with a server snapshot of "on"). Nothing about it is rendered on the server, so a reload can't mismatch on hydration. A vitest covers turning it off, reloading, and the listener ignoring single keys.
- **One source:** the `?` dialog, the `/help` page, the tooltips and the palette hints all render from the map.
- **Docs:** the full table goes in a new `docs/ADMIN_UI.md`, which a vitest checks against the map. The README's Admin UI section gets one sentence (press `⌘K` / `Ctrl+K`, or `?` for every shortcut) and a link. That keeps the README clear of `check-docs`' 12-row table limit when later slices add shortcuts, and it follows `docs/STYLE.md` (reference material in `docs/`).
- **No hydration mismatch from the OS.** The modifier label (`⌘` or `Ctrl`) depends on the client's platform, so it can't be rendered differently on the server and the client.
  - A small inline script in `layout.tsx`, the same technique `next-themes` uses, sets `data-platform="mac"` or `"other"` on `<html>` before hydration (`<html>` already has `suppressHydrationWarning`).
  - `Kbd` renders both labels, in equal-width boxes, and CSS shows the matching one, so nothing shifts.
  - React never sees platform-dependent text.

Settled while the palette and shortcuts were built:

- **The palette orders results itself.** cmdk's filter is off; its scorer ranks the registry. Matching commands come first, best match first, and the hand-offs follow. So `ent` makes "Go to Entities" the active result, as the spec's scenario needs, while text that matches nothing leaves "Search vectors for …" at the top, as D5's sketch shows. The footer reads "esc to close", not "? for all shortcuts": in the palette's field, `?` is typed.
- **The palette and the shortcuts dialog return focus themselves.** A Radix dialog only returns focus to its own `Dialog.Trigger`, and these open from shortcuts, the sidebar, menus and each other. Without this, Esc left focus on the page body. Each remembers what had focus when it opened. A menu item is gone by the time the dialog closes, so its menu's trigger stands in; the page's `main` is the fallback. A command that does not move focus itself, such as a theme switch, hands it back to the opener too. A dialog opened as another closes (the palette over the shortcuts dialog) takes over that one's opener, and the one closing leaves focus alone. The phone drawer's trigger stops naming the drawer as soon as it starts to close, so the shell hands its menu button over when it opens the palette or the shortcuts dialog from the drawer.
- **The shortcuts dialog opens with focus on itself.** Its first control is the single-key switch, and a Space pressed straight after `?` would have turned shortcuts off.
- **The shortcuts dialog fits the viewport.** It is centred and fixed, so on a landscape phone or at high zoom its Close button and switch would clip off screen. It is capped at `calc(100dvh - 2rem)` and scrolls inside itself.
- **Tooltips are not animated.** Radix keeps a closing tooltip mounted until its running animation ends, and while mounted it takes Esc. A dialog opened by `?` or ⌘K within about 120 ms of focus landing on a control with a tooltip then needed Esc twice. The e2e suite moves that fast; so can a keyboard user.
- **The platform script stays inline,** as D6 planned. `next/script`'s `beforeInteractive` would run it only once Next's runtime loads, after first paint, so a Mac would see "Ctrl K" flip to "⌘K". When a server error makes React re-render the whole document in the browser, an inline script does not run again and React warns about it in development. `next-themes`' own script already does the same. Task 5.3 confirmed when that happens: an error boundary cannot catch on the server, so a render error goes to the nearest `<Suspense>` boundary, and only with none below the root is the whole document rendered in the browser. Every route has one (its `loading.tsx`, or the overview's own), so the document is kept; the shell also re-marks the platform after hydration if the attribute is ever missing.

### D7. One page frame: header, loading, error and not-found

- **`PageHeader`:** breadcrumbs (detail pages only), an `h1`, a one-line description, and an actions slot on the right. Each page also sets `metadata.title` (`"<Page> · openCG"`; detail pages use a `generateMetadata` such as "Audit #12 · openCG").
  - Existing heading text is kept exactly ("Knowledge graph", "Vector search", "Audit #N"…), so the e2e suite and the hydration check keep working.
  - **Detail pages hand their title to the header, so there's no duplicate:**
    - `AuditRecordView` drops its `<h2>Audit #{id}</h2>` (`AuditRecordView.tsx:51`) and its outcome badge moves into the header's actions slot. `getByRole("heading", { name: "Audit #N" })` in `navigation.spec.ts:43` and `queries.spec.ts:33,70` then matches exactly one `h1`.
    - `EntityDetail` drops its `h2` title (`EntityDetail.tsx:49`). The header's `h1` is the entity title (`entity.title ?? entity.source_uri`).
      - Its description is "`<source>` · `<classification>`", not the `source_uri`. The `source_uri` stays in its `Pair` (`EntityDetail.tsx:63`), so `e2e/entities.spec.ts:38,44` (`getByText(uri, { exact: true })`) still find exactly one match.
      - The title wraps (`break-words`) and is clamped to two lines visually; the full text stays in the `h1` and its `title` attribute. So its height is one or two lines, never more, and the placeholder reserves two.
      - The tombstone badge moves into the actions slot. It's rendered by the server page component, so its `toLocaleString()` date is never re-rendered on the client and needs no `suppressHydrationWarning`.
    - **Section headings:**
      - `EntityDetail` promotes its four `h3`s (Lineage, Body, Metadata, audit appearances) to `h2`.
      - `AuditRecordView` has no `h3`s: its section labels are `div`s (`AuditRecordView.tsx:78`, `:83`, `:88` and `:96`: Query, Token usage, Estimated cost by provider, Candidates). These become `h2`s with the same text and style.
      - Each detail page then has one `h1` and `h2` sections, with no skipped level.
    - A `showTitle` prop, defaulting to `true`, keeps the stories and `EntityDetail.test.tsx` rendering the title when the component is used alone.
    - **No extra `section` around the page.** `e2e/entities.spec.ts:39` finds the Lineage block as `locator("section").filter({ has: heading "Lineage" })`, so the detail pages wrap `PageHeader` and the body in a fragment, not a `section`. That keeps the locator to one match, the Lineage section itself.
    - **One read per view.** `generateMetadata` and the page both need the record, so `getEntity` and `getAudit` in `src/lib/api.ts` are wrapped in React's `cache()`. Each view then makes one pipeline read and writes one access-audit row.
    - `navigation.spec.ts`'s entity detail check moves from "first `h2`" to "the `h1`".
- **A `loading.tsx` in each route segment** (`graph/`, `vectors/`, `entities/`, `entities/[id]/`, `queries/`, `queries/[id]/`, `ingestion/`, `help/`).
  - **List pages** render the real `PageHeader` (their titles are static) and a `PageSkeleton` shaped like the body: a table with N rows, a canvas.
  - **Detail pages** (`[id]/loading.tsx`) get no route params and their title comes from the read, so they render a header skeleton: the static breadcrumb parent ("Entities ›" or "Queries ›"), and an `h1`-height title placeholder and description line at the final header's height.
  - **No root `src/app/loading.tsx`.** It wraps every route. In `upgrade-admin-ui-next-16`'s investigation (its design, Context table), it made 3 of 30 row clicks to `/queries/<id>` hang on Next 15.5, and it was never stress-tested on 16. The overview wraps its body in its own `Suspense` instead (D8).
  - **`make hydration-stress` runs as soon as the page frame lands** (task 5.6), not only at the end.
  - **Fallback for a hanging segment:** if a segment reproduces a stuck navigation, it replaces its `loading.tsx` with an in-page `<Suspense>` boundary. The page renders the same header and wraps its data-dependent body in `Suspense`, with the same skeleton as the fallback. The loading requirement and its immediate-feedback scenario still hold, because the header and skeleton stream first. Only the route-level boundary goes.
  - Skeleton blocks have the final element's height, so swapping in content doesn't move anything. That's what keeps layout shift under the 0.01 target.
  - Shimmer is off under reduced motion.
- **One root `src/app/error.tsx`:** an `ErrorState` with "Couldn't load this page", Retry, "Check service status" and a reference ID.
  - No route has its own `layout.tsx`, so per-segment `error.tsx` files would add nothing: the root boundary already renders inside the shell.
  - `ErrorState` here has one variant, `page`, which renders an `h1` because it replaces the page; the boundary and the not-found page use it. `redesign-admin-overview` adds a `card` variant (an `h3`) for overview cards.
  - **Retry has to re-fetch.** A bare `reset()` only re-renders the client boundary with the cached failed server payload, so it doesn't recover from a Server Component error. Retry runs `startTransition(() => { router.refresh(); reset(); })`.
  - **Service status** links to `/help`, not to `docs/`, because the admin UI image ships no `docs/` (see `services/admin-ui/Dockerfile`), and GitHub links break in air-gapped deployments.
  - **The reference ID** is `error.digest`, which matches the server log line.
    - When there's no digest (a client-side error), the boundary generates a short ID with `crypto.randomUUID()` in a `useEffect`, never during render, and logs it with the error to the browser console. Until the effect runs, a fixed-width placeholder holds the space.
    - `crypto.randomUUID()` exists only in secure contexts, and an internal deployment may serve the UI over plain HTTP on a LAN address. There the ID comes from `crypto.getRandomValues()`, which every context has (`src/lib/reference.ts`).
    - Nothing random is computed during render, so the server and client renders of the boundary can't differ. A reviewer suggested `useId()`, but that's a per-render tree position like `«r1»`, the same in every session, so it can't identify an incident.
    - The effect's ID is unique, and still hydration-safe.
  - Next hides server error messages in production, so the boundary can't name the failing service. Where a page catches a failure itself, the message does name the service: `/help`'s service status here (D9a), and the overview cards later.
  - Turning silent `[]` returns into "could not load" states on the list pages is `redesign-admin-data-pages`.
- **`not-found.tsx`:** "We couldn't find that page", with links to Overview, Help and the palette. `forbidden.tsx` moves into the same frame and keeps `PermissionDenied`.
  - Adding it also fixes a theme bug found in phase 2: Next's built-in not-found page injects its own `<style>` with `body { color: #000; background: #fff }`, which outranks `globals.css` and leaves an unknown URL white in the dark theme. Our own page carries no such style, so the tokens apply.
- **`EmptyState`:** an icon, a title, one sentence and a primary action. It's the pattern the follow-up slices use; the queries empty state uses it now (D10).

Settled while the page frame was built:

- **One home for each list page's header.** `src/lib/pages.ts` holds each title and static description; the page and its `loading.tsx` both read it, so the header on a navigation's first frame is word for word the one the data replaces it with. A page file cannot export it: Next allows only its own exports from one.
- **An audit record's placeholder reserves one title line, not two.** "Audit #42" never wraps, so a two-line slot would make the body jump up when the record arrives. Entity pages keep the two-line slot, since their titles can be any length and the header clamps them to two.
- **A missing record answers 200, not 404.** Its segment's `loading.tsx` has started the stream before the read finds nothing, so the status is already sent. The page is the not-found state, which is what the requirement asks for.
- **The overview spells its title out.** The root layout's title template applies to child segments only, and the overview is in the layout's own segment, so it sets `"Overview · openCG"` as an absolute title.
- **The fault route throws inside a `<Suspense>` boundary,** as every real route's body sits in one. Without it the whole document was rendered in the browser, which is not the error path a user meets.
- **The not-found page's icon is neutral.** Nothing failed; `ErrorState` takes `tone="neutral"` for it.
- **Scrolling blocks take focus.** The entity body and metadata scroll on their own, so they are focusable, labelled regions (axe `scrollable-region-focusable`); a keyboard user scrolls them with the arrow keys. The same holds for `/help`'s code snippets and the ingestion runs table, which scroll sideways at phone width. A wrapper whose content has its own focusable controls (the graph tabs, the concepts, candidates and vocabulary lists, the queries and entities rows) needs no tab stop of its own.
- **A list page's loading frame wraps like the loaded page.** The queries description is static copy in `src/lib/pages.ts` rather than a one-line skeleton, because it wraps to three lines at 360 px. The entities loading frame renders the real filter form, disabled (`EntityFilters`), because the form stacks to about 150 px at phone width; a fixed-height bar can't match that.
- **Long concept names wrap inside the list.** The concepts list scrolls sideways inside its own box below 28rem, and the search form wraps, so the page never scrolls sideways at 360 px.
- **Two skeletons on one page announce once.** A detail page's header placeholder sits beside its body skeleton, so only one of them carries the live region and the hidden "Loading…".
- **The shortcut switch's panel is the panel surface,** not the subtle one. In the dark theme the subtle surface is the key caps' border colour, so the caps inside the panel lost their outline.

### D8. The overview page moves to `redesign-admin-overview`

Decided by the owner, 2026-12-02: the overview rebuild is its own roadmap item, `redesign-admin-overview`, which depends on this change. It covers:
- the fixed card grid;
- status-reporting, shared overview reads;
- honest labels and card links;
- the recent queries and recent runs panels;
- the getting-started checklist;
- per-card loading and errors.

In this slice the overview page only joins the page frame:
- **Header:** it gets `PageHeader` ("Overview", with today's description).
- **Loading:** its existing body is wrapped in one `<Suspense>` with a skeleton of the current stat row and two cards, so it meets the loading requirement without a root `loading.tsx` (D7).
- **Tokens:** its Tremor chart moves to the `chart-1` token colour (D3).
- **Body:** cards, labels, reads and the `make ingest-git` empty-state text stay as they are until `redesign-admin-overview`.

### D9. Mode and identity display

- **`ModeBanner`** replaces `UnauthenticatedBanner`. It's one line, `role="status"`, stays on every page in `none` mode, and keeps the text "Unauthenticated mode — local use only.", so the existing banner e2e and the in-flight requirement hold.
  - Its "Why?" disclosure is rewritten for the image, which ships no `docs/`. It says that anyone who can reach the page can delete content and start ingestion runs, names `OPENCG__AUTH__MODE=oidc` as the setting to change, and links to `/help`.
  - There's no `docs/OPERATIONS.md` path; today's banner names one (`UnauthenticatedBanner.tsx:15`).
- **User display.** `oidc` shows the principal's initial avatar, name and roles. They're role names only; what each role allows comes with `add-permission-aware-admin-actions`. Sign out submits the existing sign-out form (D4).
- **Spec changes.** These are MODIFIED deltas of `add-identity-and-opa`'s "Sign-out and signed-in user display" and "Unauthenticated-mode banner" requirements, not new requirements beside them. `openspec validate --strict` passes now. Archiving is refused until `add-identity-and-opa` is archived and those requirements are in the baseline, which is the order tasks.md already sets.
- **Permission messages.** `PermissionDenied` moves to the status tokens and keeps its text.

### D9a. Help and status page (`/help`)

The UI's guidance has to work where the admin UI runs. That can be an air-gapped deployment, and the image ships no `docs/`. So the error states and the user menu link to an in-app page rather than to files. It's a server component built only from existing reads:

- **Service status:** the pipeline's `/readyz` and ingestion's `/ingestion/connectors`. A small `serviceStatus()` helper in `src/lib/api.ts`, following `runGit`'s pattern (`src/lib/api.ts:188-197`), returns "Answering" or "Not answering" for each. It catches refused connections, timeouts and non-OK statuses, and rethrows `PipelineAuthError` so `pageRead()` still handles 401 and 403. `redesign-admin-overview` builds its card reads on the same pattern. A vitest renders `/help` with a failing ingestion read and a healthy pipeline read, and checks both labels; no compose service is stopped.
- **Connect an AI tool** (`#connect`):
  - The MCP endpoint, with a copy button. `OPENCG__MCP__PUBLIC_URL` is the server's base URL, but Streamable HTTP clients connect to `<base>/mcp` (`docs/MCP.md:10`). So `/help` strips any trailing `/` and shows and copies `<base>/mcp`, for example `http://localhost:8181/mcp`.
    - Compose passes the admin UI the same defaulted expression the MCP server uses (`docker-compose.yml:268`): `${OPENCG__MCP__PUBLIC_URL:-http://localhost:${OPENCG__MCP__HOST_PORT:-8181}}`. So it's set on default and CI stacks, although `.env.example:39` leaves the variable commented out.
    - The unset case (the admin UI run outside compose) is covered by vitest.
  - Otherwise, where to find it.
  - Short steps for Claude Code, Claude Desktop and Cursor, written to match `docs/MCP.md` and `docs/DEMO.md`. Claude Desktop's configuration file takes only local commands, so its step uses the `mcp-remote` bridge (`npx mcp-remote <endpoint>`); Cursor's takes the `url` form.
- **Keyboard shortcuts:** rendered from the shortcut map.
- **Optional external links:** the hosted `docs/DEMO.md#3-connect-an-ai-tool` and `docs/OPERATIONS.md#running-stack`. Both anchors were checked against today's headings, and they're marked as external.

It's reached from the user menu, the palette (`G H`) and the error states. It isn't in the main navigation, so the six links and their order don't change.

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
| Axe on WCAG 2.2 A and AA rules (`wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa`, `wcag22aa`) | `e2e/a11y.spec.ts`, in light and dark: every route and `/help`; the error state (from the test-only fault route, below); a not-found page; and three open surfaces (the palette with a typed query, the user menu, the shortcuts dialog) | No `serious` or `critical` violations outside `e2e/a11y-exceptions.ts` (below), which may not list the shell, help, error, not-found or open surfaces; others reported in the test output |
| Token contrast | vitest `tokens.test.ts` | Every used pair meets its ratio in both themes |
| Layout shift | `e2e/layout.spec.ts`: a `PerformanceObserver` (`layout-shift`, buffered, excluding input-driven shifts) on every route, in both themes, at desktop and 360 px | **Fails** at 0.1 or more on any route. **Target** below 0.01: every score is printed, and any route at 0.01 or more is listed as a warning in the report and in the pull request |
| Phone width | the same spec at 360 × 740 | `scrollWidth <= clientWidth` on the page; the drawer opens and navigates |
| Keyboard | `e2e/keyboard.spec.ts` | Skip link, palette, each `G` shortcut, `/`, `?`, `[` and `Esc` work with no mouse; focus is always visible |
| Axe on every story | `e2e/stories-a11y.spec.ts` through `make storybook-a11y`, in light and dark, against the static Storybook build; CI's `static` job runs it | No `serious` or `critical` violations outside the story entries in `e2e/a11y-exceptions.ts`, which may not list a shell, frame or help component |
| Target size | axe `target-size` (WCAG 2.5.8) | Icon buttons at least 24 × 24 px |
| Reduced motion | e2e with `reducedMotion: "reduce"` | `--duration-*` resolve to `0ms`. The palette, drawer and user menu each open, report no running CSS or Web Animations, close with `Esc` and are gone from the DOM. With motion allowed, each one's enter and exit is 200 ms or less |

**Layout shift: a hard gate and a target.**
- The owner asked for no layout shift. The page frame is designed for that:
  - static headers;
  - skeletons of final height;
  - a two-line detail title slot;
  - fixed panel heights;
  - a reserved map column;
  - an image with explicit dimensions;
  - a metric-matched font fallback.
- **The target is a cumulative score below 0.01** on every route, which isn't visible.
- **Why the suite doesn't fail at 0.01.** A hard fail at 0.01 on every route, theme and viewport would fail on CI-hardware jitter that no user would see.
- **So the build fails at 0.1,** the Core Web Vitals "good" limit and a public, defensible bar. Every score is reported, and any route over 0.01 is flagged in the pull request with its cause.
- **Ratcheting up.** Tightening the hard gate toward 0.01 once CI has a baseline is an open question for the owner.

**A deterministic error state for axe.** The error boundary can't be produced on the shared stack from Playwright: the pipeline fetch is server to server, non-OK reads return empty values, and stopping the pipeline is off limits.
- A test-only route, `src/app/e2e-fault/page.tsx` at `/e2e-fault`, throws during render only when **both** of these hold:
  - `OPENCG__ADMIN_UI__TEST_ROUTES` is exactly `"1"`;
  - `OPENCG__ENVIRONMENT` is in the allowlist `{"dev", "test"}`.

  It reuses `src/lib/auth/config.ts`'s rule, where an unset environment means `production` (`config.ts:14,89`). Anything else (unset, `staging`, `production`) calls `notFound()`. This is openCG's fail-safe convention: dev-only features are allowed in named environments, not denied in one.
- The flag is set only in `infra/compose/docker-compose.e2e.yml`, which `make e2e` applies to the admin UI.
- vitest covers the throwing case (`dev` with the flag) and the 404 cases (no flag, unset environment, `staging` and `production` with the flag).
- `proxy.test.ts` checks that `/e2e-fault` still needs a session in `oidc` mode, by matching `config.matcher` directly.
- The e2e suite loads it to check the error state's markup, Retry and reference ID with axe in both themes.

**A long-titled entity for the layout check.** The smoke fixture's titles are file paths of 36 characters or fewer, which never wrap to three lines.
- `e2e/layout.spec.ts`'s `beforeAll` takes one current-run chunk and sets its `title` to a 200-character string with the `sql()` helper (`e2e/fixture-cli.ts:20`). `afterAll` restores the original title.
- That keeps to the suite's rule that tests change only current-run data. The catalogue table isn't append-only, unlike the audit logs.
- The "pipeline unreachable" scenario stays a manual check on your own stack.

**How the gates apply to pages this slice doesn't redesign.** The other pages keep their bodies until the follow-up slices, so the gates are scoped honestly instead of quietly relaxed.

- **Small fixes that land here,** because each is mechanical and changes no layout or behaviour:
  - labels for `VectorExplorer`'s query and `top_k` inputs (`VectorExplorer.tsx:95-110`), the entity filters and freshness select (`entities/page.tsx:49-70`) and the Concepts search (`graph/page.tsx:74`). The `top_k` label is removed from `redesign-admin-graph-and-vectors`' Problem;
  - `dialog.tsx:47` and `sheet.tsx:67` close buttons enlarged to 24 × 24 px or more;
  - a visible focus ring on `FilterChipBar.tsx:32`, replacing `focus-visible:outline-none`;
  - `--fg-dimmed` replacing `opacity-55` (`EntityRow.tsx:23`) and `opacity-70` (`ConnectorCard.tsx:13`);
  - overflow containment, in addition to the wide lists:
    - `AuditRecordView.tsx:64` becomes `grid-cols-1 sm:grid-cols-3`;
    - `CandidateEdgeRow.tsx:53`;
    - the graph tab bar (`graph/page.tsx:35`) scrolls horizontally;
    - these wrap: the vocabulary form (`GraphActions.tsx:85`), `VectorExplorer.tsx:94` and `:123`, and the run form (`RunNowPanel.tsx:59`, field above button below 640 px);
    - the vector page keeps its explanatory sentence ("Search the embedded catalogue…", `vectors/page.tsx:24`) as the one-line header description. Its tenant, model and dimensions move from the header (`vectors/page.tsx:12`) to a wrapping status line at the top of the body;
    - **fixed grid tracks** such as `EntityRow.tsx:22` (`grid-cols-[1fr_80px_90px_90px_140px_50px]`) and `QueryRow.tsx:26` are wider than 360 px. Their list sits in an `overflow-x-auto` container, and every ancestor up to `main` is `min-w-0`, because a flex or grid child would otherwise grow to its content and widen the page. The phone-width check fails until the page's `scrollWidth` fits the viewport;
    - long entity titles wrap within the `h1`;
  - the queries empty state (`queries/page.tsx:19`) loses its `make ingest-git` copy: an `EmptyState` links to `/ingestion#run-now` and `/help#connect`.
- **Phone width and layout shift** are strict on every route. With the fixes above, no route needs an exception.
- **Axe** is strict on the shell landmarks (every route), `/help`, the error state and the not-found page. The overview's page body is not redesigned here, so any `/` entry in the exceptions file names `redesign-admin-overview`.
  - On the other routes, a `serious` or `critical` violation inside the page body whose fix needs that page's redesign may be listed in `e2e/a11y-exceptions.ts`, as `{ route, rule, target, reason, roadmapItem }`.
  - A story of a component that a follow-up item replaces may be listed the same way, as `{ story, component, rule, target, reason, roadmapItem }`, for the Storybook gate.
  - The spec fails on any violation not listed, and on any listed entry that no longer occurs, so the file only shrinks.
  - `redesign-admin-data-pages` and `redesign-admin-graph-and-vectors` must empty their routes' entries before they ship.
  - The file is expected to be empty or close to it after the fixes above; the pull request lists any entries with a reason each.

Settled while the gates were built:

- **The 11 known Storybook findings.** Decided by the orchestrator on 2026-12-08, pending the owner's confirmation:
  - `EntityDetail`'s are fixed here, because the entity detail page is part of this slice's frame. Its stacked lineage child links were 16 px tall with no spacing, so each is now a 24 px target. Its audit appearance link sat in a line of text with only colour to mark it, which failed in the dark theme, so it is underlined.
  - `BreakdownCard`'s two are listed as story exceptions for `redesign-admin-overview`. They come from Tremor 3.18's legend, which wraps its `<li>` items in a `<div>` inside the `<ol>`.
  - **No route entry for them.** The overview's chart turns the legend off, so no page renders it. A `/` entry would never match, and the gate fails on an entry that doesn't. That is why the exceptions file gained story entries and the Storybook check became a gate.
- **The Storybook check is a committed gate,** not a manual check of the a11y panel. It reads the same exceptions file as the route gate, so both lists only shrink. It runs on the static build, served by a small Node script, so it needs no new dependency, and it joins CI's `static` job with the stack job's cached Chromium.
- **Matching an entry.** An entry matches a finding when the rule is the same and the failing element matches the entry's CSS selector. That holds across theme and data changes, where axe's own selectors don't.
  - **A route entry covers only the page body.** It must be inside `main`, and outside the mode banner and page header, which are `main`'s direct children. The gate checks this on the live page (`PAGE_BODY`), so a broad selector such as `main a` still can't excuse a header finding.
  - The unit test refuses a selector list, and any selector that matches the shell, banner or header in a small copy of the shell's markup.
- **One test per route, both themes inside it.** Each test can then tell whether its route's entries were all used, without state shared across workers.
- **What the axe gate covers.** It covers each graph tab as its own route, because the concepts search is one of the labelled-field checks. It also covers the phone drawer as a fourth open surface: it is part of the shell, so it gets no exceptions either.
- **Measuring layout shift.** The gate sums every shift not caused by input, rather than taking the largest session window, so it is the stricter number. A page counts as settled when the network is idle, the fonts have loaded, two frames have passed, and then 500 ms more for charts and the graph canvas to size themselves.
  - A control check found the observer working: a 120 px block inserted above the content scored 0.081.
  - Against the stub pipeline every route scored 0, fast or slowed by 2.5 s per read.
- **The long title.** Its test renames a README chunk from the run: not the run's first entity, whose title `frame.spec.ts` reads, and not a code chunk, which `entities.spec.ts` tombstones. It checks for "doesn't move the body" by finding no shift source in `main` after the page header.
- **Every themed load fails on a console or uncaught error.** The axe and layout gates are the only e2e checks of the dark theme, the phone width, each graph tab and the not-found page. A hydration error never passes. The error state may log only its own report and the error it shows.
- **Axe waits for stillness.** Before every check, on routes, open surfaces and stories, the gate waits until fonts have loaded, two frames have passed and every finite animation has finished. Mid-animation, axe would see blended colours and scaled targets.
- **The shimmer is read from a real skeleton.** The motion check holds the Entities page's loading state on screen by delaying the navigation's request (prefetches pass), and reads the animation of a block in its busy region. A detached element with the class name would pass even if the skeleton stopped using it.
- **The long title goes on the README document.** The smoke fixture's README is one chunk, ingested last, so that chunk is the run's first entity. Its parent document is used instead. The original title round-trips as hex, so a `|` or a line break survives. The unclamped height is measured on a hidden, unclamped copy, because a clamped element can report its clamped height.
- **Motion is recorded as it starts.** An enter animation can start a frame after its element becomes visible, so sampling `document.getAnimations()` at that point misses it. The spec instead records each `animationstart` and `transitionrun` and reads the record once everything has finished. Under reduced motion it records the same way, and checks for nothing after opening and after `Esc`. The production CSS minifier writes `0ms` as `0s`, so tokens are compared as durations.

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

- every gate in D10 passes in CI, with the exceptions file as described, and layout-shift warnings over the 0.01 target are listed with their causes;
- the palette coverage test passes;
- `make e2e`, `make smoke` and the full `make hydration-stress` (7 × 30) are green, after the page frame lands and again at the end;
- the owner accepts a walkthrough of the shell, palette, shortcuts, page frame and help page in both themes and at phone width.

### Slices

```mermaid
flowchart LR
  A["redesign-admin-ui<br/>tokens · shell · palette · page frame · help"] --> B["redesign-admin-data-pages<br/>entities · queries · ingestion"]
  A --> O["redesign-admin-overview<br/>overview cards · getting started"]
  A --> C["redesign-admin-graph-and-vectors<br/>graph · vectors"]
  A --> D["add-permission-aware-admin-actions<br/>allowed actions from OPA"]
  E["add-identity-and-opa (shipped)"] --> D
```

## Risks / Trade-offs

- **[Selectors in e2e and hydration-stress break with the new markup]** → Keep heading text, link names, banner text and the "Signed in as <principal>" label exactly. The tests that do change are listed in D4 (theme menu, Sign out in the menu) and D7 (detail headings). Run the full `make hydration-stress` after phase 5 and before merging.
- **[A segment `loading.tsx` brings back the Next 15.5 navigation hang]** (`upgrade-admin-ui-next-16`'s design: a root `loading.tsx` hung 3 of 30 `/queries/<id>` clicks) → There's no root `loading.tsx`, and the stress run happens right after the frame lands. If a segment reproduces a stuck navigation, it switches to the in-page `Suspense` fallback in D7, which keeps the loading requirement. Record the result in this design, and file it against Next.
- **[The stress check doesn't cover the new route or the server-read cookie]** `scripts/hydration-stress.cjs:120` lists the eight current routes and never sends `opencg_sidebar`. → Task 5.6 adds `/help` to its route list and starts half the browsers with `opencg_sidebar=collapsed`, so the collapsed server render is stress-tested too.
- **[The test-only fault route ships in the image]** → It answers 404 unless both the test flag is set and the environment isn't `production`, and only the e2e overlay sets the flag. A vitest guards both conditions.
- **[The map's detail panel shifts the toolbar]** `GraphExplorer.tsx:296` mounts `<aside className="lg:w-80">` only after the detail fetch resolves, which narrows the canvas column by 320 px. → At `lg` (1024 px) and wider, when there's an initial focus, the 320 px column is reserved from the first render, with a panel skeleton. Below `lg` the panel stays in normal flow under the canvas (`w-full`), where appearing moves nothing above it, and reserving 320 px would break the 360 px width gate.
- **[The layout-shift target is flaky on chart pages]** → The build fails only at 0.1; 0.01 is a reported target (D10). Tremor renders charts after mount, so the skeletons reserve their final heights and the chart containers have fixed heights. Fonts load through `next/font/local` with metric-matched fallbacks. Measure after `networkidle` plus one animation frame. Routes over the 0.01 target are reported with their cause, and the hard gate isn't loosened beyond 0.1 without the owner.
- **[Tremor's class names change in a later 3.x]** → The flat `chart-N` colours rely on Tremor's shade-less path for non-base colours (3.18.7). A Storybook story checks that a chart's bars carry a `fill-chart-1` class. If an upgrade breaks that, the fallback is to point Tailwind's `indigo` shades at the chart tokens for this app only.
- **[Single-key shortcuts clash with assistive technology or browser keys]** (screen-reader browse mode, Firefox's `/` quick find) → They never fire in fields, they can be turned off (WCAG 2.1.4), and `/` only takes effect on pages that declare a search field.
- **[A Linear-like look reads as copying]** → We use only general patterns (palette, sidebar, density). We take no Linear assets, screens, icons or copy, and the accent and logo are openCG's.
- **[Bundle weight]** → `cmdk` is imported statically (D5) and adds a few kB gzipped, and Inter is one Latin variable file. Next 16's `next build` no longer prints per-route "First Load JS". It writes `.next/diagnostics/route-bundle-stats.json` instead, so compare that file against `main` and say in the pull request if any route grows by more than 10%.
- **[Scope creep into page bodies]** → Page bodies, the overview's included, get tokens, the frame and the small fixes listed in D10 only. Anything more goes to the follow-up slices, through the accessibility exceptions file if it blocks a gate.
- **[Characters outside Latin render in the fallback font]** → This affects only text such as names in other scripts in catalogue data, which is acceptable for an admin tool. If it matters, Latin Extended becomes a second `next/font/local` family later.

## Migration Plan

There is no data or API change. One optional setting, `OPENCG__MCP__PUBLIC_URL`, is now passed to the admin UI; without it, `/help` explains where to find the MCP URL. The new cookie (`opencg_sidebar`) and `localStorage` keys (`opencg_single_key_shortcuts`, and the existing `theme`) are optional, and their absence means the defaults. Roll back by reverting the pull request. Operators see the new UI on the next admin UI image.

## Decisions by the owner

The open questions were settled at approval. Decided by the owner, 2026-12-02:

1. **Brand colour:** keep today's indigo. The `--brand*` tokens keep the current hue (`243 75% 59%` light, `234 89% 74%` dark), tuned only as far as the contrast test needs.
2. **Logo:** ship the PNG. The sidebar shows `public/brand/opencg-mark-white.png` on a dark tile in both themes, until an SVG of the mark exists.
3. **Other reference products:** none for now. Linear stays the only reference for this slice; Vercel's dashboard and Raycast are worth considering when the follow-up slices are designed.
4. **Density:** compact only, with no density toggle. Add a "comfortable" option only if users ask.
5. **Layout-shift gate:** the build fails at 0.1 and reports against the 0.01 target (D10). After two weeks of CI scores, tighten the hard gate to 0.05, and to 0.01 only if it holds steady. Each tightening is a small follow-up change to the gate.
6. **Slice size:** split. The overview rebuild and getting-started checklist move to the new `redesign-admin-overview` roadmap item (D8), which depends on this change. This change stays Size M.
