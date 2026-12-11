-- Audit replay store and log (add-audit-replay, design D3, D6).
--
-- `opencg.context_text` stores returned fragment bodies once per tenant and
-- text hash. The retrieval audit row stores the provenance for each included
-- entity. Both are written in the same transaction.
--
-- `opencg.audit_replay_log` records every allowed replay (`reconstruct` or
-- `rerun`) in the same transaction as its `opencg.access_audit_log` allow row.
--
-- Both tables are append-only: row triggers forbid UPDATE and DELETE, and
-- statement triggers forbid TRUNCATE (as in `070_access_audit.sql`).
--
-- RE-RUNNABLE. Init scripts only run when the Postgres volume is created, so on
-- an existing volume apply this file with
--   make db-apply SQL=118_audit_replay.sql
-- Every statement is idempotent and the grants are repeated here because
-- 090_grants.sql does not run again on an existing volume.

ALTER TABLE opencg.audit_log ADD COLUMN IF NOT EXISTS fragment_provenance JSONB;

CREATE TABLE IF NOT EXISTS opencg.context_text (
  tenant         TEXT NOT NULL,
  text_sha256    TEXT NOT NULL,
  text           TEXT NOT NULL,
  first_seen_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant, text_sha256)
);

CREATE OR REPLACE FUNCTION opencg.context_text_immutable()
RETURNS TRIGGER AS $$
BEGIN
  -- Called for UPDATE, DELETE (row) and TRUNCATE (statement).
  RAISE EXCEPTION 'context_text: % forbidden', TG_OP;
END;
$$ LANGUAGE plpgsql;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_trigger
    WHERE tgname = 'context_text_no_modify'
      AND tgrelid = 'opencg.context_text'::regclass
  ) THEN
    CREATE TRIGGER context_text_no_modify
    BEFORE UPDATE OR DELETE ON opencg.context_text
    FOR EACH ROW EXECUTE FUNCTION opencg.context_text_immutable();
  END IF;
END
$$;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_trigger
    WHERE tgname = 'context_text_no_truncate'
      AND tgrelid = 'opencg.context_text'::regclass
  ) THEN
    CREATE TRIGGER context_text_no_truncate
    BEFORE TRUNCATE ON opencg.context_text
    FOR EACH STATEMENT EXECUTE FUNCTION opencg.context_text_immutable();
  END IF;
END
$$;

CREATE TABLE IF NOT EXISTS opencg.audit_replay_log (
  id                BIGSERIAL PRIMARY KEY,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  correlation_id    TEXT NOT NULL,
  tenant            TEXT NOT NULL,
  actor             TEXT NOT NULL,
  actor_roles       TEXT[] NOT NULL DEFAULT '{}',
  auth_method       TEXT NOT NULL,
  audit_id          BIGINT NOT NULL,
  audit_created_at  TIMESTAMPTZ NOT NULL,
  mode              TEXT NOT NULL CHECK (mode IN ('reconstruct', 'rerun')),
  as_principal      TEXT,
  as_roles          TEXT[] NOT NULL DEFAULT '{}',
  outcome           TEXT NOT NULL CHECK (outcome IN ('verified', 'same', 'diverged', 'unverifiable')),
  summary           JSONB NOT NULL DEFAULT '{}'::jsonb,
  policy_revision   TEXT
);

CREATE INDEX IF NOT EXISTS audit_replay_log_tenant_created_ix
  ON opencg.audit_replay_log (tenant, created_at DESC);
CREATE INDEX IF NOT EXISTS audit_replay_log_audit_id_ix
  ON opencg.audit_replay_log (audit_id);

CREATE OR REPLACE FUNCTION opencg.audit_replay_log_immutable()
RETURNS TRIGGER AS $$
BEGIN
  -- Called for UPDATE, DELETE (row) and TRUNCATE (statement).
  RAISE EXCEPTION 'audit_replay_log: % forbidden', TG_OP;
END;
$$ LANGUAGE plpgsql;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_trigger
    WHERE tgname = 'audit_replay_log_no_modify'
      AND tgrelid = 'opencg.audit_replay_log'::regclass
  ) THEN
    CREATE TRIGGER audit_replay_log_no_modify
    BEFORE UPDATE OR DELETE ON opencg.audit_replay_log
    FOR EACH ROW EXECUTE FUNCTION opencg.audit_replay_log_immutable();
  END IF;
END
$$;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_trigger
    WHERE tgname = 'audit_replay_log_no_truncate'
      AND tgrelid = 'opencg.audit_replay_log'::regclass
  ) THEN
    CREATE TRIGGER audit_replay_log_no_truncate
    BEFORE TRUNCATE ON opencg.audit_replay_log
    FOR EACH STATEMENT EXECUTE FUNCTION opencg.audit_replay_log_immutable();
  END IF;
END
$$;

-- Grants, matching 070_access_audit.sql / 090_grants.sql: the application role
-- (the one running init scripts and `make db-apply`) may read and append.
GRANT SELECT, INSERT ON opencg.context_text TO CURRENT_USER;
GRANT SELECT, INSERT ON opencg.audit_replay_log TO CURRENT_USER;
GRANT USAGE, SELECT ON SEQUENCE opencg.audit_replay_log_id_seq TO CURRENT_USER;
