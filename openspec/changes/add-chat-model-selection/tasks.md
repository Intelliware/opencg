## 1. Roadmap and prerequisites

- [x] 1.1 Add the `add-chat-model-selection` roadmap item to the Next band with Status `proposed` and Owner `emphilip`, in this pull request; `make check-roadmap` passes.
- [ ] 1.2 Once the owner approves, set the item to `in-progress`; `make check-roadmap` passes.
- [ ] 1.3 Before phase 3, confirm `add-answer-sandbox` is on the base (it is merged): `sandbox/routes.py`, `loop.py`, `build_sandbox_chat` in `app.py` and the Chat page at `/chat` exist, and `POST /sandbox/agent` shares the engine. If they changed shape since this proposal, revise this change through OpenSpec first.

## 2. Configuration

- [ ] 2.1 Add `ChatModelEntry` (endpoint fields plus `label`, `tenants`, `default`) and `ProvidersCfg.chat_models` to `opencg_shared/config.py`, reusing `ProviderEndpoint`'s label resolution (D1).
- [ ] 2.2 Validation: model IDs of lowercase letters, digits and underscores; conflicting defaults for any one tenant refused, naming the entries (D2).
- [ ] 2.3 Build the implicit `default` entry from `providers.chat` when the map is absent or empty.
- [ ] 2.4 Tests: implicit default, env-var key per entry, invalid ID, conflicting defaults, tenant default fallback to the first offered entry.
- [ ] 2.5 A commented `chat_models` example in `opencg.yaml` and a commented key line in `.env.example`.

## 3. Pipeline

- [ ] 3.1 Add `sandbox/models.py`: build one chat client per entry, read capabilities concurrently at start-up, mark `no_tool_calling` and `not_configured`, leave an entry whose read fails available with no thinking, build the implicit `default` only when `chat_configured` passes, filter by tenant (D1, D2, D5).
- [ ] 3.2 Add `GET /sandbox/models` and its `ROUTE_ACTIONS` entry (`sandbox.chat`); serialise without `base_url` or `api_key` (D7).
- [ ] 3.3 Resolve `model` on `POST /sandbox/chat` before the rate-limit counter and any model call; 422 `sandbox_model_unavailable` with one body for unknown and other-tenant IDs; 503 when the tenant has no model (D4).
- [ ] 3.4 Run the loop on the chosen entry's client; put `id`, `label`, `provider` and `model` on the `start` event; mark unpriced cost (D8).
- [ ] 3.5 Wire types: `SandboxModel` and the request's `model` field in `opencg_shared/types.py` and `packages/shared`.
- [ ] 3.6 Unit tests: list filtering and order, no secrets in the serialised list (asserting the key's value is absent), 403 without `sandbox.chat`, each 422 case with no model call and no rate-limit count, a capability-read failure for one entry (still available, no thinking), the implicit default refused for Ollama Cloud with no key (503) and for a successful read without `tools` (422), tokens labelled by the chosen model.

## 4. Admin UI

- [ ] 4.1 Proxy route handler for `GET /sandbox/models`.
- [ ] 4.2 `ModelPicker` in `src/components/` with stories (one model, several, one unavailable) and unit tests, including preselecting the first available model when the default is unavailable (D9).
- [ ] 4.3 The Chat page sends the chosen model with each question, keeps it in tab state only, and shows the model's label on each answer.
- [ ] 4.4 `make storybook-a11y` passes in both themes.

## 5. Stack tests

- [ ] 5.1 The smoke chat stub answers for two model names; the smoke test configures two catalogue entries, asks on the non-default one, and checks the `start` event's model and the token metric's `model` label.
- [ ] 5.2 An e2e spec as `bob` chooses the non-default model and sees its label on the answer.
- [ ] 5.3 `make smoke` and `make e2e` pass against the live stack.

## 6. Docs and close-out

- [ ] 6.1 `docs/OPERATIONS.md`: configuring chat models and tenants, keys from the environment, what a hosted model receives, and cost.
- [ ] 6.2 `docs/API.md` (`GET /sandbox/models`, the `model` field, the new error code) and `docs/ADMIN_UI.md` (the picker); `make check-docs` passes.
- [ ] 6.3 `CHANGELOG.md` entry.
- [ ] 6.4 Accept `adapter` and configured `capabilities` on entries with a test (D6; `add-provider-adapters` is merged).
- [ ] 6.5 `openspec validate add-chat-model-selection --strict` passes; after `add-answer-sandbox` archives, archive this change and delete its roadmap item in the same PR.
