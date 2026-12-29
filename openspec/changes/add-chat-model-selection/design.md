## Context

`add-answer-sandbox` added `POST /sandbox/chat`, a tool loop on the pipeline's single chat client built from `providers.chat`, and the admin UI's Chat page (`/chat`, in the Test section). `add-agent-sandbox` added `POST /sandbox/agent` and the Agent page (`/agent`), which run on the same client. The owner asked (2026-12-11) that chat offer a choice of models, drawn from the models configured for the caller's tenant, and decided later that the Agent page gets the same choice (D10).

Today openCG has one configuration file per deployment, a `tenant` setting (`default`), and a tenant on every caller's identity, taken from the token. There is no per-tenant configuration store; `add-multi-tenancy` (Next) owns that. The config loader applies `OPENCG__SECTION__KEY` environment overrides onto nested maps, with lowercased path segments.

## Goals / Non-Goals

**Goals:**

- An operator lists several chat models in configuration and says which tenants may use each.
- A user on the Chat or Agent page picks one of their tenant's models per question or run and sees which model answered.
- The server, not the browser, decides which models a caller may use; keys and endpoints never reach the browser.
- A deployment that configures nothing behaves as the answer sandbox describes, with one difference: a model whose capability read succeeds and omits `tools` is refused (D5).

**Non-Goals:**

- Choosing models for ingest-time extraction, re-extraction, the benchmark or the intent classifier.
- Per-role model restrictions (see open questions).
- Tenant administration or per-tenant configuration storage (`add-multi-tenancy`).
- Comparing two models side by side in one view (`add-comparison-demo` may do this later).
- New adapters. Non-Ollama endpoints arrive with `add-provider-adapters`.

## Decisions

### D1. A catalogue map beside `providers.chat`

`providers.chat_models` is a map from model ID to entry:

```yaml
providers:
  chat:                       # unchanged: extraction and the implicit default
    provider: ollama-cloud
    base_url: https://ollama.com
    model: gemma4:31b
  chat_models:
    gemma_cloud:
      label: Gemma 4 31B (Ollama Cloud)
      provider: ollama-cloud
      base_url: https://ollama.com
      model: gemma4:31b
      default: true
    qwen_local:
      label: Qwen 3 14B (local)
      provider: ollama
      base_url: http://ollama:11434
      model: qwen3:14b
      tenants: [default]
```

A map, not a list, so each entry's key can be set from the environment: `OPENCG__PROVIDERS__CHAT_MODELS__GEMMA_CLOUD__API_KEY` (the loader lowercases segments, so IDs use lowercase letters, digits and `_`; validation rejects anything else). An entry reuses `ProviderEndpoint`'s fields and its `ollama`-to-`ollama-cloud` label resolution, so metrics and pricing work unchanged.

With `chat_models` absent or empty, the catalogue is one entry, `default`, built from `providers.chat` and marked default, but only when the answer sandbox's `chat_configured` check passes (a model and base URL, and an API key for `ollama-cloud`). The loader always fills `providers.chat`, so without that check an Ollama Cloud default with no key would be offered; instead the catalogue is empty and the chat route returns 503 `sandbox_unavailable`, as in the answer sandbox. An explicit entry that fails the same check is listed as unavailable with reason `not_configured`, so the operator sees it.

Alternatives: a list of entries (can't be overridden per entry from the environment); reusing `providers.chat` as a list (breaks extraction and every existing config).

### D2. Tenant scoping in configuration, checked on every request

An entry's optional `tenants` list names the tenants that may use it; no list means every tenant. The pipeline filters by the tenant on the caller's resolved identity, the same tenant every other route uses, on both `GET /sandbox/models` and `POST /sandbox/chat`. A tenant's default is the entry marked `default: true` that the tenant may use; if none is marked, the first such entry in file order. Validation at start-up refuses two defaults that a single tenant could both see. **Order.** Configuration order is the file's order, then entries that exist only as environment variables (`OPENCG__PROVIDERS__CHAT_MODELS__<ID>__*`, which carry no order) sorted by ID; the loader applies env overrides onto the file's map, so a file entry that an env var also touches keeps its file position. `GET /sandbox/models` lists the tenant's default first, then the rest in that order; the unmarked-default fallback is the first entry in that same order, so both are deterministic wherever the config came from.

A tenant with no usable model gets an empty list, and the chat route returns 503 `sandbox_unavailable` for it, as the answer sandbox does when no chat provider is configured.

Alternatives: per-model OPA rules (puts model availability, which is configuration, into policy data and needs a new revision for each model change); per-tenant config files (that is `add-multi-tenancy`'s job).

### D3. Models are chosen per question or run

The `model` field travels on each `POST /sandbox/chat` and `POST /sandbox/agent` request. A conversation may switch models between questions; the history is plain text, so any model can continue it. Each answer records its model, so switching mid-conversation is visible. The choice is kept in the browser tab's state only, matching the answer sandbox's rule of no stored transcripts.

### D4. Refuse before spending

The route resolves the model before rate limiting counts the question and before any model call. Unknown ID, a model not offered to the caller's tenant, or a model unavailable after its capability read: 422 with code `sandbox_model_unavailable` and the ID in the message. The refusal does not say whether the ID exists for another tenant: an ID the caller's tenant can't use gets the same answer as one that doesn't exist.

### D5. Capabilities per model, read once

At start-up the pipeline reads each entry's capabilities the way the answer sandbox reads its one model's (`/api/show`), concurrently, with the existing timeout. `tools` is required for the sandbox's agent loop; `thinking` turns on reasoning text for that model, as in the answer sandbox. A read that succeeds without `tools` marks that model unavailable with reason `no_tool_calling`; the answer sandbox never checked, so this is the one change for a deployment that configures nothing, and it refuses a model whose loop could not cite anyway. A failed read is handled as the answer sandbox handles it (`OllamaChat.capabilities` returns an empty set and logs a warning): the model stays available, with `thinking` off and `tools` reported as `null` (unknown); the others are unaffected and the pipeline still starts. Models are not re-read while running; restarting the pipeline re-reads them. The list route reports `available` and, if not, the reason, so the picker can show it.

### D6. Adapters

An entry is a `ProviderEndpoint`, so it may set `adapter` as `providers.chat` can (`add-provider-adapters` is merged). The sandbox's tool loop is built on Ollama's `/api/chat`, so only Ollama-family entries are usable today; an entry on another adapter is listed as unavailable with reason `no_tool_calling` until that adapter serves tools, and its capabilities then come from configuration (`capabilities: [tools]`) for adapters that can't report them.

### D7. The list route exposes no secrets

`GET /sandbox/models` returns `id`, `label`, `provider`, `model`, `default`, `available`, `unavailable_reason`, `tools`, `thinking` and `priced` (whether `pricing.py` has an entry). Never `base_url` or `api_key`. A unit test asserts the serialised response contains neither field nor the configured key's value.

### D8. Accounting is already per model

Every model call already records `opencg_tokens_total{stage,model,provider,tenant,direction}` and span attributes from the client that made it, so a chosen model is counted and priced under its own labels without new metrics. The sandbox's turn counter stays per outcome. The requests dashboard's "Sandbox model tokens" panel (`infra/grafana/dashboards/opencg-requests.json`) already sums `opencg_tokens_total{stage="sandbox_answer"}` by `(model, direction)`, so the change adds no dashboard query. An unpriced model shows its cost as "unpriced" in the trace, not zero.

### D9. The picker

A shared `ModelPicker` select (Chat page composer; Agent page run form), preselecting the tenant default when it is available and otherwise the first available model: label, a "default" tag, and disabled options for unavailable models with the reason as their description. It loads from the proxy route on page load; both pages use the same component and the same route handler. With exactly one model it renders that model's label as text instead of a select. Each answer's header, and the agent report's header, shows the model's label. The component has stories for one model, several, and one unavailable, and passes the Storybook accessibility gate.

### D10. The Agent page shares the catalogue, the check and the picker

The owner decided (2026-12-15) that the Agent page takes the model choice too. Both routes already share one chat client and the same Ollama tool loop, so the change adds no second mechanism:

- `SandboxAgentRequest` gains the same optional `model` ID as `SandboxChatRequest`.
- `sandbox/models.py` exposes one `resolve_model(state, identity, model_id)` that applies the tenant filter, the default fallback and the availability check (D2, D4, D5). `sandbox_chat` and `sandbox_agent` both call it, so the allowlist and the entitlement check cannot drift. It runs after the request-shape checks and before the rate-limit admission, so a refused model counts against neither limit.
- `run_agent` takes its chat client from the resolved entry, as the chat loop does, and its `start` event (`mode: "agent"`) carries the same `id`, `label`, `provider` and `model` fields. Tokens, spans and cost use the chosen entry's labels (D8).
- The Agent page loads the same `GET /sandbox/models` route and renders the same `ModelPicker`, inside `AgentRunForm`; `AgentReport` shows the model's label. Rate limits stay as they are: `agent_runs_per_hour` for agent runs and `turns_per_hour` for questions, each per principal across all models.
- The list route is allowed to a caller holding `sandbox.chat` OR `sandbox.agent` (decided by the owner, 2026-12-22): a user allowed on the Agent page but not on the Chat page still gets the model picker. See D11 for how this is enforced. No new OPA action, data or revision.

### D11. One list route, allowed by either sandbox action

The owner decided on 2026-12-22 that `GET /sandbox/models` is readable by a caller holding `sandbox.chat` or `sandbox.agent`, because both pages show the picker.

`ROUTE_ACTIONS` maps each route to exactly one action name, and the guard asks OPA about that one name. Three options were weighed:

- **An "any of" form in the guard (chosen).** `ROUTE_ACTIONS` maps the route to the single name `sandbox.models`, which stays a bounded label for metrics, audit rows and `route_action_of`. A small `ANY_OF_ACTIONS` map in `security.py` expands it to `("sandbox.chat", "sandbox.agent")`; the guard asks OPA for each in turn and allows on the first allow. OPA still makes every decision, from the same `data.actions` roles, so an operator who narrows `sandbox.chat` or `sandbox.agent` in data changes the list route's audience with no second place to edit. Policy files, data and revision are untouched. When both are denied the response and the access-audit row are those of the last denial, under the action `sandbox.models`. The route-coverage test is unchanged: the route is in `ROUTE_ACTIONS`.
- **A dedicated OPA rule.** A derived `sandbox.models` action in Rego that allows when either role list matches. It makes one OPA call, but it changes a policy and its revision (and the Helm copy of it), and it puts a derived action beside the data-driven ones, for one route.
- **A route-level check.** The handler would ask OPA itself. It bypasses the guard, so the denial would skip the access-audit row and the bounded-action metrics every other route gets.

The guard is shared with the ingestion service, which has no "any of" action, so it behaves as before.

## Risks / Trade-offs

- **[Users pick an expensive model for everything]** → per-principal rate limits still apply across models, the default is the operator's choice, the dashboard splits tokens by model, and an operator can limit a model to some tenants or remove it.
- **[A hosted model receives confidential fragments]** → only the fragments the caller may read, as with any chat model today; the docs say so, and `tenants` keeps a hosted model away from a tenant whose data must stay local.
- **[A model can't do tool calls well even though it reports `tools`]** → the trace shows a tool-less answer as uncited, exactly as the answer sandbox does for its model.
- **[Model availability changes while running]** → capabilities are read at start-up only; a model whose endpoint fails mid-run produces the provider error the answer sandbox already handles. Restarting re-reads.
- **[Tenant IDs in configuration drift from those in tokens]** → validation can't know the issuer's tenants; a model limited to a misspelt tenant is offered to nobody, and the pipeline logs each model's tenant list at start-up.

## Migration Plan

Additive. No schema change, no OPA change (D11 expands the route's action in the pipeline guard). Deployments without `chat_models` get the implicit `default` entry and no visible change except the model label on each answer. Rolling back removes the list route and both pickers; configured `chat_models` blocks are then ignored by the old loader, which drops unknown keys.

## Open Questions

- Should some models be limited by role as well as tenant (for example, a large model for admins only)? That belongs in OPA as a model-scoped `sandbox.chat` decision. Left out until the owner asks; the route structure leaves room for it.
- Should the picker remember the last choice across tabs (per-user `localStorage`)? Proposed: no, to match the answer sandbox's no-persistence rule; trivial to add later.
