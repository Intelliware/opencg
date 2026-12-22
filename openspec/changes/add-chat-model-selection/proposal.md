## Why

Roadmap item: [`add-chat-model-selection`](../../../ROADMAP.md#add-chat-model-selection) (Now band, beside the Chat and Agent pages; it neither blocks the benchmark programme nor waits for it), added in this pull request at the owner's request (2026-12-11). The Chat page (`add-answer-sandbox`, merged) and the Agent page (`add-agent-sandbox`) each run the same Ollama tool loop on exactly one model: the deployment's `providers.chat`, `gemma4:31b` on Ollama Cloud by default. A tenant often has several chat models available: a cheap local model, a larger Cloud model, and later an OpenAI-compatible endpoint (`add-provider-adapters`, PR `add-provider-adapters`). Users can't pick between them, so nobody can see how a different model answers from the same context, and an operator can't offer a cheaper default with a stronger model on request.

This item is outside the Now band's benchmark programme and changes no retrieval behaviour. It does help that programme: the benchmark compares models on fixed questions, and the sandbox with a model picker lets a person replay one of those questions on each model and see why the answers differ.

## What Changes

- **A chat model catalogue in configuration.** A new optional `providers.chat_models` map, keyed by a short model ID. Each entry has a label, the usual endpoint fields (`provider`, `base_url`, `model`, `api_key`), an optional `tenants` list, and an optional `default: true`. Keys come only from configuration or `OPENCG__PROVIDERS__CHAT_MODELS__<ID>__API_KEY`. With no catalogue, there is one implicit entry, `default`, built from `providers.chat` only when the answer sandbox would serve it (a model and base URL, and a key for Ollama Cloud); otherwise the catalogue is empty and the chat route returns 503 `sandbox_unavailable`, as in the answer sandbox. A deployment that sets nothing behaves as the answer sandbox describes, except that a model whose capability read succeeds without `tools` is refused.
- **Models per tenant.** An entry with a `tenants` list is offered only to callers whose identity carries one of those tenants. An entry without one is offered to every tenant. The check runs in the pipeline on every request, not in the browser.
- **A list route.** `GET /sandbox/models` returns the models the caller's tenant may use: ID, label, provider label, model name, whether it is the default, whether it can call tools, whether it returns reasoning text, and whether it has a price. It never returns a base URL or key. It is allowed to a caller holding `sandbox.chat` or `sandbox.agent`, so a user on either page gets the picker.
- **A model per question or run.** `POST /sandbox/chat` and `POST /sandbox/agent` (the Agent page) each take an optional `model` ID, resolved by one shared check. A missing ID uses the tenant's default. An unknown ID, one the caller's tenant may not use, or one that can't call tools is refused with 422 `sandbox_model_unavailable` before any model call. The `start` trace event, the token metrics, the spans and the cost all carry the chosen model and provider.
- **Capabilities per model.** At start-up the pipeline reads each catalogue model's capabilities (`/api/show` for Ollama-family endpoints, as the answer sandbox does for its one model). A model whose read succeeds without `tools` is listed but marked unavailable, with the reason. A failed read is logged and, as in the answer sandbox, the model stays available with no reasoning text. An explicit entry that the answer sandbox's configuration check would reject (Ollama Cloud with no key) is listed as unavailable with reason `not_configured`.
- **A model picker on the Chat and Agent pages.** One shared `ModelPicker` component: a select control beside the question box (Chat) or in the run form (Agent) lists the tenant's models with their labels; the tenant default is preselected when available (otherwise the first available model), and unavailable models are shown disabled with the reason. Each answer, and each agent report, shows which model wrote it. The choice lasts for the browser tab only. With one model the picker is replaced by its label.
- **Unchanged:** ingest-time text extraction, re-extraction and the benchmark keep using `providers.chat`. Rate limits stay per principal across all models (questions per hour on chat, agent runs per hour on the agent route).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `model-providers`: the chat model catalogue, its tenant scoping and its per-model capability read.
- `answer-sandbox`: the model list route, the `model` field on the chat route and its refusal, and the chosen model in the trace and accounting.
- `agent-sandbox`: the same `model` field, refusal and accounting on the agent route.
- `admin-ui`: the model picker on the Chat and Agent pages and the model shown on each answer and report.

These add requirements to the capabilities `add-answer-sandbox` and `add-agent-sandbox` introduce, so this change archives after both.

## Impact

- **Shared config:** `opencg_shared/config.py` gains `ChatModelEntry` and `ProvidersCfg.chat_models`, with start-up validation (at most one default per tenant, IDs of lowercase letters, digits and underscores, so each can be set from the environment, no duplicate IDs). `opencg.yaml` gets a commented example; `.env.example` gets a commented key line.
- **Pipeline:** a `sandbox/models.py` catalogue (build clients, read capabilities, filter by tenant); `GET /sandbox/models` with a `ROUTE_ACTIONS` entry (`sandbox.models`) that the guard expands to `sandbox.chat` or `sandbox.agent` (D11); one `resolve_model` helper in `sandbox/models.py` is called by both `sandbox_chat` and `sandbox_agent` in `sandbox/routes.py` (same allowlist, same tenant check, same refusal); the chat loop and `run_agent` take their chat client from the catalogue.
- **Shared wire types:** `SandboxModel` and the `model` field on `SandboxChatRequest` and `SandboxAgentRequest` in `opencg_shared/types.py` and `packages/shared`.
- **Policy:** none. The existing `sandbox.chat` and `sandbox.agent` actions guard the routes, and the list route accepts either; no new OPA action, data or revision.
- **Admin UI:** a `ModelPicker` component with stories, a proxy route handler for `GET /sandbox/models`, and changes to the Chat page and answer header and to the Agent page (`AgentRunner`, `AgentRunForm`, `AgentReport`). Unit, story-accessibility and e2e coverage.
- **Metrics:** none new. `opencg_tokens_total` already carries `model` and `provider`, and the requests dashboard's "Sandbox model tokens" panel already sums by model, so the change adds no dashboard query.
- **Tests:** the same cases on both routes, config validation, tenant filtering, capability-read failure (still available), the implicit default's configuration check, the 422 refusal, a two-model smoke check with the chat stub serving two model names, and an e2e spec choosing a non-default model.
- **Docs:** `docs/OPERATIONS.md` (configuring chat models and tenants, and the cost of offering larger models), `docs/API.md` (the new route and field), `docs/ADMIN_UI.md` (the picker), `CHANGELOG.md`.
- **Security:** endpoints and keys stay server-side. Choosing a hosted model sends the question and the retrieved fragments (all the classifications the caller may read) to that provider; the docs say so, and the catalogue's `tenants` list is how an operator keeps a hosted model away from a tenant.
- **Dependencies:** none added.
- **Depends on:** `add-answer-sandbox`, merged into `development`, and `add-agent-sandbox` (the Agent page's route). Works with the Ollama adapter alone. `add-provider-adapters` is merged, so a catalogue entry can also set `adapter`; see design D6.
- **Neighbouring items:**
  - `add-multi-tenancy` (Next) owns tenant administration. This change only reads the tenant from the caller's identity, as every route already does; it adds no tenant management.
  - `add-comparison-demo` (Now) compares benchmark arms; it could later reuse the picker but this change adds nothing to it.
  - `add-intent-classifier` and extraction keep their own single chat model.
