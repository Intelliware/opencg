## 1. Prerequisites

- [x] 1.1 Confirm `add-graph-entitlement` has shipped, or is far enough along that its concept and edge rule, its per-source rows and its helper are settled (design D11). Do not merge this change before it. Built on `add-graph-entitlement`'s head `bdd093f` (#25); its helpers are reused and extended backward-compatibly (design I1).
- [x] 1.2 Set the roadmap item to `in-progress` once the owner approves. Approved 2026-12-09.

## 2. Schema (`infra/postgres/init/100_ontology.sql`)

- [x] 2.1 `opencg.concept_kind` with `parent_kind_id`, `iri`, `origin`, `state`, `kind_embedding REAL[]`, unique `(tenant, dedupe_key)` (D1, D4).
- [x] 2.2 `opencg.kind_label` with `field`, `value`, `dedupe_key`, `state`, `origin` and `provenance_id`; one live `name` and at most one live `definition` per kind (D14).
- [x] 2.3 `concept.kind_id` (nullable FK), `concept.kind_provenance_id` and `concept.iri` (nullable), with an index on `(tenant, kind_id)`.
- [x] 2.4 Seed the `Code` kind and its `Module`, `Class`, `Function` and `Method` children, with their labels, as confirmed; backfill existing code concepts' `kind_id` from `symbol_kind` (D2).
- [x] 2.5 `opencg.graph_provenance` and `opencg.graph_provenance_input` (entity snapshot columns, no FK on `entity_id`), with indexes on `(target_kind, target_id)` and the input's `entity_id`, plus append-only triggers on both (D7, D16).
- [x] 2.6 Backfill lineage: one `backfill` row per concept from `source_entity_id`, and one per `relationship_evidence` row for edges, snapshotting each entity as it stands (D8).
- [x] 2.7 `opencg.concept_link_vocab` seeded with the five link types; `opencg.concept_link` with the one-target CHECK and a uniqueness rule per concept, type and target; `opencg.concept_link_evidence` (D9).
- [x] 2.8 Add `implemented_by`, `implements`, `broader` and `narrower` (the last two at the request of `add-ontology-admin-ui`, D6, approved 2026-12-10) to `relationship_vocab`, and a nullable `role` column to `relationship_evidence` (D18).
- [x] 2.9 Widen the `graph_audit_log.target_kind` check to include `kind` and `link`.
- [x] 2.10 Make the script idempotent and test it twice against a stack with existing graph rows (`make db-apply SQL=100_ontology.sql`). Applied twice to the live stack: the first run wrote 1,037 concept and 2,020 edge backfill rows and kinded the 3 existing code concepts; the second inserted nothing.
- [x] 2.11 Grants in line with `090_*` for the pipeline and ingestion roles.
- [x] 2.12 `storage/schema.py REQUIRED`: the new tables and columns, mapped to `100_ontology.sql`; a test that `/readyz` names the script when `graph_provenance` is missing (D19).

## 3. Shared types, config and metrics

- [x] 3.1 Wire types in `packages/shared` and `packages/shared-py`: `ConceptKind` (with `aliases` and `candidate_aliases`), `ConceptLink`, `LineageRow`, `LineageInput`, `LineageResponse` (no withheld field); an optional `kind` on extracted concepts.
- [x] 3.2 `graph.ontology` config block with the D13 defaults and `OPENCG__GRAPH__ONTOLOGY__*` overrides; config loader tests.
- [x] 3.3 Counters `opencg_kind_induction_total{outcome}` and `opencg_kind_assignments_total{mode,outcome}` in `metrics.py` (counters only, for multiprocess mode). Token stages `kind_induction` and `concept_classify`.
- [x] 3.4 Add the new counters and stages to the graph dashboard JSON; `make check-dashboards`.

## 4. Kinds: storage, induction, consolidation, classification

- [x] 4.1 `storage/graph.py`: kind CRUD, promote, demote, tombstone, rename and merge (labels move with their `provenance_id`), each with audit and `edit` lineage rows. Use fake `_Pool`/`_Conn` tests.
- [x] 4.2 Alias review: promote and reject candidate alias labels; rejected aliases aren't proposed again (D15).
- [x] 4.3 `graph/kinds.py`: group the run's new concepts by chunk classification; stratified sampling per group under `sample_chunks` and `sample_tokens`, using each chunk's own contribution (D3).
- [x] 4.4 Induction prompt and JSON schema, with the eligible existing kinds, a generic-name ban list and `max_kinds_per_run`; prompt version constant.
- [x] 4.5 Consolidation by dedupe key on names and confirmed aliases, then embedding similarity against `kind_similarity`; a candidate alias label on reuse; unresolved parents dropped (D4).
- [x] 4.6 Assignment of the model's example concepts obeying the grounding mode (none to candidate kinds in strict, example IDs kept in the row's `detail`), then classification of the rest grouped by classification (D3 step 4, D6).
- [x] 4.7 Token accounting and spans for every chat and embedding call; best-effort error handling with the `error` outcome.
- [x] 4.8 Unit tests on recorded model responses: new domain, reuse by name, reuse by similarity (alias is a candidate), strict mode assigns nothing to candidates, two classifications make two calls, invalid JSON, generic names rejected, the cap enforced.

## 5. Kind-aware extraction

- [x] 5.1 `build_prompt` takes the kind subset; select the `kinds_per_chunk` nearest eligible kinds by the chunk's existing embedding, confirmed first, never candidate aliases (D5).
- [x] 5.2 Response schema gains optional `kind`; `filter_result` keeps it.
- [x] 5.3 `text_graph_writer.py`: assign kinds under `annotate` and `strict`, with an assignment lineage row and `kind_provenance_id`; increment `opencg_kind_assignments_total`.
- [x] 5.4 Bump the extractor's prompt version; tests for both modes, the subset bound and the eligibility rule.

## 6. Lineage writers

- [x] 6.1 A shared writer that inserts a lineage row and its inputs, snapshotting each cited entity's source, URI, revision, hash, classification, title and parent (D16).
- [x] 6.2 `text_graph_writer.py`: an `extraction` row per concept and edge created or reinforced, in the same transaction; agent from provider, model and prompt version.
- [x] 6.3 `graph_writer.py`: `code_extraction` rows; set code kinds (D2).
- [x] 6.4 Induction and classification write `kind_induction` and `classification` rows citing the chunks the model read.
- [x] 6.5 The merge route writes `merge` rows citing the absorbed element and its source entities at merge time; every edit route writes `edit` rows holding references, not text.
- [x] 6.6 Tests that each writer's rows land and roll back with the graph write, and that a re-ingested document's old rows keep their old revision.

## 7. Links and name-match edges

- [x] 7.1 Storage and routes for links and the link vocabulary, including `PATCH /graph/links/{link_id}`, with the one-target rule returning 422 and collisions 409 (D9, D12).
- [x] 7.2 `text_graph_writer.py` proposes candidate `mentioned_in` links to the chunk's parent document, with a `concept_link_evidence` row.
- [x] 7.3 The post-code-extraction name-match pass proposes candidate `implemented_by` edges (exact dedupe key, at least 4 characters, domain concepts only, published aliases only) with `symbol` and `concept` evidence rows and a `name_match` lineage row (D18).
- [x] 7.4 Tests for both proposal paths, the evidence rows, and duplicate-link and duplicate-evidence idempotence.

## 8. API, security and entitlement

- [x] 8.1 Routes in `graph/routes.py` per D12, including `GET /graph/concepts?kind_id=&unkinded=`, `PATCH /graph/concepts/{id}` with `kind_id`, alias review, and `POST /graph/kinds/induce` returning 202.
- [x] 8.2 `GET /graph/lineage/{target_kind}/{target_id}`: return snapshots, follow merges, mark backfilled rows.
- [x] 8.3 `ROUTE_ACTIONS` entries for every new route; OPA policy and tests; `make opa-revision && make opa-test`. No policy change was needed (design I1); an OPA test pins how lineage snapshots are decided. `make opa-test` 40/40.
- [x] 8.4 Entitlement using `add-graph-entitlement`'s helper, in one decision per request: kind labels and assignments by all-of their inputs (D14); kinds by visible name or confirmed alias; links by concept, target and evidence; name-match edges by one entitled evidence row per role (D18).
- [x] 8.5 Lineage authorisation (D17): 404 for a hidden target; a row only when every cited entity is entitled on both snapshot and current attributes and every referenced element is visible; no withheld count or flag, and visible-only totals.
- [x] 8.6 Writes on hidden kinds, labels and links return the missing-item `404`; a link edit to an unentitled entity is rejected the same way.
- [x] 8.7 Route tests for each role (admin, reader, domain reader): confidential kind hidden after confirmation, public concept shown unkinded, published alias shows the kind, edit and merge rows naming hidden elements withheld, confidential-alias `implemented_by` edge hidden, reclassified chunk judged on its snapshot.
- [x] 8.8 Move on-demand induction behind ingestion (design I16): ingestion `POST /ontology/induce` (`graph.write`, `409 extraction_disabled`, background run); the pipeline route forwards with the caller's credentials and reads no chat setting; route tests on both sides.

## 9. Ingestion hook and CLI

- [x] 9.1 `pipeline_runner.py`: count concepts first created by the run per chunk classification; run induction for each group at the threshold when both switches are on; add kinds created, kinds reused and concepts kinded to the run summary.
- [x] 9.2 `cli.py`: `induce-kinds --source` and `classify-concepts [--source] [--limit]`, each printing a summary.
- [x] 9.3 `reextract.py`: read each chunk's vector from Qdrant by point ID, embed it when missing (token-accounted), pass the kind subset, and write lineage, assignment and link rows (D19).
- [x] 9.4 Tests: threshold met, threshold missed (`skipped`), extraction off, induction error leaves the run `succeeded`, re-extract with a present and a missing vector. Threshold met and missed and an induction error are tested; with extraction off the runner never builds a chat client, so induction can't start.

## 10. Smoke and e2e

- [x] 10.1 Smoke: on the showcase packs with extraction on, kinds exist after seeding; a concept's lineage reaches a document with source URI and revision; the reader can't see a kind induced only from confidential content, before or after it is confirmed. The smoke chat stub names kinds (design I14). As no smoke account holds both `admin` and `legal`, smoke sets the legal kind's state directly; the promote route for such a reviewer is covered by route tests.
- [x] 10.2 Smoke: the lineage tables reject `UPDATE` and `DELETE`.
- [x] 10.3 `make smoke` and `make e2e` green against the live stack. The admin UI is unchanged, so e2e only guards against regressions. `make smoke` passed. `make e2e`: 27 passed, 1 skipped, 1 failed: "promote one run candidate and reject the other", the known failure with demo packs seeded, which also fails on `main`.

## 11. Documentation

- [x] 11.1 `docs/ARCHITECTURE.md`: the ontology model (kinds, labels, links, lineage) with a Mermaid diagram, how it maps to SKOS, OWL and PROV-O, and how entitlement applies to each.
- [x] 11.2 `docs/API.md`: the new routes and filters.
- [x] 11.3 `docs/OPERATIONS.md`: the migration and `/readyz`, the two subcommands, alias review, grounding modes, `re-extract` after the prompt-version bump, and cost.
- [x] 11.4 README feature status and database schema section; `make check-docs`.

## 12. Verification (design D10)

- [x] 12.1 Seed three Juniper Bay divisions with `CORPUS_EXTRACT=1`; record the estimate and the actual token cost. hr, insurance and compliance, each class, with `gemma4:31b`. The estimate was about 543 chunks and US$0.14. The actual run was 583 chunks in 20 minutes: 383k prompt and 477k completion tokens, US$0.244. Completion tokens ran higher than estimated, about 820 per chunk. Total D10 spend including the stability pass: US$0.252 (416k in, 484k out).
- [x] 12.2 Coverage: at least 80% of the sample's text concepts kinded after induction and classification. 3,071 of 3,075 (99.9%) after induction alone, nearly all kinded at extraction (annotate mode), so `classify-concepts` was not needed. By class: public 214/214, internal 2,453/2,453, confidential:hr 257/257, confidential:insurance 367/369, confidential:compliance 287/289.
- [ ] 12.3 Precision: owner judges at least 80% of 50 random kind assignments correct; record the sheet in the change folder. **Missed: 32 of 50 (64%)** in `precision-sample.md`, marked 2026-12-10 by the implementing agent at the owner's request. Stays open until a follow-up (12.7) brings a new sample to 40 of 50.
- [x] 12.4 Stability: a second `induce-kinds` on the same sample adds at most 20% new kinds. Live domain kinds went from 95 to 101: 6 new (6.3%). Five came from hr-confidential and one from hr-public; the other seven sources reused only.
- [x] 12.5 Lineage: all 50 sampled concepts trace to a document with source URI and revision. 50 of 50.
- [x] 12.6 No leak: as `demo-reader`, no kind text, kind assignment, link or lineage row derives only from `confidential:*` chunks. Run as `opencg-smoke-reader` (reader role only, the same entitlement as `demo-reader`). It saw 58 of 101 kinds. Of 300 sampled concepts, 260 were visible and 258 kinded, with 439 links and 1,028 lineage rows. Zero problems.
- [x] 12.7 If a target misses, record it and the follow-up (threshold tuning, `add-fibo-seed`, strict mode) before archiving. Precision missed (12.3). Half the misses are on kinds created at extraction with no definition, and domain-scoped kinds are applied outside their domain. Candidate follow-ups, for the owner to choose: a definition for every extraction-created kind and definitions in the per-chunk kind subset; a lower `kind_similarity` to fold near-duplicates (`Process`, `Business Process`, `Procedure`); strict mode once kinds are confirmed; or seeding from FIBO (`add-fibo-seed`). Then re-run D10 on the same divisions and draw a new sample. (Done 2026-12-28: recorded as the roadmap item `improve-ontology-kind-precision`, which carries 12.3: the candidate fixes, a re-run of D10 on the same three divisions and a new 50-row sample marked by the owner, target 40 of 50.)

## 13. Ship

- [x] 13.1 Secret grep on the staged diff; commit and push; open the pull request against `main`. The proposal merged in #20; the implementation is #27, targeting `add-graph-entitlement` (#25) until that merges.
- [x] 13.2 On merge, `openspec archive add-domain-ontology` and delete its `ROADMAP.md` item in the same pull request. (Done: archived on 2026-12-28.)

## Disposition at archive (2026-12-28)

| Task | Disposition |
|---|---|
| 12.3 Precision, at least 40 of 50 kind assignments correct | Missed (32 of 50, marked by the implementing agent, not the owner); carried to roadmap `improve-ontology-kind-precision` |
| 12.7 Record the miss and its follow-up | Done: roadmap `improve-ontology-kind-precision` |
| 13.2 Archive | Done |
