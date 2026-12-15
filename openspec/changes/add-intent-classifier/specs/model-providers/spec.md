## ADDED Requirements

### Requirement: Intent endpoint

The `providers` section SHALL accept an optional `intent` endpoint with the same fields as `providers.chat` (environment `OPENCG__PROVIDERS__INTENT__*`). Its adapter MUST serve chat, and config loading MUST validate it as it validates `providers.chat`. When `adapter` is unset it MUST use `ollama`. Its calls MUST be labelled, priced and traced under its own `provider` and `model`.

#### Scenario: Local intent model

- **WHEN** `providers.intent` sets `provider: ollama`, `base_url: http://ollama:11434` and `model: gemma3:4b`
- **THEN** the intent client is `OllamaChat` calling `http://ollama:11434` with model `gemma3:4b`
- **AND** its tokens are recorded under `provider=ollama, model=gemma3:4b`

#### Scenario: Adapter that can't chat refused

- **WHEN** `providers.intent.adapter` is `rerank-api`
- **THEN** loading the config fails with an error naming `intent` and the adapters `ollama` and `openai-compatible`

### Requirement: Registry builds the intent client

The provider registry SHALL build the intent client from `providers.intent` through the same adapter table as chat, and the intent stage MUST depend only on the `ChatProvider` protocol. The intent client MUST NOT fall back to `providers.chat`: with `retrieval.intent.enabled` true and `providers.intent` unset, the pipeline MUST refuse to start with an error naming `providers.intent`.

#### Scenario: Classifier on without an endpoint

- **WHEN** `OPENCG__RETRIEVAL__INTENT__ENABLED=true` and `providers.intent` is unset, while `providers.chat` is set
- **THEN** the pipeline exits at start-up with an error naming `providers.intent`
- **AND** no query is sent to the `providers.chat` endpoint

#### Scenario: OpenAI-compatible intent model

- **WHEN** `providers.intent` sets `adapter: openai-compatible`, `provider: vllm`, `base_url: http://vllm:8000/v1` and `model: qwen3-8b`
- **THEN** the intent stage calls `http://vllm:8000/v1/chat/completions` through `OpenAICompatibleChat`
- **AND** its tokens are recorded under `provider=vllm, model=qwen3-8b, stage=intent`

#### Scenario: Endpoint logged at start-up

- **WHEN** the pipeline starts with the classifier on and `providers.intent` set
- **THEN** it logs one line naming the intent endpoint's provider, model and adapter
