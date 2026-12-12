-- Graph entitlement (add-graph-entitlement, design D1, D10, D11, D12).
--
--   concept_source      one row per concept and per entity that mentioned it,
--                       holding the name, description, aliases and code symbol
--                       that entity contributed, bound to the entity revision
--                       (content_hash + classification) it was extracted from
--   entity_graph_state  the revision each graph writer last recorded for an
--                       entity, also when extraction yielded nothing
--   concept.owner_*     text an owner set through PATCH /graph/concepts/{id}
--   relationship_evidence.entity_content_hash / entity_classification
--                       the evidence row's revision binding
--
-- A source or evidence row counts only while both binding columns still match
-- its entity. Graph routes build every concept and edge from the caller's
-- entitled, current rows; the merged concept columns are never returned.
--
-- RE-RUNNABLE. Init scripts only run when the Postgres volume is created, so on
-- an existing volume apply this file with
--   make db-apply SQL=085_concept_source.sql
-- then run `re-extract` and re-ingest code repositories to restore descriptions
-- and symbols (docs/OPERATIONS.md).

BEGIN;

CREATE TABLE IF NOT EXISTS opencg.concept_source (
  tenant                TEXT NOT NULL,
  concept_id            UUID NOT NULL REFERENCES opencg.concept(concept_id) ON DELETE CASCADE,
  entity_id             UUID NOT NULL REFERENCES opencg.entity(entity_id),
  name                  TEXT,
  description           TEXT,
  aliases               TEXT[] NOT NULL DEFAULT '{}',
  symbol_id             TEXT,
  symbol_kind           TEXT,
  extractor_version     TEXT,
  entity_content_hash   TEXT,
  entity_classification TEXT,
  first_seen_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_seen_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (concept_id, entity_id)
);

CREATE INDEX IF NOT EXISTS concept_source_entity_ix ON opencg.concept_source (entity_id);

CREATE TABLE IF NOT EXISTS opencg.entity_graph_state (
  entity_id         UUID PRIMARY KEY REFERENCES opencg.entity(entity_id),
  content_hash      TEXT,
  classification    TEXT,
  writer            TEXT NOT NULL,
  extractor_version TEXT,
  recorded_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE opencg.concept ADD COLUMN IF NOT EXISTS owner_name TEXT;
ALTER TABLE opencg.concept ADD COLUMN IF NOT EXISTS owner_description TEXT;
ALTER TABLE opencg.concept ADD COLUMN IF NOT EXISTS owner_aliases TEXT[] NOT NULL DEFAULT '{}';

ALTER TABLE opencg.relationship_evidence ADD COLUMN IF NOT EXISTS entity_content_hash TEXT;
ALTER TABLE opencg.relationship_evidence ADD COLUMN IF NOT EXISTS entity_classification TEXT;

-- ---------------------------------------------------------------------------
-- Backfill (D11). Merged text can't be attributed, so backfilled rows carry a
-- name at most. Entities a new writer has already recorded are left alone, so a
-- re-run never brings back a contribution that re-extraction removed.
-- ---------------------------------------------------------------------------

-- 1. The entity each concept was first seen in, under the stored name (the
--    writers set it on first sight). Bound only when the concept is no older
--    than the entity's last re-ingest.
INSERT INTO opencg.concept_source (
  tenant, concept_id, entity_id, name, entity_content_hash, entity_classification,
  first_seen_at, last_seen_at
)
SELECT c.tenant, c.concept_id, e.entity_id, c.name,
       CASE WHEN c.created_at >= e.updated_at THEN e.content_hash END,
       CASE WHEN c.created_at >= e.updated_at THEN e.classification END,
       c.created_at, c.created_at
FROM opencg.concept c
JOIN opencg.entity e ON e.entity_id = c.source_entity_id
WHERE NOT EXISTS (SELECT 1 FROM opencg.entity_graph_state s WHERE s.entity_id = e.entity_id)
ON CONFLICT (concept_id, entity_id) DO NOTHING;

-- 2. Each distinct evidence entity of each edge touching the concept. The name
--    is withheld for merge targets, whose stored name another concept's source
--    may never have used.
-- A merge writes the target's and the merged concepts' audit rows in one
-- transaction, so they share created_at and actor.
WITH merge_targets AS (
  SELECT DISTINCT target.target_id::uuid AS concept_id
  FROM opencg.graph_audit_log target
  WHERE target.target_kind = 'concept'
    AND (
      target.reason = 'concept merge target updated'
      OR (
        target.from_state IS NOT DISTINCT FROM target.to_state
        AND EXISTS (
          SELECT 1 FROM opencg.graph_audit_log merged
          WHERE merged.target_kind = 'concept'
            AND merged.created_at = target.created_at
            AND merged.actor = target.actor
            AND merged.target_id <> target.target_id
            AND merged.to_state = 'tombstoned'
        )
      )
    )
)
INSERT INTO opencg.concept_source (
  tenant, concept_id, entity_id, name, extractor_version,
  entity_content_hash, entity_classification, first_seen_at, last_seen_at
)
SELECT c.tenant, c.concept_id, e.entity_id,
       CASE WHEN mt.concept_id IS NULL THEN c.name END,
       (array_agg(ev.extractor_version ORDER BY ev.created_at DESC))[1],
       CASE WHEN max(ev.created_at) >= e.updated_at THEN e.content_hash END,
       CASE WHEN max(ev.created_at) >= e.updated_at THEN e.classification END,
       min(ev.created_at), max(ev.created_at)
FROM opencg.relationship_edge edge
JOIN opencg.relationship_evidence ev ON ev.edge_id = edge.edge_id
JOIN opencg.entity e ON e.entity_id = ev.entity_id
JOIN opencg.concept c ON c.concept_id IN (edge.from_concept_id, edge.to_concept_id)
LEFT JOIN merge_targets mt ON mt.concept_id = c.concept_id
WHERE NOT EXISTS (SELECT 1 FROM opencg.entity_graph_state s WHERE s.entity_id = e.entity_id)
GROUP BY c.tenant, c.concept_id, e.entity_id, e.updated_at, e.content_hash,
         e.classification, mt.concept_id
ON CONFLICT (concept_id, entity_id) DO NOTHING;

-- 3. Bind legacy evidence rows written at or after their entity's last re-ingest.
UPDATE opencg.relationship_evidence ev
SET entity_content_hash = e.content_hash,
    entity_classification = e.classification
FROM opencg.entity e
WHERE e.entity_id = ev.entity_id
  AND ev.entity_content_hash IS NULL
  AND ev.created_at >= e.updated_at
  AND NOT EXISTS (SELECT 1 FROM opencg.entity_graph_state s WHERE s.entity_id = e.entity_id);

COMMIT;
