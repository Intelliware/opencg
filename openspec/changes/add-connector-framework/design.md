# Design: connector framework

## Context

How ingestion works today (verified against the code at this change's base, `roadmap-next-band` at `5467333`):

- **One hard-wired source.** `pipeline_runner.run(repo_url, cfg, ...)` calls `connectors.git.ingest_repo`, which clones the repository (`git clone --depth 1`) into a temporary directory and walks it with `walk_repo`, yielding `GitDocument`s. `run` materialises the whole list (`list(ingest_repo(...))`) on the event loop, then calls `ingest_documents`. Both the CLI (`opencg-ingest git <url>`, through `run_sync`) and `POST /run/git` (a FastAPI background task) use `run`.
- **The ingest loop is git-specific in a few places.** `ingest_documents` ensures and upserts into the `git` Qdrant collection, writes `"source": "git"` into every payload, tags its span `connector = git`, and gives every entity the one `classification` argument. Which chunker a file gets is decided inline: `is_code_path(path)` sends it to `_extract_code` (graphifyy symbols plus the code graph), anything else to `chunk_text` (with headings for Markdown).
- **Identity.** `walk_repo` gives each file `source_uri = git://<repo-name>/<path>`, where `<repo-name>` is the URL's last segment, and `entity_id = uuid5(tenant:source_uri)` (`_stable_id`). Chunk IDs derive from the parent ID. Vector search needs no change for a new connector's collection: `VectorIndex.search` with `sources=None` queries every Qdrant collection, and `search_all` (used by `/search/vector`) every collection under the configured prefix.
- **No configured sources, schedule, retry or saved position.** `ingestion.git.repos` exists in `IngestionGitCfg` and `opencg.yaml` but nothing reads it. Run history is an in-memory `RunStore` (100 entries). `GET /connectors` returns a fixed list: `git` supported, `confluence`, `custom-api` and `web` deferred with a reason.
- **Tombstones.** `CatalogStore.tombstone(tenant, entity_id, on_conn)` soft-deletes one row and runs `on_conn(conn)` in the same transaction; the pipeline's `DELETE /entities/{id}` writes its `access_audit_log` row there. It does not cascade to chunks or touch Qdrant; every vector hit passes through `live_entity_ids`.
- **Schema readiness.** `infra/postgres/init/*` runs only on a new volume. `storage/schema.py` `REQUIRED` lists later objects, and both services' `/readyz` name the script to apply (`make db-apply SQL=<file>`). `100_` is not in this tree, but `add-domain-ontology` (PR #27, open) adds `100_ontology.sql`, so this change takes `110_`.
- **The ingestion container** runs one uvicorn worker. CLI runs (`docker compose exec`) are separate processes that share Prometheus multiprocess files, so metrics there are counters and histograms only.

The later connectors this framework must serve, from `ROADMAP.md`: SharePoint (Graph delta query, app-only auth, Office and PDF text, classification per site or library or from sensitivity labels), Confluence (incremental sync, storage format kept in metadata, classification per space), a custom HTTP API connector (YAML-configured, JSONPath extraction, field mapping) and a web indexer (allow-listed, robots.txt, canonical URLs, binaries skipped).

## Goals / Non-Goals

**Goals:**

- One interface, with the Scope's five methods, that each of the four later connectors can implement without touching the ingest loop, the scheduler or the status surface.
- Configured sources with their own classification, schedule, retry settings and secret references, checked at startup.
- An incremental cursor that survives restarts, and never skips a change.
- Deletions a source reports are tombstoned through the audited path.
- Scheduled runs with retry and backoff, and a status per source on `GET /connectors` and in the admin UI.
- Git on the framework with identical output: same source URIs, entity IDs, chunks, vectors and CLI summary.
- A contract test every connector's tests call.

**Non-goals:** any new connector; rate limiting; durable run history (`add-durable-ingestion-runs`); an HTTP route to run a configured source; the git removal sweep (`tombstone-deleted-git-files`); `docs/CONNECTORS.md` (`add-contributor-guides`); multi-replica scheduling; changing how retrieval or entitlement work.

## Decisions

### D1. The interface: a per-run object with five methods

```python
@dataclass(frozen=True)
class ItemRef:
    uri: str                         # the item's source_uri; stable across runs
    revision: str | None = None
    hint: Mapping[str, Any] = field(default_factory=dict)  # connector-private (a path, an API id)

@dataclass(frozen=True)
class ChangeSet:
    changed: list[ItemRef]           # items to (re)ingest
    deleted: list[str] = field(default_factory=list)       # source URIs removed since the cursor
    cursor: str | None = None        # saved after a run that finishes every item
    complete: bool = False           # `changed` lists every live item

@dataclass(frozen=True)
class ChunkPlan:
    kind: Literal["code", "text"]
    headings: bool = False           # Markdown heading paths (text only)

@dataclass(frozen=True)
class DocumentMetadata:
    attributes: dict[str, Any]       # stored on the parent and every chunk
    classification_key: str | None = None

class Connector(ABC):
    name: ClassVar[str]                          # "git"; also the Qdrant collection
    options_model: ClassVar[type[BaseModel]]     # the source's `options`
    secret_names: ClassVar[frozenset[str]] = frozenset()

    def __init__(self, source: Source, *, cfg: openCGConfig, secrets: Secrets) -> None: ...
    def __enter__(self) -> Self: ...
    def __exit__(self, *exc) -> None: self.close()
    def close(self) -> None: ...                 # temp dirs, HTTP sessions

    @classmethod
    @abstractmethod
    def uri_prefix_for(cls, source: Source) -> str: ...   # from settings alone, no I/O
    @property
    def uri_prefix(self) -> str: return self.uri_prefix_for(self.source)

    @abstractmethod
    def discover(self) -> Iterable[ItemRef]: ...
    def list_changes(self, cursor: str | None) -> ChangeSet:
        return ChangeSet(changed=list(self.discover()), complete=True)
    @abstractmethod
    def fetch(self, ref: ItemRef) -> Document | None: ...
    def chunk(self, document: Document) -> ChunkPlan: ...      # default: D8
    def metadata(self, document: Document) -> DocumentMetadata:
        return DocumentMetadata(attributes=dict(document.metadata))
```

- **A connector is constructed per run** with its source, the loaded configuration (read-only; the tenant is `cfg.tenant`, and git reads `retrieval.basics.document_profile` from it to keep today's content titles) and the resolved secrets, and used as a context manager, so a run's clone directory or HTTP session lives exactly as long as the run.
- **The prefix is `<connector name>://<at least one character other than `/`>...`, ending in `/`,** so two connectors can never share a URI (entity IDs don't include the connector name) and `custom://app/` can never match `custom://app-secret/x`. It is computed from the source's settings alone, so startup can compare every source's prefix without network calls (D2). The framework refuses to run a connector whose prefix breaks this, and the contract check (D14) fails on it.
- **The methods are synchronous.** The framework calls them in a worker thread (`asyncio.to_thread`, D7), so a slow clone or API page never blocks the ingestion service's event loop. Every later connector's client (subprocess git, `httpx` sync, a crawler) fits a synchronous call; a connector that wants concurrency can use it inside one call.
- **`list_changes` defaults to a complete listing**, so a connector without an incremental API needs only `discover` and `fetch`. `complete = True` says the connector enumerated the whole source. It does not say every item it saw is in `changed`: a connector leaves out items it deliberately can't ingest (git drops oversize, non-UTF-8 and unreadable files in its walk). So a removal sweep (D13) can only run under its own rules about such items, never as "tombstone whatever isn't in `changed`".
- **`fetch` returning `None`** skips an item deliberately (a binary, an unsupported type); raising is a failure (D7).
- **`Document`** is today's `GitDocument` fields plus `classification: str | None`, set by the framework (D5). `GitDocument` stays as an alias so existing imports and the parallel tombstone branch keep working. `stable_entity_id(tenant, source_uri)` moves to `base.py`; `git._stable_id` stays as a name for it.

*Alternatives:* an `async` interface, rejected because no planned connector needs it and the thread hop gives the event loop the same protection; a stream of events (`add-foundation`'s `IngestEvent`), rejected as more machinery than five methods for the same information; per-source objects that live across runs, rejected because nothing needs to survive between runs except the cursor, which is in Postgres (D4).

### D2. Configured sources

`ingestion.sources` in `opencg.yaml` (YAML only; the `OPENCG__` env overrides don't express lists of objects):

```yaml
ingestion:
  scheduler:
    enabled: true
  sources:
    - name: handbook                # unique; lowercase letters, digits, hyphens
      connector: git
      classification: internal      # default `internal`
      force_text: false             # send every file to the paragraph chunker
      schedule: {every_minutes: 60} # omit for a manual-only source (CLI, D12)
      retry: {max_attempts: 3, initial_backoff_seconds: 60, max_backoff_seconds: 3600}
      secrets: {}                   # name -> {env: VAR} | {file: /path}, D3
      options:
        repo_url: https://github.com/<org>/<repo>
```

- **Two-stage checks.** `opencg_shared.config` checks the generic fields: the name pattern, unique names, classification and every map value through `is_valid_classification`, `every_minutes >= 5`, the retry bounds (`1 <= max_attempts <= 10`, `1 <= initial_backoff_seconds`, `initial_backoff_seconds <= max_backoff_seconds <= 86400`), and the secret reference shape. `options` stays a dict there, because the shared package can't import ingestion's connectors. The ingestion service at startup, and the CLI's `source` command before it runs, resolve every source against the registry: an unknown connector, `options` that fail the connector's `options_model`, or a required secret missing from `secrets` stops them with the source name and the field. The CLI's `git` command doesn't resolve sources, so a one-off run works whatever `ingestion.sources` holds, as today.
- **Git options:** `repo_url`, required. A URL with a password (`https://user:<token>@host/...`) is rejected at startup: credentials go in secrets. Because the scheduler clones on a timer with nobody watching, every run of a configured git source first passes `repo_url` through the HTTP route's `validate_repo_url` (scheme, public address unless the host is in `ingestion.git.allowed_hosts`, local paths only under `ingestion.git.local_roots`), and a rejected URL fails the run. It runs per run, not at startup, because it resolves DNS. One-off CLI runs keep skipping it, as today.
- **Prefixes are checked at startup.** Each source's `uri_prefix_for` must have the D1 form (`<name>://`, a non-`/` character, ending in `/`), so `repo_url: https://example.com/.git` (prefix `git:///`) fails startup rather than every run.
- **No two sources may share URIs.** Startup rejects any two sources whose `uri_prefix_for` values are equal or one starts with the other, naming both. For git that catches two URLs that end in the same repository name, which would share `git://<repo-name>/` URIs and overwrite each other. 
- **`ingestion.git.repos` is removed,** with its special case in `_apply_env_overrides`. Nothing read it; `sources` replaces it. Pydantic ignores the key if an old `opencg.yaml` still has it.
- **`opencg.yaml` is baked into the ingestion image** (`services/ingestion/Dockerfile`) and compose doesn't mount it. Adding a source therefore means rebuilding the image, or mounting your own file and pointing `OPENCG_CONFIG` at it; `docs/OPERATIONS.md` says so.
- **The fingerprint.** `settings_fingerprint` is a SHA-256 over the connector, options, classification, classification map, `force_text`, and the embedding settings that change what ingest writes (the embedding model, `embeddings.profile.name`, its `document_fingerprint` and `retrieval.basics.document_profile`). It never includes secrets, schedule or retry settings. D4 uses it. It doesn't cover chunker or extraction settings either (chunk sizes, the extraction model), because those live outside a source and would force every source to re-sync on any change; after changing them, run `opencg-ingest source <name> --full` for each source. `docs/OPERATIONS.md` says so.

*Alternatives:* sources in a Postgres table edited through an API, rejected because it needs a write route, a policy action and UI, and the Scope asks for none; cron expressions, rejected because they need a new dependency and every planned connector is fine with an interval.

### D3. Secrets: references only

```yaml
secrets:
  client_secret: {env: OPENCG_SOURCE_SHAREPOINT_SECRET}
  api_key: {file: /run/secrets/hr-api-key}
```

- A reference has exactly one of `env` or `file`; a plain string, or both keys, fails the config check, so a literal value can't sit in `opencg.yaml`.
- `Secrets` resolves the references at the start of each run (so a rotated file is picked up without a restart). A missing variable or unreadable file fails the run with an error naming the secret and the variable or path, never a value. A file's trailing newline is stripped.
- `Secrets.__repr__` and `__str__` show only the names. Values are never written to `connector_state`, run records, logs, metrics or spans, and never returned by `/connectors`.
- Before an error is logged, stored in `connector_state.last_error` or put on a run record, the framework replaces every resolved secret value (of four characters or more) in its text with `***`.
- When a run that resolved at least one secret fails (only then; a run with no secrets, including every one-off git run, raises as today), `sync.run_source` keeps only the redacted message inside its `except` block and raises `SourceRunError` (a `RuntimeError`) with it after leaving the block, so the new exception has neither `__cause__` nor `__context__` (raising `from None` inside the block would still bind the original to `__context__`). No value reaches the caller's `log.exception` or `RunStore`. `run_source` logs the failure with the redacted message and no traceback. A run with no secrets lets the original exception through, as today.
- Per-item errors that are logged and skipped (a `fetch` that raises) are redacted the same way before they are logged.
- **A configured source's option values are redacted too.** A git error carries the URL (`CalledProcessError` prints the command line, and the URL guard names the host), and `/connectors` returns `last_error`. So before an error of a configured source is stored in `connector_state`, put on a run record or logged, every string option value of four characters or more is replaced with `<options.NAME>` (for git, `<options.repo_url>`; the repository name the URI prefix exposes is replaced too). One-off runs keep today's messages: their caller supplied the URL.

Git needs no secrets in this change; the fixture connector's tests exercise the path. *Alternative:* encrypted secrets in Postgres, rejected by the item's notes ("never from the database in plain text") and because a key-management story is a larger change.

### D4. The cursor: `opencg.connector_state`

```sql
CREATE TABLE IF NOT EXISTS opencg.connector_state (
  tenant                TEXT NOT NULL,
  source_name           TEXT NOT NULL,
  connector             TEXT NOT NULL,
  cursor                TEXT,
  settings_fingerprint  TEXT,
  last_run_at           TIMESTAMPTZ,   -- when the last run finished
  last_status           TEXT CHECK (last_status IN ('succeeded', 'failed')),
  last_error            TEXT,
  last_success_at       TIMESTAMPTZ,
  last_embed_errors     INTEGER NOT NULL DEFAULT 0,   -- chunks whose embedding failed
  consecutive_failures  INTEGER NOT NULL DEFAULT 0,
  updated_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant, source_name)
);
```

- **One row per configured source**, upserted at the end of each run of that source. It is mutable state, not an audit record, so it is updated in place; run history stays in `RunStore`, and its durability is `add-durable-ingestion-runs`.
- **The cursor advances only when the run finished every item:** no `fetch` raised, no item was refused as outside the prefix, no chunk's embedding failed (`ingest_documents` logs an embedding `httpx.HTTPError` and moves on without writing the vector; it now counts them in `IngestionSummary.embed_errors`), the run was not truncated, and the deletion pass committed. Otherwise the old cursor is kept, so the next run sees the same changes again. Repeating a change is safe: `insert_entity` upserts on `(tenant, source, source_uri)` (and clears `tombstoned_at`, so a re-ingested item is live again), `CatalogStore.tombstone` keeps a row's first tombstone time, and D6 skips rows already tombstoned. Skipping a change is not safe.
- **A settings change discards the cursor.** When the stored `settings_fingerprint` differs from the source's current one, the run starts with `cursor = None` (a full listing). The cursor and the fingerprint are one pair: they are saved together, only by a run that may advance the cursor. A failed or held run keeps both old values, so the next run still sees the mismatch and starts full again. So a new classification or embedding profile reaches every document, not only those that change later.
- **One-off runs keep no state.** `POST /run/git`, `opencg-ingest git <url>` and `pipeline_runner.run` run a transient source with no name; they never read or write `connector_state`, exactly as today.
- **The cursor is opaque text** the connector chooses: a commit SHA for git, a delta link or timestamp later. A connector must not put a credential in it. Microsoft Graph's delta links carry a `$deltatoken` position, not a credential; that is noted for `add-sharepoint-connector`.

`110_connector_state.sql` is re-runnable (`IF NOT EXISTS`) and repeats the grants for an existing volume, as `070_access_audit.sql` does, but with `SELECT, INSERT, UPDATE`, because the row is upserted. `schema.REQUIRED` gains the table, so `/readyz` names the script until it is applied.

*Alternatives:* keep the cursor in memory, rejected because a restart would force a full re-sync and, for a delta API, lose every deletion reported while it was down; Valkey, rejected because it is a cache in this stack.

### D5. Classification per source

- **Without a map,** every document of a source gets `source.classification`.
- **An empty map counts as none,** so `classification_map: {}` never skips everything.
- **With a non-empty `classification_map`,** the connector's `metadata(document).classification_key` (a SharePoint sensitivity label or library, a Confluence space key) is looked up in it. A key in the map gives that classification. A key that is missing or `None` skips the document: it is logged with its URI and counted as `skipped{reason="unmapped_classification"}`. It is never ingested under the source's default. If an earlier run ingested it (before the map existed, or under another key), its live rows are tombstoned through the D6 path with `reason = unmapped_classification`, so it can't stay retrievable at its old label.
- **The resolved value** is set on `Document.classification`, and `ingest_documents` writes it on the parent, every chunk and every Qdrant payload. One-off runs pass their request's classification as the transient source's classification, so `POST /run/git` keeps its behaviour.

Skipping an unmapped key is the fail-safe default: a map means the operator expects labels to differ, and a document whose label nobody mapped could be the most sensitive one. *Alternative:* fall back to the source's classification, which the owner may prefer (Open questions).

### D6. Deletions a connector reports

After the documents are ingested, the framework tombstones each URI in `ChangeSet.deleted`:

1. URIs also in `changed` are dropped from `deleted` (a delta can report a delete and a re-create; the item exists, and ingesting it would clear a tombstone anyway).
2. A URI outside `connector.uri_prefix` fails the run before anything is tombstoned, so a faulty connector can't delete another source's content.
3. For each URI: the parent ID is `stable_entity_id(tenant, uri)`. Its live chunks (`CatalogStore.live_child_ids`, new) are tombstoned first, then the parent if it is still live (`CatalogStore.live_entity_ids`), each through `CatalogStore.tombstone` with an `on_conn` that inserts one `access_audit_log` row through `security.insert_access_row` in the same transaction. A URI with no live catalogue row is a no-op. `CatalogStore.tombstone` itself returns already-tombstoned rows (it keeps the first timestamp), so the live filter is what stops a repeated pass, or a URI reported deleted twice, from writing a second audit row or counting twice. A concurrent tombstone of the same row between the filter and the update could still write one extra audit row; that is harmless and needs the guard `tombstone-deleted-git-files` adds to `tombstone` (`written_before`) to close, which D13 adopts at merge.
4. The audit row: `correlation_id` = the run ID, `service = ingestion`, `tenant = cfg.tenant`, `action = entity.tombstone`, `resource` = the entity ID, `decision = allow`, `reason = source_deleted`, the run's actor as `principal`, `roles` and `auth_method`, and `NULL` policy columns, because no OPA decision was made per entity. The actor is the HTTP caller for `POST /run/git`, `opencg-ingest` with method `cli` for the CLI, and `opencg-scheduler` with method `scheduler` for scheduled runs. The same values as `tombstone-deleted-git-files` (its D4), except the reason.
5. A failed tombstone or audit insert fails the run; tombstones already committed stay, and the cursor is not advanced, so the next run repeats the pass.

The count goes to `IngestionSummary.tombstoned`, `IngestionRun.tombstoned`, the run span and `opencg_ingestion_tombstoned_total{connector}`. Qdrant points of tombstoned chunks are kept, as the admin tombstone keeps them; retrieval drops them through `live_entity_ids`. Graph content extracted from a deleted item keeps its state.

*Alternatives:* ask OPA for `entity.tombstone` per entity, rejected for the same reason as in `tombstone-deleted-git-files` (the scheduler and the CLI have no principal to ask about, and the run's own authority already covers rewriting those rows); delete Qdrant points too, left to the sweep change, which builds the point deletion.

### D7. One run of one source: `sync.run_source`

```text
resolve secrets
load connector_state (named sources) and drop the cursor on a fingerprint change
in a worker thread, with the connector open:
  change_set = list_changes(cursor)
  for each changed ref (deduplicated, in order):
    refuse a ref outside uri_prefix           -> skipped{outside_prefix}; cursor held
    fetch; None                               -> skipped{unsupported}
    fetch raises                              -> skipped{fetch_error}; cursor held
    document.source_uri != ref.uri, source != connector.name,
      or entity_id != stable_entity_id(tenant, ref.uri)    -> fail the run
    metadata -> attributes merged over document.metadata (keys like `path` stay);
                classification key -> D5 (may skip)
    chunk    -> plan
ingest_documents(documents, connector=name, chunk_plan=plans, ...)  # skipped if none
tombstone change_set.deleted (D6)
save connector_state (named sources); record metrics; return the summary
```

- **The tracer is set up once per process.** `setup_otel` builds a new `TracerProvider` and `BatchSpanProcessor` on every call, so `sync.run_source` never calls it: it takes `trace.get_tracer("opencg-ingestion")`, relying on the server's lifespan or the CLI entry point (`run_sync`, the `source` command) to have called `setup_otel` once. `ingest_documents` takes that tracer as an argument and calls `setup_otel` itself only when called standalone, as today.
- **The run span.** `sync.run_source` owns the `ingestion.run` span (today opened by `ingest_documents`), started with `record_exception=False` and `set_status_on_exception=False`, so an exception's text never lands on a span unredacted. On failure it sets the error status with the redacted message. It carries `correlation_id`, `connector`, `source`, `documents`, `chunks`, `skipped`, `embed_errors` and `tombstoned`. `ingest_documents` takes an optional span to annotate and opens its own `ingestion.run` only when called standalone (its existing tests).
- **Embedding failures are visible.** `embed_errors` goes on the run record (`IngestionRun.embed_errors`), the `source` CLI summary (`embed_errors=<n>`), the run span and `connector_state.last_embed_errors`, which `/connectors` returns as the source's `embed_errors`. A source whose last run had embedding failures shows them, though its status stays `scheduled`.
- **Nothing to ingest, no ingest.** When no document survives (an unchanged git source, an empty delta), `ingest_documents` is not called, so an unchanged poll opens no Qdrant or embedding client and loads no vocabulary.

- **Bounded runs** (`--max-documents`, `--max-chunks`) apply as today and only to one-off runs; a truncated run holds the cursor.
- **On any exception** the run is recorded as failed (`last_status`, `last_error` redacted, `consecutive_failures + 1`, cursor and fingerprint unchanged), counted in `opencg_ingestion_runs_total{status="failed"}`, and the exception propagates to the caller (the HTTP background task, the CLI or the scheduler), redacted as in D3.
- **Per-item failures** follow the existing rule (log and continue), but hold the cursor. A source with an item that always fails re-processes its pending changes each run until the item is fixed; that costs work, not correctness.
- **Items are fetched before ingest**, as `run` does today with `list(ingest_repo(...))`, so memory use is unchanged for git. Streaming would need the connector open across the async ingest loop; it can come when a connector's sources are too large to hold, without changing the interface.

### D8. Chunking stays with the two existing chunkers

`Connector.chunk(document)` returns a `ChunkPlan`, not chunks, so the baseline's rule holds: every document goes to exactly one of the symbol chunker or the paragraph chunker. The default plan is today's inline logic: `code` when `is_code_path(path)` and the source doesn't set `force_text`, else `text` with headings for Markdown extensions. `ingest_documents` executes the plan as it does now (`_extract_code` with the code graph for `code`; `chunk_text` for `text`), so chunk IDs, text extraction and code graph writes don't change. A connector overrides `chunk` only to choose differently, for example `text` with headings for a converted Confluence page.

### D9. The scheduler

- **Where:** an asyncio task the ingestion service starts in its lifespan when `ingestion.scheduler.enabled` (default `true`) and at least one source has a schedule; cancelled on shutdown. One worker: due sources run one after another, oldest due first, because ingestion shares one embedding model and one Postgres.
- **When a source is due,** from its saved state (so a restart doesn't re-run everything):
  - never run: now;
  - `0 < consecutive_failures < max_attempts`: `last_run_at + backoff(consecutive_failures)`;
  - otherwise: `last_run_at + every_minutes`.
  
  `backoff(n) = min(initial_backoff_seconds × 2^(n−1), max_backoff_seconds) × j`, with `j = 0.5 + 0.5 × u` and `u` in `[0, 1)` taken from the first 8 bytes of a SHA-256 of `"<tenant>\0<source name>\0<last_run_at as UTC epoch microseconds>\0<n>"`, a form that survives the `timestamptz` round-trip. The jitter is random across sources and failures, which is what spreads retries, but the same every time it is computed for one failure, so the scheduler's 60-second wakes and every `GET /connectors` agree on one retry time without storing it. After `max_attempts` failures in a row the source waits a full interval, then tries again once per interval until it succeeds; a success resets the count.
- **The loop** reloads every source's state from `connector_state` on each wake (so a run from the CLI moves the schedule too), runs what is due, then sleeps until the next due time, at most 60 seconds. A state-load error is logged and retried on the next wake; no exception leaves the loop except cancellation.
- **No hot loop.** The scheduler remembers in memory when it last started each source and never starts one again within 60 seconds unless that run saved newer state (so a 30-second retry still happens on time). So a source whose state can't be saved (a database error, or a failed pre-run audit insert, which is recorded in `connector_state` best-effort) is retried at most once a minute, not continuously.
- **Runs it starts** go into `RunStore` with `trigger = schedule`, or `retry` when `0 < consecutive_failures < max_attempts` (a run after retries are exhausted is a `schedule` run and is not counted as a retry), `source = <name>`, `repo = null` (a configured URL is not exposed, D10) and `requested_by = opencg-scheduler`.
- **Each run it starts is audited.** Before the run, one `ingestion.run` allow row goes to `opencg.access_audit_log` (`service = ingestion`, `tenant = cfg.tenant`, `principal = opencg-scheduler`, `roles = []`, `auth_method = scheduler`, `resource` = the source name, `correlation_id` = the run ID, `reason = scheduled`, `NULL` policy columns), the counterpart of the row the HTTP guard writes for `POST /run/git`. `opencg-ingest source` writes the same row with `opencg-ingest`, `cli` and `reason = cli`. If the insert fails the run doesn't start and is recorded as failed. The one-off CLI `git` command keeps writing none, as today.
- **Status,** derived from the state and the scheduler's in-memory running set: `running` while a run of the source is in progress; `manual` when it has no schedule or the scheduler is disabled; `scheduled` when the last run succeeded or none has happened; `retrying` while a retry is pending; `failed` after `max_attempts` failures in a row.

The clock and sleep are injected, so tests drive time directly. *Alternatives:* APScheduler or `arq` workers, rejected as a dependency and a process for one loop; runs in parallel, rejected until a connector shows the need.

### D10. Status on `GET /connectors` and `GET /runs/recent`

Each `/connectors` entry keeps `name`, `supported` and `reason`, and gains `sources`:

```json
{"name": "git", "supported": true, "sources": [
  {"name": "handbook", "classification": "internal", "every_minutes": 60,
   "status": "scheduled", "last_run_at": "...", "last_status": "succeeded",
   "last_error": null, "next_run_at": "...", "error_count": 0}
]}
```

Deferred connectors have `sources: []`. The list is built from the registry plus the deferred reasons. A source's options and secrets are never returned: a URL can be internal, and the name is enough to find it in `opencg.yaml`. If `connector_state` can't be read, the sources are still listed, with `last_run_at`, `last_status`, `last_error`, `next_run_at` and `error_count` all `null` (so `error_count` is nullable in the Python and TypeScript types), and a warning is logged; the endpoint does not fail.

`IngestionRun` gains `source` (the source name, `null` for a one-off run) and `trigger` (`manual`, `schedule` or `retry`), plus `tombstoned` (D6). The TypeScript mirrors in `packages/shared` follow, and the TypeScript `IngestionRun` also gains the `classification` and `requested_by` fields the Python model already has. The baseline `Ingestion HTTP surface` requirement is modified to list the new fields, so the merged spec has one description of each response.

### D11. Git on the framework

`GitConnector` (in `connectors/git.py`, below the existing functions, which stay as they are):

- `uri_prefix` is `git://<repo-name>/`, computed the same way `walk_repo` computes it.
- `list_changes(cursor)`: for a configured source, first `git ls-remote -- <url> HEAD` (a one-off run saves no cursor and skips it); if a cursor is set and the SHA equals it, return an empty change set with the same cursor (`complete = False`). Otherwise call the existing `ingest_repo(url, tenant, content_titles=cfg.retrieval.basics.document_profile)` (clone into a temporary directory, `walk_repo`, remove the directory), keep the documents by URI, and return them all with `cursor` = the cloned SHA (the documents' `source_revision`, or the `ls-remote` SHA for an empty tree) and `complete = True`. Going through `ingest_repo`, not a clone of its own, keeps one clone path, which the tombstone change and the existing tests also hook.
- **An empty tree still has a cursor:** when `ingest_repo` yields no documents, a configured source's cursor is the `ls-remote` SHA read before the clone. That SHA is never newer than what was cloned, so a commit pushed in between is ingested by the next run. A one-off run's cursor stays `None`, so existing tests that patch `ingest_repo` to return `[]` need no network.
- **A failed file listing fails the run.** `walk_repo` used to log a whole-listing failure and yield nothing, which a configured source would save as a finished commit. It now raises `DiscoveryError`, the same edit `tombstone-deleted-git-files` makes, so the two merge cleanly. Per-file failures still skip the file.
- `discover()` runs the clone and walk itself if `list_changes` hasn't, then lists the walked documents' URIs; `fetch(ref)` returns the walked document. Reading happens in the walk, so git keeps its existing size, UTF-8 and per-file error handling.
- `chunk` and `metadata` use the defaults, so plans, attributes and entity metadata are those of today.
- `close()` drops the walked documents; `ingest_repo` has already removed its directory.

`pipeline_runner.run(repo_url, cfg, ...)` keeps its signature and becomes a call to `sync.run_source` with a transient git source (no name, no cursor, the request's classification), so the CLI, `POST /run/git`, smoke, the demo and the benchmark see the same output. It still returns an `IngestionSummary`, which unpacks as `(parents, chunks)` as before. The existing tests that patch `connectors.git.ingest_repo` keep working, except that their `_doc` helper's made-up `entity_id` (`obs-parent-0`) must become `_stable_id(tenant, source_uri)` to pass the framework's `entity_id` check; test stubs that return a bare tuple from `ingest_run` are updated to return a summary where the server now reads `tombstoned`.

### D12. CLI

`opencg-ingest source <name> [--full]` runs one configured source once, with its cursor (`--full`: without it, as for a fingerprint change), and saves its state. Its summary line is the `git` command's plus `source=<name>`, `tombstoned=<n>` and `skipped=<n>`, or `unchanged` when the change set was empty. The `git` command's output doesn't change.

### D13. Merging with `tombstone-deleted-git-files`

That change (on its own branch, proposal reviewed, not merged) adds a sweep to `pipeline_runner.run` after a complete git run, `IngestionSummary.tombstoned`, `IngestionRun.tombstoned`, `opencg_ingestion_tombstoned_total{connector}`, `record_ingestion_run(tombstoned=...)` and a run actor. This change uses the same names with the same meaning, and doesn't touch `walk_repo` or `clone`. Whichever merges second:

- moves the sweep into `sync.run_source`, run when the change set is `complete` and the run wasn't truncated, after the deletion pass, with the sweep's prefix taken from `connector.uri_prefix`;
- adds the sweep's count to the same `tombstoned` total;
- keeps one run-actor type and one audit-row builder;
- passes that change's `written_before` guard on `CatalogStore.tombstone` from the deletion pass too, closing the race noted in D6.

Until then, a complete listing from git tombstones nothing (as today), and only reported deletions are tombstoned. The sweep keeps that change's rules for files the walk left out (its D6: an oversize or non-UTF-8 file is swept, an unreadable one is kept through its `unreadable` set), so `GitConnector` passes that set through when the two are merged; `ChangeSet.changed` alone is never the live set.

Both changes also MODIFY the baseline `Git connector` and `Ingestion HTTP surface` requirements. A MODIFIED block replaces the whole requirement at archive, so whichever change archives second rebases its two blocks on the first one's archived text, keeping both sets of edits.

### D14. Contract tests every connector reuses

`opencg_ingestion.connectors.testing` (a module in the package, so later connectors' tests import it):

- `FixtureConnector`: an in-memory connector, configured with items, change sets per cursor, classification keys and failures. The framework's own tests use it.
- `make_git_repo(path, files)`: builds a committed fixture repository, and `commit(path, files)` adds a commit.
- `check_connector_contract(connector, *, tenant)`: asserts that `uri_prefix` is `<name>://`, then at least one character other than `/`, ending in `/`; `discover` returns unique URIs under it; `list_changes(None)` is complete and covers `discover`; when `list_changes(None)` returns a non-null cursor, listing again with it reports no changed items for an unchanged source (a connector with only the default `list_changes` returns no cursor, so it skips this step and still passes); each fetched document's `source_uri` equals its ref, `entity_id` equals `stable_entity_id(tenant, uri)`, `source` equals the connector's name, `content_hash` is 64 hex characters and stable across two fetches; `chunk` returns a `ChunkPlan`; `metadata` attributes are JSON-serialisable.

The git connector's tests call it against a fixture repository.

### D15. Metrics

In `opencg_shared.metrics`, counters only (the ingestion container is multiprocess):

- `opencg_ingestion_retries_total{connector}`: retries the scheduler starts.
- `opencg_ingestion_skipped_total{connector,reason}`: items skipped, `reason` one of `unsupported`, `fetch_error`, `unmapped_classification` or `outside_prefix`.
- `opencg_ingestion_tombstoned_total{connector}`: as in `tombstone-deleted-git-files`.

The existing `opencg_ingestion_runs_total`, `_documents_total`, `_chunks_total` and `_run_duration_seconds` keep their `connector` label, now the registry name. No model call is added, so token accounting is unchanged: embeddings and extraction still go through `ingest_documents`.

### D16. Admin UI

`ConnectorCard` lists the connector's sources under its existing content: name, a status badge, last run (time and status), next run, and the error count with the last error as a tooltip when it is non-zero. A connector without sources looks as it does today. `IngestionRunRow` shows the source name where the repository is empty. Stories cover a card with healthy, retrying and failed sources; the unit test covers the source rows.

## Risks / Trade-offs

- **Two ingestion replicas would both schedule.** Today there is one container and one worker. A future Helm chart must run the scheduler on one replica (`ingestion.scheduler.enabled: false` on the others). A Postgres advisory lock per run would make it safe anywhere; it is left until there is a second replica.
- **A scheduled run and a manual run of the same repository can overlap.** Both upsert the same entities idempotently; the cursor is last-writer-wins, so at worst the next run repeats work.
- **A long run holds the queue.** One worker means a slow source delays the others. Acceptable at today's sizes; per-connector concurrency can come later.
- **An item that always fails holds the cursor** (D7), so its source repeats its pending changes each run. Visible as `skipped{reason="fetch_error"}` and in the logs. The same holds for an embedding outage: the run succeeds with `embed_errors` above zero, and the next run repeats the work once the model is back.
- **Unmapped classification keys are skipped** (D5). An operator who forgets a key sees missing documents, not leaked ones; the skip counter and the log name them.
- **Reported deletions keep their Qdrant points** (D6). Each costs a slot in the dense leg's overfetch until a future change deletes points.
- **`/readyz` goes red on an existing volume** until `110_connector_state.sql` is applied, on the pipeline as well as ingestion, because they share `schema.REQUIRED`. That is the established pattern, and the message names the command.

## Migration Plan

1. Apply `make db-apply SQL=110_connector_state.sql` on an existing volume (a new volume gets it from the init scripts).
2. Deploy the new ingestion, pipeline and admin UI images. Without `ingestion.sources`, behaviour is unchanged.
3. To schedule a source, add it to `opencg.yaml` and rebuild the ingestion image (or mount your own file and set `OPENCG_CONFIG`), then restart the ingestion service.

Rollback: the previous images. The table is ignored by them and can stay.

## Open Questions

Decided by default; the owner may change them at review:

1. **Unmapped classification keys skip the document** (D5) rather than fall back to the source's classification.
2. **No HTTP route or admin UI button runs a configured source**; the CLI does (D12). A route needs an action, a proxy and UI work, which the Scope doesn't ask for.
3. **Minimum interval of 5 minutes**, and retry defaults of 3 attempts, 60 seconds initial and one hour maximum backoff.
4. **Scheduled and `source` CLI runs write one `ingestion.run` allow row each** (D9), including unchanged polls, so a source polled every 5 minutes writes 288 rows a day. The one-off `git` CLI command still writes none.
5. **No Grafana panels** for the new counters, to avoid colliding with `add-domain-ontology` (PR #27), which edits the ingestion dashboard. The metric catalogue in `docs/OPERATIONS.md` lists them.
6. **Qdrant points of reported deletions are kept** (D6).
