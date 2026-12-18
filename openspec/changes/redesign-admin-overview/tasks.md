## 1. Roadmap and prerequisites

- [x] 1.1 Set the `redesign-admin-overview` item in `ROADMAP.md` to `proposed`, with Owner `emphilip`. Add `fix-entitled-list-paging` to its `Depends on`, and widen its Scope to include the visible source counts that change adds (proposal, Impact). Copy the `fix-entitled-list-paging` item word for word from PR #30, in the same place, so `check-roadmap` accepts the dependency. Verify with `make check-roadmap` and `openspec validate redesign-admin-overview --strict`
- [x] 1.2 On the owner's approval, set the item to `in-progress`, and record the answers to design.md's Open Questions in design.md. Verify with `make check-roadmap` Approved 2026-12-11 (owner: "approved on all"); each open question in design.md takes the default the design states.
- [x] 1.3 Before writing any code, confirm that `redesign-admin-ui` (#19) and `fix-entitled-list-paging` are merged to `development` (the integration branch; `main` is behind by policy), and merge `origin/development` into this branch (never rebase). Record in design.md (Open Question 1) the endpoint `fix-entitled-list-paging` shipped for visible per-source counts, or that D6's fallback applies. Verified: `origin/development` merged cleanly; `fix-entitled-list-paging` is archived at `openspec/changes/archive/2026-12-13-fix-entitled-list-paging` and shipped `GET /entities/sources` (recorded in Open Question 1); `openspec validate redesign-admin-overview --strict`

## 2. Reads

- [x] 2.1 Add `src/lib/overview.ts` (design D4): a `Read<T>` result type and `cache()`-wrapped reads for the audit rows (`OVERVIEW_AUDIT_LIMIT = 200`), the entity total, the per-source counts (D6), the candidate relationship total, the connectors and the recent runs. They call `pipelineFetch` inside `pageRead()`, classify failures as `unreachable`, `error` or `timeout` (5 s) with the service named, and rethrow `PipelineAuthError`. Leave the `list*` helpers in `src/lib/api.ts` unchanged. Verify with vitest using a fake fetch: one call per path across several consumers in one render, each failure class, ingestion named for `/ingestion/*`, and a 401 and a 403 reaching `pageRead()` Done in `src/lib/overview.ts`; verified by `overview.test.ts` (fake fetch: one call per path across consumers, each failure class, ingestion named, 401 and 403 reaching `pageRead()`). The reads use the per-source endpoint `GET /entities/sources`.
- [x] 2.2 Add the pure helpers with vitest: the 7-day query count with its "200+" cap; the 14-day UTC day buckets with zero days, starting at the oldest fully covered day when the read is capped; the top five sources with an "and N more" count; and relative-time formatting from a given "now". Verify that the source helper uses the counts it's given, not a page of rows Done in `src/lib/overview-stats.ts` (kept apart from the reads so the helpers import nothing server-side); verified by `overview-stats.test.ts`, including source ranking from the counts given.

## 3. Components and stories

- [x] 3.1 Add the `card` variant to `ErrorState` (design D5): an `h3` title, the failed service in the description, a Retry button that runs `router.refresh()` in a transition, a "Check service status" link to `/help`, and no reference ID. Add stories (ingestion unreachable, pipeline error) and a vitest that Retry calls `router.refresh()` Verified by `ErrorState.test.tsx` (Retry calls `router.refresh()`); the Retry button is `RetryButton.tsx` with its own story.
- [x] 3.2 Add `OverviewCard`: the fixed-height card frame with an `h2` title that is a link stretched over the card, a caption, and loaded, loading, empty and error states. Add stories for each state, in both heights (stat and panel) Verified by `OverviewCard.test.tsx` and stories for each state at both heights.
- [x] 3.3 Update `StatCard` to render inside `OverviewCard` with a link, a caption and the "200+" form, and `RankedList` with a caption and the "and N more" line. Update their stories, including loading and error Verified by `StatCard.test.tsx`, `RankedList.test.tsx` and their updated stories.
- [x] 3.4 Update `BreakdownCard` (design D9): always turn Tremor's legend off, and render its own `<ul>` legend with token swatches when there is more than one series. Add a two-series story. Add the chart's visually hidden summary sentence (D3) Verified by `BreakdownCard.test.tsx`; Tremor's legend is turned off by cloning the chart with `showLegend: false`.
- [x] 3.5 Add `ActivityList` (the recent queries and recent runs rows: one line each, truncated with the full text in `title`, a `<time dateTime>`, and a status mark with a text label) with stories: queries, runs, empty, error Verified by `ActivityList.test.tsx` and stories: queries, runs, empty, error (and loading).
- [x] 3.6 Add `GettingStarted` (design D7) with stories: fresh stack, one step done, a step that couldn't be checked. Verify that `pnpm --filter @opencg/admin-ui build-storybook` exits 0 and every new component has a `*.stories.tsx` neighbour `GettingStarted` with `gettingStartedSteps()` in `overview-stats.ts`; verified by tests, and `pnpm --filter @opencg/admin-ui build-storybook` exits 0 with a `*.stories.tsx` beside every new component.

## 4. The overview page

- [ ] 4.1 Rebuild `src/app/page.tsx` (design D1–D3, D8, D10): `PageHeader` with the new `PAGES.overview.description`; an outer `Suspense` awaiting the entity total and audit reads that renders the checklist, the grid and the Entities, Queries, Query activity and Recent queries cards; and an inner `Suspense` per remaining card with a skeleton of its final height. Every timestamp and number is formatted on the server. Remove today's `topSources` from a page of entities and the `make ingest-git` copy. Verify with vitest renders: honest totals, the cap, the labels and links, no text containing `make `, a failed ingestion read shown as a card error and not `0`, and the checklist states
- [ ] 4.2 Add `e2e/overview.spec.ts`, verified with `make e2e`: every card and link on a seeded stack; the Entities card equals the entity list's total for the signed-in user; each card link reaches its page; a recent query opens its audit record; the checklist's links reach `/ingestion#run-now` (repository field focused) and `/help#connect`
- [ ] 4.3 Cover the overview's states with #19's gates. Playwright can't fault the admin UI's server-to-server reads, and the shared stack is never stopped, so:
  - `make e2e`'s axe, layout and phone-width gates run on `/` on the seeded stack, with no `/` warning over 0.01;
  - `make storybook-a11y` checks the empty, loading and error stories of every overview component in both themes;
  - the layout and phone-width checks also run, as #19's did, against the production build on a private port with a stub pipeline: an empty catalogue, a seeded one, and ingestion reads slowed by 5 s. Record the scores in the pull request.

  Verify with `make e2e` and `make storybook-a11y`
- [ ] 4.4 Check by hand on your own local stack, never the shared one: with `docker compose stop ingestion`, the Connectors and Recent ingestion runs cards show the ingestion error, the other cards render, and Retry recovers after a restart without a reload. Note the result in the pull request

## 5. Accessibility exceptions

- [ ] 5.1 Remove both `BreakdownCard` entries from `STORY_EXCEPTIONS` in `e2e/a11y-exceptions.ts`, and remove `redesign-admin-overview` from `RedesignItem`. Update `src/lib/a11y-exceptions.test.ts` so it asserts the story list holds no overview component and the route list holds no `/` entry. Verify with vitest and `make storybook-a11y`, and with `make e2e`'s accessibility spec on `/`

## 6. Documentation

- [ ] 6.1 Update `docs/ADMIN_UI.md`: the Overview row in the pages table, and a short "The overview" section on what each card counts (including the "200+" cap and UTC days), the getting-started checklist, and what a card error means. Follow `docs/STYLE.md`. Verify with `make check-docs`

## 7. Verification

- [ ] 7.1 `pnpm --filter @opencg/admin-ui lint`, `typecheck`, `test` and `build-storybook`, and `next build`, all succeed from a clean checkout
- [ ] 7.2 `make smoke` and `make e2e` pass against a live stack in the default `oidc` test mode and with `OPENCG_TEST_AUTH_MODE=none`
- [ ] 7.3 The full `make hydration-stress` (7 × 30) exits 0 against the production admin UI image, with `/` in its route list
- [ ] 7.4 `make check-docs`, `make check-roadmap`, `make check-agent-guides`, `make storybook-a11y` and `openspec validate redesign-admin-overview --strict` pass
- [ ] 7.5 The owner walks through `/` on an empty stack, a seeded stack and with ingestion stopped, in both themes and at phone width, and accepts it, or the findings are fixed or moved to a roadmap item

## 8. Archive

- [ ] 8.1 After `redesign-admin-ui` is archived (this change's ADDED requirement relies on its exceptions-file requirement being in the baseline), check whether `fix-entitled-list-paging`'s archived delta modified "Overview dashboard at /". If it did, restate this change's MODIFIED requirement as it reads after both. Then run `openspec archive redesign-admin-overview` and delete its item from `ROADMAP.md` in the same pull request. Verify with `make check-roadmap` and `openspec validate --strict` on the merged specs
