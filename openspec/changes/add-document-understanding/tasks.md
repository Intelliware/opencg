## 1. Roadmap and approval

- [x] 1.1 Add `add-document-understanding` to the Now band of `ROADMAP.md` after `add-entity-descriptions`, Status `proposed`, Owner `emphilip`, Size M, Depends on `add-entity-descriptions`; add the quality score to `add-usage-feedback`'s Scope; `make check-roadmap` passes
- [x] 1.2 Owner approves the proposal; set the item to `in-progress` Approved 2026-12-11 (owner: "approved on all"); each open question in design.md takes the default the design states.
- [x] 1.3 Measure body sizes of live parent documents on the dev stack (SQL in the PR); set `max_input_tokens` from the share covered whole, and record it in design D2 Measured 2026-12-11 on the local stack holding the Juniper Bay corpus and demo packs: 1,612 live parents, median 3,715 characters, 95th percentile 6,758, longest 8,513 (about 2,130 tokens). All are covered whole, so the default stays 6,000; recorded in D2.
- [ ] 1.4 Rebase onto `add-entity-descriptions` once it has merged; check the file overlaps with `redesign-admin-data-pages` (#36) and `redesign-admin-graph-and-vectors` (#35) Rebased onto the `add-entity-descriptions` branch (2026-12-11), which hasn't merged yet; redo after it merges.

## 2. Schema

- [x] 2.1 `infra/postgres/init/097_document_understanding.sql` as in design D6, with the append-only trigger and the re-runnable header `created_at` defaults to `clock_timestamp()` rather than `now()`, so a principal's "latest" rating is well ordered even within one transaction. A failed attempt adds `last_error` and `last_error_at` to `understanding_meta` (the text is left alone), which the UI uses for D9's "with the reason when the last attempt failed".
- [x] 2.2 `storage/schema.py` `REQUIRED`: `entity.understanding` and `understanding_rating`; readiness tests in both services
- [x] 2.3 Apply twice to a scratch volume; test that `UPDATE` and `DELETE` on the rating table fail and score 6 is rejected Written into the smoke suite (097 applied twice; `UPDATE`, `DELETE`, `TRUNCATE` and score 6 refused) plus static checks in `test_schema.py`. Run 2026-12-11 on a scratch volume: `/readyz` 503 naming the missing column and table, `make db-apply SQL=097_document_understanding.sql` twice without error, `/readyz` 200; the smoke then refused `UPDATE`, `DELETE`, `TRUNCATE` and score 6.

## 3. Generation (ingestion)

- [x] 3.1 `opencg_shared/config.py` and `opencg.yaml`: `ingestion.understanding` (D10), `max_words` capped at 100; config tests
- [x] 3.2 New `understand.py`: prompt `understanding-v1` (D2), input assembly and truncation, the call with `response_schema` and temperature 0, the word limit (D3)
- [x] 3.3 Span, `record_stage_tokens(stage="understand")`, `opencg_understanding_errors_total{reason}` in `metrics.py` (counter), warning logs (D5)
- [x] 3.4 `pipeline_runner.py`: call once per parent document after its chunks, sharing the extractor's rate limiter; skip rule (D4); run summary counts Deviation: there is no extractor rate limiter to share (`providers.extraction.chat_qps` is reserved and unread), so the understanding call is unbounded like the extractor's. The chat client is now built when either extraction or understandings are on; each keeps its own switch.
- [x] 3.5 Unit tests: every scenario in `specs/ingestion/spec.md`, with a stub chat client (timeout, provider error, bad JSON, too short, too long with and without a usable sentence end, truncation flag, skip rule, switch off, no chat endpoint)

## 4. Backfill

- [x] 4.1 `cli.py`: `backfill-understanding` with `--limit`, `--force`, `--dry-run`, `--batch-size`; keyset batches; per-batch progress with tokens and cost; missing-column refusal
- [x] 4.2 `Makefile`: `backfill-understanding` target (`LIMIT=`, `FORCE=1`, `DRY_RUN=1`) in the ingestion container, in `.PHONY`
- [x] 4.3 Fake `_Pool` / `_Conn` tests: resume after interruption, second run makes no call, dry run makes no call

## 5. Ratings and score (pipeline, policy, shared)

- [x] 5.1 `storage/catalog.py`: `rate_understanding()` inserting the rating and recomputing the score under a row lock in one transaction (D7); the ingest write resets and recomputes on a new hash; fake `_Pool` / `_Conn` tests including the "rating replaced" and "regeneration" scenarios
- [x] 5.2 `admin_routes.py`: `POST /entities/{entity_id}/understanding/rating` with validation and the 404 and 409 cases; new detail and list fields; `sort=quality` and `quality_max`; `opencg_understanding_ratings_total`
- [x] 5.3 `security.py` `ROUTE_ACTIONS` entry `entity.rate`; `infra/opa/data/opencg.json` grants it to `reader` and `admin`; `admin_test.rego` cases; `make opa-revision && make opa-test`
- [x] 5.4 Wire types in `opencg_shared/types.py` and `packages/shared/src`, optional fields; tests in both languages
- [x] 5.5 Route tests for every scenario in `specs/retrieval-pipeline/spec.md`

## 6. Admin UI

- [x] 6.1 `UnderstandingCard` and `RatingControl` in `src/components/` with the stories in the spec and unit tests; axe passes in Storybook Plus `QualityBadge`. Storybook has no axe addon in this repo (adding one is a dependency change), so accessibility is covered by role and label assertions in the unit tests: a fieldset with a legend, labelled radios, a labelled comment.
- [x] 6.2 Proxy route for the rating; `EntityDetail` shows the card for documents only `adminWrite()` (`surface-admin-write-errors`) isn't on this branch, so the rating writes the way `DescriptionEditor` does: `fetch` to the proxy, `checkProxyAuth`, and the pipeline's message on failure. Switch to `adminWrite()` when it lands.
- [x] 6.3 `EntityRow` quality badge; the Quality sort on `/entities`
- [ ] 6.4 Concept panel source documents: description and quality badge on each, the card and control on the first. If #35 hasn't landed, add this task to it instead and note it here Not done: the concept panel doesn't exist on this branch. #35 picks it up, using `UnderstandingCard`, `RatingControl` and `QualityBadge` from here.
- [ ] 6.5 e2e: a reader rates from the entity page and from the concept panel; the score updates; a keyboard-only rating Written, not run: rating from the entity page with the score updating (`entities.spec.ts`), a keyboard-only rating by the reader bob (`auth.spec.ts`) and the Quality sort. The concept-panel rating goes with 6.4 to #35. Run 2026-12-11 (fresh-volume stack, oidc): all pass after the rating tests were changed to click the star label rather than force-check the visually hidden radio, which never changed the score. Left open for the concept-panel part.

## 7. Verification on the live stack

- [ ] 7.1 Apply the script, confirm `/readyz` 503 then 200; `make backfill-understanding DRY_RUN=1`, then the backfill, then again (0 calls) Partly done 2026-12-11 on the local corpus stack: `/readyz` 503 then 200 after `make db-apply`; dry run read 1,612, would call 1,612, estimated 1,539,894 input tokens. The full backfill isn't run yet (it is a paid run over the corpus); a `LIMIT=20` run generated 20 with `gemma4:31b`. The stack's `.env` names `gemma3:4b`, which Ollama Cloud retired on 2026-07-15 (`410 Gone`, all 20 failed), so that run overrode the model to the project default.
- [ ] 7.2 Record the judging SQL from design.md in the PR: coverage at least 98%, no understanding over 100 words or with a newline, failures by reason, token totals matching `opencg_tokens_total{stage="understand"}` Partial, from the `LIMIT=20` run (coverage waits for the full backfill): 20 generated, 0 failed; longest 95 words, mean 83; none with a newline, clipped or input-truncated; reported 17,713 tokens in and 2,361 out ($0.0034), equal to `opencg_tokens_total{stage="understand"}` on the ingestion service.
- [ ] 7.3 Owner's hand review of 30 understandings with the rating control (mean at least 3.5), recorded in the PR
- [x] 7.4 Smoke: a reader rates an internal fixture; the confidential fixture's rating route is a 404 for the reader identity Written into `tests/smoke/run.sh` (oidc mode), with understanding coverage on the fixture; the chat stub answers the understanding prompt. Run 2026-12-11 (fresh-volume stack, oidc): understandings on 2 of 2 documents and none on chunks; the reader rated an internal document 4; the `confidential:legal` copy was a 404 with nothing stored.
- [x] 7.5 `make smoke`, `make e2e`, `make test`, `make lint`, `make typecheck` pass Run 2026-12-11 on a fresh-volume stack, oidc mode: smoke passed (40 checks), e2e 28 passed and 1 skipped (the none-mode banner test), `make ci-static` passed.

## 8. Documentation

- [x] 8.1 `docs/API.md`: the rating route and `entity.rate`, the new fields, `sort=quality` and `quality_max`
- [x] 8.2 `docs/ARCHITECTURE.md`: the columns and table, the `097_` script, the `understand` stage
- [x] 8.3 `docs/OPERATIONS.md`: applying the script, the backfill and its cost, what is sent to the chat provider, turning it off; the new metrics
- [x] 8.4 README feature status; `make check-docs` passes

## 9. Ship

- [ ] 9.1 `openspec validate add-document-understanding --strict` and `make check-roadmap` pass; PR with green `static`, `stack`, `observability` and `dependency-review` and one approving review
- [ ] 9.2 `openspec archive add-document-understanding` and delete its `ROADMAP.md` item in the same PR
