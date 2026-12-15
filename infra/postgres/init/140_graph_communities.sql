-- Graph communities (add-graph-communities, design D4 and D7).
--
-- One row per detection run, per community, per member and per summary. Every
-- row belongs to one run, so a summary only ever describes the membership it
-- was written for. A run becomes current in one transaction (design D4).
--
-- Idempotent and transactional. Existing stacks:
--   make db-apply SQL=140_graph_communities.sql

BEGIN;

CREATE TABLE IF NOT EXISTS opencg.community_run (
  run_id          UUID PRIMARY KEY,
  tenant          TEXT NOT NULL,
  status          TEXT NOT NULL CHECK (status IN ('running','succeeded','skipped','failed')),
  trigger         TEXT NOT NULL CHECK (trigger IN ('schedule','cli')),
  algorithm       TEXT NOT NULL,
  parameters      JSONB NOT NULL,
  fingerprint     TEXT,
  concept_count   INT,
  edge_count      INT,
  community_count INT,
  modularity      DOUBLE PRECISION,
  is_current      BOOLEAN NOT NULL DEFAULT false,
  error           TEXT,
  started_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  finished_at     TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS community_run_current_ix
  ON opencg.community_run (tenant) WHERE is_current;
CREATE INDEX IF NOT EXISTS community_run_tenant_started_ix
  ON opencg.community_run (tenant, started_at DESC);

CREATE TABLE IF NOT EXISTS opencg.community (
  run_id       UUID NOT NULL REFERENCES opencg.community_run(run_id) ON DELETE CASCADE,
  community_id UUID NOT NULL,
  tenant       TEXT NOT NULL,
  size         INT NOT NULL,
  PRIMARY KEY (run_id, community_id)
);

CREATE TABLE IF NOT EXISTS opencg.community_member (
  run_id       UUID NOT NULL,
  community_id UUID NOT NULL,
  concept_id   UUID NOT NULL REFERENCES opencg.concept(concept_id) ON DELETE CASCADE,
  PRIMARY KEY (run_id, concept_id),
  FOREIGN KEY (run_id, community_id)
    REFERENCES opencg.community(run_id, community_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS community_member_community_ix
  ON opencg.community_member (run_id, community_id);

CREATE TABLE IF NOT EXISTS opencg.community_summary (
  run_id            UUID NOT NULL,
  community_id      UUID NOT NULL,
  tenant            TEXT NOT NULL,
  summary           TEXT NOT NULL,
  input_fingerprint TEXT NOT NULL,
  -- Distinct entity rows in community_summary_source; a read whose loaded
  -- count differs treats the summary as gone (fail closed, design D7).
  source_count      INT NOT NULL CHECK (source_count > 0),
  model             TEXT NOT NULL,
  provider          TEXT NOT NULL,
  prompt_version    TEXT NOT NULL,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (run_id, community_id),
  FOREIGN KEY (run_id, community_id)
    REFERENCES opencg.community(run_id, community_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS opencg.community_summary_source (
  run_id                UUID NOT NULL,
  community_id          UUID NOT NULL,
  entity_id             UUID NOT NULL REFERENCES opencg.entity(entity_id) ON DELETE CASCADE,
  entity_content_hash   TEXT NOT NULL,
  entity_classification TEXT NOT NULL,
  PRIMARY KEY (run_id, community_id, entity_id),
  FOREIGN KEY (run_id, community_id)
    REFERENCES opencg.community_summary(run_id, community_id) ON DELETE CASCADE
);

COMMIT;
