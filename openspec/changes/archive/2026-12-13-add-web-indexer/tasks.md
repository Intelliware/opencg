## 1. Approval

- [x] 1.1 Proposal passes blind review; approval recorded (owner's instruction to execute the whole roadmap; the owner's final approval is the merge)

## 2. Safe HTTP

- [x] 2.1 `safe_http.py` (D3): `FetchPolicy`, `check_url`, `check_address` (embedded IPv4 forms, metadata addresses, always-refused and allow-listable categories), `PinnedBackend` (every address must pass; each checked address tried in turn), `safe_client` (`trust_env=False`, pinned pool), `safe_get` (redirects re-checked, downgrade refused, sensitive headers dropped across origins, unfollowed redirect with `max_redirects = 0`, deadline, size caps, content type, status), the error classes and `SafeResponse`
- [x] 2.2 `test_safe_http.py`: every scenario of `Safe HTTP address checks`, `Safe HTTP connections and redirects` and `Safe HTTP limits`, plus a test that requests go through `PinnedBackend` and that `0.0.0.0/8` is always refused

## 3. Page parsing

- [x] 3.1 `web_html.py` (D8): HTML to Markdown-style text, title fallbacks, charset detection, canonical URL with `<base href>`, robots meta, links with their `rel`, NUL and size rejection; `normalise_url` (D5)
- [x] 3.2 `test_web_html.py`: the `Web page text and title` scenarios, the `Web URLs are normalised` scenario, the robots-directive parsing (targeted, `none`, several headers), `<base href>`, and each D8 rule

## 4. The web connector

- [x] 4.1 Add `protego>=0.7,<0.8` to `services/ingestion/pyproject.toml`; `uv lock`
- [x] 4.2 `connectors/web.py`: `WebOptions` (D2) and `validate_source`; `uri_prefix_for`; `sensitive_strings` (D10); the crawl (D4) with injected clock and sleep, robots.txt (D6), canonical identity (D5), the cursor and remembered-page outcomes (D7), `discover`, `list_changes`, `fetch`, `chunk`, `metadata` (D9); the `ingestion.web.crawl` span
- [x] 4.3 Register `web` in `registry.CONNECTORS`, remove it from `DEFERRED`; update the deferred-set assertions in `test_connector_framework.py` and `test_server.py`
- [x] 4.4 `test_web_connector.py`: `check_connector_contract`; every scenario of `Web connector`, `Web pages use the paragraph chunker`, `Web source URLs are checked at startup`, `Web source limits and defaults`, `Web crawl stays inside its allow-list`, `Web crawler obeys robots.txt`, `Unavailable robots.txt stops the site`, `Web crawler is polite`, `Web crawler obeys nofollow and noindex`, `Canonical URLs decide web page identity`, `Web crawler skips binaries`, `Web page content stays data`, `Web crawl is bounded`, `Web change detection`, `Web pages that are gone are tombstoned`, `Web pages that fail are kept`, `Web classification by host` and `Web errors don't expose hosts`; full runs through `sync.run_source` with the framework's fakes for deletion with audit rows, a failure holding the cursor, the host classification map and redaction
- [x] 4.5 `/connectors` test: `web` is supported and lists a configured web source without its URLs

## 5. Documentation

- [x] 5.1 `docs/OPERATIONS.md`: configuring a web source (options, scope, private hosts, politeness, limits, the `User-Agent`), what is deleted and when, scope changes leaving old pages live, the egress-policy recommendation
- [x] 5.2 `docs/API.md`: `web` in the connectors list; `docs/ARCHITECTURE.md`: the connector list
- [x] 5.3 Commented `web` example in `opencg.yaml`
- [x] 5.4 `CHANGELOG.md` entry; `make check-docs`

## 6. Verification

- [x] 6.1 Offline: `make lint typecheck test-ingestion test-shared check-agent-guides check-docs check-dashboards check-roadmap`, `openspec validate add-web-indexer --strict`
- [x] 6.2 Live stack (owner): `docker compose -f infra/compose/docker-compose.yml up -d --build ingestion`, then `make smoke` and `make e2e` (Done: covered by the combined `development` stack, which includes this change. `make smoke` and `make e2e` passed in `oidc` and `none` modes (`add-mcp-connect-page` task 4.3, 2026-12-13), and smoke, e2e and smoke again passed after `make down-v` (`fix-legal-fixture-prune` task 3.3, 2026-12-12).)
- [ ] 6.3 Live stack (owner): add a `web` source for a small public site you may crawl to `opencg.yaml`, rebuild and restart ingestion, run `opencg-ingest source <name>`, check that `/connectors` shows `web` supported with the source, that a second run prints `unchanged`, and that retrieval returns a crawled page

## 7. Archive

- [x] 7.1 After `add-connector-framework` is archived and this change merges, `openspec archive add-web-indexer` and delete its `ROADMAP.md` item in the same pull request (rebase the MODIFIED blocks on `add-custom-api-connector`'s archived text if it archived first) (Done: archived on 2026-12-13. Its MODIFIED blocks were rebased on `add-custom-api-connector`'s archived text, and its `Safe HTTP address checks` and `Safe HTTP limits`, which both changes added, became MODIFIED blocks that keep every scenario from both.)

## Disposition at archive (2026-12-13)

| Task | Disposition |
|---|---|
| 6.2 Smoke and e2e | Covered by the combined `development` stack runs (smoke and e2e, both auth modes) |
| 6.3 A `web` source crawl | Carried to roadmap `run-live-stack-checks` |
| 7.1 Archive | Done; Safe HTTP requirements merged with `add-custom-api-connector`'s |
