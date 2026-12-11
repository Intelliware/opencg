## 1. Roadmap and approval

- [x] 1.1 Add `fix-chat-fallback-model` to the Now band of `ROADMAP.md`, Status `proposed`, Owner `emphilip`; `make check-roadmap` passes
- [x] 1.2 Owner approves the proposal; set the item to `in-progress`; record the answer to the open question. Approved 2026-12-11; open question (admin UI shows `/readyz` warnings) answered with the default: not in this change

## 2. Config

- [ ] 2.1 `config.py`: drop the `gemma3:4b` fallback; `providers.chat` stays `None` when absent (D4)
- [ ] 2.2 Ingestion and pipeline start-up: one `WARNING` when `providers.chat` is `None`; extractor and understanding skip cleanly
- [ ] 2.3 Update `packages/shared-py/tests/test_config.py` for the new fallback

## 3. Model-unavailable error

- [ ] 3.1 Ollama chat adapter: map `404`/`410` to `ModelUnavailableError` (subclass of the existing provider error), count `error_code="model_unavailable"` (D1)
- [ ] 3.2 One `ERROR` log per process naming model, provider and `OPENCG__PROVIDERS__CHAT__MODEL` (D2)
- [ ] 3.3 Ingestion `/readyz`: `warnings` list, absent when empty (D3)
- [ ] 3.4 Unit tests: `404` and `410` map to the new error, `500` and timeouts don't, the log fires once, `/readyz` shows and omits warnings

## 4. Docs and verification

- [ ] 4.1 `docs/OPERATIONS.md`: troubleshooting row for "graph extraction or understandings missing"; CHANGELOG entry for the legacy fallback change
- [ ] 4.2 `make smoke && make e2e` against the live stack
- [ ] 4.3 Live check: set the chat model to a non-existent name, ingest one document, confirm the single error line, the counter and the `/readyz` warning; restore

## 5. Archive

- [ ] 5.1 `openspec archive fix-chat-fallback-model` and delete its `ROADMAP.md` item in the same PR
