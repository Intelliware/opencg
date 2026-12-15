Roadmap item: [`redesign-admin-overview`](../../../ROADMAP.md#redesign-admin-overview)

## Why

Roadmap item `redesign-admin-overview` (Now band). It is the second of the five admin UI redesign slices that `redesign-admin-ui` (PR #19) planned, split out by the owner at that change's approval (2026-12-02). Like its parent, it sits in Now outside the benchmark programme: it changes no retrieval, ingestion or graph behaviour, so it neither blocks the programme nor waits for it.

The overview is the first page anyone sees, and today it misleads. An audit of the running stack on 2026-12-10 found:

1. **"Recent queries 100" is a page size, not a count.** The card shows the length of a 100-row `/audit/recent` read, so it never passes 100 and never says over what period.
2. **"Top sources by entities: git 138" while the catalogue holds 7,573.** The list is counted from the first 200 entities, after rows the caller may not see are dropped.
3. **"Candidate edges 781" is unexplained jargon.** Nothing says what a candidate edge is or where to review one.
4. **A stopped service reads as an empty catalogue.** Every read turns a failure into `[]` or `0`, so a stopped ingestion service shows zero connectors and no error. Only the connectors card has an error string, and it guesses from an empty list.
5. **The empty state points to the terminal.** On a fresh stack the page is four zeros, and the sources card says `make ingest-git REPO=…` instead of linking to the Run-now form.
6. **No card links anywhere,** and the query chart skips days with no queries, so a quiet week looks like a busy one.

Finding 2 is partly an API problem. `GET /entities` drops hidden rows after it fetches a page, so its `total` and any per-source count are wrong for anyone who can't see everything. The sibling item `fix-entitled-list-paging` (on PR #30, proposed alongside this change) fixes that: totals that count only visible rows, and visible per-source counts for the overview. This change consumes those honest numbers rather than working around them in the UI.

## What Changes

- **A fixed card grid** on the `redesign-admin-ui` page frame. Every card has a reserved height, so nothing moves as cards finish loading at different times:
  - four linked stat cards: **Entities** (the true total), **Queries, last 7 days**, **Relationships to review** (candidate relationships waiting for a person) and **Connectors** ("1 of 4 available");
  - a **Query activity** chart of the last 14 days, with zero days drawn as zero;
  - **Entities by source**, from visible per-source totals;
  - **Recent queries** (the five newest, each linking to its audit record) and **Recent ingestion runs** (the five newest, with status).
- **Honest numbers and labels.**
  - A number is a true total, or its caption says exactly what it counts. The query count reads the newest 200 audit rows; when all 200 fall inside the week it shows "200+" and says why, rather than a wrong exact number.
  - "Candidate edges" becomes "Relationships to review", with a one-line explanation.
  - Each card links to the page that holds its detail.
- **Status-reporting reads, shared per request.** A new set of overview reads in the admin UI reports success or failure for each pipeline call, instead of returning `[]` on failure. Each endpoint is read once per page render and shared by every card that uses it. A 401 still sends the user to sign in, and a 403 still shows the permission page, as today.
- **Per-card loading and error states.**
  - The checklist and the cards that share its two reads stream in together; every other card streams in its own `Suspense` boundary with a skeleton of its final height, so a slow ingestion service holds only its own cards.
  - A failed read shows a new **card variant of `ErrorState`**, which names the service that didn't answer and offers Retry and a link to the help page's service status. A failure is never shown as zero.
- **A getting-started checklist** that tracks real data, shown until both steps are done:
  1. **Add a repository**: done when the catalogue has an entity you can see; links to the Run-now form (`/ingestion#run-now`).
  2. **Connect an AI tool and ask it a question**: done when the first query is audited; links to `/help#connect`.

  A step whose read failed says "Couldn't check" rather than "Not done". Empty panels link to the same two places; no copy mentions `make`.
- **Accessibility exceptions removed.** `BreakdownCard` draws its own accessible legend and never shows Tremor's, so its two story entries leave `e2e/a11y-exceptions.ts`. The overview's components and `/` are then barred from the file, so it can't regain an entry for this page.
- **Documentation:** the Overview row and a short "The overview" section in `docs/ADMIN_UI.md`.

No pipeline, ingestion, MCP server or wire-type change is made here. The per-source counts come from `fix-entitled-list-paging`.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `admin-ui`:
  - modifies **"Overview dashboard at /"** (baseline): the card set, honest totals and labels, card links, recent panels, and per-card loading and failure. `redesign-admin-ui`'s own delta leaves this requirement alone (its proposal says so), so the MODIFIED text restates the baseline requirement as it will read after both changes;
  - adds **"Overview reads report their status"**, **"Overview loading and error states per card"**, **"Getting-started checklist on the overview"** and **"Overview has no accessibility exceptions"**.

## Impact

- **Dependencies, and a roadmap change in this pull request.**
  - `redesign-admin-ui` (#19): the tokens, `PageHeader`, `ErrorState`, `EmptyState`, `PageSkeleton`, the help page, the accessibility and layout gates and the exceptions file. Implementation starts only after #19 is merged.
  - **New: `fix-entitled-list-paging`.** The Entities card needs a total that counts only visible rows, and Entities by source needs visible per-source counts, which that item's Scope promises ("the overview's source counts"). Without it the overview would either repeat finding 2 or have to compute counts in the browser from pages of rows, which is the bug itself. So this pull request adds `fix-entitled-list-paging` to this item's `Depends on`, and widens the item's Scope from "existing pipeline read endpoints only" to include the source counts that change adds.
  - Because `check-roadmap` only accepts a dependency that is a roadmap item on this branch, this pull request also carries the `fix-entitled-list-paging` item, copied word for word from PR #30 and in the same place, so the two merge as identical text.
- **Code (implementation, after approval),** all in `services/admin-ui/`:
  - `src/app/page.tsx` is rebuilt; `src/lib/pages.ts` gets the overview's new description;
  - a new `src/lib/overview.ts` holds the status-reporting, per-request reads (`cache()`), following `serviceStatus()`'s pattern in `src/lib/api.ts`. The existing `list*` helpers are unchanged, because the other pages use them and `redesign-admin-data-pages` owns their failure handling;
  - **new components, each with stories:** `OverviewCard` (the fixed-height card frame with title link, caption, and loading, empty and error slots), `ActivityList` (the recent queries and runs rows) and `GettingStarted`;
  - **changed components:** `StatCard` (a link, a caption and fixed height), `RankedList` (a caption and an overflow line), `BreakdownCard` (its own legend) and `ErrorState` (the `card` variant), with their stories;
  - `e2e/a11y-exceptions.ts` loses the `BreakdownCard` entries and the `redesign-admin-overview` owner; `src/lib/a11y-exceptions.test.ts` follows.
- **Tests:** a new `e2e/overview.spec.ts`; vitest for the reads, the query count cap, the day buckets, the checklist and the card error state; the existing axe, layout-shift and phone-width gates cover `/` with no exceptions; `make hydration-stress` runs on `/`.
- **Docs:** `docs/ADMIN_UI.md`.
- **Roadmap neighbours:**
  - `fix-entitled-list-paging` supplies honest totals and source counts (above). Its spec delta should leave "Overview dashboard at /" to this change; design.md's Open Questions cover the case where it doesn't;
  - `redesign-admin-data-pages` turns the other pages' silent `[]` into "could not load" states. This change does that only for the overview, with its own reads, and doesn't touch the shared helpers;
  - `redesign-admin-graph-and-vectors` explains candidate relationships on `/graph`. This change uses the same plain name, "relationships to review", and links to that page's Candidate review tab;
  - `add-graph-entitlement` will filter graph reads, which makes the Relationships to review count a visible-only count with no change here;
  - `add-permission-aware-admin-actions` may later hide the checklist's Run-now link from a reader; until then the Run-now form handles the 403;
  - `add-audit-search` (Next) could give the query card an exact count over any period. This change doesn't wait for it.
