## 0. Roadmap and approval

- [x] 0.1 Set `add-provider-adapters` in `ROADMAP.md` to `proposed`, with Owner; drop the Anthropic adapter from its Scope and add the Later item `add-anthropic-adapter` (design D8). `make check-roadmap` passes
- [ ] 0.2 On approval, set it to `in-progress`, and record the approval under the proposal's title

## 1. Protocols and shared error (D1)

- [ ] 1.1 `providers.py`: `EmbeddingProvider` and `ChatProvider` protocols beside `Reranker`; `ProviderResponseError(ValueError)` with `RerankResponseError` as a subclass; `provider_error_code()` maps any `ProviderResponseError` to `invalid_response`. Update the module docstring
- [ ] 1.2 Tests: `OllamaEmbeddings`, `OllamaChat` and `RerankApiClient` expose every member of their protocols with matching signatures (checked with `inspect.signature`); `provider_error_code` for both error classes. The existing rerank tests pass unchanged

## 2. Configuration (D2, D4)

- [ ] 2.1 `opencg_shared/config.py`: `ProviderEndpoint.adapter: str | None`; `ADAPTER_CAPABILITIES` (`ollama`: embeddings, chat; `openai-compatible`: embeddings, chat; `rerank-api`: rerank) and the per-capability defaults; a `ProvidersCfg` validator that rejects an unknown adapter or one that doesn't serve the capability, naming the capability and the adapters that do; `openCGConfig.endpoint_for(capability)` returning the resolved endpoint with its adapter, and `embeddings_endpoint()` applying D4 (the `ollama` block while `adapter` is unset, `providers.embeddings` alone once it is set)
- [ ] 2.2 Tests in `packages/shared-py/tests/test_config.py`: the shipped `opencg.yaml` sets no adapter and resolves as before (every baseline scenario still holds); `OPENCG__PROVIDERS__CHAT__ADAPTER` override; the unknown-adapter and wrong-capability errors; embeddings with and without an adapter (D4 scenarios); the `ollama.com` label rule still applies with an adapter set

## 3. OpenAI-compatible adapter (D5, D7)

- [ ] 3.1 Capture the fixtures: run `ollama/ollama:0.30.7` as a throwaway container on a loopback port outside the compose stack, pull `nomic-embed-text` and a small chat model, record one `/v1/embeddings` response and one `/v1/chat/completions` response (with `response_format: json_object`), trim the vector to a few values, then remove the container and its volume. Write the transcribed OpenAI-shape bodies and the error and malformed bodies by hand, each file saying whether it was captured or transcribed. If the capture can't run, write all fixtures by hand, mark them transcribed, and say so in the pull request
- [ ] 3.2 `openai_compatible.py`: `OpenAICompatibleEmbeddings` and `OpenAICompatibleChat` (required `provider`; request shapes; bearer only with a key; JSON mode; response checks raising `ProviderResponseError`; tokens from `usage` or the Ollama clients' estimates; `model.embed` / `model.chat` spans and provider error counting through the shared helpers)
- [ ] 3.3 respx tests over the fixtures: request path, body and headers (key present and absent, JSON mode on and off, system message present and absent); each recorded response parsed; `index` 0 chosen when `data` is out of order; `null` content; tokens from `usage`, and estimates when `usage` is absent, zero or boolean; each malformed body (no `data`, empty `data`, empty `choices`, no `message`, non-string content, `true` or `NaN` in an embedding, non-JSON body) counted as `invalid_response`; 401 and 429 counted by status; a timeout counted as `timeout`; span attributes on success and failure; an unpriced pair recorded as unpriced

## 4. Registry and call sites (D3, D6)

- [ ] 4.1 `registry.py`: the `(adapter, capability)` table, `build_embeddings`, `build_chat` and `build_reranker` with today's timeouts, and the one-line-per-capability log (`provider:model`, adapter; no key, no base URL)
- [ ] 4.2 Call sites: `app.py` (embeddings and reranker), ingestion `server.py` (`/readyz` probe, now recording `stage="readyz_probe"` tokens), `pipeline_runner.py` (embeddings and chat) and `reextract.py` (chat) build through the registry; type hints in `stages/hybrid_retrieval.py` and `graph/extract.py` name the protocols
- [ ] 4.3 Tests: the registry's table equals `ADAPTER_CAPABILITIES`; the default config builds `OllamaEmbeddings` (with the `ollama` block's wire settings), `OllamaChat` and `RerankApiClient` with today's labels and timeouts; the chat-by-environment scenario builds `OpenAICompatibleChat` and the extractor records its tokens under the configured label (`extract_for_chunk` over respx, checking `opencg_tokens_total{stage="graph_extract_text"}`); the start-up log line (caplog) has the pair and no key or URL; the `/readyz` probe records `readyz_probe` tokens. Move `test_pipeline_runner.py`'s patches from the client classes to the registry builders. Extend `test_no_hard_coded_provider_labels` to every adapter module and to the `openai` label

## 5. Docs

- [ ] 5.1 `docs/OPERATIONS.md`: a "Choosing model providers" section (the protocols in plain words, the adapters table, how to point embeddings or chat at an OpenAI-compatible server, what leaves the deployment, pricing an unpriced model, the JSON-mode requirement); the `__ADAPTER` settings in the configuration table; the "Swapping the embedding model" section covers the D4 rule. `docs/ARCHITECTURE.md`: the model rows say any OpenAI-compatible server can serve embeddings and chat
- [ ] 5.2 `CHANGELOG.md` entry under Added. `make check-docs` passes. `.env.example` stays unchanged

## 6. Verify offline

- [ ] 6.1 `make lint typecheck test-pipeline test-ingestion test-shared test-scripts check-agent-guides check-docs check-dashboards check-roadmap check-bench-workflows`, and `openspec validate add-provider-adapters --strict`

## 7. Live stack (by the owner)

- [ ] 7.1 Defaults unchanged: `make up-d`, then `make smoke` and `make e2e`. Scrape the pipeline's and ingestion's `/metrics` and confirm the `provider` labels are still `ollama` (embeddings) and `ollama-cloud` (chat), and that the ingestion log shows `embeddings: ollama:nomic-embed-text (adapter ollama)`
- [ ] 7.2 Readiness accounting: `curl -fsS http://localhost:${OPENCG__INGESTION__HOST_PORT:-8100}/readyz`, then confirm `opencg_tokens_total{stage="readyz_probe"}` on ingestion's `/metrics`
- [ ] 7.3 Zero-cost adapter check against the compose Ollama's OpenAI-compatible routes: add `OPENCG__PROVIDERS__EMBEDDINGS__ADAPTER=openai-compatible`, `OPENCG__PROVIDERS__EMBEDDINGS__PROVIDER=ollama`, `OPENCG__PROVIDERS__EMBEDDINGS__BASE_URL=http://ollama:11434/v1` and `OPENCG__PROVIDERS__EMBEDDINGS__MODEL=nomic-embed-text` to `.env`, run `make up-d` and `make smoke`, and confirm the ingestion log line shows `adapter openai-compatible` and smoke passes. Then remove the four lines and run `make up-d`

## 8. Ship

- [ ] 8.1 Commit, push, open the pull request (stacked on `add-rerank-and-compression`; retarget to `main` once #39 merges)
- [ ] 8.2 After `add-rerank-and-compression` is archived: check this change's MODIFIED "Provider-agnostic adapter interface" and "ProviderConfig block" still extend the archived text (update them if not), re-validate, run `openspec archive add-provider-adapters`, and delete the roadmap item in the same pull request
