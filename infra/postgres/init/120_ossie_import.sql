-- Apache Ossie semantic-model import (add-ossie-import).
--
--   relationship_vocab  `references` (inverse `referenced_by`): a dataset holds
--                       a key into another, from an Ossie relationship
--   graph_provenance    the `import` activity
--   concept_link        the `import` origin, for each imported concept's
--                       `defined_in` link to the model's catalogue entity
--   concept_kind,       the `ossie` origin, for the built-in Semantic model,
--   kind_label          Semantic dataset, Semantic field and Semantic metric
--                       kinds the importer creates on first use
--
-- The importer stores each model as a catalogue entity (source `ossie`) and
-- cites it from every row it writes, so graph reads apply the model's
-- classification with no new rule (design D3).
--
-- RE-RUNNABLE. Init scripts only run when the Postgres volume is created, so on
-- an existing volume apply this file with
--   make db-apply SQL=120_ossie_import.sql
-- `/readyz` names this script while `graph_provenance_activity_check` doesn't
-- allow `import` (design D12).

BEGIN;

INSERT INTO opencg.relationship_vocab (name, description, inverse, directed) VALUES
  ('references', 'Dataset A holds a key that identifies a row of dataset B (an Ossie relationship)',
   'referenced_by', TRUE)
ON CONFLICT (name) DO NOTHING;

-- An admin may have created `references` through POST /graph/vocab before this
-- script ran. The importer relies on its direction, so a different definition
-- stops the script (and /readyz keeps naming it) instead of being used silently.
DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM opencg.relationship_vocab
    WHERE name = 'references'
      AND (inverse IS DISTINCT FROM 'referenced_by' OR directed IS DISTINCT FROM TRUE)
  ) THEN
    RAISE EXCEPTION 'relationship type "references" already exists with another inverse '
      'or direction; rename or remove it, then apply 120_ossie_import.sql again';
  END IF;
END
$$;

-- The existing triggers forbid row changes on the lineage tables, not
-- constraint changes.
ALTER TABLE opencg.graph_provenance DROP CONSTRAINT IF EXISTS graph_provenance_activity_check;
ALTER TABLE opencg.graph_provenance ADD CONSTRAINT graph_provenance_activity_check
  CHECK (activity IN (
    'extraction','code_extraction','kind_induction','classification',
    'name_match','merge','edit','backfill','import'));

ALTER TABLE opencg.concept_link DROP CONSTRAINT IF EXISTS concept_link_origin_check;
ALTER TABLE opencg.concept_link ADD CONSTRAINT concept_link_origin_check
  CHECK (origin IN ('manual','extraction','import'));

ALTER TABLE opencg.concept_kind DROP CONSTRAINT IF EXISTS concept_kind_origin_check;
ALTER TABLE opencg.concept_kind ADD CONSTRAINT concept_kind_origin_check
  CHECK (origin IN ('induced','code','manual','imported','ossie'));

ALTER TABLE opencg.kind_label DROP CONSTRAINT IF EXISTS kind_label_origin_check;
ALTER TABLE opencg.kind_label ADD CONSTRAINT kind_label_origin_check
  CHECK (origin IN ('induced','code','manual','imported','ossie'));

-- The AGE edge label for the new relationship type.
LOAD 'age';
SET LOCAL search_path = ag_catalog, "$user", public;
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM ag_catalog.ag_label
    WHERE name = 'references'
      AND graph = (SELECT graphid FROM ag_catalog.ag_graph WHERE name = 'opencg')
  ) THEN
    PERFORM ag_catalog.create_elabel('opencg'::cstring, 'references'::cstring);
  END IF;
END
$$;
SET LOCAL search_path = "$user", public;

COMMIT;
