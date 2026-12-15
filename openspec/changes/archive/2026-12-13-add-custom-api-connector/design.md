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
        allow_http: false                            # true to allow plain http (never with auth)
        ca_file: null                                # PEM file of extra CAs, for a private CA
        timeout_seconds: 30                          # 1..120
        max_response_bytes: 10000000                 # 1024..50000000
        max_records: 5000                            # 1..50000
```

The model is a Pydantic `BaseModel` with `extra="forbid"`, checked by the framework at startup (`options.<field>` in the error):

- `url`: absolute, scheme `https` (or `http` with `allow_http: true`), a host, no user or password, no fragment. It is a field validator (with `allow_http` declared before it), so the framework's error names `options.url`, not `options`. The same check runs again per request (D3).
- `headers`: at most 20, names valid HTTP tokens, values printable ASCII with no control character. Refused, case-insensitively:
  - credential-looking names: `authorization`, `proxy-authorization`, `cookie`, or any name containing `token`, `key`, `secret`, `password`, `session` or `auth`, so a credential can't sit in `opencg.yaml` as a "header" (a heuristic on top of the framework's refusal of literal secrets; it errs on refusing);
  - names that change where or how the request goes: `host`, `content-length`, `transfer-encoding`, `connection`, `keep-alive`, `te`, `trailer`, `upgrade`, `expect`, `accept-encoding` and any `proxy-*`.
- `auth`: optional. `header` is a valid token name and may not match a `headers` name (case-insensitively); `secret` names an entry of the source's `secrets` (checked in `validate_source`, because the options model can't see `secrets`); `prefix` is printable ASCII (default empty). A source with `auth` must use `https`: `allow_http` with `auth` is refused, so a credential never crosses the network in clear.
- `allow_private_hosts`: bare hostnames (letters, digits, hyphens and dots; no scheme, port, path, wildcard or CIDR), lowercased; anything else fails startup naming `options.allow_private_hosts`.
- `ca_file`: optional absolute path to a PEM bundle added to the default CA set, for an internal API behind a private certificate authority. Read at the start of each run; an unreadable file fails the run.
- `records` and every `fields` expression: compiled with the JSONPath library at validation, so a syntax error stops startup naming `options.fields.body` (for example). `records` defaults to `$[*]` (a top-level array).
- `fields.metadata` keys match `^[a-z][a-z0-9_]{0,62}$` and must not be one of the keys the pipeline writes itself (`record_id`, `path`, `chunk_index`, `heading_path`, `symbol_id`), at most 20 of them.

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
    ca_file: str | None = None

def check_url(url, policy) -> httpx.URL                       # scheme, host, no credentials, IP literals
def check_address(ip, *, private_ok: bool) -> str | None      # None, or the blocked category
class PinnedBackend(httpcore.SyncBackend)                    # resolves, checks, connects to checked addresses
def safe_client(policy, *, resolver=socket.getaddrinfo, clock=time.monotonic) -> httpx.Client
def safe_get(client, url, policy, *, headers, sensitive_headers) -> SafeResponse
```

- **Address policy.** `check_address` first unwraps an IPv6 address that embeds an IPv4 one (IPv4-mapped `::ffff:0:0/96`, NAT64 `64:ff9b::/96`, 6to4 `2002::/16`, Teredo's client address) and checks both. Always blocked: loopback, link-local (which covers `169.254.169.254` and `fe80::/10`), `0.0.0.0/8` ("this network", which Linux routes locally; Python's `is_unspecified` matches only `0.0.0.0`), the IPv6 unspecified address, multicast, reserved, and the named metadata addresses `169.254.169.254`, `169.254.170.2`, `fd00:ec2::254` and `100.100.100.200` (the last is in carrier-grade NAT space, so it needs its own entry). Blocked unless the host is in `allow_private_hosts`: every other address that is not `is_global` (RFC 1918, `100.64.0.0/10`, `fc00::/7`, benchmarking and documentation ranges). An allow-listed host still can't reach the always-blocked addresses: there is no reason for an API source to call the ingestion container itself or the cloud's instance metadata. Python's `is_global` alone misses multicast and NAT64 (`ipaddress.ip_address("64:ff9b::7f00:1").is_global` is `True`), hence the explicit checks.
- **One resolution per connection, in one place.** `PinnedBackend.connect_tcp(host, port, ...)` is the only code that resolves a hostname. It resolves once, refuses the connection if any returned address is blocked (so a mixed public/private answer can't win a race), then tries each checked address in the order returned until one connects, within the remaining deadline (so an IPv6 answer first in an IPv4-only container falls through to the IPv4 one). Because the check and the connection use the same answer, a second DNS answer can't redirect the connection (DNS rebinding). `httpcore` then starts TLS with `server_hostname` = the URL's host, so certificate checks are unchanged.
- **`check_url`** runs in `safe_get` on the first URL and on every redirect target: scheme in `policy.schemes`, a host, no user or password, and, when the host is an IP literal, `check_address` at once. It does no DNS, so connector tests on `httpx.MockTransport` never touch the network.
- **The client.** `safe_client` builds an `httpx.Client(trust_env=False, follow_redirects=False)` with cookies disabled (a cookie jar whose policy accepts none, so a `Set-Cookie` on a redirect can't be replayed), `Accept-Encoding: identity`, and a transport whose connection pool uses `PinnedBackend`. TLS uses the `certifi` bundle that `httpx` uses today plus `policy.ca_file` when set. `trust_env=False` ignores `HTTP(S)_PROXY`, `NO_PROXY` and `.netrc`, so neither a proxy nor a stored password changes where a request goes or what it carries.
- **Private `httpx` attribute.** Setting the pool means assigning `HTTPTransport._pool`. `httpcore` becomes a declared dependency (`httpcore>=1.0,<2`) and `httpx` is bounded `>=0.28,<0.29`; a test asserts that a real request goes through `PinnedBackend` and that TLS is started with the hostname, so an upgrade that breaks this fails the suite instead of silently unpinning.
- **Redirects** are followed by `safe_get` itself, at most `max_redirects` (3) times, for 301, 302, 303, 307 and 308. Each `Location` is resolved against the current URL and goes through `check_url`, then `PinnedBackend` at connect. An `https` to `http` redirect is refused even when `http` is allowed. When the origin (scheme, host, port) changes, every header in `sensitive_headers` (the auth header) is dropped. Only `GET` is ever sent.
- **One deadline for the whole call.** `safe_client` gets a deadline of `timeout_seconds` from the start of `safe_get`, redirects included. `PinnedBackend` runs the resolver in a worker thread and stops waiting for it at the deadline; it clamps the connect timeout, and wraps every stream it returns so that each `read`, `write` and `start_tls` gets at most the remaining time. So a stalled resolver, a slow TLS handshake, headers trickled a byte at a time or a body that never ends all fail at the deadline, and the one-at-a-time scheduler is never held longer than `timeout_seconds`.
- **Size.** `Content-Length` above `max_bytes` fails before reading; the body is streamed raw and fails as soon as it passes `max_bytes`. A response with a `Content-Encoding` other than `identity` is refused, so a small compressed payload can't inflate past the cap.
- **Content type.** When `accept_content_types` is set, a response whose media type isn't in it fails before the body is read. The custom API connector accepts `application/json` and any `application/*+json`. This is how binaries are skipped: a PDF or image URL fails the run with "not JSON" instead of being parsed.
- **Errors are ours, not the server's.** A final status outside 2xx fails with the numeric status only (no reason phrase, no body, either of which a server controls and could echo credentials into). Transport errors are re-raised as `FetchError` with a fixed message per kind (`timed out`, `connection failed`, `TLS verification failed`, `too large`), never the underlying exception text. Errors name the host, never a resolved address: `UnsafeUrlError("host policies.example.com resolves to a private address; add it to allow_private_hosts if intended")`. The framework redacts the URL and `CustomApiConnector.sensitive_strings` adds the host (as git does), so `/connectors` shows `<options.url host>`. The address is left out because it describes internal network layout to anyone with `ingestion.read`.

*Alternatives:* reuse `repo_url.validate_repo_url`, rejected because it allows git schemes only and checks before git resolves again; a library such as `advocate` or `ssrf-filter`, rejected because the maintained options wrap `requests`, not `httpx`, and the check is a few hundred lines we can test fully; an egress proxy, the stronger control, recommended in `docs/OPERATIONS.md` for production but not something compose can impose on every deployment.

### D4. Reading the response

- `safe_get` returns the bytes. The connector parses them with `json.loads` (the standard library: no object hooks, no `eval`), with `parse_constant` refusing `NaN`, `Infinity` and `-Infinity`, which Postgres JSONB can't store. A parse error, one of those constants, a `RecursionError` from deep nesting, or Python's integer-digit limit fails the run with "response is not valid JSON".
- `records` selects the records with the library's lazy `finditer`, stopping at `max_records + 1` matches: more than `max_records` fails the run before any record is mapped. Silently ingesting the first N would leave the rest out while the change set claims to be complete, and would save a cursor over a partial listing.
- Each match must be a JSON object; anything else is an invalid record (D6).

### D5. JSONPath: `python-jsonpath`

`python-jsonpath` (`jsonpath` import, by James Prior; MIT) pinned `>=2.3,<2.4` (2.3.0, released 2026-11-22).

- Pure Python, with no required runtime dependency (`regex` is an optional extra we don't install). Its source has no `eval`, `exec` or dynamic import.
- Implements RFC 9535, the JSONPath standard, so expressions behave the same as in other RFC 9535 tools; filter expressions (`?@.status == 'published'`) are parsed by its own lexer and parser.
- Actively maintained (releases in October, November and December 2026).
- Expressions come only from `opencg.yaml` (operator-written); the data they walk is untrusted. The connector compiles them in its own `JSONPathEnvironment` with the `match` and `search` function extensions removed, so no regular expression runs over untrusted data and a catastrophic pattern can't stall a run. An expression using them fails startup.

*Alternatives:* `jsonpath-ng` (Apache-2.0, depends on `ply`, a pre-RFC dialect with arithmetic extensions); `jsonpath-rfc9535` (same author, requires the `regex` C extension); JMESPath (`jmespath`, a different language, while the Scope says JSONPath).

### D6. Records to documents

For each selected record, each field expression is evaluated against the record with `finditer`, stopping at the cap given below:

| Field | Rule | When it doesn't hold |
|---|---|---|
| `id` | exactly one match (evaluation stops at two), a string or an integer (not a boolean or a float), 1 to 512 characters as text, not blank, no control character | invalid record: not listed, logged with its index |
| duplicate `id` | the first record with an ID wins | later ones are invalid records, as above |
| `body` | a string, or a list of at most 10,000 strings joined with blank lines; not blank; at most 1,000,000 UTF-8 bytes (git's `MAX_FILE_BYTES`) | listed, but `fetch` returns `None`: the framework counts it as `skipped{unsupported}` |
| `title` | first match that is a non-blank string, trimmed to 500 characters | the ID |
| `revision` | first match that is a string or a finite number, as text, at most 200 characters | the content hash |
| `classification_key` | first match that is a string or a finite number, as text, at most 200 characters | `None` (with a `classification_map`, the framework skips it as unmapped) |
| `metadata.<key>` | one match: the value; several: the list, at most 100 matches; none: the key is left out | more than 100 matches: `fetch` returns `None` |

- **Values Postgres can store.** Every string a listed record maps to (title, body, revision, classification key, and every string inside metadata, keys included) must have no NUL character and must encode as UTF-8 (JSON can carry lone surrogates such as `"\ud800"`, which Postgres rejects). A record that breaks this is listed but `fetch` returns `None`, so one bad record is skipped instead of failing the insert halfway through a run. The mapped metadata must also serialise to at most 64 KB.
- **A credential echoed back is never ingested.** If any mapped string contains a resolved secret value (four or more characters, as the framework's redaction), `fetch` returns `None` and the log names only the record's index. An API that echoes the request's token in its records must not put that token in the catalogue or in front of the extraction model.
- **Invalid records** have no stable identity, so they can't be refs. The connector counts them through the framework's `record_ingestion_skip` (same counter, reason `unsupported`), but only when `list_changes` returns a changed listing, so an unchanged poll or `discover()` doesn't count the same record again. They are not in the run summary's `skipped` count; the log line and counter are where they show.
- `content_hash` is the SHA-256 of the canonical JSON of `{title, body, metadata, classification_key}` as selected (the raw `body` value when it is not valid text). It is computed for every listed record, including those `fetch` will skip, so it is stable across fetches and a body that becomes valid changes the cursor (D7).
- `Document.metadata` is `{"record_id": <id>, **metadata}`. The URL is not stored on entities: it can name an internal host, and entities are readable by anyone entitled to their classification.
- **Chunking.** `chunk()` always returns `ChunkPlan("text", headings=body_format == "markdown")`. A record titled `setup.py` must not be sent to graphifyy: API content is not source code, and the code path runs a parser on it (the `upgrade-graphifyy` lesson: no external parsers or preprocessors on untrusted content beyond what the text path already does). `force_text` is irrelevant and ignored.
- **The body is never interpreted.** It is plain text or Markdown passed to `chunk_text`; HTML in a body is ingested as text, not rendered.

### D7. Change detection: a digest cursor

- `list_changes(cursor)` fetches and parses as above, then computes `cursor = "v1:" + sha256(canonical JSON of [(uri, content_hash, revision) for each listed record, in listing order])`. Records whose body `fetch` will skip are in it too, with their `content_hash` from D6.
- When `cursor` equals the saved one, it returns `ChangeSet(changed=[], cursor=cursor, complete=False)`: the framework ingests nothing, makes no embedding or extraction call, and the CLI prints `unchanged`. Otherwise it returns every listed record with `complete=True`.
- This matches git's unchanged-`HEAD` short cut and satisfies the framework's contract check (a second listing with the returned cursor reports no changes). The HTTP request is still made each run.
- Per-record change detection (re-ingesting only records whose hash moved) would need per-record state the framework doesn't keep; any change re-ingests every record, and `insert_entity` upserts them idempotently.
- `discover()` returns the same refs; `fetch(ref)` returns the document built during listing. A run makes one HTTP request.

### D8. Deletions

The connector reports no deletions: a single listing can't say what disappeared without the previous list, which the framework doesn't store. A record removed from the API stays live and retrievable.

`complete = True` does not make this listing an authoritative inventory: the framework says it never means "the rest is gone", and without pagination one response may be only the first page. So when `tombstone-deleted-git-files` merges and its sweep moves into `sync.run_source` (framework D13), it must not apply to `custom-api` until a follow-up gives this connector an authoritative inventory (pagination, and a declared opt-in). Until then, withdrawing a removed record means tombstoning its parent entity and every one of its chunks (the admin tombstone acts on one entity at a time), or removing the source and re-creating it under a new name; `docs/OPERATIONS.md` says so. Recorded as an open question.

### D9. Auth and secrets

- The auth header's value is `prefix + secrets[auth.secret]`. A value containing any ASCII control character fails the run ("secret api_token contains a control character"), never naming the value, before `httpx` sees it.
- It is sent only over `https` (D2) and only to the configured URL's origin: `safe_get` drops it on a cross-origin redirect, and cookies are never stored (D3).
- The framework already redacts the secret value from every error; the prefixed header value contains it, so it is redacted too. Errors from `safe_http` never carry server text (D3), so a server can't echo the header back into a stored error.
- `sensitive_strings(source)` returns the framework's option values plus the URL's host (as `<options.url host>`) and every host in `allow_private_hosts` (as `<allowed host>`), so errors on `/connectors` don't reveal internal hostnames.

### D10. Registry and `/connectors`

`registry.CONNECTORS` gains `"custom-api": CustomApiConnector`; `DEFERRED` loses `custom-api`. `GET /connectors` then lists `custom-api` with `supported = true` and its sources. The two tests that assert the deferred set change with it.

The framework's `Ingestion HTTP surface` and `Connector and source status` requirements (ADDED or MODIFIED by `add-connector-framework`, not yet archived) name `custom-api` as deferred. This change MODIFIES them, starting from that change's text, so it must archive after it; the baseline `admin-ui` scenario that names `custom-api` as deferred changes too.

### D11. Metrics, tracing and token accounting

No new metric. Runs, documents, chunks, skips and retries are counted by the framework with `connector = "custom-api"`. The framework's `ingestion.run` span covers the run; the HTTP request adds an `ingestion.custom_api.fetch` span, opened with `record_exception=False` and `set_status_on_exception=False` like the run span, with `http.status_code`, `bytes` and `records` attributes and never the URL, headers or exception text. No model call is added; embedding and extraction go through `ingest_documents`, which already accounts tokens.

### D12. Tests

All offline, never the internet:

- `safe_http`: the address table (each always-blocked category including `0.0.0.1`, private with and without the allow-list, the embedded-IPv4 forms with and without the allow-list), URL checks, mixed DNS answers, the pinned backend (a fake inner backend records the addresses it was asked to connect to, falls through a failing first address, and records the hostname `start_tls` was given), DNS rebinding (a resolver whose second answer is loopback), a real request to a pytest-local HTTP server through the real `httpx` transport and the pinned backend (the fake resolver maps a test hostname to a public address, and the inner backend dials the local server), redirects (re-checked, downgrade refused, auth header dropped across origins, cookies not replayed, limit), size caps (by `Content-Length`, while streaming, and a compressed response refused), the deadline (a stalled resolver, and a local server that trickles headers), content-type refusal, non-2xx statuses without reason phrase or body, and fixed transport error messages.
- The connector: `check_connector_contract` against an `httpx.MockTransport`; field mapping and every row of the D6 table, including NUL, lone surrogates, `NaN` and an echoed secret; startup errors (bad JSONPath, `match()` in a filter, credential-looking and framing headers, auth header collision, auth over `http`, missing auth secret, bad URL naming `options.url`, bad `allow_private_hosts`); `max_records`; the digest cursor, including a body that becomes valid; skip counting only on changed listings; full runs through `sync.run_source` with the framework's fakes (classification map, the auth header sent and its value redacted from a stored error, the URL redacted, text chunking for a `.py` title, an unchanged second run with no embedding call).

## Risks / Trade-offs

- **No pagination.** An endpoint that pages returns only its first page, which the connector treats as the whole source. Operators configure a page size large enough (`limit=1000` in the URL); `max_records` fails a run rather than truncating. Pagination styles (cursor, offset, `Link` header) are the first follow-up.
- **Every change re-ingests every record** (D7). Acceptable for the API sizes `max_records` allows; per-record state would be a framework change.
- **Removed records stay live** until a follow-up gives this connector an authoritative inventory (D8).
- **`_pool` is private to `httpx`** (D3). A test fails if an upgrade stops routing through the pinned backend; `httpx` is bounded `>=0.28,<0.29` and `httpcore` `>=1.0,<2`.
- **API content reaches the extraction model and the graph, as git content does.** `ingest_documents` sends every text chunk to the configured chat provider for graph extraction when `providers.extraction.enabled` (by default Ollama Cloud), and today's `/graph` reads don't filter by the classification of the chunk a concept came from. This is the same for every connector, git included; `add-graph-entitlement` (Now) closes the graph read side. An operator ingesting confidential API records before then should disable extraction or use a local chat model; `docs/OPERATIONS.md` says so.
- **Re-ingesting under a stricter classification can leave older chunks live**, as for git: when a record's body shrinks, chunks past the new count keep their old row and Qdrant payload; when a body becomes invalid, its earlier copy stays; when an embedding fails, the old point keeps its old payload. This is how `ingest_documents` treats every connector today, not something this connector adds; withdrawing superseded chunks belongs to the ingest pipeline (the sweep work in `tombstone-deleted-git-files` and a follow-up), not to one connector. `docs/OPERATIONS.md` tells operators to tombstone a source's documents before tightening its classification.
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
3. **No reported deletions and no sweep** for this connector until it has an authoritative inventory (D8).
4. **`https` only by default**, `http` per source with `allow_http: true` and never with `auth`; never a downgrade on redirect.
5. **An allow-listed private host still can't be an always-blocked address** (loopback, link-local, `0.0.0.0/8`, metadata; D3).
6. **Header-based auth only**, from one secret. OAuth client-credentials flows and multiple auth headers are follow-ups.
7. **Invalid records (no usable ID) don't appear in the run's `skipped` total**, only in the counter and the log (D6), because the framework counts only refs.
8. **`GET` only, no request body, no conditional requests.**
9. **No regex in JSONPath filters** (`match` and `search` removed, D5).
10. **Cross-origin redirects are followed** (without the auth header and cookies), because the module is shared with the web indexer, which needs them. A same-origin-only rule for this connector would be simpler and stricter; the owner may prefer it.
11. **Graph extraction is not switched off for this connector** (Risks); it follows `providers.extraction.enabled` like git.
