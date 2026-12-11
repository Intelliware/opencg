## Context

The retrieve path today (`services/pipeline/src/opencg_pipeline/app.py`, `_retrieve`):

1. identity;
2. hybrid retrieval: dense and lexical legs, fused by reciprocal rank fusion (RRF), returning up to `min(top_k × entitle_overfetch, 200)` candidates when `retrieval.basics.entitle_backfill` is on;
3. entitle: one OPA call, keeping the first `top_k` allowed candidates in fused order (`stages/entitle.py`);
4. assemble: walk the allowed candidates in order, keep each one that fits the remaining token budget, drop each one that doesn't (`stages/assemble.py`).

Chunks are about 2,000 characters with 200 characters of overlap (`opencg_ingestion/chunking.py`), so about 500 tokens at the configured 0.25 tokens per character. With the defaults (`top_k = 20`, `token_budget = 4000`), assembly keeps about 8 of 20 fragments. Which 8 is decided by fused order alone.

Facts this design rests on, checked on 2026-12-10:

- **Ollama has no rerank endpoint.** `/api/rerank` and `/v1/rerank` return 404; the feature request (ollama/ollama#3368) is still open.
- **The llama.cpp server serves rerank models** with `--rerank` on `POST /v1/rerank`. Its request is `{model, query, documents, top_n?}`; its response is `{results: [{index, relevance_score}], usage: {prompt_tokens, total_tokens}}`. The image `ghcr.io/ggml-org/llama.cpp:server-b13151` exists for `linux/amd64` and `linux/arm64`, contains `curl`, and declares a `/health` healthcheck on port 8080. Its `--help` lists `--rerank`, `--model-url`, `--alias`, `--port` (default 9931, so the port is set explicitly).
- **`bge-reranker-v2-m3`** is Apache-2.0. Its Q8_0 GGUF is `bge-reranker-v2-m3-Q8_0.gguf` in `gpustack/bge-reranker-v2-m3-GGUF` at commit `3093af03b1a635e67b084b1d8c03c5f5e020fd05`, about 640 MB.
- **llama.cpp doesn't validate `top_n`.** A negative value returns HTTP 500 (CVE-2026-52132, fixed after commit 97f06e9; b13151 is later).
- **A published CPU measurement** (llama.cpp b11206, 4 threads, arm64) reranked 20 passages with `bge-reranker-v2-m3` in a median 3.0 s, and found 20 candidates as good as 30 or 50 on its set. It returned raw logits, not probabilities.

## Goals / Non-Goals

**Goals:**

- Put a cross-encoder between access control and assembly, through a provider adapter, so the budget keeps the passages that best answer the question.
- Fit the budget by dropping whole fragments before ever cutting text.
- Report each stage's tokens and cost, as AGENTS.md requires.
- Keep both behind switches, off by default, so the benchmark can measure them and a failed keep decision costs nothing.
- Keep the change in its own modules, with the smallest edits to `app.py` and no change to the response models, because two other retrieval items change the same path in parallel.

**Non-Goals:**

- A provider registry, `provider:model` resolution, or protocols for embeddings, chat or generation (`add-provider-adapters`).
- Any hosted or paid reranker. The adapter speaks an open protocol, but only the local llama.cpp service is shipped, configured and priced.
- A relevance floor that drops low-scoring fragments. It would need a score scale per model (llama.cpp returns logits for this model, other servers probabilities), and deciding that the catalogue doesn't cover a question is `add-answerability-check`'s job (open question 3).
- Sentence-level extraction or summarisation inside fragments.
- Grouping chunks by their parent document (D7).

## Decisions

### D1. Stage order: entitle, then rerank, then compress, then assemble

```text
identity → hybrid retrieval → entitle (pool) → rerank (top_k) → compress (budget) → assemble
```

- **Rerank after entitle.** The reranker only ever reads text the caller may read, so no confidential passage leaves the pipeline for another process on a request that can't see it, and no tokens are spent scoring candidates that will be denied.
- **Compress after rerank.** Compression drops from the bottom of the final ranking.
- **Assemble stays.** It still enforces the budget as the last step, unchanged. With compression on, every fragment it receives already fits, so it keeps them all; it remains the guarantee that the budget holds whatever runs before it.

*Alternative:* rerank before entitle, so the reranker sees the full fused list. Rejected: it sends denied text to the reranker and spends its tokens on candidates that are thrown away.

### D2. The rerank pool

With rerank on, the pool is `pool = min(max(top_k, retrieval.rerank.candidates), 200)`, default `candidates: 30`.

- Hybrid retrieval returns `candidate_limit(pool, …)` candidates (the same overfetch and 200 cap as today, applied to the pool).
- The entitle stage keeps the first `pool` allowed candidates (with backfill off, every allowed one). Allowed candidates beyond the pool are recorded as `beyond_top_k`, as today.
- The reranker scores the pool; the stage keeps the `top_k` best and records the rest as `{"decision": "drop", "reason": "rerank_cut", "rerank_score": …}`.

With rerank off, nothing changes: the pool is `top_k`.

*Why 30:* the default `top_k` is 20, and reranking only the top 20 can change their order but can't bring in a passage ranked 21st. Thirty lets the reranker pull in up to 10 passages fused retrieval ranked lower, at about 1.5 times the cost of 20. The published measurement found no gain past 20 on Wikipedia questions; Juniper Bay's synonym and codename questions may differ. The development slice decides whether to change it (open question 2).

*Why not modify the entitle requirement:* `improve-retrieval-basics` modifies "Entitlement enforcement at assembly" and isn't archived yet. A second delta on the same requirement would overwrite whichever archives first. The rerank requirement states the pool explicitly instead.

### D3. The rerank stage

`stages/rerank.py` exposes `run(reranker, query, candidates, top_k, max_chars) -> RerankOutcome`:

- **Fewer than two candidates:** returns them as they are, with no model call and a latency-only `by_stage` entry. There is nothing to reorder.
- **Otherwise:** one call to the reranker with the query and each candidate's text, cut to `retrieval.rerank.max_chars` (default 2,000, about one chunk) for scoring only. Fragment text is never cut here.
- **Ordering:** by rerank score, highest first, with ties kept in fused order (a stable sort).
- **Output:** the `top_k` kept candidates; one `rerank_cut` decision per candidate cut; a `scores` map for the audit row; and the usage (model, provider, tokens, cost).
- **Failure:** see D5.

The `Candidate.score` (the fused score) is not overwritten, so `ContextFragment.score` keeps its meaning and the response models don't change. Fragments are returned in final order, as they are today. The rerank score of each kept candidate is added to its `include` decision in the audit row.

### D4. The provider seam

In `providers.py`, next to the existing clients:

```python
class Reranker(Protocol):
    @property
    def model(self) -> str: ...
    @property
    def provider(self) -> str: ...
    async def rerank(self, query: str, documents: list[str]) -> RerankResult: ...
    async def close(self) -> None: ...

@dataclass
class RerankResult:
    scores: list[float]   # aligned with `documents`
    tokens_in: int
    model: str
    provider: str
    cost_usd: float | None
```

`RerankApiClient` implements it for the rerank API:

- **Request:** `POST {base_url}/v1/rerank` with `{"model", "query", "documents"}`. It never sends `top_n`: every score is needed, and llama.cpp's `top_n` is unvalidated. It adds `Authorization: Bearer <key>` only when `api_key` is set.
- **Response:** `results` must name every document index exactly once, each with a numeric `relevance_score`. Anything else (missing, duplicate or out-of-range indexes, a non-numeric score, no `results`) raises `RerankResponseError`.
- **Tokens:** `usage.prompt_tokens`, else `usage.total_tokens`, else an estimate of a quarter of the characters sent, as the embeddings client estimates.
- **Observability:** a `model.rerank` child span through the same helpers as `model.embed` and `model.chat` (provider, model, tokens, latency, cost). HTTP errors, timeouts and transport errors count in `opencg_provider_errors_total` as today; an invalid response counts with `error_code="invalid_response"`.

Configuration is a third `ProviderEndpoint`, `providers.rerank`, alongside `embeddings` and `chat`:

```yaml
providers:
  rerank:
    provider: llama-cpp          # the label for metrics and pricing
    base_url: http://reranker:8080
    model: bge-reranker-v2-m3
    api_key: null
retrieval:
  rerank:
    enabled: false
    candidates: 30
    max_chars: 2000
    timeout_seconds: 15
  compression:
    enabled: false
```

`retrieval.rerank.enabled: true` with no `providers.rerank` block fails config validation at start-up.

*Why this much and no more:* the baseline model-providers spec defers the protocol abstraction "until a third caller (e.g. rerank) lands". Rerank is that caller, so it gets a protocol. Embeddings and chat keep their concrete clients: moving them, and adding a registry, is `add-provider-adapters`, which can register `RerankApiClient` under its own `provider:model` scheme without changing the stage.

*Alternatives:*
- Text Embeddings Inference's own `/rerank` shape (`{query, texts}` → `[{index, score}]`). A second wire format is a second adapter; it can come with `add-provider-adapters` if someone needs it.
- A hosted reranker such as Cohere. Out of scope: the roadmap says no new paid provider.

### D5. Fail open to fused order

If the reranker call raises (HTTP error, timeout, transport error or invalid response), the stage:

- keeps the first `top_k` candidates of the pool in fused order, which is exactly what entitle would have kept with rerank off, and records the rest as `beyond_top_k`;
- sets `fallback = true` and `fallback_reason` on the `pipeline.rerank` span and logs a warning;
- adds a `rerank` entry to `usage.by_stage` with its latency only and no model or provider, as for any stage that made no successful model call, so the failed call neither counts tokens nor marks the request's cost incomplete (the attempt is still on the `model.rerank` span and in the provider error counter);
- leaves `model_versions.reranker` out of the audit row, so the row shows the rerank did not apply.

*Why fail open:* reranking only reorders candidates the caller is already allowed to read, so a fallback can't widen access. Failing the request instead would make the reranker a single point of failure for every retrieval. Access control stays fail-closed, as before.

*Why the audit marker matters:* a benchmark row run with rerank on but with the reranker down would silently measure fused order. `model_versions.reranker` and `opencg_provider_errors_total{provider="llama-cpp"}` let the operator prove every conversation was reranked (tasks 8.3 and 8.4).

### D6. Token and cost accounting

- **Rerank:** `record_stage_tokens(stage="rerank", tokens_in=…, tokens_out=0, model, provider)` increments `opencg_tokens_total` and `opencg_cost_usd_total`. The `pipeline.rerank` span carries `model`, `provider`, `tokens_in`, `cost_usd`, `candidates_in`, `kept`, `cut`, `latency_ms` and `fallback`. `usage.by_stage` gains a `rerank` entry, so the totals, `by_provider` and the audit row's cost include it.
- **Price:** a zero row for `(llama-cpp, bge-reranker-v2-m3)` in `opencg.yaml`, with `source` and `as_of`, like the local embedding row. An operator who points `providers.rerank` at another model gets "unpriced", never a silent zero.
- **Compression:** no model call, so its `by_stage` entry has latency only. Its span carries `context_tokens_in`, `context_tokens_out`, `duplicates`, `dropped` and `truncated`.

### D7. Compression rules

`stages/compress.py` exposes `run(candidates, token_budget, tokens_per_char) -> CompressOutcome`, on candidates in final order:

1. **Duplicates.** A candidate whose text, after case-folding and collapsing whitespace, equals a higher-ranked candidate's is dropped as `duplicate`.
2. **Whole fragments.** Walk the rest in order; keep a fragment if it fits the remaining budget; otherwise drop it whole as `budget_exhausted` and carry on, so a later, smaller fragment can still fit. This is today's assembly rule, now with the duplicates gone first.
3. **Truncation, only as a last resort.** If step 2 kept nothing and at least one candidate remains, trim the top-ranked one to fit: cut at the last paragraph break, else line break, else sentence end (`. `, `? `, `! `) in the allowed window, provided the cut keeps at least half the window; otherwise cut at the window's end. Append ` […]` so the reading model knows the text is partial. Its decision is `include` with `truncated: true` and `original_tokens`. If even the marker doesn't fit, nothing is kept.

The budget is never exceeded: every kept fragment, the marker included, is measured with the same `estimate_tokens` that assembly uses.

*What "whole documents first" means here.* The roadmap item and add-foundation 5.6 say compression "drops whole documents preferentially" over truncating. The unit openCG retrieves, ranks and returns is the fragment (a chunk), so a fragment is the "document" compression drops whole; text is cut only when dropping whole fragments would leave nothing.

*Alternatives:*
- **Group chunks by parent document** and keep or drop each document's chunks together. Rejected for now: it would pull a document's low-ranked chunks ahead of better passages from other documents, against the reranker's judgement. Bringing related context in is `add-graph-enriched-retrieval`'s job.
- **Trim the 200-character overlap** between adjacent chunks of the same document. It saves about 50 tokens per adjacent pair, and needs chunk positions on every candidate, which the lexical leg doesn't carry. Left for later (open question 4).
- **Fill the leftover budget** with the head of the next fragment. Rejected: it adds partial text even when whole fragments fit, which is the opposite of "drop whole first".

### D8. Switches, defaults and the keep decision

Both switches default to off, in `opencg_shared/config.py` and `opencg.yaml`. They're set per stack through `.env` (`OPENCG__RETRIEVAL__RERANK__ENABLED=true`, `OPENCG__RETRIEVAL__COMPRESSION__ENABLED=true`), so changing them needs no image rebuild. They also reach `docker compose config` through the pipeline's environment, so the harness's configuration hash tells the rows apart.

If the change is kept, the archive pull request flips `retrieval.compression.enabled` to on, since it costs nothing. Whether rerank becomes the default, which would put a 640 MB model and a few seconds of CPU per call into every stack, is the owner's call on the evidence (open question 1).

### D9. The local reranker service

```yaml
reranker:
  image: ghcr.io/ggml-org/llama.cpp:server-b13151
  command: [--host, 0.0.0.0, --port, "8080", --rerank, --no-webui,
            --alias, bge-reranker-v2-m3,
            --model-url, "https://huggingface.co/gpustack/bge-reranker-v2-m3-GGUF/resolve/3093af03b1a635e67b084b1d8c03c5f5e020fd05/bge-reranker-v2-m3-Q8_0.gguf",
            --ctx-size, "8192", --parallel, "4", --batch-size, "2048", --ubatch-size, "2048"]
  environment: { LLAMA_CACHE: /models }
  volumes: [reranker-models:/models]
  healthcheck: curl -fsS http://localhost:8080/health (start period for the first download)
  profiles: [rerank]
```

- **Its own profile, not `dev`.** The default stack and CI's `stack` job don't download the model or start the service. `RERANK=1` adds `--profile rerank` to `make up`, `up-d`, `up-obs` and `demo-up`; `make down` and `down-v` always name it, as they do `idp`.
- **No host port.** The pipeline reaches it at `reranker:8080` on the compose network. Nothing outside can call it, which also closes the `top_n` hole for anyone but the pipeline, and the pipeline never sends `top_n`.
- **Pinned.** The image by build tag and the model file by Hugging Face commit, so a rebuild can't silently change the model a benchmark row measured.
- **Context.** `--ctx-size 8192` with four slots gives 2,048 tokens per (query, passage) pair; the batch sizes match, because a rerank input must fit one physical batch. `max_chars: 2000` keeps a passage well inside that.
- **No pipeline `depends_on`.** A service in an inactive profile can't be a dependency, and the fallback (D5) covers a reranker that isn't up yet.

*Alternatives:*
- **Ollama.** It has no rerank endpoint.
- **Bundling a Python cross-encoder in the pipeline image.** It adds PyTorch-sized dependencies to every pipeline build, even with rerank off.
- **The `dev` profile.** Every stack would pay the download and memory.

### D10. Measurement

The keep rule is the harness's: against the reference row in `bench/scorecards/LEDGER.md` (the row `improve-retrieval-basics` leaves), on the evaluation set, on gemma4:31b, three runs. Target metric: entitled accuracy (the harness default, so no `bench-target`). No leaks, and no loss beyond its margin on reader withholding, unanswerable abstention or calculation accuracy.

**Development-slice rows first**, one run each on gemma4:31b, as `improve-retrieval-basics` did:

| Row | Arm | `RERANK` services | rerank | compression |
|---|---|---|---|---|
| reference (twice, for noise) | `A3` | off | off | off |
| rerank only | `A4-rerank` | on | on | off |
| compression only | `A4-compress` | off | off | on |
| both | `A4-rerank-compress` | on | on | on |

A switch whose row shows any leak, or a fall in first-call recall@5 larger than the two reference runs differ by, is turned off before the evaluation run, and the pull request says why. The rows also report rerank latency (`opencg_stage_latency_seconds{stage="rerank"}`) and retrieval tokens per correct answer.

**One evaluation run** for the change as it stands after screening (normally `A4-rerank-compress`). Exact commands are in tasks 8.1–8.5.

**Expected movement:** most of the gain in first-call recall@1–3 and in entitled accuracy where the answer sat just outside the budget cut. Retrieval tokens per correct answer rise by the reranker's tokens (local, zero cost); the answering model's tokens should not change much, because the budget is the same.

## Risks / Trade-offs

- **CPU latency.** About 3 s per 20 passages on 4 CPU threads, so about 4–5 s for a pool of 30, per retrieval call. → The pool and `max_chars` are configurable, and the fallback caps the wait at `timeout_seconds`. The benchmark rows record the latency.
- **Fallbacks under benchmark concurrency.** Eight conversations in flight can queue behind four reranker slots and time out, which would quietly mix fused-order answers into a rerank row. → Each rerank row checks that `opencg_provider_errors_total{provider="llama-cpp"}` didn't grow and that every audit row of the run has `model_versions.reranker`; if not, it is re-run with `CONCURRENCY=4` (task 8.3).
- **A domain the reranker doesn't know.** `bge-reranker-v2-m3` is general-purpose; banking codenames may confuse it. → That is what the benchmark row measures; a loss means not kept.
- **Truncated text can mislead.** A cut table or list can read as complete. → Truncation happens only when nothing else fits, the text is marked ` […]`, and the audit row records it.
- **Duplicate removal can move a citation.** If two entities carry identical text, the lower-ranked one's ID is never returned. → Both are allowed to the caller, and the higher-ranked one is kept; exact duplicates are rare outside test fixtures.
- **Model download on first start.** About 640 MB. → Only with `RERANK=1`; the volume keeps it.

## Migration Plan

Nothing to migrate: no schema change, both switches off. To try it, set the two variables in `.env` and run `make up-d RERANK=1`. To roll back, unset them (or set them to `false`) and run `make up-d`.

## Open Questions

1. **Rerank on by default if kept?** Proposed: no. Compression turns on by default in the archive pull request; rerank stays opt-in, documented with its benchmark result, unless the owner decides the gain is worth the download and latency for every stack.
2. **Pool size.** Proposed: 30, revisited if the development rows show rerank latency or fallbacks are a problem, or that recall@5 doesn't improve over reordering the top 20.
3. **A relevance floor.** Proposed: not in this change (Non-Goals). Revisit after `add-answerability-check` lands its coverage signal.
4. **Overlap trimming between adjacent chunks.** Proposed: not in this change (D7).
