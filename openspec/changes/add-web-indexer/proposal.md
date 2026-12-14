# Add a web indexer

Status: approved for implementation under the owner's instruction (2026-12-08) to execute the whole roadmap; the owner's final approval is the merge of this PR.

## Why

Roadmap item `add-web-indexer` (Next band; from `add-foundation` task 10.5; depends on `add-connector-framework`). Its Problem: public and intranet web pages can't be ingested. Its Scope: an allow-listed crawler that respects robots.txt and nofollow, resolves canonical URLs and skips binaries.

Much of what a bank's staff need to know lives on web pages: an intranet handbook, a product site, a public regulator's guidance pages. Today the only way to get them into openCG is to save them into a git repository by hand. The connector framework (`add-connector-framework`, PR #46) gives every connector configured sources, secrets, classification, a saved cursor, scheduling, audited tombstones and status. This change adds a crawler on it.

A crawler that fetches URLs on a timer, with nobody watching, is a server-side request forgery (SSRF) surface: a link, a redirect or a DNS answer can point the ingestion container at Postgres, OPA or a cloud metadata service. It also acts in public on the organisation's behalf, so it must be polite: obey robots.txt, identify itself and pace its requests. And it reads content written by strangers, so that content must stay data.

The item is in Next, not Now, and is not a benchmark row: it adds a way to get content in and changes nothing about retrieval. It is worked on now under the owner's instruction to execute the whole roadmap.

## What Changes

- **A `web` connector.** Registered under the name `GET /connectors` has always reserved for it, so `web` is reported as supported. A source names one or more start URLs; the crawler follows links breadth-first, up to a configured depth and page count, and ingests each HTML (or plain-text) page as one document.
- **Allow-listed.** A page is fetched only when its URL starts with one of the source's `allowed_prefixes` (by default, each start URL's directory). Links, redirects and canonical URLs outside them are ignored. Private and intranet hosts must be named in `allow_private_hosts`.
- **Polite.** robots.txt is read once per site per run and obeyed for every page and redirect, with a well-maintained parser (`protego`, the parser Scrapy uses) that follows the robots.txt standard (RFC 9309), including longest-match rules and wildcards. Requests to one site are spaced by the source's delay or the site's `Crawl-delay`, whichever is longer. Every request carries a clear `User-Agent` naming openCG. A run stops at `max_pages` requests or `max_run_minutes`.
- **nofollow and noindex.** `<meta name="robots">` and the `X-Robots-Tag` header are obeyed: `nofollow` stops link-following from that page, `noindex` keeps the page out of the catalogue. A link with `rel="nofollow"` is not followed.
- **Canonical URLs decide identity.** Each URL is normalised (scheme and host case, default port, fragment, dot segments). A page's `<link rel="canonical">`, when it is inside the allowed prefixes, gives the document's identity, so the same page reached by two URLs is one document. The URI is `web://<source name>/<canonical URL>`, and its entity ID is the framework's stable ID of that URI.
- **Binaries skipped.** Links whose path ends in a known binary extension aren't requested. A response whose `Content-Type` isn't HTML, XHTML or plain text is refused before its body is read, and is counted as skipped.
- **Deletions through the framework.** The cursor remembers which pages the last run ingested. A remembered page that is now gone (`404` or `410`), `noindex`, disallowed by robots.txt, permanently redirected, or canonicalised to another URL is reported as deleted, so the framework tombstones it with an audit row. A page that merely failed (a timeout, a `5xx`, robots.txt unreachable) is never deleted: its failure holds the cursor, and it is checked again next run.
- **A cheap unchanged poll.** The cursor carries a digest of what the crawl produced. A run that finds the same pages with the same text returns an empty change set, so nothing is re-embedded or re-extracted.
- **SSRF-safe fetching, shared with the custom API connector.** A new module, `opencg_ingestion.safe_http`, with the interface `add-custom-api-connector` designed for it: allowed schemes only, no credentials in URLs, every resolved address checked (loopback, link-local, metadata and other reserved addresses always refused; private ranges refused unless the host is allow-listed), the connection pinned to the checked address so DNS rebinding can't redirect it, redirects re-checked hop by hop, proxies from the environment ignored, one overall deadline, and a response-size cap enforced while streaming.
- **Untrusted content stays data.** HTML is parsed with the standard library's `html.parser`; scripts, styles and embedded objects are dropped, nothing is executed or rendered, and no external tool or preprocessor touches the content. Every page goes to the paragraph chunker, never the code chunker, whatever its URL looks like.
- **New dependency:** `protego` (BSD-3-Clause, pure Python, no runtime dependencies), pinned `>=0.7,<0.8`.
- **Docs:** `docs/OPERATIONS.md` (configuring a web source, scope, private hosts, politeness, limits, what is deleted and when), `docs/API.md` (the connectors row), `docs/ARCHITECTURE.md` (the connector list), the commented example in `opencg.yaml`, and a CHANGELOG entry.

Out of scope (see design, Open questions): JavaScript rendering, sitemaps, conditional requests (`ETag`, `If-Modified-Since`), authenticated crawling (cookies, single sign-on, auth headers), PDF and Office documents, parallel fetching, an HTTP route or admin UI form to create or run a source.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `ingestion`: new requirements for the web connector (configuration and startup checks, scope, robots.txt and politeness, nofollow and noindex, canonical identity, binaries, page text, change detection and deletions, run bounds) and for the shared safe-HTTP rules. `Ingestion HTTP surface` and `Connector and source status` (as `add-connector-framework` leaves them) change to list `web` as supported.
- `admin-ui`: the `Content ingestion control` scenario that names the deferred connectors drops `web`. No admin UI code changes: the connector card already renders whatever `supported` says.

## Impact

- **Code:**
  - `services/ingestion/src/opencg_ingestion/safe_http.py` (new): address policy, URL check, pinned network backend, `safe_get`;
  - `services/ingestion/src/opencg_ingestion/connectors/web.py` (new): options model, `WebConnector`, the crawl loop, robots.txt, URL normalisation and the cursor;
  - `services/ingestion/src/opencg_ingestion/web_html.py` (new): HTML to text, title, links, canonical URL and robots meta, on `html.parser`;
  - `services/ingestion/src/opencg_ingestion/connectors/registry.py`: register `web`, remove it from `DEFERRED`;
  - tests: `test_safe_http.py`, `test_web_html.py`, `test_web_connector.py`, and the existing assertions that list `web` as deferred (`test_connector_framework.py`, `test_server.py`);
  - `services/ingestion/pyproject.toml` and `uv.lock`: `protego`.
- **Framework:** no change to `add-connector-framework`'s interface, runner, scheduler or tables.
- **Schema, API routes, OPA policy, metrics:** none. Skipped pages count in the framework's `opencg_ingestion_skipped_total{connector="web"}`, deletions in `opencg_ingestion_tombstoned_total{connector="web"}`. No model call is added, so token accounting is unchanged.
- **Behaviour:** none for a deployment without a `web` source, except that `GET /connectors` reports `web` as supported.
- **Overlap with `add-custom-api-connector`** (built in parallel on the same base): both add `safe_http.py` with the same public interface (design D3), both edit `registry.py` and the same deferred-connector tests, and both MODIFY `Ingestion HTTP surface`, `Connector and source status` and the admin UI's `Content ingestion control`. Whichever merges second keeps one `safe_http.py` (the union of the two, which this change keeps small by matching the other's names), and rebases its MODIFIED blocks on the first one's text so that both connectors end up supported.
- **Merge order:** after `add-connector-framework` (#46). The MODIFIED blocks are written against that change's text, so it must archive first.
- **Roadmap:** the item's Status becomes `proposed`, then `in-progress`; the archive pull request deletes it. Its Capabilities add `admin-ui`, because one admin UI scenario names `web` as deferred and must change with it.
