"""graph_sources writes the caller's tenant into the columns 170_tenant_keys.sql adds."""

from __future__ import annotations

import pytest
from opencg_ingestion import graph_sources


class _Conn:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple]] = []

    async def execute(self, sql: str, *args: object) -> None:
        self.calls.append((sql, args))

    async def fetchval(self, sql: str, *args: object) -> bool:
        self.calls.append((sql, args))
        return True


@pytest.mark.asyncio
async def test_clear_contribution_is_scoped_to_the_tenant():
    conn = _Conn()
    await graph_sources.clear_contribution(conn, "acme", "chunk-1")
    assert len(conn.calls) == 3
    assert all("tenant = $1" in sql or "e.tenant = $1" in sql for sql, _ in conn.calls)
    assert all(args == ("acme", "chunk-1") for _, args in conn.calls)


@pytest.mark.asyncio
async def test_evidence_and_graph_state_carry_the_tenant():
    conn = _Conn()
    await graph_sources.insert_evidence(
        conn,
        tenant="acme",
        edge_id="e1",
        entity_id="c1",
        span=None,
        extractor_version="v",
        confidence=0.5,
        content_hash="h",
        classification="public",
    )
    await graph_sources.insert_role_evidence(
        conn,
        tenant="acme",
        edge_id="e1",
        entity_id="c1",
        role="symbol",
        span=None,
        extractor_version="v",
        content_hash="h",
        classification="public",
    )
    await graph_sources.record_graph_state(
        conn,
        tenant="acme",
        entity_id="c1",
        content_hash="h",
        classification="public",
        writer="text",
        extractor_version="v",
    )
    (ev_sql, ev_args), (role_sql, role_args), (st_sql, st_args) = conn.calls
    assert "tenant," in ev_sql and ev_args[-1] == "acme" and "$8" in ev_sql
    assert "tenant," in role_sql and role_args[-1] == "acme"
    assert "WHERE tenant = $8" in role_sql  # the dedupe lookup stays inside the tenant
    assert "tenant" in st_sql and st_args[-1] == "acme"
