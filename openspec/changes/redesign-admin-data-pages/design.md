## Context

See `proposal.md` (Why) for the problems. This change builds on `redesign-admin-ui` (PR #19), which is approved and implemented but not merged. The constraints that shape the approach:

- **What `redesign-admin-ui` provides,** and this change reuses without restyling:
  - the semantic tokens and the lint rule against raw colours;
  - `PageHeader` with breadcrumbs and an actions slot, and the per-route `loading.tsx` skeletons;
  - `EmptyState`, `ErrorState` (one `page` variant, an `h1`), `PageSkeleton` and `CopyValue`;
  - the command registry in `src/lib/commands.ts`, the shortcut map (with `/` focusing `[data-page-search]`) and `src/lib/pages.ts`;
  - the gates: axe on every route in both themes, layout shift, phone width at 360 px, reduced motion, and the checked-in `e2e/a11y-exceptions.ts`.
- **The pages today, on that branch:**
  - `/entities`: `EntityRow` with `grid-cols-[1fr_80px_90px_90px_140px_50px]` inside an `overflow-x-auto` box, a GET filter form (`EntityFilters`), offset paging with `<a>` elements whose disabled state has no `href`, and a "RIP" badge.
  - `/queries`: `listRecentAudits(100)`, `QueryRow` as a grid link 709 px wide, time only, "ERR"/"OK".
  - `/queries/[id]`: `AuditRecordView` with field-name labels, raw UUIDs and a candidate count.
  - `/ingestion`: connector cards, an inline `RunNowPanel`, and a runs grid that only changes on reload.
  - `/entities/[id]`: Tombstone through `window.confirm()` in `EntityDetailView.tsx`.
- **Reads hide failure.** In `src/lib/api.ts`, every list read returns `[]` (or `{items: [], total: 0}`) on any non-OK status, and detail reads return `null`. A 401 or 403 is already thrown as `PipelineAuthError` and handled by `pageRead()`.
- **Pipeline routes:**
  - `GET /audit/recent` takes only `limit` (unbounded) and orders by `created_at DESC`. `audit_log_tenant_ix` is `(tenant, created_at DESC)`, `audit_log_principal_ix` is `(principal, created_at DESC)` and `audit_log_correlation_ix` is `(correlation_id)`.
  - `GET /entities` filters by source, classification and freshness. `entity_title_trgm_ix` (GIN, `gin_trgm_ops`) already exists and is unused by the admin list.
  - `GET /entities/{id}` makes one OPA call, the lineage reads and the audit-appearances read.
- **The audit row records IDs, not text.** `opencg.audit_log` stores `candidate_ids`, `candidate_decisions`, `final_entity_ids` and `final_context_hash`. It doesn't store the fragment text, the chunk version or a per-fragment content hash.
- **Entitlement.** A catalogue route must not list an entity the caller may not retrieve, and `GET /entities/{id}` answers 404 for it, exactly as for a missing one ("Entitlement on entity routes"). `audit.read` is granted to `reader` and `admin`.
- **Sibling changes proposed at the same time:** `surface-admin-write-errors` (the write helper, the confirmation dialogs), `fix-entitled-list-paging` (full pages and visible-only totals) and `add-entity-descriptions` (`description` and `metadata.front_matter` on entities). None of them is merged or on this branch's roadmap. `add-graph-entitlement` (PR #25, `opencg.concept_source`) and `add-document-links` (declared links) are on the roadmap but not merged.

## Goals / Non-Goals

**Goals:**

- The five pages on the new design system, fitting a 360 px screen without sideways scrolling inside the lists.
- A failure never reads as "nothing here", and "nothing here" never reads as a failure.
- An audit record that says, in plain words, what the request asked, which catalogue entities it used and why the others were left out, without revealing an entity the viewer may not see.
- A query log you can page and search, and an entity list you can search by title.
- Live ingestion status with no reload.
- No accessibility exceptions for these routes, now or later.

**Non-Goals:**

- Showing the fragment text a model received (D4). The Ask sandbox, `add-answer-sandbox`, shows full context windows.
- Column sorting, saved views, bulk actions or CSV export.
- Filtering the audit record itself by entitlement (Open Questions, 1).
- Disabling actions by role (`add-permission-aware-admin-actions`).
- The write helper, the confirmation dialog component and full entity pages under entitlement, which come from the sibling changes (D1).
- The overview, graph and vector pages (`redesign-admin-overview`, `redesign-admin-graph-and-vectors`).
- New metrics. The new reads are ordinary pipeline routes, already counted by the request metrics.

## Decisions

### D1. Sequencing with the sibling changes

The three changes touch the same files, so the order is fixed:

1. **`redesign-admin-ui` (PR #19) merges first.** This change is stacked on it.
2. **`surface-admin-write-errors` lands before this change's entity-detail phase.** It owns the shared write helper (`res.ok` checks, the pipeline's message, a policy-outage message for 503) and the confirmation dialog, and its scope includes the entity tombstone. This change puts that dialog behind the page header's Tombstone button and the palette's "Tombstone this entity", and builds no dialog of its own. The run-now dialog (D8) is a form, not a confirmation, so it is this change's.
3. **`fix-entitled-list-paging` lands before this change's title-search phase.** It reshapes `catalog.list_entities` so pages fill and totals count only visible rows. Title search is one more `WHERE` clause on that query. Building it first would make that change rebase onto a moving query.

4. **`add-entity-descriptions` lands before this change's entity phases.** It adds `description` to the catalogue and to `GET /entities` and `GET /entities/{id}`, and front matter to `metadata.front_matter`. This change's lookup selects the same column, so its catalogue query can't be written until the column exists.
5. **`ConceptPanel` comes from whichever of PR #35 and PR #36 lands first** (D15).
6. **`add-graph-entitlement` (PR #25) lands before "Concepts in this document".** The concepts-by-source read (D14) is a filter over its `concept_source` table and its entitled projection, and is meaningless without them.
7. **`add-document-links` can land at any time.** "Related documents" stays hidden until it does (D13).

The tasks put the work in this order. The pipeline audit-log reads, the data table, the read results and the ingestion page come first, because they depend on no sibling. A phase that needs a sibling starts only after that sibling merges.

**If a data sibling hasn't landed when this change ships,** its part renders as absent, never as an error or a placeholder:

- **No `add-entity-descriptions`:** no description lines, no document-type badge and no "Document details". Lists and pages read as they do with descriptions null.
- **No `add-graph-entitlement`:** the "Concepts in this document" section and its read aren't built (phase 7 waits). The page shows no concepts section rather than an unfiltered one, because listing concepts without the projection could reveal names drawn from entities the viewer may not see.

- **If a sibling is dropped,** its piece comes back here through an update to this proposal, not inline.
- **Spec deltas:** `fix-entitled-list-paging` will likely modify "Admin list query" and "Entitlement on entity routes" too. Whichever change archives second restates those requirements from the first one's text, as OpenSpec requires.
- *Alternative:* fold both siblings into this change. Rejected: each is a correctness fix that also affects the graph and vector pages, and should not wait for a redesign.

### D2. One data table: semantic rows, priority columns, one tab stop

`DataTable<T>` takes column definitions `{ id, header, cell(row), priority: "primary" | "high" | "low", align? }` and rows with a key and an `href`.

- **Markup:** a real `<table>` with `<th scope="col">` headers and a visually hidden caption naming the list. The primary cell holds the row's link, which is stretched over the whole row with a pseudo-element, so the whole row is a click target and the link's accessible name is the row's title.
- **Narrow screens without sideways scrolling:**
  - below 640 px, `low` columns are hidden (`hidden sm:table-cell`), and their values appear on a second line inside the primary cell (`sm:hidden`), as text, so nothing is lost to a screen reader;
  - below 1024 px, `high` columns stay and `low` ones fold.

  At 360 px a row is the title plus one muted line ("git · internal · 2 Dec 14:05"). Each table fits its box, and the phone-width gate holds without the inner scroll the first slice needed.
- **One tab stop per table (roving `tabindex`).**
  - Only one row link is in the tab order: the first, or the last one focused.
  - `↑` and `↓` move between rows, `Home` and `End` jump to the ends, and `Enter` follows the link (native).
  - With 100 rows, a keyboard user crosses the list in one `Tab` instead of 100.
  - The keys work only while a row link has focus, so they never clash with the single-key shortcuts, which ignore focus inside links anyway: they use arrows, not letters.
- **States:** the table renders its own skeleton rows (the `loading.tsx` files use them, so the first frame matches) and takes `empty` and `error` slots, filled by D3.
- **Dates** are formatted on the server (`redesign-admin-ui` D9b) for the entity and query lists. The ingestion table is a client component (D8) and uses `<time dateTime suppressHydrationWarning>`, as `EntityDetail` does.
- *Alternatives:*
  - **A card list on phones and a table on desktops,** rendered twice. Rejected: two DOMs to test, and duplicated links for screen readers.
  - **A grid with `role="grid"`.** Rejected: a full grid promises cell-by-cell navigation and editing, which these lists don't offer. A table with row links is the honest pattern.
  - **TanStack Table.** Rejected: a dependency for sorting and virtualisation this change doesn't need.

`EntityRow`, `QueryRow` and `IngestionRunRow` become column-definition modules beside the table, so their stories render a one-row `DataTable`. They keep their file names, so the stories and tests stay where reviewers expect them.

### D3. Reads that say whether they worked

List and detail reads in `src/lib/api.ts` return a `ReadResult<T>`:

```ts
type ReadResult<T> =
  | { ok: true; data: T }
  | { ok: false; kind: "not-found" | "unavailable" | "policy-unavailable"; service: "pipeline" | "ingestion"; status?: number };
```

- **Mapping:**
  - **`not-found`:** a 404 on a detail read.
  - **`policy-unavailable`:** a 503 with `code = "policy_unavailable"`.
  - **`unavailable`:** a refused connection or timeout, any other 5xx, or a 502 from the ingestion proxy (`service: "ingestion"`).
  - **401 and 403:** still thrown, so `pageRead()` keeps sending the user to sign in or to the forbidden page.
- **What the pages show:**
  - **Nothing yet:** no filters set and no rows. An `EmptyState` with the next step (Run now, Connect an AI tool).
  - **No matches:** filters set and no rows. An `EmptyState` with "Clear filters".
  - **Could not load:** an `ErrorState` with the new `section` variant (an `h2`), naming the service ("The pipeline isn't answering", "The access policy service isn't answering"), with Retry (`router.refresh()`) and "Check service status" (`/help`). The page header and filter bar stay, so the user keeps their place.
  - **Not found:** detail pages only, as today.
- **Entitlement:** a reader with no visible entities sees "Nothing yet", exactly as on an empty catalogue, so the states reveal nothing that is withheld.
- **Shared with `redesign-admin-overview`,** which needs the same thing for its cards. One shape, one module: whichever change lands first adds `ReadResult` and the `ErrorState` variant it needs, and the other reuses it. The overview's `card` variant (an `h3`) and this change's `section` variant (an `h2`) differ only in heading level.
- *Alternative:* throw on failure and let `error.tsx` catch it. Rejected: it replaces the whole page, filter bar included, and Next hides the message in production, so the page couldn't name the failing service.

### D4. The audit record's context: titles through one entitled lookup, no fragment text

**Titles, sources and classifications come from a new pipeline read, `POST /entities/lookup`.**

- **Request:** `{ "ids": [...] }`, 1 to 200 UUIDs, deduplicated.
- **Response:** `{ "items": [EntityRef…] }`, where each `EntityRef` is `{ entity_id, title, description, source, source_uri, classification, updated_at, tombstoned_at }` (`description` from `add-entity-descriptions`, D13), in request order, for the entities that exist in the caller's tenant and that the caller may see.
- **Implementation:** one SQL read (`WHERE tenant = $1 AND entity_id = ANY($2)`) and one OPA entitlement call (`tool = "entity.lookup"`), through the existing `_allowed_ids`. Tombstoned rows are returned, as `GET /entities/{id}` returns them, so a tombstoned fragment shows as such.
- **Authorization:** `ROUTE_ACTIONS` gains `("POST", "/entities/lookup"): "entity.read"`, so readers and admins may call it under the default policy. It is an allowed read, so it writes no access-audit row.
- **Why POST:** 200 UUIDs make a 7.4 KB query string, past some proxies' URL limits. The route changes nothing.
- *Alternative:* call `GET /entities/{id}` once per entity. Rejected: ten to fifty OPA calls, lineage and audit-appearance queries per page view, for three fields.
- *Alternative:* resolve titles inside `GET /audit/{id}`. Rejected: it would mix the catalogue's entitlement into the audit route, and the lookup also serves the graph's evidence links and the sandbox's sources later.

**An entity the viewer may not see looks exactly like a missing one.**

- The lookup omits both, and the page shows both as "Unavailable" with the ID from the audit row, in the same muted style and with no link.
- Missing entities are real: the smoke fixture's prune and `make demo-reset` delete rows, and re-chunking changes chunk IDs.
- The page says nothing about permissions, and the lookup's response has no count of omitted IDs.
- The IDs themselves are already in the audit record that `audit.read` returns. Whether audit records should hide them is a separate question (Open Questions, 1).

**What the page shows:**

- **Context**, in context order: rank, title (a link to `/entities/<id>`), source, classification, and "Tombstoned" or "Changed since this query" when the entity's `tombstoned_at` or `updated_at` is later than the record's `created_at`.
- **Candidates:** every candidate with its decision ("Included", "Denied by policy", "Dropped: token budget") and the policy's reason in plain words ("needs the `legal` role" for `classification_restricted`). Rows written before `candidate_decisions` existed show the candidate IDs with "—" as the decision.
- **Labels:** "When", "Correlation ID" (with `CopyValue`), "Tenant", "User", "Roles", "Tool", "Latency", "Context fingerprint" (the hash, with a one-line explanation), and "Error" only when there is one.
- **Focus:** every entity link and copy control is focusable, so the body has a keyboard path.
- **Large records:** a page sends at most 200 IDs per lookup call and makes a second call for a larger record. Records today have at most a few dozen candidates.

**Fragment text is not shown.** The audit row stores IDs and a hash, not the text the model received. Showing the entity's current body would present today's text as what the model saw, which is wrong after a re-ingest, and the record keeps no per-fragment hash to detect that. So the page links each entity to its page and marks it when it has changed since the query. A full context window is what the Ask sandbox shows (`add-answer-sandbox`, PR #29). When that ships, the audit page's header gets an "Ask this again" link to it, and this change adds no transcript storage of its own.

### D5. Paging and filtering the query log

`GET /audit/recent` gains these parameters, all optional, and the response gains `next_cursor`:

| Parameter | Meaning | Served by |
|---|---|---|
| `limit` | 1–200, default 50 (today unbounded) | — |
| `before` | An opaque cursor: rows older than the row it names, ordered `(created_at, id) DESC` | `audit_log_tenant_ix` |
| `principal` | Exact user | `audit_log_principal_ix` |
| `outcome` | `ok` or `error` | Filter on the tenant scan |
| `correlation_id` | Exact | `audit_log_correlation_ix` |
| `q` | Query text contains, case-insensitive, 3–200 characters | New `audit_log_query_trgm_ix` |

- **Keyset, not offset.** Rows arrive continuously, so an offset page shifts by however many arrived since the last one, and the next page repeats rows. A keyset cursor on `(created_at, id)` is stable, and uses the existing `(tenant, created_at DESC)` index. The cursor is base64url of `created_at|id`, opaque to clients. A malformed cursor answers 422.
- **The UI pages with "Older" and "Newest".** There's no "Newer" button: going back is the browser's Back, because each page is a URL. A `after` cursor would double the query paths for little gain.
- **Tenant scope is unchanged:** every filter runs inside `tenant = <caller's tenant>`.
- **`q` escapes `%`, `_` and `\`,** and is matched with `ILIKE`, which the trigram index serves from three characters. Shorter text answers 422, and the filter bar says "Type at least 3 characters".
- **The index,** `infra/postgres/init/105_audit_query_search.sql`, is `CREATE INDEX IF NOT EXISTS audit_log_query_trgm_ix ON opencg.audit_log USING gin (query gin_trgm_ops)`. The append-only triggers forbid `UPDATE` and `DELETE` only, so an index is allowed. It's re-runnable, like `080_retrieval_fts.sql`.
- **Readiness doesn't require the index,** because without it `q` is slow, not wrong. `docs/OPERATIONS.md` names the `make db-apply` command.
- **Compatibility:** `items` keeps its shape, so the overview's existing read is unaffected. The only behaviour change is the 200 cap, and the admin UI asks for at most 100.
- *Alternatives:*
  - **Full-text search (`tsvector`) on the query text.** Rejected: users search for fragments of what an agent asked, such as a product code, where stemming and tokenising get in the way.
  - **Search with no index.** Rejected: the audit log is the fastest-growing table.

### D6. Title search on the entity list

`GET /entities` gains `q`: a case-insensitive title match of 3 to 200 characters, `title ILIKE '%' || $n || '%'` with the same escaping, served by the existing `entity_title_trgm_ix`.

- **Order stays `updated_at DESC`,** not relevance, so paging is stable and matches the unfiltered list.
- **Title only, not `source_uri` or body.** The list's "Direct query" rule forbids body scans. `source_uri` has only a btree index, and chunk titles already carry the file path in the fixtures and the demo packs.
- **Totals and pages under entitlement** are `fix-entitled-list-paging`'s (D1); `q` is one more clause in its query.
- *Alternative:* trigram similarity ranking (`%` operator, `similarity()`). Rejected: it ranks fuzzily and re-orders pages, when a contains-match is what an operator expects from a title box.

### D7. URL-driven filter bars

`FilterBar` is a GET `<form>` whose fields are URL parameters.

- **Fields:**
  - **Search:** a field marked `data-page-search`, so `/` focuses it.
  - **Selects:** for known values (classification, freshness, outcome).
  - **Text fields:** for open values (source, user, correlation ID).
- **Submitting** drops `offset` and `before`, so a new filter starts at the first page. Every field has a visible label, and the bar wraps on a phone.
- **Active filters** show as removable chips (the existing `FilterChipBar`, with its focus ring), plus "Clear filters".
- **It works without JavaScript.** A plain GET form needs no client state, and the server page reads `searchParams`, so a filtered URL can be shared and the first render has the results (no layout shift).
- **Validation:** the page checks `q`'s length before it reads, and shows "Type at least 3 characters" under the field without calling the pipeline. The pipeline enforces the same limits (422), and any other 422 it returns shows under the field the same way.
- *Alternative:* filter as you type, with debounced client navigation. Rejected: each keystroke would be a server render and a pipeline read, and it fights the `/` shortcut and IME input.

### D8. Ingestion: a run-now dialog and live status

- **Run-now dialog (`RunNowDialog`).**
  - The page header's actions slot gets a "Run now" button that opens a Radix dialog holding today's form: the repository URL field with its `id`, the ingestion service's error text, and permission handling.
  - The inline panel goes, which also removes the page's widest form at phone width.
  - `/ingestion#run-now` opens the dialog with the field focused, so the palette's "Start a git ingestion run" keeps `redesign-admin-ui`'s behaviour: from another page or on `/ingestion`, the repository field is focused and focus doesn't return to the opener.
  - Closing the dialog clears the hash. Esc returns focus to the opener, or to the Run now button when the dialog was opened from the palette.
- **Live status.**
  - The runs table is a client component, seeded with the server's runs.
  - While any run is `queued` or `running`, it polls `GET /api/proxy/ingestion/runs/recent` (a new route handler, forwarding to the pipeline's `GET /ingestion/runs/recent` under `ingestion.read`) every 3 s.
  - Polling stops when no run is active. It pauses while `document.visibilityState` is `hidden` and resumes on return.
  - On failure it backs off (3, 6, 12, then 30 s) and shows "Live updates paused: the ingestion service isn't answering" with Retry.
  - Starting a run from the dialog starts polling at once.
  - Connector cards' "last run" summaries are derived from the same runs, so they update too.
- **Announcements.** A shared `LiveRegion` (`role="status"`, polite) says "Run for <repo> succeeded: 12 files, 48 chunks" or "Run for <repo> failed" when a run reaches a terminal state, once per run.
- **Status as text and icon,** not colour alone (`RunStatus`: Queued, Running, Succeeded, Failed).
- *Alternative:* server-sent events from the ingestion service. Rejected: it has no event stream, and polling one cheap read every 3 s for the few minutes a run takes is simpler and survives proxies.

### D9. Route-scoped palette commands

`redesign-admin-ui` D5 left page actions to the follow-up slices, in the same registry. Two kinds are added:

- **Static hand-offs,** available everywhere, carrying the typed text: "Search entities for “…”" goes to `/entities?q=…`, and "Search queries for “…”" goes to `/queries?q=…`. Like the existing ones, they navigate with `router.push()` and make no request until chosen.
- **Route-scoped actions.**
  - A command declares `route` (such as `/entities/[id]`). A page registers its handler with `usePageCommand(id, handler, enabled)` while it is mounted.
  - The palette lists a scoped command only on a matching route with an enabled handler. So "Tombstone this entity" doesn't show on a tombstoned entity, or before the dialog it opens exists.
  - Running one calls the handler, which opens a dialog or copies a value. Nothing is fetched to open or filter the palette.

| Route | Commands |
|---|---|
| `/entities/[id]` | Tombstone this entity (opens the confirmation from `surface-admin-write-errors`); Copy entity ID |
| `/queries/[id]` | Copy correlation ID |
| `/ingestion` | Refresh runs |
| Everywhere | Search entities for “…”; Search queries for “…” |

The registry's coverage test gains the route-scoped commands, and fails if a page declares an action without a command. Later, `add-permission-aware-admin-actions` disables a command the user can't run; this change only hides commands that make no sense on the page.

### D10. Plain-language labels

| Today | After |
|---|---|
| `RIP` | Tombstoned |
| `title / uri`, `class`, `freshness`, `updated` | Title, Classification, Freshness, Updated |
| `ERR`, `OK`; `failed`, `succeeded` | Error, OK; Failed, Succeeded (each with an icon) |
| `created_at`, `correlation_id`, `latency_ms`, `final_context_hash`, `error_code` | When, Correlation ID, Latency, Context fingerprint, Error |
| `Candidates (n) → final (m)` | Context (m of n candidates) |
| `← prev`, `next →` | Previous, Next |
| `x matching · showing y (offset z)` | Showing 1–50 of 312 |

Field names stay available where an operator needs them for logs: the correlation ID is shown and copyable, and `docs/ADMIN_UI.md` maps each label to its API field.

### D11. Accessibility exceptions

`ROUTE_EXCEPTIONS` is empty on the `redesign-admin-ui` branch, so there is nothing to remove today.

- This change removes `"redesign-admin-data-pages"` from the `RedesignItem` type in `e2e/a11y-exceptions.ts`, so no later entry can name it.
- `src/lib/a11y-exceptions.test.ts` gains a case: no entry for `/entities`, `/entities/[id]`, `/queries`, `/queries/[id]` or `/ingestion`, and no story entry for this change's components.
- The axe route list (`e2e/routes.ts`) gains a filtered `/entities?q=…`, a `/queries` second page, and `/ingestion` with the run-now dialog open, in both themes.

### D12. Storybook and tests

- **Stories** for every new component and state:
  - `DataTable`: default, empty, loading, error, narrow;
  - `FilterBar`: empty, with active filters, with a field error;
  - `Pagination`: offset and cursor, first, middle and last page;
  - `RunNowDialog`: default, error, denied;
  - `RunStatus`: each status;
  - `AuditContextList`: all available, some unavailable, tombstoned and changed, older record with no decisions;
  - `LiveRegion`;
  - `ErrorState`'s `section` variant;
  - `EntitySummary`: document, chunk with heading path, long description clamped, no description;
  - `DocumentDetails`: all fields, some fields, chunk with its parent's details;
  - `EntityConcepts`: some concepts, more than 50, none, could not load, a concept's panel open;
  - `ConceptPanel`, if this change lands first: the stories #35 specifies.

  Each renders in both themes and passes `make storybook-a11y`.
- **vitest:**
  - read-result mapping for each status and for a refused connection;
  - `DataTable` roving focus;
  - `FilterBar` dropping `offset` and `before` on submit;
  - `Pagination` disabled controls not being links;
  - the polling schedule (active, hidden tab, back-off, stop);
  - live-region messages once per run;
  - scoped commands shown only on their route with an enabled handler;
  - the label table.
- **Pipeline tests** on the fake `_Pool` / `_Conn` pattern:
  - the lookup's SQL, order and omission of hidden and missing IDs, with one OPA call;
  - 422 for more than 200 IDs;
  - the `ROUTE_ACTIONS` entry;
  - the cursor's SQL and round-trip, and a malformed cursor;
  - each filter's clause and escaping;
  - `q` length limits.
- **e2e:**
  - `entities.spec.ts`: title search; Previous and Next; the confirmation dialog instead of `page.once("dialog")`; "Tombstoned" instead of "RIP".
  - `queries.spec.ts`: context entities as links with titles instead of raw IDs; paging with "Older"; search by correlation ID.
  - `ingestion.spec.ts`: Run now through the dialog; the row reaches Succeeded with no `page.reload()`.
  - a new `data-states.spec.ts` that uses Playwright's request routing on the proxy route to make the live runs read fail, and checks the paused message and Retry. Server-side outages stay a manual check, because stopping a shared service is off limits.

### D13. Entities describe themselves: description, document details and chunk context

The owner asked for descriptions "so it's easier to see how they relate to each other" (2026-12-10). `add-entity-descriptions` produces the data deterministically: front matter `summary` or `description`, else the first prose paragraph (about 300 characters), and a docstring for code. Front matter is parsed into `metadata.front_matter` (`doc_type`, `owner`, `version`, `effective`, `review`, `related`, `refers_to`…). This change only renders it, through one shared `EntitySummary` component, so the list, the entity page and the audit record show an entity the same way.

- **Entity list rows:**
  - the title link, then the description as a second line, clamped to two lines with `line-clamp-2`, with the full text in the DOM;
  - `doc_type` as a badge beside the title;
  - for a chunk, a context line, "<parent title> › <heading path>", from the list's new `parent_title` and `heading_path`.

  On a phone the folded columns (D2) follow the description, so a row is at most five lines.

  `catalog.list_entities` gains `parent_entity_id`, `parent_title` (a `LEFT JOIN` on the parent's primary key within the tenant) and `heading_path` (`metadata->'heading_path'`, which the Markdown chunker already writes). No body is read, so "Direct query" holds. The parent's title is shown only when the caller may see the chunk, and a chunk shares its parent's classification, so the join reveals nothing new.
- **Entity page:**
  - **Description:** under the `h1`, as the header's description line, which `redesign-admin-ui` D7 already gives one line of space. The source and classification move to the first line of the body. Admins get Edit beside it, which opens `add-entity-descriptions`' `DescriptionEditor` in place (owner request 2026-12-11: descriptions "saved and editable in this view").
  - **Understanding:** for a document, `add-document-understanding`'s `UnderstandingCard` with its rating control sits under Document details, and the header shows the quality badge. Until that change lands, nothing is rendered.
  - **Document details:** a definition list of type, owner, version, effective date and review date, showing only the fields present. Dates are shown as written in the front matter, not reparsed, so there's no time-zone shift and no hydration risk. With no field present the block isn't rendered. A chunk shows its parent's details, under a "From <parent title>" link.
  - **Related documents:** the section is part of the page's layout but isn't rendered until the entity has declared links that `add-document-links` resolves. Until that change lands, no entity has them, so the section is never shown. There's no "coming soon" text and no empty heading. When it lands, it supplies the data and this section's list, under its own spec delta.
- **Query detail:** each available context entity shows its description line under its title (D4), from the lookup's new `description` field.
- **Null descriptions** (rows written before the backfill, or files with no prose): nothing is rendered, with no "No description" text and no empty line. The row is one line shorter, which the layout-shift gate allows because the server renders it.
- **Why these fields and not all front matter:** the five are the ones an operator scans for (is this current, who owns it). `related` and `refers_to` are links, owned by `add-document-links`, and anything else stays in the existing Metadata section.
- *Alternative:* generate descriptions with the chat model at display time. Rejected: it isn't deterministic and costs tokens per view. The model's reading of each document is instead generated once at ingest, as a separate rated field, by `add-document-understanding` (PR #48).
- **Entity list:** once `add-document-understanding` lands, a quality badge beside the document-type badge, and a Quality sort.

### D14. "Concepts in this document": a filter on the graph's concept list

`origin/add-graph-entitlement` has no read of concepts by source entity: `GET /graph/concepts` takes `state`, `search`, `include_tombstoned`, `limit` and `offset`. This change adds an optional `source_entity_id` to that route.

- **What it lists:** concepts with a current `concept_source` row (content hash and classification still match, per `add-graph-entitlement`) from that entity or one of its chunks (`parent_entity_id` equals it). A document's concepts come from its chunks, because extraction runs on chunks.
- **Entitlement:**
  - The entity itself goes through `_allowed_ids`. If the caller may not see it, or it doesn't exist, the answer is an empty page, the same as for an entity with no concepts.
  - The concepts then go through `entitle_graph`'s projection like any graph read, so a concept with no entitled current source is omitted. Names and descriptions come only from entitled sources.
  - A hidden concept looks exactly like an absent one.
- **Authorization:** the route is already mapped (`("GET", "/graph/concepts"): "graph.read"`), so `ROUTE_ACTIONS` needs no new entry and the route-coverage test is unchanged.
- **On the page:** up to 50 concepts, each a button that opens the shared concept panel (D15), with its state badge. When the entity has more, there's a "Show all in the graph" link. With none, the section shows "No concepts found in this document yet", because a missing graph is worth knowing about here. A failed read shows the section's could-not-load state (D3), not an empty list. A reader without `graph.read` sees no section, which is never the case under the default policy.
- *Alternative:* a new `GET /entities/{id}/concepts` mapped to `entity.read`. Rejected: graph data would then be authorized as an entity read, and the route would duplicate the projection that `GET /graph/concepts` already applies.

### D15. Concepts open in the shared concept panel

The owner asked (2026-12-10): "Clicking on any of the concepts should open a right panel (tailwind component) that shows a detailed view of the concept." `redesign-admin-graph-and-vectors` (PR #35) specifies `ConceptPanel`, a shared slide-over:

- the Tailwind Plus Drawers "File details example" layout, on #19's Radix `ui/sheet.tsx`, opening from the right;
- the open concept in a `concept=<id>` URL search parameter;
- `Esc` closes it, and focus returns to the control that opened it;
- a concept the viewer may not see shows "Concept not available";
- its actions go through the shared write helper;
- it keeps its own Back history when you move to a related concept.

**On the data pages, every concept name opens that panel instead of navigating away.** Today that means the entity page's "Concepts in this document". The query detail page lists catalogue entities, not concepts, so it has no concept names. Any concept name added to these pages later opens the panel too.

- **Each concept is a `<button>`, not a link to `/graph`.** Activating it adds `?concept=<id>` to the URL with `history.pushState`, as #35 specifies, and opens the panel. The entity page doesn't re-render its body or move its scroll position. The panel fetches the concept itself through the graph proxy.
- **Closing it** removes the parameter. Browser Back also closes an open panel, as on the graph pages, so the panel behaves the same everywhere. The panel's own Back covers moving between related concepts. Opening `/entities/<id>?concept=<cid>` directly opens the panel over the page.
- **One implementation.** Whichever of PR #35 and PR #36 lands first adds `src/components/ConceptPanel.tsx`, its stories and its unit tests to #35's specification. The other reuses it. If this change lands first, it builds the component to #35's spec, including the actions and the Back history this page doesn't strictly need, so #35 has nothing to change. Its requirement stays in #35's spec delta; this change's delta states only that the data pages open it.
- **Accessibility:** the panel is a dialog, so axe checks it open over the entity page in both themes, with no exception (D11).
- *Alternative:* link each concept to `/graph?tab=concepts&search=<name>`, as first proposed. Rejected by the owner's request: it leaves the document you were reading.

### How this change is measured

It isn't part of the benchmark programme and adds no benchmark rows. It's kept when:

- the `redesign-admin-ui` gates pass for these routes with no exceptions: axe in both themes, layout shift under the 0.1 fail line (target 0.01), and no sideways page or list scroll at 360 px;
- `make e2e`, `make smoke` and the full `make hydration-stress` are green, the last because the ingestion table becomes a client component with dates;
- a stopped pipeline, checked by hand on your own stack, shows "could not load" on all five pages, never an empty state or "not found";
- the owner accepts a walkthrough of the five pages in both themes and at phone width.

## Risks / Trade-offs

- **[A hidden entity is distinguishable from a missing one]** → The lookup omits both, the UI renders both identically, and the response carries no omitted count. The audit row's IDs were already visible to `audit.read` holders; Open Questions, 1 asks whether that should change.
- **[The trigram index slows audit inserts]** → One GIN index on a short text column; the audit insert is one row per retrieval. Check the insert time in `make smoke` and the benchmark harness's run; drop `q` to a prefix match on a btree if it shows.
- **[An existing volume lacks the new index]** → `q` still works, only slower; `docs/OPERATIONS.md` and the release notes name `make db-apply SQL=105_audit_query_search.sql`.
- **[Polling load]** → One read every 3 s, only while a run is active and the tab visible, with back-off. Ten open tabs during a run is about three reads a second on a cheap endpoint.
- **[The client runs table brings back a hydration error]** → Dates use `suppressHydrationWarning` (D9b), durations come from the two stored timestamps, and a running run shows its start time, not a ticking "for 2m". `make hydration-stress` runs after phase 4.
- **[Sibling changes slip]** → The phases that need them come last (D1). If one stalls, the rest of this change can ship without the tombstone palette command or title search, through an update to this proposal.
- **[Spec deltas collide at archive]** → D1: the second change to archive restates the shared requirements from the first one's text.
- **[Changing e2e selectors hides a regression]** → The changed assertions are listed in the tasks and limited to the labels and controls this change replaces; every existing scenario keeps a check.

## Migration Plan

- **API:** additive. `GET /audit/recent` and `GET /entities` gain optional parameters, and `next_cursor` is a new field. `POST /entities/lookup` is new. The only behaviour change is `limit` capped at 200 on `GET /audit/recent`.
- **Database:** one new, re-runnable index script. Fresh volumes get it automatically; existing ones apply it with `make db-apply SQL=105_audit_query_search.sql`.
- **UI:** bookmarked `/entities` URLs keep working, and `/queries` URLs gain optional parameters. `/ingestion#run-now` now opens the dialog.
- **Rollback:** revert the pull request. The index can stay, or be dropped with `DROP INDEX opencg.audit_log_query_trgm_ix`.

## Open Questions

1. **Should audit records themselves be filtered by entitlement?** Today `audit.read` returns every candidate and final ID and the query text, whoever made the request. This change shows titles only for entities the viewer may see, but doesn't hide the IDs or the query. Filtering the record is a policy decision for `entitlement-audit`, and a candidate roadmap item if the owner wants it.
2. **Should a reader see other users' queries?** The default policy grants `audit.read` to `reader`. The new user filter makes browsing others' questions easier. Restricting it is a policy change outside this item.
3. **The polling interval:** 3 s is proposed. Should it be configurable?
4. **Does the "Ask this again" link wait for `add-answer-sandbox` to ship,** as proposed, or should the audit page reserve the slot now?
