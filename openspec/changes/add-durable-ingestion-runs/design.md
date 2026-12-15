## Context

Today (`roadmap-next-band`, and unchanged by draft PR #46 `add-connector-framework`):

- `RunStore` (`services/ingestion/src/opencg_ingestion/runs.py`) is a `deque(maxlen=100)` behind an `asyncio.Lock`, with `add`, `update` and `list_recent`. The lifespan in `server.py` creates one per process.
- `POST /run/git` adds a `queued` run, a FastAPI background task moves it to `running` and then `succeeded` or `failed`. `GET /runs/recent` returns the deque. The pipeline proxies it as `GET /ingestion/runs/recent` (`ingestion.read` in `ROUTE_ACTIONS`), and `/ingestion` in the admin UI renders it with a note that history clears on restart.
- The ingestion service already holds an asyncpg pool through `CatalogStore`, and #46 reuses it for `SourceStateStore` and for audit rows.

What #46 adds and this change builds on:

- `IngestionRun` gains `source`, `trigger` (`manual`, `schedule`, `retry`), `tombstoned` and `embed_errors`; `RunStore.add` and `update` take them.
- The scheduler runs configured sources in-process and records each run in `RunStore` with `requested_by = opencg-scheduler`.
- `opencg.connector_state` (`110_connector_state.sql`) keeps one mutable row per source: cursor, fingerprint and last-run summary. Its design D4 says run history stays in `RunStore` and that its durability is this change. Errors reach `RunStore` already redacted (#46 D3).
- #46's `Ingestion HTTP surface` requirement still says "Run history MAY be in-memory only. Durability across container restarts is deferred to a follow-up change."

So durable runs belong on top of #46: the table must hold #46's fields, the scheduler is the main reason history must survive restarts, and the requirement to change is #46's version of it.

## Goals / Non-Goals

**Goals:**

- Every run the ingestion service records survives a restart of the service or of the stack.
- A run cut short by a restart ends in a visible terminal state instead of vanishing or staying `running` for ever.
- Operators can page back through history and filter it by source and status, in the API and on `/ingestion`.
- Storage stays bounded without a manual clean-up.

**Non-Goals:** recording CLI runs; resuming or re-queuing an interrupted run (the scheduler's next tick covers configured sources, a person re-presses "Run now" for one-off runs); multi-replica ownership of runs; tenant administration (`add-multi-tenancy`); live polling and the table redesign of `/ingestion` (`redesign-admin-data-pages`); per-item run logs.

## Decisions

### D1. Stack on `add-connector-framework`

The implementation branch starts from #46's branch, or from `main` once #46 merges, and this change is archived after #46. The spec deltas modify the requirement text as #46 leaves it, so archiving in that order applies cleanly. The roadmap item's `Depends on` becomes `add-connector-framework` in this PR.

This proposal PR itself is based on `roadmap-next-band` and touches only `openspec/changes/add-durable-ingestion-runs/` and `ROADMAP.md`, so it doesn't conflict with #46.

*Alternative:* build on today's `RunStore` without #46's fields and let #46 add columns later. Rejected: #46 would then need its own migration for a table it doesn't own, and the two changes would edit the same lines of `runs.py` and `server.py` twice.

### D2. The table: `opencg.ingestion_run`

`infra/postgres/init/125_ingestion_runs.sql`, re-runnable like `110_connector_state.sql` (`CREATE TABLE IF NOT EXISTS`, `CREATE INDEX IF NOT EXISTS`, grants repeated, applied to an existing volume with `make db-apply SQL=125_ingestion_runs.sql`):

```sql
CREATE TABLE IF NOT EXISTS opencg.ingestion_run (
  run_id        UUID PRIMARY KEY,
  tenant        TEXT NOT NULL,
  connector     TEXT NOT NULL,
  source        TEXT,
  repo          TEXT,
  trigger       TEXT NOT NULL CHECK (trigger IN ('manual', 'schedule', 'retry')),
  status        TEXT NOT NULL
                CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'interrupted')),
  classification TEXT NOT NULL,
  requested_by  TEXT,
  started_at    TIMESTAMPTZ NOT NULL,
  finished_at   TIMESTAMPTZ,
  parents       INTEGER,
  chunks        INTEGER,
  tombstoned    INTEGER,
  embed_errors  INTEGER,
  kinds_created INTEGER,
  kinds_reused  INTEGER,
  concepts_kinded INTEGER,
  error         TEXT,
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ingestion_run_tenant_started
  ON opencg.ingestion_run (tenant, started_at DESC, run_id DESC);
CREATE INDEX IF NOT EXISTS ingestion_run_tenant_source_started
  ON opencg.ingestion_run (tenant, source, started_at DESC, run_id DESC);
CREATE INDEX IF NOT EXISTS ingestion_run_active
  ON opencg.ingestion_run (tenant) WHERE status IN ('queued', 'running');
GRANT SELECT, INSERT, UPDATE, DELETE ON opencg.ingestion_run TO CURRENT_USER;
```

- **Kind-induction counts are columns too** (`kinds_created`, `kinds_reused`, `concepts_kinded`), because `IngestionRun` carries them after `add-domain-ontology` and a history that dropped them would differ from `/runs/recent` before the restart.
- **It is operational state, not an audit log.** A run row moves through statuses and is updated in place, and old rows are deleted (D5). The append-only rule applies to `audit_log` and `graph_audit_log`, which keep their own records: the pipeline audits `POST /ingestion/git/run` as `ingestion.run` in `access_audit_log`, and #46's `sync.py` writes `access_audit_log` rows only for the tombstones a source run makes, not for the run itself. No trigger guards this table.
- **`error` is stored as `RunStore` receives it,** already redacted by #46 D3, and cut to 2,000 characters so one huge traceback can't bloat the table.
- **No `run_id` is reused:** they are `uuid4`, as today.
- The pipeline's schema check (`services/pipeline/src/opencg_pipeline/storage/schema.py`) gets `("opencg", "ingestion_run", None): "125_ingestion_runs.sql"`, so a volume missing the table is reported with the file to apply.

*Alternatives:* add columns to `connector_state`, rejected because that table holds one row per source and one-off runs have no source; Valkey, rejected because it is a cache in this stack; a JSONB `payload` column, rejected because filtering and paging need typed columns.

### D3. `RunStore` keeps its interface and moves to Postgres

`RunStore(pool, tenant, *, retention_days)` replaces the deque. `add`, `update` and `list_recent` keep their signatures and return `IngestionRun`, so `server.py`, the scheduler and #46's `run_configured` don't change beyond construction. `list_page` is added for D6. `__len__` and `__iter__` go (only tests used them).

- `add` is one `INSERT ... RETURNING`. `update` is one `UPDATE ... SET col = COALESCE($n, col) ... RETURNING`, setting `finished_at = now()` when `finished` is true and always bumping `updated_at`. Every statement filters on `tenant`.
- **Creating the record is required; updating it is best-effort.** If `add` fails, `opencg_ingestion_run_record_errors_total{op="add"}` is incremented on both paths, `POST /run/git` returns `503` with "run history is unavailable" and starts nothing, and the scheduler skips that tick (logged, and retried on the next one), so no run ever happens without a record. If a later `update` fails, the error is logged with the run ID, `opencg_ingestion_run_record_errors_total{op="update"}` is incremented and the ingest carries on: the catalogue write is the work, the record describes it. The row then stays `running` until the next startup marks it `interrupted` (D4). That includes a failed update to `succeeded`: by then the catalogue writes have committed and #46's `run_source` has already saved `connector_state` as succeeded, so D4's `error` says only that no terminal status was recorded, not that the run stopped early.
- **The pipeline forwards the `503`.** Its `_proxy` in `admin_routes.py` turns every upstream `5xx` into `502`; `POST /ingestion/git/run` passes an upstream `503` through unchanged (with its body), so a client can tell "history unavailable, retry later" from "ingestion unreachable".
- **Tests use the fake `_Pool` / `_Conn` pattern** from `services/pipeline/tests/test_catalog.py`, recording SQL and arguments. `test_server.py` builds the real deque `RunStore(cap=10)` today, and the scheduler tests stub `run_one`, so there is no fake to move: a new in-memory double, `MemoryRunStore` in `services/ingestion/tests/conftest.py`, implements the Postgres `RunStore` interface (including `list_page`, `recover_interrupted` and `prune`, and injectable failures per method), and the server tests use it.

*Alternative:* keep the deque as a write-through cache in front of Postgres. Rejected: two sources of truth for 100 rows that an indexed query returns in milliseconds.

### D4. Interrupted runs

On startup, the lifespan attempts this recovery before the scheduler starts and before the app accepts requests:

```sql
UPDATE opencg.ingestion_run
   SET status = 'interrupted', finished_at = now(), updated_at = now(),
       error = 'no terminal status was recorded before the ingestion service stopped; the run may have finished'
 WHERE tenant = $1 AND status IN ('queued', 'running')
RETURNING connector
```

and logs the count. It increments `opencg_ingestion_runs_total{connector, status="interrupted"}` once per returned row, so each connector's series gets its own count. A failed recovery is logged, counted (`op="recover"`) and doesn't stop startup; the rows stay `queued` or `running` until a later startup's recovery succeeds. The `error` doesn't claim the run stopped early, because a row is also left `running` when only its final update failed (D3). `interrupted` is a new terminal value of `IngestionRunStatus` (Python and TypeScript). It is distinct from `failed` because the source didn't fail: nothing about the source or its settings needs fixing, and the next scheduled run does the work again (#46 never advanced the cursor for a run that didn't finish). It doesn't touch `connector_state` (its `consecutive_failures` and retry state stay as the last finished run left them).

*Risk:* this assumes one ingestion process per tenant, the same assumption #46 makes for its scheduler. A second replica starting would mark the first one's live runs `interrupted`. Recorded under Risks; the fix (an `instance_id` column and marking only rows of instances whose lease expired) is left until there is a second replica.

*Alternative:* mark them `failed`. Rejected because it would read as a source problem and, on `/ingestion`, look like a broken source after every deploy. Listed as an open question in case the owner prefers not to widen the status enum.

### D5. Retention by age

`ingestion.runs.retention_days` (new `IngestionRunsCfg`, default `90`, `1 <= n <= 3650`) bounds the table. `RunStore.prune()` deletes the tenant's rows with `started_at < now() - retention` and a terminal status; `queued` and `running` rows are never deleted. It runs once at startup (after D4) and after every `update(..., finished=True)`, as one indexed `DELETE`. A prune failure is logged and counted (`op="prune"`) and never fails a run.

Age, not count, because a source scheduled every five minutes makes 100 runs in about eight hours, which is shorter than the gap an operator might need to look back across (a weekend). At that rate 90 days is about 26,000 rows per source, small for Postgres. `requested_by` is a principal identifier, so a bounded retention also limits how long it is kept.

*Alternative:* a separate periodic task. Rejected as more moving parts for no gain: pruning on finish runs at least as often as runs happen.

### D6. The history route

`GET /runs` on the ingestion service, proxied by the pipeline as `GET /ingestion/runs` with `("GET", "/ingestion/runs"): "ingestion.read"` in `ROUTE_ACTIONS`:

- Query: `limit` (1 to 200, default 50), `before` (an opaque cursor), `source` (a source name), `status` (one of the five statuses). Unknown statuses or a malformed cursor return `400`.
- Response: `IngestionRunPage = {runs: IngestionRun[], next_before: string | null}`, newest first by `(started_at DESC, run_id DESC)`. `next_before` is the base64url of `<started_at ISO>|<run_id>` of the last row when more rows exist, else `null`. Keyset paging stays stable while new runs arrive, unlike an offset.
- `GET /runs/recent` keeps its response shape (the 100 newest runs of the tenant), so the admin UI, the smoke suite and #36's polling keep working; it reads from Postgres.
- In `oidc` mode `GET /runs` is authorised as `ingestion.read` on the ingestion service, like `GET /runs/recent`.

*Alternative:* add the query parameters to `/runs/recent`. Rejected: the route's name and fixed shape are what #36 and the smoke suite rely on, and a paged envelope is a different response type.

### D7. `/ingestion` in the admin UI

The page is a server component; it reads `searchParams` `before`, `source` and `status` and calls a new `listRuns()` in `src/lib/api.ts` (through `pipelineFetch`, server-side, as `listRecentRuns` does). Changes are kept small, because #36 redesigns this page:

- The note "Run history is in-memory and will clear on service restart …" is removed.
- The "Recent runs" section becomes "Run history": a source select (the configured sources from `/ingestion/connectors`; one-off runs have no entry, see Open questions) and a status select in a plain `GET` form, the rows from `listRuns`, and an "Older runs" link carrying `next_before` when it isn't `null`, plus "Newest" when `before` is set.
- The connector cards' last-run summary keeps using `listRecentRuns()` so it isn't affected by the filter.
- `IngestionRunRow` renders `interrupted` with its own badge and the error as its tooltip, like `failed`; its story gains an `Interrupted` story.

Whichever of this change and #36 lands second ports the other's edit; neither changes the other's data.

### D8. Metrics and spans

One new counter in `packages/shared-py/src/opencg_shared/metrics.py`: `opencg_ingestion_run_record_errors_total{op}` with `op` in `add`, `update`, `recover`, `prune`. A counter, because ingestion runs in Prometheus multiprocess mode. No dashboard change is required (`make check-dashboards` only checks names that dashboards use). The `ingestion.run` span is unchanged; record writes are not model calls, so no token accounting applies.

## Risks / Trade-offs

- **A second ingestion replica** would mark the first's live runs `interrupted` at its startup (D4). Mitigation: the same single-replica constraint #46 documents for its scheduler; `docs/OPERATIONS.md` says so. Future fix: an instance lease.
- **A Postgres outage blocks new runs** (D3) where today they'd run without a record. Ingest needs Postgres for the catalogue anyway, so such a run would fail a moment later; refusing up front is clearer.
- **A row stuck `running` after a failed update** until the next restart, which then shows `interrupted` for a run that may have succeeded (its entities and `connector_state` say so). Visible and counted, and the `error` says no terminal status was recorded; acceptable for best-effort bookkeeping.
- **Merge order with #46.** If this lands first by mistake, its archive would fail against the baseline requirement text. Mitigation: `Depends on` in the roadmap and task 0.1 checks #46 is merged or is the base.
- **UI overlap with #36.** Small, data-compatible edits (D7).

## Migration Plan

1. New volumes get the table from the init script. Existing volumes: `make db-apply SQL=125_ingestion_runs.sql` before starting the new ingestion image. Until then, the pipeline's schema check reports the missing table and the file to apply, the ingestion service logs and counts the failed startup recovery (`op="recover"`) but starts, and every new run is refused with `503` (D3).
2. In-memory history from the old process is not migrated; it is lost on the upgrade restart, as it would be anyway.
3. Rollback: deploy the previous image; the table is ignored. Drop it with `DROP TABLE opencg.ingestion_run` if wanted.

## Open Questions

1. **`interrupted` vs `failed`** for runs cut short by a restart (D4). Default: the new `interrupted` status. Choose `failed` if widening the status enum isn't wanted.
2. **Retention default** (D5). Default 90 days; a regulated deploy may want longer or shorter.
3. **CLI runs** (`opencg-ingest git|source`) are still not recorded. Default: unchanged, to stay within the item's Scope; recording them would need a `cli` trigger and a CLI-side pool. `make demo-seed` loads data through the CLI, so its runs won't appear.
4. **Filtering one-off runs** (`source IS NULL`) in the history filter. Default: not offered; filter by status or page through instead.
