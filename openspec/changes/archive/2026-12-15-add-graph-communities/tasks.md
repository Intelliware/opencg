## 0. Prerequisite

- [x] 0.1 Confirm `add-graph-entitlement` (#25) is merged into the base branch (`concept_source`, `graph/entitlement.py`, the `graph` config block). Rebase onto it; if #35 has merged, carry both deltas on "Interactive graph exploration view".

## 1. Schema, config, wire types and metrics

- [x] 1.1 `infra/postgres/init/140_graph_communities.sql`: the five tables and indexes in design D4 and D7 (summaries keyed by `run_id`, `source_count`), idempotent.
- [x] 1.2 `services/pipeline/src/opencg_pipeline/storage/schema.py`: `REQUIRED` gains `community_run`, `community_member` and `community_summary_source`, naming `140_graph_communities.sql`; unit test.
- [x] 1.3 `packages/shared-py/src/opencg_shared/config.py`: `graph.communities` block (D9, including `traverse_community_cap` and `list_scan_communities`) with env overrides; unit test for defaults and `OPENCG__GRAPH__COMMUNITIES__EVERY_MINUTES`.
- [x] 1.4 `packages/shared-py/src/opencg_shared/metrics.py`: `opencg_community_runs_total{tenant,outcome}` and `opencg_community_summaries_total{tenant,outcome}` counters with helpers; `make check-dashboards` passes.
- [x] 1.5 Wire types (D10) in `packages/shared` (TS) and `packages/shared-py`: `community_id` on `ConceptListItem` and `ConceptDetail`, `community` on `ConceptDetail`, `communities` on `TraverseResponse`; shared tests pass.

## 2. Detection core (ingestion)

- [x] 2.1 `services/ingestion/pyproject.toml`: `networkx>=3.4,<4` as a direct dependency; `uv lock` keeps 3.6.1.
- [x] 2.2 `services/ingestion/src/opencg_ingestion/communities/graph_input.py`: read confirmed concepts and confirmed edges with current evidence (D1), and the input fingerprint; fake `_Pool`/`_Conn` tests for candidate, tombstoned and stale-evidence exclusion.
- [x] 2.3 `communities/detect.py`: seeded Louvain on sorted nodes, recursive split above `max_members`, falling back to sorted-ID chunks when a split doesn't shrink a piece, `min_size` filter (D2); tests for determinism, the size cap, a clique above the cap (terminates) and singletons.
- [x] 2.4 `communities/ids.py`: greedy Jaccard matching at 0.5, each old ID used once (D4); tests for the gain-one and split scenarios.

## 3. The job, schedule and CLI

- [x] 3.1 `communities/job.py`: advisory lock, run row, skip on unchanged fingerprint unless forced, write communities and members, atomic swap of `is_current`, prune older runs, failure leaves the current run (D3, D4). Runs counter and `graph_communities` stage latency. Lock, reads, writes and unlock on one dedicated connection on the event loop, unlock in `finally`; only Louvain in `asyncio.to_thread`. Tests with the fake pool for success, skip, failure (lock released on the same connection) and lock contention.
- [x] 3.2 `services/ingestion/src/opencg_ingestion/server.py`: the interval loop in the lifespan, on the event loop (only Louvain in a worker thread), off when `every_minutes` is 0 or disabled; cancelled cleanly on shutdown; test.
- [x] 3.3 `cli.py`: `detect-communities [--force]`, refusing when disabled; Click runner tests.

## 4. Summaries (ingestion)

- [x] 4.1 `communities/summaries.py`: prompt from owner text or the latest current source, member cap, and edge lines only between prompt members; input fingerprint, `source_count` and source list with hash and classification (D7). Tests that every current source of every prompt member (owner-set ones included) and every evidence entity of every edge line is recorded, and that no edge to a member outside the prompt appears.
- [x] 4.2 Call the extraction chat model; `record_stage_tokens(stage="graph_community_summary")`, span attributes; reuse on unchanged fingerprint by copying the previous run's summary and sources into the new run; per-run budget; error or empty answer logs, counts `outcome="error"` and continues. Tests for off-by-default (no call), reuse, budget, failure and token counting.
- [x] 4.3 Wire summaries into the job after members are written and before the swap, so they become current with their run; a summary failure never changes the run's status. A community with a prompt member that has no current `concept_source` gets no summary (its stored name carries no recorded source). Concept detail and traversal load communities with `summaries=False`. A cancelled run is marked failed. Test that a reused community ID in a new run has no summary unless that run wrote or copied one.

## 5. Projection and routes (pipeline)

- [x] 5.1 `graph/entitlement.py`: add `"graph.communities"` to `GRAPH_TOOLS`, an `entity_ids` parameter to `entitle_graph` (entity rows, now with `content_hash`, load through the existing `load_ontology_inputs` path and join the candidates; design D5), and `GraphView.entity_allowed` and `GraphView.entity_revision`; tests. Then `services/pipeline/src/opencg_pipeline/graph/communities.py`: load members, intra edges and summary sources, add them to the decision (D5), connected components of the visible subgraph, view IDs with `uuid5` (D5, D6), labels from projected names. Tests: hidden member absent, grouping only through a hidden concept split, lone visible member has none, view IDs unlinkable, label uses the projected name.
- [x] 5.2 Summary gating (D7): enabled, current run, non-`confirmed` stored members omitted before components and the whole-community check, view holds every stored member, loaded `community_summary_source` rows equal distinct-entity `source_count`, every source entitled and current via the `GraphView` lookups; tests for a hidden source, a changed hash, a partial view, a tombstoned/demoted confidential-only member (for both a reader and a caller with the domain role), an owner-set member with a hidden source, a deleted source entity, an entity that is both a contribution and edge evidence (counted once, summary visible), summaries disabled with a stored summary, and names entitled but an edge's evidence not.
- [x] 5.3 `graph/community_routes.py`: `GET /graph/communities` (window of the first `list_scan_communities` stored communities in `community_id` order, view communities sorted by visible size, `has_more` from visible ones only, no totals, `run.finished_at`; test that hidden members change neither order, presence nor `has_more`) and `GET /graph/concepts/{id}/community` (`404 {"detail": "concept not found"}` for hidden or missing, identical to concept detail's; `community: null` when alone); register in `app.py`.
- [x] 5.4 `graph/routes.py`: concept detail adds its community to its one decision and gains `community_id` and `community`; traversal keeps #25's decision, then makes one `graph.communities` decision over at most `traverse_community_cap` communities picked from the returned nodes, and gains `community_id` and `communities`. Update #25's traverse entitlement-count test to cover this bounded second `graph.communities` call (and verify every other `/graph` read still sends one). Tests: hidden candidates don't change which communities load; a community with many hidden members doesn't evict another. With `enabled` false, every read returns no community even when a run is stored, and the concept-community route still gives `404` for hidden or missing and `503` on OPA failure (tests on all three routes).
- [x] 5.5 `security.py` `ROUTE_ACTIONS` entries mapping both routes to the existing `graph.read`; no `infra/opa/` change; the route-action unit test passes.
- [x] 5.6 Fail-closed tests: OPA failure gives the generic `503` on both routes and on traverse, including when only traversal's second decision fails.

## 6. Admin UI

- [x] 6.1 `services/admin-ui/src/app/graph/graph-model.ts`: community colour from `community_id` (eight token colours, neutral for null); unit tests, including a vitest asserting each of the eight token pairs has WCAG contrast of at least 3:1 in light and dark themes.
- [x] 6.2 `src/components/CommunityLegend.tsx` and `CommunityLegend.stories.tsx`, fed from the traverse response's `communities`; legend highlight in `GraphExplorer.tsx`.
- [x] 6.3 Detail panel Community section and "Show community" with `?community=`; `503` shows "Access policy unavailable"; client calls through the existing graph proxy.
- [x] 6.4 vitest for the model and the panel states; Storybook builds. The Playwright e2e is written (`e2e/graph.spec.ts`, typechecked) but runs with `make e2e` in 7.4.

## 7. Smoke, docs and live-stack checks

- [x] 7.1 `tests/smoke/run.sh`: after seeding fixtures, run `detect-communities --force` in the ingestion container; as the reader, assert no community member, label or summary comes only from confidential fixtures, and that two internal concepts joined only through a confidential one share no community; as the domain persona, assert they do.
- [x] 7.2 Docs: `docs/API.md` (routes, fields, no totals), `docs/ARCHITECTURE.md` (the job, the connected-view rule and its residual boundary signal), `docs/OPERATIONS.md` (schedule, CLI, migration, enabling summaries and their cost), `CHANGELOG.md`; `make check-docs`.
- [ ] 7.3 On the live stack (owner or orchestrator): `make db-apply SQL=140_graph_communities.sql`, seed the showcase packs, run the job twice and confirm identical partitions and IDs; record run time and the traverse p95 against D12.
- [x] 7.4 `make smoke` and `make e2e` in `oidc` mode pass. (Covered by CI run 49646261738 on `development` at `1956ec0d` (2026-12-15), which includes this change: `static` (`make ci-static`), `stack` (`make smoke`, `make e2e` and `make demo-smoke`, `oidc` mode), `observability` (`make smoke-obs`) and `observability-negative` (`make smoke-obs-negative`) all passed.)

## 8. Archive

- [x] 8.1 `openspec archive add-graph-communities` and delete the item from `ROADMAP.md` in the same pull request. (Done: archived on 2026-12-15.)

## Disposition at archive (2026-12-15)

| Task | Disposition |
|---|---|
| 7.3 Job run twice on the showcase packs, timings | Carried to roadmap `run-live-stack-checks` |
| 7.4 Smoke and e2e (`oidc`) | Covered by CI run 49646261738 |
| 8.1 Archive | Done |
