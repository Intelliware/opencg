-- Tenant keys (add-multi-tenancy, design D6): the database backstop for writes.
--
--   (tenant, id) unique indexes   the targets of the composite foreign keys
--   tenant column                 on relationship_evidence and entity_graph_state,
--                                 backfilled from their edge and entity
--   composite foreign keys        a child row can only point at a parent in the
--                                 same tenant (cross-tenant inserts raise 23503)
--
-- The single-column foreign keys stay. Audit tables get no keys: audit rows must
-- outlive the rows they mention. Foreign keys constrain writes, not reads; reads
-- stay scoped by the application's WHERE tenant = $1.
--
-- RE-RUNNABLE. Init scripts only run when the Postgres volume is created, so on
-- an existing volume apply this file with
--   make db-apply SQL=170_tenant_keys.sql
-- Each key is added NOT VALID, then validated. VALIDATE takes a SHARE UPDATE
-- EXCLUSIVE lock (reads and writes continue) and scans the child table: run it
-- in a quiet period on a large catalogue. If validation fails, the script stops
-- and the error names the constraint; docs/OPERATIONS.md has the query that
-- finds the offending rows.

BEGIN;

-- ---------------------------------------------------------------------------
-- 1. Unique keys, the targets of the composite foreign keys.
-- ---------------------------------------------------------------------------

CREATE UNIQUE INDEX IF NOT EXISTS entity_tenant_id_uq
  ON opencg.entity (tenant, entity_id);
CREATE UNIQUE INDEX IF NOT EXISTS concept_tenant_id_uq
  ON opencg.concept (tenant, concept_id);
CREATE UNIQUE INDEX IF NOT EXISTS relationship_edge_tenant_id_uq
  ON opencg.relationship_edge (tenant, edge_id);

-- ---------------------------------------------------------------------------
-- 2. The tenant column on the two child tables that lacked one, backfilled from
--    the parent row, then NOT NULL. Writers pass it (an INSERT without it fails).
-- ---------------------------------------------------------------------------

ALTER TABLE opencg.relationship_evidence ADD COLUMN IF NOT EXISTS tenant TEXT;
ALTER TABLE opencg.entity_graph_state    ADD COLUMN IF NOT EXISTS tenant TEXT;

UPDATE opencg.relationship_evidence ev
SET tenant = ed.tenant
FROM opencg.relationship_edge ed
WHERE ed.edge_id = ev.edge_id AND ev.tenant IS NULL;

UPDATE opencg.entity_graph_state s
SET tenant = e.tenant
FROM opencg.entity e
WHERE e.entity_id = s.entity_id AND s.tenant IS NULL;

ALTER TABLE opencg.relationship_evidence ALTER COLUMN tenant SET NOT NULL;
ALTER TABLE opencg.entity_graph_state    ALTER COLUMN tenant SET NOT NULL;

CREATE INDEX IF NOT EXISTS relationship_evidence_tenant_edge_ix
  ON opencg.relationship_evidence (tenant, edge_id);

COMMIT;

-- A second transaction: ALTER TABLE refuses a table with pending trigger events
-- from the backfill's UPDATEs in the same transaction.
BEGIN;

-- ---------------------------------------------------------------------------
-- 3. Composite foreign keys: NOT VALID (new writes are checked at once), then
--    VALIDATE. Skipped when a constraint of that name exists on the table.
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION pg_temp.add_tenant_fk(tbl regclass, cname text, ddl text)
RETURNS void LANGUAGE plpgsql AS $fn$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conrelid = tbl AND conname = cname
  ) THEN
    EXECUTE format('ALTER TABLE %s ADD CONSTRAINT %I %s NOT VALID', tbl, cname, ddl);
  END IF;
  EXECUTE format('ALTER TABLE %s VALIDATE CONSTRAINT %I', tbl, cname);
END
$fn$;

-- entity.parent_entity_id cascades today; so does the composite key.
SELECT pg_temp.add_tenant_fk('opencg.entity', 'entity_tenant_parent_fk',
  'FOREIGN KEY (tenant, parent_entity_id) REFERENCES opencg.entity (tenant, entity_id) ON DELETE CASCADE');

-- A composite SET NULL would null the NOT NULL tenant column too, so it names the
-- one column to clear (PostgreSQL 15+). MATCH SIMPLE lets a NULL source through.
SELECT pg_temp.add_tenant_fk('opencg.concept', 'concept_tenant_source_entity_fk',
  'FOREIGN KEY (tenant, source_entity_id) REFERENCES opencg.entity (tenant, entity_id) ON DELETE SET NULL (source_entity_id)');

SELECT pg_temp.add_tenant_fk('opencg.relationship_edge', 'relationship_edge_tenant_from_fk',
  'FOREIGN KEY (tenant, from_concept_id) REFERENCES opencg.concept (tenant, concept_id)');
SELECT pg_temp.add_tenant_fk('opencg.relationship_edge', 'relationship_edge_tenant_to_fk',
  'FOREIGN KEY (tenant, to_concept_id) REFERENCES opencg.concept (tenant, concept_id)');

SELECT pg_temp.add_tenant_fk('opencg.concept_source', 'concept_source_tenant_concept_fk',
  'FOREIGN KEY (tenant, concept_id) REFERENCES opencg.concept (tenant, concept_id) ON DELETE CASCADE');
SELECT pg_temp.add_tenant_fk('opencg.concept_source', 'concept_source_tenant_entity_fk',
  'FOREIGN KEY (tenant, entity_id) REFERENCES opencg.entity (tenant, entity_id)');

SELECT pg_temp.add_tenant_fk('opencg.relationship_evidence', 'relationship_evidence_tenant_edge_fk',
  'FOREIGN KEY (tenant, edge_id) REFERENCES opencg.relationship_edge (tenant, edge_id) ON DELETE CASCADE');
SELECT pg_temp.add_tenant_fk('opencg.relationship_evidence', 'relationship_evidence_tenant_entity_fk',
  'FOREIGN KEY (tenant, entity_id) REFERENCES opencg.entity (tenant, entity_id)');

SELECT pg_temp.add_tenant_fk('opencg.entity_graph_state', 'entity_graph_state_tenant_entity_fk',
  'FOREIGN KEY (tenant, entity_id) REFERENCES opencg.entity (tenant, entity_id)');

DROP FUNCTION pg_temp.add_tenant_fk(regclass, text, text);

COMMIT;
