## 0. Prerequisite

- [ ] 0.1 Confirm `add-graph-entitlement` (#25) is merged into the base branch (`concept_source`, `graph/entitlement.py`, the `graph` config block). Rebase onto it; if #35 has merged, carry both deltas on "Interactive graph exploration view".

## 1. Schema, config, wire types and metrics

- [ ] 1.1 `infra/postgres/init/140_graph_communities.sql`: the five tables and indexes in design D4 and D7, idempotent.
- [ ] 1.2 `services/pipeline/src/opencg_pipeline/storage/schema.py`: `REQUIRED` gains `community_run`, `community_member` and `community_summary_source`, naming `140_graph_communities.sql`; unit test.
- [ ] 1.3 `packages/shared-py/src/opencg_shared/config.py`: `graph.communities` block (D9, including `traverse_member_cap`) with env overrides; unit test for defaults and `OPENCG__GRAPH__COMMUNITIES__EVERY_MINUTES`.
- [ ] 1.4 `packages/shared-py/src/opencg_shared/metrics.py`: `opencg_community_runs_total{tenant,outcome}` and `opencg_community_summaries_total{tenant,outcome}` counters with helpers; `make check-dashboards` passes.
- [ ] 1.5 Wire types (D10) in `packages/shared` (TS) and `packages/shared-py`; shared tests pass.

## 2. Detection core (ingestion)

- [ ] 2.1 `services/ingestion/pyproject.toml`: `networkx>=3.4,<4` as a direct dependency; `uv lock` keeps 3.6.1.
- [ ] 2.2 `services/ingestion/src/opencg_ingestion/communities/graph_input.py`: read confirmed concepts and confirmed edges with current evidence (D1), and the input fingerprint; fake `_Pool`/`_Conn` tests for candidate, tombstoned and stale-evidence exclusion.
- [ ] 2.3 `communities/detect.py`: seeded Louvain on sorted nodes, recursive split above `max_members`, falling back to sorted-ID chunks when a split doesn't shrink a piece, `min_size` filter (D2); tests for determinism, the size cap, a clique above the cap (terminates) and singletons.
- [ ] 2.4 `communities/ids.py`: greedy Jaccard matching at 0.5, each old ID used once (D4); tests for the gain-one and split scenarios.

## 3. The job, schedule and CLI

- [ ] 3.1 `communities/job.py`: advisory lock, run row, skip on unchanged fingerprint unless forced, write communities and members, atomic swap of `is_current`, prune older runs, failure leaves the current run (D3, D4). Runs counter and `graph_communities` stage latency. Lock, reads, writes and unlock on one dedicated connection on the event loop, unlock in `finally`; only Louvain in `asyncio.to_thread`. Tests with the fake pool for success, skip, failure (lock released on the same connection) and lock contention.
- [ ] 3.2 `services/ingestion/src/opencg_ingestion/server.py`: the interval loop in the lifespan, on the event loop (only Louvain in a worker thread), off when `every_minutes` is 0 or disabled; cancelled cleanly on shutdown; test.
- [ ] 3.3 `cli.py`: `detect-communities [--force]`, refusing when disabled; Click runner tests.

## 4. Summaries (ingestion)

- [ ] 4.1 `communities/summaries.py`: prompt from owner text or the latest current source, edges as lines, member cap; input fingerprint and source list with hash and classification (D7). Every current evidence entity of every edge line in the prompt is recorded too. Tests that every entity whose text is in the prompt, and every evidence entity of every edge line, is recorded.
- [ ] 4.2 Call the extraction chat model; `record_stage_tokens(stage="graph_community_summary")`, span attributes; reuse on unchanged fingerprint; per-run budget; error or empty answer logs, counts `outcome="error"` and continues. Tests for off-by-default (no call), reuse, budget, failure and token counting.
- [ ] 4.3 Wire summaries into the job after a successful swap; a summary failure never changes the run's status.

## 5. Projection and routes (pipeline)

- [ ] 5.1 `services/pipeline/src/opencg_pipeline/graph/communities.py`: load members and intra edges, add them to #25's one decision, connected components of the visible subgraph, view IDs with `uuid5` (D5, D6), labels from projected names. Tests: hidden member absent, grouping only through a hidden concept split, lone visible member has none, view IDs unlinkable, label uses the projected name.
- [ ] 5.2 Summary gating (D7): whole-community view, every source entitled and current; tests for a hidden source, a changed hash, a partial view, and names entitled but an edge's evidence not (summary null).
- [ ] 5.3 `graph/community_routes.py`: `GET /graph/communities` (window scanned in `community_id` order, view communities sorted by visible size, `has_more` from visible ones only, no totals, `run.finished_at`; test that hidden members change neither order, presence nor `has_more`) and `GET /graph/concepts/{id}/community` (#25's `404` for hidden or missing, `community: null` when alone); register in `app.py`.
- [ ] 5.4 `graph/routes.py`: `community_id` on traverse nodes and concept detail, plus `community` on detail, inside the same decision; traversal loads at most `traverse_member_cap` extra members (test). With `enabled` false, every read returns no community even when a run is stored (test on all three routes).
- [ ] 5.5 `security.py` `ROUTE_ACTIONS` entries; `infra/opa/` route actions; `make opa-revision && make opa-test`; the route-action unit test passes.
- [ ] 5.6 Fail-closed tests: OPA failure gives the generic `503` on both routes and on traverse.

## 6. Admin UI

- [ ] 6.1 `services/admin-ui/src/app/graph/graph-model.ts`: community colour from `community_id` (eight token colours, neutral for null); unit tests, including a vitest asserting each of the eight token pairs has WCAG contrast of at least 3:1 in light and dark themes.
- [ ] 6.2 `src/components/CommunityLegend.tsx` and `CommunityLegend.stories.tsx`; legend highlight in `GraphExplorer.tsx`.
- [ ] 6.3 Detail panel Community section and "Show community" with `?community=`; `503` shows "Access policy unavailable"; client calls through the existing graph proxy.
- [ ] 6.4 vitest for the model and the panel states; Storybook builds; Playwright e2e: the legend appears after a run, and a shared `?community=` link renders.

## 7. Smoke, docs and live-stack checks

- [ ] 7.1 `tests/smoke/run.sh`: after seeding fixtures, run `detect-communities --force` in the ingestion container; as the reader, assert no community member, label or summary comes only from confidential fixtures, and that two internal concepts joined only through a confidential one share no community; as the domain persona, assert they do.
- [ ] 7.2 Docs: `docs/API.md` (routes, fields, no totals), `docs/ARCHITECTURE.md` (the job, the connected-view rule and its residual boundary signal), `docs/OPERATIONS.md` (schedule, CLI, migration, enabling summaries and their cost), `CHANGELOG.md`; `make check-docs`.
- [ ] 7.3 On the live stack (owner or orchestrator): `make db-apply SQL=140_graph_communities.sql`, seed the showcase packs, run the job twice and confirm identical partitions and IDs; record run time and the traverse p95 against D12.
- [ ] 7.4 `make smoke` and `make e2e` in `oidc` mode pass.

## 8. Archive

- [ ] 8.1 `openspec archive add-graph-communities` and delete the item from `ROADMAP.md` in the same pull request.
