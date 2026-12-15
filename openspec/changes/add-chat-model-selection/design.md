## Context

`add-answer-sandbox` added `POST /sandbox/chat`, an agent loop on the pipeline's single chat client built from `providers.chat`, and the admin UI's Chat page (`/chat`, in the Test section). The owner asked (2026-12-11) that chat offer a choice of models, drawn from the models configured for the caller's tenant.

Today openCG has one configuration file per deployment, a `tenant` setting (`default`), and a tenant on every caller's identity, taken from the token. There is no per-tenant configuration store; `add-multi-tenancy` (Next) owns that. The config loader applies `OPENCG__SECTION__KEY` environment overrides onto nested maps, with lowercased path segments.

## Goals / Non-Goals

**Goals:**

- An operator lists several chat models in configuration and says which tenants may use each.
- A user on the Chat page picks one of their tenant's models per question and sees which model answered.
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

An entry's optional `tenants` list names the tenants that may use it; no list means every tenant. The pipeline filters by the tenant on the caller's resolved identity, the same tenant every other route uses, on both `GET /sandbox/models` and `POST /sandbox/chat`. A tenant's default is the entry marked `default: true` that the tenant may use; if none is marked, the first such entry in file order. Validation at start-up refuses two defaults that a single tenant could both see.

A tenant with no usable model gets an empty list, and the chat route returns 503 `sandbox_unavailable` for it, as the answer sandbox does when no chat provider is configured.

Alternatives: per-model OPA rules (puts model availability, which is configuration, into policy data and needs a new revision for each model change); per-tenant config files (that is `add-multi-tenancy`'s job).

### D3. Models are chosen per question

The `model` field travels on each `POST /sandbox/chat` request. A conversation may switch models between questions; the history is plain text, so any model can continue it. Each answer records its model, so switching mid-conversation is visible. The choice is kept in the browser tab's state only, matching the answer sandbox's rule of no stored transcripts.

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

A `ModelPicker` select in the Chat page's composer, preselecting the tenant default when it is available and otherwise the first available model: label, a "default" tag, and disabled options for unavailable models with the reason as their description. It loads from the proxy route on page load. With exactly one model it renders that model's label as text instead of a select. Each answer's header shows the model's label. The component has stories for one model, several, and one unavailable, and passes the Storybook accessibility gate.

## Risks / Trade-offs

- **[Users pick an expensive model for everything]** → per-principal rate limits still apply across models, the default is the operator's choice, the dashboard splits tokens by model, and an operator can limit a model to some tenants or remove it.
- **[A hosted model receives confidential fragments]** → only the fragments the caller may read, as with any chat model today; the docs say so, and `tenants` keeps a hosted model away from a tenant whose data must stay local.
- **[A model can't do tool calls well even though it reports `tools`]** → the trace shows a tool-less answer as uncited, exactly as the answer sandbox does for its model.
- **[Model availability changes while running]** → capabilities are read at start-up only; a model whose endpoint fails mid-run produces the provider error the answer sandbox already handles. Restarting re-reads.
- **[Tenant IDs in configuration drift from those in tokens]** → validation can't know the issuer's tenants; a model limited to a misspelt tenant is offered to nobody, and the pipeline logs each model's tenant list at start-up.

## Migration Plan

Additive. No schema change, no OPA change. Deployments without `chat_models` get the implicit `default` entry and no visible change except the model label on each answer. Rolling back removes the list route and the picker; configured `chat_models` blocks are then ignored by the old loader, which drops unknown keys.

## Open Questions

- Should the Agent page (`POST /sandbox/agent`, which shares the chat engine) take the same `model` field and picker? Proposed: not in this change, which stays on the Chat page; the catalogue and list route are reusable if the owner wants it.
- Should some models be limited by role as well as tenant (for example, a large model for admins only)? That belongs in OPA as a model-scoped `sandbox.chat` decision. Left out until the owner asks; the route structure leaves room for it.
- Should the picker remember the last choice across tabs (per-user `localStorage`)? Proposed: no, to match the answer sandbox's no-persistence rule; trivial to add later.
