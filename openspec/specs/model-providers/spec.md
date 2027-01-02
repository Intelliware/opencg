# model-providers Specification

## Purpose

Give every model call (embeddings and chat) a provider-agnostic adapter, configured per purpose, with Ollama as the default backend for both local and hosted models.

## Requirements

### Requirement: Provider-agnostic adapter interface

The full protocol abstraction (`EmbeddingProvider` / `IntentClassifier` / `Reranker` / `Generator`) described in `add-foundation/specs/model-providers/spec.md` REMAINS deferred. This change ships a second concrete client (`OllamaChat`) alongside the existing `OllamaEmbeddings`. A single shared `ProviderConfig` SHALL select per-capability `(provider, model, base_url, api_key)` for each model caller. The provider-protocol abstraction is introduced when a third caller (e.g., rerank or intent classification) lands.

#### Scenario: Two concrete model clients in this change

- **WHEN** the pipeline + ingestion services start
- **THEN** `OllamaEmbeddings` and `OllamaChat` are instantiated from the same `providers` config block
- **AND** no protocol abstraction exists

### Requirement: Ollama adapter

The Ollama adapter SHALL implement embeddings (as before, against `/api/embed` with fallback to `/api/embeddings`) AND chat (against `/api/chat` with `{model, messages, stream:false}`, response `{message:{role,content}, eval_count?, prompt_eval_count?}`). Both flavours MUST support `Authorization: Bearer <key>` when the per-capability `api_key` is set.

The chat client MUST:
- Send `format = "json"` whenever a `response_schema` is provided so the chat model returns parseable JSON.
- Surface `prompt_eval_count` as `tokens_in` and `eval_count` as `tokens_out` on the response object so callers can attribute usage to the right counter.
- Raise on any non-200 response.

#### Scenario: Chat against Ollama Cloud with the configured key

- **WHEN** the chat client is configured with `base_url = "https://ollama.com"`, `model = "gemma3:4b"`, `api_key = "…"`
- **THEN** outbound requests hit `POST https://ollama.com/api/chat` with `Authorization: Bearer …`
- **AND** the response's `tokens_in` / `tokens_out` are populated from `prompt_eval_count` / `eval_count`

#### Scenario: Chat against a local Ollama daemon

- **WHEN** the chat client is configured with `base_url = "http://ollama:11434"` and `api_key = null`
- **THEN** outbound requests omit the Authorization header

#### Scenario: Format=json is requested when a response_schema is supplied

- **WHEN** the extractor calls the chat client with a `response_schema`
- **THEN** the outbound JSON body contains `"format": "json"`
- **AND** the response is parsed as JSON before being returned

### Requirement: ProviderConfig block

The `opencg.yaml` config SHALL gain a `providers` section with sub-blocks `embeddings` and `chat`. Each sub-block carries `provider`, `model`, `base_url`, and optional `api_key`. The existing `ollama` block stays for backwards compatibility (its values populate `providers.embeddings` if `providers.embeddings` is absent). Environment overrides MUST work via `OPENCG__PROVIDERS__CHAT__MODEL` etc.

`provider` is the label under which the endpoint's calls are counted, priced and traced. `ollama` and `ollama-cloud` both use the Ollama adapter. When `provider` is `ollama` and the `base_url` host is `ollama.com` or one of its subdomains, the endpoint MUST resolve to `provider=ollama-cloud`, and the service MUST log the resolution once at start-up.

When `providers.chat` is absent, the config SHALL NOT invent a chat model: `providers.chat` stays unset, every chat-model feature is skipped, and the service MUST log one start-up warning naming the block to add.

#### Scenario: Defaults wire Cloud chat and local embeddings

- **WHEN** the project is cloned and only `.env.example` is copied to `.env`
- **THEN** `providers.embeddings` resolves to `provider=ollama, base_url=http://ollama:11434, model=nomic-embed-text, api_key=null`
- **AND** `providers.chat` resolves to `provider=ollama-cloud, base_url=https://ollama.com, model=gemma4:31b, api_key=<env-or-null>`

#### Scenario: Backwards compatibility with `ollama` block

- **WHEN** a deployment's `opencg.yaml` still has only the old `ollama:` block (no `providers:` section)
- **THEN** `providers.embeddings` is populated from `ollama.*`
- **AND** `providers.chat` is unset, so graph extraction and document understanding are skipped
- **AND** the service logs one warning at start-up saying a `providers.chat` block is needed to turn them on

#### Scenario: Legacy Cloud label resolved

- **WHEN** a deployment's `providers.chat` has `provider: ollama` and `base_url: https://ollama.com`
- **THEN** the chat endpoint resolves to `provider=ollama-cloud`
- **AND** the service logs the resolution once

#### Scenario: Env override for chat model

- **WHEN** `OPENCG__PROVIDERS__CHAT__MODEL` is set to `kimi-k2`
- **THEN** the chat client uses `kimi-k2` regardless of the YAML value

### Requirement: Unavailable chat model is reported

When the chat provider answers that the configured model does not exist (HTTP `404` or `410` from an Ollama endpoint), the adapter SHALL raise a model-unavailable error that existing best-effort callers still catch. The service MUST log one error per process naming the model, the provider and the `OPENCG__PROVIDERS__CHAT__MODEL` setting, MUST count every occurrence in `opencg_provider_errors_total` with `error_code="model_unavailable"`, and ingestion's `/readyz` MUST return `200` with a `warnings` list carrying the same message. Ingest MUST NOT fail because of it.

#### Scenario: Retired Cloud model

- **WHEN** `providers.chat.model` names a model Ollama Cloud has retired and ingestion runs
- **THEN** each chat call fails with a model-unavailable error and the document is ingested without extraction or understanding
- **AND** exactly one `ERROR` log line names the model and `OPENCG__PROVIDERS__CHAT__MODEL`
- **AND** `opencg_provider_errors_total{error_code="model_unavailable"}` equals the number of failed calls
- **AND** `GET /readyz` returns `200` with `status: ready` and a `warnings` entry naming the model

#### Scenario: No warning when the model works

- **WHEN** every chat call succeeds
- **THEN** `GET /readyz` returns `{"status": "ready"}` with no `warnings` field

#### Scenario: Other provider errors unchanged

- **WHEN** the chat provider times out or answers `500`
- **THEN** the error is handled as before and is not reported as model-unavailable

### Requirement: Multi-turn chat with tools

The pipeline's chat client SHALL send a list of messages with optional tool definitions to Ollama's `/api/chat`, and SHALL return the model's text, its tool calls with parsed arguments, its reasoning text when present, the stop reason, and tokens in and out. Unparseable tool arguments MUST be returned as an error the caller can show, not raised.

#### Scenario: Tool call parsed

- **WHEN** the provider returns a message with a `tool_calls` entry for `retrieve_for_context` with arguments `{"query": "loan limits"}`
- **THEN** the client returns one tool call named `retrieve_for_context` with those arguments

#### Scenario: Malformed arguments

- **WHEN** a tool call's arguments are a string that is not valid JSON
- **THEN** the client returns that tool call marked unparseable, with the raw text

### Requirement: Chat model capabilities

The pipeline SHALL read the chat model's capabilities from Ollama's `/api/show` once at start-up and SHALL request reasoning text (`think: true`) only when they include `thinking`. A failed capability read MUST be logged and treated as no `thinking`.

#### Scenario: Capability read fails

- **WHEN** `/api/show` returns an error at start-up
- **THEN** the pipeline starts, logs a warning, and sends no `think` flag

### Requirement: Chat model catalogue

The config loader SHALL accept an optional `providers.chat_models` map from model ID to an entry with `label`, `provider`, `base_url`, `model`, optional `api_key`, optional `tenants` (a list of tenant names) and optional `default`. Model IDs MUST consist of lowercase letters, digits and underscores. An entry's `provider` label SHALL resolve `ollama` at `ollama.com` to `ollama-cloud` as `providers.chat` does.

#### Scenario: Key from the environment

- **WHEN** `providers.chat_models.gemma_cloud` is configured without a key and `OPENCG__PROVIDERS__CHAT_MODELS__GEMMA_CLOUD__API_KEY` is set
- **THEN** the `gemma_cloud` client sends that key to its own `base_url` only

#### Scenario: Invalid model ID

- **WHEN** the catalogue has an entry with ID `Gemma-Cloud`
- **THEN** the service refuses to start and names the invalid ID

### Requirement: Implicit default chat model

When `providers.chat_models` is absent or empty and `providers.chat` has a model and base URL (and an API key when its provider is `ollama-cloud`), the catalogue SHALL contain exactly one entry, `default`, built from `providers.chat`, marked default and offered to every tenant. Otherwise the catalogue SHALL be empty and the chat route SHALL return 503 `sandbox_unavailable`.

#### Scenario: No catalogue configured

- **WHEN** the configuration sets `providers.chat` and no `providers.chat_models`
- **THEN** the catalogue holds one entry with ID `default`, the chat endpoint's provider and model, marked default and offered to every tenant

#### Scenario: Ollama Cloud default without a key

- **WHEN** no `providers.chat_models` is configured and `providers.chat` is Ollama Cloud with no API key
- **THEN** the catalogue is empty and `POST /sandbox/chat` returns 503 `sandbox_unavailable`

### Requirement: Chat models per tenant

A catalogue entry with a `tenants` list SHALL be offered only to callers whose identity carries one of those tenants; an entry without one SHALL be offered to every tenant. A tenant's default SHALL be the entry marked `default` among those offered to it, or else the first offered entry in configuration order. The config loader MUST refuse to start when two entries marked `default` could both be offered to one tenant.

#### Scenario: Model limited to one tenant

- **WHEN** entry `qwen_local` lists `tenants: [acme]` and a caller's tenant is `default`
- **THEN** `qwen_local` is not offered to that caller

#### Scenario: Environment-only entries have a deterministic order

- **WHEN** entries exist only as environment variables, or some in the file and others only as environment variables
- **THEN** configuration order is the file's entries in file order, then the environment-only entries sorted by ID, and an unmarked default is the first of them

#### Scenario: Conflicting defaults

- **WHEN** two entries are marked `default` and neither has a `tenants` list
- **THEN** the service refuses to start and names both entries

### Requirement: Chat model capabilities per entry

At start-up the pipeline SHALL read each entry's capabilities as it reads the single chat model's. A successful read without `tools` SHALL mark the entry unavailable with reason `no_tool_calling`. A failed read MUST be logged, MUST leave the entry available with no reasoning text and `tools` unknown, and MUST NOT stop the pipeline from starting. An explicit entry for `ollama-cloud` with no API key SHALL be unavailable with reason `not_configured`.

#### Scenario: One model's endpoint is down

- **WHEN** the catalogue has two entries and the first entry's capability read fails at start-up
- **THEN** the pipeline starts, logs a warning naming the first entry, keeps both entries available, and requests no reasoning text from the first

#### Scenario: Model without tool calling

- **WHEN** an entry's capabilities do not include `tools`
- **THEN** the entry is marked unavailable with reason `no_tool_calling`

#### Scenario: Implicit default without tool calling

- **WHEN** no `providers.chat_models` is configured and the capability read of `providers.chat` succeeds without `tools`
- **THEN** the `default` entry is listed as unavailable with reason `no_tool_calling` and `POST /sandbox/chat` without a `model` returns 422 `sandbox_model_unavailable`
