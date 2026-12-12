## Context

See proposal.md for why. The current state that shapes the approach:

- **Entity list.** `admin_routes.list_entities` calls `CatalogStore.list_entities` (`ORDER BY updated_at DESC LIMIT/OFFSET`, plus a `count(*)` with the same filters), then `_allowed_ids` sends the page's rows to `opencg.entitlement` in one OPA call and drops denied rows. `total -= len(rows) - len(items)` corrects for this page only. The sort has no tie-breaker, so rows with equal `updated_at` (common after a bulk ingest) can move between pages.
- **Vector search.** `POST /search/vector` asks `VectorIndex.search_all` for `overfetch_limit(top_k)` points (`min(2 × top_k, max(top_k, 200))`), `drop_tombstoned` keeps the first `top_k` live ones, and `_entitled_hits` then drops denied hits. Entitlement runs after the cut, so a reader's 20 becomes 7 on the demo stack. Qdrant points carry `classification` in their payload (written at ingest; an upsert on re-ingest overwrites it), but the collection has no payload index. The local stack has one collection, `default__git`, with 4,498 points.
- **Overview.** `src/app/page.tsx` reads `GET /entities?limit=200` and counts sources in those rows.
- **Policy.** `opencg.entitlement` decides each candidate from its `classification` and the principal's roles. The candidate also carries `source` and `source_uri`, but no rule reads them. Known classifications are the keys of `data.classifications` plus `confidential:<domain>` for each domain in `confidential_domains` (and the demo overlay's). An unknown classification is denied to everyone; a principal with no known role is denied everything.
- **Catalogue indexes.** `entity_classification_ix (tenant, classification)` exists. On the demo stack (7,640 entities), the list query with `classification = ANY('{public,internal}')` runs in 11 ms, the count in 1 ms, and a per-source count in 2 ms (`EXPLAIN ANALYZE`, read-only).
- **Precedent.** `add-graph-entitlement` (#25, approved, not yet merged) moves `_allowed_ids` into `opencg_pipeline/policy.py` (`entitle_entities`) and makes every `503 policy_unavailable` body generic, because the client's message can name an entity. Its graph lists use a bounded scan window with visible-only `total` and `has_more`, because graph visibility is a projection over several source entities and can't be pushed into SQL.
- **Callers.** The admin UI's Entities, Vectors and overview pages. The MCP server calls only `/retrieve` and `/graph/traverse`, so it is unaffected.

## Goals / Non-Goals

**Goals:**

- A caller's `GET /entities` page holds `limit` visible rows whenever that many remain after `offset`, and `total` is the exact number of visible rows matching the filters.
- `POST /search/vector` returns `top_k` hits whenever that many visible, live points exist within the scan limit.
- The overview's source counts are exact visible counts.
- One OPA call per request, fail closed, and no response that reveals hidden rows.

**Non-Goals:**

- `/retrieve`. It already over-fetches candidates, records a decision per candidate in its audit row, and is the path the benchmark measures (D7).
- `GET /entities/{id}`: it already checks one row and returns `404` for a hidden one.
- The graph routes (`add-graph-entitlement`).
- Grouping several chunks of one document into one vector hit. Chunks are separate entities with their own scores; how the Vectors page presents them belongs to `redesign-admin-graph-and-vectors`.
- Removing tombstoned points from Qdrant, or hiding tombstoned rows from the entity list (the list shows them today, with a badge).
- Any redesign of the Entities, Vectors or overview pages (`redesign-admin-data-pages`, `redesign-admin-overview`).
- Policies that decide on `source`, `source_uri` or other row attributes (D2 says what such a policy would need).

## Decisions

### D1. OPA returns the caller's entitled classifications

A new rule in `infra/opa/policies/entitlement.rego`, queried at `POST /v1/data/opencg/entitlement/classification_filter` with `{principal, request}` and no candidates:

```json
{"classifications": ["internal", "public"],
 "package": "opencg.entitlement", "revision": "<meta.revision>"}
```

The set holds every known classification the principal is permitted, computed by the same `known_classification` and `permitted` helpers `decide` uses: each key of `data.classifications` whose roles include one of the principal's, and `confidential:<domain>` for each confidential domain the principal holds as a role. It is empty for a principal with no known role. The list is sorted so responses are deterministic.

`OpaClient.entitled_classifications()` in `opencg_shared/authz.py` posts the query and returns a frozen set plus package and revision. It raises `PolicyUnavailable` on the same failures as `entitle()`, and also when `classifications` is missing, isn't a list, or holds a non-string. An empty list is a valid answer.

The pipeline's shared helper (`policy.py`, D6) wraps it as `entitled_classifications(request, tool=...)` with the generic `503` body.

*Alternatives:*

- **Send each distinct classification as a synthetic candidate to the existing `decisions` rule.** No Rego change, but the pipeline would invent candidates with empty `source` and `source_uri`, and the policy's author would have no sign that a caller relies on that. A named rule makes the contract visible in the policy and testable there.
- **OPA partial evaluation (the Compile API) turned into SQL and Qdrant filters.** General, but it needs a Rego-to-SQL and Rego-to-Qdrant translator for a policy that today reduces to a set of strings.
- **Over-fetch until the page fills**, the roadmap's fallback. Deep pages need every earlier page decided, so `offset=5000` means deciding thousands of rows; an exact `total` means deciding every match. Graph lists accept a bounded window for this reason (`add-graph-entitlement` D7), but the Entities page pages through thousands of rows and shows a count, so a window would cap both.
- **Mirror the role-to-classification mapping in Python.** Two places to change the rules, which is what OPA is there to avoid.

### D2. Entitlement depends only on classification and roles

D1 is exact only while every `opencg.entitlement` decision depends on the candidate's `classification` and the principal, never on `source`, `source_uri` or `entity_id`. Today's rules meet this. The change makes it an explicit contract:

- `entitlement_test.rego` gains two checks over every known classification, one unknown classification, and the principal role sets `[]`, `["reader"]`, `["admin"]`, `["legal"]`, `["reader","legal"]` and `["nobody"]`. First, a classification is in `classification_filter` exactly when `decide` allows it. Second, `decide` gives the same answer for two candidates that differ only in `entity_id`, `source` and `source_uri`.
- A comment at the top of `entitlement.rego` and the policy section of `docs/OPERATIONS.md` state the contract. A policy that needs other attributes would make both tests fail, and would need its own change to bring back per-row decisions for these routes.

*Alternative:* also re-check each returned row with the per-candidate `decisions` rule, as a second line of defence. That doubles the OPA calls on every list request to guard against a policy change the tests already catch.

### D3. `GET /entities` filters and counts in Postgres

The route calls `entitled_classifications(tool="entity.list")` once, then `CatalogStore.list_entities(..., classifications=<set>)`. The catalogue adds `classification = ANY($n)` to both the list and the count query, alongside the existing filters, so `entity_classification_ix` serves it. With an empty set the route returns `{items: [], total: 0}` without querying.

- **Exact `total`.** It counts visible rows matching the filters. A `classification` filter outside the caller's set therefore gives `total: 0`, exactly like a classification no entity has.
- **Stable order.** `ORDER BY updated_at DESC, entity_id` so that pages never overlap or skip rows that share a timestamp.
- **No per-row decision.** The route no longer calls `entitle_entities` for the list. `GET /entities/{id}` keeps its single-row decision.
- The request and response shapes are unchanged.

*Alternative:* keep the per-row call and over-fetch (rejected in D1).

### D4. `POST /search/vector` filters in Qdrant and refills after tombstones

The route calls `entitled_classifications(tool="search.vector")` once, before embedding, so an empty set or a policy outage costs no embedding call. With an empty set it returns no hits and embeds nothing.

1. **Payload filter.** `search_all` gains a `classifications` argument, added to the Qdrant filter as `FieldCondition(key="classification", match=MatchAny(...))`. The caller's own `filters` stay as they are; a caller filter on `classification` is ANDed with it, so asking for a hidden classification returns nothing.
2. **Payload index.** `ensure_collection` creates a keyword payload index on `classification` when it is missing, so filtered search stays fast as collections grow. Creating it is idempotent, and the pipeline also ensures it at startup for existing collections.
3. **Catalogue check.** `drop_tombstoned` becomes `keep_visible_live`: one catalogue query returns the live rows' classifications, and hits that are tombstoned, missing, or whose catalogue classification isn't in the set are dropped. The last case covers a Qdrant payload that is stale after a failed re-ingest, so the catalogue stays the source of truth.
4. **Refill.** If fewer than `top_k` hits remain and Qdrant returned a full batch, the route asks again for twice as many points, up to a scan limit of 1,000 points. It returns the first `top_k` in fused-score order. In the common case, with few tombstones, one round is enough.

The span keeps `tombstoned_filtered`, redefines `entitlement_filtered` as hits dropped by the catalogue check (normally 0), and adds `policy_revision`, `entitled_classifications` (the set's size) and `scan_rounds`.

*Alternatives:*

- **Keep the per-hit OPA call after the cut**, only with a larger over-fetch. The reader's share of the corpus varies by persona and query; no fixed multiplier guarantees `top_k`.
- **Write tombstones into the Qdrant payload** so one filter covers both. It touches the tombstone route and re-ingest, and a missed update would show a tombstoned hit; the refill loop is local to this route.

### D5. `GET /entities/sources` for the overview

A new route returns visible entity counts per source:

```json
{"items": [{"source": "git", "count": 5600}], "total": 5600}
```

`items` is sorted by `count` descending, then `source`. `total` is the sum. It counts the same rows as an unfiltered `GET /entities` for the same caller, tombstoned rows included, so the overview's "Entities" card and its sources agree. It takes no parameters; sources are one per connector, so the list is short.

- One OPA call (`tool="entity.sources"`) and one `GROUP BY source` query using `classification = ANY($1)`.
- `ROUTE_ACTIONS` maps `("GET", "/entities/sources")` to `entity.read`. The route is registered before `/entities/{entity_id}` so the path isn't read as an ID.
- New wire types `EntitySourceCount` and `EntitySourceCountsResponse` in `packages/shared` and `packages/shared-py`.
- The overview's `RankedList` reads it through a new `listEntitySources()` in `lib/api.ts`. The page is a server component, so it calls the pipeline directly as its other reads do, and needs no proxy route. A failed read shows the card's empty or error state, as today.

*Alternatives:*

- **A `group_by=source` parameter on `GET /entities`.** One route returning two shapes complicates the wire type and the admin UI's client.
- **Page through every entity in the admin UI.** Thousands of rows per overview load.
- **A general `GET /entities/summary`** with counts by source, classification and freshness. Nothing needs the other breakdowns yet; `redesign-admin-overview` can propose them.

### D6. One shared OPA helper and a generic `503`

`add-graph-entitlement` moves the per-candidate call into `opencg_pipeline/policy.py` (`entitle_entities`) with the body `{"code": "policy_unavailable", "message": "access policy unavailable"}`, and the exception text in the log and span only. This change adds `entitled_classifications` beside it, with the same body and logging. If #25 hasn't merged when this is implemented, this change creates `policy.py` with both functions and moves `_allowed_ids` into it; whichever lands second rebases onto the other's file.

The new call is made once per request and never cached across requests, as for every other decision. It writes no audit row: list and search reads write none today, and the access audit log records action decisions, which the guard already makes.

### D7. `/retrieve` stays as it is

`/retrieve` over-fetches candidates (`OPENCG__RETRIEVAL__ENTITLE_OVERFETCH`, with backfill), asks for a decision per candidate, and records each decision with the policy package and revision in its `audit_log` row ("Policy decisions in the retrieval audit record"). Pushing the classification set into its retrieval would remove denied candidates before they can be audited and would change the benchmark's measured path. It would need its own proposal and benchmark row. The MCP tools are built on `/retrieve` and `/graph/traverse`, so they are unaffected too.

### D8. Performance

Each request trades a per-page OPA call over up to 200 candidates for a call with no candidates, and adds an `= ANY` clause on an indexed column. The demo stack's measurements in Context suggest the list stays near today's 12 ms. Vector search adds a filtered Qdrant query and, rarely, a second round. `opencg_stage_latency_seconds{stage="vector_search"}` already measures the search; the new span attributes show how often refill runs.

### D9. How this change is judged

It isn't a benchmark row; `/retrieve` is unchanged. It is kept when all of these hold:

1. **Unit tests:** an all-hidden first page is full of visible rows; `total` equals the visible count and ignores hidden rows on other pages; a hidden `classification` filter gives an empty page with `total: 0`; vector search returns `top_k` when the first batch is short; exactly one OPA call per request; malformed or failed OPA answers give the generic `503`.
2. **Policy tests:** the two D2 agreement checks pass with `make opa-test`.
3. **Demo stack, open mode (stub reader):** `GET /entities?limit=50` returns 50 items and a `total` equal to `SELECT count(*) ... WHERE classification IN ('public','internal')`. Paging through every page returns each visible row exactly once. `POST /search/vector` for "wire transfer limits" with `top_k: 20` returns 20 hits, all `public` or `internal` (7 today). The overview's top-sources card shows `git` with the same count as the "Entities" card.
4. **Smoke, oidc mode:** after the `confidential:legal` fixture copy is ingested (the newest rows), `opencg-smoke` gets a full first page with no legal row, a `total` equal to its visible count in Postgres, and `total: 0` for `classification=confidential:legal`; `opencg-smoke-legal` gets the legal rows and a `total` that includes them. `GET /entities/sources` agrees with each caller's `total`.
5. **Latency:** p95 of `GET /entities?limit=50` and of `POST /search/vector` (`top_k: 20`) over 100 requests after 10 warm-up, as the stub reader on the demo stack, rises by no more than 25 ms over the base branch.
6. `make smoke` and `make e2e` pass.

## Risks / Trade-offs

- **[A future policy decides on more than classification]** → D1 would show rows the per-row rule denies, or hide rows it allows. D2's tests fail first, and the contract is documented beside the rule. Such a policy needs its own change.
- **[Stale Qdrant payload classification]** → a point reclassified in the catalogue but not in Qdrant could be filtered out wrongly (hidden from someone entitled to it) or let through by Qdrant; the catalogue check drops the second case. The first case only loses a hit until the next re-ingest, which rewrites the payload.
- **[Refill cost when many top hits are tombstoned]** → bounded at 1,000 scanned points; the result may then hold fewer than `top_k` hits, which is still correct. The `scan_rounds` attribute shows when it happens.
- **[Exact `total` reveals the size of the caller's own view]** → it counts only rows the caller may already list, so it says nothing about hidden rows.
- **[Overlap with #25 in `policy.py`]** → a mechanical rebase; D6 names the file and functions so both changes agree.
- **[Overlap with `redesign-admin-overview` on "Overview dashboard at /"]** → whichever lands second restates the requirement with both changes; the proposal names the conflict.

## Migration Plan

1. Merge. `make opa-revision` has updated `meta.revision`; the OPA container loads the new rule on restart.
2. The pipeline creates the Qdrant `classification` payload index for existing collections at startup; no data is re-ingested. The database schema doesn't change.
3. Rollback: revert the pipeline, admin UI and policy. The payload index is unused by the old code and can stay.

## Open Questions

- Should `GET /entities` gain a `has_more` field like the graph lists? Proposed answer: no, because `total` is exact here; `redesign-admin-data-pages` can add it if its table needs it.
- Is 1,000 points the right scan limit for vector search (D4)? It is ten times the largest `top_k`; the latency check in D9 confirms it or the implementation record changes it.
- Should the Vectors page group chunks of one document? Out of scope (Non-Goals); noted for `redesign-admin-graph-and-vectors`.
