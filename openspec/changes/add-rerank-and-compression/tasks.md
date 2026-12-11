## 0. Roadmap and approval

- [x] 0.1 Set `add-rerank-and-compression` in `ROADMAP.md` to `proposed`, with Owner
- [x] 0.2 On approval, set it to `in-progress`, and record the approval under the proposal's title

## 1. Configuration

- [x] 1.1 `opencg_shared/config.py`: `retrieval.rerank` (`enabled` false, `candidates` 20, `max_chars` 2000, `timeout_seconds` 30), `retrieval.compression` (`enabled` false), `providers.rerank` (optional `ProviderEndpoint`); start-up fails when rerank is enabled with no endpoint, or on out-of-range values (`candidates` 1–200, `max_chars` ≥ 1, `timeout_seconds` > 0). Unit tests for the defaults, the environment overrides and each failure
- [x] 1.2 `opencg.yaml`: the two switches (off), the `providers.rerank` block (`llama-cpp`, `http://reranker:8080`, `bge-reranker-v2-m3`), and a zero price row with `source` and `as_of`. A test that the shipped file loads with these values

## 2. Rerank provider seam (D4)

- [x] 2.1 `providers.py`: the `Reranker` protocol, `RerankResult`, `RerankResponseError` and `RerankApiClient` (`POST /v1/rerank`, no `top_n`, bearer only with a key, every index exactly once, tokens from `usage` or an estimate, `model.rerank` span, `invalid_response` provider error)
- [x] 2.2 respx tests: request body and path, no `top_n`, index mapping, `prompt_tokens` / `total_tokens` / estimate, bearer present and absent, each invalid response (missing, duplicate, out-of-range and non-integer index, non-numeric, boolean and non-finite score, no `results`, a non-JSON or non-object body), HTTP 500 and timeout counted, and the span's attributes on success and on failure

## 3. Rerank stage (D2, D3, D5, D6)

- [x] 3.1 `stages/rerank.py`: `run(...)` returning the kept candidates, `rerank_cut` decisions with scores, the score map and usage; no call under two candidates; stable ordering; fallback to fused order with `beyond_top_k` on any reranker error
- [x] 3.2 Unit tests with a fake `Reranker`: ordering, ties, the cut and its decisions, one call, the text cut to `max_chars` and the query to 1,000 characters for scoring only, the under-two skip, and each fallback cause

## 4. Compression stage (D7)

- [x] 4.1 `stages/compress.py`: duplicates, whole-fragment fit in order, truncation only when nothing fits (boundary rules and ` […]`), decisions and span counts
- [x] 4.2 Unit tests: each rule, the spec's 600/600/300 example, truncation boundaries (paragraph, line, sentence, hard cut), the marker that doesn't fit, and a randomised check that the kept fragments never exceed the budget

## 5. Wiring (D1)

- [x] 5.1 `stages/entitle.py`: a separate keep count (the pool) and `top_k` for `short`, with tests. `app.py`: build the client at start-up when rerank is on (and close it); size hybrid retrieval and entitle from the pool, with `short` against `top_k`; run rerank, then compression, before assemble; record spans (per-path attributes, design D6), `observe_stage` for both stages, `by_stage`, `record_stage_tokens`, one decision per candidate (the `include` decision carrying `rerank_score`, `truncated` and `original_tokens`), `model_versions.reranker` and `retriever_versions.compress`
- [x] 5.2 `/retrieve` tests with fake stores, OPA and reranker: switches off unchanged (same OPA candidates, fragments and stages); rerank on (order, cut decisions, pool size reaching OPA and the reranker, denied text never sent, `by_stage`, counters, cost, audit `model_versions.reranker`, `score` unchanged, `candidate_ids` in retrieval order); fallback (fused order, span, no `model_versions.reranker`, `cost_complete` true); compression on, with and without rerank, including a truncated candidate whose audit `include` keeps `truncated` and `original_tokens` after assembly; `opencg_stage_latency_seconds` counts for `rerank` (scored, skipped and fallback) and `compress`
- [x] 5.3 The route-coverage, provider-label and existing observability tests still pass (no new route). Extend `test_no_hard_coded_provider_labels` to `llama-cpp`, so no provider label is hard-coded outside `providers.py`

## 6. Local reranker service (D9)

- [x] 6.1 `infra/compose/docker-compose.yml`: the `reranker` service (pinned image and model URL, `--rerank`, no host port, `/health` healthcheck with interval 10 s, timeout 5 s, 60 retries and a 60 s start period, `rerank` profile) and its `reranker-models` volume; the two switches in the `pipeline` service's `environment:` block as keys with no value (no Compose default, design D8)
- [x] 6.2 Makefile: `RERANK=1` (and only `1`, through `$(filter 1,$(RERANK))`) adds `--profile rerank` to `PROFILES` and the demo stack; `PROFILES_ALL` names it so `make down` removes it. `make help` mentions `RERANK=1`
- [x] 6.3 A test in `services/pipeline/tests/` that parses `infra/compose/docker-compose.yml`: `reranker` is only in the `rerank` profile, publishes no ports, pins its image and model revision; the `pipeline` service names both switches with no value. Run the pinned image once outside the stack (a throwaway container on a loopback port, with the service's command) and send it a full pool: confirm the response shape the adapter expects, a result per document, and the latency; then remove the container and its volume. **Done before implementation (2026-12-10), design Context:** 30 passages of up to 2,000 characters returned 30 results, 18,209 prompt tokens, 8.8–9.3 s. Re-run against `RerankApiClient` itself (2026-12-10): 20 passages, 20 scores, 12,187 tokens, 5.8 s, zero cost. Container and volume removed

- [x] 6.4 `bench/src/opencg_bench/manifest.py` `compose_config()`: `--env-file .env`, then `--env-file .env.keycloak` when each exists. A test in `bench/tests/test_manifest.py` on the command it builds

## 7. Docs

- [x] 7.1 `docs/OPERATIONS.md`: a "Reranking and compression" section (what each does, how to turn them on, the settings, checking fallbacks and latency); the new variables in the settings table; the new stages in the trace and dashboard lines
- [x] 7.2 `docs/ARCHITECTURE.md` and the README's stage table and status line; `CHANGELOG.md`. Run `make check-docs`. `.env.example` is left unchanged: the pre-push check refuses any changed `.env*` path, and `docs/OPERATIONS.md` documents both switches

## 8. Measure (design D10; live stack and paid runs, by the owner)

- [ ] 8.1 Live check, rerank on: set `OPENCG__RETRIEVAL__RERANK__ENABLED=true` and `OPENCG__RETRIEVAL__COMPRESSION__ENABLED=true` in `.env`, run `make up-d RERANK=1`, and wait until the `reranker` container reports healthy (the first start downloads about 640 MB; `make up-d` doesn't wait for it). Then run `make smoke` and `make e2e` on a stack without leftover smoke fixtures: with compression on, two identical leftover chunks can be deduplicated and break smoke's fragment count. Ask one question through `/retrieve` and confirm `usage.by_stage` has `rerank` with `tokens_in > 0` and `compress`, and the audit row has `model_versions.reranker`. Then unset both, run `make up-d`, and run `make smoke` and `make e2e` again with the switches off
- [ ] 8.2 Start 8.2–8.5 only after `improve-retrieval-basics` has its keep decision and its kept row is the reference row in `bench/scorecards/LEDGER.md`. Re-seed the demo stack with the corpus pinned by the reference row (`make demo-up`, `make demo-seed CORPUS=juniper-bay@<version>`), once
- [ ] 8.3 Development-slice rows, gemma4:31b, one run each (design D10). Between rows, edit the two variables in `.env` and restart with the services shown:
  - reference, twice: both off, `make demo-up`, then `make bench ARMS=A3 SLICE=dev RUNS=1`
  - rerank only: rerank on, `make demo-up RERANK=1`, then `make bench ARMS=A4-rerank SLICE=dev RUNS=1`
  - compression only: compression on, `make demo-up`, then `make bench ARMS=A4-compress SLICE=dev RUNS=1`
  - both: both on, `make demo-up RERANK=1`, then `make bench ARMS=A4-rerank-compress SLICE=dev RUNS=1`

  Score each with `make bench-report RUN=<run-id>`. For each rerank row, scrape the pipeline's `/metrics` just before and just after the run, before restarting for the next row (a restart resets the counters): `opencg_provider_errors_total{provider="llama-cpp"}` must not grow, and record `opencg_stage_latency_seconds{stage="rerank"}` for the pull request. Confirm every `outcome = 'ok'` audit row of the run has `model_versions.reranker`; otherwise re-run it with `CONCURRENCY=4`, then `CONCURRENCY=2`. Turn off any switch whose row leaks or loses more first-call recall@5 than the two reference runs differ by, and record why in the pull request
- [ ] 8.4 Evaluation-set keep decision for the change as screened (normally both on, `make demo-up RERANK=1`): `make bench ARMS=A4-rerank-compress SLICE=eval`, then `make bench-report RUN=<run-id> BASELINE=<reference-run-id> KEEP=A4-rerank-compress`, where `<reference-run-id>` is the current reference row in `bench/scorecards/LEDGER.md`. Apply the fallback check from 8.3. Record the scorecard and the ledger entry; the pull request states kept or not kept
- [ ] 8.5 If not kept, stop and bring the scorecard to the owner before any further change

## 9. Verify and ship

- [x] 9.1 Offline: `make lint typecheck test-pipeline test-shared test-bench opa-test check-agent-guides check-docs check-dashboards check-roadmap check-bench-workflows` and `openspec validate add-rerank-and-compression --strict`. All green on 2026-12-10, with `test-ingestion` and `test-scripts` too: pipeline 268, shared 106, ingestion 141, bench 781, scripts 410, OPA 39/39, gitleaks no leaks
- [ ] 9.2 Commit, push, open the pull request
- [ ] 9.3 After the keep decision, and after `improve-retrieval-basics` is archived: check this change's MODIFIED "Entitlement enforcement at assembly" still contains that change's archived text (update it if not). If kept, turn compression on by default first: the "Rerank and compression switches" requirement and its scenario, `opencg.yaml`, the config default and its test (design D8; rerank's default is open question 1). Re-validate, run `openspec archive add-rerank-and-compression`, and delete the roadmap item in the same pull request
