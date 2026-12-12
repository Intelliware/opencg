-- Entity filter for audit search (add-audit-search, design D7).
--
-- GET /audit/search?entity_id= finds retrievals whose candidates include an
-- entity with `candidate_ids @> ARRAY[$n::uuid]`, which a GIN index serves.
-- Built on the partitioned parent, so Postgres creates it on every partition.
-- An index changes no row, so the audit_log immutability trigger is unaffected.
--
-- RE-RUNNABLE. Init scripts only run when the Postgres volume is created, so on
-- an existing volume apply this file with
--   make db-apply SQL=115_audit_search.sql
-- Search works without it, only more slowly for the entity filter.

CREATE INDEX IF NOT EXISTS audit_log_candidate_ids_ix
  ON opencg.audit_log USING gin (candidate_ids);
