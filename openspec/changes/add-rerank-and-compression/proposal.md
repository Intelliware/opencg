# add-rerank-and-compression

Roadmap item: [`add-rerank-and-compression`](../../../ROADMAP.md#add-rerank-and-compression)

Status: approved for implementation under the owner's instruction (2026-12-08) to execute the whole roadmap; the owner's final approval is the merge of this PR.

## Why

Roadmap item `add-rerank-and-compression` (Now band, after `improve-retrieval-basics` in the benchmark programme). Retrieval skips pipeline stage 5: fused results go straight from access control to assembly, which only trims them to the token budget.

That matters more than it looks. Chunks are about 2,000 characters (about 500 tokens), so the default 4,000-token budget keeps only about 8 of the default 20 fragments. Which 8 depends entirely on reciprocal rank fusion, which never reads the question and the passage together. A cross-encoder does: it scores each (question, passage) pair, so the passages that best answer the question are the ones that survive the budget cut.

The assemble stage also has two blunt edges. Identical text from two entities (for example, leftover fixtures) takes two places in the budget, and a fragment larger than the remaining budget is dropped, so when every allowed fragment is larger than a small budget, the response is empty.

## What Changes

- **A rerank stage** (span `pipeline.rerank`) between entitlement and assembly, behind `retrieval.rerank.enabled` (default off):
  - access control keeps up to a rerank pool of `max(top_k, retrieval.rerank.candidates)` allowed candidates (default 20, capped at 200), instead of `top_k`;
  - the reranker scores every allowed candidate in the pool against the query, in one call;
  - the stage keeps the `top_k` best by rerank score and records the rest in the audit row as `drop` / `rerank_cut`;
  - if the reranker fails or times out, the stage falls back to the pool's fused order cut to `top_k`, and the request still succeeds. The fallback is counted, recorded on the span, and visible in the audit row.
- **A reranker provider seam:** a `Reranker` protocol with one adapter for the widely used rerank API (`POST /v1/rerank`, the Jina and Cohere request shape), configured as `providers.rerank` like `embeddings` and `chat`. This is the minimal seam `add-provider-adapters` later folds into its registry.
- **A local cross-encoder** for the stage: `bge-reranker-v2-m3` (Apache-2.0) served by the llama.cpp server, as an optional `reranker` compose service under its own `rerank` profile (`make up-d RERANK=1`, `make demo-up RERANK=1`). Ollama has no rerank endpoint, so it can't serve this. The service has no host port; the image and the model file are pinned.
- **A compression stage** (span `pipeline.compress`) before assembly, behind `retrieval.compression.enabled` (default off). It fits the budget by dropping whole fragments first:
  - drops a fragment whose text duplicates a higher-ranked one (`drop` / `duplicate`);
  - keeps whole fragments in rank order while they fit, and drops the rest whole (`drop` / `budget_exhausted`);
  - only when no whole fragment fits, trims the top-ranked fragment at a paragraph, line or sentence boundary to fit, and marks it (`include` with `truncated: true`).
- **Per-stage tokens and cost:** the rerank stage records its tokens and cost on its span, in `opencg_tokens_total{stage="rerank"}` and `opencg_cost_usd_total`, and in the usage envelope's `by_stage`. The local reranker is priced at zero in `opencg.yaml`. Compression makes no model call; it reports the context tokens before and after on its span.
- **One benchmark decision:** measured as an openCG row (A4) against the reference row `improve-retrieval-basics` leaves, with development-slice rows for each switch first.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `retrieval-pipeline`: "Entitlement enforcement at assembly" uses the rerank pool in place of `top_k` when rerank is on. `improve-retrieval-basics` also modifies that requirement and isn't archived yet; this change depends on it and archives after it, so its block is that change's text plus the pool. New requirements for the switches, the rerank stage, its fallback and token accounting, and the compression stage.
- `model-providers`: "Provider-agnostic adapter interface" now has one protocol, `Reranker`; embeddings and chat stay concrete clients until `add-provider-adapters`. New requirements for the rerank API adapter and the `providers.rerank` config block.

## Impact

- **Code:**
  - pipeline: new `stages/rerank.py` and `stages/compress.py`; the `Reranker` protocol and `RerankApiClient` in `providers.py`; `stages/entitle.py` keeps its cut size and the `top_k` that `short` is measured against apart; about 30 lines in `app.py` to wire the two stages between entitle and assemble and to build the client at start-up;
  - shared: `opencg_shared/config.py` (`retrieval.rerank`, `retrieval.compression`, `providers.rerank`) and `opencg.yaml` (the switches, the endpoint and a zero price row).
  - Response models (`ContextFragment`, `RetrievalResponse`) are unchanged; `score` stays the fused score, and fragments come back in final order.
- **Compose and Make:** a `reranker` service under the `rerank` profile and its model volume in `infra/compose/docker-compose.yml`; `RERANK=1` adds the profile in the Makefile, and `make down` always names it. The default stack, CI's `stack` job and the observability overlay are unchanged.
- **Data:** none. Decisions go into the existing `candidate_decisions` JSONB of the same audit row; no migration.
- **Security:** only allowed candidates reach the reranker. The reranker has no host port and is never sent `top_n` (llama.cpp's unvalidated `top_n` is CVE-2026-52132; the pinned build is newer). Both switches are off by default.
- **Docs:** `docs/OPERATIONS.md` (enabling the reranker, the settings, checking fallbacks), `docs/ARCHITECTURE.md` and the README's stage table, `CHANGELOG.md`.
- **Benchmark:** one harness fix: `compose_config()` in `bench/src/opencg_bench/manifest.py` passes the same `--env-file` arguments the demo stack is started with, so the configuration hash sees the switches (design D8). Rerank tokens reach the harness's retrieval tokens through the usage envelope. First-call recall@k reads fragment order, so it sees the rerank; candidate recall reads `candidate_ids`, which stay in retrieval order and keep measuring the first stage.
- **Roadmap neighbours:**
  - `improve-retrieval-basics` must be kept first; its row is this change's reference.
  - `add-answerability-check` and `add-supersession-aware-retrieval` change the same path in parallel. This change keeps its logic in its own modules, leaves `score` and the response models alone, and adds no requirement they modify.
  - `add-graph-enriched-retrieval` adds graph context "within the token budget"; compression is where that will be fitted later.
  - `add-provider-adapters` owns the general protocols and registry; this change adds only the `Reranker` protocol and one adapter, and no new paid provider.
- **Approval:** the owner instructed on 2026-12-08 that the whole roadmap be executed and every pull request merged in sequence afterwards; the owner's final approval of this proposal is the merge of its pull request.
