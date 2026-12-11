"""Schema readiness (`/readyz` fails when a later init script was not applied)."""

from __future__ import annotations

import pytest
from opencg_pipeline.storage import schema

pytestmark = pytest.mark.asyncio


WIDENED = {
    "graph_provenance_activity_check": (
        "graph_provenance",
        "CHECK ((activity = ANY (ARRAY['extraction'::text, 'backfill'::text, 'import'::text])))",
    )
}


class _Conn:
    def __init__(
        self, columns: set[tuple[str, str]], checks: dict[str, tuple[str, str]] | None = None
    ) -> None:
        self._columns = columns
        self._checks = WIDENED if checks is None else checks
        self.calls: list[tuple[str, tuple]] = []

    async def fetch(self, sql: str, *args):
        self.calls.append((sql, args))
        if "pg_constraint" in sql:
            return [
                {"table_name": t, "conname": n, "definition": d}
                for n, (t, d) in self._checks.items()
                if n in args[0]
            ]
        return [
            {"table_schema": "opencg", "table_name": t, "column_name": c}
            for (t, c) in sorted(self._columns)
            if t in args[0]
        ]


FULL = {
    ("audit_log", "id"),
    ("audit_log", "estimated_cost_usd"),
    ("audit_log", "usage_by_provider"),
    ("audit_log", "auth_method"),
    ("access_audit_log", "id"),
    ("entity", "search_tsv"),
    ("concept_source", "concept_id"),
    ("entity_graph_state", "entity_id"),
    ("concept", "owner_name"),
    ("relationship_evidence", "entity_content_hash"),
    ("concept_kind", "kind_id"),
    ("kind_label", "label_id"),
    ("graph_provenance", "provenance_id"),
    ("graph_provenance_input", "input_id"),
    ("concept_link", "link_id"),
    ("concept_link_vocab", "name"),
    ("concept_link_evidence", "evidence_id"),
    ("concept", "kind_id"),
    ("concept", "kind_provenance_id"),
    ("relationship_evidence", "role"),
}


async def test_current_schema_is_ready():
    assert await schema.missing_schema(_Conn(FULL)) == {}


async def test_missing_auth_method_column_names_070():
    missing = await schema.missing_schema(_Conn(FULL - {("audit_log", "auth_method")}))
    assert missing == {"070_access_audit.sql": ["opencg.audit_log.auth_method"]}
    assert "make db-apply SQL=070_access_audit.sql" in schema.describe(missing)


async def test_missing_cost_columns_name_060():
    conn = _Conn(FULL - {("audit_log", "estimated_cost_usd"), ("audit_log", "usage_by_provider")})
    missing = await schema.missing_schema(conn)
    assert missing == {
        "060_audit_cost.sql": [
            "opencg.audit_log.estimated_cost_usd",
            "opencg.audit_log.usage_by_provider",
        ]
    }


async def test_missing_access_audit_table():
    missing = await schema.missing_schema(_Conn({c for c in FULL if c[0] != "access_audit_log"}))
    assert missing == {"070_access_audit.sql": ["opencg.access_audit_log"]}


async def test_pre_060_volume_names_both_scripts():
    missing = await schema.missing_schema(_Conn({("audit_log", "id")}))
    assert set(missing) == {
        "060_audit_cost.sql",
        "070_access_audit.sql",
        "080_retrieval_fts.sql",
        "085_concept_source.sql",
        "100_ontology.sql",
    }
    detail = schema.describe(missing)
    assert detail.index("060_audit_cost.sql") < detail.index("070_access_audit.sql")


async def test_missing_search_column_names_080():
    missing = await schema.missing_schema(_Conn(FULL - {("entity", "search_tsv")}))
    assert missing == {"080_retrieval_fts.sql": ["opencg.entity.search_tsv"]}
    assert "make db-apply SQL=080_retrieval_fts.sql" in schema.describe(missing)


async def test_pre_085_volume_names_the_graph_entitlement_script():
    graph = {
        ("concept_source", "concept_id"),
        ("entity_graph_state", "entity_id"),
        ("concept", "owner_name"),
        ("relationship_evidence", "entity_content_hash"),
    }
    missing = await schema.missing_schema(_Conn(FULL - graph))
    assert missing == {
        "085_concept_source.sql": [
            "opencg.concept_source",
            "opencg.entity_graph_state",
            "opencg.concept.owner_name",
            "opencg.relationship_evidence.entity_content_hash",
        ]
    }
    assert "make db-apply SQL=085_concept_source.sql" in schema.describe(missing)


async def test_missing_lineage_table_names_the_ontology_script():
    missing = await schema.missing_schema(_Conn(FULL - {("graph_provenance", "provenance_id")}))
    assert missing == {"100_ontology.sql": ["opencg.graph_provenance"]}
    detail = schema.describe(missing)
    assert "opencg.graph_provenance" in detail
    assert "make db-apply SQL=100_ontology.sql" in detail


async def test_an_unwidened_lineage_check_names_the_ossie_script():
    narrow = {
        "graph_provenance_activity_check": (
            "graph_provenance",
            "CHECK ((activity = ANY (ARRAY['extraction'::text, 'backfill'::text])))",
        )
    }
    missing = await schema.missing_schema(_Conn(FULL, narrow))
    assert missing == {"120_ossie_import.sql": ["opencg.graph_provenance_activity_check[import]"]}
    assert "make db-apply SQL=120_ossie_import.sql" in schema.describe(missing)


async def test_a_missing_lineage_check_names_the_ossie_script():
    missing = await schema.missing_schema(_Conn(FULL, {}))
    assert missing == {"120_ossie_import.sql": ["opencg.graph_provenance_activity_check[import]"]}


async def test_the_ossie_check_waits_for_the_ontology_script():
    conn = _Conn(FULL - {("graph_provenance", "provenance_id")}, {})
    missing = await schema.missing_schema(conn)
    assert set(missing) == {"100_ontology.sql"}
    assert not any("pg_constraint" in sql for sql, _ in conn.calls)


async def test_a_same_named_check_on_another_table_does_not_count():
    elsewhere = {
        "graph_provenance_activity_check": (
            "some_other_table",
            "CHECK ((activity = ANY (ARRAY['import'::text])))",
        )
    }
    missing = await schema.missing_schema(_Conn(FULL, elsewhere))
    assert missing == {"120_ossie_import.sql": ["opencg.graph_provenance_activity_check[import]"]}
