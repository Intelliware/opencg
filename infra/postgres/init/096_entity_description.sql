-- Entity descriptions (add-entity-descriptions, design D9 and D16).
--
-- `description` is one plain line, at most 300 characters, derived at ingest
-- from the entity's own text (front-matter summary, first prose paragraph, or
-- docstring/leading comment), or written by an admin through
-- `PATCH /entities/{id}`. Nullable, no default, no index: nothing searches or
-- sorts by it. It is not part of `search_tsv`, the embedded text or any MCP
-- result.
--
-- `entity_edit_log` records every description edit and reset, in the same
-- transaction as the entity update. Append-only like the audit tables: a
-- trigger forbids UPDATE, DELETE and TRUNCATE.
--
-- RE-RUNNABLE. Init scripts only run when the Postgres volume is created, so on
-- an existing volume apply this file with
--   make db-apply SQL=096_entity_description.sql
-- then fill existing rows with `make backfill-descriptions`. Every statement is
-- idempotent and the grants are repeated here because 090_grants.sql does not
-- run again on an existing volume.

ALTER TABLE opencg.entity ADD COLUMN IF NOT EXISTS description TEXT;

CREATE TABLE IF NOT EXISTS opencg.entity_edit_log (
  edit_id         BIGSERIAL PRIMARY KEY,
  tenant          TEXT NOT NULL,
  entity_id       UUID NOT NULL,
  field           TEXT NOT NULL,
  old_value       TEXT,
  new_value       TEXT,
  principal_id    TEXT NOT NULL,
  correlation_id  TEXT,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS entity_edit_log_entity_ix
  ON opencg.entity_edit_log (tenant, entity_id, created_at DESC);

CREATE OR REPLACE FUNCTION opencg.entity_edit_log_immutable()
RETURNS TRIGGER AS $$
BEGIN
  -- Called for UPDATE, DELETE (row) and TRUNCATE (statement).
  RAISE EXCEPTION 'entity_edit_log: % forbidden', TG_OP;
END;
$$ LANGUAGE plpgsql;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_trigger
    WHERE tgname = 'entity_edit_log_no_modify'
      AND tgrelid = 'opencg.entity_edit_log'::regclass
  ) THEN
    CREATE TRIGGER entity_edit_log_no_modify
    BEFORE UPDATE OR DELETE ON opencg.entity_edit_log
    FOR EACH ROW EXECUTE FUNCTION opencg.entity_edit_log_immutable();
  END IF;
END
$$;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_trigger
    WHERE tgname = 'entity_edit_log_no_truncate'
      AND tgrelid = 'opencg.entity_edit_log'::regclass
  ) THEN
    CREATE TRIGGER entity_edit_log_no_truncate
    BEFORE TRUNCATE ON opencg.entity_edit_log
    FOR EACH STATEMENT EXECUTE FUNCTION opencg.entity_edit_log_immutable();
  END IF;
END
$$;

-- The application role (the one running init scripts and `make db-apply`) may
-- read and append, matching 070_access_audit.sql.
GRANT SELECT, INSERT ON opencg.entity_edit_log TO CURRENT_USER;
GRANT USAGE, SELECT ON SEQUENCE opencg.entity_edit_log_edit_id_seq TO CURRENT_USER;
