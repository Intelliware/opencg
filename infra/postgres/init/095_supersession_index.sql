-- Supersession lookup index (add-supersession-aware-retrieval, design D8).
--
-- Retrieval finds the live documents that supersede a candidate's document by
-- JSONB containment on document rows' metadata (`doc_id`, `supersedes`). This
-- partial index serves both lookups. It only affects speed, so /readyz doesn't
-- require it. Safe to re-run: `make db-apply SQL=095_supersession_index.sql`.

CREATE INDEX IF NOT EXISTS entity_document_metadata_ix
  ON opencg.entity USING gin (metadata jsonb_path_ops)
  WHERE parent_entity_id IS NULL;
