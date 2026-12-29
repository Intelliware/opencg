## ADDED Requirements

### Requirement: Agent model choice

`POST /sandbox/agent` SHALL accept an optional `model` ID and SHALL resolve it with the same catalogue, tenant filter and availability check as `POST /sandbox/chat`. Without one, the run SHALL use the caller's tenant default, and every model call for the run SHALL go to the chosen entry. The `start` event (`mode: "agent"`) SHALL carry the chosen model's `id`, `label`, `provider` and `model`, and tokens, spans and cost SHALL be recorded under the chosen entry's `provider` and `model`.

#### Scenario: Chosen model runs the agent

- **WHEN** `bob` sends `POST /sandbox/agent` with `model: "qwen_local"` and that entry is offered to bob's tenant and available
- **THEN** every model call for that run goes to `qwen_local`'s endpoint and model, and the `start` event names it

#### Scenario: Default when none chosen

- **WHEN** an agent request has no `model` field
- **THEN** the run uses the entry that is default for the caller's tenant

### Requirement: Agent model refusal

The agent route SHALL resolve the model before counting the run against the agent-run limit and before any model call, and SHALL return 422 `sandbox_model_unavailable` when the ID is unknown, not offered to the caller's tenant, or unavailable, with the same body for an ID that exists only for another tenant as for one that does not exist. When no model is offered to the caller's tenant, it SHALL return 503 `sandbox_unavailable`.

#### Scenario: Disallowed model

- **WHEN** a caller in tenant `default` sends `POST /sandbox/agent` with `model: "acme_only"`, an entry offered only to tenant `acme`
- **THEN** the route returns 422 `sandbox_model_unavailable` with no model call, the run does not count against the caller's hourly agent-run limit, and the body is the same as for an unknown ID

#### Scenario: Unavailable model

- **WHEN** an agent request names a model whose capability read succeeded without `tools`
- **THEN** the route returns 422 `sandbox_model_unavailable` with no model call
