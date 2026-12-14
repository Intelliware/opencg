-- Domain ontology (add-domain-ontology): concept kinds, lineage and typed links.
--
--   concept_kind            what kind of thing a concept is, with a parent kind,
--                           an origin and a candidate/confirmed/tombstoned state
--   kind_label              a kind's name, aliases and definition, each with the
--                           lineage row (and so the chunks) it came from
--   graph_provenance        append-only lineage, one row per activity on one
--                           concept, kind, kind label, edge or link (PROV-O)
--   graph_provenance_input  what each lineage row was derived from: a snapshot of
--                           a catalogue entity, or another graph element
--   concept_link_vocab      link types (implemented_by, documented_in, ...)
--   concept_link            a concept's link to a catalogue entity or an IRI
--   concept_link_evidence   the chunks behind an automatic link
--   concept.kind_id / kind_provenance_id / iri, relationship_evidence.role
--
-- Reads show a model-written label or kind assignment only to callers entitled
-- to every entity its lineage row cites (design D14), and a lineage row only
-- when every entity and element it references is visible (D17).
--
-- RE-RUNNABLE. Init scripts only run when the Postgres volume is created, so on
-- an existing volume apply this file with
--   make db-apply SQL=100_ontology.sql
-- then run `induce-kinds` and `classify-concepts` to give existing content kinds
-- (docs/OPERATIONS.md).

BEGIN;

-- ---------------------------------------------------------------------------
-- Lineage (D7, D16). Created first: labels and assignments point at it.
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS opencg.graph_provenance (
  provenance_id BIGSERIAL PRIMARY KEY,
  tenant        TEXT NOT NULL,
  target_kind   TEXT NOT NULL
                CHECK (target_kind IN ('concept','kind','kind_label','edge','link')),
  target_id     TEXT NOT NULL,
  activity      TEXT NOT NULL CHECK (activity IN (
                  'extraction','code_extraction','kind_induction','classification',
                  'name_match','merge','edit','backfill')),
  activity_id   UUID NOT NULL,
  agent         TEXT NOT NULL,
  detail        JSONB NOT NULL DEFAULT '{}'::jsonb,
  at            TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS graph_provenance_target_ix
  ON opencg.graph_provenance (tenant, target_kind, target_id, at DESC);
CREATE INDEX IF NOT EXISTS graph_provenance_activity_ix
  ON opencg.graph_provenance (activity_id);

-- No foreign key on entity_id, so lineage outlives a purged entity; the snapshot
-- columns keep the revision the element was derived from (D16).
CREATE TABLE IF NOT EXISTS opencg.graph_provenance_input (
  input_id         BIGSERIAL PRIMARY KEY,
  provenance_id    BIGINT NOT NULL REFERENCES opencg.graph_provenance(provenance_id),
  role             TEXT NOT NULL DEFAULT 'derived_from' CHECK (role IN ('derived_from','used')),
  entity_id        UUID,
  source           TEXT,
  source_uri       TEXT,
  source_revision  TEXT,
  content_hash     TEXT,
  classification   TEXT,
  title            TEXT,
  parent_entity_id UUID,
  element_kind     TEXT CHECK (element_kind IN ('concept','kind','kind_label','edge','link')),
  element_id       TEXT,
  CHECK ((entity_id IS NULL) <> (element_kind IS NULL)),
  CHECK ((element_kind IS NULL) = (element_id IS NULL))
);

CREATE INDEX IF NOT EXISTS graph_provenance_input_row_ix
  ON opencg.graph_provenance_input (provenance_id);
CREATE INDEX IF NOT EXISTS graph_provenance_input_entity_ix
  ON opencg.graph_provenance_input (entity_id) WHERE entity_id IS NOT NULL;

CREATE OR REPLACE FUNCTION opencg.graph_provenance_immutable()
RETURNS TRIGGER AS $$
BEGIN
  -- Called for UPDATE, DELETE (row) and TRUNCATE (statement).
  RAISE EXCEPTION '%: % forbidden', TG_TABLE_NAME, TG_OP;
END;
$$ LANGUAGE plpgsql;

DO $$
DECLARE
  t TEXT;
BEGIN
  FOREACH t IN ARRAY ARRAY['graph_provenance', 'graph_provenance_input'] LOOP
    IF NOT EXISTS (
      SELECT 1 FROM pg_trigger
      WHERE tgname = t || '_no_modify' AND tgrelid = ('opencg.' || t)::regclass
    ) THEN
      EXECUTE format(
        'CREATE TRIGGER %I BEFORE UPDATE OR DELETE ON opencg.%I '
        'FOR EACH ROW EXECUTE FUNCTION opencg.graph_provenance_immutable()',
        t || '_no_modify', t);
    END IF;
    IF NOT EXISTS (
      SELECT 1 FROM pg_trigger
      WHERE tgname = t || '_no_truncate' AND tgrelid = ('opencg.' || t)::regclass
    ) THEN
      EXECUTE format(
        'CREATE TRIGGER %I BEFORE TRUNCATE ON opencg.%I '
        'FOR EACH STATEMENT EXECUTE FUNCTION opencg.graph_provenance_immutable()',
        t || '_no_truncate', t);
    END IF;
  END LOOP;
END
$$;

-- ---------------------------------------------------------------------------
-- Kinds and their labels (D1, D14, D15)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS opencg.concept_kind (
  kind_id        UUID PRIMARY KEY,
  tenant         TEXT NOT NULL,
  -- From the kind's current name; unique among a tenant's live kinds.
  dedupe_key     TEXT NOT NULL,
  parent_kind_id UUID REFERENCES opencg.concept_kind(kind_id),
  iri            TEXT,
  origin         TEXT NOT NULL CHECK (origin IN ('induced','code','manual','imported')),
  state          TEXT NOT NULL DEFAULT 'candidate'
                 CHECK (state IN ('candidate','confirmed','tombstoned')),
  -- Internal: steers consolidation and the per-chunk subset; never returned.
  kind_embedding REAL[],
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  tombstoned_at  TIMESTAMPTZ
);

CREATE UNIQUE INDEX IF NOT EXISTS concept_kind_dedupe_uq
  ON opencg.concept_kind (tenant, dedupe_key) WHERE state <> 'tombstoned';
CREATE INDEX IF NOT EXISTS concept_kind_state_ix ON opencg.concept_kind (tenant, state);

CREATE TABLE IF NOT EXISTS opencg.kind_label (
  label_id      UUID PRIMARY KEY,
  tenant        TEXT NOT NULL,
  kind_id       UUID NOT NULL REFERENCES opencg.concept_kind(kind_id),
  field         TEXT NOT NULL CHECK (field IN ('name','alias','definition')),
  value         TEXT NOT NULL,
  dedupe_key    TEXT,
  state         TEXT NOT NULL DEFAULT 'candidate'
                CHECK (state IN ('candidate','confirmed','rejected')),
  origin        TEXT NOT NULL CHECK (origin IN ('induced','code','manual','imported')),
  -- The lineage row that produced the label; null for code and manual labels.
  provenance_id BIGINT REFERENCES opencg.graph_provenance(provenance_id),
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- One live name and at most one live definition per kind.
CREATE UNIQUE INDEX IF NOT EXISTS kind_label_single_uq
  ON opencg.kind_label (kind_id, field)
  WHERE field IN ('name','definition') AND state <> 'rejected';
CREATE INDEX IF NOT EXISTS kind_label_kind_ix ON opencg.kind_label (kind_id);
CREATE INDEX IF NOT EXISTS kind_label_dedupe_ix
  ON opencg.kind_label (tenant, dedupe_key) WHERE dedupe_key IS NOT NULL;

ALTER TABLE opencg.concept ADD COLUMN IF NOT EXISTS kind_id UUID
  REFERENCES opencg.concept_kind(kind_id);
ALTER TABLE opencg.concept ADD COLUMN IF NOT EXISTS kind_provenance_id BIGINT
  REFERENCES opencg.graph_provenance(provenance_id);
ALTER TABLE opencg.concept ADD COLUMN IF NOT EXISTS iri TEXT;
CREATE INDEX IF NOT EXISTS concept_kind_ix ON opencg.concept (tenant, kind_id);

-- Built-in code kinds (D2), seeded for the default tenant; the code writer
-- creates them for any other tenant on first use.
INSERT INTO opencg.concept_kind (kind_id, tenant, dedupe_key, origin, state)
VALUES ('6e3a4d1e-0000-0000-0000-0000000000c0', 'default', 'code', 'code', 'confirmed')
ON CONFLICT DO NOTHING;
INSERT INTO opencg.concept_kind (kind_id, tenant, dedupe_key, parent_kind_id, origin, state)
VALUES
  ('6e3a4d1e-0000-0000-0000-0000000000c1', 'default', 'module',
   '6e3a4d1e-0000-0000-0000-0000000000c0', 'code', 'confirmed'),
  ('6e3a4d1e-0000-0000-0000-0000000000c2', 'default', 'class',
   '6e3a4d1e-0000-0000-0000-0000000000c0', 'code', 'confirmed'),
  ('6e3a4d1e-0000-0000-0000-0000000000c3', 'default', 'function',
   '6e3a4d1e-0000-0000-0000-0000000000c0', 'code', 'confirmed'),
  ('6e3a4d1e-0000-0000-0000-0000000000c4', 'default', 'method',
   '6e3a4d1e-0000-0000-0000-0000000000c0', 'code', 'confirmed')
ON CONFLICT DO NOTHING;
INSERT INTO opencg.kind_label (label_id, tenant, kind_id, field, value, dedupe_key, state, origin)
VALUES
  ('6e3a4d1e-0000-0000-0000-0000000000d0', 'default', '6e3a4d1e-0000-0000-0000-0000000000c0',
   'name', 'Code', 'code', 'confirmed', 'code'),
  ('6e3a4d1e-0000-0000-0000-0000000000d1', 'default', '6e3a4d1e-0000-0000-0000-0000000000c1',
   'name', 'Module', 'module', 'confirmed', 'code'),
  ('6e3a4d1e-0000-0000-0000-0000000000d2', 'default', '6e3a4d1e-0000-0000-0000-0000000000c2',
   'name', 'Class', 'class', 'confirmed', 'code'),
  ('6e3a4d1e-0000-0000-0000-0000000000d3', 'default', '6e3a4d1e-0000-0000-0000-0000000000c3',
   'name', 'Function', 'function', 'confirmed', 'code'),
  ('6e3a4d1e-0000-0000-0000-0000000000d4', 'default', '6e3a4d1e-0000-0000-0000-0000000000c4',
   'name', 'Method', 'method', 'confirmed', 'code'),
  ('6e3a4d1e-0000-0000-0000-0000000000e0', 'default', '6e3a4d1e-0000-0000-0000-0000000000c0',
   'definition', 'A construct found in source code by the code-graph extractor.', NULL,
   'confirmed', 'code'),
  ('6e3a4d1e-0000-0000-0000-0000000000e1', 'default', '6e3a4d1e-0000-0000-0000-0000000000c1',
   'definition', 'A source file or module.', NULL, 'confirmed', 'code'),
  ('6e3a4d1e-0000-0000-0000-0000000000e2', 'default', '6e3a4d1e-0000-0000-0000-0000000000c2',
   'definition', 'A class or type declared in source code.', NULL, 'confirmed', 'code'),
  ('6e3a4d1e-0000-0000-0000-0000000000e3', 'default', '6e3a4d1e-0000-0000-0000-0000000000c3',
   'definition', 'A free function declared in source code.', NULL, 'confirmed', 'code'),
  ('6e3a4d1e-0000-0000-0000-0000000000e4', 'default', '6e3a4d1e-0000-0000-0000-0000000000c4',
   'definition', 'A method declared on a class.', NULL, 'confirmed', 'code')
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------------------
-- Links (D9) and name-match evidence roles (D18)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS opencg.concept_link_vocab (
  name          TEXT PRIMARY KEY,
  description   TEXT NOT NULL,
  deprecated_at TIMESTAMPTZ,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

INSERT INTO opencg.concept_link_vocab (name, description) VALUES
  ('implemented_by', 'The concept is implemented by the target (code, a service)'),
  ('documented_in',  'The target documents the concept'),
  ('defined_in',     'The target holds the concept''s authoritative definition'),
  ('owned_by',       'The target (a team, a service owner) owns the concept'),
  ('mentioned_in',   'The target mentions the concept')
ON CONFLICT (name) DO NOTHING;

CREATE TABLE IF NOT EXISTS opencg.concept_link (
  link_id       UUID PRIMARY KEY,
  tenant        TEXT NOT NULL,
  concept_id    UUID NOT NULL REFERENCES opencg.concept(concept_id),
  link_type     TEXT NOT NULL REFERENCES opencg.concept_link_vocab(name),
  entity_id     UUID REFERENCES opencg.entity(entity_id),
  target_iri    TEXT,
  label         TEXT,
  -- `manual` links have no evidence; `extraction` links are shown only with an
  -- entitled, current evidence row.
  origin        TEXT NOT NULL DEFAULT 'manual' CHECK (origin IN ('manual','extraction')),
  state         TEXT NOT NULL DEFAULT 'candidate'
                CHECK (state IN ('candidate','confirmed','tombstoned')),
  confidence    FLOAT,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  tombstoned_at TIMESTAMPTZ,
  CHECK ((entity_id IS NULL) <> (target_iri IS NULL))
);

CREATE UNIQUE INDEX IF NOT EXISTS concept_link_target_uq
  ON opencg.concept_link (tenant, concept_id, link_type, COALESCE(entity_id::text, target_iri));
CREATE INDEX IF NOT EXISTS concept_link_concept_ix ON opencg.concept_link (concept_id);
CREATE INDEX IF NOT EXISTS concept_link_entity_ix
  ON opencg.concept_link (entity_id) WHERE entity_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS opencg.concept_link_evidence (
  evidence_id           BIGSERIAL PRIMARY KEY,
  link_id               UUID NOT NULL REFERENCES opencg.concept_link(link_id) ON DELETE CASCADE,
  entity_id             UUID NOT NULL REFERENCES opencg.entity(entity_id),
  entity_content_hash   TEXT,
  entity_classification TEXT,
  created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (link_id, entity_id)
);

CREATE INDEX IF NOT EXISTS concept_link_evidence_entity_ix
  ON opencg.concept_link_evidence (entity_id);

INSERT INTO opencg.relationship_vocab (name, description, inverse, directed) VALUES
  ('implemented_by', 'Domain concept A is implemented by code symbol or service B', 'implements', TRUE),
  ('implements',     'Code symbol or service A implements domain concept B', 'implemented_by', TRUE),
  ('broader',        'Concept A is a narrower case of concept B (skos:broader)', 'narrower', TRUE),
  ('narrower',       'Concept A is a broader case of concept B (skos:narrower)', 'broader', TRUE)
ON CONFLICT (name) DO NOTHING;

ALTER TABLE opencg.relationship_evidence ADD COLUMN IF NOT EXISTS role TEXT;
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'relationship_evidence_role_check'
      AND conrelid = 'opencg.relationship_evidence'::regclass
  ) THEN
    ALTER TABLE opencg.relationship_evidence
      ADD CONSTRAINT relationship_evidence_role_check CHECK (role IN ('symbol','concept'));
  END IF;
END
$$;

-- AGE edge labels for the new relationship types.
LOAD 'age';
SET LOCAL search_path = ag_catalog, "$user", public;
DO $$
DECLARE
  v_name TEXT;
BEGIN
  FOREACH v_name IN ARRAY ARRAY['implemented_by', 'implements', 'broader', 'narrower'] LOOP
    IF NOT EXISTS (
      SELECT 1 FROM ag_catalog.ag_label
      WHERE name = v_name
        AND graph = (SELECT graphid FROM ag_catalog.ag_graph WHERE name = 'opencg')
    ) THEN
      PERFORM ag_catalog.create_elabel('opencg'::cstring, v_name::cstring);
    END IF;
  END LOOP;
END
$$;
SET LOCAL search_path = "$user", public;

-- ---------------------------------------------------------------------------
-- Graph audit: kinds and links (the existing trigger forbids row changes, not
-- constraint changes)
-- ---------------------------------------------------------------------------

ALTER TABLE opencg.graph_audit_log DROP CONSTRAINT IF EXISTS graph_audit_log_target_kind_check;
ALTER TABLE opencg.graph_audit_log ADD CONSTRAINT graph_audit_log_target_kind_check
  CHECK (target_kind IN ('concept','edge','vocab','kind','link'));

-- ---------------------------------------------------------------------------
-- Backfill (D2, D8). Each step skips what an earlier run already wrote.
-- ---------------------------------------------------------------------------

-- 1. One `backfill` row per concept, citing the entity it was first seen in, as
--    that entity stands now.
WITH src AS (
  SELECT c.tenant, c.concept_id, c.source_entity_id
  FROM opencg.concept c
  JOIN opencg.entity e ON e.entity_id = c.source_entity_id
  WHERE NOT EXISTS (
    SELECT 1 FROM opencg.graph_provenance p
    WHERE p.target_kind = 'concept' AND p.target_id = c.concept_id::text
      AND p.activity = 'backfill' AND p.detail ? 'source_entity_id'
  )
), ins AS (
  INSERT INTO opencg.graph_provenance (tenant, target_kind, target_id, activity, activity_id, agent, detail)
  SELECT tenant, 'concept', concept_id::text, 'backfill', gen_random_uuid(), 'migration:100_ontology',
         jsonb_build_object('source_entity_id', source_entity_id::text)
  FROM src
  RETURNING provenance_id, detail
)
INSERT INTO opencg.graph_provenance_input (
  provenance_id, entity_id, source, source_uri, source_revision, content_hash,
  classification, title, parent_entity_id
)
SELECT ins.provenance_id, e.entity_id, e.source, e.source_uri, e.source_revision, e.content_hash,
       e.classification, e.title, e.parent_entity_id
FROM ins
JOIN opencg.entity e ON e.entity_id = (ins.detail->>'source_entity_id')::uuid;

-- 2. One `backfill` row per relationship_evidence row, with its extractor as agent.
WITH src AS (
  SELECT edge.tenant, edge.edge_id, ev.evidence_id, ev.entity_id, ev.extractor_version
  FROM opencg.relationship_evidence ev
  JOIN opencg.relationship_edge edge ON edge.edge_id = ev.edge_id
  WHERE NOT EXISTS (
    SELECT 1 FROM opencg.graph_provenance p
    WHERE p.target_kind = 'edge' AND p.target_id = edge.edge_id::text
      AND p.activity = 'backfill' AND p.detail->>'evidence_id' = ev.evidence_id::text
  )
), ins AS (
  INSERT INTO opencg.graph_provenance (tenant, target_kind, target_id, activity, activity_id, agent, detail)
  SELECT tenant, 'edge', edge_id::text, 'backfill', gen_random_uuid(),
         'extractor:' || COALESCE(extractor_version, 'unknown'),
         jsonb_build_object('evidence_id', evidence_id::text, 'entity_id', entity_id::text)
  FROM src
  RETURNING provenance_id, detail
)
INSERT INTO opencg.graph_provenance_input (
  provenance_id, entity_id, source, source_uri, source_revision, content_hash,
  classification, title, parent_entity_id
)
SELECT ins.provenance_id, e.entity_id, e.source, e.source_uri, e.source_revision, e.content_hash,
       e.classification, e.title, e.parent_entity_id
FROM ins
JOIN opencg.entity e ON e.entity_id = (ins.detail->>'entity_id')::uuid;

-- 3. Code concepts get their built-in kind, with a `backfill` assignment row
--    citing the code file (D2). A node whose label looks like a file name is a
--    Module.
WITH code AS (
  SELECT c.tenant, c.concept_id, c.source_entity_id,
         CASE
           WHEN c.symbol_kind = 'method' THEN '6e3a4d1e-0000-0000-0000-0000000000c4'::uuid
           WHEN c.symbol_kind = 'function' THEN '6e3a4d1e-0000-0000-0000-0000000000c3'::uuid
           WHEN c.name ~ '\.[A-Za-z0-9]+$' THEN '6e3a4d1e-0000-0000-0000-0000000000c1'::uuid
           WHEN c.symbol_kind = 'class' THEN '6e3a4d1e-0000-0000-0000-0000000000c2'::uuid
           ELSE '6e3a4d1e-0000-0000-0000-0000000000c1'::uuid
         END AS kind_id
  FROM opencg.concept c
  JOIN opencg.entity e ON e.entity_id = c.source_entity_id
  WHERE c.tenant = 'default' AND c.symbol_id IS NOT NULL AND c.kind_id IS NULL
), ins AS (
  INSERT INTO opencg.graph_provenance (tenant, target_kind, target_id, activity, activity_id, agent, detail)
  SELECT tenant, 'concept', concept_id::text, 'backfill', gen_random_uuid(), 'migration:100_ontology',
         jsonb_build_object('kind_id', kind_id::text, 'entity_id', source_entity_id::text)
  FROM code
  RETURNING provenance_id, target_id, detail
), inputs AS (
  INSERT INTO opencg.graph_provenance_input (
    provenance_id, entity_id, source, source_uri, source_revision, content_hash,
    classification, title, parent_entity_id
  )
  SELECT ins.provenance_id, e.entity_id, e.source, e.source_uri, e.source_revision, e.content_hash,
         e.classification, e.title, e.parent_entity_id
  FROM ins
  JOIN opencg.entity e ON e.entity_id = (ins.detail->>'entity_id')::uuid
  RETURNING provenance_id
)
UPDATE opencg.concept c
SET kind_id = (ins.detail->>'kind_id')::uuid, kind_provenance_id = ins.provenance_id
FROM ins
WHERE c.concept_id = ins.target_id::uuid;

-- ---------------------------------------------------------------------------
-- Grants, in line with 090_grants.sql (the tables above are owned by the same
-- role, so this only matters if ownership is ever split)
-- ---------------------------------------------------------------------------

GRANT SELECT, INSERT, UPDATE ON opencg.concept_kind, opencg.kind_label,
  opencg.concept_link_vocab, opencg.concept_link, opencg.concept_link_evidence TO CURRENT_USER;
GRANT DELETE ON opencg.concept_link_evidence TO CURRENT_USER;
GRANT SELECT, INSERT ON opencg.graph_provenance, opencg.graph_provenance_input TO CURRENT_USER;
GRANT USAGE, SELECT ON opencg.graph_provenance_provenance_id_seq,
  opencg.graph_provenance_input_input_id_seq,
  opencg.concept_link_evidence_evidence_id_seq TO CURRENT_USER;

COMMIT;
