## 1. Prerequisites

- [ ] 1.1 Confirm `add-graph-entitlement` has shipped, or is far enough along that its mixed-source concept rule is settled (design D11). Do not merge this change before it.
- [x] 1.2 Set the roadmap item to `in-progress` once the owner approves. Approved 2026-12-09.

## 2. Schema (`infra/postgres/init/100_ontology.sql`)

- [ ] 2.1 `opencg.concept_kind` with `aliases`, `parent_kind_id`, `iri`, `origin`, `state`, `kind_embedding REAL[]`, unique `(tenant, dedupe_key)` (D1, D4).
- [ ] 2.2 `concept.kind_id` (nullable FK) and `concept.iri` (nullable), with an index on `(tenant, kind_id)`.
- [ ] 2.3 Seed the `Code` kind and its `Module`, `Class`, `Function` and `Method` children as confirmed; backfill existing code concepts' `kind_id` from `symbol_kind` (D2).
- [ ] 2.4 `opencg.graph_provenance` with indexes on `(target_kind, target_id)` and `derived_from_entity_id`, plus an append-only trigger (D7).
- [ ] 2.5 Backfill lineage: one `backfill` row per concept from `source_entity_id`, and one per `relationship_evidence` row for edges (D8).
- [ ] 2.6 `opencg.concept_link_vocab` seeded with the five link types; `opencg.concept_link` with the one-target CHECK and a uniqueness rule per concept, type and target (D9).
- [ ] 2.7 Add `implemented_by` and `implements` to `relationship_vocab`.
- [ ] 2.8 Widen the `graph_audit_log.target_kind` check to include `kind` and `link`.
- [ ] 2.9 Make the script idempotent and test it twice against a stack with existing graph rows (`make db-apply SQL=100_ontology.sql`).
- [ ] 2.10 Grants in line with `090_*` for the pipeline and ingestion roles.

## 3. Shared types, config and metrics

- [ ] 3.1 Wire types in `packages/shared` and `packages/shared-py`: `ConceptKind`, `ConceptLink`, `LineageRow`, `LineageResponse`; an optional `kind` on extracted concepts.
- [ ] 3.2 `graph.ontology` config block with the D13 defaults and `OPENCG__GRAPH__ONTOLOGY__*` overrides; config loader tests.
- [ ] 3.3 Counters `opencg_kind_induction_total{outcome}` and `opencg_kind_assignments_total{mode,outcome}` in `metrics.py` (counters only, for multiprocess mode). Token stages `kind_induction` and `concept_classify`.
- [ ] 3.4 Add the new counters and stages to the graph dashboard JSON; `make check-dashboards`.

## 4. Kinds: storage, induction, consolidation, classification

- [ ] 4.1 `storage/graph.py`: kind CRUD, promote, demote, tombstone and merge, each with audit and `edit` lineage rows. Use fake `_Pool`/`_Conn` tests.
- [ ] 4.2 `graph/kinds.py`: stratified sampling under `sample_chunks` and `sample_tokens` (D3).
- [ ] 4.3 Induction prompt and JSON schema, with existing kinds, a generic-name ban list and `max_kinds_per_run`; prompt version constant.
- [ ] 4.4 Consolidation by dedupe key, then embedding similarity against `kind_similarity`; alias on reuse; unresolved parents dropped (D4).
- [ ] 4.5 Assignment of the model's example concepts, then classification of the rest (D3 step 4, D6).
- [ ] 4.6 Token accounting and spans for every chat and embedding call; best-effort error handling with the `error` outcome.
- [ ] 4.7 Unit tests on recorded model responses: new domain, reuse by name, reuse by similarity, invalid JSON, generic names rejected, the cap enforced.

## 5. Kind-aware extraction

- [ ] 5.1 `build_prompt` takes the kind subset; select the `kinds_per_chunk` nearest kinds by the chunk's existing embedding, confirmed first (D5).
- [ ] 5.2 Response schema gains optional `kind`; `filter_result` keeps it.
- [ ] 5.3 `text_graph_writer.py`: assign kinds under `annotate` and `strict`; increment `opencg_kind_assignments_total`.
- [ ] 5.4 Bump the extractor's prompt version; tests for both modes and for the subset bound.

## 6. Lineage writers

- [ ] 6.1 `text_graph_writer.py`: an `extraction` row per concept and edge created or reinforced, in the same transaction; agent from provider, model and prompt version.
- [ ] 6.2 `graph_writer.py`: `code_extraction` rows; set code kinds (D2).
- [ ] 6.3 Induction and classification write `kind_induction` and `classification` rows.
- [ ] 6.4 The merge route writes `merge` rows with `derived_from_target_id`; every edit route writes `edit` rows.
- [ ] 6.5 Tests that each writer's rows land and roll back with the graph write.

## 7. Links

- [ ] 7.1 Storage and routes for links and the link vocabulary, with the one-target rule returning 422 (D9, D12).
- [ ] 7.2 `text_graph_writer.py` proposes candidate `mentioned_in` links to the chunk's parent document.
- [ ] 7.3 The post-code-extraction name-match pass proposes candidate `implemented_by` edges (exact dedupe key, at least 4 characters, domain concepts only).
- [ ] 7.4 Tests for both proposal paths and for duplicate-link idempotence.

## 8. API, security and entitlement

- [ ] 8.1 Routes in `graph/routes.py` per D12, including `GET /graph/concepts?kind_id=&unkinded=`, `PATCH /graph/concepts/{id}` with `kind_id`, and `POST /graph/kinds/induce` returning 202.
- [ ] 8.2 `GET /graph/lineage/{target_kind}/{target_id}`: join through entity and parent, follow merges, mark backfilled rows.
- [ ] 8.3 `ROUTE_ACTIONS` entries for every new route; OPA policy and tests; `make opa-revision && make opa-test`.
- [ ] 8.4 Entitlement per D11, using `add-graph-entitlement`'s helper: filter links, withhold and count lineage rows, hide candidate kinds with no visible concept.
- [ ] 8.5 Route tests for each role (admin, reader, domain reader), including the withheld count.

## 9. Ingestion hook and CLI

- [ ] 9.1 `pipeline_runner.py`: count concepts first created by the run; run induction when the threshold is met and both switches are on; add kinds created, kinds reused and concepts kinded to the run summary.
- [ ] 9.2 `cli.py`: `induce-kinds --source` and `classify-concepts [--source] [--limit]`, each printing a summary.
- [ ] 9.3 Tests: threshold met, threshold missed (`skipped`), extraction off, induction error leaves the run `succeeded`.

## 10. Smoke and e2e

- [ ] 10.1 Smoke: on the showcase packs with extraction on, kinds exist after seeding; a concept's lineage reaches a document with source URI and revision; the reader can't see a candidate kind drawn only from confidential content.
- [ ] 10.2 Smoke: the lineage table rejects `UPDATE` and `DELETE`.
- [ ] 10.3 `make smoke` and `make e2e` green against the live stack. The admin UI is unchanged, so e2e only guards against regressions.

## 11. Documentation

- [ ] 11.1 `docs/ARCHITECTURE.md`: the ontology model (kinds, links, lineage) with a Mermaid diagram, and how it maps to SKOS, OWL and PROV-O.
- [ ] 11.2 `docs/API.md`: the new routes and filters.
- [ ] 11.3 `docs/OPERATIONS.md`: the migration, the two subcommands, grounding modes and cost.
- [ ] 11.4 README feature status and database schema section; `make check-docs`.

## 12. Verification (design D10)

- [ ] 12.1 Seed three Juniper Bay divisions with `CORPUS_EXTRACT=1`; record the estimate and the actual token cost.
- [ ] 12.2 Coverage: at least 80% of the sample's text concepts kinded after induction and classification.
- [ ] 12.3 Precision: owner judges at least 80% of 50 random kind assignments correct; record the sheet in the change folder.
- [ ] 12.4 Stability: a second `induce-kinds` on the same sample adds at most 20% new kinds.
- [ ] 12.5 Lineage: all 50 sampled concepts trace to a document with source URI and revision.
- [ ] 12.6 If a target misses, record it and the follow-up (threshold tuning, `add-fibo-seed`, strict mode) before archiving.

## 13. Ship

- [ ] 13.1 Secret grep on the staged diff; commit and push; open the pull request against `main`.
- [ ] 13.2 On merge, `openspec archive add-domain-ontology` and delete its `ROADMAP.md` item in the same pull request.
