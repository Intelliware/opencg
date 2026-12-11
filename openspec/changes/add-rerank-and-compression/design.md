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
- **A probe of the pinned image and model** (a throwaway container outside the stack, with the D9 command, on this repository's 14-CPU Docker VM while the dev stack ran):
  - three short passages: `{"model": "bge-reranker-v2-m3", "usage": {"prompt_tokens": 87, "total_tokens": 87}, "results": [{"index": 1, "relevance_score": 7.25}, {"index": 2, "relevance_score": -11.03}, {"index": 0, "relevance_score": -11.04}]}`. Results are sorted best first, and scores are raw logits;
  - 30 passages of up to 2,000 characters of this repository's Markdown (55,921 characters): 30 results, 18,209 prompt tokens (about 0.33 tokens per character, so about 600 tokens per pair), 8.8 s and 9.3 s;
  - an empty `documents` list: HTTP 400.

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

With rerank on, the pool is `pool = min(max(top_k, retrieval.rerank.candidates), 200)`, default `candidates: 20`.

- Hybrid retrieval returns `candidate_limit(pool, …)` candidates (the same overfetch and 200 cap as today, applied to the pool).
- The entitle stage keeps the first `pool` allowed candidates (with backfill off, every allowed one). Allowed candidates beyond the pool are recorded as `beyond_top_k`, as today. The span's `short` stays "how many fewer than `top_k` the caller can get": `top_k` minus the allowed candidates kept, floored at zero.
- The reranker scores the pool; the stage keeps the `top_k` best and records the rest as `{"decision": "drop", "reason": "rerank_cut", "rerank_score": …}`.

With rerank off, nothing changes: the pool is `top_k`.

*Why 20:* the default token budget keeps about 8 of 20 fragments, so reordering the default 20 already decides which passages survive the cut; a smaller `top_k` (an agent asking for 5) still gets a pool of 20 to choose from. The published measurement found 20 as good as 30 or 50. The probe took about 9 s for 30 passages on this repository's Docker VM, so about 6 s for 20; 30 would add about 3 s to every retrieval call for a gain nobody has measured. The development slice can raise it (open question 2).

*The entitle requirement is modified.* "Entitlement enforcement at assembly" says the entitle stage keeps the first `top_k` allowed candidates, which is no longer true with rerank on. `improve-retrieval-basics` also modifies that requirement and isn't archived yet. This change depends on it, so it archives after it: its MODIFIED block is `improve-retrieval-basics`'s text plus the pool, and keeps every scenario of both. If `improve-retrieval-basics`' text changes before it archives, this block is updated to match before this change archives (task 9.3).

### D3. The rerank stage

`stages/rerank.py` exposes `run(reranker, query, candidates, top_k, max_chars) -> RerankOutcome`:

- **Fewer than two candidates:** returns them as they are, with no model call and a latency-only `by_stage` entry. There is nothing to reorder. This is a completed rerank, not a fallback, so the audit row still names the reranker (D5) and the benchmark's per-row check holds for questions with zero or one allowed candidate.
- **Otherwise:** one call to the reranker with the query cut to 1,000 characters and each candidate's text cut to `retrieval.rerank.max_chars` (default 2,000, about one chunk), for scoring only. Fragment text is never cut here. The cuts keep every (query, passage) pair inside the reranker's per-pair limit (D9).
- **Ordering:** by rerank score, highest first, with ties kept in fused order (a stable sort).
- **Output:** the `top_k` kept candidates; one `rerank_cut` decision per candidate cut; a `scores` map for the audit row; and the usage (model, provider, tokens, cost).
- **Failure:** see D5.

The `Candidate.score` (the fused score) is not overwritten, so `ContextFragment.score` keeps its meaning and the response models don't change. Fragments are returned in final order, as they are today.

**One decision per candidate.** The audit row's `candidate_decisions` holds one object per entity: `app.py` builds a map keyed by `entity_id` in which a later stage's entry replaces an earlier one. So each stage contributes only its drops (`deny`, `beyond_top_k`, `rerank_cut`, `duplicate`, `budget_exhausted`), and the `include` decision for a kept candidate is built once, by assembly. After assembly, `app.py` adds the extra fields the earlier stages recorded to the final map: `rerank_score` to every decision of a candidate a completed rerank call scored (whichever stage decided it), and `truncated` with `original_tokens` to a truncated candidate's `include`. Candidates no call scored (a skip, a fallback, or rerank off) get no `rerank_score`.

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
- **Response:** the body must be a JSON object whose `results` name every document index exactly once, as an integer, each with a finite numeric `relevance_score`. Anything else raises `RerankResponseError`: a body that isn't JSON or isn't an object, no `results`, a missing, duplicate, out-of-range or non-integer index, or a score that is not a finite number (Python's `True` is an `int`, so booleans are rejected explicitly, and `NaN` would break the sort).
- **Tokens:** `usage.prompt_tokens`, else `usage.total_tokens`, each only when a positive integer (not a boolean), else `max(1, n // 4)` for the `n` characters sent, as the embeddings client estimates.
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
    candidates: 20
    max_chars: 2000
    timeout_seconds: 30
  compression:
    enabled: false
```

`retrieval.rerank.enabled: true` with no `providers.rerank` block fails config validation at start-up, and so do out-of-range values: `candidates` must be 1 to 200, `max_chars` at least 1, and `timeout_seconds` above 0.

*Why this much and no more:* the baseline model-providers spec defers the protocol abstraction "until a third caller (e.g. rerank) lands". Rerank is that caller, so it gets a protocol. Embeddings and chat keep their concrete clients: moving them, and adding a registry, is `add-provider-adapters`, which can register `RerankApiClient` under its own `provider:model` scheme without changing the stage.

*Alternatives:*
- Text Embeddings Inference's own `/rerank` shape (`{query, texts}` → `[{index, score}]`). A second wire format is a second adapter; it can come with `add-provider-adapters` if someone needs it.
- A hosted reranker such as Cohere. Out of scope: the roadmap says no new paid provider.

### D5. Fail open to fused order

If the reranker call raises (HTTP error, timeout, transport error or invalid response), the stage:

- keeps the first `top_k` candidates of the pool in fused order and records the rest as `beyond_top_k`. This is close to, not identical with, rerank off: the pool was fetched with a larger limit, and reciprocal rank fusion can rank a candidate found deep in both legs above one found near the top of only one;
- sets `fallback = true` and `fallback_reason` on the `pipeline.rerank` span and logs a warning;
- adds a `rerank` entry to `usage.by_stage` with its latency only and no model or provider, as for any stage that made no successful model call, so the failed call neither counts tokens nor marks the request's cost incomplete (the attempt is still on the `model.rerank` span and in the provider error counter);
- leaves `model_versions.reranker` out of the audit row, so the row shows the rerank did not apply.

*Why fail open:* reranking only reorders candidates the caller is already allowed to read, so a fallback can't widen access. Failing the request instead would make the reranker a single point of failure for every retrieval. Access control stays fail-closed, as before.

*Why the audit marker matters:* a benchmark row run with rerank on but with the reranker down would silently measure fused order. `model_versions.reranker` and `opencg_provider_errors_total{provider="llama-cpp"}` let the operator prove every conversation was reranked (tasks 8.3 and 8.4).

### D6. Token and cost accounting

- **Rerank:** `record_stage_tokens(stage="rerank", tokens_in=…, tokens_out=0, model, provider)` increments `opencg_tokens_total` and `opencg_cost_usd_total`. `usage.by_stage` gains a `rerank` entry, so the totals, `by_provider` and the audit row's cost include it.
- **The `pipeline.rerank` span** always carries `candidates_in`, `kept`, `cut`, `model` and `provider` (the configured endpoint's), `latency_ms` and `fallback`. After a scored call it adds `tokens_in`, `cost_usd` and `cost_priced`; OTel attributes can't be null, so an unpriced model records `cost_usd = -1` and `cost_priced = false`, and a priced one `cost_priced = true`, as `model.*` spans already do. After a skip or a fallback, `tokens_in` is 0 and `cost_usd` is left off; a fallback adds `fallback_reason`.
- **Stage latency:** `observe_stage("rerank", …)` on every path, scored, skipped or fallen back, and `observe_stage("compress", …)`, like the other stages, so `opencg_stage_latency_seconds` and the shipped stage dashboards cover them.
- **Price:** a zero row for `(llama-cpp, bge-reranker-v2-m3)` in `opencg.yaml`, with `source` and `as_of`, like the local embedding row. An operator who points `providers.rerank` at another model gets "unpriced", never a silent zero.
- **Compression:** no model call, so its `by_stage` entry has latency only. Its span carries `context_tokens_in`, `context_tokens_out`, `duplicates` (dropped as `duplicate`), `dropped` (dropped as `budget_exhausted`) and `truncated` (0 or 1).

### D7. Compression rules

`stages/compress.py` exposes `run(candidates, token_budget, tokens_per_char) -> CompressOutcome`, on candidates in final order:

1. **Duplicates.** A candidate whose text, after case-folding and collapsing whitespace, equals a higher-ranked candidate's is dropped as `duplicate`.
2. **Whole fragments.** Walk the rest in order; keep a fragment if it fits the remaining budget; otherwise drop it whole as `budget_exhausted` and carry on, so a later, smaller fragment can still fit. This is today's assembly rule, now with the duplicates gone first.
3. **Truncation, only as a last resort.** If step 2 kept nothing and at least one candidate remains, trim the top-ranked one to fit: cut at the last paragraph break, else line break, else sentence end (`. `, `? `, `! `) in the allowed window, provided the cut keeps at least half the window; otherwise cut at the window's end. Append ` […]` so the reading model knows the text is partial. Its decision is `include` with `truncated: true` and `original_tokens`. If not even one character of text plus the marker fits (`token_budget` has no minimum on `/retrieve`), nothing is kept and every candidate stays `budget_exhausted`.

Compression never edits its input: a truncated candidate is a copy with the shorter text, so the audit row and the other stages still see the original.

The budget is never exceeded: every kept fragment, the marker included, is measured with the same `estimate_tokens` that assembly uses.

*What "whole documents first" means here.* The roadmap item and add-foundation 5.6 say compression "drops whole documents preferentially" over truncating. The unit openCG retrieves, ranks and returns is the fragment (a chunk), so a fragment is the "document" compression drops whole; text is cut only when dropping whole fragments would leave nothing.

*Alternatives:*
- **Group chunks by parent document** and keep or drop each document's chunks together. Rejected for now: it would pull a document's low-ranked chunks ahead of better passages from other documents, against the reranker's judgement. Bringing related context in is `add-graph-enriched-retrieval`'s job.
- **Trim the 200-character overlap** between adjacent chunks of the same document. It saves about 50 tokens per adjacent pair, and needs chunk positions on every candidate, which the lexical leg doesn't carry. Left for later (open question 4).
- **Fill the leftover budget** with the head of the next fragment. Rejected: it adds partial text even when whole fragments fit, which is the opposite of "drop whole first".

### D8. Switches, defaults and the keep decision

Both switches default to off, in `opencg_shared/config.py` and `opencg.yaml`. They're set per stack through `.env` (`OPENCG__RETRIEVAL__RERANK__ENABLED=true`, `OPENCG__RETRIEVAL__COMPRESSION__ENABLED=true`), so changing them needs no image rebuild.

**The rows must be told apart.**
- *Configuration hash.* The harness hashes `docker compose config` (with the `dev` and `idp` profiles), not `.env` itself. Two changes make the switches reach it:
  - the pipeline's `environment:` block in `docker-compose.yml` names both switches as keys with no value (`OPENCG__RETRIEVAL__RERANK__ENABLED:`), the file's convention for "passed through only when set in the shell or .env". A set switch appears in the rendered configuration whether or not Compose inlines `env_file`. There is deliberately no Compose default: `_apply_env_overrides` puts every `OPENCG__*` variable above `opencg.yaml`, so a `${…:-false}` default would pin both switches off in every Compose stack and defeat a later default change in `opencg.yaml`. Unset, they come from `opencg.yaml`, which the harness hashes as part of its tree;
  - the harness's `compose_config()` (`bench/src/opencg_bench/manifest.py`) passes `--env-file .env`, then `--env-file .env.keycloak`, each only when the file exists (Compose exits on a missing env file), as the Makefile and `demo/scripts/common.sh` do when they start the demo stack. Without it, Compose looks for `infra/compose/.env`, substitutes the `false` defaults, and every row would hash the same. This is a small harness fix that also makes every other substituted value in the hash match the running stack. The redaction of secret-looking keys before hashing is unchanged. It is a harness rule, so it is specified by its test (task 6.4) rather than in this change's `retrieval-pipeline` delta; the benchmark capability can absorb it when `add-benchmark-harness` is archived.
- *Audit row.* `model_versions.reranker` marks a completed rerank (D5). A completed compression stage adds `retriever_versions.compress = "1"`, so a compression row is visible even when it dropped nothing.

**If the change is kept**, the archive pull request turns compression on by default, since it costs nothing. Before running `openspec archive`, it updates the "Rerank and compression switches" requirement and its scenario, `opencg.yaml`, the config default and its test, so the archived spec says what ships (task 9.3). Whether rerank becomes the default, which would put a 640 MB model and several seconds of CPU per call into every stack, is the owner's call on the evidence (open question 1).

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
  healthcheck: curl -fsS http://localhost:8080/health, interval 10s, timeout 5s, retries 60, start_period 60s
  profiles: [rerank]
```

- **Its own profile, not `dev`.** The default stack and CI's `stack` job don't download the model or start the service. `RERANK=1` adds `--profile rerank` to `make up`, `up-d`, `up-obs` and `demo-up`; `make down` and `down-v` always name it, as they do `idp`.
- **No host port.** The pipeline reaches it at `reranker:8080` on the compose network. Nothing outside can call it, which also closes the `top_n` hole for anyone but the pipeline, and the pipeline never sends `top_n`.
- **Pinned.** The image by build tag and the model file by Hugging Face commit, so a rebuild can't silently change the model a benchmark row measured.
- **Context, per pair.** The server scores each (query, passage) pair as its own sequence and spreads a request's pairs across its slots, so the limit applies to one pair, not to the request: `--ctx-size 8192` over four slots gives each pair 2,048 tokens, and a pair must also fit one physical batch, so the batch sizes are 2,048 too. A request of 30 pairs (18,209 tokens in total) returned 30 results in the probe. A pair is at most 1,000 query characters plus `max_chars` (2,000) passage characters; at the probe's 0.33 tokens per character that is about 1,000 tokens, and even dense text at one token per two characters stays under 1,600. A pair over the limit gets HTTP 400, which falls back (D5).
- **Healthcheck sized for the first download.** About 640 MB on first start. As for the `ollama` service, the check allows a 60 s start period plus 60 retries 10 s apart (about 11 minutes), so `make demo-up RERANK=1`, which waits for health, doesn't give up mid-download. The probe loaded a cached model in about 15 s.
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

- **CPU latency.** About 6 s for a pool of 20 on this repository's Docker VM (9 s for 30 in the probe), per retrieval call. → The pool and `max_chars` are configurable, and the fallback caps the wait at `timeout_seconds` (30). The benchmark rows record the latency.
- **Fallbacks under benchmark concurrency.** Eight conversations in flight queue behind one CPU-bound reranker and can pass the timeout, which would quietly mix fused-order answers into a rerank row. → Each rerank row checks that `opencg_provider_errors_total{provider="llama-cpp"}` didn't grow and that every audit row of the run has `model_versions.reranker`; if not, it is re-run with `CONCURRENCY=4`, then `CONCURRENCY=2` (task 8.3).
- **A domain the reranker doesn't know.** `bge-reranker-v2-m3` is general-purpose; banking codenames may confuse it. → That is what the benchmark row measures; a loss means not kept.
- **Truncated text can mislead.** A cut table or list can read as complete. → Truncation happens only when nothing else fits, the text is marked ` […]`, and the audit row records it.
- **Duplicate removal can move a citation.** If two entities carry identical text, the lower-ranked one's ID is never returned. → Both are allowed to the caller, and the higher-ranked one is kept; exact duplicates are rare outside test fixtures.
- **Model download on first start.** About 640 MB. → Only with `RERANK=1`; the volume keeps it.

## Migration Plan

Nothing to migrate: no schema change, both switches off. To try it, set the two variables in `.env` and run `make up-d RERANK=1`. To roll back, unset them (or set them to `false`) and run `make up-d`.

## Open Questions

1. **Rerank on by default if kept?** Proposed: no. Compression turns on by default in the archive pull request; rerank stays opt-in, documented with its benchmark result, unless the owner decides the gain is worth the download and latency for every stack.
2. **Pool size.** Proposed: 20 (D2). The development slice can try 30 with `OPENCG__RETRIEVAL__RERANK__CANDIDATES=30` as an extra row if the 20 row shows candidate recall well above first-call recall@5.
3. **A relevance floor.** Proposed: not in this change (Non-Goals). Revisit after `add-answerability-check` lands its coverage signal.
4. **Overlap trimming between adjacent chunks.** Proposed: not in this change (D7).
