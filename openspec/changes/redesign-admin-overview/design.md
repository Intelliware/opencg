## Context

See `proposal.md` (Why) for the audit findings. The constraints that shape the approach:

- **The frame already exists.** `redesign-admin-ui` (#19) gives the overview its `PageHeader`, one `<Suspense>` around today's body (there is deliberately no root `loading.tsx`, design D7 of that change), the tokens, `ErrorState` with a `page` variant only, `EmptyState`, `PageSkeleton`, `/help` with service status and `#connect`, and the gates: axe in both themes on every route, layout shift (fail at 0.1, target below 0.01), no sideways scroll at 360 px, and `make storybook-a11y`.
- **What the pipeline offers today** (`services/pipeline/src/opencg_pipeline/`):
  - `GET /audit/recent?limit=N`: the newest audit rows for the caller's tenant, newest first. No total, no time filter, and `limit` has no upper bound. Only `/retrieve` writes these rows, so every row is a question asked through MCP or the API; the admin UI's vector search writes none.
  - `GET /entities?limit≤200`: a page and a `total`. Entitlement drops hidden rows after the page is fetched, so `total` still counts hidden rows on other pages (`admin_routes.py:77-82`).
  - `GET /graph/edges?state=candidate&limit=1`: `total` is a true count (no entitlement on `/graph` yet).
  - `GET /ingestion/connectors` and `GET /ingestion/runs/recent`, proxied to ingestion. The runs list is held in memory, so it empties when ingestion restarts.
- **What `fix-entitled-list-paging` adds** (roadmap item on PR #30, proposed alongside this change): totals that count only visible rows, full pages of visible rows, and visible per-source counts "for the overview". Its endpoint shape isn't settled yet.
- **Permissions.** `audit.read`, `entity.read`, `graph.read` and `ingestion.read` all belong to the same roles (`reader`, `admin`) in `infra/opa/data/opencg.json`, so a caller can normally read all of the overview or none of it.
- **Failure handling today.** `src/lib/api.ts`'s `list*` helpers return `[]` or a zero total on any non-OK answer, and a refused connection throws. Other pages depend on that, and `redesign-admin-data-pages` owns changing it for them. `serviceStatus()` (added by #19 for `/help`) shows the pattern this change follows: catch, classify, and rethrow `PipelineAuthError` so `pageRead()` still redirects.
- **Hydration.** `make hydration-stress` runs in `Pacific/Auckland`; dates and relative times must be formatted in server components only (#19, D9b).

## Goals / Non-Goals

**Goals:**

- Every number on `/` is either a true total for the caller or says exactly what it counts.
- A failed or unreachable service is shown as a failure, naming the service, on the cards it affects, and never as zero or empty.
- A newcomer on an empty stack sees two concrete next steps that link into the admin UI, and sees them tick off as real data arrives.
- Each card links to the page that holds its detail.
- The page passes #19's gates on `/` with no accessibility exceptions, and its layout doesn't shift as cards load.

**Non-Goals:**

- Any pipeline, ingestion, MCP server or wire-type change. Visible totals and per-source counts come from `fix-entitled-list-paging`; an exact query count over a period would come from `add-audit-search`.
- Changing the shared `list*` helpers or other pages' empty states (`redesign-admin-data-pages`).
- Explaining candidate relationships on `/graph` itself (`redesign-admin-graph-and-vectors`).
- Hiding actions by role (`add-permission-aware-admin-actions`).
- User-configurable cards, date ranges or auto-refresh.

## Decisions

### D1. A fixed grid of reserved-height cards

```text
1440 px
┌ Overview ───────────────────────────────────────────────────────────┐
│ What's in your catalogue and how it's used.                         │
│ ┌ Get started ────────────────────────────────────────────────────┐ │
│ │ ✓ Add a repository                                              │ │
│ │ ○ Connect an AI tool and ask it a question    Connect a tool ›  │ │
│ └─────────────────────────────────────────────────────────────────┘ │
│ ┌Entities ──────┐┌Queries, 7 days┐┌To review ─────┐┌Connectors ────┐│
│ │ 7,573         ││ 87            ││ 781           ││ 1 of 4        ││
│ │ docs + chunks ││ from AI tools ││ relationships ││ available     ││
│ └───────────────┘└───────────────┘└───────────────┘└───────────────┘│
│ ┌Query activity, last 14 days ──┐┌Entities by source ──────────────┐│
│ │ ▂▃▅▂▇▃▅▆▁▁▃▅▆▂               ││ git          ██████████  7,573  ││
│ └───────────────────────────────┘└─────────────────────────────────┘│
│ ┌Recent queries ────────────────┐┌Recent ingestion runs ───────────┐│
│ │ 2m ago  alice  "fee sched…" ✓ ││ ✓ juniper-bay-corpus    1h ago  ││
│ │ …                    View all ││ …                   Ingestion › ││
│ └───────────────────────────────┘└─────────────────────────────────┘│
└─────────────────────────────────────────────────────────────────────┘
```

- **Rows:** the checklist (only while incomplete, D7), four stat cards, then two rows of two panels. Below 1024 px the panels stack; below 640 px the stat cards stack.
- **Every card has a fixed height** in every state (loading, loaded, empty, error): stat cards one height, panels another. Panel rows are a fixed height and at most five are shown, so content never pushes its neighbours. Text that could wrap (a long query, a repository URL) is truncated to one line, with the full text in the link's `title`.
- **Two levels of streaming, so the checklist never moves the grid.**
  - An **outer boundary** waits for the two pipeline reads the checklist needs: the entity total and the audit read. It then renders, in one go, the checklist (or nothing), the grid's frame, and the cards built from those two reads: Entities, Queries, Query activity and Recent queries. Its fallback is a single body skeleton below the header. Replacing it moves nothing, because nothing that was on screen before sits below it.
  - **Inner boundaries,** one per remaining card (Relationships to review, Connectors, Entities by source, Recent ingestion runs), stream inside the already-placed grid, each with a skeleton of its final height. These include the two ingestion reads, which go through the pipeline's proxy and are the likeliest to be slow.
- **Why fixed heights, not a masonry or auto-height grid:** the layout gate fails at 0.1 and targets below 0.01. Cards resolve at different times, and an auto-height card that grows when its data arrives moves everything below it.
- *Alternatives considered:* one `Suspense` for the whole body, as today. It can't shift, but one slow read (ingestion, which is proxied) holds the whole page. One boundary per card, the checklist included: then the checklist's space must be guessed before its reads answer, and either guess moves the grid on some stacks.

### D2. The four stat cards, and what each number means

| Card | Value | Caption | Links to | Source |
|---|---|---|---|---|
| Entities | the visible total | "Documents and their chunks" | `/entities` | `GET /entities?limit=1` `total`, honest after `fix-entitled-list-paging` |
| Queries, last 7 days | rows in the last 7 days among the newest 200, or "200+" | "Questions from AI tools and the API" | `/queries` | the shared `/audit/recent?limit=200` read |
| Relationships to review | candidate total | "Suggested by the graph extractor, waiting for review" | `/graph?tab=candidates` | `GET /graph/edges?state=candidate&limit=1` `total` |
| Connectors | "<supported> of <all> available" | "Ways to bring content in" | `/ingestion` | `GET /ingestion/connectors` |

- **The query count is honest without a new endpoint.** The overview reads the newest 200 audit rows (`OVERVIEW_AUDIT_LIMIT`). If the oldest of them is older than 7 days, every query in the week is in the read, so the count is exact. If all 200 are inside the week, it shows "200+", and the caption says "More than the overview reads; see Queries". It never shows 200 as if it were exact.
  - *Alternatives considered:* a larger read (500 or 1,000 rows): heavier for every page view, since rows carry candidate ID arrays, and still a cap. A count endpoint: a pipeline change outside this item's Scope; `add-audit-search`'s time filter is the natural home.
  - 200 matches the largest page the other list endpoints allow.
- **"Relationships to review" replaces "Candidate edges"**, matching the plain name `redesign-admin-graph-and-vectors` will use on `/graph`. Its link opens the Candidate review tab (`TABS` in `src/app/graph/page.tsx`).
- **"1 of 4 available"** says both how many connectors work and how many exist; today's bare "1" doesn't.
- **The card's title is the link,** stretched over the card with a pseudo-element, so the whole card is clickable and the link's accessible name is exactly the title. Putting the value and caption in the name would make it long and change with the data (WCAG 2.5.3 needs the visible label inside the name, which a title-only name satisfies).
- **Numbers** use `toLocaleString("en-CA")` on the server, so the server render is the only render.

### D3. The four panels

- **Query activity, last 14 days.** A Tremor `BarChart` (`chart-1`) of audited queries per UTC day, from the shared audit read.
  - **Every day in the window gets a bar,** zero included. Today's chart drops days with no rows, which makes a quiet week look busy.
  - **When the read is capped** (all 200 rows inside 14 days), the chart starts at the oldest day the read fully covers, and the caption says "Back to <date>: the overview reads the newest 200 queries". It never draws an uncovered day as zero.
  - **Days are UTC**, and the caption says so. The server's time zone would otherwise decide the buckets, and a client time zone can't be used without a hydration mismatch.
  - **A text alternative:** a visually hidden sentence ("87 queries in the last 14 days; the busiest day was 4 December with 21") next to the chart, because a canvas-like SVG chart says nothing to a screen reader.
  - The chart has a fixed height, and Tremor renders it after mount inside that box.
- **Entities by source.** The top five sources by visible entity count, each linking to `/entities?source=<source>`, with "and N more sources" when there are more. Its numbers come from `fix-entitled-list-paging` (D6); it is never computed from a page of entities.
- **Recent queries.** The five newest rows of the shared audit read: relative time, principal, the query on one line and the outcome, each linking to `/queries/<id>`. "View all" links to `/queries`.
- **Recent ingestion runs.** The five newest runs: status, repository and relative time. The runs have no detail page, so the panel links to `/ingestion` as a whole. Its caption says "Since ingestion last started", because the list is held in memory.
- **Relative times** ("2m ago") are formatted in the server component from the request's time, as #19's D9b requires; the absolute time is in the element's `title` and a `<time dateTime>`.
- `RankedList` keeps its proportional bars (a computed width, which the inline-style rule exempts). `BreakdownCard` stays the chart's card (D9).

### D4. Status-reporting reads, shared per request

A new `src/lib/overview.ts` holds the overview's reads. Each returns a result that says whether it worked:

```ts
type Read<T> =
  | { ok: true; data: T }
  | { ok: false; service: "pipeline" | "ingestion"; reason: "unreachable" | "error" | "timeout" };
```

- **One read per endpoint per render.** Each read is wrapped in React's `cache()`, so the Queries card, the activity chart, the recent queries panel and the checklist all share one `/audit/recent?limit=200` call, even though they sit in separate `Suspense` boundaries. A vitest renders the page with a fake fetch and counts calls per path.
- **Classification:** a refused connection or DNS failure is `unreachable`, a non-OK status `error`, and a read that takes longer than 5 seconds `timeout`. The service is `ingestion` for the two `/ingestion/*` reads (the pipeline answers them by proxy, and a 502 there means ingestion didn't answer) and `pipeline` otherwise.
- **Sign-in and permission redirects stay.** A 401 or 403 is rethrown as `PipelineAuthError` inside `pageRead()`, so a 401 still sends the user to sign in and a 403 still shows the permission page, as today. All four read actions belong to the same roles, so a caller who can read one can read them all.
  - *Alternative considered:* showing a "You don't have access" state on just the card whose read was refused. That only matters under a custom policy that splits the read actions, it would make a misconfigured identity provider look like a partial page, and `add-permission-aware-admin-actions` is the place for per-action permission display.
- **The shared `list*` helpers don't change.** Other pages rely on their `[]` fallback, and `redesign-admin-data-pages` owns replacing it there. The overview's reads call `pipelineFetch` directly.
- **Why not reuse `serviceStatus()`:** it answers only "answering or not". The overview needs the data too, and a separate status probe would double the requests.

### D5. Per-card loading and error states

- **The cards stream in two levels (D1).** The checklist and the four cards built from the entity total and the audit read render together; each other card is its own `Suspense` boundary with a skeleton of its final height.
- **The overview keeps #19's rule of no root `loading.tsx`.** The page renders `PageHeader` at once, and every card streams.
- **A failed read shows `ErrorState`'s new `card` variant** inside the card frame, keeping the card's title and height:
  - its heading is an `h3` under the card's `h2` title, and reads "Couldn't load";
  - its description names the service ("Ingestion didn't answer." or "The pipeline answered with an error.");
  - **Retry** runs `router.refresh()` in a transition, which refetches the page's server data without a full reload. The cards whose reads now succeed render; the others show the error again;
  - **"Check service status"** links to `/help`;
  - **no reference ID.** The failure was caught and named, so there is no error digest, and a generated ID would match no log line.
- **Cards whose read failed never show a number.** The Connectors card today shows 0 with "ingestion unreachable" guessed from an empty list; it now shows the card error.
- **An uncaught render error** still reaches #19's root `error.tsx`.
- *Alternative considered:* an `error.tsx`-style boundary per card. A server render error can't be caught per component on the server; catching at the read is simpler and lets the message name the service.

### D6. Entities by source depends on `fix-entitled-list-paging`

The card needs a count per source that includes every entity the caller may see and none they may not. No existing endpoint gives that: `GET /entities` returns at most 200 rows, and its `total` counts hidden rows on other pages.

- **The overview consumes the visible per-source counts that `fix-entitled-list-paging` adds.** Its roadmap Scope promises "totals that count only visible rows, for the entity list, vector search and the overview's source counts". This change adds it to the roadmap item's `Depends on`, and implementation waits for it to merge (tasks 1.3).
- **If that change ships honest totals but no per-source read,** the card makes one `GET /entities?source=<name>&limit=1` call per source name and reads each `total`. That is honest once totals are, and uses only the entity list endpoint. The source names come from `/ingestion/connectors`. This is the fallback, not the plan, because it costs one request (and one OPA decision) per source.
- **Never from a page of rows.** Counting sources from `items` is the bug; a vitest gives the card a 200-row page and a different visible total and checks that the total is shown.
- **The Entities card's total** also becomes honest with that change, with no code change here.
- *Alternative considered:* shipping the overview first with the sources card hidden until the API lands. It's possible, but the Entities card would still show a wrong total in the meantime, and the item exists to make the overview honest. Waiting is simpler than two passes.

### D7. The getting-started checklist

Two steps, from data the overview already reads:

| Step | Done when | Links to |
|---|---|---|
| Add a repository | the visible entity total is above zero | `/ingestion#run-now` ("Run an ingestion"), which focuses the repository field (#19, D5) |
| Connect an AI tool and ask it a question | the audit read has at least one row | `/help#connect` ("Connect a tool") |

- **It tracks the catalogue, not the runs list.** Runs are held in memory and vanish on restart, so a stack with thousands of entities would look new again.
- **"Connect" and "ask" are one step** because the admin UI can't see a connection, only the first audited question. Two steps where one can never tick on its own would be dishonest.
- **A failed read** shows that step as "Couldn't check", never as "Not done".
- **Shown only while a step is open.** When both are done, the checklist renders nothing. Its two reads are awaited by the outer boundary (D1) before the grid is placed, so whether it shows is known before anything below it paints, and neither case moves the grid. The layout gate measures both an empty and a seeded stack (tasks 4.3).
  - *Alternative considered:* a dismissible checklist stored in a cookie. It hides real state behind a user's click and adds a setting to explain; the data already says when it's done.
- **Not role-aware yet.** A reader sees the Run-now link and gets the form's 403 handling; `add-permission-aware-admin-actions` can disable it later.

### D8. Empty states without `make`

- An empty stat card shows `0` with its caption; the checklist carries the next step.
- **Recent queries, empty:** "No questions yet", with a link to `/help#connect`.
- **Recent ingestion runs, empty:** "No runs since ingestion started", with a link to `/ingestion#run-now`.
- **Entities by source, empty:** "Nothing ingested yet", with a link to `/ingestion#run-now`.
- **Query activity, empty:** fourteen zero bars and the caption "No questions in the last 14 days".
- A vitest checks that no rendered overview text contains `make `.

### D9. `BreakdownCard` draws its own legend

`e2e/a11y-exceptions.ts` lists two `BreakdownCard` story findings for this item: Tremor 3.18's legend wraps `<li>` items in a `<div>` inside its `<ol>` (axe `list` and `listitem`).

- **`BreakdownCard` always turns Tremor's legend off** and, when given more than one series, renders its own `<ul>` of series names with token swatches. The baseline requirement "Authored dashboard components with stories" calls it "a titled card wrapping a Tremor chart with legend", which stays true.
- Its stories cover one series (no legend) and two series (our legend).
- **Both entries leave the exceptions file**, and `redesign-admin-overview` leaves the file's `RedesignItem` owners, so neither `/` nor an overview component can be listed again. `src/lib/a11y-exceptions.test.ts` asserts that the story list is empty and that no entry names `/`.
- *Alternative considered:* replacing Tremor's chart. The chart isn't the problem, and #19 rejected replacing Tremor.

### D10. Heading structure and the page description

- `h1` "Overview" (unchanged, so `navigation.spec.ts` and `frame.spec.ts` still match), then an `h2` for the checklist and for each card's title, and the card error's `h3`.
- `PAGES.overview.description` becomes "What's in your catalogue and how it's used.", the wording #19's design sketch used. The loading header reads the same constant.

### How this change is measured

It isn't part of the benchmark programme and adds no benchmark rows. It's kept when:

- each audit finding has a test that fails on the old page: the query count cap, the source counts from a page, the "Candidate edges" label, a stopped ingestion shown as zero, `make` in an empty state, and a missing zero day;
- #19's gates pass on `/` with no exceptions file entry for it: axe in both themes on the page and on every overview component's empty, loading and error stories, layout shift below 0.1 with no `/` warning over 0.01 (seeded, empty and with slow ingestion reads), and no sideways scroll at 360 px;
- `make storybook-a11y` passes with the `BreakdownCard` entries removed;
- `make e2e`, `make smoke` and the full `make hydration-stress` are green;
- the owner accepts a walkthrough of `/` on an empty stack, a seeded stack, and with ingestion stopped, in both themes and at phone width.

## Risks / Trade-offs

- **[`fix-entitled-list-paging` slips or changes shape]** → This change waits for it (tasks 1.3). If it ships without a per-source read, D6's fallback uses only the entity list endpoint. If it doesn't ship, the owner decides whether to start with the sources card hidden and the Entities caption saying the total may include entities you can't open.
- **[Both changes modify "Overview dashboard at /"]** `fix-entitled-list-paging` lists `admin-ui` among its capabilities. If its delta also modifies this requirement, whichever archives second must restate the requirement as it reads after both. → Ask that change to leave the overview's wording to this one (Open Questions); check both deltas before archiving.
- **[The query cap hides the real weekly count on busy stacks]** → "200+" is honest but less useful than a number. An exact count needs a pipeline change; `add-audit-search` is the place. The constant can rise if 200 proves too low.
- **[A custom policy splits the read actions]** → A 403 on one read still sends the whole page to the permission page (D4). That's today's behaviour, and the bundled policy gives all four reads to the same roles.
- **[A slow audit or entity read holds the top of the page]** The outer boundary waits for both (D1). → Each is one pipeline query with no proxy hop, and the header shows at once. If the stress run or a throttled pipeline shows a visible wait, the fallback is to move the checklist below the grid, where it can stream on its own without moving the cards.
- **[Tremor renders the chart after mount]** → The chart box has a fixed height and the skeleton the same height, as #19 already does for today's chart.
- **[More pipeline reads per overview view]** → Six reads (audit, entity total, source counts, candidate total, connectors, runs), each once per render. Today's page makes four, one of them a 200-row entity read that this change drops.

## Migration Plan

There is no data or API change, and no setting. The overview renders the new layout on the next admin UI image; roll back by reverting the pull request. The page needs `fix-entitled-list-paging`'s pipeline in the same deployment, which the dependency order guarantees.

## Open Questions

1. **The per-source read's shape.** Settled: `fix-entitled-list-paging` (archived 2026-12-13, merged to `development`) shipped a dedicated aggregate read, `GET /entities/sources`, returning `{items: [{source, count}], total}` sorted by count then source, visible rows only (that change's D5; `admin_routes.list_entity_sources`; wire types `EntitySourceCountsResponse` and `EntitySourceCount`). D6's per-source fallback does not apply: the overview reads that one endpoint. `src/lib/api.ts` already has `listEntitySources()` and `topSources()` over it; the overview's own status-reporting read (D4) calls the same path.
2. **Who owns the overview's spec wording.** Proposed: `fix-entitled-list-paging` modifies only the catalogue and entitlement requirements, and this change alone modifies "Overview dashboard at /". If the owner prefers otherwise, the second change to archive restates the requirement after both.
3. **The query window and cap.** Seven days for the card, 14 for the chart, and 200 rows read. The owner may prefer other values; they're constants.
4. **Group sources by repository?** Today almost every entity has source `git`, so Entities by source may show one bar. Grouping by repository would be more useful but needs another aggregate in the pipeline. Proposed: ship by source, and add a roadmap item if the walkthrough finds it unhelpful.
