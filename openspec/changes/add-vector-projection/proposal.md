Roadmap item: [`add-vector-projection`](../../../ROADMAP.md#add-vector-projection)

## Why

Roadmap item `add-vector-projection` (Next band, Size M, from `add-foundation` 14.4). Its Problem: vector neighbourhoods are shown only as ranked lists. An operator looking at `/vectors` sees scores to four decimal places but can't see the shape of a neighbourhood: whether the hits form one tight cluster around the query, two topics that both match a word, or a few outliers that only just made the cut. A 2D map of the same hits answers that at a glance, and it is a useful demo of what "semantic search" means.

The item's Scope is "a 2D projection (for example UMAP) of a neighbourhood in `/vectors`, computed by a small sidecar". This change stays inside it. It is outside the benchmark programme in Now: it doesn't touch `/retrieve` and is not a benchmark row. It is taken now, from Next, because the owner asked for the whole roadmap to be executed; it touches no file the benchmark items change.

Two constraints shape it:

- **Entitlement.** A map is a new way to leak. Every point and label MUST come from hits the caller is entitled to, filtered by the same code as `POST /search/vector`, and the sidecar never sees an entity ID, title or payload.
- **The admin UI redesign.** `/vectors` is being rebuilt by `redesign-admin-graph-and-vectors` (PR #35, approved): searches move into the URL and run on the server, and results group by document. The map belongs on top of that page, so this change's UI part is small and stacks on #35.

## What Changes

- **A `projector` sidecar.** A new compose-internal Python service, `services/projector/`, with one route: `POST /project` takes a list of vectors (no IDs, no payload) and returns 2D coordinates in the same order. It uses UMAP (cosine metric, fixed seed, so the same input gives the same map) and falls back to PCA below 10 points, where UMAP is unstable. It has no host port, no data store, no model call and no `.env`. It serves `/healthz` and `/metrics`, and Prometheus scrapes it in the observability overlay.
- **A projection route on the pipeline.** `POST /search/vector/projection` takes the same `query`, `top_k` (default 50, at most 100, as for search) and `filters` as `POST /search/vector`. It runs the same embed, search, tombstone filter and entitlement filter through one shared helper, then fetches stored vectors from Qdrant **only for the hits that survived**, adds the query vector, and asks the sidecar for coordinates. Each point carries the hit's fields (`entity_id`, `title`, `score`, `source`, `source_uri`, `classification`, `snippet`, `collection`, `parent_entity_id`, `chunk_index`) plus `rank`, `x` and `y`; the query is a separate point. Its embedding call is accounted as stage `vector_projection`.
- **Fail soft, fail closed.** If OPA is unavailable the route returns `503 policy_unavailable`, as every catalogue route does. If the sidecar is down or slow, it returns `503 projection_unavailable`, the pipeline counts the failure (the sidecar can't count what never reached it), and the result list on `/vectors` is unaffected.
- **A map view on `/vectors`, on top of #35.** A "List | Map" switch in the URL (`view=map`). The map is `VectorProjection`, an SVG scatter with no new chart dependency: the query as a marked point, each passage as a dot coloured by document, hover and focus showing the title and score, and click opening the entity. It loads lazily through a new proxy route `src/app/api/proxy/search/vector/projection/route.ts`, so a plain search costs nothing extra. #35's grouped list stays the text alternative. `VectorProjection` has stories.
- **Wire types and docs.** `VectorProjectionRequest`, `VectorProjectionPoint` and `VectorProjectionResponse` in `packages/shared` and the Python mirror; the route in `docs/API.md`; the sidecar in `docs/ARCHITECTURE.md` and `docs/OPERATIONS.md`; the map in the admin UI guide (`docs/ADMIN_UI.md`, which #19 adds); and the projection proxy in the proxy list of `docs/API.md`.

## Capabilities

### New Capabilities

None. The sidecar serves the `vector-index` capability.

### Modified Capabilities

- `vector-index`: a projection of an entitled neighbourhood, the sidecar's contract, and its failure behaviour.
- `admin-ui`: a map view of a vector search on `/vectors`.

## Impact

- **New service:** `services/projector/` (FastAPI, `umap-learn`, `scikit-learn`, `numpy`), a uv workspace member, a Dockerfile and a `projector` compose service in the `dev` profile. The image is larger than the pipeline's because `umap-learn` pulls `numba`; that is why it is a sidecar.
- **Pipeline:** `admin_routes.py` (new route and a shared entitled-hits helper), `storage/vector.py` (fetch vectors by ID), `security.py` (`ROUTE_ACTIONS` entry reusing `search.vector`), a projector client and config (`OPENCG__PROJECTOR__URL`, timeout).
- **Shared:** wire types in `packages/shared` and `packages/shared-py`; the sidecar's counter and histogram and the pipeline's call counter in `opencg_shared/metrics.py`.
- **Build and CI:** a `test-projector` target in `make test`, the `projector` image in both `docker/bake-action` steps of `.github/workflows/ci.yml` with its own GHA cache scope, and a `projector` scrape job in `infra/prometheus/prometheus.yml`.
- **Admin UI (stacked on #35):** `VectorProjection` and its stories, a `view` switch on the vectors page, and one proxy route.
- **No change** to `/retrieve`, the MCP server, OPA policies or data, Postgres schema, or Qdrant collections.
- **Sequencing:** phases 1 to 4 (sidecar, pipeline, types, smoke) need nothing in flight and can land first. The UI phase waits for #35 and for #19 (storybook-a11y, `e2e/routes.ts`, `docs/ADMIN_UI.md`, chart tokens) to merge. If `fix-entitled-list-paging` (PR #33) lands first, the shared helper is its filtered search, so the map and the list keep showing the same hits.
