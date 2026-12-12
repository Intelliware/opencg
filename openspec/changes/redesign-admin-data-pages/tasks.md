## 1. Roadmap and prerequisites

- [x] 1.1 Set the `redesign-admin-data-pages` item in `ROADMAP.md` to `proposed` with Owner `emphilip`. Extend its Problem, Scope, Capabilities (`retrieval-pipeline`, `catalog-store`) and Source with the 2026-12-10 usability audit's findings: the unreadable audit record, query log paging and search, and entity title search. Verify with `make check-roadmap` and `openspec validate redesign-admin-data-pages --strict`
- [x] 1.2 On the owner's approval, set the item to `in-progress` and record the owner's answers to the design's Open Questions in design.md. Verify with `make check-roadmap` Approved 2026-12-11 (owner: "approved on all"); each open question in design.md takes the default the design states.
- [ ] 1.3 Confirm that `redesign-admin-ui` (PR #19) has merged, and rebase this branch onto `main`. Re-check the line references in design.md's Context against the merged code
- [ ] 1.4 Record the state of `surface-admin-write-errors`, `fix-entitled-list-paging`, `add-entity-descriptions`, `add-graph-entitlement` (PR #25) and `add-document-links` in design D1: merged, in review or dropped. Phases 6, 7 and 8 wait for the first four. If one is dropped, update this proposal before starting the phase that needs it
- [ ] 1.5 Check with `redesign-admin-overview` whether it has added `ReadResult` and an `ErrorState` variant. Reuse them if so, and otherwise add them here in phase 3 (design D3)

## 2. Pipeline: query log paging and the entity lookup

- [ ] 2.1 Check that `105_audit_query_search.sql` is still unused in `infra/postgres/init/` on `main` and on open branches (`100_ontology.sql` is taken by `add-domain-ontology`, PR #27), and renumber if not. Add `infra/postgres/init/105_audit_query_search.sql`: a re-runnable `CREATE INDEX IF NOT EXISTS audit_log_query_trgm_ix ON opencg.audit_log USING gin (query gin_trgm_ops)`, with the `make db-apply` note in its header as `080_retrieval_fts.sql` has. Verify that it applies twice on a scratch database without error and that the append-only triggers are unchanged
- [ ] 2.2 `storage/audit.py` `list_recent`:
  - keyset on `(created_at, id) DESC` with an optional `before`;
  - filters for `principal`, `outcome`, `correlation_id` and an escaped `ILIKE` on `query`;
  - returns rows plus the next cursor.

  Verify with fake `_Pool` / `_Conn` tests on the SQL, arguments and escaping
- [ ] 2.3 `GET /audit/recent` in `app.py`:
  - the parameters with their limits (`limit` 1–200, `q` 3–200);
  - base64url cursor encoding and a 422 for a malformed cursor;
  - `{items, next_cursor}`, tenant scope unchanged.

  Verify with route tests for each filter, the cursor round-trip, the last page (`null`), the 200 cap and tenant scoping
- [ ] 2.4 `storage/catalog.py`: a `lookup_refs(tenant, ids)` that returns compact references in one query, without the body. It returns tombstoned rows, and nothing for an empty list without querying. Verify with fake-pool tests
- [ ] 2.5 `POST /entities/lookup` in `admin_routes.py`:
  - 1–200 IDs, deduplicated;
  - one `_allowed_ids` call with `tool = "entity.lookup"`;
  - request order kept, hidden and missing IDs omitted alike.

  Add `("POST", "/entities/lookup"): "entity.read"` to `ROUTE_ACTIONS`. Verify that `test_every_route_has_an_action` passes, and with tests for order, omission, one OPA call, 422 limits and `503 policy_unavailable`
- [ ] 2.6 Add `EntityRef` lookup and audit page types to `packages/shared` and `opencg_shared/types.py`. Verify with `pnpm -r typecheck` and pytest
- [ ] 2.7 Document the new parameters, `next_cursor` and the lookup route in `docs/API.md`, and the new init script in `docs/OPERATIONS.md`. Verify with `make check-docs`

## 3. Admin UI foundations

- [ ] 3.1 `ReadResult<T>` in `src/lib/api.ts` (design D3). Move the list and detail reads (`listRecentAudits`, `getAudit`, `listEntities`, `getEntity`, `listConnectors`, `listRecentRuns`) to it, keeping `PipelineAuthError` thrown for 401 and 403 and `cache()` on the detail reads. Update the overview page's callers so it renders as before. Verify with vitest for each status, a refused connection, `policy_unavailable` and a 502 from the ingestion proxy
- [ ] 3.2 `ErrorState` `section` variant (an `h2`, the service named, Retry with `router.refresh()`, "Check service status"), with stories. Verify with `make storybook-a11y`
- [ ] 3.3 `DataTable` with priority columns, a hidden caption, a stretched row link, roving focus (`↑`, `↓`, `Home`, `End`), skeleton rows and empty and error slots, with stories (default, empty, loading, error, narrow). Verify with vitest for the keyboard behaviour and with Storybook at 360 px
- [ ] 3.4 `FilterBar` (a GET form, labelled fields, `data-page-search`, chips, "Clear filters", dropping `offset` and `before`, the length check on `q`) and `Pagination` (offset and cursor modes, disabled controls with no `href`), with stories. Verify with vitest
- [ ] 3.5 `LiveRegion`, with a story. Verify with vitest that a message is announced once
- [ ] 3.6 Route-scoped commands in `src/lib/commands.ts` (`route`, `usePageCommand(id, handler, enabled)`), the two hand-offs "Search entities for “…”" and "Search queries for “…”", and the coverage test extended to scoped commands. Verify with vitest, and that opening and filtering the palette still makes no request (existing e2e)

## 4. Ingestion page

- [ ] 4.1 `RunNowDialog`, holding the existing form, field `id`, error text and permission handling, opened from a "Run now" button in the page header. `/ingestion#run-now` and the palette command open it with the field focused. Closing it clears the hash and restores focus. Remove the inline `RunNowPanel`, moving its tests to the dialog. Add stories (default, error, denied). Verify with vitest and `keyboard.spec.ts`'s existing run-now checks
- [ ] 4.2 `RunStatus` (a word and an icon per status), with stories, and the runs list as a client `DataTable` seeded by the server, with `<time suppressHydrationWarning>`
- [ ] 4.3 The `/api/proxy/ingestion/runs/recent` route handler, and live polling: every 3 s while a run is active, paused while the tab is hidden, back-off on failure with the paused message, started at once by a new run. Connector summaries come from the same runs, and `LiveRegion` announces terminal states. Verify with vitest using fake timers for each case
- [ ] 4.4 Register "Refresh runs" for `/ingestion`, and give the connectors and runs their could-not-load states. Verify with vitest
- [ ] 4.5 Run `make hydration-stress` (the full 7 × 30). Verify that it exits 0

## 5. Query pages

- [ ] 5.1 `/queries` on `DataTable` (date and time, user, tool, query, tokens and cost, latency, outcome), with `FilterBar` (`q`, `principal`, `outcome`, `correlation_id`), cursor `Pagination`, and the nothing-yet, no-matches and could-not-load states. `QueryRow` becomes column definitions, with its stories kept. Verify with vitest and at 360 px
- [ ] 5.2 `AuditContextList` with stories (all available, some unavailable, tombstoned and changed, an older record with no decisions), and `AuditRecordView` with plain labels, `CopyValue` on the correlation ID, the context list, candidates with decisions and plain reasons, and no fragment text. Lookups go through `POST /entities/lookup` in batches of 200. Verify with vitest, including that an unavailable row has no link and the same markup for hidden and missing IDs
- [ ] 5.3 `/queries/[id]`: not-found only for 404, the could-not-load state otherwise, and "Copy correlation ID" registered. Verify with vitest

## 6. Entity pages (after `surface-admin-write-errors`)

- [ ] 6.1 `/entities` on `DataTable` with the "Tombstoned" badge, offset `Pagination` ("Previous", "Next", "Showing 1–50 of N"), `FilterBar` (`source`, `classification`, `freshness_state`) and the three states. `EntityRow` becomes column definitions, with its stories and tests updated from "RIP". Verify with vitest and at 360 px
- [ ] 6.2 `/entities/[id]`: Tombstone in the page header through `surface-admin-write-errors`' confirmation dialog and write helper, replacing `confirm()`. Register "Tombstone this entity" (enabled only when not tombstoned) and "Copy entity ID". Not-found only for 404. Verify with vitest, including that cancel sends nothing and returns focus

## 7. Entity title search (after `fix-entitled-list-paging`)

- [ ] 7.1 `storage/catalog.py` `list_entities`: an optional escaped `title_contains` on the query as `fix-entitled-list-paging` left it, with `total` over the same filter. `GET /entities?q=` takes 3–200 characters and answers 422 otherwise. Verify with fake-pool and route tests, and with `EXPLAIN` on a seeded demo catalogue showing `entity_title_trgm_ix`
- [ ] 7.2 The `q` field in the entity `FilterBar`, with `/` focus. Verify with vitest and the "Search entities for “…”" hand-off

## 8. Descriptions, document details and concepts (after `add-entity-descriptions` and `add-graph-entitlement`)

- [ ] 8.1 Pipeline:
  - add `description` to `catalog.lookup_refs` and `POST /entities/lookup`;
  - add `parent_entity_id`, `parent_title` (a `LEFT JOIN` on the parent's primary key) and `heading_path` (`metadata->'heading_path'`) to `catalog.list_entities` and the `GET /entities` items.

  Verify with fake-pool and route tests, including null fields for a document and a chunk with no headings, and that no body column is selected
- [ ] 8.2 `GET /graph/concepts?source_entity_id=` on `add-graph-entitlement`'s route: current source rows of the entity or its chunks, the entity checked through `_allowed_ids` (an empty page when hidden or missing), and concepts through `entitle_graph`'s projection. `ROUTE_ACTIONS` is unchanged. Verify with tests for a document's chunk concepts, a hidden entity and a missing ID answering the same empty page, a concept with no entitled source omitted, and the route-coverage test still passing. Document the parameter and the list items' new fields in `docs/API.md`
- [ ] 8.3 `EntitySummary` (title, description clamped to two lines, `doc_type` badge, chunk context "<parent title> › <heading path>", nothing for a null description), with stories. Use it in the `/entities` rows and in `AuditContextList`. Verify with vitest that a null description renders no element and no text
- [ ] 8.4 Entity page: the description in the header, `DocumentDetails` (type, owner, version, effective and review dates as written, only those present, the parent's details for a chunk, no block when empty), and `EntityConcepts` (up to 50, each a button opening `ConceptPanel` through `?concept=<id>` with `router.replace` and `scroll: false`, "Show all in the graph", the "no concepts yet" text, and the section's could-not-load state). Add stories for each. "Related documents" is not rendered until `add-document-links` supplies links. Verify with vitest, including that no "Related documents" text appears
- [ ] 8.5 `ConceptPanel` (design D15): reuse it if PR #35 has landed. Otherwise build it to #35's specification, with its stories and unit tests, in `src/components/ConceptPanel.tsx`. Opening `/entities/<id>?concept=<cid>` directly opens the panel. Verify with vitest that opening and closing keep the scroll position and that browser Back closes the panel
- [ ] 8.6 Update `entities.spec.ts`: a fixture document's row shows its description, and its page shows "Document details" for the fixture's front matter and lists at least one concept. Clicking a concept opens the panel with its details and adds `?concept=<id>`, the page's scroll position is unchanged, and `Esc` closes the panel and returns focus to the concept's button. Add the entity page with concepts, and with a concept's panel open, to the axe routes in both themes. Verify with `make e2e`

## 9. Accessibility, e2e and docs

- [ ] 9.1 Remove `"redesign-admin-data-pages"` from `RedesignItem` in `e2e/a11y-exceptions.ts`. Extend `src/lib/a11y-exceptions.test.ts` to refuse entries for the five routes and this change's components. Add a filtered `/entities?q=…`, a second `/queries` page and the open run-now dialog to the axe routes. Verify that `make e2e`'s accessibility spec and `make storybook-a11y` pass with no new entries
- [ ] 9.2 e2e updates:
  - `entities.spec.ts`: title search, "Previous" and "Next", the confirmation dialog instead of `page.once("dialog")`, and "Tombstoned" instead of "RIP";
  - `queries.spec.ts`: context entities as titled links instead of raw IDs, "Older" paging, and a correlation ID filter;
  - `ingestion.spec.ts`: Run now through the dialog, and the row reaching Succeeded with no reload;
  - a new `data-states.spec.ts`: the live runs read failing through request routing shows the paused message and Retry.

  Verify with `make e2e` in `oidc` and `none` modes
- [ ] 9.3 `docs/ADMIN_UI.md`: the data pages, filters and URL parameters, paging, the audit record (each label mapped to its API field, and why fragment text isn't shown), entity descriptions, document details and concepts, live run status, and the new palette commands, following `docs/STYLE.md`. Verify with `make check-docs` and the shortcut documentation vitest

## 10. Verification

- [ ] 10.1 `pnpm --filter @opencg/admin-ui lint`, `typecheck`, `test` and `build-storybook`, `next build`, pipeline `pytest` and `ruff` all pass from a clean checkout
- [ ] 10.2 `make smoke` and `make e2e` pass against a live stack in `oidc` and `none` modes. The audit insert time in the smoke run shows no regression from the new index
- [ ] 10.3 The full `make hydration-stress` (7 × 30) exits 0 against the production admin UI image
- [ ] 10.4 By hand on your own stack: with the pipeline stopped, all five pages show "could not load", never an empty state or "not found"
- [ ] 10.5 `make check-docs`, `make check-roadmap`, `make check-agent-guides`, `make opa-test` and `openspec validate redesign-admin-data-pages --strict` pass
- [ ] 10.6 The owner walks through the five pages in both themes and at phone width, and accepts them, or the findings are fixed or moved to a roadmap item

## 10b. Editable description, understanding and quality (owner request 2026-12-11)

- [ ] 10b.1 Entity page header: Edit beside the description for admins, using `DescriptionEditor` from `add-entity-descriptions`
- [ ] 10b.2 Document pages: `UnderstandingCard` with `RatingControl` under Document details and the quality badge in the header, from `add-document-understanding`; nothing rendered before it lands
- [ ] 10b.3 Entity list: quality badge and the Quality sort
- [ ] 10b.4 Stories and e2e for editing and rating on the redesigned pages

## 11. Archive

- [ ] 11.1 After `redesign-admin-ui` is archived (this change builds on its requirements), and after `fix-entitled-list-paging` if it modifies "Admin list query" or "Entitlement on entity routes" (restate them from its text first, design D1), run `openspec archive redesign-admin-data-pages`. Delete the item from `ROADMAP.md` in the same pull request. Verify with `make check-roadmap` and `openspec validate --strict`
