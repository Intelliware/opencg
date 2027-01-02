from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest
from opencg_pipeline.storage.graph import GraphStore, combine_sources, reachable_ids


class _Tx:
    def __init__(self, conn: _Conn) -> None:
        self.conn = conn

    async def __aenter__(self) -> _Conn:
        self.conn.tx_started = True
        return self.conn

    async def __aexit__(self, exc_type, exc, tb) -> None:
        self.conn.tx_finished = True
        self.conn.rolled_back = exc_type is not None


class _Conn:
    def __init__(
        self,
        rows: list[dict[str, Any] | None],
        *,
        fetch_rows: list[list[dict[str, Any]]] | None = None,
        fetchval_rows: list[Any] | None = None,
    ) -> None:
        self.rows = list(rows)
        self.fetch_rows = list(fetch_rows or [])
        self.fetchval_rows = list(fetchval_rows or [])
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.tx_started = False
        self.tx_finished = False
        self.rolled_back = False

    async def fetchrow(self, sql: str, *args: Any):
        self.calls.append((sql, args))
        return self.rows.pop(0)

    async def execute(self, sql: str, *args: Any):
        self.calls.append((sql, args))

    async def fetch(self, sql: str, *args: Any):
        self.calls.append((sql, args))
        return self.fetch_rows.pop(0) if self.fetch_rows else []

    async def fetchval(self, sql: str, *args: Any):
        self.calls.append((sql, args))
        if "INSERT INTO opencg.graph_provenance " in sql:
            return len(self.calls)
        return self.fetchval_rows.pop(0) if self.fetchval_rows else None

    def transaction(self) -> _Tx:
        return _Tx(self)


class _Acquire:
    def __init__(self, conn: _Conn) -> None:
        self.conn = conn

    async def __aenter__(self) -> _Conn:
        return self.conn

    async def __aexit__(self, *exc: object) -> None:
        return None


class _Pool:
    def __init__(self, conn: _Conn) -> None:
        self.conn = conn

    def acquire(self) -> _Acquire:
        return _Acquire(self.conn)


def _store(conn: _Conn) -> GraphStore:
    store = GraphStore("postgresql://unused")
    store._pool = _Pool(conn)  # type: ignore[assignment]
    return store


def _edge(state: str) -> dict[str, Any]:
    now = datetime(2026, 6, 12)
    return {
        "edge_id": "e1",
        "tenant": "default",
        "type": "depends_on",
        "from_concept_id": "c1",
        "to_concept_id": "c2",
        "state": state,
        "confidence": 0.9,
        "extractor_version": "test",
        "created_at": now,
        "updated_at": now,
        "tombstoned_at": None,
    }


@pytest.mark.asyncio
async def test_edge_transition_reflects_age_and_writes_audit_in_transaction():
    conn = _Conn([_edge("candidate"), _edge("confirmed")])
    result = await _store(conn).transition_edge(
        tenant="default",
        edge_id="e1",
        state="confirmed",
        actor="alice",
        reason="reviewed",
    )

    assert result is not None and result["state"] == "confirmed"
    assert conn.tx_started and conn.tx_finished and not conn.rolled_back
    sql = "\n".join(call[0] for call in conn.calls)
    assert "UPDATE opencg.relationship_edge" in sql
    assert "ag_catalog.cypher" in sql
    assert "ag_catalog.agtype" in sql
    assert "INSERT INTO opencg.graph_audit_log" in sql
    audit_args = next(
        args for statement, args in conn.calls if "INSERT INTO opencg.graph_audit_log" in statement
    )
    assert audit_args[:7] == (
        "alice",
        "default",
        "edge",
        "e1",
        "candidate",
        "confirmed",
        "reviewed",
    )


@pytest.mark.asyncio
async def test_idempotent_edge_transition_does_not_write_audit():
    conn = _Conn([_edge("confirmed")])
    result = await _store(conn).transition_edge(
        tenant="default",
        edge_id="e1",
        state="confirmed",
        actor="alice",
        reason="again",
    )

    assert result is not None and result["state"] == "confirmed"
    assert not any("INSERT INTO opencg.graph_audit_log" in statement for statement, _ in conn.calls)


@pytest.mark.asyncio
async def test_age_failure_rolls_back_transition(monkeypatch):
    conn = _Conn([_edge("candidate"), _edge("confirmed")])

    async def fail_age(*args, **kwargs):
        raise RuntimeError("AGE failure")

    monkeypatch.setattr(
        "opencg_pipeline.storage.graph.reflect_edge",
        fail_age,
    )
    with pytest.raises(RuntimeError, match="AGE failure"):
        await _store(conn).transition_edge(
            tenant="default",
            edge_id="e1",
            state="confirmed",
            actor="alice",
            reason="reviewed",
        )

    assert conn.rolled_back


def testreachable_ids_supports_mixed_edge_states_after_sql_filtering():
    edges = [
        {"from_concept_id": "c1", "to_concept_id": "c2"},
        {"from_concept_id": "c2", "to_concept_id": "c3"},
        {"from_concept_id": "unreachable", "to_concept_id": "c4"},
    ]

    assert reachable_ids(
        concept_id="c1",
        edges=edges,
        depth=2,
        limit=50,
    ) == ["c1", "c2", "c3"]


def testreachable_ids_respects_depth_and_limit():
    edges = [
        {"from_concept_id": "c1", "to_concept_id": "c2"},
        {"from_concept_id": "c1", "to_concept_id": "c3"},
        {"from_concept_id": "c2", "to_concept_id": "c4"},
    ]

    assert reachable_ids(
        concept_id="c1",
        edges=edges,
        depth=1,
        limit=2,
    ) == ["c1", "c2"]
    assert reachable_ids(
        concept_id="c1",
        edges=edges,
        depth=4,
        limit=1,
    ) == ["c1"]


C1 = "11111111-1111-1111-1111-111111111111"
C2 = "22222222-2222-2222-2222-222222222222"
E1 = "33333333-3333-3333-3333-333333333333"


def _source_row(concept_id: str, entity_id: str | None, **fields: Any) -> dict[str, Any]:
    return {
        "concept_id": concept_id,
        "concept_name": "Payments API",
        "dedupe_key": "payments api",
        "concept_source_entity_id": "pub",
        "owner_name": None,
        "owner_description": None,
        "owner_aliases": [],
        "entity_id": entity_id,
        **fields,
    }


@pytest.mark.asyncio
async def test_load_entitlement_inputs_uses_two_queries():
    conn = _Conn(
        [],
        fetch_rows=[
            [_source_row(C1, "pub", name="Payments API"), _source_row(C2, None)],
            [{"edge_id": E1, "entity_id": "pub", "confidence": 0.6}],
        ],
    )
    heads, sources, evidence = await _store(conn).load_entitlement_inputs(
        tenant="default", concept_ids=[C1, C2, "not-a-uuid"], edge_ids=[E1]
    )

    assert len(conn.calls) == 2
    concept_sql, concept_args = conn.calls[0]
    assert "LEFT JOIN opencg.concept_source" in concept_sql
    assert "JOIN opencg.entity" in concept_sql
    assert "p.entity_id = e.parent_entity_id" in concept_sql
    assert "p.classification AS parent_classification" in concept_sql
    assert concept_args == ("default", [C1, C2])
    evidence_sql, evidence_args = conn.calls[1]
    assert "FROM opencg.relationship_evidence" in evidence_sql
    assert "ev.entity_content_hash" in evidence_sql
    assert evidence_args == ("default", [E1])
    assert "ed.tenant = $1" in evidence_sql and "e.tenant = $1" in evidence_sql
    assert "cs.tenant = c.tenant" in concept_sql and "e.tenant = c.tenant" in concept_sql
    assert "ev.span" in evidence_sql and "heading_path" in evidence_sql
    assert "AS chunk_index" in evidence_sql
    assert "p.classification AS parent_classification" in evidence_sql
    assert "p.tenant = c.tenant" in concept_sql and "p.tenant = $1" in evidence_sql
    # A concept with no sources still has a head (it exists, and is hidden).
    assert set(heads) == {C1, C2}
    assert heads[C1]["dedupe_key"] == "payments api"
    assert [s["entity_id"] for s in sources] == ["pub"]
    assert evidence == [{"edge_id": E1, "entity_id": "pub", "confidence": 0.6}]


@pytest.mark.asyncio
async def test_load_entitlement_inputs_skips_the_database_for_nothing():
    conn = _Conn([])
    assert await _store(conn).load_entitlement_inputs(
        tenant="default", concept_ids=[], edge_ids=[]
    ) == ({}, [], [])
    assert conn.calls == []


@pytest.mark.asyncio
async def test_list_concepts_reads_a_window_and_searches_every_surface_name():
    conn = _Conn([], fetch_rows=[[{"concept_id": C1}]])
    rows = await _store(conn).list_concepts(
        tenant="default",
        states=["confirmed"],
        search="falcon",
        include_tombstoned=False,
        scan_limit=1000,
    )
    sql, args = conn.calls[0]
    assert rows == [{"concept_id": C1}]
    assert len(conn.calls) == 1  # no separate count(*): totals come from visible rows
    assert "OFFSET" not in sql
    assert "owner_name ILIKE $3" in sql and "cs.name ILIKE $3" in sql
    assert args == ("default", ["confirmed"], "%falcon%", 1000)


@pytest.mark.asyncio
async def test_list_edges_reads_a_window():
    conn = _Conn([], fetch_rows=[[]])
    await _store(conn).list_edges(
        tenant="default", state="candidate", relationship_type=None, scan_limit=500
    )
    sql, args = conn.calls[0]
    assert "OFFSET" not in sql and "array_agg" not in sql
    assert "ORDER BY e.confidence DESC" in sql
    assert args == ("default", "candidate", 500)


@pytest.mark.asyncio
async def test_list_edges_narrows_to_a_document_and_reads_the_newest():
    conn = _Conn([], fetch_rows=[[]])
    await _store(conn).list_edges(
        tenant="default",
        state="candidate",
        relationship_type="mentions",
        document_id=C1,
        newest_first=True,
        scan_limit=500,
    )
    sql, args = conn.calls[0]
    assert "en.entity_id = $4::uuid OR en.parent_entity_id = $4::uuid" in sql
    assert "ORDER BY e.created_at DESC" in sql
    assert args == ("default", "candidate", "mentions", C1, 500)


@pytest.mark.asyncio
async def test_list_edges_with_a_malformed_document_id_matches_nothing():
    conn = _Conn([])
    rows = await _store(conn).list_edges(
        tenant="default",
        state=None,
        relationship_type=None,
        document_id="not-a-uuid",
        scan_limit=500,
    )
    assert rows == [] and conn.calls == []


@pytest.mark.asyncio
async def test_traverse_validates_types_before_the_start():
    conn = _Conn([], fetch_rows=[[{"name": "depends_on"}]], fetchval_rows=[False])
    with pytest.raises(ValueError, match="unknown relationship type"):
        await _store(conn).traverse(
            tenant="default",
            concept_id=C1,
            types=["depends_on", "bogus"],
            depth=2,
            limit=50,
            include_candidates=False,
        )
    assert len(conn.calls) == 1 and "relationship_vocab" in conn.calls[0][0]


@pytest.mark.asyncio
async def test_traverse_returns_candidates_without_reachability():
    edge = {"edge_id": E1, "from_concept_id": C1, "to_concept_id": C2}
    conn = _Conn(
        [],
        fetch_rows=[
            [{"concept_id": f'"{C2}"'}],
            [{"concept_id": C1}, {"concept_id": C2}],
            [edge],
        ],
        fetchval_rows=[True],
    )
    result = await _store(conn).traverse(
        tenant="default", concept_id=C1, types=None, depth=2, limit=50, include_candidates=False
    )
    assert [n["concept_id"] for n in result["nodes"]] == [C1, C2]
    assert result["edges"] == [edge]


def _concept_row(**overrides: Any) -> dict[str, Any]:
    row = {
        "concept_id": C1,
        "tenant": "default",
        "name": "Payments API",
        "dedupe_key": "payments api",
        "description": "merged",
        "aliases": ["a"],
        "state": "candidate",
        "owner_name": None,
        "owner_description": None,
        "owner_aliases": [],
    }
    row.update(overrides)
    return row


@pytest.mark.asyncio
async def test_patch_concept_writes_owner_fields():
    conn = _Conn([_concept_row(), _concept_row(owner_description="Payments platform API")])
    await _store(conn).patch_concept(
        tenant="default",
        concept_id=C1,
        actor="alice",
        reason=None,
        changes={"description": "Payments platform API"},
    )
    sql, args = next(c for c in conn.calls if "UPDATE opencg.concept" in c[0])
    assert "owner_name = $7, owner_description = $8, owner_aliases = $9" in sql
    # Only the patched field becomes owner-set.
    assert args[6:] == (None, "Payments platform API", [])


@pytest.mark.asyncio
async def test_merge_moves_and_combines_sources():
    now = datetime(2026, 12, 1)
    later = datetime(2026, 12, 2)
    moving = [
        {
            "tenant": "default",
            "entity_id": "pub",
            "name": "Payments API",
            "description": "older",
            "aliases": ["x"],
            "symbol_id": None,
            "symbol_kind": None,
            "extractor_version": "v1",
            "entity_content_hash": "h",
            "entity_classification": "public",
            "first_seen_at": now,
            "last_seen_at": now,
            "current": True,
        },
        {
            "tenant": "default",
            "entity_id": "pub",
            "name": "Payments",
            "description": "newer",
            "aliases": ["y"],
            "symbol_id": None,
            "symbol_kind": None,
            "extractor_version": "v1",
            "entity_content_hash": "h",
            "entity_classification": "public",
            "first_seen_at": later,
            "last_seen_at": later,
            "current": True,
        },
    ]
    into = _concept_row()
    source = _concept_row(concept_id=C2, name="Payments")
    conn = _Conn(
        [into, into, source],
        # Sources, edges, the absorbed concepts' current sources, the rows to move.
        fetch_rows=[[source], [], [{"concept_id": C2, "entity_id": "pub"}], moving],
    )
    await _store(conn).merge_concepts(
        tenant="default", into_id=C1, from_ids=[C2], actor="alice", reason=None
    )

    statements = [sql for sql, _ in conn.calls]
    select = next(i for i, sql in enumerate(statements) if "FROM opencg.concept_source cs" in sql)
    delete = next(
        i for i, sql in enumerate(statements) if "DELETE FROM opencg.concept_source" in sql
    )
    inserts = [args for sql, args in conn.calls if "INSERT INTO opencg.concept_source" in sql]
    assert select < delete
    assert conn.calls[delete][1] == ("default", [C1, C2])
    assert "cs.tenant = $1" in statements[select]
    assert len(inserts) == 1  # one row per entity on the target
    row = inserts[0]
    assert row[1] == C1 and row[2] == "pub"
    assert row[4] == "newer" and sorted(row[5]) == ["x", "y"]
    merges = [args for sql, args in conn.calls if "INSERT INTO opencg.graph_provenance " in sql]
    # One merge row on the target and one on the absorbed concept.
    assert [(a[1], a[2], a[3]) for a in merges] == [
        ("concept", C1, "merge"),
        ("concept", C2, "merge"),
    ]
    snapshots = [
        args
        for sql, args in conn.calls
        if "INSERT INTO opencg.graph_provenance_input" in sql and "FROM opencg.entity" in sql
    ]
    assert all(a[2] == ["pub"] for a in snapshots)


def test_combine_sources_drops_rows_bound_to_another_revision():
    rows = [
        {
            "entity_id": "e",
            "name": "Old",
            "description": "stale confidential text",
            "aliases": ["stale"],
            "entity_content_hash": "h1",
            "entity_classification": "confidential:legal",
            "last_seen_at": datetime(2026, 12, 3),
            "first_seen_at": datetime(2026, 12, 3),
            "current": False,
        },
        {
            "entity_id": "e",
            "name": "New",
            "description": None,
            "aliases": ["fresh"],
            "entity_content_hash": "h2",
            "entity_classification": "public",
            "last_seen_at": datetime(2026, 12, 1),
            "first_seen_at": datetime(2026, 12, 1),
            "current": True,
        },
    ]
    [combined] = combine_sources(rows)
    assert combined["name"] == "New"
    assert combined["description"] is None
    assert combined["aliases"] == ["fresh"]
    assert combined["entity_content_hash"] == "h2"


@pytest.mark.asyncio
async def test_concepts_by_evidence_is_bounded_and_looks_only_at_current_sources():
    entity = "11111111-1111-4111-8111-111111111111"
    concept = {
        "concept_id": "22222222-2222-4222-8222-222222222222",
        "evidence_entity_ids": [entity],
    }
    conn = _Conn([], fetch_rows=[[concept], [{"edge_id": "e1"}]])
    concepts, edges = await _store(conn).concepts_by_evidence(
        tenant="default",
        entity_ids=[entity, "not-a-uuid"],
        known_concept_ids=["33333333-3333-4333-8333-333333333333", "also-not"],
        concept_limit=200,
        edge_limit=1000,
    )
    assert concepts == [concept] and edges == [{"edge_id": "e1"}]
    (concept_sql, concept_args), (edge_sql, edge_args) = conn.calls
    assert concept_args == ("default", [entity], 200)
    assert "cs.entity_content_hash = e.content_hash" in concept_sql
    assert "cs.entity_classification = e.classification" in concept_sql
    assert "LIMIT $3" in concept_sql and "LIMIT $3" in edge_sql
    assert "e.state = 'confirmed'" in edge_sql
    assert edge_args == (
        "default",
        [concept["concept_id"], "33333333-3333-4333-8333-333333333333"],
        1000,
    )


@pytest.mark.asyncio
async def test_concepts_by_evidence_without_a_match_runs_no_edge_query():
    conn = _Conn([], fetch_rows=[[]])
    assert await _store(conn).concepts_by_evidence(
        tenant="default",
        entity_ids=["11111111-1111-4111-8111-111111111111"],
        known_concept_ids=[],
        concept_limit=10,
        edge_limit=10,
    ) == ([], [])
    assert len(conn.calls) == 1
    # No usable entity IDs: no query at all.
    conn = _Conn([])
    assert await _store(conn).concepts_by_evidence(
        tenant="default",
        entity_ids=["x"],
        known_concept_ids=[],
        concept_limit=10,
        edge_limit=10,
    ) == ([], [])
    assert conn.calls == []


# --- community reads (add-graph-communities) ------------------------------------


@pytest.mark.asyncio
async def test_community_reads_skip_non_uuids_and_filter_by_run_and_tenant():
    conn = _Conn([])
    store = _store(conn)
    assert await store.communities_of_concepts(tenant="t", run_id="r", concept_ids=["nope"]) == {}
    assert conn.calls == []
    cid = "00000000-0000-4000-8000-000000000001"
    conn.fetch_rows = [[{"concept_id": cid, "community_id": "s1"}]]
    found = await store.communities_of_concepts(tenant="t", run_id="r", concept_ids=[cid, "x"])
    assert found == {cid: "s1"}
    sql, args = conn.calls[-1]
    assert "c.tenant = $2" in sql and args == ("r", "t", [cid])


@pytest.mark.asyncio
async def test_load_communities_groups_rows_and_loads_summaries_only_when_enabled():
    member = {"community_id": "s1", "concept_id": "a", "state": "confirmed"}
    edge = {"community_id": "s1", "edge_id": "e1", "from_concept_id": "a", "to_concept_id": "b"}
    conn = _Conn([], fetch_rows=[[{"community_id": "s1", "size": 2}], [member], [edge]])
    out = await _store(conn).load_communities(
        tenant="t", run_id="r", community_ids=["s1", "s1"], summaries=False
    )
    assert out == {
        "s1": {
            "size": 2,
            "members": [{"concept_id": "a", "state": "confirmed"}],
            "edges": [{"edge_id": "e1", "from_concept_id": "a", "to_concept_id": "b"}],
            "summary": None,
        }
    }
    assert len(conn.calls) == 3 and "e.state = 'confirmed'" in conn.calls[2][0]
    source = {
        "community_id": "s1",
        "entity_id": "x",
        "entity_content_hash": "h",
        "entity_classification": "",
    }
    conn = _Conn(
        [],
        fetch_rows=[
            [{"community_id": "s1", "size": 2}],
            [],
            [],
            [{"community_id": "s1", "summary": "S", "source_count": 1}],
            [source],
        ],
    )
    out = await _store(conn).load_communities(
        tenant="t", run_id="r", community_ids=["s1"], summaries=True
    )
    assert out["s1"]["summary"] == {
        "summary": "S",
        "source_count": 1,
        "sources": [{"entity_id": "x", "entity_content_hash": "h", "entity_classification": ""}],
    }
