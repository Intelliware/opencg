"""Schema readiness: the tables and columns later init scripts add.

`infra/postgres/init/*` runs only when a volume is first created, so an existing
volume can be missing a later script. Without this check the service reports
ready and then fails on its first write (for example, `/retrieve` returning 500
because `audit_log.estimated_cost_usd` does not exist). `/readyz` calls
`missing_schema()` and names the script to apply.
"""

from __future__ import annotations

from typing import Any

# (schema, table, column or None for the table itself) -> the script that adds it.
REQUIRED: dict[tuple[str, str, str | None], str] = {
    ("opencg", "audit_log", "estimated_cost_usd"): "060_audit_cost.sql",
    ("opencg", "audit_log", "usage_by_provider"): "060_audit_cost.sql",
    ("opencg", "access_audit_log", None): "070_access_audit.sql",
    ("opencg", "audit_log", "auth_method"): "070_access_audit.sql",
    ("opencg", "entity", "search_tsv"): "080_retrieval_fts.sql",
    ("opencg", "concept_source", None): "085_concept_source.sql",
    ("opencg", "entity_graph_state", None): "085_concept_source.sql",
    ("opencg", "concept", "owner_name"): "085_concept_source.sql",
    ("opencg", "relationship_evidence", "entity_content_hash"): "085_concept_source.sql",
    ("opencg", "entity", "description"): "096_entity_description.sql",
    ("opencg", "entity_edit_log", None): "096_entity_description.sql",
    ("opencg", "entity", "understanding"): "097_document_understanding.sql",
    ("opencg", "understanding_rating", None): "097_document_understanding.sql",
    ("opencg", "connector_state", None): "110_connector_state.sql",
    ("opencg", "document_link", None): "105_document_links.sql",
    ("opencg", "concept_kind", None): "100_ontology.sql",
    ("opencg", "kind_label", None): "100_ontology.sql",
    ("opencg", "graph_provenance", None): "100_ontology.sql",
    ("opencg", "graph_provenance_input", None): "100_ontology.sql",
    ("opencg", "concept_link", None): "100_ontology.sql",
    ("opencg", "concept_link_vocab", None): "100_ontology.sql",
    ("opencg", "concept_link_evidence", None): "100_ontology.sql",
    ("opencg", "concept", "kind_id"): "100_ontology.sql",
    ("opencg", "concept", "kind_provenance_id"): "100_ontology.sql",
    ("opencg", "relationship_evidence", "role"): "100_ontology.sql",
    ("opencg", "relationship_evidence", "tenant"): "170_tenant_keys.sql",
    ("opencg", "entity_graph_state", "tenant"): "170_tenant_keys.sql",
}

# The last composite key 170_tenant_keys.sql adds, validated. The script commits
# the columns before the keys, so the columns alone do not prove it finished.
TENANT_KEYS_SCRIPT = "170_tenant_keys.sql"
TENANT_KEYS_LAST = "entity_graph_state_tenant_entity_fk"

# For scripts that add no table or column: (table, check constraint, a value it
# must allow) -> the script that widens it. Checked only when the
# table exists, so an older volume names the earlier script first.
REQUIRED_CHECKS: dict[tuple[str, str, str], str] = {
    ("graph_provenance", "graph_provenance_activity_check", "import"): "120_ossie_import.sql",
}

_PRESENT_SQL = """
SELECT table_schema, table_name, column_name
FROM information_schema.columns
WHERE table_schema = 'opencg' AND table_name = ANY($1::text[])
"""

_CHECKS_SQL = """
SELECT rel.relname AS table_name, con.conname, pg_get_constraintdef(con.oid) AS definition
FROM pg_constraint con
JOIN pg_class rel ON rel.oid = con.conrelid
JOIN pg_namespace ns ON ns.oid = rel.relnamespace
WHERE ns.nspname = 'opencg' AND con.contype = 'c' AND con.conname = ANY($1::text[])
"""


_KEYS_SQL = """
SELECT con.conname
FROM pg_constraint con
JOIN pg_namespace ns ON ns.oid = con.connamespace
WHERE ns.nspname = 'opencg' AND con.contype = 'f' AND con.convalidated
  AND con.conname = $1
"""


async def missing_schema(conn: Any) -> dict[str, list[str]]:
    """Script -> missing objects (`table`, `table.column` or `constraint[value]`).

    Empty when all are present.
    """
    tables = sorted({t for (_, t, _) in REQUIRED})
    rows = await conn.fetch(_PRESENT_SQL, tables)
    present_columns = {(r["table_schema"], r["table_name"], r["column_name"]) for r in rows}
    present_tables = {(s, t) for (s, t, _) in present_columns}
    missing: dict[str, list[str]] = {}
    for (schema, table, column), script in REQUIRED.items():
        ok = (
            (schema, table) in present_tables
            if column is None
            else (schema, table, column) in present_columns
        )
        if not ok:
            missing.setdefault(script, []).append(
                f"{schema}.{table}" if column is None else f"{schema}.{table}.{column}"
            )
    if ("opencg", "entity_graph_state") in present_tables and not missing.get(TENANT_KEYS_SCRIPT):
        if not await conn.fetch(_KEYS_SQL, TENANT_KEYS_LAST):
            missing.setdefault(TENANT_KEYS_SCRIPT, []).append(
                f"opencg.{TENANT_KEYS_LAST} (validated)"
            )
    checks = {k: v for k, v in REQUIRED_CHECKS.items() if ("opencg", k[0]) in present_tables}
    if checks:
        rows = await conn.fetch(_CHECKS_SQL, sorted({name for (_, name, _) in checks}))
        definitions = {(r["table_name"], r["conname"]): r["definition"] for r in rows}
        for (table, name, value), script in checks.items():
            if f"'{value}'" not in (definitions.get((table, name)) or ""):
                missing.setdefault(script, []).append(f"opencg.{name}[{value}]")
    return missing


def describe(missing: dict[str, list[str]]) -> str:
    parts = [
        f"{', '.join(objs)} missing; apply infra/postgres/init/{script} "
        f"(make db-apply SQL={script})"
        for script, objs in sorted(missing.items())
    ]
    return "postgres: " + "; ".join(parts)
