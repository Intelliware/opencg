## Context

Model calls today, on this branch (based on `add-rerank-and-compression`, PR #39):

| Call site | Client | Built from |
|---|---|---|
| Query embedding (`/retrieve` dense leg, `POST /search/vector`) | `OllamaEmbeddings` in `services/pipeline/src/opencg_pipeline/app.py` | the legacy `ollama` block, labelled by `cfg.embeddings_endpoint().provider` |
| Chunk embedding during ingest | `OllamaEmbeddings` in `services/ingestion/src/opencg_ingestion/pipeline_runner.py` | the same |
| Ingestion `/readyz` probe | `OllamaEmbeddings` in `services/ingestion/src/opencg_ingestion/server.py` | the same |
| Text extraction during ingest | `OllamaChat` in `pipeline_runner.py` | `providers.chat` |
| Re-extraction CLI | `OllamaChat` in `services/ingestion/src/opencg_ingestion/reextract.py` | `providers.chat` |
| Rerank stage | `RerankApiClient` through the `Reranker` protocol, in `app.py` | `providers.rerank` |

Facts this design rests on, checked against the code on this branch:

- **The embeddings wire settings come from the legacy `ollama` block**, not from `providers.embeddings`. `openCGConfig.embeddings_endpoint()` takes `base_url`, `model` and `api_key` from `ollama.*` and only the label from `providers.embeddings.provider`. `.env.example` sets `OPENCG__OLLAMA__BASE_URL` and `OPENCG__OLLAMA__EMBEDDING_MODEL`, so existing stacks depend on this.
- **Every call site already records usage from the result object.** `hybrid_retrieval` (via `app.py`), `admin_routes.vector_search`, `pipeline_runner` and `graph/extract.py` call `record_stage_tokens(...)` with the result's `tokens_in`, `tokens_out`, `model` and `provider`; the rerank stage does the same from `RerankResult`. The one exception is the ingestion `/readyz` probe, which embeds the word `readyz` and records nothing.
- **The clients share one shape.** `OllamaEmbeddings.embed(text) -> EmbeddingResult`, `OllamaChat.chat(*, system, user, response_schema) -> ChatResult`, and `Reranker.rerank(query, documents) -> RerankResult`, each with `model`, `provider` and `close()`. The model spans (`model.embed`, `model.chat`, `model.rerank`) and the provider error counter come from three helpers in `providers.py`.
- **`provider` is a label, not an adapter.** The baseline "ProviderConfig block" makes `provider` the label every token, cost, error and span carries; `ollama` and `ollama-cloud` both use the Ollama adapter. Today any label is accepted and the capability's one client is used.
- **The pipeline's `/readyz` reports `cfg.ollama.embedding_model`** (`app.py`), not the model of the client it built; the ingestion `/readyz` labels any embedding failure `ollama: …`.
- **Ingest skips a chunk only on `httpx.HTTPError`.** `pipeline_runner` catches `httpx.HTTPError` around `embeddings.embed(...)`; any other exception aborts the run.
- **The smoke, e2e and demo stacks point chat at a stub.** `tests/smoke/lib.sh`, `infra/compose/docker-compose.e2e.yml` and `demo/scripts/seed.sh` override `OPENCG__PROVIDERS__CHAT__BASE_URL`, `__PROVIDER`, `__MODEL` and `__API_KEY` to reach `smoke-chat`, which serves only Ollama's `POST /api/chat`.
- **Services log at WARNING.** Nothing configures Python logging under uvicorn, so an INFO line from a service module doesn't reach the container log; the ingestion CLI (`cli.py`) configures INFO.
- **The extractor is best-effort.** `extract_for_chunk` counts any provider exception in `opencg_extractor_errors_total{reason="provider"}` and re-raises; `pipeline_runner` and `reextract` log and continue.
- **The extractor's system prompt asks for "ONLY a JSON object"**, so OpenAI's JSON mode (`response_format: {"type": "json_object"}`), which requires the word "JSON" in the messages, accepts it.
- **Ollama serves an OpenAI-compatible API** at `/v1/embeddings` and `/v1/chat/completions`, locally and on Ollama Cloud, so the OpenAI-compatible adapter can be exercised at zero cost against the compose `ollama` service.

## Goals / Non-Goals

**Goals:**

- Every existing model call site reaches its model through a protocol, and gets its client from one registry.
- An operator can point embeddings or chat at an OpenAI-compatible server with configuration alone.
- Usage accounting is identical whichever adapter serves a call.
- The default stack runs the same clients, with the same labels, prices and spans, as before.
- No test, check or default reaches a paid provider.

**Non-Goals:**

- **An Anthropic adapter.** Split out to `add-anthropic-adapter` (D8).
- **`IntentClassifier` and `Generator` protocols.** No caller exists yet. `add-intent-classifier` adds its classifier on top of `ChatProvider`; the answer sandbox (PR #29) owns multi-turn generation.
- **Provider health probes.** add-foundation task 6.5 paired them with the registry, but the roadmap item's Scope doesn't include them, and they need a route, an OPA action and an admin UI surface (open question 3).
- **Streaming, tool calls and Azure OpenAI's `api-key` header and `api-version` query.** No current caller streams or calls tools; Azure deployments that accept a bearer key work, others need a follow-up.
- **Price rows for hosted models.** A hosted model with no row is counted as unpriced, never as free (open question 5).
- **Moving the providers into `packages/shared-py`** (D9), a re-embed CLI, or changing the benchmark harness's own model clients.

## Decisions

### D1. Three protocols, shaped like today's clients

`providers.py` gains two protocols beside #39's `Reranker`:

```python
class EmbeddingProvider(Protocol):
    @property
    def model(self) -> str: ...
    @property
    def provider(self) -> str: ...
    async def embed(self, text: str) -> EmbeddingResult: ...
    async def close(self) -> None: ...

class ChatProvider(Protocol):
    @property
    def model(self) -> str: ...
    @property
    def provider(self) -> str: ...
    async def chat(
        self, *, system: str | None, user: str, response_schema: dict | None = None
    ) -> ChatResult: ...
    async def close(self) -> None: ...
```

`EmbeddingResult`, `ChatResult` and `RerankResult` are unchanged, so no call site's accounting changes. `OllamaEmbeddings`, `OllamaChat` and `RerankApiClient` already satisfy the protocols with no edit. The call sites' type hints name the protocols: `hybrid_retrieval.run`, `graph/extract.extract_for_chunk`, and the clients built in `app.py`, `pipeline_runner.py`, `server.py` and `reextract.py`.

A shared `ProviderResponseError(ValueError)` covers "the provider answered 200 with a body we can't use". #39's `RerankResponseError` becomes a subclass, so `provider_error_code()` maps both to `invalid_response` with one check.

*Alternatives:*
- **The four protocols of add-foundation** (`EmbeddingProvider`, `IntentClassifier`, `Reranker`, `Generator`). Two of them would have no caller and no adapter; a protocol with no caller is a guess at its shape. They come with their callers.
- **One `ModelProvider` base with optional methods.** Hides which capability a client supports until a call fails at run time.

### D2. The adapter is chosen by a new `adapter` field, not by the label

`ProviderEndpoint` gains `adapter: str | None = None`. The adapters and the capabilities each serves:

| `adapter` | Capabilities | Client classes |
|---|---|---|
| `ollama` | embeddings, chat | `OllamaEmbeddings`, `OllamaChat` |
| `openai-compatible` | embeddings, chat | `OpenAICompatibleEmbeddings`, `OpenAICompatibleChat` |
| `rerank-api` | rerank | `RerankApiClient` |

When `adapter` is unset, each capability uses the adapter it uses today: `ollama` for embeddings and chat, `rerank-api` for rerank. An empty or blank `adapter` (for example `OPENCG__PROVIDERS__CHAT__ADAPTER=` in `.env`, which the env overlay keeps as `""`) is normalised to unset. Config validation (a `ProvidersCfg` model validator, so it runs in every process that loads config, CLI runs included) rejects an unknown adapter, or one that doesn't serve the endpoint's capability, with a message naming the capability and the adapters that serve it. Setting `adapter` doesn't change the `ollama` → `ollama-cloud` label rule.

*Why a separate field:* the label is what metrics, prices and spans are keyed on, and one adapter serves many labels: an OpenAI-compatible server might be labelled `openai`, `vllm`, `lm-studio`, or `ollama` for the local Ollama's `/v1` routes, each with its own price rows. Deriving the adapter from the label would need a table of known labels and would break deployments that use a custom label with the Ollama adapter today.

*Alternatives:*
- **Infer the adapter from the label** (`openai` → OpenAI-compatible). Rejected as above.
- **Infer it from the URL** (`/v1` suffix). Fragile: Ollama serves both APIs on one host.

### D3. The registry, and what "resolving `provider:model`" means here

`services/pipeline/src/opencg_pipeline/registry.py` holds one table, `(adapter, capability) → client class`, and three builders:

```python
def build_embeddings(cfg: openCGConfig) -> EmbeddingProvider: ...
def build_chat(cfg: openCGConfig) -> ChatProvider | None:      # None when providers.chat is unset
def build_reranker(cfg: openCGConfig) -> Reranker | None:      # None unless rerank is enabled and configured
```

Each builder resolves the capability's endpoint (D4 for embeddings), looks up the adapter's class, and constructs it with the endpoint's `provider` label, `model`, `base_url`, `api_key` and the timeout the call site uses today (embeddings 30 s, chat 60 s, rerank `retrieval.rerank.timeout_seconds`). It logs one INFO line the first time a process builds each distinct `(capability, adapter, provider, model)`, naming the endpoint as `provider:model` and its adapter, for example `chat: ollama-cloud:gemma4:31b (adapter ollama)`. Ingestion builds clients per run and per `/readyz` call, so the seen set is module-level, with a `reset()` for tests, as `pricing` has. The line never contains the key or the base URL. Under uvicorn it reaches the log only if INFO logging is configured; the ingestion CLI shows it.

Because the log line isn't always visible, the pipeline's `/readyz` reports the embeddings client it actually built: `embedding_model` comes from that client (today it reads `cfg.ollama.embedding_model`, which D4 can make wrong), and two fields are added, `embedding_provider` and `embedding_adapter`. `/readyz` is open, as today; neither field is a secret, and the base URL is not reported. The admin UI already reads `embedding_model` and ignores the rest. The ingestion `/readyz` error prefix becomes `embeddings: …`.

`opencg_shared/config.py` holds the adapter-to-capability table that validation uses (`ADAPTER_CAPABILITIES`), because shared-py can't import the pipeline. A unit test asserts that the registry's table and `ADAPTER_CAPABILITIES` list the same pairs, so they can't drift.

**`provider:model`.** The pair `(provider, model)` already keys `opencg_tokens_total`, `opencg_cost_usd_total`, the price table and every model span. The registry resolves an endpoint's pair to an adapter instance and names it as `provider:model` in its log line and errors. It does not add a `provider:model` string as a config syntax:
- model names already contain colons (`gemma4:31b`), so a combined string needs a split rule and becomes a second spelling of the `provider` and `model` fields;
- the baseline's env overrides (`OPENCG__PROVIDERS__CHAT__MODEL=kimi-k2`) must keep meaning "the model".

*Alternatives:*
- **Named connection blocks with `chat: openai:gpt-4o-mini` references** (add-foundation's sketch). It rewrites the `providers` config shape and its env overrides for three endpoints that each have one connection. Worth it only when one connection serves many capabilities, which nothing needs yet.
- **A plugin `register()` API.** Adding an adapter is one module, one table row and one `ADAPTER_CAPABILITIES` entry; no run-time registration is needed.

### D4. Where embeddings take their wire settings

The embeddings endpoint is resolved as:

- **`providers.embeddings.adapter` unset:** as today. `base_url`, `model` and `api_key` come from the `ollama` block; the label from `providers.embeddings.provider`; the adapter is `ollama`.
- **`providers.embeddings.adapter` set (to any adapter):** `providers.embeddings` is self-contained. Its own `base_url`, `model`, `api_key` and `provider` are used, and the `ollama` block is ignored for embeddings.

*Why:* existing stacks set `OPENCG__OLLAMA__*` and must keep working, and an explicit `adapter` is a clear opt-in. Taking embeddings from `providers.embeddings` unconditionally would silently change the model of every stack whose `.env` overrides only `OPENCG__OLLAMA__EMBEDDING_MODEL`.

Changing the embedding model still needs a matching `qdrant.vector_size`, an embedding profile whose prefixes fit the new model, and a re-ingest; the docs say so. The pipeline's `/readyz` reports the model, provider and adapter actually in use (D3).

### D5. The OpenAI-compatible adapter

`services/pipeline/src/opencg_pipeline/openai_compatible.py` holds two clients. `base_url` includes the API version path, as the OpenAI SDKs expect (`https://api.openai.com/v1`, `http://vllm:8000/v1`, `http://ollama:11434/v1`); trailing slashes are stripped before the path is appended, as the Ollama clients do. Both take `provider` as a required keyword, so no label is hard-coded.

**Embeddings:** `POST {base_url}/embeddings` with `{"model", "input": text}`.
- The response must be a JSON object whose `data` is a non-empty list of objects; the item whose `index` is the integer 0 (a boolean `false` doesn't count), else the first item, must carry `embedding`, a non-empty list of finite numbers (booleans aren't numbers). Anything else, a non-object item included, raises `ProviderResponseError`.
- `tokens_in` is `usage.prompt_tokens`, else `usage.total_tokens`, each when a positive integer and not a boolean (some embedding servers send only `total_tokens`, as `RerankApiClient` already allows), else `max(1, len(text) // 4)`, the estimate `OllamaEmbeddings` uses.

**Chat:** `POST {base_url}/chat/completions` with `{"model", "messages", "stream": false}`, where `messages` holds the system message (when given) and the user message, as `OllamaChat` builds them.
- When `response_schema` is given, the body adds `"response_format": {"type": "json_object"}`, the JSON mode the most servers support (open question 4).
- The response must be a JSON object whose `choices` is a non-empty list whose first item is an object with a `message` object. The content is `choices[0].message.content`, stripped; a `null` content (a refusal or a tool call) is the empty string, which the extractor already treats as unparseable output. A missing `choices` or `message`, or a non-string, non-null content, raises `ProviderResponseError`.
- `tokens_in` is `usage.prompt_tokens` and `tokens_out` is `usage.completion_tokens`, each when a positive integer, else the estimates `OllamaChat` uses.

**Both:**
- `Authorization: Bearer <key>` only when `api_key` is a non-empty string; `null` and `""` send no header, as the Ollama and rerank clients do.
- `model.embed` / `model.chat` spans through the shared helpers in `providers.py`, with the same attributes as the Ollama clients.
- HTTP errors, timeouts and transport errors raise as `httpx` errors and count in `opencg_provider_errors_total` (status code, `timeout`, `transport`); a body that isn't JSON, or fails the checks above, counts as `invalid_response`.
- No retries, as for the existing clients. The extractor is best-effort and the retrieve path fails the request, as today.
- Ingest skips a chunk whose embedding call raises `ProviderResponseError`, as it does for `httpx.HTTPError`: `pipeline_runner` catches both. The Ollama client's own "no embedding" `RuntimeError` is left as it is, so the default stack's behaviour doesn't change.

### D6. Usage accounting

The call sites keep calling `record_stage_tokens(stage, tenant, tokens_in, tokens_out, model, provider)` with the result's fields, so `opencg_tokens_total`, `opencg_cost_usd_total` and `opencg_cost_unpriced_tokens_total` are fed the same way for every adapter. The adapters fill the result from the provider's usage fields (D5).

The ingestion `/readyz` probe is the one model call that records nothing today. With a hosted embeddings provider each probe is a paid call, so it now records its tokens with `stage="readyz_probe"`.

No price rows ship for hosted models. An endpoint pointed at, say, `provider: openai` with `model: gpt-4o-mini` is unpriced until the operator adds a row with `source` and `as_of`: its tokens go to `opencg_cost_unpriced_tokens_total`, its `cost_usd` is `null`, and each process logs one warning, as for any unpriced pair today.

### D7. Recorded-response tests

The adapters are tested with `respx` (already a dev dependency, used by #39's rerank tests), which fails any request that no route matches, so a test can't reach the network.

The response bodies are JSON fixtures under `services/pipeline/tests/fixtures/providers/`:
- **Captured:** embeddings and chat responses recorded from a throwaway Ollama container's OpenAI-compatible routes (`ollama/ollama:0.30.7`, the compose image tag, on a loopback port outside the stack, with `nomic-embed-text` and a small chat model). The embedding vectors are trimmed to a few values to keep the files small. This costs nothing and reaches no hosted provider.
- **Transcribed:** one embeddings and one chat body in the shape OpenAI's API reference documents, with the fields Ollama doesn't send (`system_fingerprint`, `refusal`, `usage.prompt_tokens_details`), so the parser is checked against extra fields. These are written by hand, not captured, and say so in the file.
- **Error bodies:** a 401 and a 429 with OpenAI's error envelope, and malformed 200 bodies.

Each test asserts the request (path, body, headers), the parsed result, the span and the counters. The extractor test runs `extract_for_chunk` over `OpenAICompatibleChat` and checks `opencg_tokens_total{stage="graph_extract_text"}` grows by the recorded usage.

### D8. The Anthropic adapter is split out

The roadmap item's Scope lists "Anthropic and OpenAI-compatible adapters". The owner decided on 2026-12-07 not to use an Anthropic API key for now, and the instruction for this build is to add no provider that needs one. An Anthropic adapter needs a key to be exercised beyond recorded fixtures, has no caller in the default stack, and the benchmark harness already has its own Anthropic client for exploratory runs.

So this change removes the Anthropic adapter from this item's Scope and adds a Later item, `add-anthropic-adapter` (Status `ready`, depends on `add-provider-adapters`), in the same pull request. The registry makes it one module, one table row and one `ADAPTER_CAPABILITIES` entry. An Anthropic model is still reachable today through any OpenAI-compatible gateway the operator runs.

### D9. The code stays in the pipeline package

add-foundation task 6.1 put the protocols in `packages/shared-py/providers/`. They stay in `opencg_pipeline`, which ingestion already imports for `providers.py` and `graph/extract.py`:
- moving three clients and every import is churn with no behaviour change;
- PR #29 edits `OllamaChat` in `providers.py` and #39 adds the rerank code there, so a move would conflict with both.

The new code goes in two new modules, `openai_compatible.py` and `registry.py`, and `providers.py` gains only the two protocols and the shared error, which keeps conflicts with #29 small.

### D10. The test stacks pin chat to the Ollama adapter

The smoke, e2e and demo stacks override chat to reach `smoke-chat`, which speaks only Ollama's API. If an operator's `.env` sets `OPENCG__PROVIDERS__CHAT__ADAPTER=openai-compatible`, those overrides would keep the adapter and call `/chat/completions` on the stub. So each of `tests/smoke/lib.sh`, `infra/compose/docker-compose.e2e.yml` and `demo/scripts/seed.sh` also sets `OPENCG__PROVIDERS__CHAT__ADAPTER=ollama` beside its other chat overrides. A unit test reads the three files and checks that each sets all five chat variables.

*Alternative:* teach the stub `/chat/completions`. It doubles the stub for no extra coverage; the adapter has its own recorded-response tests.

## Risks / Trade-offs

- **Data leaves the deployment.** Pointing embeddings or chat at a hosted provider sends every ingested chunk (of every classification) or every query to that provider. → It needs an explicit `adapter` and `base_url`; the default stays local for embeddings. `docs/OPERATIONS.md` says so where it explains the setting, as it already does for Ollama Cloud chat.
- **The ingestion `/readyz` probe is unauthenticated and makes a model call.** It stays open, as health routes are (`security.OPEN_PATHS`), and the ingestion port binds to loopback by default. With a hosted embeddings provider each probe is a small paid call, which is now counted (D6); compose's healthchecks use `/healthz`, not `/readyz`. The docs say so in the provider section.
- **A wrong label makes cost wrong or unpriced.** If an operator points an endpoint at OpenAI but leaves `provider: ollama`, the calls are labelled `ollama`. → Pricing is keyed on `(provider, model)`, so an OpenAI model under the `ollama` label has no row and shows as unpriced, never as free. The registry's start-up line shows the pair, and the docs say to set all of `adapter`, `provider`, `base_url` and `model`.
- **A server without JSON mode.** Some servers reject `response_format: json_object`. → The extractor counts it as a provider error and ingest continues; the docs name the requirement (open question 4).
- **Embedding dimension mismatch.** A new embedding model with another dimension fails Qdrant upserts. → Documented with the existing "Swapping the embedding model" procedure, which now covers OpenAI-compatible servers.
- **Fixtures drift from the real APIs.** → The captured fixtures come from a real server; the live-stack task 7.4 exercises the adapter against the compose Ollama's `/v1` routes.

## Migration Plan

Nothing to migrate. The shipped `opencg.yaml` sets no `adapter`, so every stack keeps its clients. To use an OpenAI-compatible server for chat, set `OPENCG__PROVIDERS__CHAT__ADAPTER=openai-compatible` with that endpoint's `__PROVIDER`, `__BASE_URL`, `__MODEL` and `__API_KEY`, and restart ingestion. To roll back, unset them.

## Open Questions

1. **The Anthropic adapter.** Proposed: split out to `add-anthropic-adapter` (D8). The owner may instead want it here, tested with recorded fixtures only.
2. **The answer sandbox (PR #29) and non-Ollama chat.** #29 adds `OllamaChat.turn(messages, tools, think)` and reads capabilities from Ollama's `/api/show`, under the same `model-providers` capability. Nothing here contradicts it: this change's protocol requirement covers today's call sites, and the capability names match. But when `providers.chat` uses `openai-compatible`, the sandbox has no `turn()`. The owner should choose: the sandbox returns 503 `sandbox_unavailable` unless the chat adapter is `ollama` (smallest), or `ChatProvider` grows `turn()` and the OpenAI-compatible adapter learns tool calls (a follow-up).
3. **Provider health probes** (add-foundation 6.5). Proposed: not in this change; they're outside the item's Scope and need a route, an OPA action and an admin UI surface.
4. **JSON mode.** Proposed: `json_object`, the widest supported. `json_schema` with the extractor's schema is stricter but rejected by more servers; it can become a per-endpoint option if someone needs it.
5. **Price rows for hosted models.** Proposed: none shipped; an operator adds rows for the models they use, with `source` and `as_of`.
