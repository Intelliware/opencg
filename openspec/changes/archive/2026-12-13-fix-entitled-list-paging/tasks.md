## 1. Roadmap

- [x] 1.1 Set the `fix-entitled-list-paging` roadmap item to `proposed` with Owner `emphilip`, and add `retrieval-pipeline` to its Capabilities (proposal, Capabilities); `make check-roadmap` passes.
- [x] 1.2 On owner approval, set the item to `in-progress`; `make check-roadmap` passes. Approved 2026-12-11 (owner: "approved on all"); each open question in design.md takes the default the design states.

## 2. Policy (`infra/opa/`)

- [x] 2.1 `entitlement.rego`: add `classification_filter` built from `known_classification` and `permitted`, sorted, empty with no known role, and a header comment stating the classification-only contract (design D1, D2).
- [x] 2.2 `entitlement_test.rego`: reader, reader plus `legal`, admin, no known role and demo-overlay domains; the two agreement checks over every known classification, one unknown one and the role sets in D2. `make opa-revision && make opa-test` pass.

## 3. Shared

- [x] 3.1 `opencg_shared/authz.py`: `OpaClient.entitled_classifications()` returning the set, package and revision; `PolicyUnavailable` on transport errors, non-2xx, a missing or non-list `classifications`, or a non-string entry. Unit tests for each case and for an empty list.
- [x] 3.2 Wire types `EntitySourceCount` and `EntitySourceCountsResponse` in `packages/shared` and `packages/shared-py`, with the existing parity tests. There are no TS/Python parity tests in the repo; the types are mirrored by hand like the others, and `make typecheck` plus the route tests cover them.

## 4. Pipeline

- [x] 4.1 `policy.py`: `entitled_classifications(request, tool=...)` with the generic `503` body and the error in the log and span (D6). If `add-graph-entitlement` hasn't merged, create `policy.py` and move `_allowed_ids` into it as `entitle_entities`. Tests: one OPA call, generic body, no entity ID in the body. `add-graph-entitlement` hadn't merged, so this change created `policy.py` with `entitle_entities` (copied from that branch's version so the rebase is mechanical) and `entitled_classifications`; the route tests cover both through the routes.
- [x] 4.2 `storage/catalog.py`: `list_entities` takes `classifications`, adds `classification = ANY($n)` to the list and count queries, and sorts by `updated_at DESC, entity_id`; new `count_entities_by_source`. Fake `_Pool`/`_Conn` tests assert the SQL and arguments (D3, D5).
- [x] 4.3 `GET /entities`: one classification-set call, no per-row call, empty set returns `{items: [], total: 0}` without a query. Route tests: an all-hidden first page is full, `total` ignores hidden rows on other pages, a hidden `classification` filter equals a non-existent one, exactly one OPA call, `503` on outage and on a malformed answer.
- [x] 4.4 `storage/vector.py`: `search_all` takes `classifications` as a `MatchAny` payload filter ANDed with caller filters; `ensure_collection` and pipeline startup create the `classification` keyword payload index when missing. Tests with a fake Qdrant client (D4).
- [x] 4.5 `POST /search/vector`: classification set before embedding, `keep_visible_live` catalogue check (tombstoned, missing, or catalogue classification outside the set), refill doubling up to 1,000 scanned points, span attributes `tombstoned_filtered`, `entitlement_filtered`, `policy_revision`, `entitled_classifications` and `scan_rounds`. Route tests: a short first batch is refilled to `top_k`, a stale payload is dropped, an empty set embeds nothing, exactly one OPA call, `503` on outage. `keep_visible_live` sits beside `drop_tombstoned` in `stages/hybrid_retrieval.py` rather than replacing it, because `/retrieve` still uses `drop_tombstoned` (D7); hits carry the catalogue classification. The startup index check is best-effort: a Qdrant error is logged and the pipeline still starts (ingest creates the index on its next upsert).
- [x] 4.6 `GET /entities/sources`: registered before `/entities/{entity_id}`, one OPA call, `ROUTE_ACTIONS` entry `entity.read`. Route tests: counts and sort order, `total` equals the list's `total`, `503` on outage; `test_every_route_has_an_action` passes.
- [x] 4.7 `make check-dashboards` passes (no new metric families).

## 5. Admin UI

- [x] 5.1 `lib/api.ts`: `listEntitySources()`; `src/app/page.tsx` feeds the top-sources `RankedList` from it, with the existing empty and error states. Vitest covers the mapping and a failed read; stories of changed shared components still build. No shared component changed; the page now asks `GET /entities?limit=1` for the "Entities" total and shows "Source counts unavailable" when the sources read fails.

## 6. Smoke and e2e

- [x] 6.1 `tests/smoke/run.sh` (oidc only, skipped with a reason in `none` mode): after the `confidential:legal` copy is ingested, `opencg-smoke` gets a full first page of `GET /entities` with no legal row, a `total` equal to its visible count in Postgres, and `total: 0` for `classification=confidential:legal`; `opencg-smoke-legal` gets the legal rows and a larger `total`; `GET /entities/sources` agrees with each caller's `total`. `make smoke` passes. Run 2026-12-11 on a fresh-volume stack, oidc mode: smoke passed (35 checks); `opencg-smoke` sees 25 rows, `opencg-smoke-legal` 35, full pages, sources agree.
- [x] 6.2 `services/admin-ui/e2e/`: the overview's top-sources count equals the "Entities" card, and the Entities page's "matching" count equals the rows it can page through on a small filter. `make e2e` passes. Written as `e2e/overview.spec.ts`. Run 2026-12-11 on a fresh-volume stack, oidc mode: 25 passed, 1 skipped (the none-mode banner test), both overview tests among the passes.

## 7. Verification on the demo stack (design D9)

- [x] 7.1 As the stub reader: `GET /entities?limit=50` returns 50 items and the visible `total` from Postgres; paging through every page returns each visible row once; `POST /search/vector` for "wire transfer limits" with `top_k: 20` returns 20 `public` or `internal` hits; the overview's top-sources card matches the "Entities" card. Record the numbers here. Measured 2026-12-11 on the local stack holding the Juniper Bay corpus, open mode: first page 50 items, `total` 5,610 = Postgres `public`/`internal` count (of 7,655 entities); paging 113 pages returned 5,610 rows, 5,610 unique, none hidden; vector search returned 20 hits, all `internal`; `GET /entities/sources` total 5,610 (`git` 5,610) and the overview shows Entities 5610 and `git 5,610`.
- [x] 7.2 p95 of `GET /entities?limit=50` and `POST /search/vector` (`top_k: 20`) over 100 requests after 10 warm-up, base branch versus this branch; each rises by at most 25 ms. Record the numbers here. Measured 2026-12-11, same stack, base (`main` at 9279f85) and branch pipeline images alternated over three rounds. `GET /entities`: p95 base 8.9–17.0 ms, branch 9.1–10.7 ms (p50 about 7 ms both). `POST /search/vector`: p50 base 35–55 ms, branch 36–68 ms; p95 was dominated by host noise (another workload shared the machine: base 103–686 ms, branch 74–446 ms), and in the quietest paired round base 134.5 ms versus branch 143.9 ms (+9 ms). Within budget for both routes.

## 8. Documentation

- [x] 8.1 `docs/API.md`: `GET /entities` pages and `total` count visible rows only; `GET /entities/sources`; `POST /search/vector` returns `top_k` visible hits; the generic `503`. `docs/OPERATIONS.md`: the `classification_filter` rule and the rule that entitlement depends only on classification and roles. `make check-docs` passes.
- [x] 8.2 `CHANGELOG.md` entry.

## 9. Ship

- [x] 9.1 `make ci-static`, the pipeline, shared and admin UI test suites, `make smoke` and `make e2e` pass on the branch; open the pull request. Rerun 2026-12-11: `make ci-static` passed (it runs the unit suites), and smoke and e2e passed (6.1, 6.2); the pull request is #33.
- [x] 9.2 In the archive pull request, run `openspec archive fix-entitled-list-paging` and delete the roadmap item. (Done: archived on 2026-12-13.)

## Disposition at archive (2026-12-13)

| Task | Disposition |
|---|---|
| 9.2 Archive | Done |
