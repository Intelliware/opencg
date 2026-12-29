## 1. Roadmap and prerequisites

- [x] 1.1 Add the `add-chat-model-selection` roadmap item to the Next band with Status `proposed` and Owner `emphilip`, in this pull request; `make check-roadmap` passes.
- [x] 1.2 Once the owner approves, set the item to `in-progress`; `make check-roadmap` passes. Approved 2026-12-22 (owner: models list visible to both Chat and Agent users). Verified: `make check-roadmap`.
- [x] 1.3 Before phase 3, confirm `add-answer-sandbox` is on the base (it is merged): `sandbox/routes.py`, `loop.py`, `build_sandbox_chat` in `app.py` and the Chat page at `/chat` exist, and `POST /sandbox/agent` and the Agent page (`/agent`) share the engine. If they changed shape since this proposal, revise this change through OpenSpec first. Verified: `sandbox/routes.py`, `loop.py`, the Chat page (`/chat`) and Agent page (`/agent`) exist on the merged base, and both routes share the engine; no shape change, so no revision.
- [x] 1.4 The roadmap item's Scope names the Agent page too, in this pull request; keep it in step with this change.

## 2. Configuration

- [x] 2.1 Add `ChatModelEntry` (endpoint fields plus `label`, `tenants`, `default`) and `ProvidersCfg.chat_models` to `opencg_shared/config.py`, reusing `ProviderEndpoint`'s label resolution (D1). Verified: `test_config.py` (label resolution, order, per-entry env key).
- [x] 2.2 Validation: model IDs of lowercase letters, digits and underscores; conflicting defaults for any one tenant refused, naming the entries (D2). Verified: `test_config.py` (invalid IDs, conflicting defaults naming both entries, disjoint defaults allowed).
- [x] 2.3 Build the implicit `default` entry from `providers.chat` when the map is absent or empty. Verified: `test_config.py::test_chat_models_absent_builds_the_implicit_default`; `chat_configured` gating in `test_sandbox_startup.py`.
- [x] 2.4 Tests: implicit default, env-var key per entry, invalid ID, conflicting defaults, tenant default fallback to the first offered entry. Verified: `test_config.py` and `test_sandbox_models.py` (tenant default fallback).
- [x] 2.5 A commented `chat_models` example in `opencg.yaml` and a commented key line in `.env.example`. Comments and placeholders only in `opencg.yaml` and `.env.example`; `check-service-env.py` run.

## 3. Pipeline

- [x] 3.1 Add `sandbox/models.py`: build one chat client per entry, read capabilities concurrently at start-up, mark `no_tool_calling` and `not_configured`, leave an entry whose read fails available with no thinking, build the implicit `default` only when `chat_configured` passes, filter by tenant (D1, D2, D5). Verified: `test_sandbox_startup.py` (not_configured, no_tool_calling, failed read stays available, implicit default only when configured).
- [x] 3.2 Add `GET /sandbox/models` and its `ROUTE_ACTIONS` entry (`sandbox.models`, an "any of" action the guard expands to `sandbox.chat` or `sandbox.agent`, D11); serialise without `base_url` or `api_key` (D7). Verified: `test_sandbox_models.py` (list, order, no secrets, either-action rule).
- [x] 3.3 Resolve `model` on `POST /sandbox/chat` before the rate-limit counter and any model call; 422 `sandbox_model_unavailable` with one body for unknown and other-tenant IDs; 503 when the tenant has no model (D4). Verified: `test_sandbox_models.py` (422 with one body, no model call, no limiter count; 503).
- [x] 3.3a Add one `resolve_model(state, identity, model_id)` in `sandbox/models.py` and call it from both `sandbox_chat` and `sandbox_agent`, after the request-shape checks and before `_admit` (D10); `SandboxAgentRequest` gains `model`. Verified: `resolve_model` is called by both routes before `_admit`; agent tests in `test_sandbox_models.py`.
- [x] 3.4 Run the loop on the chosen entry's client, and `run_agent` likewise; put `id`, `label`, `provider` and `model` on the `start` event of both modes; mark unpriced cost (D8). Verified: `start` carries `id`, `label`, `provider`, `model` in both modes; token labels by chosen model in tests. Unpriced cost is already marked by `pricing.py` (`priced` on the list).
- [x] 3.5 Wire types: `SandboxModel` and the `model` field on `SandboxChatRequest` and `SandboxAgentRequest` in `opencg_shared/types.py` and `packages/shared`. Verified: `SandboxModel` and `model` fields in `types.py` and `packages/shared/src/index.ts`.
- [x] 3.6 Unit tests: list filtering and order, no secrets in the serialised list (asserting the key's value is absent), 403 with neither `sandbox.chat` nor `sandbox.agent`, and 200 with only one of them (agent-only, chat-only, both), each 422 case with no model call and no rate-limit count, a capability-read failure for one entry (still available, no thinking), the implicit default refused for Ollama Cloud with no key (503) and for a successful read without `tools` (422), tokens labelled by the chosen model. Repeat the resolution cases for `POST /sandbox/agent`: chosen model used, other-tenant and unknown IDs refused with the same body and no `agent_runs` count, default when none chosen, and `start` carrying the model. Verified: `test_sandbox_models.py` (agent-only, chat-only, both 200; neither 403 with a `sandbox.models` deny row), plus the existing suites.

## 4. Admin UI

- [x] 4.1 Proxy route handler for `GET /sandbox/models`. Verified: `route.test.ts` (list passthrough, refusal status, 502, auth error); it forwards the pipeline's answer, so an Agent-only user gets the list.
- [x] 4.2 `ModelPicker` in `src/components/` with stories (one model, several, one unavailable) and unit tests, including preselecting the first available model when the default is unavailable (D9). Verified: `ModelPicker.test.tsx` (one model as text, several, unavailable disabled with reason, empty, `preselectModel` falls back to the first available, hook loads and degrades); stories for one, several, one unavailable.
- [x] 4.3 The Chat page sends the chosen model with each question, keeps it in tab state only, and shows the model's label on each answer. Verified: `SandboxChat.test.tsx` (chosen model sent, label shown on the answer, no `model` when the list is empty).
- [x] 4.3a The Agent page: `AgentRunner` loads the models, `AgentRunForm` renders the shared `ModelPicker` and sends `model` with the run, `AgentReport` shows the label; update `AgentRunForm.stories.tsx`, `AgentReport.stories.tsx` and `AgentRunner.test.tsx`. Verified: `AgentRunner.test.tsx` (picker, `model` sent, label on the report header, none when the list is empty); stories updated for `AgentRunForm`, `AgentReport`, `AgentRunner`. The list route accepts either action, so an Agent-only user gets the picker.
- [x] 4.4 `make storybook-a11y` passes in both themes. Verified: 305 passed, including the new `ModelPicker`, `AgentRunForm`, `AgentReport` and `SandboxChat` stories.

## 5. Stack tests

- [x] 5.1 The smoke chat stub answers for two model names; the smoke test configures two catalogue entries, asks on the non-default one, and checks the `start` event's model on both `/sandbox/chat` and `/sandbox/agent`, and the token metric's `model` label. Written; CI runs it. The stub answers for `smoke-chat` and `smoke-chat-alt` and counts requests per model; the smoke overlay configures `smoke_chat` (default) and `smoke_alt` through `OPENCG__PROVIDERS__CHAT_MODELS__*` variables; the new step asks both routes on `smoke_alt`, checks `start`, the stub's per-model count, the unknown-model 422 and the token metric label. `bash -n` and the YAML parse pass.
- [x] 5.2 An e2e spec as `bob` chooses the non-default model and sees its label on the answer; a second does the same on the Agent page. Written; CI runs it. Specs as `bob` in `e2e/chat.spec.ts` and `e2e/agent.spec.ts`; `pnpm typecheck` (including e2e) passes.
- [x] 5.3 `make smoke` and `make e2e` pass against the live stack. (Done locally on 2026-12-28 at `development` `035834da`, which includes #47, on a fresh volume in `oidc` mode: `make smoke` passed, including "chat and agent ran on smoke_alt ... an unknown model is refused with 422"; `make e2e` passed 141 with 2 skipped, including both "a reader chooses the non-default model" tests on Chat and Agent.)

## 6. Docs and close-out

- [x] 6.1 `docs/OPERATIONS.md`: configuring chat models and tenants, keys from the environment, what a hosted model receives, and cost. Verified: `make check-docs` ("Choosing chat models").
- [x] 6.2 `docs/API.md` (`GET /sandbox/models`, the `model` field on both routes, the new error code) and `docs/ADMIN_UI.md` (the picker on both pages); `make check-docs` passes. Verified: `make check-docs`.
- [x] 6.3 `CHANGELOG.md` entry.
- [x] 6.4 Accept `adapter` and configured `capabilities` on entries with a test (D6; `add-provider-adapters` is merged). Verified: `test_config.py::test_chat_model_accepts_adapter_and_configured_capabilities` and the adapter-must-serve-chat refusal.
- [x] 6.5 `openspec validate add-chat-model-selection --strict` passes; after `add-answer-sandbox` and `add-agent-sandbox` archive, archive this change and delete its roadmap item in the same PR. (Done: valid; `add-answer-sandbox` and `add-agent-sandbox` were archived on 2026-12-15; this change was archived on 2026-12-29.)

## Disposition at archive (2026-12-29)

| Task | Disposition |
|---|---|
| 5.3 Smoke and e2e on the live stack | Done locally on 2026-12-28 |
| 6.5 Validate and archive | Done |
