Roadmap item: [`redesign-admin-data-pages`](../../../ROADMAP.md#redesign-admin-data-pages)

## Why

Roadmap item `redesign-admin-data-pages` (Now band), the second slice of the admin UI redesign. `redesign-admin-ui` (PR [#19](https://github.com/Intelliware/opencg/pull/19)) built the design tokens, the app shell, the command palette, the page frame and the quality gates, and left the page bodies of the entity, query and ingestion pages to this item. Like that change, this item sits in Now but outside the benchmark programme: it changes no retrieval, ingestion or graph behaviour, so it neither blocks the programme nor waits for it. `docs/DEMO.md` and `add-comparison-demo` walk audiences through the query log, so a readable audit trail helps the programme's demo.

The item's Problem still holds on the `redesign-admin-ui` branch:

1. **The lists don't fit.** Entity and query rows use fixed-pixel grid tracks. They scroll sideways inside their box rather than fitting: a query row is 709 px wide on a 390 px phone. The query list has no column headers and shows a time with no date.
2. **Filters are bare inputs**, and nothing on the query list can be filtered at all.
3. **A failure reads as an empty catalogue.** Every list read in `src/lib/api.ts` returns `[]` on any non-OK answer, so a stopped pipeline shows "No entities match" and a stopped ingestion service shows no runs. Detail reads return `null`, so an outage shows "not found".
4. **Browser dialogs and stale state.** Tombstone uses `confirm()`, and a started ingestion run only changes status when you reload.
5. **Jargon.** Tombstoned entities carry a bare "RIP" badge.

An audit of the running admin UI on 2026-12-10 found five more problems on the same pages. Three need more than the item's Scope allowed, so this change extends it (see Impact):

6. **The query detail page can't be read.** `/queries/[id]` (`AuditRecordView.tsx`) lists the final context as raw entity UUIDs with no titles and no links, and only counts the candidates. Its labels are field names (`created_at`, `correlation_id`, `final_context_hash`), and nothing in the body takes focus.
7. **The query list stops at 100.** `/queries` reads the newest 100 rows. `GET /audit/recent` takes only `limit`, so there's no way to page back or search.
8. **No title search on entities.** `/entities` filters by source, classification and freshness only. Its disabled "← prev" is still a link element, and the "RIP" label is item 5.

Problems 2 to 5 and the disabled-link fix were already in Scope.

After reviewing screenshots of this proposal, the owner asked for one more (2026-12-10): "Entities should have a description as well so it's easier to see how they relate to each other."

9. **An entity says nothing about itself.** A list row is a title or a file path. A chunk doesn't say which document or section it comes from. The entity page shows no document type, owner or dates, and nothing about the concepts the graph found in it. The sibling proposal `add-entity-descriptions` adds the data: a short `description` on every entity, and parsed front matter in `metadata.front_matter`. This change shows it, along with the entity's graph concepts.

## What Changes

- **One data table** (`DataTable`) for the entity, query and ingestion lists: a real `<table>` with column headers, columns ranked by priority so that low-priority ones fold into the first cell's second line below 640 px, and one tab stop per table with arrow-key movement between rows. At 360 px the lists fit without scrolling sideways.
- **URL-driven filter bars** (`FilterBar`). Each filter is a URL parameter, so a filtered view can be bookmarked and shared. The form works without JavaScript, `/` focuses its search field, and changing a filter returns to the first page.
  - **Entities:** title search (`q`), source, classification, freshness.
  - **Queries:** query-text search (`q`), user, outcome, correlation ID.
- **Honest empty and failure states.** List and detail reads return a result that says whether the read worked. Each page then shows one of four states:
  - **Nothing yet:** an `EmptyState` with the next step.
  - **No matches:** an `EmptyState` with "Clear filters".
  - **Could not load:** an inline `ErrorState` naming the service, with Retry and a link to `/help`.
  - **Not found:** for a 404 on a detail page only.
- **Paging that works.** A shared `Pagination` component, where an unavailable direction is a disabled control, not a link. Entities keep offset paging. Queries use a keyset cursor ("Older", "Newest"), because new rows arriving would shift offset pages.
- **A readable audit record** on `/queries/[id]`:
  - plain labels ("When", "User", "Correlation ID", "Context fingerprint"…), with a copy control for the correlation ID;
  - the final context as a ranked list of catalogue entities: title, source, classification and a link to `/entities/<id>`, marked when the entity has changed since the query;
  - the candidates with their decision in plain words (included, denied by policy, dropped for the token budget) and the policy's reason.

  Titles come from one new pipeline read, `POST /entities/lookup`, filtered by entitlement for the viewer. An entity the viewer may not see is shown exactly as a missing one, as "Unavailable" with its ID. Fragment text is not shown, because the audit row records IDs and a hash, not the text the model received (design D4). The Ask sandbox proposal, PR [#29](https://github.com/Intelliware/opencg/pull/29), is where a full context window is shown, and this page links to it once it ships.
- **Ingestion:**
  - a "Run now" button in the page header opens a run-now dialog. The palette's "Start a git ingestion run" and `/ingestion#run-now` open it with the repository field focused;
  - run status updates live, by polling through a new `/api/proxy/ingestion/runs/recent` route handler every few seconds while a run is queued or running, paused when the tab is hidden;
  - a polite live region announces when a run finishes.
- **Entities describe themselves** (design D13, D14). An entity with no description (a row written before the backfill) shows no description line, not a placeholder.
  - **Entity list:** each row shows its description as a second line, clamped to two lines, and its document type as a badge. A chunk shows its parent's title and its heading path ("Fee schedule › Wire transfers").
  - **Entity page:**
    - the description sits under the title;
    - a "Document details" block lists the type, owner, version, effective date and review date from front matter, only those present;
    - "Concepts in this document" lists the graph concepts found in the entity or its chunks. Clicking one opens the shared `ConceptPanel` slide-over from PR [#35](https://github.com/Intelliware/opencg/pull/35) on the right (design D15). The URL gains `?concept=<id>` and the page keeps its scroll position;
    - a "Related documents" section stays hidden until `add-document-links` provides the links.
  - **Query detail:** each resolved context entity shows its description line.
- **Plain-language labels:** "Tombstoned" instead of "RIP"; column headers in sentence case; outcome and status as words with an icon, not colour alone.
- **Page actions in the command palette.** Commands can be scoped to a route. Each page registers its actions:
  - **On `/entities/[id]`:** "Tombstone this entity" (opens the confirmation) and "Copy entity ID".
  - **On `/queries/[id]`:** "Copy correlation ID".
  - **On `/ingestion`:** "Refresh runs".
  - **Everywhere:** two hand-offs that carry the typed text, "Search entities for “…”" and "Search queries for “…”".
- **Accessibility exceptions.** `e2e/a11y-exceptions.ts` lists no entry for these routes today. This change removes `redesign-admin-data-pages` from its `RedesignItem` type, so no entry can be added for them later.
- **Pipeline reads**, each with tests:
  - **`GET /entities?q=`:** a case-insensitive title match of 3 to 200 characters, served by the existing `entity_title_trgm_ix`.
  - **`GET /audit/recent`:** gains `before` (an opaque keyset cursor on `created_at, id`), `q` (query text), `principal`, `outcome` and `correlation_id`, and returns `next_cursor`. `limit` is capped at 200. Query text is served by a new trigram index in `infra/postgres/init/105_audit_query_search.sql`.
  - **`POST /entities/lookup`:** takes up to 200 IDs and returns compact references (`entity_id`, `title`, `description`, `source`, `source_uri`, `classification`, `updated_at`, `tombstoned_at`) for the ones the caller may see, in request order, from one OPA decision. It maps to the existing `entity.read` action in `ROUTE_ACTIONS`.
  - **`GET /entities` chunk context:** each item gains `parent_entity_id`, `parent_title` and `heading_path`, which are null for a document. The parent's title comes from a join on the primary key.
  - **`GET /graph/concepts?source_entity_id=`:** lists the concepts with a current `concept_source` row from that entity or its chunks, through `add-graph-entitlement`'s projection. It answers an empty page when the caller may not see the entity, exactly as for an entity with no concepts. It is a filter on a route already mapped to `graph.read`, so `ROUTE_ACTIONS` needs no new entry (design D14).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `admin-ui`: modifies "Content management" (title search, plain labels, the confirmation dialog) and "Content ingestion control" (the run-now dialog, live status). Adds the data table, filter bars, empty and could-not-load states, query log paging and search, the readable audit record, palette page actions, no accessibility exceptions on these routes, and Storybook coverage for the new components.
- `admin-ui` also adds entity descriptions and document details, and the entity page's concepts and related-documents sections.
- `retrieval-pipeline`: modifies "Entitlement on entity routes" to cover the lookup route. Adds title search on the entity list, chunk context on list items, the entity lookup endpoint, concepts by source entity, and query log paging and filters.
- `catalog-store`: modifies "Direct query" and "Admin list query" for the title filter and chunk context. Adds the entity reference lookup.

`entitlement-audit` is unchanged. The lookup is an allowed read, so it writes no access-audit row, and the entitlement rule for entity routes lives in `retrieval-pipeline`.

## Impact

- **Admin UI** (`services/admin-ui/`):
  - **Pages:** `src/app/entities/`, `src/app/entities/[id]/`, `src/app/queries/`, `src/app/queries/[id]/` and `src/app/ingestion/`.
  - **New shared components, each with stories:** `DataTable`, `FilterBar`, `Pagination`, `RunNowDialog`, `RunStatus`, `AuditContextList`, `LiveRegion`, `EntitySummary` (title, description and chunk context), `DocumentDetails` and `EntityConcepts`.
  - **Changed components:** `EntityRow`, `QueryRow` and `IngestionRunRow` become `DataTable` column definitions. `AuditRecordView` and `ConnectorCard` are restyled. `ErrorState` gains a `section` variant.
  - **Libraries:** `src/lib/api.ts` returns a read result from list and detail reads. `src/lib/commands.ts` gains route-scoped commands.
  - **New route handler:** `src/app/api/proxy/ingestion/runs/recent/route.ts`.
- **Pipeline:**
  - `admin_routes.py` (lookup, `q`), `app.py` (`/audit/recent` cursor and filters), `storage/catalog.py`, `storage/audit.py` and `security.py` (`("POST", "/entities/lookup"): "entity.read"`);
  - wire types in `packages/shared` and `opencg_shared/types.py`.
- **Database:** `infra/postgres/init/105_audit_query_search.sql`, a re-runnable trigram index on `opencg.audit_log.query`. Existing volumes apply it with `make db-apply SQL=105_audit_query_search.sql`.
- **Tests:**
  - pipeline unit tests on the fake `_Pool` / `_Conn` pattern;
  - vitest for the read results, the table's keyboard behaviour, the filter bar, the pagination, live polling and the commands;
  - e2e updates. `entities.spec.ts` covers the confirmation dialog, "Tombstoned" instead of "RIP", title search and pagination labels. `queries.spec.ts` covers entity links instead of raw IDs, paging and search. `ingestion.spec.ts` covers the dialog and live status without a reload.
  - a new e2e check that a stubbed failing read shows "could not load", not an empty state.
- **Docs:** `docs/ADMIN_UI.md` (the data pages, filters, palette actions), `docs/API.md` (the new parameters and route) and `docs/OPERATIONS.md` (the new init script).
- **Dependencies:** none added.
- **Roadmap:** this pull request extends the item's Problem, Scope, Capabilities and Source with the audit's findings 6 to 8, and its Scope with the owner's request in problem 9. They belong here, not in a new item, because they are the same five pages. The pipeline reads are small additions that serve only these pages, and each uses an existing index or one new index.
- **Sibling changes proposed alongside this one** (design D1 sets the order):
  - `surface-admin-write-errors` provides the shared write helper and the confirmation dialog, including the entity tombstone. This change reuses both and adds none of its own;
  - `fix-entitled-list-paging` makes `GET /entities` return full pages and totals that count only visible rows. This change's title search is one more filter on that query;
  - `add-entity-descriptions` (branch `add-entity-descriptions`, off `main`) adds `description` and `metadata.front_matter` to `GET /entities` and `GET /entities/{id}`. This change only displays them, and adds `description` to its own lookup;
  - `add-graph-entitlement` (PR [#25](https://github.com/Intelliware/opencg/pull/25)) adds `opencg.concept_source` and the entitled graph projection that "Concepts in this document" reads through;
  - `add-document-links` will fill "Related documents"; until then the section is hidden;
  - `redesign-admin-graph-and-vectors` (PR [#35](https://github.com/Intelliware/opencg/pull/35)) specifies `ConceptPanel`. Whichever of #35 and this change lands first builds it to #35's spec, and the other reuses it;
  - `fix-entitled-list-paging`, `surface-admin-write-errors` and `add-entity-descriptions` are not on this branch's roadmap (the first two are added in PR [#30](https://github.com/Intelliware/opencg/pull/30)), so `make check-roadmap` won't accept them in `Depends on`. `add-graph-entitlement` and `add-document-links` are on it but stay out of `Depends on` too, because this change ships without them (D13 and D14 say what renders). Design D1 sets the order instead.
- **Roadmap neighbours:**
  - `redesign-admin-overview` also needs reads that report failure. One read-result shape is shared, and whichever lands first adds it (D3);
  - `add-permission-aware-admin-actions` will disable Tombstone and Run now for users who can't take them. This change leaves the page-header actions and palette commands ready for that;
  - `add-answer-sandbox` (PR [#29](https://github.com/Intelliware/opencg/pull/29)) shows full context windows. The audit page links to it rather than duplicating it.
