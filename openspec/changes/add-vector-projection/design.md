## Context

See `proposal.md` for the why. What the code shows today:

- **`POST /search/vector`** (`services/pipeline/src/opencg_pipeline/admin_routes.py`) embeds the query, calls `VectorIndex.search_all` with `overfetch_limit(top_k)`, drops tombstoned hits (`drop_tombstoned`), then drops hits the caller may not read (`_entitled_hits`, one OPA call). `top_k` is at most 100. It writes no audit row.
- **`VectorIndex.search_all`** (`storage/vector.py`) is shared with retrieval's stage 3. It calls Qdrant `query_points` without vectors, so hits carry payload only. Points are stored one per entity ID in a collection per source.
- **Qdrant payloads** already hold `parent_entity_id` and `chunk_index`. `redesign-admin-graph-and-vectors` (PR #35, approved) adds them to `VectorSearchHit`.
- **PR #35** moves every `/vectors` search into the URL (`?q=&k=`), runs it on the server page, groups hits by document in `VectorResultGroup`, and renames "show neighbours" to "More like this". It adds no projection.
- **`fix-entitled-list-paging`** (PR #33, proposed) pushes the caller's classifications into the Qdrant filter so `top_k` visible hits come back. It changes how hits are filtered, not their shape.
- The pipeline image has no numerical stack beyond what `qdrant-client` pulls. `umap-learn` needs `numba`, `llvmlite`, `scikit-learn` and `scipy`.

## Goals / Non-Goals

**Goals:**

- An operator can see the hits of a vector search as a 2D map around the query on `/vectors`.
- The map shows exactly the hits the list shows, and nothing the caller can't read.
- The same search gives the same map.
- A plain search costs nothing extra; the map is computed only when asked for.

**Non-Goals:**

- A projection of the whole catalogue or a collection. That needs a stored, scheduled projection and has a different entitlement story (every point's label must be filtered per caller).
- A neighbourhood anchored on an entity rather than a query (Open Question 1).
- Clustering, cluster labels or community colours. `add-graph-communities` is the graph-side equivalent.
- Changing `/retrieve`, `search_all`'s ranking, OPA policies or Qdrant collections.
- Any part of #35's page redesign.

## Decisions

### D1. A separate route, loaded on demand

`POST /search/vector/projection` takes `{query, top_k, filters?}` with the same validation as `POST /search/vector` (`top_k` 1–100), defaulting `top_k` to 50. It returns:

```json
{
  "method": "umap",
  "query_point": {"x": 0.02, "y": -0.11},
  "points": [
    {"entity_id": "…", "x": 0.4, "y": 0.1, "score": 0.8123, "title": "…",
     "source": "git", "source_uri": "…", "classification": "internal",
     "parent_entity_id": "…", "chunk_index": 3, "rank": 1}
  ],
  "model": "nomic-embed-text", "provider": "ollama", "usage": { "…": "UsageEnvelope" }
}
```

Coordinates are scaled to [-1, 1] on both axes, so the client needs no knowledge of the method.

*Alternatives:* **a `projection: true` flag on `POST /search/vector`.** It saves one embedding call when the map is open, but it changes a route that #33 and #35 both modify, and puts a sidecar call (and its failure mode) on the path of every search. Rejected. **Projection in the browser** (for example `umap-js` over vectors sent to the client). Rejected: it ships raw embedding vectors to the browser, which is a new data exposure, and adds a large client dependency.

### D2. One helper produces the entitled hits for both routes

The embed, search, tombstone filter and entitlement filter move into `_entitled_vector_hits(request, query, top_k, filters)` in `admin_routes.py`, which returns the kept hits, the embedding result and the filter counts. Both routes call it. If #33 lands first, its filtered search is that helper; if this change lands first, #33 edits the one helper. Either way the map and the list are filtered by the same code, and a pipeline test asserts both routes return the same entity IDs in the same order for the same fake index and policy.

### D3. Vectors are fetched only for entitled hits

`search_all` stays unchanged, so stage 3 is untouched. After the helper returns, the route calls a new `VectorIndex.vectors_for(hits)`, which groups the kept hits by `collection` and calls Qdrant `retrieve(ids, with_vectors=True, with_payload=False)` once per collection. A vector for a hidden or tombstoned point is never read into the pipeline, so no later bug can leak it into the response. A hit whose vector is missing (deleted between the two calls) is dropped from the map and counted in the span attribute `projection_missing`.

*Alternative:* an optional `with_vectors` on `search_all`. Rejected: it would pull up to 200 hidden vectors per collection into memory to throw most of them away, and widen a function stage 3 relies on.

### D4. The sidecar sees only numbers

`projector` exposes `POST /project` with `{vectors: number[][], seed?: int}` and returns `{method, coords: [[x, y], …]}` in input order. It receives no entity IDs, titles, payload or identity, so it holds nothing an entitlement decision protects and needs no auth of its own. It refuses more than 201 vectors, mixed dimensions, a dimension above 4,096, or non-finite values with `422`.

- **Method:** UMAP with `metric="cosine"`, `n_neighbors = min(15, n - 1)`, `min_dist = 0.1`, `random_state = seed` (default 42) and `n_jobs = 1`, so the same input gives the same coordinates. Below 10 vectors it uses PCA (two components) and reports `method: "pca"`; with one or two vectors it returns fixed positions. Output is centred and scaled to [-1, 1].
- **Isolation:** compose-internal on the default network, no host port, `profiles: [dev]`. The pipeline reaches it at `OPENCG__PROJECTOR__URL` (default `http://projector:8000`).
- **Work off the event loop:** the projection runs in a thread pool with a single worker, so `/healthz` stays responsive. Numba's first-call compile is paid at startup by projecting a fixed 20-point input before the health check passes.
- **Observability:** OTel spans like the other services, `/metrics` with `opencg_projection_requests_total{method,outcome}` and `opencg_projection_seconds{method}` (a counter and a histogram, defined in `opencg_shared/metrics.py`; the sidecar is single-process).

*Alternatives:* **in the pipeline process.** Rejected: `numba` and `llvmlite` would roughly double the pipeline image, and CPU-bound UMAP would block the async event loop or need a process pool there. **PCA only, in the pipeline with `numpy`.** Cheap and dependency-light, but PCA of a tight neighbourhood often collapses it into a line and shows no clusters; the roadmap asks for UMAP-like structure. Kept as the sidecar's small-input fallback and as Open Question 2. **t-SNE.** Slower, less stable across seeds, and no better at 50–100 points.

### D5. Failure behaviour

| Condition | Response |
|---|---|
| OPA unavailable | `503`, `code = "policy_unavailable"` (as every catalogue route) |
| Sidecar down, timeout (default 10 s) or 5xx | `503`, `code = "projection_unavailable"`, generic message; counter outcome `unavailable` |
| No entitled hits | `200` with `points: []` and the query at the origin; no sidecar call |
| Embedding provider error | as `POST /search/vector` today |

The `503` body says nothing about how many hits there were. The admin UI keeps the result list and shows "The map isn't available right now" with Retry.

### D6. Accounting and authorisation

- The route embeds the query once and records it with `record_stage_tokens(stage="vector_projection", …)` and an OTel span `pipeline.vector_projection` carrying `model`, `provider`, `tokens_in`, `hits`, `entitlement_filtered`, `tombstoned_filtered`, `projection_method` and `projection_ms`. The sidecar makes no model call.
- `ROUTE_ACTIONS` gains `("POST", "/search/vector/projection"): "search.vector"`. Using the existing action means the same roles may call it and OPA needs no change; the entitlement call per hit uses `tool = "search.vector"` as the list does.
- Like the list, it writes no audit row.

### D7. The UI: a map view on #35's page

This part is built on #35's branch after it merges (task 5.1 checks).

- **Switch:** a two-option segmented control, "List" and "Map", sets `view=map` in the URL beside #35's `q` and `k`. Default is the list. The palette gains no command (a view of an existing page).
- **Loading:** with `view=map`, the client component `VectorProjection` posts `{query: q, top_k: k}` to `/api/proxy/search/vector/projection`, a Next route handler that calls the pipeline through `lib/api` with the user's identity, as `/api/proxy/search/vector` does. The list still renders from #35's server search. A skeleton holds the map's box so nothing shifts.
- **Drawing:** SVG in a square viewBox, no chart library. The query is a ring labelled "Your query". Each point is a dot whose colour comes from its document (`parent_entity_id`, else its own ID), cycling through #19's categorical chart tokens, so a document's passages share a colour. The legend lists the documents in the order of #35's groups.
- **Keyboard and screen readers:** the SVG has `role="img"` and a summary label ("Map of 24 passages from 9 documents around your query"). #35's grouped list stays beside or below it as the text alternative. Hovering or focusing a list row highlights its dot, and hovering a dot shows a tooltip with title and score; clicking a dot opens `/entities/<id>`. Dots are not individually tabbable; the list is the keyboard path, which keeps the tab order to one row per document.
- **Phone width:** the map is full width and square below 640 px, with the list below.
- **Honesty:** one line under the map: "Closer dots are more similar. Distances are approximate: a map squeezes many dimensions into two." When `method` is `pca`, it says the result set was too small for UMAP.

*Alternative:* a canvas renderer (as the graph map). Rejected for at most 101 points: SVG is simpler, themes with CSS tokens, and tests with Testing Library.

## Risks / Trade-offs

- **[The map leaks hidden content]** → Points come only from the shared entitled helper (D2), vectors are read only for kept hits (D3), and the sidecar receives no labels (D4). A pipeline test on a `confidential:legal` fixture checks that a reader's response holds no confidential entity ID, title or point, and that its point count equals the list's.
- **[The map and the list disagree]** → One helper for both (D2), and the UI builds the legend from the projection's own points. A catalogue change between the two calls can still differ by a hit; the map is labelled as a view of the search.
- **[A second embedding call per map]** → Only when the map is open, and accounted under its own stage. A query embedding is a few tokens on the local model.
- **[UMAP is slow or memory-hungry]** → At most 101 points and one worker; a fixed input warms numba at start. The 10 s timeout and `projection_unavailable` cap the damage. The smoke records the latency.
- **[Image size and supply chain]** → `umap-learn`, `numba`, `llvmlite`, `scikit-learn`, `scipy` and `numpy` are pinned with upper bounds and covered by `dependency-review`. The sidecar is optional at runtime: without it, only the map fails.
- **[Non-deterministic maps]** → Fixed seed and `n_jobs = 1`; a sidecar test projects the same input twice and compares.
- **[Stacking on #35 delays the UI]** → Phases 1–4 land without it; Open Question 3 covers a long slip.

## Migration Plan

Additive. A new service, a new route, new types and a new view; nothing existing changes shape. `make up-d` builds the sidecar. Rollback is reverting the pull request; with the sidecar stopped, the route returns `503 projection_unavailable` and the rest of the stack is unaffected.

## Open Questions

1. **Entity-anchored neighbourhoods.** Should the map also accept an entity ID as the anchor, using its stored vector instead of a query? It would make #35's "More like this" a map without re-embedding. Default: no, query only; it needs its own entitlement check on the anchor.
2. **UMAP or PCA.** Is UMAP worth a sidecar with `numba`, or would PCA in the pipeline be enough for a demo? Default: UMAP in the sidecar, as the roadmap item says.
3. **If #35 slips.** May the UI part land on today's `/vectors` page, with the client search, and be rebased onto #35? Default: no, wait for #35, which is approved and the owner's own work.
4. **Default `top_k` for the map.** The list defaults to 10, which makes a sparse map. Default: the map uses the page's `k`, and the switch suggests 50 when `k` is below 20 ("Show 50 for a fuller map"), rather than changing `k` silently.
