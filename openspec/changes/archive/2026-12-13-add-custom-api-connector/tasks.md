## 1. Proposal

- [x] 1.1 Proposal, design, spec deltas and tasks; `openspec validate add-custom-api-connector --strict`; ROADMAP item `proposed`
- [x] 1.2 Blind proposal review; approval recorded (ROADMAP item `in-progress`)

## 2. Safe HTTP module

- [x] 2.1 `safe_http.py`: `FetchPolicy`, `check_url` (no DNS; IP literals checked at once), `check_address` (embedded IPv4 unwrapping, always-blocked categories including `0.0.0.0/8` and the metadata addresses, private unless allow-listed), errors that name the host and never the address
- [x] 2.2 `PinnedBackend` (one resolution per connection in a worker thread bounded by the deadline, every address checked, each checked address tried in order, streams wrapped so every read, write and `start_tls` gets the remaining time) and `safe_client` (`trust_env=False`, no automatic redirects, cookies refused, `Accept-Encoding: identity`, `certifi` plus `ca_file`, the transport's pool on the pinned backend)
- [x] 2.3 `safe_get`: redirects (limit, `check_url` per hop, no downgrade, sensitive headers dropped across origins), compressed responses refused, `Content-Length` and streamed size caps, the deadline with an injectable clock, accepted media types, non-2xx by number only, fixed transport error messages
- [x] 2.4 `test_safe_http.py`: every `Safe HTTP ...` scenario, the pinned connection to a pytest-local HTTP server through the real `httpx` transport, a trickled-header and a stalled-resolver timeout, and tests that every request goes through `PinnedBackend` and that TLS is started with the hostname

## 3. Connector

- [x] 3.1 Add `python-jsonpath>=2.3,<2.4` and `httpcore>=1.0,<2` to `services/ingestion/pyproject.toml` and bound `httpx>=0.28,<0.29`; `uv lock`
- [x] 3.2 `connectors/custom_api.py`: the options model (D2) with compiled JSONPath in an environment without `match` and `search`, header, URL (`options.url`), `allow_private_hosts`, `ca_file` and auth-over-`http` checks; `validate_source` (auth secret); `uri_prefix_for`; `sensitive_strings` (host and allow-listed hosts)
- [x] 3.3 Listing (D4, D6, D7): one `safe_get`, JSON parse refusing `NaN` and `Infinity`, lazy `records` with the `max_records` check first, field mapping with per-field caps, storable-value and echoed-secret checks, invalid records counted only on a changed listing, duplicate IDs, content hashes for every listed record, the digest cursor; `discover`, `fetch` (body rules), `chunk` (always text), `metadata` (classification key); the `ingestion.custom_api.fetch` span without exception capture
- [x] 3.4 Register `custom-api` in `registry.CONNECTORS` after `git` (server tests read `git` first), remove it from `DEFERRED`; update the deferred-set assertions in `test_connector_framework.py` and `test_server.py`
- [x] 3.5 `test_custom_api_connector.py`: the contract check and every `Custom API ...` and `Unchanged custom API responses are not re-ingested` scenario in the ingestion delta, with full runs through `sync.run_source` on the framework's fakes, and the CLI's `unchanged` line

## 4. Documentation

- [x] 4.1 `docs/OPERATIONS.md`: a custom API source (options, auth through secrets, private hosts, `http`, `ca_file`, limits, no pagination, renaming re-IDs, withdrawing removed records, tightening a classification, extraction-model egress, an egress policy for production)
- [x] 4.2 `docs/API.md` connectors row; `docs/ARCHITECTURE.md` connector list; the commented example in `opencg.yaml`
- [x] 4.3 `CHANGELOG.md` entry; `make check-docs`

## 5. Verification

- [x] 5.1 Offline: `make lint typecheck test-ingestion test-pipeline test-shared check-agent-guides check-docs check-dashboards check-roadmap`, `openspec validate add-custom-api-connector --strict`
- [ ] 5.2 Live stack (owner): rebuild the ingestion image, then `make smoke` and `make e2e`, and check that `GET /ingestion/connectors` lists `custom-api` as supported
- [ ] 5.3 Live stack (owner): add a `custom-api` source pointing at a small JSON endpoint you control, set its secret, rebuild and restart ingestion, run `opencg-ingest source <name>` twice (the second prints `unchanged`), and search for one of its records

## 6. Archive

- [x] 6.1 After `add-connector-framework` is archived and this change merges, `openspec archive add-custom-api-connector` and delete its `ROADMAP.md` item in the same pull request (Done: archived on 2026-12-13. `add-connector-framework` was archived first, in the same pull request.)

## Disposition at archive (2026-12-13)

| Task | Disposition |
|---|---|
| 5.2 Smoke, e2e and `custom-api` listed as supported | Smoke and e2e covered; the `/connectors` check is Carried to roadmap `run-live-stack-checks` |
| 5.3 A `custom-api` source run twice | Carried to roadmap `run-live-stack-checks` |
| 6.1 Archive | Done; its MODIFIED blocks were rebased on the framework's and `tombstone-deleted-git-files`' archived text |
