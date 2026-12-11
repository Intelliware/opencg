"""Schema readiness (`/readyz` fails when a later init script was not applied)."""

from __future__ import annotations

import pytest
from opencg_pipeline.storage import schema

pytestmark = pytest.mark.asyncio


class _Conn:
    def __init__(self, columns: set[tuple[str, str]]) -> None:
        self._columns = columns
        self.calls: list[tuple[str, tuple]] = []

    async def fetch(self, sql: str, *args):
        self.calls.append((sql, args))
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
    ("document_link", "link_id"),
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
        "105_document_links.sql",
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


async def test_missing_document_link_names_its_script():
    """add-document-links: /readyz names 105_document_links.sql until it is applied."""
    missing = await schema.missing_schema(_Conn({c for c in FULL if c[0] != "document_link"}))
    assert missing == {"105_document_links.sql": ["opencg.document_link"]}


def test_document_links_script_is_idempotent_and_keeps_the_union():
    """105_document_links.sql (design D3): transactional, re-runnable, and its audit
    check keeps add-domain-ontology's kinds as well as `document_link`."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    sql = (root / "infra/postgres/init/105_document_links.sql").read_text()
    body = "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))
    assert body.strip().startswith("BEGIN;") and body.strip().endswith("COMMIT;")
    assert "CREATE TABLE IF NOT EXISTS opencg.document_link" in body
    assert body.count("CREATE INDEX IF NOT EXISTS") == 2
    assert "DROP CONSTRAINT IF EXISTS graph_audit_log_target_kind_check" in body
    check = re.search(
        r"ADD CONSTRAINT graph_audit_log_target_kind_check\s+CHECK \(target_kind IN \(([^)]*)\)\)",
        body,
    )
    assert check is not None
    kinds = {k.strip().strip("'") for k in check.group(1).split(",")}
    assert kinds == {"concept", "edge", "vocab", "kind", "link", "document_link"}
