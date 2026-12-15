## 1. Roadmap

- [x] 1.1 Set the `add-graph-entitlement` roadmap item to `proposed` with `Owner`; `make check-roadmap` passes.
- [x] 1.2 Widen the item's Scope and Capabilities to cover re-ingest invalidation, re-extraction and the admin UI's outage state (review of #25); `make check-roadmap` passes.
- [x] 1.3 On owner approval, set the item to `in-progress`; `make check-roadmap` passes. Approved 2026-12-10.

## 2. Schema (`infra/postgres/init/085_concept_source.sql`)

- [x] 2.1 Create `opencg.concept_source`, its entity index and `opencg.entity_graph_state`; add `concept.owner_name`, `owner_description` and `owner_aliases`, and the two revision columns on `relationship_evidence` (design D1, D10, D12). Verify on a fresh volume with `make up-d` and `\d opencg.concept_source`. Verified 2026-12-10 on a fresh volume in a throwaway container built from `infra/postgres` (the shared dev volume was kept): both tables, the index and the five columns are present.
- [x] 2.2 Backfill and bind source and evidence rows as in D11. Verify by running `make db-apply SQL=085_concept_source.sql` twice on a stack with existing graph rows: the second run adds no rows and raises no error, and evidence created before its chunk's `updated_at` stays unbound. Verified 2026-12-10 on the dev volume (619 concepts, 3,123 evidence rows): the first run added 1,662 source rows and bound 1,523 evidence rows; the second added and bound none; none of the 1,600 evidence rows older than their entity's `updated_at` was bound.
- [x] 2.3 Add the new table and columns to `storage/schema.py REQUIRED`; `test_schema.py` covers the missing-script message.

## 3. Ingestion: writers, invalidation and re-extract

- [x] 3.1 `text_graph_writer.py`: in one transaction, delete the chunk's `concept_source` and evidence rows, insert a row per concept (name, description, aliases) and per relation-only endpoint (name only), bind every row to the chunk's `content_hash` and `classification`, and upsert `entity_graph_state`, also when the result is empty. Fake `_Pool`/`_Conn` tests assert the SQL and arguments, including the empty-result case.
- [x] 3.2 `graph_writer.py`: the same for the file entity, with symbol concepts (`symbol_id`, `symbol_kind`) and external targets. Unit test as in 3.1.
- [x] 3.3 `storage/catalog.py insert_entity`: report whether `content_hash` or `classification` changed, and in that case delete the entity's `concept_source`, evidence and `entity_graph_state` rows in the same transaction (D10). Unit tests for a changed hash, a changed classification and an unchanged re-ingest.
- [x] 3.4 `reextract.py`: skip only chunks with a current `entity_graph_state` record; add `--force` (D11). Unit tests: a legacy chunk with concepts but no evidence is processed, a current record is skipped, `--force` processes it, a re-extracted chunk replaces its rows without duplicate evidence.

## 4. Pipeline: entitlement helper and routes

- [x] 4.1 Move the OPA call in `admin_routes._allowed_ids` to a shared module used by the entity routes and the graph helper, with the generic `503` body and the exception text only in the log and span (D2). `test_admin_routes.py` passes with the body assertion updated; a test asserts an undecided candidate's ID is not in the body.
- [x] 4.2 `graph/entitlement.py`: load sources, evidence and entity metadata, one OPA call with the graph tool names, current-row filtering, concept and edge visibility, and projection of every field (D2–D5, D10). Unit tests: one source, mixed sources, merged names, symbol withheld, tombstoned sources judged by classification, confirmed code concept with no entitled source hidden, no current source hidden, stale rows ignored, owner-set fields, evidence and confidence filtering, edge with no current evidence hidden, OPA unavailable and partial decisions give `503`, exactly one OPA call per request.
- [x] 4.3 `storage/graph.py`: return the inputs the helper needs; `patch_concept` writes the owner fields; `merge_concepts` moves and combines `concept_source` rows. Fake `_Pool`/`_Conn` tests.
- [x] 4.4 Lists: bounded window, visible-only `total` and `has_more`, `OPENCG__GRAPH__LIST_SCAN_LIMIT` in the config loader (D7). Route tests: a codename search with only hidden matches equals a search with no matches; `total` never counts hidden rows.
- [x] 4.5 Apply the helper to `GET /graph/concepts/{id}` and its neighbour peers, and to `GET /graph/traverse` with `types` validated first, visible-only reachability and a missing-equals-hidden `404` (D6). Route tests in `test_graph_routes.py`: the hidden bridge, and an unknown type giving the same `400` for a hidden and a missing start.
- [x] 4.6 Guard every `graph.write` route: validate the request first, then a hidden target, merge member or new endpoint gets the missing-item response, with no state change and no `graph_audit_log` row; one deny row per hidden ID with `opencg.entitlement` and its revision; successful writes return the projected item (D8). Route tests for promote, demote, tombstone, patch, merge (hidden `into_id` and hidden `from_ids` entry) and edge re-pointing.
- [x] 4.7 `pipeline.graph_entitle` span with the entity count and decision latency; `make check-dashboards` passes.

## 5. Admin UI

- [x] 5.1 `lib/api.ts` graph reads distinguish `503 policy_unavailable` from an empty result; the concepts tab and `GraphExplorer` show a policy-unavailable message and no graph data. Vitest covers both; any changed shared component keeps its story.

## 6. Smoke and e2e

- [x] 6.1 `tests/smoke/run.sh` (oidc only, skipped with a reason in `none` mode): as `opencg-smoke`, the legal run's concepts are not listed, by-ID and traversal return `404`, no edge cites a legal entity, and promoting a legal-only edge returns `404` with an `item_not_entitled` deny row naming the edge; as `opencg-smoke-legal`, the concept and its edges are returned. `make smoke` passes. Passed 2026-12-10 (oidc, run 20261210222401-31201).
- [x] 6.2 e2e global setup ingests a `confidential:legal` fixture copy and writes a `carol` storage state; remove the copy on teardown. Verified by `make e2e` 2026-12-10.
- [x] 6.3 `services/admin-ui/e2e/graph.spec.ts`: `bob` sees no legal-run concepts in search, and nothing from the legal run by `concept_id` or map `focus` URL; `carol` sees and opens them; skipped with a reason in `none` mode. A test with a routed `503` checks the outage message. `make e2e` passes. Passed 2026-12-10 (oidc: 28 passed, 1 none-mode test skipped).

## 7. Verification on the demo packs (design D14)

- [x] 7.1 Seed the three showcase packs with extraction on. As `demo-reader`, count concepts whose current sources are all `confidential:*`: the count is zero. As `demo-advisor`, `demo-payments-ops` and `demo-branch`, each sees its own domain's concepts. Record the counts here. Verified 2026-12-10 (`make demo-up && make demo-seed PACK=all`, extraction on, oidc), with each persona's service account and ground truth from current `concept_source` rows. Of the 96 pack concepts whose current sources are all `confidential:*`, `GET /graph/concepts/{id}` returned 0 to `demo-reader`, 28 to `demo-advisor`, 34 to `demo-payments-ops` and 34 to `demo-branch`; none of those was a concept whose only sources belong to another domain. Each domain persona saw every concept with a current source in its domain: wealth 41 of 41, payments 54 of 54, retail 50 of 50. Across the stack, `demo-reader`'s full concept list (312 rows, exactly the non-tombstoned concepts with a current public or internal source), its first 200 edges and 40 depth-2 traversals contained none of the 166 all-confidential concepts.
- [x] 7.2 Measure p95 of `GET /graph/traverse?depth=2&limit=50` and `GET /graph/concepts?limit=50` over 100 requests on `main` and on this branch; each rises by at most 50 ms. Record the numbers here. Measured 2026-12-10 on the seeded packs as `demo-reader`, 100 requests after 10 warm-up, swapping only the pipeline image (`main` at 981328b) on the same database; traversal from "Juniper Bay Bank". Traverse p95: `main` 16.4 and 13.1 ms, branch 18.7, 16.2 and 17.2 ms (about +3 ms). Concept list p95: `main` 4.7 and 4.5 ms, branch 40.0, 37.6 and 39.7 ms (about +35 ms), the cost of deciding over the whole scan window (D7) rather than one page.

## 8. Documentation

- [x] 8.1 `docs/API.md`: what each graph route returns per caller, projection, `404` for hidden items, the generic `503`, and `total` and `has_more`. `docs/ARCHITECTURE.md`: graph entitlement, `concept_source` and revision binding. `docs/OPERATIONS.md`: applying `085_concept_source.sql`, then `re-extract` and re-ingesting code repositories. `make check-docs` passes.
- [x] 8.2 `SECURITY.md`: replace the "graph concepts and edges have no per-item entitlement" text; README feature status with the date; `CHANGELOG.md` entry.
- [x] 8.3 Comment on #20 that its design D11 must drop the withheld-lineage count, and that its provenance reads must use current, entitled contributions only. Posted 2026-12-10: https://github.com/Intelliware/opencg/pull/20#issuecomment-7602422122 (#20 had already dropped the count; the comment asks it to keep that and to drop inputs from superseded revisions).

## 9. Ship

- [x] 9.1 `make ci-static`, the pipeline, ingestion and admin UI test suites, `make smoke` and `make e2e` pass on the branch; open the pull request. 2026-12-10: `make ci-static` passed (pipeline 224, ingestion 153, admin UI 175, MCP server 85, shared 88, scripts 120 and bench 780 tests). Its gitleaks step scans no commits from a git worktree, so the secret scan rests on CI's `static` job and the pre-push grep. `make smoke` passed again on the final images (oidc, run 20261210224234-51935). `make e2e` passed on the same service and test code before the demo packs were seeded (28 passed, 1 skipped). After seeding, "promote one run candidate and reject the other" fails, on `main`'s pipeline as on this branch: 262 demo candidate edges at confidence 1.0 outrank the run's 0.99 edges, so they fall off the candidate tab's 50-row page and, on `main`, off the fixture's 200-row read. Every other e2e test, including the graph entitlement ones, passed. The pull request is #25.

## Workflow follow-up

- In the archive pull request, run `openspec archive add-graph-entitlement` and delete the roadmap item.

## Disposition at archive (2026-12-13)

| Task | Disposition |
|---|---|
| All tasks | Done before archive |
