## 1. Roadmap and approval

- [x] 1.1 Add the `add-entity-descriptions` item to the Now band of `ROADMAP.md` with Status `proposed` and Owner `emphilip`; extend `add-document-links`' Scope with the "Related documents" sentence; `make check-roadmap` passes
- [x] 1.2 Owner approves the proposal; set the item to `in-progress` Approved 2026-12-11 (owner: "approved on all"); each open question in design.md takes the default the design states.
- [x] 1.3 Check `openspec list` and the open pull requests for `redesign-admin-data-pages` (PR #36) and `improve-retrieval-basics`; rebase on whichever has landed and re-check the file overlaps named in design.md (2026-12-11: neither had landed on this branch's base; re-check before merge) (Overtaken: the change merged as #37 into `development`; `redesign-admin-data-pages` (#36) has not landed, so the file-overlap check moves to #36 when it rebases.)

## 2. Schema

- [x] 2.1 Add `infra/postgres/init/096_entity_description.sql` (`ALTER TABLE opencg.entity ADD COLUMN IF NOT EXISTS description TEXT`), with the re-runnable header comment used by `080_retrieval_fts.sql`
- [x] 2.2 Add `("opencg", "entity", "description") → "096_entity_description.sql"` to `storage/schema.py` `REQUIRED`; extend the readiness unit tests for the pipeline and ingestion
- [x] 2.3 Apply the script twice to a scratch volume and confirm both runs succeed Done 2026-12-11 on a fresh scratch volume: `/readyz` was 503 naming the missing column and table, both `make db-apply` runs succeeded, then `/readyz` 200.

## 3. Description and front-matter rules (ingestion)

- [x] 3.1 `markdown.py`: a `parse_front_matter(text) -> dict | None` using `yaml.BaseLoader`, and make `document_title()` use it; the existing title tests (including CRLF and the impossible date) pass unchanged
- [x] 3.2 New `describe.py`: `describe(text, path, *, front_matter) -> (description, source)` implementing precedence (D2), the prose-paragraph rule (D3), the code and comment rule (D4) and the plain-text clip (D5)
- [x] 3.3 `describe.py`: `front_matter_fields(meta) -> (front_matter, owner)` with the whitelist, value caps, 4 KB cap and the excluded keys (D7, D8)
- [x] 3.4 Unit tests for every scenario in `specs/ingestion/spec.md`: summary over description, the demo-pack label block, short and structural paragraphs, unparseable front matter, Python docstrings (module and single symbol), a licence header, the sentence clip and the ellipsis cut, inline Markdown, unknown and nested keys, the size cap, `classification` excluded
- [x] 3.5 Fixture tests on three real shapes copied into `tests/fixtures/`: one corpus document, one demo-pack document, the smoke Python file

## 4. Ingestion wiring

- [x] 4.1 `connectors/git.py`: `GitDocument` gains `description`, `owner` and `metadata.front_matter` / `description_source`, independent of the `document_profile` switch
- [x] 4.2 `pipeline_runner.py`: pass `description` and `owner` to `insert_entity` for documents and chunks; derive each chunk's description from its own text; leave `front_matter` out of chunk metadata
- [x] 4.3 Wrap derivation per entity so an exception gives a null description, no front matter and a warning log (D15); test with a raising stub
- [x] 4.4 Test that the embedded text, the Qdrant payload and `content_hash` for a document with front matter are byte-for-byte unchanged (D14)

## 5. Catalogue store and API (pipeline, shared)

- [x] 5.1 `storage/catalog.py`: `insert_entity` writes and upserts `description` and `owner`; `list_entities` selects `description`, `owner` and `metadata->'front_matter'->>'doc_type' AS doc_type`; `get_entity_with_lineage` selects `description` and `owner`, and lineage parent and children select `description`
- [x] 5.2 Fake `_Pool` / `_Conn` tests (the `test_catalog.py` pattern) asserting the SQL and bound arguments for insert, list and detail
- [x] 5.3 `opencg_shared/types.py`: `EntityListItem` gains `description`, `owner`, `doc_type`; `EntityRef` gains `description`; all optional
- [x] 5.4 `packages/shared/src`: the same fields on `EntityListItem` and `EntityRef`, optional; wire-type tests in both languages (TypeScript: `entity-wire.test.ts`, a compile-time check that the old and new shapes both satisfy the types; Python: the route tests validate both shapes through `EntityListItem`)
- [x] 5.5 `admin_routes.py` tests: an allowed entity returns the fields; a denied entity is a 404 and is not listed (existing entitlement path, now with a description present)

## 6. Backfill

- [x] 6.1 `cli.py`: `backfill-descriptions [--dry-run] [--batch-size 500]`, keyset batches by `entity_id`, tombstoned rows included, chunk owner from the parent row, `UPDATE` only when values differ, other columns and metadata keys untouched, counts by source printed
- [x] 6.2 Refuse to run, naming `096_entity_description.sql`, when the column is missing
- [x] 6.3 `Makefile`: `backfill-descriptions` target (with `DRY_RUN=1`), run in the ingestion container like `ingest-git`, and listed in `.PHONY`
- [x] 6.4 Fake `_Pool` / `_Conn` tests: a first pass updates changed rows only, a second pass updates none, `--dry-run` writes nothing, the missing-column error

## 7. Minimal admin UI

- [x] 7.1 `EntityRow`: muted, truncated description line under the title with a tooltip; nothing extra when null
- [x] 7.2 `EntityDetail`: Description, Document type and Owner rows above the metadata; descriptions under lineage parent and children
- [x] 7.3 Stories with and without a description for both components; unit tests for both states
- [x] 7.4 If `redesign-admin-data-pages` has replaced these components before this lands, drop 7.1–7.3 and confirm the redesigned pages read the new fields instead (checked 2026-12-11: #36 has not landed, `EntityRow` and `EntityDetail` are still today's components, so 7.1–7.3 are implemented here; whichever lands second rebases)

## 7b. Editable descriptions

- [x] 7b.1 `096_entity_description.sql`: `opencg.entity_edit_log` with its append-only trigger; schema `REQUIRED` entry; a test that `UPDATE` and `DELETE` fail (a static unit test on the script, and a smoke block in `tests/smoke/run.sh` that tries `UPDATE`, `DELETE` and `TRUNCATE` after an `INSERT` in a rolled-back transaction; the smoke block runs with 8.4)
- [x] 7b.2 Ingestion and backfill store `metadata.description_derived` always, and leave `description` alone when `description_source = 'edited'`; tests for both paths
- [x] 7b.3 `storage/catalog.py`: `edit_description(tenant, entity_id, text | None, principal, correlation_id)` updating the row and inserting the log row in one transaction; upsert keeps edited descriptions; fake `_Pool` / `_Conn` tests. While a description is edited, `metadata.description_derived_source` keeps the rule's source so a reset can restore it without ingestion code in the pipeline
- [x] 7b.4 `admin_routes.py`: `PATCH /entities/{entity_id}` with validation (D16), entitlement 404, tombstoned 409; `security.py` `ROUTE_ACTIONS` entry `entity.edit`; route tests for every scenario in `specs/retrieval-pipeline/spec.md`. `entity.edit` is also in `STATE_CHANGING`, so the allow row in `access_audit_log` is written in the edit's transaction, like a tombstone
- [x] 7b.5 `infra/opa/data/opencg.json`: `entity.edit` for `admin`; `admin_test.rego` cases; `make opa-revision && make opa-test`
- [x] 7b.6 Admin UI: proxy route under `src/app/api/proxy/entities/[id]`, `DescriptionEditor` component with stories (view, editing, edited with derived text, error) and tests; wired into `EntityDetail` for admins. `adminWrite()` from `surface-admin-write-errors` is not on this branch, so the save uses the existing write pattern (`fetch` to the proxy route, `checkProxyAuth` for 401/403, the pipeline's error message shown in the editor); switch to `adminWrite()` when that change lands. The proxy route is `PATCH` in `src/app/api/proxy/entities/[id]/route.ts`, passing the pipeline's status and body through; Edit is offered when the session has the `admin` role (always in `none` mode, where the pipeline's stub identity decides)
- [x] 7b.7 e2e: an admin edits and resets a description; a reader sees no Edit button (written in `e2e/entities.spec.ts` and `e2e/auth.spec.ts`; not run here, it needs the live stack: runs with `make e2e` in 8.4)

## 8. Verification on the live stack

- [x] 8.1 Apply `096_entity_description.sql` with `make db-apply`, confirm `/readyz` goes from 503 to 200, run `make backfill-descriptions DRY_RUN=1`, then `make backfill-descriptions`, then again (0 rows changed) Done 2026-12-11 on the local stack holding the Juniper Bay corpus and demo packs (7,655 entities): `/readyz` 503 then 200. Dry run: would change 7,655 (front_matter 1,543, first_paragraph 4,680, docstring 1,014, null 418). Real run: changed 7,655 in 6 s. Second run: changed 0 in 3 s.
- [x] 8.2 Record the judging SQL from design.md in the pull request: corpus front-matter coverage at least 95%, all 32 demo-pack documents from `first_paragraph`, corpus chunk coverage at least 85%, no description over 300 characters or with a newline, no forbidden `front_matter` keys, no chunk `front_matter`, and `content_hash`, `updated_at`, `body`, `title`, `classification` unchanged against a pre-backfill snapshot Results 2026-12-11, same stack (to copy into the pull request): live corpus parents 1,524, all `front_matter` (100%), and all 1,524 equal to their file's front-matter `summary`; demo-pack parents 32 of 32 `first_paragraph`, none starting `Owner:`; corpus chunks 3,868 of 4,275 have a description (90.5%); no description over 300 characters (longest 300) or with a newline; 0 rows with a forbidden `front_matter` key and 0 chunks with `front_matter`; a snapshot of `content_hash`, `updated_at`, `body`, `title` and `classification` for all 7,660 rows was identical before and after the backfill.
- [x] 8.3 Smoke: assert the smoke Markdown and Python fixtures have a non-null description through `GET /entities/{id}`, and that the confidential fixture's detail is a 404 for the reader identity Added 2026-12-11 to `tests/smoke/run.sh`: both fixtures' parents return a one-line description of at most 300 characters; in oidc mode `opencg-smoke-reader` gets 404 for the `confidential:legal` copy's README and 200 for the internal one.
- [x] 8.4 `make smoke` and `make e2e` pass; `make test`, `make lint` and `make typecheck` pass Run 2026-12-11 on a fresh-volume stack, oidc mode: smoke passed (37 checks), e2e 25 passed, 1 skipped (the none-mode banner test); `make ci-static` passed.

## 9. Documentation

- [x] 9.1 `docs/API.md`: the `description`, `owner` and `doc_type` fields on the entity routes, `description` on lineage entries, and `PATCH /entities/{id}` with the `entity.edit` action
- [x] 9.2 `docs/ARCHITECTURE.md`: the `description` column and the `owner` meaning in the `opencg.entity` table; add `096_entity_description` to the init script list; `metadata.front_matter` and `description_source` in the metadata notes
- [x] 9.3 `docs/OPERATIONS.md`: applying `096_entity_description.sql` to an existing volume, running and re-running the backfill, and rerunning it after an upgrade that changes the rule
- [x] 9.4 `make check-docs` passes

## 10. Ship

- [ ] 10.1 `openspec validate add-entity-descriptions --strict` and `make check-roadmap` pass; commit and push; pull request with green `static`, `stack`, `observability` and `dependency-review` checks and one approving review
- [x] 10.2 `openspec archive add-entity-descriptions` and delete its `ROADMAP.md` item in the same pull request (Done: archived on 2026-12-13.)

## Disposition at archive (2026-12-13)

| Task | Disposition |
|---|---|
| 1.3 Rebase check | Overtaken: the overlap check moves to #36 |
| 10.1 Pull request with green checks | Merged as #37 with `static` and `dependency-review` green. Carried to roadmap `run-live-stack-checks`: `stack` and `observability` are skipped on pull requests into `development` |
| 10.2 Archive | Done |
