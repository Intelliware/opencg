## ADDED Requirements

### Requirement: Sandbox model list

The pipeline SHALL serve `GET /sandbox/models`, allowed to a caller holding the `sandbox.chat` action or the `sandbox.agent` action, returning the catalogue entries offered to the caller's tenant, the tenant's default first and the rest in configuration order. Each item SHALL have `id`, `label`, `provider`, `model`, `default`, `available`, `unavailable_reason`, `tools`, `thinking` and `priced`. The response MUST NOT contain any entry's `base_url` or `api_key`.

#### Scenario: Two models offered

- **WHEN** `bob` in tenant `default` requests the list and two entries are offered to `default`, one marked default
- **THEN** the response lists both, the default first, then the other, with exactly one `default: true`

#### Scenario: No secrets in the list

- **WHEN** an entry has an API key configured
- **THEN** the serialised response contains no `base_url` or `api_key` field and not the key's value

#### Scenario: Caller with only the agent action

- **WHEN** a caller holding `sandbox.agent` but not `sandbox.chat` requests the list
- **THEN** the route returns the list

#### Scenario: Caller with only the chat action

- **WHEN** a caller holding `sandbox.chat` but not `sandbox.agent` requests the list
- **THEN** the route returns the list

#### Scenario: Caller with neither sandbox action

- **WHEN** a caller holding neither `sandbox.chat` nor `sandbox.agent` requests the list
- **THEN** the route returns 403

### Requirement: Sandbox model choice

`POST /sandbox/chat` SHALL accept an optional `model` ID. Without one, the question SHALL use the caller's tenant default, and every model call for the question SHALL go to the chosen entry.

#### Scenario: Chosen model answers

- **WHEN** `bob` sends a question with `model: "qwen_local"` and that entry is offered to bob's tenant and available
- **THEN** every model call for that question goes to `qwen_local`'s endpoint and model

#### Scenario: Default model

- **WHEN** a question has no `model` field
- **THEN** it uses the entry that is default for the caller's tenant

### Requirement: Sandbox model refusal

The route SHALL resolve the model before counting the question against rate limits and before any model call, and SHALL return 422 with code `sandbox_model_unavailable` when the ID is unknown, not offered to the caller's tenant, or unavailable. The refusal MUST be the same for an ID that exists only for another tenant as for one that does not exist. When no model is offered to the caller's tenant, the route SHALL return 503 `sandbox_unavailable`.

#### Scenario: Model from another tenant

- **WHEN** a caller in tenant `default` sends `model: "acme_only"`, an entry offered only to tenant `acme`
- **THEN** the route returns 422 `sandbox_model_unavailable` with no model call, the question does not count against the caller's hourly limit, and the response body is the same as for an unknown ID

#### Scenario: No model for the tenant

- **WHEN** no catalogue entry is offered to the caller's tenant
- **THEN** `POST /sandbox/chat` returns 503 `sandbox_unavailable` with no model call

### Requirement: Chosen model in the trace and accounting

The `start` event SHALL carry the chosen model's `id`, `label`, `provider` and `model`. Every model call for the question SHALL record tokens, spans and cost under the chosen entry's `provider` and `model`. A model with no price entry SHALL show its cost as unpriced, not zero.

#### Scenario: Tokens labelled by the chosen model

- **WHEN** a question runs on entry `qwen_local` with provider `ollama` and model `qwen3:14b`
- **THEN** `opencg_tokens_total{stage="sandbox_answer",provider="ollama",model="qwen3:14b"}` rises by that question's tokens

#### Scenario: Unpriced model

- **WHEN** a question runs on a model with no price entry
- **THEN** the trace's usage event marks the cost unpriced
