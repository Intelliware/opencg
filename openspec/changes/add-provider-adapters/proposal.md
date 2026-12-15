# add-provider-adapters

Roadmap item: [`add-provider-adapters`](../../../ROADMAP.md#add-provider-adapters)

Status: approved for implementation under the owner's instruction (2026-12-08) to execute the whole roadmap; the owner's final approval is the merge of this PR.

## Why

Roadmap item `add-provider-adapters` (Next band). Embeddings and chat have only an Ollama adapter, local and Cloud; rerank has its own rerank-API adapter from #39. Every embeddings and chat call site names a concrete Ollama client: query embedding in the pipeline, chunk embedding and text extraction in ingestion, and re-extraction. A deployment that runs its models on vLLM, LM Studio, llama.cpp's chat server, OpenAI or another OpenAI-compatible server has to change code to use it.

`add-rerank-and-compression` (PR #39) added the first provider protocol, `Reranker`, as the minimal seam this item folds into a registry. The baseline spec defers the rest of the abstraction "until a third caller lands", and rerank is that third caller. `add-intent-classifier` (Next) will need a chat model through "a provider adapter" too, so the protocols and registry belong in place before it.

This item is outside the Now band, which measures retrieval changes as benchmark rows. It changes no retrieval behaviour by default, so there is no benchmark row to run. It is built now because the owner instructed on 2026-12-08 that the whole roadmap be executed, and because it completes the seam #39 opened.

## What Changes

- **Provider protocols** for each model capability openCG calls today: `EmbeddingProvider` and `ChatProvider` beside #39's `Reranker`. The current call sites (query embedding, ingest embedding, text extraction, re-extraction and rerank) depend only on the protocols.
- **A provider registry** that builds each client from its `providers.<capability>` endpoint. It resolves the endpoint's `provider:model` pair to an adapter, chosen by a new optional `adapter` field. With `adapter` unset, each capability gets the adapter it uses today, so the default stack runs exactly the same clients. A config that names an unknown adapter, or one that can't serve the capability, stops the service at start-up.
- **An OpenAI-compatible adapter** for embeddings (`POST {base_url}/embeddings`) and chat (`POST {base_url}/chat/completions`), with a bearer key when set, JSON mode when the caller asks for JSON, strict response checks, and usage accounting from the response's `usage` block.
- **Usage accounting for every adapter:** each adapter reports tokens in and out from the provider's usage fields (or the existing estimates), emits the same `model.embed` / `model.chat` spans, and counts errors in `opencg_provider_errors_total`. The call sites keep recording `opencg_tokens_total` and cost from the result, whichever adapter served it.
- **Recorded-response tests:** the adapters are tested against recorded responses replayed through a mocked HTTP transport. No test, check or default reaches a paid provider.
- **Scope cut:** the Anthropic adapter moves to a new Later roadmap item, `add-anthropic-adapter`. The owner decided on 2026-12-07 not to use an Anthropic API key for now, and an Anthropic adapter can't be exercised without one (design D8).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `model-providers`:
  - "Provider-agnostic adapter interface" now defines `EmbeddingProvider`, `ChatProvider` and `Reranker`, and the call sites reach their models only through them. This builds on #39's modified text, so this change archives after #39.
  - "ProviderConfig block" gains the optional `adapter` field and the rule for where embeddings take their wire settings.
  - New requirements: the provider registry, and the OpenAI-compatible adapter's requests, responses and usage.

## Impact

- **Code:**
  - pipeline: `EmbeddingProvider`, `ChatProvider` and a shared `ProviderResponseError` in `providers.py`; new `openai_compatible.py` (the adapter) and `registry.py` (adapter selection and client construction); `app.py` builds its embeddings client and reranker through the registry, and its `/readyz` reports the embeddings model, provider and adapter actually in use; type hints in `app.py`, `stages/hybrid_retrieval.py` and `graph/extract.py` name the protocols.
  - ingestion: `server.py`, `pipeline_runner.py` and `reextract.py` build their clients through the registry; ingest skips a chunk on an invalid embedding response as it does on an HTTP error.
  - test stacks: `tests/smoke/lib.sh`, `infra/compose/docker-compose.e2e.yml` and `demo/scripts/seed.sh` also pin `OPENCG__PROVIDERS__CHAT__ADAPTER=ollama` for the chat stub.
  - shared: `opencg_shared/config.py` gains `ProviderEndpoint.adapter`, the adapter-to-capability table and start-up validation.
- **Default behaviour:** unchanged. The shipped `opencg.yaml` sets no `adapter`, so embeddings stay on local Ollama (wire settings from the `ollama` block, as today), chat on Ollama Cloud, and rerank on the rerank-API adapter. Provider labels, metrics, prices and spans are unchanged.
- **Data:** none. No migration and no audit-row change.
- **Security:** API keys come only from configuration and are sent only to their own endpoint's `base_url`; they are never logged. Pointing embeddings or chat at a hosted provider sends ingested text of every classification, and queries, to that provider, as Ollama Cloud chat does today; the docs say so.
- **Docs:** `docs/OPERATIONS.md` (a "Choosing model providers" section and the new settings), `docs/ARCHITECTURE.md`, `docs/API.md` (the pipeline `/readyz` fields), `CHANGELOG.md`. `.env.example` is unchanged.
- **Roadmap:**
  - this item's Scope drops the Anthropic adapter, and a new Later item `add-anthropic-adapter` carries it;
  - `add-rerank-and-compression` (#39) must merge and archive first; its `RerankApiClient` registers as the `rerank-api` adapter with no change to the rerank stage;
  - `add-intent-classifier` can build on `ChatProvider` and the registry; its own protocol comes with it;
  - `add-contributor-guides` owns `docs/MODEL_PROVIDERS.md`, the guide to writing an adapter; this change documents only the operator settings, in `docs/OPERATIONS.md`;
  - `add-answer-sandbox` (PR #29) adds tool-calling chat to `OllamaChat` under the same `model-providers` capability. The two don't contradict each other, but the owner needs to decide how the sandbox behaves when chat uses another adapter (design open question 2).
