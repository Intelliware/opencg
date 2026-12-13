"""The tenant composite keys against a real Postgres (add-multi-tenancy, design D6).

Skipped unless OPENCG_TEST_POSTGRES_URL names a scratch Postgres 16 database that
already has the init scripts applied (a fresh `make up` volume, or `make db-apply`):

    OPENCG_TEST_POSTGRES_URL=postgresql://<user>@<host>/<db> \\
      uv run --package opencg-pipeline pytest services/pipeline/tests/test_tenant_keys_postgres.py

The script is applied twice (it commits, and is idempotent); the row checks then
run in one transaction that is always rolled back, under run-unique tenants.
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import asyncpg
import pytest

URL = os.environ.get("OPENCG_TEST_POSTGRES_URL")
SQL = (Path(__file__).resolve().parents[3] / "infra/postgres/init/170_tenant_keys.sql").read_text()

pytestmark = pytest.mark.skipif(not URL, reason="OPENCG_TEST_POSTGRES_URL is not set")


async def _refuses(conn, sql: str, *args: object) -> None:
    tx = conn.transaction()  # a savepoint, so the outer transaction survives the error
    await tx.start()
    try:
        with pytest.raises(asyncpg.ForeignKeyViolationError):
            await conn.execute(sql, *args)
    finally:
        await tx.rollback()


@pytest.mark.asyncio
async def test_script_runs_twice_and_rejects_cross_tenant_rows():
    conn = await asyncpg.connect(URL)
    try:
        await conn.execute(SQL)
        await conn.execute(SQL)
        tx = conn.transaction()
        await tx.start()
        try:
            await _cross_tenant_rows(conn)
        finally:
            await tx.rollback()
    finally:
        await conn.close()


async def _cross_tenant_rows(conn) -> None:
    run = uuid.uuid4().hex[:10]
    a, b = f"keys-a-{run}", f"keys-b-{run}"
    ent_a, ent_b = str(uuid.uuid4()), str(uuid.uuid4())
    c_a, c_b = str(uuid.uuid4()), str(uuid.uuid4())
    edge_a = str(uuid.uuid4())
    for ent, tenant in ((ent_a, a), (ent_b, b)):
        await conn.execute(
            "INSERT INTO opencg.entity (entity_id, tenant, source, source_uri, content_hash, "
            "classification, body) VALUES ($1, $2, 'test', $3, 'h', 'public', 'x')",
            ent,
            tenant,
            f"test://{ent}",
        )
    for cid, tenant in ((c_a, a), (c_b, b)):
        await conn.execute(
            "INSERT INTO opencg.concept (concept_id, tenant, name, dedupe_key) "
            "VALUES ($1, $2, $3, $3)",
            cid,
            tenant,
            f"c-{cid}",
        )
    await conn.execute(
        "INSERT INTO opencg.relationship_edge (edge_id, tenant, type, from_concept_id, "
        "to_concept_id) VALUES ($1, $2, 'related_to', $3, $3)",
        edge_a,
        a,
        c_a,
    )

    # Same-tenant rows are fine.
    await conn.execute(
        "INSERT INTO opencg.concept_source (tenant, concept_id, entity_id) VALUES ($1, $2, $3)",
        a,
        c_a,
        ent_a,
    )
    # Cross-tenant ones are not.
    await _refuses(
        conn,
        "INSERT INTO opencg.concept_source (tenant, concept_id, entity_id) VALUES ($1, $2, $3)",
        a,
        c_a,
        ent_b,
    )
    await _refuses(
        conn,
        "INSERT INTO opencg.relationship_evidence (tenant, edge_id, entity_id) "
        "VALUES ($1, $2, $3)",
        a,
        edge_a,
        ent_b,
    )
    await _refuses(
        conn,
        "INSERT INTO opencg.relationship_edge (edge_id, tenant, type, from_concept_id, "
        "to_concept_id) VALUES ($1, $2, 'related_to', $3, $4)",
        str(uuid.uuid4()),
        a,
        c_a,
        c_b,
    )
    await _refuses(
        conn,
        "INSERT INTO opencg.entity_graph_state (tenant, entity_id, writer) VALUES ($1, $2, 'text')",
        a,
        ent_b,
    )
    await _refuses(
        conn,
        "UPDATE opencg.concept SET source_entity_id = $1 WHERE concept_id = $2",
        ent_b,
        c_a,
    )
    # A NULL source stays allowed, and deleting the source entity clears only it.
    await conn.execute(
        "UPDATE opencg.concept SET source_entity_id = $1 WHERE concept_id = $2", ent_a, c_a
    )
    await conn.execute("DELETE FROM opencg.concept_source WHERE entity_id = $1", ent_a)
    await conn.execute("DELETE FROM opencg.entity WHERE entity_id = $1", ent_a)
    assert (
        await conn.fetchval(
            "SELECT source_entity_id FROM opencg.concept WHERE concept_id = $1", c_a
        )
        is None
    )
