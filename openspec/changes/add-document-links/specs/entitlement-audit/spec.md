## MODIFIED Requirements

### Requirement: Graph audit log

A new append-only table `opencg.graph_audit_log` SHALL capture every state transition on graph artifacts (`concept`, `edge`, `vocab`) and every addition or withdrawal of a declared document link (`document_link`). It MUST share the same immutability semantics as `opencg.audit_log`: a row-level trigger MUST forbid `DELETE` and forbid `UPDATE` on every column.

Required columns: `id BIGSERIAL`, `created_at TIMESTAMPTZ`, `actor TEXT`, `tenant TEXT`, `target_kind TEXT CHECK (target_kind IN ('concept','edge','vocab','kind','link','document_link'))`, `target_id TEXT`, `from_state TEXT`, `to_state TEXT`, `reason TEXT`, `before JSONB`, `after JSONB`. The `kind` and `link` values belong to `add-domain-ontology`.

#### Scenario: Update forbidden

- **WHEN** any code path attempts to `UPDATE` a row in `graph_audit_log`
- **THEN** the database raises an error and the operation fails

#### Scenario: Delete forbidden

- **WHEN** any code path attempts to `DELETE` a row in `graph_audit_log`
- **THEN** the database raises an error and the operation fails

#### Scenario: Every state transition writes a row

- **WHEN** an admin API endpoint changes a `state` on any graph artifact
- **THEN** a `graph_audit_log` row is written in the same transaction
- **AND** the row contains `before` and `after` JSONB snapshots of the affected artifact

#### Scenario: Document link changes write rows

- **WHEN** an ingest adds one declared document link and withdraws another
- **THEN** two `graph_audit_log` rows with `target_kind = "document_link"` are written in the link transaction
