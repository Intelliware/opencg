## 1. Roadmap and prerequisites

- [x] 1.1 Add the `add-chat-model-selection` roadmap item to the Next band with Status `proposed` and Owner `emphilip`, in this pull request; `make check-roadmap` passes.
- [x] 1.2 Once the owner approves, set the item to `in-progress`; `make check-roadmap` passes. Approved 2026-12-22 (owner: models list visible to both Chat and Agent users). Verified: `make check-roadmap`.
- [ ] 1.3 Before phase 3, confirm `add-answer-sandbox` is on the base (it is merged): `sandbox/routes.py`, `loop.py`, `build_sandbox_chat` in `app.py` and the Chat page at `/chat` exist, and `POST /sandbox/agent` and the Agent page (`/agent`) share the engine. If they changed shape since this proposal, revise this change through OpenSpec first.
- [x] 1.4 The roadmap item's Scope names the Agent page too, in this pull request; keep it in step with this change.

## 2. Configuration

- [ ] 2.1 Add `ChatModelEntry` (endpoint fields plus `label`, `tenants`, `default`) and `ProvidersCfg.chat_models` to `opencg_shared/config.py`, reusing `ProviderEndpoint`'s label resolution (D1).
- [ ] 2.2 Validation: model IDs of lowercase letters, digits and underscores; conflicting defaults for any one tenant refused, naming the entries (D2).
- [ ] 2.3 Build the implicit `default` entry from `providers.chat` when the map is absent or empty.
- [ ] 2.4 Tests: implicit default, env-var key per entry, invalid ID, conflicting defaults, tenant default fallback to the first offered entry.
- [ ] 2.5 A commented `chat_models` example in `opencg.yaml` and a commented key line in `.env.example`.

## 3. Pipeline

- [ ] 3.1 Add `sandbox/models.py`: build one chat client per entry, read capabilities concurrently at start-up, mark `no_tool_calling` and `not_configured`, leave an entry whose read fails available with no thinking, build the implicit `default` only when `chat_configured` passes, filter by tenant (D1, D2, D5).
- [ ] 3.2 Add `GET /sandbox/models` and its `ROUTE_ACTIONS` entry (`sandbox.models`, an "any of" action the guard expands to `sandbox.chat` or `sandbox.agent`, D11); serialise without `base_url` or `api_key` (D7).
- [ ] 3.3 Resolve `model` on `POST /sandbox/chat` before the rate-limit counter and any model call; 422 `sandbox_model_unavailable` with one body for unknown and other-tenant IDs; 503 when the tenant has no model (D4).
- [ ] 3.3a Add one `resolve_model(state, identity, model_id)` in `sandbox/models.py` and call it from both `sandbox_chat` and `sandbox_agent`, after the request-shape checks and before `_admit` (D10); `SandboxAgentRequest` gains `model`.
- [ ] 3.4 Run the loop on the chosen entry's client, and `run_agent` likewise; put `id`, `label`, `provider` and `model` on the `start` event of both modes; mark unpriced cost (D8).
- [ ] 3.5 Wire types: `SandboxModel` and the `model` field on `SandboxChatRequest` and `SandboxAgentRequest` in `opencg_shared/types.py` and `packages/shared`.
- [ ] 3.6 Unit tests: list filtering and order, no secrets in the serialised list (asserting the key's value is absent), 403 with neither `sandbox.chat` nor `sandbox.agent`, and 200 with only one of them (agent-only, chat-only, both), each 422 case with no model call and no rate-limit count, a capability-read failure for one entry (still available, no thinking), the implicit default refused for Ollama Cloud with no key (503) and for a successful read without `tools` (422), tokens labelled by the chosen model. Repeat the resolution cases for `POST /sandbox/agent`: chosen model used, other-tenant and unknown IDs refused with the same body and no `agent_runs` count, default when none chosen, and `start` carrying the model.

## 4. Admin UI

- [ ] 4.1 Proxy route handler for `GET /sandbox/models`.
- [ ] 4.2 `ModelPicker` in `src/components/` with stories (one model, several, one unavailable) and unit tests, including preselecting the first available model when the default is unavailable (D9).
- [ ] 4.3 The Chat page sends the chosen model with each question, keeps it in tab state only, and shows the model's label on each answer.
- [ ] 4.3a The Agent page: `AgentRunner` loads the models, `AgentRunForm` renders the shared `ModelPicker` and sends `model` with the run, `AgentReport` shows the label; update `AgentRunForm.stories.tsx`, `AgentReport.stories.tsx` and `AgentRunner.test.tsx`.
- [ ] 4.4 `make storybook-a11y` passes in both themes.

## 5. Stack tests

- [ ] 5.1 The smoke chat stub answers for two model names; the smoke test configures two catalogue entries, asks on the non-default one, and checks the `start` event's model on both `/sandbox/chat` and `/sandbox/agent`, and the token metric's `model` label.
- [ ] 5.2 An e2e spec as `bob` chooses the non-default model and sees its label on the answer; a second does the same on the Agent page.
- [ ] 5.3 `make smoke` and `make e2e` pass against the live stack.

## 6. Docs and close-out

- [ ] 6.1 `docs/OPERATIONS.md`: configuring chat models and tenants, keys from the environment, what a hosted model receives, and cost.
- [ ] 6.2 `docs/API.md` (`GET /sandbox/models`, the `model` field on both routes, the new error code) and `docs/ADMIN_UI.md` (the picker on both pages); `make check-docs` passes.
- [ ] 6.3 `CHANGELOG.md` entry.
- [ ] 6.4 Accept `adapter` and configured `capabilities` on entries with a test (D6; `add-provider-adapters` is merged).
- [ ] 6.5 `openspec validate add-chat-model-selection --strict` passes; after `add-answer-sandbox` and `add-agent-sandbox` archive, archive this change and delete its roadmap item in the same PR.
