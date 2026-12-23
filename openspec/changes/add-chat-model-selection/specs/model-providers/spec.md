## ADDED Requirements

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
