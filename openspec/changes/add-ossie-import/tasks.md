## 1. Prerequisites and approval

- [x] 1.1 Build on `add-domain-ontology` (#27), itself on `add-graph-entitlement` (#25); this change can't merge before both.
- [x] 1.2 Set the roadmap item to `in-progress` once the proposal is approved.

## 2. Schema (`infra/postgres/init/110_ossie_import.sql`)

- [x] 2.1 Add `references` (inverse `referenced_by`) to `relationship_vocab` and create its AGE edge label (D6, D12).
- [x] 2.2 Widen the checks: `graph_provenance.activity` with `import`, `concept_link.origin` with `import`, `concept_kind.origin` and `kind_label.origin` with `ossie` (D7, D8, D10).
- [x] 2.3 One transaction, re-runnable (`IF NOT EXISTS`, `ON CONFLICT DO NOTHING`, drop-and-add for the checks).
- [x] 2.4 `storage/schema.py`: `REQUIRED_CHECKS` with `graph_provenance_activity_check` needing `'import'`, mapped to the script; `missing_schema` reports it only when `graph_provenance` exists; tests for the message (D12).

## 3. Shared types, policy and metrics

- [x] 3.1 `OssieImportResult` in `packages/shared` and `packages/shared-py`; `ossie` in `KindOrigin`, `import` in the link origin and in `LineageActivity`; `import` in `graph/lineage.py` `ACTIVITIES` (D10, D11).
- [x] 3.2 Counter `opencg_ossie_imports_total{outcome}` in `metrics.py` (D13).
- [x] 3.3 `graph.import` (admin) in `infra/opa/data/opencg.json`; policy tests that admin is allowed and reader denied; `make opa-revision && make opa-test` (D11).
- [x] 3.4 `security.py`: the route's `ROUTE_ACTIONS` entry and `graph.import` in `STATE_CHANGING`.

## 4. Parse, validate and map (`graph/ossie.py`)

- [x] 4.1 Safe YAML loading with aliases refused; size and element limits; declare `pyyaml` in `services/pipeline/pyproject.toml` (D11).
- [x] 4.2 Version handling: `0.1.1` with exactly one model, `0.3.0.dev0` flat, anything else `unsupported_version` (D1).
- [x] 4.3 Structural validation with paths: names and sources are strings, datasets non-empty and unique, relationships name declared datasets with column lists of equal length, metrics have an expression, cardinality is known, no two elements map to one concept name (D2, D6).
- [x] 4.4 The mapping to planned concepts, edges and links: names, descriptions, aliases from display names and synonyms, kinds, `defined_in`, `references` by cardinality, `uses` by resolved references in the primary expression (D2, D6).
- [x] 4.5 Unit tests on hand-written fixture documents for both versions: the mapping, the direction rule, expression references, every validation error, aliases refused, the limits.
- [x] 4.6 Code review round 1: validate each metric's primary expression; resolve `dataset.field` in any metric; ignore comments and function names; ignore `0.1.1` dataset metrics; deep nesting and unconstructable scalars are `422`; tests for each.
- [x] 4.7 Code review round 2: a single linear scan that skips quoted qualifiers and bare SQL keywords; refuse NUL and unpaired surrogates in names, text, the document and `source_revision`; tests for each.

## 5. The writer (`storage/ossie.py`)

- [x] 5.1 One transaction, in this order: an advisory lock on the tenant (5.8); re-read the entity, tombstoned or not, and answer `409` when its classification isn't the one checked; the unchanged test, returning before anything is written (the guard then writes the allow row); insert the pending access-audit row; upsert the entity (D3, D4, D9, D10).
- [x] 5.2 Clear the entity's contribution, noting what it contributed before (D9).
- [x] 5.3 Ossie kinds on first use, found by their fixed ids (a renamed kind is used, a tombstoned one neither used nor recreated); kind assignment only to unkinded or Ossie-kinded concepts; no kind from a clashing kind of another origin, and no parent when `Semantic model` is unavailable (D7).
- [x] 5.4 Concepts and edges by the state rules: insert confirmed, promote candidates, skip tombstoned, skip deprecated types and edges touching skipped concepts; AGE reflection (D5, D6).
- [x] 5.5 Sources and evidence bound to the entity's revision; `defined_in` links with evidence, keeping a manual link's origin, promoting a candidate and skipping a tombstoned one (D3, D8).
- [x] 5.6 Audit rows (created, promoted, re-recorded, removed) and `import` lineage rows; clear the Ossie kind of a removed concept when this model assigned it; `entity_graph_state` with writer `ossie` (D9, D10).
- [x] 5.7 Fake `_Pool`/`_Conn` tests: first import, unchanged re-import writes nothing, changed re-import removes and reports, candidate promotion, tombstoned skip, kept owner kind, kind clash, link and evidence binding, lineage and audit rows, the conflict, rollback on failure.
- [x] 5.8 Code review round 1: one import lock per tenant; collision-safe ids when an owner's edit holds an element's deterministic id; a kind is the importer's to replace only when an `import` lineage row assigned it, and a removed concept's import kind is cleared even when the kind was tombstoned; tests for each.
- [x] 5.9 Code review round 2: lock the concepts the import may touch in id order before deleting sources; lock removed rows; replace only this model's own import kind (by lineage, so a kind merge is respected) and clear a removed concept's kind only when this model's import set it; refuse a conflicting `references` type in `110_ossie_import.sql`; tests, and a rollback test with the pending access-audit row.

## 6. Keep the Ossie kinds out of the text paths (`graph/kinds.py`)

- [x] 6.1 `KindCatalogue._domain()` leaves out `origin = ossie`; the four names go in a `RESERVED_KIND_NAMES` set that `is_generic` checks, leaving the induction prompt unchanged; the contribution query skips entities last written by the Ossie importer (D7).
- [x] 6.2 Tests: the prompt subset and matching ignore Ossie kinds; an extracted kind named "Semantic metric" is rejected; the contribution query skips the Ossie writer.
- [x] 6.3 Keep `references` out of the text extractor's vocabulary (`IMPORT_ONLY_TYPES` in `services/ingestion/src/opencg_ingestion/text_graph_writer.py`), with a test.
- [x] 6.4 `create_kind`'s name fallback never answers a code or Ossie kind to induction or extraction (a renamed writer kind), and a writer kind's current name is refused before any lineage row is written; tests.

## 7. The route (`graph/ossie_routes.py`)

- [x] 7.1 `POST /graph/import/ossie`: body model, `413`, `422`, `400 invalid_classification`, the one entitlement call over both candidates, the deny row and `403`, `409`, the result; registered in `app.py` (D4, D11).
- [x] 7.2 Counter, stage histogram and span (D13).
- [x] 7.3 Route tests with the fake stores: success, unchanged, unentitled level, unentitled existing model and unentitled tombstoned model (same body, deny rows), missing classification, invalid classification, oversized document, policy unavailable (`503`); the route-coverage test passes.
- [x] 7.4 An entitlement test: a model imported as `confidential:legal` is invisible to a reader through the concept, list, link and lineage routes, and a joined concept shows each caller only its entitled sources.
- [x] 7.5 Code review round 2: the route validates its body itself, so malformed bodies count as `rejected`; parsing runs off the event loop; a blank `source_revision` and an over-long `display_name` are `422`; the smoke check compares the model's own rows, finds the allow row by correlation id, checks the dataset's kind and cleans up on failure.
- [x] 7.6 Code review round 3: delete and count only the importer's own evidence (name-match evidence survives); lock the entity `FOR NO KEY UPDATE`; skip comments between a name and its call or qualifier; parse the body in the handler so malformed JSON counts; `413` for a body too large to index; the readiness check matches its table; the smoke fixture has a relationship and checks its edge, evidence and AGE label; the operations command takes the classification; an edge or link on a tombstoned concept is skipped, not reported as removed; tests for each.

## 8. Docs

- [x] 8.1 `docs/API.md`: the route, its body, responses and errors.
- [x] 8.2 `docs/ARCHITECTURE.md`: the Ossie mapping and why imported terms follow the model's classification.
- [x] 8.3 `docs/OPERATIONS.md`: applying `110_ossie_import.sql`, importing a model with `curl`, re-importing, and granting `graph.import`.
- [x] 8.4 README status list (with the date) and the CHANGELOG entry; `make check-docs`.

## 9. Checks

- [x] 9.1 Offline: `make lint typecheck test-pipeline test-ingestion test-shared opa-test check-agent-guides check-docs check-dashboards check-roadmap` and `openspec validate add-ossie-import --strict`.
- [ ] 9.2 Live stack: `make db-apply SQL=110_ossie_import.sql` twice, then `/readyz` is `200`.
- [ ] 9.3 Live stack: import a fixture model as `internal` as the smoke admin, re-import it (`unchanged`), and read an imported concept and its lineage as the admin and as the reader-only service account `opencg-smoke-reader`. Then try `confidential:legal` as the smoke admin (`403 not_entitled`: it lacks `legal`). Then create a dev key holding both roles (`make api-key NAME=ossie-legal ROLES=admin,legal`), add its entry to the file `OPENCG__AUTH__API_KEYS_FILE` names (set it if it isn't) and restart `pipeline`, since the file is read at start-up; import a second fixture as `confidential:legal` with it, and confirm `opencg-smoke-reader` sees none of it.
- [ ] 9.4 Live stack: `make smoke` and `make e2e` pass.

## 10. Archive

- [ ] 10.1 After #25 and #27 are archived, `openspec archive add-ossie-import` and delete the item from `ROADMAP.md` in the same pull request.
