## 1. Roadmap

- [x] 1.1 Set the `add-graph-entitlement` roadmap item to `proposed` with `Owner`; `make check-roadmap` passes.
- [ ] 1.2 On owner approval, set the item to `in-progress`; `make check-roadmap` passes.

## 2. Schema (`infra/postgres/init/085_concept_source.sql`)

- [ ] 2.1 Create `opencg.concept_source` and its entity index, and add `concept.owner_description` and `concept.owner_aliases` (design D1, D4). Verify on a fresh volume with `make up-d` and `\d opencg.concept_source`.
- [ ] 2.2 Backfill source rows from `source_entity_id` and from evidence entities of edges touching each concept (D10). Verify by running `make db-apply SQL=085_concept_source.sql` twice on a stack with existing graph rows: the second run adds no rows and raises no error.
- [ ] 2.3 Add `concept_source` and `concept.owner_description` to `storage/schema.py REQUIRED`; `test_schema.py` covers the missing-script message.

## 3. Writers (ingestion)

- [ ] 3.1 `text_graph_writer.py`: upsert a `concept_source` row for each extracted concept (with its description and aliases) and each relation-only endpoint, inside the existing transaction. Fake `_Pool`/`_Conn` test asserts the SQL and arguments.
- [ ] 3.2 `graph_writer.py`: upsert rows for symbol concepts and external targets against the file entity. Unit test as in 3.1.
- [ ] 3.3 Confirm `re-extract` refreshes per-source descriptions through the text writer; unit test that a re-extracted chunk replaces its row's description.

## 4. Pipeline: entitlement helper and routes

- [ ] 4.1 Move the OPA call in `admin_routes._allowed_ids` to a shared module used by the entity routes and the graph helper; existing `test_admin_routes.py` passes unchanged.
- [ ] 4.2 `graph/entitlement.py`: load sources and evidence, load entity metadata, one OPA call with the graph tool names, and compute concept visibility, full or partial view, and edge visibility (D2–D5). Unit tests: one-source, mixed-source, all-tombstoned candidate and confirmed concepts, owner-set text, evidence filtering, no-evidence edges, OPA unavailable and partial decision sets give `503`, exactly one OPA call per request.
- [ ] 4.3 `storage/graph.py`: return `owner_description`, `owner_aliases` and the inputs the helper needs; `patch_concept` writes the owner fields; `merge_concepts` moves `concept_source` rows. Fake `_Pool`/`_Conn` tests.
- [ ] 4.4 Apply the helper to `GET /graph/concepts` and `GET /graph/edges` with page-level `total` adjustment (D7), to `GET /graph/concepts/{id}` and its neighbours, and to `GET /graph/traverse` with visible-only reachability and `404 concept_not_found` for a hidden start (D6). Route tests in `test_graph_routes.py`, including the hidden-bridge case.
- [ ] 4.5 Guard every `graph.write` route: hidden target, hidden merge member or hidden new endpoint gives `404`, no state change, no `graph_audit_log` row, and an `access_audit_log` deny row with `reason = "item_not_entitled"` (D8). Route tests for promote, patch, tombstone, merge and edge re-pointing.
- [ ] 4.6 `pipeline.graph_entitle` span with the entity count and decision latency; `make check-dashboards` passes.

## 5. Smoke and e2e

- [ ] 5.1 `tests/smoke/run.sh` (oidc only, skipped with a reason in `none` mode): as `opencg-smoke`, the legal run's concepts are not listed, by-ID and traversal return `404`, no edge cites a legal entity, and promoting a legal-only edge returns `404` with an `item_not_entitled` deny row; as `opencg-smoke-legal`, the concept and its edges are returned. `make smoke` passes.
- [ ] 5.2 e2e global setup ingests a `confidential:legal` fixture copy and writes a `carol` storage state; remove the copy on teardown.
- [ ] 5.3 `services/admin-ui/e2e/graph.spec.ts`: `bob` sees no legal-run concepts in search and no detail by URL; `carol` sees and opens them; skipped with a reason in `none` mode. `make e2e` passes.

## 6. Verification on the demo packs (design D12)

- [ ] 6.1 Seed the three showcase packs with extraction on. As `demo-reader`, count concepts whose live sources are all `confidential:*`: the count is zero. As `demo-advisor`, `demo-payments-ops` and `demo-branch`, each sees its own domain's concepts. Record the counts here.
- [ ] 6.2 Measure p95 of `GET /graph/traverse?depth=2&limit=50` over 100 requests on `main` and on this branch; the rise is at most 50 ms. Record both numbers here.

## 7. Documentation

- [ ] 7.1 `docs/API.md`: what each graph read returns per caller, the partial view, `404` for hidden items and the `total` caveat. `docs/ARCHITECTURE.md`: graph entitlement and `concept_source`. `docs/OPERATIONS.md`: applying `085_concept_source.sql` and optionally running `re-extract`. `make check-docs` passes.
- [ ] 7.2 `SECURITY.md`: replace the "graph concepts and edges have no per-item entitlement" text; README feature status with the date; `CHANGELOG.md` entry.
- [ ] 7.3 Comment on #20 that its design D11 must drop the withheld-lineage count when it rebases onto this change.

## 8. Ship

- [ ] 8.1 `make ci-static`, the pipeline and ingestion test suites, `make smoke` and `make e2e` pass on the branch; open the pull request.

## Workflow follow-up

- In the archive pull request, run `openspec archive add-graph-entitlement` and delete the roadmap item.
