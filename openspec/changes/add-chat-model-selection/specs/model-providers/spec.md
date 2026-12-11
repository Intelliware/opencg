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

When `providers.chat_models` is absent or empty, the catalogue SHALL contain exactly one entry, `default`, built from `providers.chat`, marked default and offered to every tenant.

#### Scenario: No catalogue configured

- **WHEN** the configuration sets `providers.chat` and no `providers.chat_models`
- **THEN** the catalogue holds one entry with ID `default`, the chat endpoint's provider and model, marked default and offered to every tenant

### Requirement: Chat models per tenant

A catalogue entry with a `tenants` list SHALL be offered only to callers whose identity carries one of those tenants; an entry without one SHALL be offered to every tenant. A tenant's default SHALL be the entry marked `default` among those offered to it, or else the first offered entry in configuration order. The config loader MUST refuse to start when two entries marked `default` could both be offered to one tenant.

#### Scenario: Model limited to one tenant

- **WHEN** entry `qwen_local` lists `tenants: [acme]` and a caller's tenant is `default`
- **THEN** `qwen_local` is not offered to that caller

#### Scenario: Conflicting defaults

- **WHEN** two entries are marked `default` and neither has a `tenants` list
- **THEN** the service refuses to start and names both entries

### Requirement: Chat model capabilities per entry

At start-up the pipeline SHALL read each catalogue entry's capabilities as it reads the single chat model's. An entry is available only when its capabilities include `tools`. A failed read MUST be logged, MUST mark only that entry unavailable with reason `capabilities_unknown`, and MUST NOT stop the pipeline from starting.

#### Scenario: One model's endpoint is down

- **WHEN** the catalogue has two entries and the first entry's capability read fails at start-up
- **THEN** the pipeline starts, logs a warning naming the first entry, marks it unavailable with reason `capabilities_unknown`, and keeps the second available

#### Scenario: Model without tool calling

- **WHEN** an entry's capabilities do not include `tools`
- **THEN** the entry is marked unavailable with reason `no_tool_calling`
