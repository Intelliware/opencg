# Design: custom API connector

## Context

What this builds on (verified against `add-connector-framework` at `2922569`, this change's base):

- **The interface.** `Connector` (`connectors/base.py`) is constructed per run with its source, the config and resolved `Secrets`, and used as a context manager. It declares `name`, `options_model`, `uri_prefix_for(source)` (from settings alone), optional `validate_source(source)` and `sensitive_strings(source)`, and implements `discover`, `fetch`, and optionally `list_changes`, `chunk` and `metadata`. The methods are synchronous; `sync.run_source` calls them in a worker thread.
- **Startup.** `sources._resolve` validates `options` with `options_model`, checks `secret_names`, calls `validate_source`, and checks the prefix shape and that no two sources' prefixes overlap. An error names the source and the field.
- **Runs.** `sync._collect` calls `list_changes(cursor)`, then `fetch` per ref, refusing refs outside the prefix, counting `fetch` returning `None` as `skipped{unsupported}`, and failing the run on a document whose `source_uri`, `source` or `entity_id` breaks the rules. `metadata()` attributes are merged over `document.metadata`; its `classification_key` goes through the source's `classification_map`. `chunk()` returns a `ChunkPlan`; `ingest_documents` writes entities with `source = <connector name>` and upserts into the `<prefix><connector name>` Qdrant collection.
- **Secrets and redaction.** `resolve_secrets` reads `{env}` or `{file}` references per run. Errors of a configured source have every secret value (4+ characters) replaced with `***` and every string option value with `<options.NAME>`, before they are logged, stored in `connector_state.last_error` or put on a run record. `GitConnector.sensitive_strings` also redacts the URL's host, because its URL guard names it.
- **The cursor.** Saved only after a run that finished every item; a settings change (the fingerprint covers `options`) discards it.
- **`GET /connectors`** is built from `registry.CONNECTORS` (supported) and `registry.DEFERRED` (with reasons). `custom-api` is in `DEFERRED` today, reason "deferred: ships with add-custom-api-connector".
- **The existing URL guard** (`repo_url.py`) is for git: it resolves the host once and checks `is_global`, but git then resolves again itself, so DNS rebinding is out of its reach (its docstring says so). It allows git schemes only.
- **HTTP stack.** `httpx 0.28.1` over `httpcore 1.0.9` is already a dependency of ingestion. `httpcore`'s connection pool takes a `network_backend`; its `connect_tcp(host, port, ...)` is the one place a TCP connection is opened, and TLS is started afterwards with `server_hostname` set to the URL's host, not the address connected to.

## Goals / Non-Goals

**Goals:**

- A source defined only in `opencg.yaml` turns a JSON API's records into documents with stable IDs, through the framework, with no change to the framework.
- No request reaches a loopback, link-local, metadata or (unless allow-listed) private address, including through DNS rebinding or redirects.
- Bounded work: time, response size, record count and per-record size are capped.
- Response content is never executed or handed to an external tool.
- A helper the web indexer can reuse for the same SSRF rules.

**Non-goals:** pagination; per-record detail requests; methods other than `GET`; request bodies; conditional requests; reported deletions; OAuth flows; a UI or HTTP route to manage sources; rate limiting; any framework change.

## Decisions

### D1. Name, prefix and URIs

- The connector's registry name is `custom-api`, the name `GET /connectors` has always listed. It is also the entity `source`, the Qdrant collection suffix and the metrics `connector` label (framework D1). Qdrant collection names allow hyphens.
- `uri_prefix_for(source)` is `custom-api://<source name>/`. Source names are unique and can't contain `/`, so two custom API sources never overlap, and the prefix needs no I/O.
- A record's URI is `custom-api://<source name>/<id>`, with the ID percent-encoded (`urllib.parse.quote(id, safe="")`), so an ID containing `/`, `#` or `?` stays one path segment and the URI round-trips. The entity ID is the framework's `stable_entity_id(tenant, uri)`.
- Renaming a source changes every URI, so its documents are ingested again under new IDs and the old ones stay live until tombstoned. `docs/OPERATIONS.md` says so. *Alternative:* a prefix from the URL's host and path, rejected because two sources reading different queries of one endpoint would collide, and a host change would re-ID everything just the same.

### D2. Options

```yaml
ingestion:
  sources:
    - name: policy-register
      connector: custom-api
      classification: internal
      classification_map: {}            # optional, keys from fields.classification_key
      schedule: {every_minutes: 60}
      secrets:
        api_token: {env: OPENCG_SOURCE_POLICY_TOKEN}
      options:
        url: https://policies.example.com/api/v1/policies?status=published&limit=1000
        headers: {Accept: application/json}          # static, non-secret
        auth: {header: Authorization, secret: api_token, prefix: "Bearer "}
        records: "$.items[*]"
        fields:
          id: "$.id"                                 # required
          body: "$.content"                          # required
          title: "$.title"                           # optional, defaults to the id
          revision: "$.updated_at"                   # optional, defaults to the content hash
          classification_key: "$.sensitivity"        # optional
          metadata: {owner: "$.owner.name", tags: "$.tags[*]"}   # optional
        body_format: text                            # or markdown
        allow_private_hosts: []                      # hosts that may resolve to private ranges
        allow_http: false                            # true to allow plain http
        timeout_seconds: 30                          # 1..120
        max_response_bytes: 10000000                 # 1024..50000000
        max_records: 5000                            # 1..50000
```

The model is a Pydantic `BaseModel` with `extra="forbid"`, checked by the framework at startup (`options.<field>` in the error):

- `url`: absolute, scheme `https` (or `http` with `allow_http: true`), a host, no user or password, no fragment. The same check runs again per request (D3).
- `headers`: at most 20, names valid HTTP tokens, values printable without CR or LF. A name that matches `authorization`, `proxy-authorization`, `cookie`, or contains `token`, `key`, `secret`, `password`, `session` or `auth` (case-insensitive) is refused, so a credential can't sit in `opencg.yaml` as a "header". This is a heuristic on top of the framework's refusal of literal secrets; it errs on refusing.
- `auth`: optional. `header` is a valid token name, `secret` names an entry of the source's `secrets` (checked in `validate_source`, because the options model can't see `secrets`), `prefix` is printable (default empty). The header is not also allowed in `headers`.
- `records` and every `fields` expression: compiled with the JSONPath library at validation, so a syntax error stops startup naming `options.fields.body` (for example). `records` defaults to `$[*]` (a top-level array).
- `fields.metadata` keys match `^[a-z][a-z0-9_]{0,62}$` and must not be one of the keys the pipeline writes itself (`record_id`, `path`, `chunk_index`, `heading_path`, `symbol_id`), at most 20 of them.
- `allow_private_hosts`: hostnames, lowercased, matched exactly.

`Connector.secret_names` is a fixed class attribute in the framework, but the secret a custom API source needs is named in its options, so the requirement is checked in `validate_source` instead. That uses the framework's existing hook; no framework change.

### D3. The safe-HTTP module (`opencg_ingestion.safe_http`)

One module, no connector knowledge, so `add-web-indexer` imports it as is:

```python
@dataclass(frozen=True)
class FetchPolicy:
    schemes: frozenset[str] = frozenset({"https"})
    allow_private_hosts: frozenset[str] = frozenset()
    timeout_seconds: float = 30
    max_bytes: int = 10_000_000
    max_redirects: int = 3
    accept_content_types: tuple[str, ...] = ()     # empty: any

def check_url(url, policy) -> httpx.URL                       # scheme, host, no credentials
def check_address(ip, *, private_ok: bool) -> str | None      # None, or the blocked category
def resolve_checked(host, port, policy, resolver) -> list[str]
class PinnedBackend(httpcore.SyncBackend)                    # connects only to checked addresses
def safe_client(policy, resolver=socket.getaddrinfo) -> httpx.Client
def safe_get(client, url, policy, *, headers, sensitive_headers) -> SafeResponse
```

- **Address policy.** `check_address` first unwraps an IPv6 address that embeds an IPv4 one (IPv4-mapped `::ffff:0:0/96`, NAT64 `64:ff9b::/96`, 6to4 `2002::/16`, Teredo's client address) and checks both. Always blocked: loopback, link-local (which covers `169.254.169.254` and `fe80::/10`), unspecified, multicast, reserved, and the named metadata addresses `169.254.169.254`, `169.254.170.2`, `fd00:ec2::254` and `100.100.100.200` (the last is in carrier-grade NAT space, so it needs its own entry). Blocked unless the host is in `allow_private_hosts`: every other address that is not `is_global` (RFC 1918, `100.64.0.0/10`, `fc00::/7`, benchmarking and documentation ranges). An allow-listed host still can't reach loopback, link-local or metadata addresses: there is no reason for an API source to call the ingestion container itself or the cloud's instance metadata. Python's `is_global` alone misses multicast and NAT64 (`ipaddress.ip_address("64:ff9b::7f00:1").is_global` is `True`), hence the explicit checks.
- **Every address must pass.** A host resolving to one public and one private address is refused, so a mixed DNS answer can't win a race.
- **Pinned connections close the DNS-rebinding gap.** `safe_client` builds an `httpx.Client(trust_env=False, follow_redirects=False)` whose transport's connection pool uses `PinnedBackend`. Its `connect_tcp(host, port, ...)` resolves `host`, checks every address, and opens the socket to the first checked address through the default `SyncBackend`. `httpcore` then starts TLS with `server_hostname` = the URL's host, so certificate checks are unchanged. Because the check and the connection use the same answer, a second DNS answer can't redirect the connection. Setting the pool means assigning `HTTPTransport._pool`, a private attribute of `httpx`; a test asserts that every request goes through `PinnedBackend`, so an `httpx` upgrade that breaks this fails the suite instead of silently unpinning.
- **`trust_env=False`** ignores `HTTP(S)_PROXY`, `NO_PROXY` and `.netrc`, so neither a proxy nor a stored password changes where a request goes or what it carries.
- **Redirects** are followed by `safe_get` itself, at most `max_redirects` (3) times, for 301, 302, 303, 307 and 308. Each `Location` is resolved against the current URL and goes through `check_url` and `resolve_checked` before the request (and `PinnedBackend` again at connect). An `https` to `http` redirect is refused even when `http` is allowed. When the origin (scheme, host, port) changes, every header in `sensitive_headers` (the auth header) is dropped. A 303 or a 301/302 keeps `GET`, the only method used.
- **Size and time.** `Content-Length` above `max_bytes` fails before reading; the body is streamed and fails as soon as it passes `max_bytes`. One deadline covers the whole call, redirects included: each read and connect gets the remaining time as its `httpx` timeout, and the streaming loop checks the deadline between chunks, so a server that trickles bytes can't hold a run past `timeout_seconds`.
- **Content type.** When `accept_content_types` is set, a response whose media type isn't in it fails before the body is read. The custom API connector accepts `application/json` and any `application/*+json`. This is how binaries are skipped: a PDF or image URL fails the run with "not JSON" instead of being parsed.
- **Status.** A final status outside 2xx fails with the status code and reason phrase, never the response body (which could echo the request's credentials).
- **Errors name the host, not the address.** `UnsafeUrlError("host policies.example.com resolves to a private address; add it to allow_private_hosts if intended")`. The framework redacts the URL and `CustomApiConnector.sensitive_strings` adds the host (as git does), so `/connectors` shows `<options.url host>`. The resolved address is left out because it describes internal network layout to anyone with `ingestion.read`.

*Alternatives:* reuse `repo_url.validate_repo_url`, rejected because it allows git schemes only and checks before git resolves again; a library such as `advocate` or `ssrf-filter`, rejected because the maintained options wrap `requests`, not `httpx`, and the check is about 150 lines we can test fully; an egress proxy, the stronger control, recommended in `docs/OPERATIONS.md` for production but not something compose can impose on every deployment.

### D4. Reading the response

- `safe_get` returns the bytes. The connector parses them with `json.loads` (the standard library: no object hooks, no `eval`). A parse error, a `RecursionError` from deep nesting, or Python's integer-digit limit fails the run with "response is not valid JSON".
- `records` selects the records. Each match must be a JSON object; anything else is counted as an invalid record (D6).
- More than `max_records` records fails the run. Silently ingesting the first N would leave the rest out while the change set claims to be complete, and would save a cursor over a partial listing.

### D5. JSONPath: `python-jsonpath`

`python-jsonpath` (`jsonpath` import, by James Prior; MIT) pinned `>=2.3,<2.4` (2.3.0, released 2026-11-22).

- Pure Python, with no required runtime dependency (`regex` is an optional extra we don't install).
- Implements RFC 9535, the JSONPath standard, so expressions behave the same as in other RFC 9535 tools; filter expressions (`?@.status == 'published'`) are parsed by its own lexer and parser, never with `eval` or `exec`.
- Actively maintained (releases in October, November and December 2026).
- Expressions come only from `opencg.yaml` (operator-written); the data they walk is untrusted. The one residual risk is a filter using `match()` or `search()` with a catastrophic regular expression written by the operator; the time cap does not interrupt a running regex, so `docs/OPERATIONS.md` advises against regex filters on large responses.

*Alternatives:* `jsonpath-ng` (Apache-2.0, depends on `ply`, a pre-RFC dialect with arithmetic extensions); `jsonpath-rfc9535` (same author, requires the `regex` C extension); JMESPath (`jmespath`, a different language, while the Scope says JSONPath).

### D6. Records to documents

For each selected record, each field expression is evaluated against the record:

| Field | Rule | When it doesn't hold |
|---|---|---|
| `id` | exactly one match, a string or an integer (not a boolean or a float), 1 to 512 characters as text | invalid record: not listed, logged with its index, counted in `opencg_ingestion_skipped_total{reason="unsupported"}` |
| duplicate `id` | the first record with an ID wins | later ones are invalid records, as above |
| `body` | a string, or a list of strings joined with blank lines; not blank; no NUL character; at most 1,000,000 UTF-8 bytes (git's `MAX_FILE_BYTES`) | listed, but `fetch` returns `None`: the framework counts it as `skipped{unsupported}` |
| `title` | first match that is a non-blank string, trimmed to 500 characters | the ID |
| `revision` | first match that is a string or a number, as text | the content hash |
| `classification_key` | first match that is a string or a number, as text | `None` (with a `classification_map`, the framework skips it as unmapped) |
| `metadata.<key>` | one match: the value; several: the list; none: the key is left out | — |

- An invalid record has no stable identity, so it can't be a ref. The connector counts it itself through the framework's `record_ingestion_skip` (same counter and reason). It is not in the run summary's `skipped` count; the log line and counter are where it shows.
- `content_hash` is the SHA-256 of the canonical JSON of `{title, body, metadata, classification_key}`, so it is stable across fetches and changes only when what is ingested changes.
- `Document.metadata` is `{"record_id": <id>, **metadata}`. The URL is not stored on entities: it can name an internal host, and entities are readable by anyone entitled to their classification.
- **Chunking.** `chunk()` always returns `ChunkPlan("text", headings=body_format == "markdown")`. A record titled `setup.py` must not be sent to graphifyy: API content is not source code, and the code path runs a parser on it (the `upgrade-graphifyy` lesson: no external parsers or preprocessors on untrusted content beyond what the text path already does). `force_text` is irrelevant and ignored.
- **The body is never interpreted.** It is plain text or Markdown passed to `chunk_text`; HTML in a body is ingested as text, not rendered.

### D7. Change detection: a digest cursor

- `list_changes(cursor)` fetches and parses as above, then computes `cursor = "v1:" + sha256(canonical JSON of [(uri, content_hash, revision) for each listed record, in listing order])`.
- When `cursor` equals the saved one, it returns `ChangeSet(changed=[], cursor=cursor, complete=False)`: the framework ingests nothing and records the run as `unchanged`. Otherwise it returns every listed record with `complete=True`.
- This matches git's unchanged-`HEAD` short cut and satisfies the framework's contract check (a second listing with the returned cursor reports no changes). It saves the embedding and extraction calls of an unchanged poll; the HTTP request is still made each run.
- Per-record change detection (re-ingesting only records whose hash moved) would need per-record state the framework doesn't keep; any change re-ingests every record, and `insert_entity` upserts them idempotently.
- `discover()` returns the same refs; `fetch(ref)` returns the document built during listing. A run makes one HTTP request.

### D8. Deletions

The connector reports no deletions: a single listing can't say what disappeared without the previous list, which the framework doesn't store. A record removed from the API stays live. When `tombstone-deleted-git-files` merges, its sweep moves into `sync.run_source` and runs on complete listings (framework D13); a custom API listing is complete, so removed records will be swept then. Until then, `docs/OPERATIONS.md` says that removed records must be tombstoned from the admin UI. Recorded as an open question.

### D9. Auth and secrets

- The auth header's value is `prefix + secrets[auth.secret]`. A value containing CR or LF fails the run ("secret api_token contains a line break"), never naming the value.
- It is sent only to the configured URL's origin: `safe_get` drops it on a cross-origin redirect (D3).
- The framework already redacts the secret value from every error; the prefixed header value contains it, so it is redacted too.
- `sensitive_strings(source)` returns the framework's option values plus the URL's host (as `<options.url host>`) and every host in `allow_private_hosts` (as `<allowed host>`), so errors on `/connectors` don't reveal internal hostnames.

### D10. Registry and `/connectors`

`registry.CONNECTORS` gains `"custom-api": CustomApiConnector`; `DEFERRED` loses `custom-api`. `GET /connectors` then lists `custom-api` with `supported = true` and its sources. The two tests that assert the deferred set change with it.

The framework's `Ingestion HTTP surface` and `Connector and source status` requirements (ADDED or MODIFIED by `add-connector-framework`, not yet archived) name `custom-api` as deferred. This change MODIFIES them, starting from that change's text, so it must archive after it; the baseline `admin-ui` scenario that names `custom-api` as deferred changes too.

### D11. Metrics, tracing and token accounting

No new metric. Runs, documents, chunks, skips and retries are counted by the framework with `connector = "custom-api"`. The framework's `ingestion.run` span covers the run; the HTTP request adds an `ingestion.custom_api.fetch` span with `http.status_code`, `bytes` and `records` attributes, and never the URL or headers. No model call is added; embedding and extraction go through `ingest_documents`, which already accounts tokens.

### D12. Tests

All offline, never the internet:

- `safe_http`: the address table (each blocked category, private with and without the allow-list, the embedded-IPv4 forms), URL checks, mixed DNS answers, the pinned backend (a fake inner backend records the address it was asked to connect to, while the Host header and SNI keep the name), a real request to a pytest-local HTTP server through the pinned backend (the fake resolver maps a test hostname to a public address, and the inner backend dials the local server), redirects (re-checked, downgrade refused, auth header dropped across origins, limit), size caps (by `Content-Length` and while streaming), the deadline (an injected clock), content-type refusal and non-2xx statuses.
- The connector: `check_connector_contract` against an `httpx.MockTransport`; field mapping and every row of the D6 table; startup errors (bad JSONPath, credential-looking header, missing auth secret, bad URL); `max_records`; the digest cursor; full runs through `sync.run_source` with the framework's fakes (classification map, the auth header sent and its value redacted from a stored error, the URL redacted, text chunking for a `.py` title).

## Risks / Trade-offs

- **No pagination.** An endpoint that pages returns only its first page, which the connector treats as the whole source. Operators configure a page size large enough (`limit=1000` in the URL); `max_records` fails a run rather than truncating. Pagination styles (cursor, offset, `Link` header) are the first follow-up.
- **Every change re-ingests every record** (D7). Acceptable for the API sizes `max_records` allows; per-record state would be a framework change.
- **Removed records stay live** until the sweep merges (D8).
- **`_pool` is private to `httpx`** (D3). A test fails if an upgrade stops routing through the pinned backend; `httpx` is pinned `>=0.27` and locked at 0.28.1.
- **An operator-written regex filter can be slow** (D5).
- **The header heuristic can refuse a harmless header** such as `X-Request-Key-Format`. The operator renames or drops it; refusing is the safe error.
- **SSRF protection is in-process.** It covers what the connector sends, not other processes in the container. A network-level egress policy remains the stronger control; `docs/OPERATIONS.md` says so.

## Migration Plan

1. Merge after `add-connector-framework`. No schema change, no `db-apply`.
2. Rebuild the ingestion image (new dependency). Deployments without a `custom-api` source behave as before.
3. To add a source: put it in `opencg.yaml`, set its secret variable or file, rebuild and restart ingestion, and run `opencg-ingest source <name>` once to check it.

Rollback: the previous image. A configured `custom-api` source would then fail startup as an unknown connector, so remove it first. Ingested entities stay and remain retrievable.

## Open Questions

Decided by default; the owner may change them at review:

1. **No pagination** (Risks). The roadmap Scope and the framework contract don't require it; the first follow-up should add cursor, offset and `Link`-header styles.
2. **One request per run, no per-record detail calls.** An API whose list endpoint returns only IDs needs a follow-up.
3. **No reported deletions** until the generic sweep (D8).
4. **`https` only by default**, `http` per source with `allow_http: true`; never a downgrade on redirect.
5. **An allow-listed private host still can't be loopback, link-local or a metadata address** (D3).
6. **Header-based auth only**, from one secret. OAuth client-credentials flows and multiple auth headers are follow-ups.
7. **Invalid records (no usable ID) don't appear in the run's `skipped` total**, only in the counter and the log (D6), because the framework counts only refs.
8. **`GET` only, no request body, no conditional requests.**
