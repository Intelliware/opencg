Roadmap item: [`add-durable-ingestion-runs`](../../../ROADMAP.md#add-durable-ingestion-runs)

Status: approved for implementation under the owner's instruction to execute the whole roadmap; the owner's final approval is the merge of this PR.

## Why

Roadmap item `add-durable-ingestion-runs` (Next band, size S). The ingestion service keeps its run history in an in-memory `RunStore` capped at 100 entries (`services/ingestion/src/opencg_ingestion/runs.py`). A restart, a redeploy or a crash empties it, and a run that was queued or running when the process died simply disappears. The admin UI says so on `/ingestion` ("Run history is in-memory and will clear on service restart").

That was acceptable while every run was a person pressing "Run now". It stops being acceptable once `add-connector-framework` (draft PR #46) lands: sources then run on a schedule with retry and backoff while nobody watches, and the run list is the only place an operator can see what those runs did, how many items they tombstoned and why one failed. `add-connector-framework` names this change as the follow-up for durable run history (its design D4 and its non-goals), so this proposal stacks on it rather than duplicating it.

## What Changes

- **Runs are stored in Postgres.** A new re-runnable init script `infra/postgres/init/125_ingestion_runs.sql` creates `opencg.ingestion_run`, one row per run with the fields `IngestionRun` already carries after #46 (connector, source, repo, trigger, status, counts, error, classification, requester, times) plus the tenant. `RunStore` keeps its interface but writes and reads that table.
- **Runs cut short by a restart are marked, not lost.** At startup the service marks its tenant's `queued` and `running` rows `interrupted`, a new run status, with a fixed error message and a finish time.
- **History is bounded by age, not count.** Rows older than `ingestion.runs.retention_days` (default 90) are pruned at startup and when a run finishes. Active runs are never pruned.
- **A paged history route.** `GET /runs` (ingestion) and `GET /ingestion/runs` (pipeline proxy, `ingestion.read`) return runs newest first with keyset paging and optional `source` and `status` filters. `GET /runs/recent` keeps its shape and now reads from Postgres.
- **The admin UI shows the history.** `/ingestion` drops the in-memory notice, lists runs from the new route with "Older runs" paging and a source and status filter, and renders the `interrupted` status.
- **Record writes are best-effort after the run starts.** Failing to create the record refuses the run (`503`); failing to update it later is logged and counted in a new `opencg_ingestion_run_record_errors_total{op}` and never fails the ingest.

Out of scope: recording CLI runs (`opencg-ingest git|source`), multi-replica run ownership, per-tenant isolation beyond the configured tenant (`add-multi-tenancy`), live polling and the table redesign of `/ingestion` (`redesign-admin-data-pages`).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `ingestion`: run history is durable, interrupted runs are recorded, a paged history route is added, and retention is configurable. Modifies `Ingestion HTTP surface` as #46 leaves it.
- `admin-ui`: `/ingestion` shows the durable, paged history and the `interrupted` status. Modifies `Content ingestion control`.

## Impact

- **Stacks on `add-connector-framework` (PR #46).** The implementation branch is rebased onto #46 (or onto `main` once it merges) and archived after it, because it changes the `RunStore` and `IngestionRun` that #46 extends and modifies the requirement text #46 writes. The roadmap item's `Depends on` changes from `none` to `add-connector-framework` in this PR.
- **Database:** new table `opencg.ingestion_run`; existing volumes need `make db-apply SQL=125_ingestion_runs.sql`. The pipeline's schema check (`storage/schema.py`) names the file. Init number 125 is free across open branches (110 is #46, 115 `add-audit-search`, 120 `add-ossie-import`).
- **Code:** `services/ingestion` (`runs.py`, `server.py`, tests), `packages/shared-py` (`IngestionRunStatus`, `IngestionRunPage`, `IngestionRunsCfg`, metric), `packages/shared` (TS mirrors), `services/pipeline` (proxy route, `ROUTE_ACTIONS`, schema check), `services/admin-ui` (`/ingestion`, `api.ts`, `IngestionRunRow` and its story), `opencg.yaml`.
- **Docs:** `docs/API.md` (the new routes), `docs/OPERATIONS.md` (`db-apply`, retention, the `interrupted` status).
- **Overlap:** `redesign-admin-data-pages` (PR #36) rewrites the `/ingestion` body and adds live polling of `runs/recent`. This change keeps its UI edit small (data source, paging, filter, one status), so whichever lands second adapts the other's markup; the routes and data are unaffected.
