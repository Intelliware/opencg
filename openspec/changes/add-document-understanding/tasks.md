## 1. Roadmap and approval

- [x] 1.1 Add `add-document-understanding` to the Now band of `ROADMAP.md` after `add-entity-descriptions`, Status `proposed`, Owner `emphilip`, Size M, Depends on `add-entity-descriptions`; add the quality score to `add-usage-feedback`'s Scope; `make check-roadmap` passes
- [x] 1.2 Owner approves the proposal; set the item to `in-progress` Approved 2026-12-11 (owner: "approved on all"); each open question in design.md takes the default the design states.
- [ ] 1.3 Measure body sizes of live parent documents on the dev stack (SQL in the PR); set `max_input_tokens` from the share covered whole, and record it in design D2
- [ ] 1.4 Rebase onto `add-entity-descriptions` once it has merged; check the file overlaps with `redesign-admin-data-pages` (#36) and `redesign-admin-graph-and-vectors` (#35)

## 2. Schema

- [ ] 2.1 `infra/postgres/init/097_document_understanding.sql` as in design D6, with the append-only trigger and the re-runnable header
- [ ] 2.2 `storage/schema.py` `REQUIRED`: `entity.understanding` and `understanding_rating`; readiness tests in both services
- [ ] 2.3 Apply twice to a scratch volume; test that `UPDATE` and `DELETE` on the rating table fail and score 6 is rejected

## 3. Generation (ingestion)

- [ ] 3.1 `opencg_shared/config.py` and `opencg.yaml`: `ingestion.understanding` (D10), `max_words` capped at 100; config tests
- [ ] 3.2 New `understand.py`: prompt `understanding-v1` (D2), input assembly and truncation, the call with `response_schema` and temperature 0, the word limit (D3)
- [ ] 3.3 Span, `record_stage_tokens(stage="understand")`, `opencg_understanding_errors_total{reason}` in `metrics.py` (counter), warning logs (D5)
- [ ] 3.4 `pipeline_runner.py`: call once per parent document after its chunks, sharing the extractor's rate limiter; skip rule (D4); run summary counts
- [ ] 3.5 Unit tests: every scenario in `specs/ingestion/spec.md`, with a stub chat client (timeout, provider error, bad JSON, too short, too long with and without a usable sentence end, truncation flag, skip rule, switch off, no chat endpoint)

## 4. Backfill

- [ ] 4.1 `cli.py`: `backfill-understanding` with `--limit`, `--force`, `--dry-run`, `--batch-size`; keyset batches; per-batch progress with tokens and cost; missing-column refusal
- [ ] 4.2 `Makefile`: `backfill-understanding` target (`LIMIT=`, `FORCE=1`, `DRY_RUN=1`) in the ingestion container, in `.PHONY`
- [ ] 4.3 Fake `_Pool` / `_Conn` tests: resume after interruption, second run makes no call, dry run makes no call

## 5. Ratings and score (pipeline, policy, shared)

- [ ] 5.1 `storage/catalog.py`: `rate_understanding()` inserting the rating and recomputing the score under a row lock in one transaction (D7); the ingest write resets and recomputes on a new hash; fake `_Pool` / `_Conn` tests including the "rating replaced" and "regeneration" scenarios
- [ ] 5.2 `admin_routes.py`: `POST /entities/{entity_id}/understanding/rating` with validation and the 404 and 409 cases; new detail and list fields; `sort=quality` and `quality_max`; `opencg_understanding_ratings_total`
- [ ] 5.3 `security.py` `ROUTE_ACTIONS` entry `entity.rate`; `infra/opa/data/opencg.json` grants it to `reader` and `admin`; `admin_test.rego` cases; `make opa-revision && make opa-test`
- [ ] 5.4 Wire types in `opencg_shared/types.py` and `packages/shared/src`, optional fields; tests in both languages
- [ ] 5.5 Route tests for every scenario in `specs/retrieval-pipeline/spec.md`

## 6. Admin UI

- [ ] 6.1 `UnderstandingCard` and `RatingControl` in `src/components/` with the stories in the spec and unit tests; axe passes in Storybook
- [ ] 6.2 Proxy route for the rating; `EntityDetail` shows the card for documents only
- [ ] 6.3 `EntityRow` quality badge; the Quality sort on `/entities`
- [ ] 6.4 Concept panel source documents: description and quality badge on each, the card and control on the first. If #35 hasn't landed, add this task to it instead and note it here
- [ ] 6.5 e2e: a reader rates from the entity page and from the concept panel; the score updates; a keyboard-only rating

## 7. Verification on the live stack

- [ ] 7.1 Apply the script, confirm `/readyz` 503 then 200; `make backfill-understanding DRY_RUN=1`, then the backfill, then again (0 calls)
- [ ] 7.2 Record the judging SQL from design.md in the PR: coverage at least 98%, no understanding over 100 words or with a newline, failures by reason, token totals matching `opencg_tokens_total{stage="understand"}`
- [ ] 7.3 Owner's hand review of 30 understandings with the rating control (mean at least 3.5), recorded in the PR
- [ ] 7.4 Smoke: a reader rates an internal fixture; the confidential fixture's rating route is a 404 for the reader identity
- [ ] 7.5 `make smoke`, `make e2e`, `make test`, `make lint`, `make typecheck` pass

## 8. Documentation

- [ ] 8.1 `docs/API.md`: the rating route and `entity.rate`, the new fields, `sort=quality` and `quality_max`
- [ ] 8.2 `docs/ARCHITECTURE.md`: the columns and table, the `097_` script, the `understand` stage
- [ ] 8.3 `docs/OPERATIONS.md`: applying the script, the backfill and its cost, what is sent to the chat provider, turning it off; the new metrics
- [ ] 8.4 README feature status; `make check-docs` passes

## 9. Ship

- [ ] 9.1 `openspec validate add-document-understanding --strict` and `make check-roadmap` pass; PR with green `static`, `stack`, `observability` and `dependency-review` and one approving review
- [ ] 9.2 `openspec archive add-document-understanding` and delete its `ROADMAP.md` item in the same PR
