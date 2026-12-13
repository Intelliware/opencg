-- Declared document links (add-document-links, design D3).
--
-- One row per link a Markdown document declares: a front-matter reference by
-- `id` (`refers_to`, `related_to`) or a relative Markdown link (`links_to`).
-- A row stores the reference, not the target's entity ID; reads resolve it
-- against live documents (design D5). A row counts only while
-- `source_content_hash` equals its declaring document's current
-- `content_hash` (design D4).
--
-- Idempotent and transactional. Existing stacks:
--   make db-apply SQL=105_document_links.sql
--
-- Apply init scripts in numeric order. This script widens
-- `graph_audit_log.target_kind` to include add-domain-ontology's `kind` and
-- `link` as well as `document_link`; if add-domain-ontology's
-- `100_ontology.sql` merges after this change, it must keep `document_link`
-- in its check too, or applying it after this script fails once
-- `document_link` audit rows exist.

BEGIN;

CREATE TABLE IF NOT EXISTS opencg.document_link (
  link_id             UUID PRIMARY KEY,
  tenant              TEXT NOT NULL,
  source_entity_id    UUID NOT NULL REFERENCES opencg.entity(entity_id) ON DELETE CASCADE,
  link_type           TEXT NOT NULL CHECK (link_type IN ('refers_to', 'related_to', 'links_to')),
  target_kind         TEXT NOT NULL CHECK (target_kind IN ('doc_id', 'uri')),
  target_ref          TEXT NOT NULL,
  declared_in         TEXT NOT NULL,
  source_revision     TEXT,
  source_content_hash TEXT NOT NULL,
  created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (source_entity_id, link_type, target_kind, target_ref)
);

CREATE INDEX IF NOT EXISTS document_link_target_ix
  ON opencg.document_link (tenant, target_kind, target_ref);

-- Resolving a `doc_id` reference: live document rows by front-matter `id`.
CREATE INDEX IF NOT EXISTS entity_doc_id_ix
  ON opencg.entity (tenant, (metadata->>'doc_id'))
  WHERE parent_entity_id IS NULL AND tombstoned_at IS NULL
    AND (metadata->>'doc_id') IS NOT NULL;

GRANT SELECT, INSERT, UPDATE, DELETE ON opencg.document_link TO CURRENT_USER;

-- Link additions and withdrawals are audited (design D4). The inline check
-- from 050_graph_audit.sql is named graph_audit_log_target_kind_check.
ALTER TABLE opencg.graph_audit_log DROP CONSTRAINT IF EXISTS graph_audit_log_target_kind_check;
ALTER TABLE opencg.graph_audit_log ADD CONSTRAINT graph_audit_log_target_kind_check
  CHECK (target_kind IN ('concept', 'edge', 'vocab', 'kind', 'link', 'document_link'));

COMMIT;
