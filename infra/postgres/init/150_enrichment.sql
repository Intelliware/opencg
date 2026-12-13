-- Background enrichment bookkeeping (add-background-enrichment, design D4, D6).
--
-- enrichment_job_state: the content hash and job version a job last processed
-- for one document, so a duplicate event, a redelivery or the nightly schedule
-- costs one indexed read. enrichment_schedule: when each interval schedule last
-- started and finished, so a restart neither re-runs one early nor skips one.
-- Both are operational state updated in place, not audit logs; graph changes a
-- job makes are audited in opencg.graph_audit_log as usual.
--
-- RE-RUNNABLE. Init scripts only run when the Postgres volume is created, so on
-- an existing volume apply this file with
--   make db-apply SQL=150_enrichment.sql
-- Every statement is idempotent and the grants are repeated here because
-- 090_grants.sql does not run again on an existing volume.

CREATE TABLE IF NOT EXISTS opencg.enrichment_job_state (
  tenant       TEXT NOT NULL,
  entity_id    UUID NOT NULL,
  job          TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  job_version  TEXT NOT NULL,
  status       TEXT NOT NULL CHECK (status IN ('ok', 'skipped', 'failed')),
  attempts     INTEGER NOT NULL DEFAULT 1,
  last_error   TEXT,
  updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant, entity_id, job)
);

CREATE TABLE IF NOT EXISTS opencg.enrichment_schedule (
  tenant           TEXT NOT NULL,
  name             TEXT NOT NULL,
  last_started_at  TIMESTAMPTZ,
  last_finished_at TIMESTAMPTZ,
  last_status      TEXT CHECK (last_status IN ('running', 'ok', 'failed')),
  last_error       TEXT,
  PRIMARY KEY (tenant, name)
);

GRANT SELECT, INSERT, UPDATE ON opencg.enrichment_job_state TO CURRENT_USER;
GRANT SELECT, INSERT, UPDATE ON opencg.enrichment_schedule  TO CURRENT_USER;
