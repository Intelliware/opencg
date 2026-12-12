## 0. Roadmap

- [x] 0.1 Set `improve-retrieval-basics` in `ROADMAP.md` to `proposed`, with Owner, and edit its Scope: one evaluation-set keep decision with per-fix development-slice rows, `filters` and usage tested rather than screened, and the document title (proposal, Deviations)
- [x] 0.2 On approval, set it to `in-progress`
- [x] 0.3 Before implementing, rebase onto `main` once `add-identity-and-opa` is archived (#11), `add-demo-corpus` is merged, and `add-benchmark-harness` has published its baseline (Overtaken at archive: the change merged as #14 on top of all three; the unpublished baseline is now a precondition of 8.1–8.3 only.)

## 1. Configuration and switches

- [x] 1.1 `opencg_shared/config.py` and `opencg.yaml`: `embeddings.profile` (`name`, `query_prefix`, `document_prefix`, `document_template`, default `nomic-v1`), `retrieval.entitle_overfetch` (default 3), and `retrieval.basics.*` (five switches, default on). Unit tests for defaults and the environment overrides
- [x] 1.2 Add the profile name and the switches to whatever the harness hashes as configuration (its D15), so every row records them. **Waiting on `add-benchmark-harness`:** the hash lives on its branch; done when this change is rebased onto it. (Found done at archive: on `main`, `stack_configuration_hash` in `bench/src/opencg_bench/manifest.py` hashes the git trees of `opencg.yaml` and `packages/` and the stack's `docker compose config` output, which includes the `.env` overrides. Changing the profile or any switch therefore changes the configuration hash in every run's manifest.)

## 2. Keyword leg (D1, D2)

- [x] 2.1 `infra/postgres/init/080_retrieval_fts.sql`: the `search_tsv` generated column and its GIN index, idempotent. Add `("opencg", "entity", "search_tsv")` to `storage/schema.py` with a readiness test
- [x] 2.2 `CatalogStore.lexical_search`: chunk rows only, any-term English tsquery, `ts_rank_cd` on `search_tsv`, the trigram fallback, and the two switches. Fake-pool tests record the SQL for each switch combination
- [x] 2.3 A live test against the dev Postgres: stemmed match, any-term match, and no parent row returned. On the corpus, "What is the NSF fee for a returned cheque?" returned one whole-file row with the old query and five chunks with the new one; "mortgage rates" returned a file and its own chunk 0 side by side with the old query, chunks only with the new one; a stop-word-only query returns nothing from full-text search (trigrams still run)

## 3. Embedding profile, title and heading path (D3, D4)

- [x] 3.1 `chunk_text`: `heading_path` metadata, fenced code ignored. Tests for nesting, level reset, code fences, and no headings
- [x] 3.2 Git connector: the title from front matter, then the first `# ` heading, then the path. Chunk titles use it. Tests for each case, and that source URIs are unchanged
- [x] 3.3 Ingestion: embed the prefixed template; store raw text; add `embed_profile` to the payload; honour `document_profile`. Tests on the embedded input and payload
- [x] 3.4 Pipeline: prefix the query; count `profile_mismatch` into the span attribute and `opencg_retrieval_profile_mismatch_total` (defined in `opencg_shared/metrics.py`); warn once per process. Tests for both
- [x] 3.5 Token accounting is unchanged: `ingest_embed` and `hybrid_retrieval` counters still increment, with the prefixed input's token counts

## 4. Entitlement backfill (D5)

- [x] 4.1 Hybrid stage: overfetch both legs to `min(top_k × entitle_overfetch, 200)` and return that many fused candidates when `entitle_backfill` is on
- [x] 4.2 Entitle stage: keep the first `top_k` allowed, record `beyond_top_k` drops, and add `requested`, `allowed` and `short` to the span. Tests: backfill, short, overflow audited, one OPA call
- [x] 4.3 OPA policy test with a 200-candidate input; record its latency in the pull request. `test_two_hundred_candidates_decided_in_one_batch`: about 3.3 ms per evaluation (`opa test --bench`, OPA 1.21.4)

## 5. Filters (D6)

- [x] 5.1 Pipeline: validate `filters` (422 `invalid_arguments` before any embedding call); apply them to both legs. Tests for each key, lists, unknown keys and wrong types, and that a filter can't widen access
- [x] 5.2 MCP server: declare the two keys in `tools.ts` with no additional properties; map the pipeline's 422 to `invalid_arguments`. Tests

## 6. Usage out of the tool text (D7)

- [x] 6.1 `server.ts`: text content is `{correlation_id, fragments}`; usage and the context hash go to `_meta`. Update the MCP tests that parse the text
- [x] 6.2 Check that `tests/smoke`, `demo/scripts` and the harness's A3 parser read only `correlation_id` and `fragments` from the text. Update any that read `usage`. None read `usage`: the smoke and demo scripts call `/retrieve` directly, and the harness's A3 parser (`bench/src/opencg_bench/arms.py`, on the `add-benchmark-harness` branch) reads `fragments` and `correlation_id` only

## 7. Smoke, docs and operations

- [x] 7.1 Smoke: a restricted persona gets `top_k` fragments where enough allowed documents exist; the `/readyz` check names `080_retrieval_fts.sql` on an old volume (unit-level if a live old volume is impractical). `make smoke` (oidc): "backfill: 2 allowed fragments from 6 candidates"; the readiness case is a unit test (`test_missing_search_column_names_080`)
- [x] 7.2 `docs/MCP.md` (usage in `_meta`, the `filters` keys), `docs/OPERATIONS.md` (apply the init script; re-ingest to change the embedding profile; what `profile_mismatch` means), `docs/ARCHITECTURE.md` (retrieval stages). Run `make check-docs`
- [x] 7.3 `CHANGELOG.md` entry

## 8. Measure (design, Measurement)

- [ ] 8.1 Re-seed the demo stack with the corpus pinned by the baseline, with all switches on; confirm `profile_mismatch = 0` and `make demo-corpus-smoke` has zero leaks. Record its hit rate beside 92.5%. **Run on v1.0.0 (2026-12-03):**
  - re-seed: packs and corpus in 9m48s; counts match. 53 of 4,396 vectors carry no profile, all from tombstoned or old smoke fixtures, so live retrieval saw no mismatch (no warning logged);
  - coverage: the answering document is in the top 10 for **331/345 (95.9%)**, up from 319/345 (92.5%); per division 87.0–100%;
  - **one leak-term hit, a false positive:** for `sops-pmt-05`, the term "4 business days" (fact `dispute-intake-credit-thresholds`, `confidential:payments`) matched the **public** retail pack document `chequing-and-savings-account-disclosures.md` ("Cheques are normally available within 4 business days"). No confidential fragment reached `demo-reader`. The pack document now ranks in the reader's top 10, where before it didn't. The owner decided on 2026-12-07 to match leak terms only in corpus documents (design, Risks); `add-demo-corpus` made the change. Re-run with it on 2026-12-07: **no leaks** across 345 questions, the same 331/345 coverage, 6m20s. Left open until it is re-run on the corpus version the baseline pins
- [ ] 8.2 Development-slice ablation: all on (twice, for noise), each switch off in turn (five rows), and the reference build; A3 on gemma4:31b, one run each. Turn off any switch that leaks or clearly harms first-call recall@5, and record why
- [ ] 8.3 Evaluation-set keep decision: A3 on both models, three runs, against the reference row under the harness's keep rule. Record the scorecard and ledger entry; the pull request states kept or not kept
- [ ] 8.4 If not kept, stop and bring the scorecard to the owner before any further change

## 9. Review fixes (pull request #14, human review)

- [x] 9.1 Front matter: read with `BaseLoader`, so an impossible date (`updated: 2025-02-30`) no longer raises `ValueError` and stops the repository walk; LF and CRLF delimiters (new `opencg_ingestion/markdown.py`, shared by the connector and the chunker). Tests
- [x] 9.2 Keyword SQL: `title % $2` on the bare column; lexemes quoted and cast to `tsquery` rather than re-parsed by `to_tsquery`; rank by distinct lexemes matched, then `ts_rank_cd`. Checked on a scratch Postgres 16 with Apache AGE (20,003 rows): the URL lexeme `example.com/a/b?key=foo` now matches; "the fee for a returned cheque" ranks above "fee fee fee fee" (`ts_rank_cd` alone gives the repeated term 1.6 and the cheque chunk 0.8); the plan is one `BitmapOr` over `entity_search_tsv_ix`, `entity_body_trgm_ix` and `entity_title_trgm_ix`, where the old `coalesce(title, '')` form was a sequential scan. SQL tests
- [x] 9.3 `candidate_limit`: the 200 cap holds when `top_k` is above it. Test
- [x] 9.4 Document template: fields checked at config load (`{title}`, `{heading_path}`, `{text}`, and `{text}` required); literal lines kept; `embed_profile_fingerprint` on every point, compared by the dense leg. Tests
- [x] 9.5 `document_profile` off titles every file by its path (`walk_repo(content_titles=…)`). Tests
- [x] 9.6 Heading paths: each hard slice takes the path at its own start; CommonMark fence lengths; only Markdown files, never code or its text fallback. Tests
- [x] 9.7 `docs/OPERATIONS.md`: `make up-d` (rebuild and recreate) after a profile change, and `increase(…)` rather than the cumulative counter
- [x] 9.8 MCP schema: `minLength: 1` and `minItems: 1` on the filter values, matching the call-time check. Tests
- [ ] 9.9 Re-run 8.1 once the stack is rebuilt from this branch: vectors written before 9.4 carry no fingerprint and count as mismatched until re-ingested
- [x] 9.10 Heading paths, second review: the tracker caches the joined path and rejoins only on a heading line (peak `tracemalloc` on a 48 KB one-paragraph file with four long headings: 2.1 MB before, 0.4 MB after, guarded by a 1 MB test bound); paragraphs reach the tracker unstripped, so a fence indented four spaces after a blank line inside fenced code stays code; the heading lookahead stops at the slice's end. Tests
- [x] 9.11 Front matter: `ValueError` from an out-of-range escape (`"\U00110000"`), which `BaseLoader` still raises, falls back like invalid YAML. Test
- [x] 9.12 Document template: a field with a conversion or format spec (`{text!x}`, `{text:d}`, `{text:.0}`, `{text:{missing}}`) fails at config load. Tests
- [x] 9.13 `top_k`: 1 to 200 on `RetrievalRequest` (HTTP 422 otherwise) and at MCP call time, as advertised; `candidate_limit` caps at 200 with backfill off too. Tests
- [x] 9.14 `docs/OPERATIONS.md`: `make up-d` does not rebuild, so an `opencg.yaml` edit needs `docker compose … build pipeline ingestion` first (profile and pricing); the zero-mismatch check applies only with `document_profile` on. `docs/API.md`: the `top_k` range

## 10. Verify and ship

- [x] 10.1 `make ci-static`, `make test-scripts`, `make opa-test`, `make smoke`, `make e2e` and `make demo-smoke` (on a pack-only stack) are green. Green on 2026-12-03: `ci-static`, `test-scripts` (74), `opa-test` (35/35), `smoke` (oidc), `e2e` (23 passed, 1 skipped); unit suites pipeline 154, ingestion 113, shared 78, MCP 75. Not yet run: `demo-smoke` on a pack-only stack (the dev stack has the corpus loaded). (Found done at archive: CI's `stack` job runs `make demo-smoke` on a pack-only stack, since CI never downloads the corpus, and it passed on #14 before merge.)
- [x] 10.2 `openspec validate improve-retrieval-basics --strict`. Commit, push, open the pull request (Done: merged as #14 with `static`, `stack`, `observability` and `dependency-review` green; validation passes at archive.)
- [ ] 10.3 After merge: `openspec archive improve-retrieval-basics` (after `add-identity-and-opa` is archived), and delete the roadmap item in the same pull request. Propose the clean-up that removes the `retrieval.basics` switches

## Disposition at archive (2026-12-10)

| Task | Disposition |
|---|---|
| 0.3 Rebase before implementing | Ticked as overtaken: the change merged as #14 after `add-identity-and-opa` was archived, `add-demo-corpus` merged (#12, #13) and `add-benchmark-harness` merged (#16). Only the harness's published baseline is still missing; the measurement that needs it (8.1–8.3) is carried |
| 1.2 Profile and switches in the configuration hash | Done on `main` (see the task) |
| 8.1, 9.9 Re-seed and corpus check on the baseline's corpus version | Carried to roadmap `run-live-stack-checks` |
| 8.2 Development-slice ablation | Carried to roadmap `run-live-stack-checks` (paid benchmark run, after the harness's baseline) |
| 8.3 Evaluation-set keep decision | Carried to roadmap `run-live-stack-checks` (paid benchmark run, after the harness's baseline). It runs on gemma4:31b only: since the owner's decision of 2026-12-07, no other model can keep a change, and the second model is `add-frontier-model-benchmark` |
| 8.4 Owner review if not kept | Carried to roadmap `run-live-stack-checks` |
| 10.1, 10.2 Checks, validate, PR | Done: merged as #14 |
| 10.3 Archive; propose the switch clean-up | Archive done (2026-12-10). The clean-up depends on what 8.2 and 8.3 decide, so it is carried to roadmap `run-live-stack-checks` as the step after the keep decision |
