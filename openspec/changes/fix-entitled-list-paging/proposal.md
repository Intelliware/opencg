## Why

Roadmap item `fix-entitled-list-paging` (Now band). `GET /entities` and `POST /search/vector` fetch a page first and then drop the rows the caller may not see, so a caller with less access gets short or empty pages and counts that include hidden rows.

The usability audit of 2026-12-10 measured it on the local demo stack, as the open-mode stub principal (a reader: `public` and `internal`, 5,600 of 7,640 entities):

- The 50 newest entities are all `confidential:compliance`, so the Entities page said "7585 matching · showing 0" and "No entities match". `GET /entities?limit=2` returned no items and `total: 7633`.
- `total` subtracts only the current page's hidden rows, so it still counts every hidden row on other pages, and paging by `total` walks into empty pages.
- `POST /search/vector` with `top_k: 20` for "wire transfer limits" returned 7 hits: the route over-fetches 40 points, keeps the first 20 live ones, and only then drops the 13 confidential ones.
- The overview's "Top sources by entities" counts the first 200 rows of the same list. It showed "git 138" for a catalogue of over 7,500 entities.

This change is not a benchmark row: it doesn't touch `/retrieve`, the path the programme measures. It fixes the admin read paths that operators and demo audiences use to see what openCG holds, and it is judged by full pages, exact visible counts and a latency budget (design D9).

## What Changes

- **OPA states what a caller may see.** A new rule in the existing `opencg.entitlement` package returns the caller's entitled classifications (for the default data, `public` and `internal` for a reader, plus `confidential:<domain>` for each domain role held). It is built from the same rules as the per-candidate decision, and policy tests check that the two always agree. No change to `infra/opa/data/`.
- **The entity list filters in Postgres.** `GET /entities` asks OPA once for the caller's classifications and passes them to the catalogue query as `classification = ANY(...)`. Every page is full while visible rows remain, `total` is the exact count of visible rows, and the sort gains a tie-breaker so pages never overlap or skip.
- **Vector search filters in Qdrant.** `POST /search/vector` adds the caller's classifications to the Qdrant filter, so hidden points never compete for the `top_k` slots. Tombstoned hits, which Qdrant can't see, are still dropped afterwards; the route asks for more points until it has `top_k` or has scanned 1,000. A hit whose catalogue classification no longer matches its Qdrant payload is dropped too.
- **Source counts come from the server.** A new `GET /entities/sources` returns visible entity counts per source in one query. The overview's "Top sources by entities" card reads it instead of counting a 200-row page.
- **Nothing says what was withheld.** Counts, pages and errors are the same whether hidden rows exist or not. A `classification` filter the caller isn't entitled to returns an empty page with `total: 0`, like a classification no entity has.
- **Fail closed.** If OPA is unavailable or returns a malformed set, these routes respond `503` with `code = "policy_unavailable"` and a generic message, as the other entity routes do.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `entitlement-audit`: the entitled-classification rule, its agreement with per-candidate decisions, and the rule that entitlement depends only on classification and roles.
- `catalog-store`: the admin list query takes the entitled classifications, counts only those rows and sorts stably; a per-source count query.
- `vector-index`: the search wrapper accepts the entitled classifications as a payload filter and the collection indexes `classification`.
- `retrieval-pipeline`: `GET /entities` pages and counts visible rows only; `POST /search/vector` fills `top_k` with visible live hits; the new `GET /entities/sources` route.
- `admin-ui`: the overview's top-sources card uses server-side counts.

`retrieval-pipeline` isn't in the roadmap item's Capabilities list, but the requirements for both routes live there. This pull request adds it to the item; the Scope is unchanged.

## Impact

- **OPA:** a new rule and tests in `infra/opa/policies/entitlement.rego` and `entitlement_test.rego`; `make opa-revision` updates `meta.revision`. Data files are unchanged.
- **Shared:** `OpaClient.entitled_classifications()` in `packages/shared-py/src/opencg_shared/authz.py`; new wire types for source counts in `packages/shared` and `packages/shared-py`.
- **Pipeline:** `admin_routes.py` (list, vector search and the new route), the shared OPA helper (`policy.py`, which `add-graph-entitlement` adds; created here if that hasn't merged), `storage/catalog.py`, `storage/vector.py` (payload filter and a `classification` payload index), and `security.py` `ROUTE_ACTIONS` (`GET /entities/sources` maps to `entity.read`).
- **Admin UI:** `lib/api.ts` gains `listEntitySources()`; `src/app/page.tsx` uses it. The page is a server component, so no proxy route is needed. The Entities page needs no change: it already shows `total` and the page's rows, which are now right.
- **Tests:** OPA policy tests, pipeline unit tests with the fake `_Pool`/`_Conn` pattern, a vector-index test, admin UI vitest, smoke assertions with the existing `confidential:legal` fixture copy, and an e2e check of the overview card.
- **Docs:** `docs/API.md`, `docs/OPERATIONS.md` (the new rule and the classification-only contract), `CHANGELOG.md`.
- **No change** to `/retrieve`, `GET /entities/{id}`, the graph routes, the MCP server, the database schema or the audit logs. `/retrieve` already over-fetches candidates and must record a decision per candidate in its audit row, so it keeps the per-candidate call (design D7).
- **Neighbouring items:** `add-graph-entitlement` (#25) moves the OPA call into `policy.py` with a generic `503` body; this change adds the classification-set call beside it, and whichever lands second rebases. That change's design D7 noted that `GET /entities` overcounts and left it to a follow-up; this is that follow-up. `redesign-admin-data-pages` and `redesign-admin-overview` (added by #19) rebuild those pages' UI on top of the corrected API. `redesign-admin-overview` builds `/` "from existing pipeline read endpoints only" and modifies the same "Overview dashboard at /" requirement; once this change lands, `GET /entities/sources` is one of those endpoints, and whichever lands second restates the requirement with both changes.
