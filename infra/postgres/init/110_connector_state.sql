-- Connector state (add-connector-framework, design D4): one row per tenant and
-- configured source, holding the connector's sync cursor, the settings
-- fingerprint it was taken under, and the source's last-run state. This is
-- mutable state, not an audit record: each run of a source upserts its row.
-- Run history stays in the ingestion service's run list.
--
-- No secret is ever stored here: sources reference secrets in the environment
-- or in files.
--
-- RE-RUNNABLE. Init scripts only run when the Postgres volume is created, so on
-- an existing volume apply this file with
--   make db-apply SQL=110_connector_state.sql
-- Every statement is idempotent and the grants are repeated here because
-- 090_grants.sql does not run again on an existing volume.

CREATE TABLE IF NOT EXISTS opencg.connector_state (
  tenant                TEXT NOT NULL,
  source_name           TEXT NOT NULL,
  connector             TEXT NOT NULL,
  cursor                TEXT,
  settings_fingerprint  TEXT,
  last_run_at           TIMESTAMPTZ,
  last_status           TEXT CHECK (last_status IN ('succeeded', 'failed')),
  last_error            TEXT,
  last_success_at       TIMESTAMPTZ,
  last_embed_errors     INTEGER NOT NULL DEFAULT 0,
  consecutive_failures  INTEGER NOT NULL DEFAULT 0,
  updated_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant, source_name)
);

COMMENT ON COLUMN opencg.connector_state.last_run_at IS 'When the last run finished.';
COMMENT ON COLUMN opencg.connector_state.last_embed_errors IS
  'Chunks whose embedding failed in the last run.';

GRANT SELECT, INSERT, UPDATE ON opencg.connector_state TO CURRENT_USER;
