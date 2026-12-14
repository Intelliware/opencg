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
    ("community_run", "run_id"),
    ("community_member", "run_id"),
    ("community_summary_source", "run_id"),
    ("audit_log", "id"),
    ("audit_log", "estimated_cost_usd"),
    ("audit_log", "usage_by_provider"),
    ("audit_log", "auth_method"),
    ("audit_log", "fragment_provenance"),
    ("access_audit_log", "id"),
    ("entity", "search_tsv"),
    ("context_text", "text_sha256"),
    ("audit_replay_log", "id"),
    ("concept_source", "concept_id"),
    ("entity_graph_state", "entity_id"),
    ("concept", "owner_name"),
    ("relationship_evidence", "entity_content_hash"),
    ("entity", "description"),
    ("entity_edit_log", "edit_id"),
    ("entity", "understanding"),
    ("understanding_rating", "rating_id"),
    ("connector_state", "tenant"),
    ("ingestion_run", "run_id"),
    ("document_link", "link_id"),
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
    ("enrichment_job_state", "tenant"),
    ("enrichment_schedule", "tenant"),
    ("usage_feedback", "id"),
    ("usage_score", "tenant"),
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
        "118_audit_replay.sql",
        "085_concept_source.sql",
        "096_entity_description.sql",
        "097_document_understanding.sql",
        "110_connector_state.sql",
        "105_document_links.sql",
        "100_ontology.sql",
        "125_ingestion_runs.sql",
        "150_enrichment.sql",
        "160_usage_feedback.sql",
        "140_graph_communities.sql",
    }
    detail = schema.describe(missing)
    assert detail.index("060_audit_cost.sql") < detail.index("070_access_audit.sql")


async def test_missing_search_column_names_080():
    missing = await schema.missing_schema(_Conn(FULL - {("entity", "search_tsv")}))
    assert missing == {"080_retrieval_fts.sql": ["opencg.entity.search_tsv"]}
    assert "make db-apply SQL=080_retrieval_fts.sql" in schema.describe(missing)


async def test_missing_replay_provenance_names_118():
    missing = await schema.missing_schema(_Conn(FULL - {("audit_log", "fragment_provenance")}))
    assert missing == {"118_audit_replay.sql": ["opencg.audit_log.fragment_provenance"]}


async def test_missing_replay_tables_name_118():
    missing = await schema.missing_schema(_Conn({c for c in FULL if c[0] != "context_text"}))
    assert missing == {"118_audit_replay.sql": ["opencg.context_text"]}
    assert "make db-apply SQL=118_audit_replay.sql" in schema.describe(missing)

    missing_both = await schema.missing_schema(
        _Conn({c for c in FULL if c[0] not in ("context_text", "audit_replay_log")})
    )
    assert missing_both == {
        "118_audit_replay.sql": ["opencg.context_text", "opencg.audit_replay_log"]
    }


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


async def test_missing_description_column_names_096():
    missing = await schema.missing_schema(_Conn(FULL - {("entity", "description")}))
    assert missing == {"096_entity_description.sql": ["opencg.entity.description"]}
    assert "make db-apply SQL=096_entity_description.sql" in schema.describe(missing)


async def test_missing_edit_log_names_096():
    missing = await schema.missing_schema(_Conn({c for c in FULL if c[0] != "entity_edit_log"}))
    assert missing == {"096_entity_description.sql": ["opencg.entity_edit_log"]}


def test_096_script_is_rerunnable_and_edit_log_append_only():
    """Static checks on the script; the live UPDATE/DELETE refusal is in the smoke suite."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    sql = (root / "infra/postgres/init/096_entity_description.sql").read_text()
    assert "ADD COLUMN IF NOT EXISTS description TEXT;" in sql
    assert "CREATE TABLE IF NOT EXISTS opencg.entity_edit_log" in sql
    assert "BEFORE UPDATE OR DELETE ON opencg.entity_edit_log" in sql
    assert "BEFORE TRUNCATE ON opencg.entity_edit_log" in sql
    assert "IF NOT EXISTS" in sql.split("CREATE TRIGGER entity_edit_log_no_modify")[0]


async def test_missing_understanding_column_names_097():
    missing = await schema.missing_schema(_Conn(FULL - {("entity", "understanding")}))
    assert missing == {"097_document_understanding.sql": ["opencg.entity.understanding"]}
    assert "make db-apply SQL=097_document_understanding.sql" in schema.describe(missing)


async def test_missing_rating_table_names_097():
    missing = await schema.missing_schema(
        _Conn({c for c in FULL if c[0] != "understanding_rating"})
    )
    assert missing == {"097_document_understanding.sql": ["opencg.understanding_rating"]}


def test_097_script_is_rerunnable_and_ratings_append_only():
    """Static checks on the script; the live refusals are in the smoke suite."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    sql = (root / "infra/postgres/init/097_document_understanding.sql").read_text()
    for column in (
        "understanding TEXT",
        "understanding_meta JSONB",
        "quality_score NUMERIC(3,2)",
        "quality_rating_count INTEGER NOT NULL DEFAULT 0",
    ):
        assert f"ADD COLUMN IF NOT EXISTS {column}" in sql
    assert "CREATE TABLE IF NOT EXISTS opencg.understanding_rating" in sql
    assert "CHECK (score BETWEEN 1 AND 5)" in sql
    assert "char_length(comment) <= 500" in sql
    assert "BEFORE UPDATE OR DELETE ON opencg.understanding_rating" in sql
    assert "BEFORE TRUNCATE ON opencg.understanding_rating" in sql
    assert "CREATE INDEX IF NOT EXISTS entity_quality_ix" in sql
    assert "IF NOT EXISTS" in sql.split("CREATE TRIGGER understanding_rating_no_modify")[0]


async def test_missing_connector_state_table_names_110():
    missing = await schema.missing_schema(_Conn({c for c in FULL if c[0] != "connector_state"}))
    assert missing == {"110_connector_state.sql": ["opencg.connector_state"]}
    assert "make db-apply SQL=110_connector_state.sql" in schema.describe(missing)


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


async def test_missing_ingestion_run_table_names_125():
    missing = await schema.missing_schema(_Conn({c for c in FULL if c[0] != "ingestion_run"}))
    assert missing == {"125_ingestion_runs.sql": ["opencg.ingestion_run"]}
    assert "make db-apply SQL=125_ingestion_runs.sql" in schema.describe(missing)


async def test_missing_enrichment_tables_name_150():
    """add-background-enrichment: /readyz names 150_enrichment.sql until it is applied."""
    gone = {"enrichment_job_state", "enrichment_schedule"}
    missing = await schema.missing_schema(_Conn({c for c in FULL if c[0] not in gone}))
    assert missing == {
        "150_enrichment.sql": ["opencg.enrichment_job_state", "opencg.enrichment_schedule"]
    }
    assert "make db-apply SQL=150_enrichment.sql" in schema.describe(missing)


async def test_missing_usage_tables_name_160():
    """add-usage-feedback: /readyz names 160_usage_feedback.sql until it is applied."""
    gone = {"usage_feedback", "usage_score"}
    missing = await schema.missing_schema(_Conn({c for c in FULL if c[0] not in gone}))
    assert missing == {"160_usage_feedback.sql": ["opencg.usage_feedback", "opencg.usage_score"]}
    assert "make db-apply SQL=160_usage_feedback.sql" in schema.describe(missing)


async def test_missing_community_tables_name_the_communities_script():
    missing = await schema.missing_schema(_Conn(FULL - {("community_member", "run_id")}))
    assert missing == {"140_graph_communities.sql": ["opencg.community_member"]}
    assert "make db-apply SQL=140_graph_communities.sql" in schema.describe(missing)
