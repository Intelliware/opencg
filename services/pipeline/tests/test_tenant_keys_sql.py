"""Static checks of infra/postgres/init/170_tenant_keys.sql (design D6).

The script cannot run without Postgres here; `make db-apply SQL=170_tenant_keys.sql`
does that. These tests pin its shape: the keys, the guards that make it re-runnable
and the validation step.
"""

from __future__ import annotations

import re
from pathlib import Path

SQL = (
    Path(__file__).resolve().parents[3] / "infra" / "postgres" / "init" / "170_tenant_keys.sql"
).read_text()

FKS = {
    "entity_tenant_parent_fk": "(tenant, parent_entity_id) REFERENCES opencg.entity (tenant, entity_id)",
    "concept_tenant_source_entity_fk": "(tenant, source_entity_id) REFERENCES opencg.entity (tenant, entity_id) ON DELETE SET NULL (source_entity_id)",
    "relationship_edge_tenant_from_fk": "(tenant, from_concept_id) REFERENCES opencg.concept (tenant, concept_id)",
    "relationship_edge_tenant_to_fk": "(tenant, to_concept_id) REFERENCES opencg.concept (tenant, concept_id)",
    "concept_source_tenant_concept_fk": "(tenant, concept_id) REFERENCES opencg.concept (tenant, concept_id)",
    "concept_source_tenant_entity_fk": "(tenant, entity_id) REFERENCES opencg.entity (tenant, entity_id)",
    "relationship_evidence_tenant_edge_fk": "(tenant, edge_id) REFERENCES opencg.relationship_edge (tenant, edge_id)",
    "relationship_evidence_tenant_entity_fk": "(tenant, entity_id) REFERENCES opencg.entity (tenant, entity_id)",
    "entity_graph_state_tenant_entity_fk": "(tenant, entity_id) REFERENCES opencg.entity (tenant, entity_id)",
}


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def test_every_composite_key_in_the_design_is_added():
    flat = _squash(SQL)
    for name, body in FKS.items():
        assert f"'{name}'" in flat, name
        assert f"FOREIGN KEY {body}" in flat, name


def test_unique_keys_back_the_foreign_keys():
    for table, cols in (
        ("entity", "tenant, entity_id"),
        ("concept", "tenant, concept_id"),
        ("relationship_edge", "tenant, edge_id"),
    ):
        assert re.search(
            rf"CREATE UNIQUE INDEX IF NOT EXISTS \w+\s+ON opencg\.{table} \({cols}\)", SQL
        )


def test_script_is_rerunnable_and_validates_each_key():
    assert "NOT VALID" in SQL and "VALIDATE CONSTRAINT" in SQL
    assert "IF NOT EXISTS (" in SQL and "pg_constraint" in SQL
    for table in ("relationship_evidence", "entity_graph_state"):
        assert f"ALTER TABLE opencg.{table}" in SQL
    assert SQL.count("ADD COLUMN IF NOT EXISTS tenant") == 2
    # Backfill from the parent, then NOT NULL, before any key is added.
    assert (
        SQL.index("SET tenant = ed.tenant")
        < SQL.index("SET NOT NULL")
        < SQL.index("add_tenant_fk(")
    )


def test_audit_tables_get_no_keys():
    assert "audit_log" not in SQL.replace("audit tables", "")
