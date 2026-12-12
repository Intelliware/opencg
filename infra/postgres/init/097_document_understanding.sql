-- Document understanding and quality score (add-document-understanding, design D6, D7).
--
-- `understanding` is a model's reading of a parent document in at most 100
-- words, written at ingest (or by `make backfill-understanding`) and never
-- edited by hand. `understanding_meta` records how it was written: model,
-- provider, prompt version, the document's content hash, the SHA-256 of the
-- text, time, tokens, and whether the input was cut or the output clipped.
-- Chunks never get one.
--
-- `opencg.understanding_rating` keeps every rating of an understanding, tied to
-- the SHA-256 of the exact text rated. Append-only like the audit tables: a
-- trigger forbids UPDATE, DELETE and TRUNCATE. `quality_score` and
-- `quality_rating_count` on the entity are a cached aggregate: the mean of each
-- principal's latest score on the current text, recomputed in the rating's
-- transaction and whenever a new text is stored.
--
-- RE-RUNNABLE. Init scripts only run when the Postgres volume is created, so on
-- an existing volume apply this file with
--   make db-apply SQL=097_document_understanding.sql
-- then generate understandings with `make backfill-understanding`. Every
-- statement is idempotent and the grants are repeated here because
-- 090_grants.sql does not run again on an existing volume.

ALTER TABLE opencg.entity
  ADD COLUMN IF NOT EXISTS understanding TEXT,
  ADD COLUMN IF NOT EXISTS understanding_meta JSONB,
  ADD COLUMN IF NOT EXISTS quality_score NUMERIC(3,2),
  ADD COLUMN IF NOT EXISTS quality_rating_count INTEGER NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS opencg.understanding_rating (
  rating_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant             TEXT NOT NULL,
  entity_id          UUID NOT NULL REFERENCES opencg.entity (entity_id),
  understanding_hash TEXT NOT NULL,          -- sha256 of the rated text
  principal_id       TEXT NOT NULL,
  score              SMALLINT NOT NULL CHECK (score BETWEEN 1 AND 5),
  comment            TEXT CHECK (comment IS NULL OR char_length(comment) <= 500),
  correlation_id     TEXT,
  created_at         TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX IF NOT EXISTS understanding_rating_entity_ix
  ON opencg.understanding_rating (tenant, entity_id, understanding_hash, principal_id, created_at DESC);

CREATE INDEX IF NOT EXISTS entity_quality_ix
  ON opencg.entity (tenant, quality_score DESC NULLS LAST) WHERE parent_entity_id IS NULL;

CREATE OR REPLACE FUNCTION opencg.understanding_rating_immutable()
RETURNS TRIGGER AS $$
BEGIN
  -- Called for UPDATE, DELETE (row) and TRUNCATE (statement).
  RAISE EXCEPTION 'understanding_rating: % forbidden', TG_OP;
END;
$$ LANGUAGE plpgsql;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_trigger
    WHERE tgname = 'understanding_rating_no_modify'
      AND tgrelid = 'opencg.understanding_rating'::regclass
  ) THEN
    CREATE TRIGGER understanding_rating_no_modify
    BEFORE UPDATE OR DELETE ON opencg.understanding_rating
    FOR EACH ROW EXECUTE FUNCTION opencg.understanding_rating_immutable();
  END IF;
END
$$;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_trigger
    WHERE tgname = 'understanding_rating_no_truncate'
      AND tgrelid = 'opencg.understanding_rating'::regclass
  ) THEN
    CREATE TRIGGER understanding_rating_no_truncate
    BEFORE TRUNCATE ON opencg.understanding_rating
    FOR EACH STATEMENT EXECUTE FUNCTION opencg.understanding_rating_immutable();
  END IF;
END
$$;

-- The application role (the one running init scripts and `make db-apply`) may
-- read and append, matching 070_access_audit.sql.
GRANT SELECT, INSERT ON opencg.understanding_rating TO CURRENT_USER;
