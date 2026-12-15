# Add a custom API connector

Status: approved for implementation under the owner's instruction (2026-12-08) to execute the whole roadmap; the owner's final approval is the merge of this PR.

## Why

Roadmap item `add-custom-api-connector` (Next band; from `add-foundation` task 10.4; depends on `add-connector-framework`). Its Problem: internal systems that expose JSON APIs can't be ingested. Its Scope: a YAML-configured HTTP connector with JSONPath extraction and field mapping, built on the connector framework.

Many of the systems a bank wants in its catalogue (policy registers, product catalogues, HR knowledge bases, ticketing exports) have no git repository, but do have an HTTP endpoint that returns JSON. Today the only way in is to export them into a repository by hand. The connector framework (`add-connector-framework`, PR #46) gives every connector configured sources, secrets, classification, a saved cursor, scheduling and status; this change adds the second connector on it.

Fetching a URL from configuration on a timer, with nobody watching, is a server-side request forgery (SSRF) surface: a source URL, a redirect or a DNS answer can point the ingestion container at Postgres, the OPA sidecar or a cloud metadata service. So the change also adds a small, reusable safe-HTTP module that pins every connection to a checked address and caps size and time. `add-web-indexer` will reuse it.

The item is in Next, not Now, and is not a benchmark row: it adds a way to get content in and changes nothing about retrieval. It is worked on now under the owner's instruction to execute the whole roadmap.

## What Changes

- **A `custom-api` connector.** Registered in the connector registry under the name the `/connectors` list has always reserved for it, so `GET /connectors` reports `custom-api` as supported. A source reads one JSON response from one configured `https` URL with `GET`, selects its records with a JSONPath expression, and maps each record's fields to a document with JSONPath expressions: `id` (required), `body` (required), `title`, `revision`, `classification_key` and named `metadata` attributes. Each record becomes one document with the URI `custom-api://<source name>/<percent-encoded id>`.
- **Configured in `opencg.yaml`, checked at startup.** Options are a strict Pydantic model: the URL, static non-secret headers, an optional header-based auth entry, the JSONPath expressions, the body format (`text` or `markdown`), private hosts that may be reached, an optional private CA bundle, and caps on time, response size and record count. Every JSONPath expression is compiled when the ingestion service starts, so a typo stops startup naming the field. A static header whose name looks like a credential (`Authorization`, `Cookie`, anything with `auth`, `token`, `key`, `secret`, `password` or `session`) or that changes routing or framing (`Host`, `Content-Length`, `Transfer-Encoding` and the like) is refused: credentials go in secret references.
- **Auth from secret references only.** `auth: {header, secret, prefix}` sends `prefix + <secret value>` in one header, only over `https`. The secret is resolved by the framework from an environment variable or a file at the start of each run, redacted from every error, never sent to another origin after a redirect, and a record that echoes it back is not ingested.
- **A safe-HTTP module, `opencg_ingestion.safe_http`.** `safe_get(url, ...)`:
  - allows only the configured schemes (`https`, plus `http` when a source opts in) and refuses URLs with credentials;
  - resolves the host once per connection and refuses it if any address is loopback, link-local, in `0.0.0.0/8`, unspecified, multicast, reserved or a known cloud metadata address, or private (RFC 1918, carrier-grade NAT, unique-local IPv6 and other non-global ranges) unless the host is allow-listed, unwrapping IPv4-mapped, NAT64, 6to4 and Teredo IPv6 addresses first;
  - connects only to the addresses it checked (a pinned `httpcore` network backend, trying each in turn), so a DNS answer that changes between check and connect can't redirect it, while TLS still verifies the hostname;
  - follows at most 3 redirects itself, checking each new URL the same way, refusing an `https` to `http` downgrade, dropping credential headers when the origin changes, and never storing cookies;
  - ignores proxy and `.netrc` settings from the environment;
  - holds one deadline over name resolution, connection, TLS, headers and body, requests uncompressed responses and caps their size while streaming, and refuses a response whose `Content-Type` is not one the caller accepts (so binaries are never read into the pipeline);
  - reports failures in its own words (a status number, "timed out"), never with text the server sent.
- **Untrusted content stays data.** Response bodies are parsed with the standard `json` module and walked with a pure-Python JSONPath library; nothing is evaluated or executed, and no external tool or preprocessor touches the content. Every document goes to the paragraph chunker, never the code chunker, whatever its title. Records whose body is missing, not text or over the git connector's 1 MB cap, or whose mapped values Postgres can't store (a NUL character, a lone surrogate), are skipped and counted; `NaN` and `Infinity` fail the response. JSONPath filters can't use regular expressions.
- **A cheap unchanged poll.** The connector's cursor is a digest of the selected records. When a scheduled run sees the same records again it returns an empty change set, so nothing is re-embedded or re-extracted.
- **Dependencies:** a new one, `python-jsonpath` (MIT, pure Python, no required runtime dependencies, no `eval`), pinned to `>=2.3,<2.4` (design D5); `httpcore`, already installed with `httpx`, becomes a declared dependency (`>=1.0,<2`) and `httpx` is bounded `>=0.28,<0.29`, because the pinned backend uses them directly (design D3).
- **Docs:** `docs/OPERATIONS.md` (configuring a custom API source, auth, private hosts, limits, and that API text reaches the extraction model and the graph as git text does), `docs/API.md` (the connectors row), `docs/ARCHITECTURE.md` (the connector list), the commented example in `opencg.yaml`, and a CHANGELOG entry.

Out of scope (see design, Open questions): pagination, per-record detail requests, methods other than `GET`, request bodies, conditional requests (`ETag`), reporting deletions, OAuth token flows, an HTTP route or admin UI form to create or run a source, and rate limiting.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `ingestion`: new requirements for the custom API connector (configuration and startup checks, record extraction and field mapping, auth from secrets, the safe-HTTP rules, content limits, the unchanged-poll cursor). `Ingestion HTTP surface` and `Connector and source status` (as `add-connector-framework` leaves them) change to list `custom-api` as supported.
- `admin-ui`: the `Content ingestion control` scenario that names the deferred connectors drops `custom-api`. No admin UI code changes: the connector card already renders whatever `supported` says.

## Impact

- **Code:**
  - `services/ingestion/src/opencg_ingestion/safe_http.py` (new): address policy, URL check, pinned network backend, `safe_get`;
  - `services/ingestion/src/opencg_ingestion/connectors/custom_api.py` (new): options model, `CustomApiConnector`;
  - `services/ingestion/src/opencg_ingestion/connectors/registry.py`: register `custom-api`, remove it from `DEFERRED`;
  - tests: `test_safe_http.py`, `test_custom_api_connector.py`, and the two existing assertions that list `custom-api` as deferred (`test_connector_framework.py`, `test_server.py`);
  - `services/ingestion/pyproject.toml` and `uv.lock`: `python-jsonpath`, `httpcore`, the `httpx` bound.
- **Framework:** no change to `add-connector-framework`'s interface, runner, scheduler or tables.
- **Schema, API routes, OPA policy, metrics:** none. Skipped records count in the framework's `opencg_ingestion_skipped_total{connector="custom-api",reason="unsupported"}`. No model call is added, so token accounting is unchanged.
- **Behaviour:** none for a deployment without a `custom-api` source, except that `GET /connectors` reports `custom-api` as supported.
- **Merge order:** after `add-connector-framework` (#46). This change's `MODIFIED` blocks for `Ingestion HTTP surface` and `Connector and source status` are written against that change's text, so it must archive first.
- **Roadmap:** the item's Status becomes `proposed`, then `in-progress`; the archive pull request deletes it. Its Capabilities add `admin-ui`, because one admin UI scenario names `custom-api` as deferred and must change with it.
