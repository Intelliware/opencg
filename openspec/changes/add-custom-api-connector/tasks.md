## 1. Proposal

- [x] 1.1 Proposal, design, spec deltas and tasks; `openspec validate add-custom-api-connector --strict`; ROADMAP item `proposed`
- [ ] 1.2 Blind proposal review; approval recorded (ROADMAP item `in-progress`)

## 2. Safe HTTP module

- [ ] 2.1 `safe_http.py`: `FetchPolicy`, `check_url`, `check_address` (embedded IPv4 unwrapping, always-blocked categories and metadata addresses, private unless allow-listed), `resolve_checked` (every address must pass), errors that name the host and never the address
- [ ] 2.2 `PinnedBackend` and `safe_client` (`trust_env=False`, no automatic redirects, the transport's pool on the pinned backend)
- [ ] 2.3 `safe_get`: redirects (limit, re-check, no downgrade, sensitive headers dropped across origins), `Content-Length` and streamed size caps, one deadline with an injectable clock, accepted media types, non-2xx without the body
- [ ] 2.4 `test_safe_http.py`: every `Safe HTTP ...` scenario, the pinned connection to a pytest-local HTTP server, and a test that every request goes through `PinnedBackend`

## 3. Connector

- [ ] 3.1 Add `python-jsonpath>=2.3,<2.4` to `services/ingestion/pyproject.toml`; `uv lock`; check it has no `eval`/`exec` path
- [ ] 3.2 `connectors/custom_api.py`: the options model (D2) with compiled JSONPath, header and URL checks; `validate_source` (auth secret); `uri_prefix_for`; `sensitive_strings` (host and allow-listed hosts)
- [ ] 3.3 Listing (D4, D6, D7): one `safe_get`, JSON parse, `records`, `max_records`, field mapping, invalid records counted, duplicate IDs, the digest cursor; `discover`, `fetch` (body rules), `chunk` (always text), `metadata` (classification key); the `ingestion.custom_api.fetch` span
- [ ] 3.4 Register `custom-api` in `registry.CONNECTORS`, remove it from `DEFERRED`; update the deferred-set assertions in `test_connector_framework.py` and `test_server.py`
- [ ] 3.5 `test_custom_api_connector.py`: the contract check and every `Custom API ...` and `Unchanged custom API responses are not re-ingested` scenario in the ingestion delta, with full runs through `sync.run_source` on the framework's fakes

## 4. Documentation

- [ ] 4.1 `docs/OPERATIONS.md`: a custom API source (options, auth through secrets, private hosts, `http`, limits, no pagination, renaming re-IDs, removed records, an egress policy for production)
- [ ] 4.2 `docs/API.md` connectors row; `docs/ARCHITECTURE.md` connector list; the commented example in `opencg.yaml`
- [ ] 4.3 `CHANGELOG.md` entry; `make check-docs`

## 5. Verification

- [ ] 5.1 Offline: `make lint typecheck test-ingestion test-pipeline test-shared check-agent-guides check-docs check-dashboards check-roadmap`, `openspec validate add-custom-api-connector --strict`
- [ ] 5.2 Live stack (owner): rebuild the ingestion image, then `make smoke` and `make e2e`, and check that `GET /ingestion/connectors` lists `custom-api` as supported
- [ ] 5.3 Live stack (owner): add a `custom-api` source pointing at a small JSON endpoint you control, set its secret, rebuild and restart ingestion, run `opencg-ingest source <name>` twice (the second prints `unchanged`), and search for one of its records

## 6. Archive

- [ ] 6.1 After `add-connector-framework` is archived and this change merges, `openspec archive add-custom-api-connector` and delete its `ROADMAP.md` item in the same pull request
