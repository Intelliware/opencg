## 1. Roadmap and sequencing

- [x] 1.1 Set `add-vector-projection` in `ROADMAP.md` to `proposed` with Owner `emphilip`. Verify with `make check-roadmap` and `openspec validate add-vector-projection --strict`
- [x] 1.2 On the owner's approval, set the item to `in-progress` and record the answers to the Open Questions in design.md. Verify with `make check-roadmap`
- [ ] 1.3 Once `redesign-admin-graph-and-vectors` is on the roadmap in this branch's base, add it to the item's `Depends on` (for phase 5 only). Verify with `make check-roadmap`

## 2. Projector sidecar (`services/projector/`)

- [x] 2.1 Scaffold the service: `pyproject.toml` (FastAPI, uvicorn, `umap-learn`, `scikit-learn`, `numpy`, all with upper bounds, plus `opencg-shared`), add it to the uv workspace, and a Dockerfile. Verify with `uv sync --all-packages` (done) and `docker build -f services/projector/Dockerfile .` (not run: no image builds in the offline build; run in 6.1)
- [x] 2.2 Add `POST /project` (design D4): validation (≤ 201 vectors, one dimension ≤ 4,096, finite), UMAP from 10 vectors with cosine metric and fixed seed, PCA below, fixed positions and `method: "none"` for 1–2, PCA fallback if UMAP raises, finite output for zero-norm and identical inputs, output scaled to [-1, 1], work in a one-worker thread pool, warm-up before `/healthz` passes. Verify with pytest for determinism, the `none`/`pca`/`umap` cut-overs, each `422` case (including an empty list), zero-norm and identical inputs, and scaling
- [x] 2.3 Add OTel, `/metrics` and `/healthz`; define `opencg_projection_requests_total` (outcome `ok`, `invalid`, `error`), `opencg_projection_seconds` and the pipeline's `opencg_projection_calls_total{outcome}` in `packages/shared-py/src/opencg_shared/metrics.py`. Add a `projector` scrape job for `projector:8000` to `infra/prometheus/prometheus.yml`. Verify with a pytest that scrapes `/metrics` after one request, and `make check-dashboards` (which validates `prometheus.yml`)
- [x] 2.4 Add the `projector` service to `infra/compose/docker-compose.yml` (`dev` profile, no host port, healthcheck, explicit OTel env only and no `env_file`) and make `pipeline` depend on it being started, not healthy. Verify with `docker compose config -q` on a scratch project name (never the shared `opencg` stack), and check the rendered `projector` service has no `env_file` (not run offline: `make check-service-env` confirms no service has `env_file`; run the compose check in 6.1)
- [x] 2.5 Wire the sidecar into the build: a `test-projector` target added to `make test`, and `projector` added to `targets` and the `cache-from`/`cache-to` sets (scope `projector`) of both `docker/bake-action` steps in `.github/workflows/ci.yml`. Verify with `make -n test` listing `test-projector`, and an `actionlint` or YAML parse of the workflow

## 3. Pipeline route (`services/pipeline/`, `packages/`)

- [x] 3.1 Extract `_entitled_vector_hits()` in `admin_routes.py` from `vector_search` (design D2) with no behaviour change. Verify with the existing `/search/vector` tests unchanged
- [x] 3.2 Add `VectorIndex.vectors_for(hits)` in `storage/vector.py`: one Qdrant `retrieve(with_vectors=True, with_payload=False)` per collection, for the given IDs only (design D3). Verify with a fake client test that records the IDs requested
- [x] 3.3 Add a projector client and `projector.url` / `projector.timeout_s` config (`OPENCG__PROJECTOR__URL`, default `http://projector:8000`, 10 s), sending only `vectors` and `seed`. Add to `.env.example` as a commented default. Verify with an httpx mock test of the request body
- [x] 3.4 Add `POST /search/vector/projection` (design D1, D5, D6) with its `ROUTE_ACTIONS` entry (`search.vector`), `vector_projection` token accounting and span attributes. Verify with tests for: same IDs and order as `/search/vector`; a `confidential:legal` fixture reader seeing no confidential ID or title; vectors fetched only for allowed IDs; empty result (`method: "none"`) without a projector call, both for no entitled hits and for none left after `vectors_for`; `503 projection_unavailable` on projector timeout, connection error and 5xx, each incrementing `opencg_projection_calls_total{outcome="unavailable"}`; `503 policy_unavailable` without a projector call; `401`. Run `uv run pytest services/pipeline -q`
- [x] 3.5 Add `VectorProjectionRequest`, `VectorProjectionPoint` and `VectorProjectionResponse` to `packages/shared` and `packages/shared-py`, and document the route in `docs/API.md`. Verify with `pnpm -r typecheck` and `make check-docs`

## 4. Smoke and operations

- [x] 4.1 Add a smoke check in `tests/smoke/run.sh`: a projection of a known query returns points whose IDs equal `/search/vector`'s, with coordinates in range, and records the latency. Verify by reading the check; it runs in task 6.1
- [x] 4.2 Describe the sidecar in `docs/ARCHITECTURE.md` (what it receives and why it holds no data) and in `docs/OPERATIONS.md` (health, metrics, what fails when it's down). Verify with `make check-docs`

## 5. Map view on `/vectors` (admin UI, stacked on #35)

> Not started: PR #35 (`redesign-admin-graph-and-vectors`) is still open, so Open Question 3 applies and a follow-up builder takes this phase after #35 (and #19) merge. Checked on 2026-12-13.

- [ ] 5.1 Confirm both PR #19 (storybook-a11y, `e2e/routes.ts`, `docs/ADMIN_UI.md`, categorical chart tokens) and `redesign-admin-graph-and-vectors` (#35) are merged, and rebase onto `main`; stop and ask the owner if either isn't (Open Question 3). Verify that `/vectors` reads `?q=` and `?k=` on the server and renders `VectorResultGroup`, and that `make storybook-a11y`, `e2e/routes.ts`, `docs/ADMIN_UI.md` and the chart tokens exist
- [ ] 5.2 Add `src/app/api/proxy/search/vector/projection/route.ts` and `vectorProjection()` in `src/lib/api.ts`, handling auth errors as `/api/proxy/search/vector` does but, unlike `vectorSearch()`, returning the pipeline's status and body instead of `null`, so the handler passes a `503` through with the pipeline's `code` (design D7); add the route to the proxy list in `docs/API.md`. Verify with a vitest of the handler for 200, 401, 503 with `code = "projection_unavailable"` preserved, and 500 mapped to 502
- [ ] 5.3 Add `VectorProjection` in `src/components/` (design D7): SVG, query ring, document colours from chart tokens, legend, tooltip, click to entity, `role="img"` label, approximation note, PCA note, skeleton, unavailable state with Retry. Add `VectorProjection.stories.tsx` (loading, full, PCA, empty, unavailable, phone; both themes). Verify with vitest and `make storybook-a11y`
- [ ] 5.4 Add the List/Map switch (`view=map`) to the vectors page, the lazy load, row-to-dot highlighting with #35's groups, and the "Show 50 for a fuller map" hint (Open Question 4). Verify with vitest that the list view makes no projection request
- [ ] 5.5 Add `view=map` to `e2e/vectors.spec.ts` (map renders, dot click opens the entity), to `e2e/routes.ts` and to the 360 px and axe gates. Update the admin UI guide (`docs/ADMIN_UI.md`). Verify with `make check-docs`; e2e runs in task 6.1

## 6. Live-stack verification and archive

- [ ] 6.1 Run `make up-d`, `make smoke` and `make e2e` against the live stack, and `make hydration-stress` for the new view. Record the projection latency for 10, 50 and 100 points in design.md
- [ ] 6.2 Run `make ci-static` (agent guides, roadmap, docs, dashboards) and the secret grep from `AGENTS.md`. Verify all pass
- [ ] 6.3 Run `openspec archive add-vector-projection` and delete the item from `ROADMAP.md` in the same pull request. Verify with `make check-roadmap`
