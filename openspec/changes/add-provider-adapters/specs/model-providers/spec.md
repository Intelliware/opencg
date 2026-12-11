## MODIFIED Requirements

### Requirement: Provider-agnostic adapter interface

The pipeline SHALL define one provider protocol per model capability it calls: `EmbeddingProvider` (`model`, `provider`, `embed(text)` returning the vector with usage, and `close()`), `ChatProvider` (`model`, `provider`, `chat(system, user, response_schema)` returning the content with usage, and `close()`), and `Reranker` (`model`, `provider`, `rerank(query, documents)` returning one score per document in input order with usage, and `close()`). The query-embedding, vector-search, ingest-embedding, ingestion readiness, text-extraction, re-extraction and rerank call sites MUST depend only on these protocols and MUST obtain their clients from the provider registry, so that moving an endpoint to another adapter needs configuration only. Protocols for intent classification and answer generation are added by the changes that add those callers. A shared `ProviderEndpoint` config block SHALL select `(provider, adapter, model, base_url, api_key)` per model caller.

#### Scenario: Two concrete model clients in this change

- **WHEN** the pipeline and ingestion services start with the default configuration
- **THEN** `OllamaEmbeddings` and `OllamaChat` are instantiated through the provider registry from the same `providers` config block
- **AND** each call site uses them only through `EmbeddingProvider` and `ChatProvider`

#### Scenario: The extractor accepts any ChatProvider

- **WHEN** the text extractor is given an object that implements `ChatProvider` and is not `OllamaChat`
- **THEN** it extracts with it unchanged and records its tokens under that object's `provider` and `model`

#### Scenario: Hybrid retrieval accepts any EmbeddingProvider

- **WHEN** hybrid retrieval is given an object that implements `EmbeddingProvider` and is not `OllamaEmbeddings`
- **THEN** the dense leg embeds the query with it unchanged

#### Scenario: The rerank stage accepts any Reranker

- **WHEN** the rerank stage is given an object that implements `Reranker` and is not `RerankApiClient`
- **THEN** the stage reranks with it unchanged

### Requirement: ProviderConfig block

The `opencg.yaml` config SHALL have a `providers` section with sub-blocks `embeddings`, `chat` and the optional `rerank`. Each sub-block carries `provider`, `model`, `base_url`, optional `api_key`, and optional `adapter`. The existing `ollama` block stays for backwards compatibility (its values populate `providers.embeddings` if `providers.embeddings` is absent). Environment overrides MUST work via `OPENCG__PROVIDERS__CHAT__MODEL`, `OPENCG__PROVIDERS__CHAT__ADAPTER` etc.

`provider` is the label under which the endpoint's calls are counted, priced and traced. `adapter` selects the client that speaks to the endpoint, independently of the label. `ollama` and `ollama-cloud` labels both use the Ollama adapter when `adapter` is unset. When `provider` is `ollama` and the `base_url` host is `ollama.com` or one of its subdomains, the endpoint MUST resolve to `provider=ollama-cloud`, and the service MUST log the resolution once at start-up.

While `providers.embeddings.adapter` is unset, the embeddings client MUST take its `base_url`, `model` and `api_key` from the `ollama` block and its label from `providers.embeddings.provider`, as before. When `providers.embeddings.adapter` is set, the embeddings client MUST take `provider`, `base_url`, `model` and `api_key` from `providers.embeddings` alone.

#### Scenario: Defaults wire Cloud chat and local embeddings

- **WHEN** the project is cloned and only `.env.example` is copied to `.env`
- **THEN** `providers.embeddings` resolves to `provider=ollama, base_url=http://ollama:11434, model=nomic-embed-text, api_key=null`
- **AND** `providers.chat` resolves to `provider=ollama-cloud, base_url=https://ollama.com, model=gemma4:31b, api_key=<env-or-null>`
- **AND** no endpoint sets `adapter`

#### Scenario: Backwards compatibility with `ollama` block

- **WHEN** a deployment's `opencg.yaml` still has only the old `ollama:` block (no `providers:` section)
- **THEN** `providers.embeddings` is populated from `ollama.*`
- **AND** `providers.chat` falls back to `{provider:ollama, base_url:http://ollama:11434, model:gemma3:4b, api_key:null}` so existing local deployments keep working without Cloud

#### Scenario: Legacy Cloud label resolved

- **WHEN** a deployment's `providers.chat` has `provider: ollama` and `base_url: https://ollama.com`
- **THEN** the chat endpoint resolves to `provider=ollama-cloud`
- **AND** the service logs the resolution once

#### Scenario: Env override for chat model

- **WHEN** `OPENCG__PROVIDERS__CHAT__MODEL` is set to `kimi-k2`
- **THEN** the chat client uses `kimi-k2` regardless of the YAML value

#### Scenario: Embeddings keep the `ollama` block without an adapter

- **WHEN** `providers.embeddings` sets `base_url: http://other:11434` and no `adapter`, and `OPENCG__OLLAMA__BASE_URL` is `http://ollama:11434`
- **THEN** the embeddings client calls `http://ollama:11434`

#### Scenario: Embeddings with an adapter are self-contained

- **WHEN** `providers.embeddings` sets `adapter: openai-compatible`, `provider: vllm`, `base_url: http://vllm:8000/v1` and `model: BAAI/bge-m3`
- **THEN** the embeddings client calls `http://vllm:8000/v1/embeddings` with model `BAAI/bge-m3`, labelled `vllm`
- **AND** the `ollama` block's base URL, model and key are not used

## ADDED Requirements

### Requirement: Provider registry

The pipeline SHALL build every embeddings, chat and rerank client through a provider registry that maps an endpoint's `adapter` and capability to a client class. The registry SHALL know the adapters `ollama` (embeddings, chat), `openai-compatible` (embeddings, chat) and `rerank-api` (rerank). When an endpoint's `adapter` is unset, embeddings and chat MUST use `ollama` and rerank MUST use `rerank-api`.

#### Scenario: Default configuration builds today's clients

- **WHEN** the services start with the shipped `opencg.yaml` and no adapter variables
- **THEN** embeddings use `OllamaEmbeddings`, chat uses `OllamaChat`, and rerank (when enabled) uses `RerankApiClient`
- **AND** each client carries the same `provider` label, model and base URL as before this change

#### Scenario: Chat moved to an OpenAI-compatible server by configuration

- **WHEN** `OPENCG__PROVIDERS__CHAT__ADAPTER=openai-compatible`, `OPENCG__PROVIDERS__CHAT__PROVIDER=vllm`, `OPENCG__PROVIDERS__CHAT__BASE_URL=http://vllm:8000/v1` and `OPENCG__PROVIDERS__CHAT__MODEL=qwen3-8b` are set
- **THEN** the ingest text extractor and the re-extraction CLI chat through `OpenAICompatibleChat` at `http://vllm:8000/v1/chat/completions`
- **AND** their tokens are recorded under `provider=vllm, model=qwen3-8b`

### Requirement: Adapter validation at config load

Config loading MUST fail, in every process that loads it, when a `providers` endpoint names an unknown adapter or an adapter that doesn't serve that endpoint's capability. The error MUST name the capability and the adapters that serve it.

#### Scenario: Adapter that can't serve the capability

- **WHEN** `providers.rerank.adapter` is `ollama`
- **THEN** loading the config fails with an error naming `rerank` and the adapter `rerank-api`

#### Scenario: Unknown adapter

- **WHEN** `providers.chat.adapter` is `bedrock`
- **THEN** loading the config fails with an error naming `chat` and the adapters `ollama` and `openai-compatible`

### Requirement: Registry start-up line

The registry MUST log one line per capability it builds in a process, naming the endpoint as `provider:model` and its adapter. The line MUST NOT contain the API key or the base URL.

#### Scenario: Start-up line names the pair, not the secret

- **WHEN** the registry builds the chat client for `provider=ollama-cloud, model=gemma4:31b` with an API key set
- **THEN** it logs one line containing `ollama-cloud:gemma4:31b` and `ollama`
- **AND** the line contains neither the key nor the base URL

### Requirement: OpenAI-compatible embeddings request

The pipeline SHALL provide `OpenAICompatibleEmbeddings`, which treats `base_url` as the API root including its version path and sends `POST {base_url}/embeddings` with `{"model", "input"}`. It MUST take its `provider` label from configuration.

#### Scenario: Embeddings request

- **WHEN** an embeddings client with `base_url = "http://vllm:8000/v1"` and `model = "BAAI/bge-m3"` embeds "fee schedule"
- **THEN** it sends one `POST http://vllm:8000/v1/embeddings` whose JSON body is `{"model": "BAAI/bge-m3", "input": "fee schedule"}`

### Requirement: OpenAI-compatible chat request

The pipeline SHALL provide `OpenAICompatibleChat`, which treats `base_url` as the API root and sends `POST {base_url}/chat/completions` with `{"model", "messages", "stream": false}`. `messages` MUST hold the system message when one is given, then the user message. The body MUST add `"response_format": {"type": "json_object"}` when a `response_schema` is given. It MUST take its `provider` label from configuration.

#### Scenario: Chat request with JSON mode

- **WHEN** the chat client is called with a system prompt, a user message and a `response_schema`
- **THEN** it sends one `POST {base_url}/chat/completions` whose body has `stream: false`, the system and user messages in that order, and `response_format` `{"type": "json_object"}`

#### Scenario: Chat request without JSON mode

- **WHEN** the chat client is called with no `response_schema` and no system prompt
- **THEN** the body has only the user message and no `response_format`

### Requirement: OpenAI-compatible adapter authentication

Both OpenAI-compatible clients MUST add `Authorization: Bearer <key>` when `api_key` is set, and MUST send no `Authorization` header when it is not.

#### Scenario: Key handling

- **WHEN** one client is configured with `api_key = "<API_KEY>"` and another with `api_key = null`
- **THEN** the first sends `Authorization: Bearer <API_KEY>` and the second sends no `Authorization` header

### Requirement: OpenAI-compatible embeddings response

`OpenAICompatibleEmbeddings` SHALL accept a 200 response only when it is a JSON object whose `data` is a non-empty list in which the item with `index` 0 (or else the first item) has an `embedding` that is a non-empty list of finite numbers, booleans excluded, and SHALL return that embedding.

#### Scenario: Recorded embeddings response parsed

- **WHEN** the server returns a recorded OpenAI-compatible embeddings response
- **THEN** the client returns that response's vector for index 0

#### Scenario: Malformed embeddings rejected

- **WHEN** a 200 response has no `data`, or an embedding containing `true` or `NaN`
- **THEN** the client raises
- **AND** `opencg_provider_errors_total{error_code="invalid_response"}` increases by one

### Requirement: OpenAI-compatible chat response

`OpenAICompatibleChat` SHALL accept a 200 response only when it is a JSON object whose `choices` is a non-empty list whose first item has a `message` object with a string or `null` `content`. It SHALL return the content stripped, with `null` as the empty string.

#### Scenario: Recorded chat response parsed

- **WHEN** the server returns a recorded OpenAI-compatible chat response
- **THEN** the client returns `choices[0].message.content` stripped

#### Scenario: Malformed chat rejected

- **WHEN** a 200 response has an empty `choices` list, or a body that isn't JSON
- **THEN** the client raises
- **AND** `opencg_provider_errors_total{error_code="invalid_response"}` increases by one

### Requirement: OpenAI-compatible adapter errors

A 200 response that an OpenAI-compatible client rejects MUST raise and increment `opencg_provider_errors_total{provider,error_code="invalid_response"}`. HTTP errors MUST raise and count with the status code, timeouts as `timeout`, and transport failures as `transport`, as for the other clients.

#### Scenario: Rate limit counted

- **WHEN** the server answers HTTP 429 with an OpenAI error body
- **THEN** the client raises
- **AND** `opencg_provider_errors_total{error_code="429"}` increases by one

### Requirement: OpenAI-compatible adapter usage

`OpenAICompatibleEmbeddings` SHALL report `tokens_in` from `usage.prompt_tokens`. `OpenAICompatibleChat` SHALL report `tokens_in` from `usage.prompt_tokens` and `tokens_out` from `usage.completion_tokens`. Each value is used only when it is a positive integer and not a boolean; otherwise the client falls back to the character estimates the Ollama clients use.

#### Scenario: Tokens from the response

- **WHEN** a chat response carries `usage.prompt_tokens = 412` and `usage.completion_tokens = 57`
- **THEN** the result's `tokens_in` is 412 and `tokens_out` is 57

#### Scenario: Tokens estimated without usage

- **WHEN** an embeddings response carries no `usage`
- **THEN** the result's `tokens_in` is `max(1, n // 4)` for the `n` characters embedded

### Requirement: OpenAI-compatible adapter spans

Both OpenAI-compatible clients MUST emit a `model.embed` or `model.chat` span on every call: with `provider`, `model`, `tokens_in`, `tokens_out`, `latency_ms`, `cost_usd` and `cost_priced` after a successful call, and with `error_code` and an error status after a failed one.

#### Scenario: Span on success and on failure

- **WHEN** one chat call succeeds with `usage.prompt_tokens = 412` and another gets HTTP 500
- **THEN** the first `model.chat` span has `tokens_in = 412`, `latency_ms` and `cost_usd`
- **AND** the second has `error_code = "500"` and an error status

#### Scenario: Unpriced hosted model

- **WHEN** a call is served under `provider=openai, model=gpt-4o-mini` and the price table has no row for that pair
- **THEN** the span's `cost_usd` is `-1` with `cost_priced = false`

### Requirement: Usage accounting for every adapter

Every call site that uses an embeddings, chat or rerank client MUST record the result's tokens through `opencg_tokens_total{stage,model,provider,tenant,direction}` and the cost counters under the result's `provider` and `model`, whichever adapter served the call.

#### Scenario: Extraction over the OpenAI-compatible adapter is accounted

- **WHEN** the text extractor runs one chunk through `OpenAICompatibleChat` and the response carries `usage.prompt_tokens = 412` and `usage.completion_tokens = 57`
- **THEN** `opencg_tokens_total{stage="graph_extract_text",direction="in"}` for that provider and model grows by 412 and `direction="out"` by 57

#### Scenario: Unpriced hosted model counted as unpriced

- **WHEN** such a call is served under `provider=openai, model=gpt-4o-mini` with no price row for that pair
- **THEN** its tokens are added to `opencg_cost_unpriced_tokens_total{provider="openai",model="gpt-4o-mini"}`

### Requirement: Readiness probe accounting

The ingestion service's `/readyz` embedding probe SHALL record its tokens through `opencg_tokens_total` and the cost counters with `stage="readyz_probe"`, under the embeddings endpoint's `provider` and `model`.

#### Scenario: Probe tokens counted

- **WHEN** `/readyz` on the ingestion service succeeds
- **THEN** `opencg_tokens_total{stage="readyz_probe",direction="in"}` for the embeddings endpoint's provider and model increases
