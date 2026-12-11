# Design: web indexer

## Context

What this builds on (verified against `add-connector-framework` at `2922569`, this change's base):

- **The interface.** `Connector` (`connectors/base.py`) is constructed per run with its source, the config and resolved `Secrets`, and used as a context manager. It declares `name`, `options_model`, `uri_prefix_for(source)` (from settings alone), optional `validate_source(source)` and `sensitive_strings(source)`, and implements `discover`, `fetch`, and optionally `list_changes`, `chunk` and `metadata`. The methods are synchronous; `sync.run_source` calls them in a worker thread.
- **Startup.** `sources._resolve` validates `options` with `options_model`, checks `secret_names`, calls `validate_source`, and checks the prefix shape and that no two sources' prefixes overlap. An error names the source and the field.
- **Runs.** `sync._collect` calls `list_changes(cursor)`, then `fetch` per ref. A `fetch` that returns `None` counts as `skipped{unsupported}`; one that raises counts as `skipped{fetch_error}` and holds the cursor. A URI in both `changed` and `deleted` is not deleted. Deleted URIs outside the prefix fail the run. Each deleted URI's live chunks and document are tombstoned with one `access_audit_log` row each (`reason = source_deleted`). `metadata().classification_key` goes through the source's `classification_map`. `chunk()` returns a `ChunkPlan`.
- **The cursor** is opaque text, saved only after a run in which no fetch raised, no embedding failed and the run wasn't truncated, and discarded when the source's settings fingerprint (which covers `options`) changes.
- **Redaction.** Errors of a configured source have every string option value of four or more characters replaced with `<options.NAME>`, and secret values with `***`, before they are logged, stored in `connector_state.last_error` or put on a run record. List-valued options are not covered by the default `sensitive_strings`.
- **`GET /connectors`** is built from `registry.CONNECTORS` and `registry.DEFERRED`; `web` is deferred today with the reason "deferred: ships with add-web-indexer".
- **HTTP stack.** `httpx 0.28.1` over `httpcore 1.0.9` is already an ingestion dependency. `httpx.HTTPTransport` builds an `httpcore.ConnectionPool`, whose network backend's `connect_tcp(host, port, ...)` is the one place a TCP connection is opened; TLS is then started with `server_hostname` set to the URL's host.
- **The parallel `add-custom-api-connector`** (same base) builds `opencg_ingestion.safe_http` for both connectors: `FetchPolicy`, `check_url`, `check_address`, `PinnedBackend`, `safe_client`, `safe_get`. This change builds that module to the same interface (D3).

## Goals / Non-Goals

**Goals:**

- A source defined only in `opencg.yaml` crawls an allow-listed part of the web through the framework, with no change to the framework.
- robots.txt, `nofollow`, `noindex` and a polite pace are obeyed on every request.
- One document per page, identified by its canonical URL, so tombstones and re-ingests hit the right entity.
- Pages that are gone are tombstoned; pages that merely failed are not.
- No request reaches a loopback, link-local, metadata or (unless allow-listed) private address, including through DNS rebinding or redirects.
- Bounded work: requests, run time, response size and page text are capped.
- Page content is never executed or handed to an external tool.

**Non-goals:** JavaScript rendering; sitemaps; conditional requests; authenticated crawling; PDF and Office documents; parallel fetching; a UI or HTTP route to manage sources; any framework change.

## Decisions

### D1. Name, prefix and URIs

- The registry name is `web`, which `GET /connectors` has always listed. It is the entity `source`, the Qdrant collection suffix and the metrics `connector` label (framework D1).
- `uri_prefix_for(source)` is `web://<source name>/`. Source names are unique and can't contain `/`, so two web sources never overlap, and the prefix needs no I/O.
- A page's URI is `web://<source name>/<canonical URL>` (D5), for example `web://handbook/https://intranet.example.com/handbook/leave`. The canonical URL is already normalised and percent-encoded, so it is used as is. Its entity ID is `stable_entity_id(tenant, uri)`.
- Two sources may crawl the same site; their documents are separate (different URIs), as two git sources of forks are. Renaming a source re-IDs its pages, as for the custom API connector; `docs/OPERATIONS.md` says so.

*Alternative:* a prefix from the start URL's host, rejected because a source may have start URLs on several hosts, and because the prefix must come from settings with no I/O while the canonical host is only known after fetching.

### D2. Options

```yaml
ingestion:
  sources:
    - name: handbook
      connector: web
      classification: internal
      classification_map: {}              # optional; the key is the page's host (D9)
      schedule: {every_minutes: 1440}
      options:
        start_urls:                       # 1..20
          - https://intranet.example.com/handbook/
        allowed_prefixes: []              # default: each start URL's directory
        max_depth: 3                      # 0..10 link hops from a start URL
        max_pages: 500                    # 1..5000 page requests per run
        max_run_minutes: 60               # 1..720
        delay_seconds: 1.0                # 0.5..60 between requests to one site
        allow_private_hosts: []           # hosts that may resolve to private ranges
        allow_http: false                 # true to allow plain http
        timeout_seconds: 20               # 1..120 per request
        max_page_bytes: 5000000           # 1024..20000000 per response
```

A strict Pydantic model (`extra="forbid"`), checked by the framework at startup with `options.<field>` in the error:

- `start_urls` and `allowed_prefixes`: absolute, scheme `https` (or `http` with `allow_http: true`), a host, no user or password, no fragment, at most 2,000 characters. Each is normalised (D5) before use. An allowed prefix also has no query and its path ends in `/`, so `https://a.example/docs/` can't match `https://a.example/docs-secret/` or `https://a.example.evil.example/`. Every start URL must fall under an allowed prefix.
- The default `allowed_prefixes` is each start URL cut after the last `/` of its path (`https://h/handbook/index.html` gives `https://h/handbook/`), the narrowest useful scope.
- `allow_private_hosts`: hostnames, lowercased, matched exactly (D3).
- The `User-Agent` is fixed: `opencg-web-indexer/1.0 (+https://github.com/Intelliware/opencg)`, and robots.txt rules are matched for the product token `opencg-web-indexer`. It isn't configurable, so a source can't pose as another crawler (Open questions).

The web connector needs no secrets (`secret_names` is empty): authenticated crawling is out of scope.

### D3. The safe-HTTP module (`opencg_ingestion.safe_http`)

One module, no connector knowledge, with the interface `add-custom-api-connector` builds (its D3; this change's copy started from that branch's work in progress, so the two files differ only by the additions named below):

```python
@dataclass(frozen=True)
class FetchPolicy:
    schemes: frozenset[str] = frozenset({"https"})
    allow_private_hosts: frozenset[str] = frozenset()
    timeout_seconds: float = 30
    max_bytes: int = 10_000_000
    max_redirects: int = 3
    accept_content_types: tuple[str, ...] = ()     # empty: any
    ca_file: str | None = None

def check_url(url, policy) -> httpx.URL                       # scheme, host, no credentials
def check_address(ip, *, private_ok: bool) -> str | None      # None, or the blocked category
class PinnedBackend(httpcore.NetworkBackend)                 # resolves, checks, connects only to checked addresses
def safe_client(policy, deadline, *, resolver, inner_backend, transport) -> httpx.Client
def safe_get(url, policy, *, headers, sensitive_headers, resolver, clock,
             inner_backend, transport) -> SafeResponse
```

- **Address policy.** `check_address` unwraps an IPv6 address that embeds an IPv4 one (IPv4-mapped, NAT64 `64:ff9b::/96`, 6to4 `2002::/16`, Teredo) and checks both. Always refused: loopback, link-local (including `169.254.169.254` and `fe80::/10`), unspecified and the whole of `0.0.0.0/8` (which Linux routes to the local host, while Python classes `0.0.0.1` and up only as private), multicast, reserved, and the named metadata addresses `169.254.169.254`, `169.254.170.2`, `fd00:ec2::254` and `100.100.100.200`. Refused unless the host is in `allow_private_hosts`: every other address that isn't globally routable (RFC 1918, `100.64.0.0/10`, `fc00::/7`, documentation and benchmarking ranges). An allow-listed host still can't reach loopback, link-local or metadata addresses. Python's `is_global` alone misses multicast and NAT64, hence the explicit checks.
- **Every address must pass**, so a DNS answer mixing a public and a private address is refused.
- **Pinned connections.** `safe_client` builds an `httpx.Client(trust_env=False, follow_redirects=False)`, storing no cookies and asking for no compression, whose transport's connection pool uses `PinnedBackend`. It delegates `sleep` to the default backend and refuses `connect_unix_socket`. Its `connect_tcp(host, port, ...)` resolves the host (in a thread, bounded by the deadline), refuses the host if any address is blocked, and tries each checked address in the resolver's order, within the remaining connect timeout, until one connects (so a dual-stack host whose IPv6 address comes first still works from an IPv4-only container); `httpcore` then starts TLS with the URL's host as `server_hostname`, so certificates are verified as usual. The check and the connection use one DNS answer, so a rebinding answer can't redirect it. Setting the backend means replacing `HTTPTransport._pool` with a pool built the same way (a private attribute of `httpx`); a test asserts that requests go through `PinnedBackend`, so an `httpx` upgrade that breaks this fails the suite rather than silently unpinning.
- **`trust_env=False`** ignores `HTTP(S)_PROXY`, `NO_PROXY` and `.netrc`.
- **Redirects** (301, 302, 303, 307, 308) are followed by `safe_get` itself, at most `max_redirects` times; each `Location` is resolved against the current URL and passes `check_url` before the request and `PinnedBackend`'s address check when it connects. An `https` to `http` redirect is refused even when `http` is allowed. Headers in `sensitive_headers` are dropped when the origin changes. With `max_redirects = 0` a redirect response is returned to the caller as a `SafeResponse` with `status_code` and `location` set, which the crawler uses to apply its own scope and robots.txt checks to every hop (D4). It changes nothing for a caller that leaves `max_redirects` above zero.
- **Order of checks on a response.** (1) A redirect status (301, 302, 303, 307, 308) is followed, or, with `max_redirects = 0` or the limit reached, returned unfollowed as a `SafeResponse` with empty `content` and the resolved `location`, without looking at its content type or body. (2) Any other status outside 2xx raises `HttpStatusError`, without looking at its content type or body. (3) Only a 2xx response is checked for its content type, `Content-Length` and streamed size. So a `503` error page with an unexpected content type is a failed request, never an unsupported one, and a redirect with no `Content-Type` is still a redirect.
- **Size and time.** A `Content-Length` above `max_bytes` fails before reading; the body is streamed and fails as soon as it passes `max_bytes`. One deadline covers the whole call, redirects included.
- **Content type.** With `accept_content_types` set, a response whose media type isn't in it raises `UnexpectedContentType` before the body is read.
- **Status.** A final status outside 2xx that isn't a returned redirect raises `HttpStatusError` with `status_code`, never the response body.
- **Errors.** `UnsafeUrlError` (a `ValueError`: scheme, credentials, blocked address, `https` to `http`) and `FetchError` (a `RuntimeError`) with its subclasses `FetchTimeout`, `HttpStatusError` (`status_code`), `UnexpectedContentType` (`media_type`) and `ResponseTooLarge`. A compressed response (which the client doesn't ask for) and connection or TLS failures are plain `FetchError`s. Messages are the module's own words: they name the host, never the resolved address (which would describe internal network layout to anyone with `ingestion.read`) and never text the server sent.
- **`SafeResponse`** has `url` (final), `status_code`, `headers`, `content` (bytes), `location` (for an unfollowed redirect) and a `media_type` property.

*Merging with `add-custom-api-connector`:* whichever change merges second deletes its own copy of `safe_http.py` and keeps the other's, adding anything it relies on that is missing (for this change: the `max_redirects = 0` return, `SafeResponse.location` and `media_type`, and the `HttpStatusError`, `UnexpectedContentType` and `ResponseTooLarge` subclasses, whose messages are the same as the plain `FetchError`s they replace), with both test files kept. *Alternatives:* reuse `repo_url.validate_repo_url`, rejected because it allows git schemes only and checks before git resolves again; a library such as `advocate`, rejected because it wraps `requests`, not `httpx`; an egress proxy, the stronger control, recommended in `docs/OPERATIONS.md` but not something compose can impose.

### D4. The crawl

`list_changes(cursor)` runs one crawl and returns its change set; `discover()` runs one if none has run on this connector yet; `fetch(ref)` returns the document the latest crawl built (git and the custom API connector work the same way). A crawl is breadth-first over a queue of `(url, depth)`, seeded with the start URLs at depth 0:

1. **Normalise** the URL (D5). Skip it if already seen this crawl, if it is outside every allowed prefix, if it is longer than 2,000 characters, or if its path ends in a binary extension (`.pdf`, `.zip`, `.png`, `.jpg`, `.gif`, `.mp4`, `.docx`, `.xlsx`, `.exe` and similar; the list is in `web.py`). Skipped links aren't requested and aren't counted.
2. **robots.txt** for the URL's origin, fetched once per crawl (D6). A disallowed URL isn't requested.
3. **Budget.** Stop the crawl if `max_pages` page requests have been made or `max_run_minutes` have passed. The crawl is then *truncated* (D7).
4. **Pace.** Wait until `max(delay_seconds, Crawl-delay)` has passed since the last request to that origin. If that wait would end after the run's deadline (`max_run_minutes` from the start of the crawl), the crawl stops at once as *truncated*, without sleeping, so no `Crawl-delay` can hold the scheduler past `max_run_minutes`. The clock and sleep are injected, so tests don't wait.
5. **Request** with `safe_get` (`max_redirects = 0`, accepting `text/html`, `application/xhtml+xml` and `text/plain`, the source's timeout and `max_page_bytes`).
6. **Outcome:**
   - `2xx`: parse (D8). The robots directives are read (below); `noindex` produces no document, `nofollow` stops link-following from this page. Otherwise the page becomes a document under its identity (D5). Links (`<a href>` without `rel="nofollow"`, resolved against the page's first `<base href>` if any, else the page URL) are queued at `depth + 1` when `depth < max_depth`.
   - A redirect (301, 302, 303, 307, 308) with a `Location`: the target is normalised and queued at the same depth (subject to steps 1 to 3 like any URL), so a redirect to another site is never followed; the redirecting URL gets no document. A redirect from `https` to `http` is refused (the target isn't queued), even when `allow_http` is true, as `safe_get` refuses one. A missing `Location` is a failure.
   - `404` or `410`: *gone*.
   - A content type other than the three: *unsupported* (a binary).
   - Anything else (other statuses, timeouts, connection or TLS errors, a response over the size cap, a blocked address): *failed*.
7. **Start URLs.** At least one start URL must yield an ingested page, a `noindex` page, a page whose canonical URL is in scope, or a redirect to an in-scope URL. If none does (every one failed, was gone, was unsupported, redirected out of scope or to `http`, or was refused by robots.txt, an unavailable robots.txt or the address policy), `list_changes` raises with the first start URL's outcome, so the run fails (`status = failed`, cursor unchanged, retried by the scheduler) instead of succeeding empty. The framework records no per-item skips for a run that fails this way.

**Robots directives.** Both every `X-Robots-Tag` header (several headers, and comma-separated values within one, are combined) and every `<meta name="robots">` element count. A directive applies when it is untargeted or targeted at `opencg-web-indexer` (`X-Robots-Tag: opencg-web-indexer: noindex`, `<meta name="opencg-web-indexer">`); one targeted at another crawler is ignored. `none` means `noindex, nofollow`. Names are matched case-insensitively.

The crawl runs in the framework's worker thread, one request at a time. A span `ingestion.web.crawl` records `pages`, `requests`, `failed`, `gone`, `unsupported` and `truncated`, never a URL.

### D5. Canonical URLs and identity

- **Normalisation** (`normalise_url`): resolve against the base URL; lowercase the scheme and host (IDNA-encoded by `httpx.URL`); drop a default port (`:443` for `https`, `:80` for `http`); remove dot segments; an empty path becomes `/`; drop the fragment and an empty `?`. Percent-encoding, the query and a trailing slash are kept as given, because servers may treat them as different resources.
- **The canonical URL** is the first `<link rel="canonical" href>` in the page, resolved against the page's URL (honouring `<base href>`) and normalised. It is used only when it is inside an allowed prefix and robots.txt allows it; otherwise the page's own URL is its identity. A canonical URL can therefore never move a page outside the source's scope.
- **The canonical page speaks for itself.** A page whose usable canonical URL differs from its own produces no document. Its canonical URL is queued at the same depth (subject to D4 steps 1 to 3, if not already requested), so the document comes from the canonical page's own response: its content, links, `noindex` and status. An alias crawled first can therefore never mask the canonical page. A page reached as another page's canonical target is identified by its own URL whatever canonical it declares, so canonical chains and loops end after one hop.
- **One document per URL.** When two fetched URLs end up with the same identity, the first to produce a document wins and the later one is a duplicate.
- **Unavailable robots.txt.** When the canonical URL's origin has an unavailable robots.txt (D6), the alias is recorded as *failed*: its identity can't be settled this run, so the cursor holds and nothing is deleted.
- **The redirect target is the page's URL.** A page reached through a redirect is identified by the target, not the URL that redirected.

### D6. robots.txt

- Fetched from `<scheme>://<host>[:<port>]/robots.txt` with `safe_get` (up to 3 redirects, each re-checked by the address policy; any content type; at most 512 KiB), with the same `User-Agent`, just before the origin's first page. It isn't paced itself: the pace and `Crawl-delay` (which only robots.txt can give) apply between page requests.
- Parsed with `protego` (`Protego.parse`), queried with `can_fetch(url, "opencg-web-indexer")` and `crawl_delay("opencg-web-indexer")`. `protego` implements RFC 9309: the most specific (longest) matching rule wins, `Allow` wins a tie, and `*` and `$` wildcards work. The standard library's `urllib.robotparser` applies the first matching rule in file order, so `Allow: /` followed by `Disallow: /private/` lets it fetch `/private/`; that is why it isn't used.
- **Outcomes, per RFC 9309:** `2xx` is parsed; `4xx` (including `404`) means no restrictions; `5xx`, a timeout, a connection error or a response over 512 KiB means the site is *unavailable* for this run: none of its pages is requested, and each queued page of that site is recorded as *failed* (so the cursor holds and nothing on the site is deleted).
- **`Crawl-delay`** is honoured in full: the pace for that origin is the larger of it and `delay_seconds`. A wait that would pass the run's deadline stops the crawl as truncated instead of sleeping (D4 step 4), so a very large (or infinite) delay can't hold the scheduler past `max_run_minutes`. A negative or unparseable value is ignored.
- robots.txt requests don't count toward `max_pages`; a crawl makes at most one per origin, and origins are bounded by the allowed prefixes.

### D7. Change detection, the cursor and deletions

The framework keeps no per-item state, so the cursor carries what the next run needs: `"web1:" + base64url(zlib(JSON))` with

```json
{"digest": "<sha256>", "pages": ["web://handbook/https://intranet.example.com/handbook/", "..."]}
```

- `pages` is the sorted list of URIs this source's documents live under after the run.
- `digest` is the SHA-256 of the canonical JSON of `[(uri, content_hash)]` for the documents produced, plus the carried-forward URIs (below).

Every URI in the previous cursor's `pages` (a *remembered page*) gets an outcome. When the crawl requested its URL, the outcome is the crawl's; otherwise, after the crawl, the URL is checked directly, in sorted order, through the same steps (scope, robots.txt, budget, pace, request) but without following its links:

| Outcome for a remembered page | Result |
|---|---|
| Indexable page under the same canonical URL | a document, as if crawled (so a page that is still live but no longer linked stays) |
| Gone (`404`, `410`), `noindex`, disallowed by robots.txt, permanent redirect (`301`, `308`), canonical URL elsewhere, unsupported content type, or a duplicate of another canonical URL | reported in `deleted` |
| Failed, robots.txt unavailable, a temporary redirect (`302`, `303`, `307`), or not checked because the budget ran out | *carried forward*: listed in the new cursor's `pages`, neither ingested nor deleted |

A remembered page that is no longer under any allowed prefix can only follow a change to `allowed_prefixes`, which changes the fingerprint and discards the cursor (no previous `pages`), so this table never sees one.

The change set:

- **Failures** are listed in `changed` as refs whose `fetch` raises with the failure (`hint = {"error": ...}`), so the framework counts them as `skipped{fetch_error}` and holds the cursor. Their URI is `web://<source>/<normalised URL>`.
- **Unsupported** responses are listed in `changed` as refs whose `fetch` returns `None` (`skipped{unsupported}`), unless the URI is a remembered page, in which case it is only in `deleted` (the framework ignores a deletion of a URI also in `changed`).
- **Documents** are listed in `changed`.
- **Unchanged:** when there are no failures, no deletions, and the digest equals the previous cursor's digest, `list_changes` returns `ChangeSet(changed=[], cursor=<the given cursor>, complete=False)`; the framework ingests nothing and records the run as `unchanged`. The contract check's "a second listing with the returned cursor reports no changes" holds.
- Otherwise `cursor` is the new cursor, and `complete` is true when the crawl wasn't truncated and nothing failed. With `cursor = None` (a first or full run), a clean crawl is complete, as the contract requires.

This is why a page is never deleted on a guess: only a definite answer from the site removes it, and anything uncertain either holds the cursor or is carried forward to be checked again. Deletion runs through the framework's reported-deletion path, so each tombstone has an `access_audit_log` row with `reason = source_deleted`.

**Size.** `max_pages` (at most 5,000) and the 2,000-character URL cap bound `pages`; compressed, a 5,000-page cursor is typically under 100 KB, in a `TEXT` column. A cursor that fails to decode (another version, corruption) is treated as no cursor: a full run with nothing remembered, which is safe.

*Alternatives:* no deletions until the generic removal sweep of `tombstone-deleted-git-files` reaches the framework (the custom API connector's choice), rejected because a crawl's listing is incomplete by nature (a page can fail, be unlinked or fall past the budget), so a sweep over it would delete live pages; per-page state in a new table, rejected as a framework change for something the opaque cursor carries; conditional requests to make unchanged polls cheaper, left for later (Open questions).

### D8. Page text: `opencg_ingestion.web_html`

A subclass of the standard library's `html.parser.HTMLParser`, one pass:

- **Dropped with their content:** `script`, `style`, `noscript`, `template`, `svg`, `math`, `iframe`, `object`, `embed`, `canvas`, and `head` except `title`, `base`, `link rel=canonical` and `meta name=robots`.
- **Text:** `h1` to `h6` become Markdown heading lines (`#` to `######`), so the paragraph chunker records heading paths. `p`, `div`, `section`, `article`, `li`, `tr`, `blockquote` and `pre` are blocks, separated by a blank line (`\n\n`), which is where the chunker splits paragraphs. A heading line starts a new block but ends with a single `\n`, so consecutive headings and the block after them form one paragraph: `<h1>Leave</h1><h2>Annual</h2><p>20 days</p>` gives `# Leave\n## Annual\n20 days`, and `chunk_text` (which takes a short document's heading path from its first paragraph, and a long one's from the start of each paragraph) records `Leave > Annual`. `br` is a single `\n`; `li` gets `- `; table cells are joined with ` | `; whitespace is collapsed outside `pre`. Character references are decoded by the parser.
- **Title:** `<title>`, else the first `h1`, else the URL's path; trimmed to 500 characters.
- **Charset:** the `Content-Type` charset, else a `<meta charset>` or `http-equiv` declaration in the first 2,048 bytes, else UTF-8; an unknown codec falls back to UTF-8; undecodable bytes are replaced.
- **Rejected as unsupported:** a body containing a NUL byte (a binary served with a text type), empty text after extraction, or text over 1,000,000 UTF-8 bytes (git's `MAX_FILE_BYTES`).
- `text/plain` pages are taken as text with no headings; the title is the URL's path.

Nothing is executed, rendered, or fetched from the page: images, stylesheets, scripts and frames are never requested. No external tool or preprocessor touches the content. *Alternatives:* BeautifulSoup or `lxml`, rejected as dependencies (and `lxml` as a C parser on untrusted input) for what one stdlib parser pass does; `html2text`, a GPL-3.0 dependency.

### D9. Documents

- `title`, `body` as in D8. `content_hash` is the SHA-256 of `title + "\0" + body`, so markup-only churn (a rotating token in a script) doesn't count as a change. `source_revision` is the content hash.
- `metadata` is `{"url": <canonical URL>, "content_type": <media type>}`. The canonical URL is the document's identity and its citation link, so it is stored; it is protected by the page's classification like the rest of the entity.
- `metadata()` returns those attributes with `classification_key` = the canonical URL's host, so an operator can map hosts to classifications (`classification_map: {"hr.intranet.example.com": "confidential:hr"}`). Without a map, the source's classification applies (framework D5); with one, an unmapped host is skipped, as the framework does for any unmapped key.
- `chunk()` always returns `ChunkPlan("text", headings=<HTML>)`. A page at `/setup.py` is never sent to graphifyy: web content is not source code, and the code path runs a parser on it (the `upgrade-graphifyy` lesson). `force_text` is irrelevant.

### D10. Redaction

`sensitive_strings(source)` returns the framework's string option values, plus each start URL and allowed prefix (as `<options.start_urls>` and `<options.allowed_prefixes>`), each of their hosts (as `<options host>`) and each `allow_private_hosts` entry (as `<allowed host>`), longest first (the framework's `redact` already orders by length). Because `redact` matches case-sensitively and errors carry normalised (lowercased) URLs and hosts, each value is emitted both as written in `opencg.yaml` and in its normalised form. So a run-level error stored in `last_error` and shown on `/connectors` doesn't reveal internal hostnames. Per-page failures are logged with the page's URI, as git logs a file path; they are not stored on `/connectors`.

### D11. Registry and `/connectors`

`registry.CONNECTORS` gains `"web": WebConnector`; `DEFERRED` loses `web`. `GET /connectors` then lists `web` with `supported = true` and its sources. The tests that assert the deferred set change with it.

The framework's `Ingestion HTTP surface` and `Connector and source status` requirements (not yet archived) name `web` as deferred. This change MODIFIES them, starting from that change's text, so it must archive after it; the baseline admin UI scenario that names `web` as deferred changes too. `add-custom-api-connector` modifies the same three blocks to drop `custom-api`; whichever archives second keeps both edits.

### D12. Metrics, tracing and token accounting

No new metric. Runs, documents, chunks, skips (`unsupported`, `fetch_error`, `unmapped_classification`) and tombstones are counted by the framework with `connector = "web"`. The crawl span is D4's. No model call is added; embedding and extraction go through `ingest_documents`, which already accounts tokens.

### D13. Tests

All offline, never the internet:

- `safe_http`: the address table (each refused category, private with and without the allow-list, embedded IPv4 forms), URL checks, a mixed DNS answer, the pinned backend (a fake inner backend records the address it was asked to dial, while the Host header keeps the name), redirects (re-checked, downgrade refused, sensitive header dropped across origins, limit, and the unfollowed redirect returned with `max_redirects = 0`), size caps (by `Content-Length` and while streaming), the deadline, content-type refusal and non-2xx statuses. Requests go through `httpx.MockTransport` or a fake network backend, with a fake resolver.
- `web_html`: headings, lists, tables, dropped elements, title fallbacks, charset detection, canonical and `<base href>`, robots meta, `rel="nofollow"`, NUL and size rejection.
- The connector, against a fake site served by `httpx.MockTransport` behind `safe_get` with a fake resolver: `check_connector_contract`; scope (prefix boundary, redirect out of scope, canonical out of scope); robots.txt (disallow, longest-match allow, `4xx` allows all, `5xx` makes the site unavailable, `Crawl-delay` pacing on the injected clock); `nofollow` (meta, header, link) and `noindex`; depth and `max_pages`; `max_run_minutes`; binaries skipped by extension and by content type; duplicates through canonical URLs; the `User-Agent`; the cursor (unchanged digest, every row of the D7 table, a corrupt cursor); the start-URL failure rule; startup errors (bad URL, start URL outside the prefixes, prefix not ending in `/`); and full runs through `sync.run_source` with the framework's fakes (a deletion tombstoned with its audit row, a failure holding the cursor, host-based classification map, redaction of an internal host from a stored error, text chunking for a `.py` URL).

## Risks / Trade-offs

- **No JavaScript rendering.** Pages that build their content in the browser yield little text. A headless browser is a large dependency and runs untrusted code; out of scope.
- **Sequential and paced.** At the default 1 second per request, 500 pages take about 9 minutes, during which the scheduler's single worker runs nothing else. `max_run_minutes` bounds it; operators should schedule large sites daily.
- **Every change re-ingests every page** (D7), because per-page change detection needs per-page state the framework doesn't keep. `insert_entity` upserts idempotently, so it costs embedding work, not correctness. Conditional requests and per-page hashes are follow-ups.
- **Narrowing the scope leaves old pages live.** A change to `allowed_prefixes` discards the cursor (framework D4), so pages that fall out of scope aren't remembered and aren't deleted. They are removed by the admin tombstone, or by the generic removal sweep once `tombstone-deleted-git-files` brings it to the framework. `docs/OPERATIONS.md` says so.
- **`_pool` is private to `httpx`** (D3). A test fails if an upgrade stops routing through the pinned backend.
- **SSRF protection is in-process.** It covers what the connector sends, not other processes in the container. A network egress policy remains the stronger control.
- **The cursor grows with the site** (D7), up to a bounded size.
- **Canonical aliases cost a request each** (D5): the alias is fetched, then its canonical page. Both count toward `max_pages`.
- **A hostile page can make the crawler work.** Link farms and huge pages are bounded by `max_pages`, `max_depth`, `max_page_bytes` and `max_run_minutes`; the parser is linear in its input.

## Migration Plan

1. Merge after `add-connector-framework`. No schema change, no `db-apply`.
2. Rebuild the ingestion image (new dependency). Deployments without a `web` source behave as before.
3. To add a source: put it in `opencg.yaml`, rebuild and restart ingestion, and run `opencg-ingest source <name>` once to check it.

Rollback: the previous image. A configured `web` source would then fail startup as an unknown connector, so remove it first. Ingested entities stay and remain retrievable.

## Open Questions

Decided by default; the owner may change them at review:

1. **The `User-Agent` is fixed** (D2) and names the project's repository. An operator who wants their own contact URL in it needs a follow-up option.
2. **`Crawl-delay` is honoured in full** (D6), bounded only by `max_run_minutes`.
3. **robots.txt `5xx` makes the whole site unavailable for the run** (D6), as RFC 9309 says, rather than allowing everything.
4. **A page canonicalised elsewhere, `noindex`, or disallowed by robots.txt is deleted** when it was ingested before (D7), because the site has asked for it not to be indexed under that URL.
5. **No sitemaps, conditional requests, authenticated crawling, PDFs or JavaScript rendering.** Each is a follow-up.
6. **The default scope is each start URL's directory** (D2), not its whole host.
7. **`text/plain` pages are ingested** alongside HTML and XHTML (D4).
