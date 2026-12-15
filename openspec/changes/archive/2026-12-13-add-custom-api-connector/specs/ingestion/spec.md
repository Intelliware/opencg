## ADDED Requirements

### Requirement: Custom API connector

The ingestion service SHALL register a connector named `custom-api`. Per run it MUST read one JSON response with one `GET` to the configured URL, select records with the JSONPath expression `options.records` (default `$[*]`), and turn each record into one document with the URI `custom-api://<source name>/<id>`, the ID percent-encoded as one path segment. The source's URI prefix MUST be `custom-api://<source name>/`, and `fetch` MUST NOT make further requests.

#### Scenario: Records become documents

- **WHEN** a `custom-api` source named `policies` has `records: "$.items[*]"`, `fields: {id: "$.id", title: "$.title", body: "$.content"}` and the response is `{"items": [{"id": "P-1", "title": "Leave", "content": "Take it."}, {"id": "P-2", "title": "Travel", "content": "Book early."}]}`
- **THEN** the run ingests two documents with URIs `custom-api://policies/P-1` and `custom-api://policies/P-2`, titles `Leave` and `Travel`, and `source = "custom-api"`
- **AND** their chunks are upserted into the `<prefix>custom-api` Qdrant collection

#### Scenario: An ID with a slash stays one segment

- **WHEN** a record's ID is `hr/leave?v=2`
- **THEN** its URI is `custom-api://policies/hr%2Fleave%3Fv%3D2`

#### Scenario: The connector meets the framework contract

- **WHEN** `check_connector_contract` runs on a `custom-api` connector against a fixture response
- **THEN** the check passes

### Requirement: Custom API source options are checked at startup

A `custom-api` source's `options` MUST be validated when the ingestion service (or the CLI's `source` command) starts. Startup MUST fail, naming the source and the field, on an unknown option; a `url` that is not an absolute `https` URL with a host (`http` needs `allow_http: true`) or that has a user, password or fragment; a `records` or `fields` expression that is not valid JSONPath or that calls `match()` or `search()`; or a missing `fields.id` or `fields.body`.

#### Scenario: Invalid JSONPath stops startup

- **WHEN** a `custom-api` source has `fields.body: "$.content["`
- **THEN** startup fails, naming the source and `options.fields.body`

#### Scenario: Plain http needs an opt-in

- **WHEN** a `custom-api` source's `url` is `http://api.example.com/items` and `allow_http` is not set
- **THEN** startup fails, naming the source and `options.url`

### Requirement: Custom API network options are checked

Startup MUST fail, naming the source and the field, when an `allow_private_hosts` entry is not a bare hostname (no scheme, port, path, wildcard or CIDR), when `ca_file` is not an absolute path, or when a source sets both `auth` and `allow_http: true`, so a credential is only ever sent over `https`.

#### Scenario: Auth over plain http refused

- **WHEN** a `custom-api` source sets `auth` and `allow_http: true`
- **THEN** startup fails, naming the source and `options.auth`

#### Scenario: CIDR in the allow-list refused

- **WHEN** a `custom-api` source sets `allow_private_hosts: ["10.0.0.0/8"]`
- **THEN** startup fails, naming the source and `options.allow_private_hosts`

### Requirement: Custom API limits are bounded

Startup MUST fail, naming the source and the field, when `timeout_seconds` is outside `1..120`, `max_response_bytes` outside `1024..50000000`, or `max_records` outside `1..50000`.

#### Scenario: Limit out of range

- **WHEN** a `custom-api` source sets `timeout_seconds: 600`
- **THEN** startup fails, naming the source and `options.timeout_seconds`

### Requirement: Custom API headers can't hold credentials

Startup MUST fail, naming the source and the field, when a static `headers` name (case-insensitive) is `Authorization`, `Proxy-Authorization` or `Cookie`, contains `auth`, `token`, `key`, `secret`, `password` or `session`, is a routing or framing header (`Host`, `Content-Length`, `Transfer-Encoding`, `Connection`, `Accept-Encoding`, `proxy-*` and the like) or equals `auth.header`; when a header value has a control character; or when `auth.secret` names no entry of `secrets`.

#### Scenario: Credential header refused

- **WHEN** a `custom-api` source has `headers: {X-Api-Key: "<API_KEY>"}`
- **THEN** startup fails, naming the source and `options.headers`

#### Scenario: Routing header refused

- **WHEN** a `custom-api` source has `headers: {Host: internal.example}`
- **THEN** startup fails, naming the source and `options.headers`

#### Scenario: Auth secret must be referenced

- **WHEN** a `custom-api` source has `auth: {header: Authorization, secret: api_token}` and no `api_token` in `secrets`
- **THEN** startup fails, naming the source and `secrets.api_token`

### Requirement: Custom API metadata keys are checked

Startup MUST fail, naming the source and the field, when a `fields.metadata` key is not lowercase letters, digits and underscores starting with a letter, or is one of the keys the pipeline writes itself: `record_id`, `path`, `chunk_index`, `heading_path` or `symbol_id`.

#### Scenario: Reserved metadata key refused

- **WHEN** a `custom-api` source maps `metadata: {path: "$.path"}`
- **THEN** startup fails, naming the source and `options.fields.metadata`

### Requirement: Custom API record IDs

`fields.id` MUST yield exactly one string or integer of 1 to 512 characters, not blank and without control characters, for each record. A record without one, or whose ID repeats an earlier record's, MUST be left out of the listing and logged with its index. It MUST be counted in `opencg_ingestion_skipped_total{connector="custom-api",reason="unsupported"}` only when the listing is returned as changed, never on an unchanged poll.

#### Scenario: Missing ID is counted and left out

- **WHEN** the response holds three records and one has no `id`
- **THEN** two documents are ingested and `opencg_ingestion_skipped_total{connector="custom-api",reason="unsupported"}` increases by one
- **AND** a second, unchanged run doesn't increase it again

### Requirement: Custom API record bodies

`fields.body` MUST be a string, or a list of strings joined with blank lines. A record whose body is missing, blank, not text or over 1,000,000 UTF-8 bytes MUST be skipped by `fetch` returning `None`.

#### Scenario: Binary-looking body is skipped

- **WHEN** a record's body contains a NUL character
- **THEN** the record is not ingested and the run's `skipped` count includes it

### Requirement: Custom API values are storable and free of credentials

A listed record MUST be skipped by `fetch` returning `None` when any string it maps to (title, body, revision, classification key, or a metadata key or value) contains a NUL character or can't be encoded as UTF-8, when its mapped metadata serialises to more than 64 KB, or when any mapped string contains a resolved secret value of four or more characters. The log MUST name only the record's index.

#### Scenario: Echoed token not ingested

- **WHEN** a record's body contains the value of the source's `api_token` secret
- **THEN** the record is not ingested and the log line doesn't contain the value

#### Scenario: Lone surrogate in a title

- **WHEN** a record's title is the JSON string `"\ud800"`
- **THEN** that record is skipped and the other records are ingested

### Requirement: Custom API document fields

A document's `title` SHALL be the first non-blank string match of `fields.title`, trimmed to 500 characters, or else the ID. Its `revision` SHALL be the first string or finite number match of `fields.revision` (at most 200 characters), or else the content hash. Its classification key SHALL be the first string or finite number match of `fields.classification_key` (at most 200 characters), put through the source's `classification_map`.

#### Scenario: Classification from a record field

- **WHEN** a source has `fields.classification_key: "$.sensitivity"` and `classification_map: {restricted: "confidential:hr"}`, and a record has `sensitivity: "restricted"`
- **THEN** that record's document and chunks have `classification = "confidential:hr"`
- **AND** a record with `sensitivity: "unknown"` is skipped as `unmapped_classification`

### Requirement: Custom API document metadata

Each `fields.metadata.<key>` SHALL be stored as the single match, the list of matches when there are several (more than 100 skips the record), or left out when there is none. A document's metadata MUST be `record_id` plus the mapped keys and MUST NOT contain the source URL. Its `content_hash` MUST be the SHA-256 of the canonical JSON of its selected title, body, metadata and classification key, computed for every listed record.

#### Scenario: Metadata mapping

- **WHEN** a source maps `metadata: {owner: "$.owner.name", tags: "$.tags[*]"}` and a record has `owner: {name: "Ana"}` and `tags: ["a", "b"]`
- **THEN** the document's metadata is `{record_id, owner: "Ana", tags: ["a", "b"]}`

### Requirement: Custom API content is never executed

Every custom API document MUST be chunked by the paragraph chunker, with Markdown heading paths only when `body_format` is `markdown`, whatever its title or ID. The response MUST be parsed with a JSON parser and walked with a JSONPath library that evaluates no code, and the connector MUST NOT run any external program or preprocessor on it.

#### Scenario: A code-like title is still text

- **WHEN** a record's title is `setup.py` and its body is Python source
- **THEN** it is chunked by the paragraph chunker and no code graph is written

### Requirement: Custom API auth from secret references

A `custom-api` source MAY set `auth: {header, secret, prefix}`. The connector SHALL send the header `<header>: <prefix><value of the named secret>` with the listing request. The value MUST come only from the source's secret references. A value containing an ASCII control character MUST fail the run without naming the value. The header MUST NOT be sent after a redirect to another origin.

#### Scenario: Token sent from a secret

- **WHEN** a source has `auth: {header: Authorization, secret: api_token, prefix: "Bearer "}` and `secrets.api_token: {env: OPENCG_SOURCE_POLICY_TOKEN}`
- **THEN** the request carries `Authorization: Bearer <value of OPENCG_SOURCE_POLICY_TOKEN>`

#### Scenario: Secret redacted from a stored error

- **WHEN** that source's request fails with an error whose text contains the token
- **THEN** its `connector_state.last_error` shows `***` in place of the token

#### Scenario: Token not forwarded across origins

- **WHEN** the API redirects the request to another host
- **THEN** the redirected request carries no `Authorization` header

### Requirement: Safe HTTP address checks

Every custom API request SHALL go through `opencg_ingestion.safe_http`. It MUST allow only the configured schemes and refuse a URL with a user or password. It MUST refuse a request when any address the host resolves to is loopback, link-local, in `0.0.0.0/8`, unspecified, multicast, reserved or a cloud metadata address (`169.254.169.254`, `169.254.170.2`, `fd00:ec2::254`, `100.100.100.200`), even for an allow-listed host.

#### Scenario: Metadata address refused

- **WHEN** a source's host resolves to `169.254.169.254`, even if the host is in `allow_private_hosts`
- **THEN** the run fails before any connection is opened

#### Scenario: This-network address refused

- **WHEN** an allow-listed host resolves to `0.0.0.1` or `::ffff:0.0.0.1`
- **THEN** the request is refused

### Requirement: Safe HTTP private addresses

`safe_http` MUST refuse a request when any address the host resolves to is not global (RFC 1918, carrier-grade NAT, unique-local IPv6 and other special ranges) unless the host is in `allow_private_hosts`. It MUST apply these checks and the always-blocked ones to the IPv4 address embedded in an IPv4-mapped, NAT64, 6to4 or Teredo address too.

#### Scenario: Private address needs the allow-list

- **WHEN** a source's host resolves to `10.0.0.5`
- **THEN** the run fails unless the host is in the source's `allow_private_hosts`

#### Scenario: Embedded loopback refused

- **WHEN** a host resolves to `::ffff:127.0.0.1` or `64:ff9b::7f00:1`
- **THEN** the request is refused as loopback

### Requirement: Safe HTTP pinned connections

`safe_http` MUST resolve a host once per TCP connection, check every address in that answer, and connect only to those addresses, trying each in order until one connects. It MUST verify TLS against the URL's hostname, and MUST ignore proxy and credential settings from the environment.

#### Scenario: DNS rebinding can't redirect the connection

- **WHEN** a host resolves to a public address when checked and to `127.0.0.1` on a later lookup
- **THEN** the connection is opened to the checked public address, or refused, and never to `127.0.0.1`

#### Scenario: Falls through to a reachable address

- **WHEN** a host resolves to an IPv6 and an IPv4 public address and the IPv6 connection fails
- **THEN** the request is sent over the IPv4 address

### Requirement: Safe HTTP redirects

`safe_http` MUST follow at most 3 redirects, checking each target as for the first URL, MUST refuse an `https` to `http` redirect, MUST drop credential headers when the origin changes, and MUST NOT store or send cookies.

#### Scenario: Redirect to a private address refused

- **WHEN** the API answers with a redirect to `http://127.0.0.1:8100/connectors` or to a host resolving to a private address
- **THEN** the run fails and no request is sent to that address

### Requirement: Safe HTTP limits

`safe_http` MUST request `identity` encoding and fail when the response is compressed, when its `Content-Length` or streamed body exceeds the size cap, when the media type is not accepted, or when the final status is not 2xx. One deadline MUST bound the whole call: name resolution, connection, TLS, headers and body, redirects included.

#### Scenario: Oversize response refused

- **WHEN** the response is larger than `max_response_bytes`, with or without a `Content-Length`
- **THEN** the run fails without reading more than the cap plus one chunk

#### Scenario: Slow response cut off

- **WHEN** the server keeps sending bytes past `timeout_seconds`, or sends its headers one byte at a time, or the resolver stalls
- **THEN** the run fails with a timeout no later than shortly after `timeout_seconds`

#### Scenario: Compressed response refused

- **WHEN** the server answers with `Content-Encoding: gzip`
- **THEN** the run fails and the body is not decompressed

#### Scenario: Non-JSON response refused

- **WHEN** the response's `Content-Type` is `application/pdf` or `text/html`
- **THEN** the run fails as "not JSON" and the body is not parsed

### Requirement: Safe HTTP errors carry no server text

`safe_http` errors MUST name the host but never a resolved address, MUST report a non-2xx status by its number only (no reason phrase, no body), and MUST replace transport exceptions with a fixed message per kind (timed out, connection failed, TLS verification failed, too large).

#### Scenario: Reason phrase not stored

- **WHEN** the API answers `401` with a reason phrase and body that contain the request's token
- **THEN** the stored error says the request failed with status 401 and contains neither

### Requirement: Custom API response limits

A custom API run MUST fail, saving no cursor, when the response is not valid JSON, contains `NaN`, `Infinity` or `-Infinity`, or nests too deeply to parse, or when `records` selects more than `max_records` records. It MUST NOT ingest a truncated listing.

#### Scenario: Too many records

- **WHEN** `max_records` is 2 and the response holds three records
- **THEN** the run fails, nothing is ingested and the cursor is unchanged

### Requirement: Unchanged custom API responses are not re-ingested

The connector's cursor SHALL be a digest of every listed record's URI, content hash and revision. When `list_changes` is given a cursor equal to the current digest, it MUST return no changed items, so the run ingests nothing.

#### Scenario: Unchanged poll

- **WHEN** a scheduled `custom-api` source runs twice against the same response
- **THEN** the second run writes no entity, makes no embedding call and saves the same cursor

#### Scenario: CLI reports an unchanged source

- **WHEN** the operator runs `opencg-ingest source <name>` twice against the same response
- **THEN** the second summary line says `unchanged`

#### Scenario: A changed record re-ingests

- **WHEN** one record's body changes between two runs
- **THEN** the second run ingests the listing again and saves a new cursor

## MODIFIED Requirements

### Requirement: Ingestion HTTP surface

The ingestion service SHALL expose the following HTTP endpoints on port `8100`:

- `GET /healthz` - liveness, returns `{"status":"ok"}`.
- `GET /readyz` - readiness; returns `200` once the underlying storage (Postgres + Qdrant + Ollama embeddings) is reachable.
- `GET /connectors` - returns a JSON array of `{name, supported, reason?, sources}` entries, built from the connector registry. `git` and `custom-api` MUST have `supported = true`. `confluence` and `web` MUST have `supported = false` with a `reason` naming the change that will implement them, and `sources = []`. `sources` lists the connector's configured sources with their status (see `Connector and source status`).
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
- **THEN** the response contains `git` and `custom-api` with `supported = true` and a `sources` list
- **AND** the response contains `confluence` and `web` with `supported = false`, a `reason` field and `sources = []`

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
- **THEN** `confluence` and `web` have `supported = false`, a `reason` and `sources = []`
- **AND** `custom-api` has `supported = true`
