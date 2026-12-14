-- Usage feedback (add-usage-feedback, design D3).
--
-- usage_feedback: append-only, one row per entity a caller rated after a
-- retrieval. A changed opinion is a new row; the score uses each principal's
-- latest. usage_score: derived state the worker rewrites in place.
--
-- RE-RUNNABLE. Init scripts only run when the Postgres volume is created, so on
-- an existing volume apply this file with
--   make db-apply SQL=160_usage_feedback.sql
-- Every statement is idempotent; the grants are repeated because 090_grants.sql
-- does not run again on an existing volume.

CREATE TABLE IF NOT EXISTS opencg.usage_feedback (
  id               BIGSERIAL PRIMARY KEY,
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  feedback_id      UUID NOT NULL,
  tenant           TEXT NOT NULL,
  principal        TEXT NOT NULL,
  correlation_id   TEXT NOT NULL,
  audit_id         BIGINT NOT NULL,
  audit_created_at TIMESTAMPTZ NOT NULL,
  entity_id        UUID NOT NULL,
  content_hash     TEXT,
  rating           TEXT NOT NULL CHECK (rating IN ('useful', 'partially_useful', 'not_useful')),
  notes            TEXT CHECK (char_length(notes) <= 1000),
  channel          TEXT NOT NULL DEFAULT 'mcp' CHECK (channel IN ('mcp', 'sandbox', 'api'))
);

CREATE INDEX IF NOT EXISTS usage_feedback_entity_ix
  ON opencg.usage_feedback (tenant, entity_id, principal, created_at DESC);
CREATE INDEX IF NOT EXISTS usage_feedback_tenant_ix
  ON opencg.usage_feedback (tenant, created_at DESC);
CREATE INDEX IF NOT EXISTS usage_feedback_correlation_ix
  ON opencg.usage_feedback (correlation_id);

CREATE OR REPLACE FUNCTION opencg.usage_feedback_immutable() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'usage_feedback is append-only';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS usage_feedback_no_update ON opencg.usage_feedback;
CREATE TRIGGER usage_feedback_no_update
BEFORE UPDATE OR DELETE ON opencg.usage_feedback
FOR EACH ROW EXECUTE FUNCTION opencg.usage_feedback_immutable();

CREATE TABLE IF NOT EXISTS opencg.usage_score (
  tenant      TEXT NOT NULL,
  entity_id   UUID NOT NULL,
  score       REAL NOT NULL CHECK (score >= 0 AND score <= 1),
  raters      INTEGER NOT NULL,
  computed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant, entity_id)
);

GRANT SELECT, INSERT ON opencg.usage_feedback TO CURRENT_USER;
GRANT USAGE, SELECT ON SEQUENCE opencg.usage_feedback_id_seq TO CURRENT_USER;
REVOKE UPDATE, DELETE ON opencg.usage_feedback FROM CURRENT_USER;
GRANT SELECT, INSERT, UPDATE, DELETE ON opencg.usage_score TO CURRENT_USER;
