## Context

`providers.chat` is the single chat endpoint used at ingest by the text extractor and by document understanding. Both are best-effort: errors are logged at `WARNING`, counted and skipped. That is right for timeouts and outages, but a missing or retired model fails every call forever, and the stack looks healthy.

## Goals / Non-Goals

**Goals:** a missing chat model is obvious within one ingest; no guessed model in the legacy fallback.

**Non-Goals:** choosing models per task (`add-provider-adapters`); probing the model at start-up (it would spend tokens on Cloud); failing ingest or `/readyz` on a chat problem.

## Decisions

### D1. Treat `404`/`410` for the model as "model unavailable"

Ollama answers `404 model not found` for an unknown model and Ollama Cloud answers `410 Gone` for a retired one. The adapter maps both to `ModelUnavailableError(model, provider, status)`, a subclass of the existing provider error so current `except` blocks still catch it. Other statuses keep their current handling.

*Alternative:* a start-up probe. Rejected: it costs a call on every start, and Cloud has no free "does this model exist" route we can rely on.

### D2. Loud once, not on every call

The first `ModelUnavailableError` in a process logs one `ERROR` naming the model, the provider and `OPENCG__PROVIDERS__CHAT__MODEL`; later ones only count. A 1,600-document backfill would otherwise write 1,600 identical errors.

### D3. `/readyz` warns, it does not fail

Ingestion keeps the last model-unavailable message in memory and `/readyz` returns `{"status": "ready", "warnings": [...]}`. Compose health checks use `/readyz`; failing it would take the stack down for a problem that only affects optional enrichment. The field is absent when there is nothing to report, so existing clients are unaffected.

### D4. No guessed fallback model

When `providers.chat` is absent, it stays `None`. The extractor and understanding steps see no chat endpoint, skip, and the service logs one `WARNING` at start-up: "no `providers.chat` configured; graph extraction and document understanding are off. Add a `providers.chat` block (see `opencg.yaml`)". The checked-in `opencg.yaml` and `.env.example` always set it, so only hand-written legacy configs change behaviour, and for them the old behaviour was already a silent failure unless someone had pulled `gemma3:4b` by hand.

*Alternative:* fall back to `gemma4:31b` on the compose Ollama. Rejected: a 31B model is a ~20 GB download most laptops can't run, and pulling it silently would surprise people.

## Risks / Trade-offs

- A legacy deployment that had pulled `gemma3:4b` locally loses extraction until it adds a `providers.chat` block. The start-up warning says exactly what to add, and the CHANGELOG notes it.
- Other providers may use different statuses for a missing model; this change only maps Ollama's, which is the only chat adapter today.

## Open Questions

1. Should the admin UI overview show `/readyz` warnings? Default: not in this change; the redesign (#19) can pick it up. **Answered 2026-12-11 (approval): the default, not in this change.**
