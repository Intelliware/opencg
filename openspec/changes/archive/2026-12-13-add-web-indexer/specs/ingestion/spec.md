## MODIFIED Requirements

### Requirement: Ingestion HTTP surface

The ingestion service SHALL expose the following HTTP endpoints on port `8100`:

- `GET /healthz` - liveness, returns `{"status":"ok"}`.
- `GET /readyz` - readiness; returns `200` once the underlying storage (Postgres + Qdrant + Ollama embeddings) is reachable.
- `GET /connectors` - returns a JSON array of `{name, supported, reason?, sources}` entries, built from the connector registry. `git`, `custom-api` and `web` MUST have `supported = true`. `confluence` MUST have `supported = false` with a `reason` naming the change that will implement them, and `sources = []`. `sources` lists the connector's configured sources with their status (see `Connector and source status`).
- `POST /run/git` - body `{"repo_url": <string>, "classification"?: <string>}`. MUST return `{run_id, status}` immediately and execute the git ingest in a background task using the same `pipeline_runner.run` code path as the CLI, which runs a one-off git source through the connector framework.
- `GET /runs/recent` - returns the most recent 100 runs as `[{run_id, connector, repo, source, trigger, started_at, finished_at, status, parents, chunks, tombstoned, error, classification, requested_by}]`, in-memory, including the runs the scheduler starts. `tombstoned` MUST be the number of entities the run's removal sweep tombstoned, and null until the run succeeds or when the sweep was skipped.

Run history MAY be in-memory only. Durability across container restarts is deferred to a follow-up change.

`classification` MUST default to `internal` and MUST match `public`, `internal` or `confidential:<domain>` where `<domain>` is lowercase letters, digits and hyphens; any other value MUST be rejected with `400`. Every parent and chunk entity created by the run MUST carry that classification in the catalogue and in the vector payload. The CLI MUST accept the same value through a `--classification` option.

In `oidc` mode, every endpoint except `/healthz` and `/readyz` MUST require a valid access token, `GET /connectors` and `GET /runs/recent` MUST be authorized as `ingestion.read`, and `POST /run/git` MUST be authorized as `ingestion.run` through the shared OPA client, with denials recorded in `opencg.access_audit_log`. `requested_by` MUST be the authenticated principal (the stub principal in `none` mode). The run's removal-sweep audit rows MUST carry that principal, its roles and its authentication method.

#### Scenario: Health endpoints

- **WHEN** the ingestion service is up
- **THEN** `GET /healthz` returns `200` with `{"status":"ok"}`
- **AND** `GET /readyz` returns `200` only when the storage backends are reachable

#### Scenario: Connectors enumeration

- **WHEN** a client calls `GET /connectors`
- **THEN** the response contains `git`, `custom-api` and `web` with `supported = true` and a `sources` list
- **AND** the response contains `confluence` with `supported = false`, a `reason` field and `sources = []`

#### Scenario: Run lifecycle observable via /runs/recent

- **WHEN** a `POST /run/git` triggers a background run that eventually succeeds
- **THEN** `GET /runs/recent` shows the run progressing through `queued → running → succeeded`
- **AND** the final entry carries the populated `parents`, `chunks` and `tombstoned` counts

#### Scenario: Run failure surfaces error

- **WHEN** a `POST /run/git` triggers a background run that fails (e.g. unreachable repo)
- **THEN** the `/runs/recent` entry for that run reaches `status = failed`
- **AND** the entry carries a non-empty `error` string

#### Scenario: Classified run

- **WHEN** a client with `ingestion.run` permission posts `{"repo_url": "<fixture>", "classification": "confidential:legal"}`
- **THEN** every entity created by the run has `classification = "confidential:legal"` in the catalogue and in its Qdrant payload

#### Scenario: Invalid classification is rejected

- **WHEN** a client posts `{"repo_url": "<fixture>", "classification": "Top Secret"}`
- **THEN** the response is `400` and no run is queued

#### Scenario: Direct call without permission is refused

- **WHEN** in `oidc` mode a reader-only principal calls `POST /run/git` on port 8100 directly
- **THEN** the response is `403`, no run is queued, and an `access_audit_log` row records the denial

#### Scenario: Sweep audit rows name the requester

- **WHEN** principal `alice` with role `admin` in `oidc` mode posts a run that tombstones a removed file
- **THEN** each of the run's `entity.tombstone` audit rows records `principal = "alice"`, `roles` containing `admin`, `auth_method = "oidc"` and `service = "ingestion"`

### Requirement: Connector and source status

Each `GET /connectors` entry SHALL keep `name`, `supported` and `reason`, and carry `sources`: for each configured source of that connector, `name`, `classification`, `every_minutes` (or `null`), `status`, `last_run_at`, `last_status`, `last_error`, `next_run_at`, `error_count` (the consecutive failures) and `embed_errors` (the last run's failed embeddings). Deferred connectors MUST have an empty `sources` list. A source's options and secrets MUST NOT appear in the response.

#### Scenario: Source status listed

- **WHEN** a client with `ingestion.read` calls `GET /connectors` and the `handbook` git source last succeeded
- **THEN** the `git` entry's `sources` include `handbook` with `status = "scheduled"`, its `last_run_at`, `last_status = "succeeded"`, `error_count = 0` and a `next_run_at`

#### Scenario: No options in the response

- **WHEN** a git source's `options.repo_url` is `https://git.internal.example/handbook`
- **THEN** the `/connectors` response does not contain that URL

#### Scenario: A failed run's error doesn't expose the URL

- **WHEN** that source's clone fails with a git error whose text contains the URL
- **THEN** its `last_error` on `/connectors`, and the run's `error` on `/runs/recent`, show `<options.repo_url>` in place of the URL

#### Scenario: Embedding failures are shown

- **WHEN** a source's last run had two chunks whose embedding failed
- **THEN** its `/connectors` entry has `embed_errors = 2` and the run record has `embed_errors = 2`

#### Scenario: Deferred connectors have no sources

- **WHEN** a client calls `GET /connectors`
- **THEN** `confluence` has `supported = false`, a `reason` and `sources = []`
- **AND** `custom-api` and `web` have `supported = true`

#### Scenario: Web sources are listed

- **WHEN** a `web` source named `handbook-site` is configured and a client calls `GET /connectors`
- **THEN** the `web` entry has `supported = true` and its `sources` include `handbook-site`
- **AND** the response contains none of the source's start URLs or allowed prefixes

### Requirement: Safe HTTP address checks

Connectors that fetch configured URLs, `custom-api` and `web`, SHALL fetch them through `opencg_ingestion.safe_http`. It MUST allow only the schemes the caller allows and refuse a URL with a user or password. It MUST refuse a request when any address the host resolves to is loopback, link-local, in `0.0.0.0/8`, unspecified, multicast, reserved or a cloud metadata address (`169.254.169.254`, `169.254.170.2`, `fd00:ec2::254`, `100.100.100.200`), even for an allow-listed host, and when any resolved address is otherwise non-global and the host is not allow-listed. IPv4 addresses inside IPv6 forms MUST be checked too.

#### Scenario: Metadata address refused

- **WHEN** a host resolves to `169.254.169.254`, even if the host is in `allow_private_hosts`
- **THEN** no connection is made and the error names the host but not the address

#### Scenario: This-network address refused

- **WHEN** an allow-listed host resolves to `0.0.0.1` or `::ffff:0.0.0.1`
- **THEN** the request is refused

#### Scenario: Private address needs the allow-list

- **WHEN** a host resolves to `10.0.0.5`
- **THEN** the request is refused unless the host is in the allow-list, in which case it proceeds

#### Scenario: Loopback refused even when allow-listed

- **WHEN** an allow-listed host resolves to `127.0.0.1`
- **THEN** the request is refused

#### Scenario: Mixed DNS answer refused

- **WHEN** a host resolves to one public and one private address and is not allow-listed
- **THEN** the request is refused

#### Scenario: Embedded IPv4 refused

- **WHEN** a host resolves to `::ffff:127.0.0.1` or `64:ff9b::a9fe:a9fe`
- **THEN** the request is refused

### Requirement: Safe HTTP limits

`safe_http` MUST request `identity` encoding and refuse a compressed response. One deadline MUST bound the whole call: name resolution, connection, TLS, headers and body, redirects included. It MUST treat a redirect status first (followed, or returned unfollowed), then report any other non-2xx status by its code, never its body, and only for a 2xx response check the accepted media types and the size cap, by `Content-Length` and while streaming, before reading past it.

#### Scenario: Oversize response refused

- **WHEN** the response is larger than the size cap, with or without a `Content-Length`
- **THEN** the call fails as soon as the cap is passed, without reading more than the cap plus one chunk

#### Scenario: Slow response cut off

- **WHEN** the server keeps sending bytes past `timeout_seconds`, or sends its headers one byte at a time, or the resolver stalls
- **THEN** the call fails with a timeout no later than shortly after `timeout_seconds`

#### Scenario: Compressed response refused

- **WHEN** the server answers with `Content-Encoding: gzip`
- **THEN** the call fails and the body is not decompressed

#### Scenario: An error status wins over the media type

- **WHEN** a caller accepts only `text/html` and the response is `503` with `Content-Type: application/json`
- **THEN** the call fails with a status error naming `503`, not an unexpected-content-type error

#### Scenario: Unaccepted media type refused

- **WHEN** a caller accepts only `text/html` and the response is `application/pdf`
- **THEN** the call fails with an unexpected-content-type error before the body is read

#### Scenario: Non-JSON response refused

- **WHEN** a `custom-api` source's response has `Content-Type` `application/pdf` or `text/html`
- **THEN** the run fails as "not JSON" and the body is not parsed

## ADDED Requirements

### Requirement: Web connector

The ingestion service SHALL provide a connector registered as `web` that crawls web pages from a source's start URLs and ingests each HTML, XHTML or plain-text page as one document. Its URI prefix MUST be `web://<source name>/`, and a page's source URI MUST be `web://<source name>/<canonical URL>`. It MUST pass `check_connector_contract`.

#### Scenario: A page becomes a document

- **WHEN** a `web` source named `handbook` with start URL `https://docs.example.com/handbook/` crawls a page whose canonical URL is `https://docs.example.com/handbook/leave`
- **THEN** a document is ingested with `source = "web"` and source URI `web://handbook/https://docs.example.com/handbook/leave`
- **AND** its entity ID is the framework's stable ID of that URI

#### Scenario: The web connector passes the contract

- **WHEN** the ingestion tests run `check_connector_contract` on a `WebConnector` over a fake site
- **THEN** the check passes

### Requirement: Web pages use the paragraph chunker

The web connector MUST send every page to the paragraph chunker, with Markdown heading paths for HTML pages, and never to the code chunker.

#### Scenario: A code-looking URL is chunked as text

- **WHEN** a crawled HTML page's URL ends in `/setup.py`
- **THEN** the page is chunked by the paragraph chunker and no code graph is written for it

### Requirement: Web source URLs are checked at startup

A `web` source's options SHALL be checked when the ingestion service, or the CLI's `source` command, starts; an invalid option MUST stop startup naming the source and the field. `start_urls` (1 to 20) and `allowed_prefixes` MUST be absolute, with scheme `https` (or `http` when `allow_http` is true), a host, no user name or password, no fragment, and at most 2,000 characters. An allowed prefix MUST have no query and a path ending in `/`. Every start URL MUST fall under an allowed prefix.

#### Scenario: A start URL with a password is rejected

- **WHEN** a `web` source has start URL `https://user:<PASSWORD>@docs.example.com/`
- **THEN** startup fails, naming the source and `options.start_urls`

#### Scenario: A start URL outside the prefixes is rejected

- **WHEN** a `web` source has start URL `https://docs.example.com/a/` and `allowed_prefixes: [https://docs.example.com/b/]`
- **THEN** startup fails, naming the source and `options.start_urls`

#### Scenario: A prefix without a trailing slash is rejected

- **WHEN** a `web` source has `allowed_prefixes: [https://docs.example.com/docs]`
- **THEN** startup fails, naming the source and `options.allowed_prefixes`

#### Scenario: Plain http needs opting in

- **WHEN** a `web` source has start URL `http://docs.example.com/` and `allow_http` is false
- **THEN** startup fails, naming the source and `options.start_urls`

### Requirement: Web source limits and defaults

`allowed_prefixes` SHALL default to each start URL cut after the last `/` of its path. `max_depth` MUST be 0 to 10, `max_pages` 1 to 5,000, `max_run_minutes` 1 to 720, `delay_seconds` 0.5 to 60, `timeout_seconds` 1 to 120 and `max_page_bytes` 1,024 to 20,000,000; a value outside its range, or an unknown option key, MUST stop startup naming the source and the field.

#### Scenario: A limit out of range is rejected

- **WHEN** a `web` source has `max_pages: 0`
- **THEN** startup fails, naming the source and `options.max_pages`

#### Scenario: The default scope is the start URL's directory

- **WHEN** a `web` source has start URL `https://docs.example.com/handbook/index.html` and no `allowed_prefixes`
- **THEN** pages under `https://docs.example.com/handbook/` are crawled and `https://docs.example.com/blog/` is not requested

### Requirement: Web crawl stays inside its allow-list

The web connector MUST request a URL only when its normalised form starts with one of the source's allowed prefixes. It MUST NOT follow a link, a redirect or a canonical URL outside them; such a URL MUST NOT be requested. The connector MUST follow redirects itself, one hop at a time, applying the allow-list and robots.txt to each hop, and MUST NOT follow a redirect from `https` to `http`.

#### Scenario: A link outside the prefix is not requested

- **WHEN** a crawled page links to `https://docs.example.com/handbook-secret/x` and the only allowed prefix is `https://docs.example.com/handbook/`
- **THEN** that URL is never requested

#### Scenario: A redirect out of scope is not followed

- **WHEN** an in-scope page answers `301` with `Location: https://other.example.com/`
- **THEN** `https://other.example.com/` is not requested and the redirecting URL produces no document

#### Scenario: A downgrade redirect is not followed

- **WHEN** a source with `allow_http: true` and both `https` and `http` prefixes has an `https` page that answers `301` to its `http` twin
- **THEN** the `http` URL is not requested

#### Scenario: A redirect inside the scope is followed

- **WHEN** an in-scope page answers `302` with `Location` pointing to another in-scope URL
- **THEN** the target is requested and its page is identified by the target URL

### Requirement: Web crawler obeys robots.txt

Before requesting any page of an origin, the web connector SHALL read that origin's `/robots.txt` once per run and MUST NOT request a page or follow a redirect to a URL that robots.txt disallows for the product token `opencg-web-indexer`, applying RFC 9309 rule matching (the longest matching rule wins, `Allow` wins a tie, `*` and `$` wildcards). A `4xx` robots.txt response MUST mean no restrictions.

#### Scenario: A disallowed page is not requested

- **WHEN** robots.txt has `User-agent: *` and `Disallow: /handbook/private/`
- **THEN** no URL under `/handbook/private/` is requested

#### Scenario: Longest match wins

- **WHEN** robots.txt has `Allow: /` followed by `Disallow: /handbook/private/`
- **THEN** `/handbook/private/x` is not requested and `/handbook/public` is

#### Scenario: Missing robots.txt allows everything

- **WHEN** `/robots.txt` answers `404`
- **THEN** the crawl proceeds with no robots restrictions

### Requirement: Unavailable robots.txt stops the site

A robots.txt `5xx` response, timeout or connection error, or a robots.txt larger than 512 KiB, MUST make the origin unavailable for the run: none of its pages is requested, and each of its queued pages is recorded as a failed item.

#### Scenario: Unavailable robots.txt stops one site

- **WHEN** a source has start URLs on two origins, the first origin's `/robots.txt` answers `503` and the second origin's pages are fetched
- **THEN** no page of the first origin is requested
- **AND** the first origin's queued pages are counted as `skipped{reason="fetch_error"}` and the stored cursor is unchanged

#### Scenario: Unavailable robots.txt for every start URL fails the run

- **WHEN** a source's only start URL is on an origin whose `/robots.txt` answers `503`
- **THEN** the run fails, its status is `failed`, and the stored cursor is unchanged

### Requirement: Web crawler is polite

Every request the web connector makes SHALL carry the `User-Agent` `opencg-web-indexer/1.0 (+https://github.com/Intelliware/opencg)`. Requests to one origin MUST be at least `max(delay_seconds, Crawl-delay)` apart, where `Crawl-delay` is the robots.txt value for `opencg-web-indexer`. The connector MUST make one request at a time.

#### Scenario: Requests carry the User-Agent

- **WHEN** the web connector requests robots.txt and a page
- **THEN** both requests carry `User-Agent: opencg-web-indexer/1.0 (+https://github.com/Intelliware/opencg)`

#### Scenario: Crawl-delay is honoured

- **WHEN** a source has `delay_seconds: 1` and the origin's robots.txt sets `Crawl-delay: 5`
- **THEN** consecutive page requests to that origin are at least 5 seconds apart on the connector's clock

### Requirement: Web crawler obeys nofollow and noindex

The web connector MUST read the `X-Robots-Tag` response header and every `<meta name="robots">` element. A page marked `nofollow` MUST NOT have any of its links followed. A page marked `noindex` MUST NOT be ingested; its links MAY be followed unless it is also `nofollow`. `none` MUST mean `noindex, nofollow`. Directives targeted at another crawler MUST be ignored; untargeted ones and those targeted at `opencg-web-indexer` apply. A link whose `rel` includes `nofollow` MUST NOT be followed.

#### Scenario: Meta nofollow stops link-following

- **WHEN** a page has `<meta name="robots" content="nofollow">` and links to an in-scope page linked from nowhere else
- **THEN** the page is ingested and the linked page is not requested

#### Scenario: A nofollow link is not followed

- **WHEN** a page's only link to an in-scope URL has `rel="nofollow"`
- **THEN** that URL is not requested

#### Scenario: none means noindex and nofollow

- **WHEN** a page has `<meta name="robots" content="none">` and links to an in-scope page linked from nowhere else
- **THEN** no document is ingested for it and the linked page is not requested

#### Scenario: A directive for another crawler is ignored

- **WHEN** a page answers with `X-Robots-Tag: otherbot: noindex`
- **THEN** the page is ingested

#### Scenario: noindex keeps a page out

- **WHEN** a page answers with `X-Robots-Tag: noindex`
- **THEN** no document is ingested for it
- **AND** its in-scope links are followed

### Requirement: Web URLs are normalised

The web connector SHALL normalise every URL before using it: lowercase scheme and host, no default port, no dot segments, `/` for an empty path, no fragment and no empty query.

#### Scenario: Equivalent spellings normalise to one URL

- **WHEN** links point to `HTTPS://Docs.Example.com:443/handbook/./a#top` and `https://docs.example.com/handbook/a`
- **THEN** the page is requested once

### Requirement: Canonical URLs decide web page identity

A page's `<link rel="canonical">` URL is usable when it is inside an allowed prefix and allowed by robots.txt. A page whose usable canonical URL differs from its own MUST produce no document, and the canonical URL MUST be requested so its own response gives the document. Otherwise a page's identity is its URL after redirects; one identity MUST give one document.

#### Scenario: Two URLs, one page

- **WHEN** `https://docs.example.com/handbook/leave?ref=nav` and `https://docs.example.com/handbook/leave` both declare the canonical URL `https://docs.example.com/handbook/leave`
- **THEN** one document is ingested, with source URI `web://<source>/https://docs.example.com/handbook/leave`

#### Scenario: An alias doesn't mask its canonical page

- **WHEN** the crawl reaches the alias `https://docs.example.com/handbook/leave?ref=nav` first, and the canonical page `https://docs.example.com/handbook/leave` is `noindex`
- **THEN** the canonical page is requested and no document is ingested for either URL

#### Scenario: A canonical URL outside the scope is ignored

- **WHEN** an in-scope page declares a canonical URL on another site
- **THEN** the page is identified by its own URL


### Requirement: Web crawler skips binaries

The web connector MUST NOT request a link whose path ends in a known binary file extension. A response whose media type is not `text/html`, `application/xhtml+xml` or `text/plain` MUST be refused before its body is read and counted as `skipped{reason="unsupported"}`. A page whose body contains a NUL byte, whose extracted text is empty, or whose extracted text exceeds 1,000,000 UTF-8 bytes MUST be skipped as unsupported.

#### Scenario: A PDF link is not requested

- **WHEN** a page links to an in-scope `report.pdf`
- **THEN** that URL is not requested

#### Scenario: A binary content type is refused

- **WHEN** an in-scope URL with no extension answers `Content-Type: image/png`
- **THEN** its body is not read, no document is ingested, and `opencg_ingestion_skipped_total{connector="web",reason="unsupported"}` increases by one

### Requirement: Web page content stays data

The web connector SHALL extract page text with the standard library's HTML parser. It MUST NOT execute, render or evaluate page content, MUST NOT request any resource a page references other than links it follows and robots.txt, and MUST NOT pass page content to any external program or preprocessor.

#### Scenario: Scripts are dropped

- **WHEN** a page contains `<script>alert('x')</script>` and a paragraph `Annual leave is 20 days.`
- **THEN** the document body contains `Annual leave is 20 days.` and does not contain `alert`

#### Scenario: Images are not requested

- **WHEN** a crawled page contains `<img src="/handbook/logo.png">` and `<link rel="stylesheet" href="/handbook/site.css">`
- **THEN** neither URL is requested

### Requirement: Web page text and title

The web connector MUST drop `script`, `style`, `noscript`, `template`, `svg`, `math`, `iframe`, `object`, `embed` and `canvas` elements with their content, separate blocks with a blank line, and turn `h1` to `h6` into Markdown heading lines that end with a single line break, so a heading stays in one paragraph with the block after it. A document's title MUST be the page's `<title>`, else its first `h1`, else its URL path.

#### Scenario: Title fallback

- **WHEN** a page has no `<title>` and its first `h1` is `Leave policy`
- **THEN** the document's title is `Leave policy`

#### Scenario: Headings become heading paths

- **WHEN** a page has `<h1>Leave</h1><h2>Annual</h2><p>20 days</p>`
- **THEN** the chunk holding `20 days` has the heading path `Leave > Annual`


### Requirement: Web crawl is bounded

A web crawl SHALL start from the start URLs at depth 0 and queue a page's links only below `max_depth`. It MUST stop after `max_pages` page requests (robots.txt not counted) or at `max_run_minutes`, never sleeping past that deadline. A response over `max_page_bytes` or slower than `timeout_seconds` MUST be a failed item. When no start URL yields an ingested page, a `noindex` page, an in-scope canonical URL or an in-scope redirect, the run MUST fail.

#### Scenario: Depth limit

- **WHEN** a source has `max_depth: 1` and the start page links to page A, which links to page B
- **THEN** A is requested and B is not

#### Scenario: Page budget

- **WHEN** a source has `max_pages: 3` and the site has ten linked in-scope pages
- **THEN** exactly three page requests are made

#### Scenario: A huge Crawl-delay doesn't hold the run

- **WHEN** a source has `max_run_minutes: 5` and robots.txt sets `Crawl-delay: 86400`
- **THEN** the crawl stops after its first page request without sleeping, and the run finishes

#### Scenario: A start URL redirecting out of scope fails the run

- **WHEN** a source's only start URL answers `301` to a URL outside its allowed prefixes
- **THEN** the run fails

#### Scenario: Unreachable start URL fails the run

- **WHEN** a source's only start URL times out
- **THEN** the run fails, its status is `failed`, and the stored cursor is unchanged

### Requirement: Web change detection

The web connector's cursor SHALL record a digest of the documents a crawl produced and the source URIs of the pages the source holds. When a crawl has no failed items and no deletions, and its digest equals the cursor's, `list_changes` MUST return no changed items with the same cursor. A cursor that can't be decoded MUST be treated as no cursor.

#### Scenario: An unchanged site ingests nothing

- **WHEN** a scheduled run crawls a site whose pages and text are the same as at the stored cursor
- **THEN** the run ingests nothing, opens no embedding client, and records the run as unchanged

#### Scenario: A changed page re-ingests

- **WHEN** one page's text changes after the stored cursor
- **THEN** the run ingests the crawled pages and stores a new cursor

#### Scenario: A corrupt cursor means a full run

- **WHEN** the stored cursor is not a valid web cursor
- **THEN** the run crawls as a full run and nothing is reported deleted

### Requirement: Web pages that are gone are tombstoned

For each page source URI in the previous cursor, the web connector SHALL take an outcome from the crawl, or, when the crawl did not request its URL, from a direct request after the crawl that follows no links. It MUST report the URI in the change set's `deleted` list when the page answers `404` or `410`, is `noindex`, is disallowed by robots.txt, answers `301` or `308`, declares a canonical URL other than its own, answers an unsupported content type, or duplicates another page.

#### Scenario: A removed page is tombstoned

- **WHEN** a page ingested by the previous run now answers `404`
- **THEN** its document and chunks are tombstoned, each with an `access_audit_log` row whose `reason` is `source_deleted`

#### Scenario: A page newly disallowed is withdrawn

- **WHEN** a page ingested by the previous run is now disallowed by robots.txt
- **THEN** it is not requested, and its document and chunks are tombstoned

### Requirement: Web pages that fail are kept

The web connector MUST NOT report a remembered page deleted when its request failed (another status, a timeout, a connection error, an oversized response), its origin's robots.txt was unavailable, it answered a temporary redirect, or the budget ran out before it was checked; such a page MUST stay in the new cursor's pages. A remembered page that is still indexable MUST be ingested even when no crawled page links to it.

#### Scenario: A failing page is kept

- **WHEN** a page ingested by the previous run now answers `500`
- **THEN** it is not tombstoned, the run counts it as `skipped{reason="fetch_error"}`, and the stored cursor is unchanged

#### Scenario: An unlinked page is kept

- **WHEN** a page ingested by the previous run is no longer linked from any crawled page but still answers `200`
- **THEN** it is ingested again and not tombstoned

#### Scenario: A page past the budget is kept

- **WHEN** the run reaches `max_pages` before checking a page ingested by the previous run
- **THEN** the page is not tombstoned and stays in the new cursor's pages

### Requirement: Web classification by host

The web connector's `metadata` SHALL give each page the attributes `url` (the canonical URL) and `content_type`, and the canonical URL's host as its classification key, so a source's `classification_map` can map hosts to classifications.

#### Scenario: A host maps to a classification

- **WHEN** a `web` source has `classification_map: {"hr.intranet.example.com": "confidential:hr"}` and crawls a page on that host
- **THEN** the page and its chunks have `classification = "confidential:hr"`

#### Scenario: An unmapped host is skipped

- **WHEN** the same source crawls an in-scope page on a host not in the map
- **THEN** no document is ingested for it and `opencg_ingestion_skipped_total{reason="unmapped_classification"}` increases by one

### Requirement: Web errors don't expose hosts

Before an error of a `web` source is stored, logged or returned, each start URL and allowed prefix MUST be replaced with `<options.start_urls>` or `<options.allowed_prefixes>`, each of their hosts with `<options host>`, and each `allow_private_hosts` entry with `<allowed host>`, both as written and in normalised (lowercase) form.

#### Scenario: A failed run's error hides the host

- **WHEN** a `web` source with start URL `https://Intranet.Example.com/handbook/` fails because its start URL times out
- **THEN** its `last_error` on `/connectors` and the run's `error` on `/runs/recent` do not contain `intranet.example.com`

### Requirement: Safe HTTP connections and redirects

`safe_http` MUST connect only to an address it checked, verify TLS against the URL's host, and ignore proxy and `.netrc` settings. It MUST check each redirect target before requesting it, refuse `https` to `http`, drop sensitive headers when the origin changes, and follow at most the caller's limit, returning the redirect unfollowed when the limit is 0. Errors MUST name the host, never a resolved address.

#### Scenario: Connection is pinned to the checked address

- **WHEN** a request is made to a host that passed the check
- **THEN** the TCP connection is opened to the checked address, and the request's `Host` header names the host

#### Scenario: The next checked address is tried

- **WHEN** a host resolves to a public IPv6 and a public IPv4 address and connecting to the IPv6 one fails
- **THEN** the connection is opened to the IPv4 address

#### Scenario: Redirect to a private address refused

- **WHEN** a public URL redirects to `http://10.0.0.5/`
- **THEN** the redirect is not followed and the call fails

#### Scenario: Unfollowed redirect

- **WHEN** a caller with a redirect limit of 0 requests a URL that answers `301`
- **THEN** the call returns the `301` response with its resolved `Location`, and no second request is made
