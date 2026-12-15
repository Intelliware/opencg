## Why

On 2026-12-11 a local stack had `OPENCG__PROVIDERS__CHAT__MODEL=gemma3:4b`, a model Ollama Cloud had retired. Every ingest-time chat call got `410 Gone`. Because extraction is best-effort, ingest carried on: no graph edges were extracted and no document understandings were written, and the only sign was a counter nobody was watching. Separately, a config with no `providers.chat` block falls back to `gemma3:4b` on the compose Ollama, which never pulls that model, so the same silent failure happens there.

Best-effort must stay (a model outage must not fail an ingest), but a model that does not exist is a configuration error, not a transient one, and the operator should see it straight away.

## What Changes

- **Unavailable model is loud.** When the chat provider answers `404` or `410` for the model, the Ollama adapter raises a distinct "model unavailable" error. Callers still continue (best-effort), but:
  - the service logs one `ERROR` per process naming the model, the provider and the setting to change (`OPENCG__PROVIDERS__CHAT__MODEL`);
  - `opencg_provider_errors_total` records `error_code="model_unavailable"`;
  - ingestion's `/readyz` stays `200` but adds a `warnings` list with the same message, so `make smoke`, the admin UI and operators can see it.
- **Legacy fallback no longer names a model.** A config without `providers.chat` leaves chat unset: extraction and understanding are skipped with one start-up `WARNING` saying which block to add. No model is guessed.
- Tests and docs (`docs/OPERATIONS.md` troubleshooting row) updated.

## Capabilities

### Modified Capabilities

- `model-providers`: the ProviderConfig fallback scenario changes, and a new requirement covers unavailable models.

## Impact

- `packages/shared-py/src/opencg_shared/config.py` (`providers.chat` may be `None`), the Ollama chat adapter, the extractor and understanding callers, ingestion `/readyz`.
- No schema, API route or UI change. `.env.example` and `opencg.yaml` already use `gemma4:31b`.
- Roadmap item: `fix-chat-fallback-model` (Now, Size S). Outside the benchmark programme's critical path, but it unblocks it: a silent chat failure makes graph-based benchmark rows meaningless.
