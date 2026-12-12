## MODIFIED Requirements

### Requirement: Provider-agnostic adapter interface

The full protocol abstraction (`EmbeddingProvider` / `IntentClassifier` / `Reranker` / `Generator`) REMAINS deferred, except for `Reranker`, the third model caller. The rerank stage SHALL reach the reranker only through a `Reranker` protocol (`model`, `provider`, `rerank(query, documents)` returning one score per document in input order with usage, and `close()`). `OllamaEmbeddings` and `OllamaChat` stay concrete clients until the provider-adapter change. A shared `ProviderEndpoint` config block SHALL select `(provider, model, base_url, api_key)` per model caller.

#### Scenario: Two concrete model clients in this change

- **WHEN** the pipeline and ingestion services start
- **THEN** `OllamaEmbeddings` and `OllamaChat` are instantiated from the same `providers` config block
- **AND** `Reranker` is the only provider protocol

#### Scenario: The rerank stage accepts any Reranker

- **WHEN** the rerank stage is given an object that implements `Reranker` and is not `RerankApiClient`
- **THEN** the stage reranks with it unchanged

## ADDED Requirements

### Requirement: Rerank API adapter request

The pipeline SHALL provide `RerankApiClient`, a `Reranker` for the rerank API served by the llama.cpp server and compatible servers. It MUST send `POST {base_url}/v1/rerank` with `{"model", "query", "documents"}`, MUST NOT send `top_n`, and MUST add `Authorization: Bearer <key>` only when `api_key` is set.

#### Scenario: Request shape

- **WHEN** the client reranks the query "fee" against two documents
- **THEN** it sends one `POST /v1/rerank` whose JSON body has `model`, `query` and `documents`, and no `top_n`

#### Scenario: Key set adds the Authorization header

- **WHEN** the client is configured with `api_key = "<API_KEY>"`
- **THEN** the request carries `Authorization: Bearer <API_KEY>`

#### Scenario: No key, no Authorization header

- **WHEN** the client is configured with `api_key = null`
- **THEN** the request carries no `Authorization` header

### Requirement: Rerank API adapter response

`RerankApiClient` SHALL accept a response only when it is a JSON object whose `results` name every document index exactly once, as an integer, each with a finite numeric `relevance_score` (booleans are not numbers), and MUST return the scores in input order. Any other response MUST raise an error and increment `opencg_provider_errors_total{provider,error_code="invalid_response"}`. HTTP errors, timeouts and transport errors MUST count as they do for the other clients.

#### Scenario: Scores mapped back by index

- **WHEN** the response's `results` are `[{"index": 1, "relevance_score": 2.1}, {"index": 0, "relevance_score": 0.3}]`
- **THEN** the returned scores are `[0.3, 2.1]`

#### Scenario: Non-JSON or non-finite responses rejected

- **WHEN** an HTTP 200 response's body is not JSON, or a `relevance_score` is `NaN` or `true`
- **THEN** the client raises
- **AND** `opencg_provider_errors_total{error_code="invalid_response"}` increases by one

#### Scenario: Duplicate index rejected

- **WHEN** the response names index 0 twice and index 1 never
- **THEN** the client raises
- **AND** `opencg_provider_errors_total{error_code="invalid_response"}` increases by one

### Requirement: Rerank API adapter usage

`RerankApiClient` SHALL report input tokens from the response's `usage.prompt_tokens`, else `usage.total_tokens`, each used only when it is a positive integer and not a boolean, else `max(1, n // 4)`, where `n` is the number of characters in the query and documents sent, as the embeddings client estimates.

#### Scenario: Tokens from the response

- **WHEN** the response carries `usage.prompt_tokens = 86`
- **THEN** the result's `tokens_in` is 86
- **AND** the `model.rerank` span's `tokens_in` is 86

#### Scenario: Tokens estimated without usage

- **WHEN** the response carries no `usage`
- **THEN** the result's `tokens_in` is `max(1, n // 4)` for the `n` characters of query and documents sent

### Requirement: Rerank API adapter span

`RerankApiClient` MUST emit a `model.rerank` span on every call: with `provider`, `model`, `tokens_in`, `tokens_out`, `latency_ms` and `cost_usd` after a successful call, and with `error_code` and an error status after a failed one.

#### Scenario: Span on success and on failure

- **WHEN** one call succeeds and another gets HTTP 500
- **THEN** the first `model.rerank` span has `tokens_in`, `latency_ms` and `cost_usd`
- **AND** the second has `error_code = "500"` and an error status

### Requirement: Rerank endpoint configuration

The `providers` config section SHALL accept an optional `rerank` endpoint with the same fields as `embeddings` and `chat`, overridable through `OPENCG__PROVIDERS__RERANK__*`. The shipped `opencg.yaml` MUST set it to `provider: llama-cpp`, `base_url: http://reranker:8080`, `model: bge-reranker-v2-m3` and `api_key: null`.

#### Scenario: Shipped defaults

- **WHEN** the shipped `opencg.yaml` is loaded with no rerank variables set
- **THEN** `providers.rerank` resolves to `provider=llama-cpp, base_url=http://reranker:8080, model=bge-reranker-v2-m3, api_key=null`

#### Scenario: Environment override

- **WHEN** `OPENCG__PROVIDERS__RERANK__BASE_URL` is set to `http://rerank.internal:8080`
- **THEN** the rerank endpoint's `base_url` is `http://rerank.internal:8080`

### Requirement: Local reranker service

The repository SHALL ship a `reranker` compose service that serves `bge-reranker-v2-m3` on the compose network under its own `rerank` profile, with no host port, a pinned image tag and a model file pinned to a fixed revision. The `dev` profile MUST NOT start it.

#### Scenario: The default stack doesn't start the reranker

- **WHEN** the compose configuration is rendered with only the `dev` profile
- **THEN** it contains no `reranker` service

#### Scenario: The rerank profile adds it without a host port

- **WHEN** the compose configuration is rendered with the `dev` and `rerank` profiles
- **THEN** it contains a `reranker` service with no published ports
