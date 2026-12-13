-- Durable ingestion run history (add-durable-ingestion-runs, design D2): one
-- row per run, written when the run is queued and updated in place as it moves
-- through its statuses. This is operational state, not an audit record: rows
-- are updated, and old ones are deleted after `ingestion.runs.retention_days`.
-- A run left `queued` or `running` by a restart is marked `interrupted` when
-- the ingestion service next starts.
--
-- RE-RUNNABLE. Init scripts only run when the Postgres volume is created, so on
-- an existing volume apply this file with
--   make db-apply SQL=125_ingestion_runs.sql
-- Every statement is idempotent and the grants are repeated here because
-- 090_grants.sql does not run again on an existing volume.

CREATE TABLE IF NOT EXISTS opencg.ingestion_run (
  run_id          UUID PRIMARY KEY,
  tenant          TEXT NOT NULL,
  connector       TEXT NOT NULL,
  source          TEXT,
  repo            TEXT,
  trigger         TEXT NOT NULL CHECK (trigger IN ('manual', 'schedule', 'retry')),
  status          TEXT NOT NULL
                  CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'interrupted')),
  classification  TEXT NOT NULL,
  requested_by    TEXT,
  started_at      TIMESTAMPTZ NOT NULL,
  finished_at     TIMESTAMPTZ,
  parents         INTEGER,
  chunks          INTEGER,
  tombstoned      INTEGER,
  embed_errors    INTEGER,
  kinds_created   INTEGER,
  kinds_reused    INTEGER,
  concepts_kinded INTEGER,
  error           TEXT,
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ingestion_run_tenant_started
  ON opencg.ingestion_run (tenant, started_at DESC, run_id DESC);
CREATE INDEX IF NOT EXISTS ingestion_run_tenant_source_started
  ON opencg.ingestion_run (tenant, source, started_at DESC, run_id DESC);
CREATE INDEX IF NOT EXISTS ingestion_run_active
  ON opencg.ingestion_run (tenant) WHERE status IN ('queued', 'running');

COMMENT ON COLUMN opencg.ingestion_run.error IS
  'As the run reported it, already redacted, cut to 2,000 characters.';

GRANT SELECT, INSERT, UPDATE, DELETE ON opencg.ingestion_run TO CURRENT_USER;
