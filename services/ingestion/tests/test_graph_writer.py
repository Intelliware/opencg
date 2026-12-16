"""Unit tests for the graph_writer module.

A fake asyncpg pool/connection/transaction captures every SQL statement so
we can assert on intent (vocabulary mapping, confidence buckets, idempotent
upsert paths) without standing up Postgres.
"""

from __future__ import annotations

import importlib.metadata

import pytest
from opencg_ingestion.graph_writer import (
    _CONFIDENCE_MAP,
    _RELATION_MAP,
    write_code_graph,
)
from opencg_pipeline.storage.catalog import CatalogStore

# --- fakes -----------------------------------------------------------------

CODE_KEYS = ("code", "module", "class", "function", "method")


class _Tx:
    def __init__(self, conn: _Conn) -> None:
        self._conn = conn

    async def __aenter__(self) -> _Conn:
        self._conn.tx_started = True
        return self._conn

    async def __aexit__(self, *exc: object) -> None:
        self._conn.tx_finished = True
        return None


class _Conn:
    def __init__(self) -> None:
        self.statements: list[tuple[str, tuple]] = []
        self.tx_started = False
        self.tx_finished = False

    async def execute(self, sql: str, *args: object) -> None:
        self.statements.append((sql, args))

    async def fetch(self, sql: str, *args: object) -> list[dict[str, object]]:
        self.statements.append((sql, args))
        if "origin = 'code'" in sql:
            return [{"dedupe_key": k, "kind_id": f"kind-{k}"} for k in CODE_KEYS]
        return []

    async def fetchval(self, sql: str, *args: object) -> object:
        self.statements.append((sql, args))
        if "INSERT INTO opencg.graph_provenance " in sql:
            return len(self.statements)
        return None

    def transaction(self) -> _Tx:
        return _Tx(self)


class _Acq:
    def __init__(self, conn: _Conn) -> None:
        self._conn = conn

    async def __aenter__(self) -> _Conn:
        return self._conn

    async def __aexit__(self, *exc: object) -> None:
        return None


class _Pool:
    def __init__(self, conn: _Conn) -> None:
        self._conn = conn

    def acquire(self) -> _Acq:
        return _Acq(self._conn)


BINDING = {"content_hash": "file-hash", "classification": "confidential:legal"}


def _store_with(conn: _Conn) -> CatalogStore:
    s = CatalogStore("postgresql://unused")
    s._pool = _Pool(conn)  # type: ignore[assignment]
    return s


# --- tests -----------------------------------------------------------------

# graphifyy gives every node it defines a source file and line; stubs have neither.
_LOC = {"source_file": "x.py", "source_location": "L1"}


@pytest.mark.asyncio
async def test_single_node_writes_one_concept():
    conn = _Conn()
    catalog = _store_with(conn)
    result = {
        "nodes": [
            {
                "id": "mod_alpha",
                "label": "alpha()",
                "file_type": "code",
                "_origin": "ast",
                "source_file": "x.py",
                "source_location": "L1",
            }
        ],
        "edges": [],
    }
    concepts, edges = await write_code_graph(
        catalog=catalog,
        tenant="t",
        file_entity_id="file-uuid",
        graphify_result=result,
        **BINDING,
    )
    assert concepts == 1
    assert edges == 0
    # First insert is the concept; transaction is bracketed.
    assert conn.tx_started and conn.tx_finished
    assert any("INSERT INTO opencg.concept" in s for s, _ in conn.statements)


@pytest.mark.asyncio
async def test_extracted_edge_lands_confirmed():
    conn = _Conn()
    catalog = _store_with(conn)
    result = {
        "nodes": [
            {"id": "a", "label": "A()", "file_type": "code", "_origin": "ast", **_LOC},
            {"id": "b", "label": "B()", "file_type": "code", "_origin": "ast", **_LOC},
        ],
        "edges": [
            {
                "source": "a",
                "target": "b",
                "relation": "calls",
                "confidence": "EXTRACTED",
                "source_location": "L7",
            }
        ],
    }
    concepts, edges = await write_code_graph(
        catalog=catalog,
        tenant="t",
        file_entity_id="file-uuid",
        graphify_result=result,
        **BINDING,
    )
    assert concepts == 2
    assert edges == 1
    edge_inserts = [
        (sql, args)
        for sql, args in conn.statements
        if "INSERT INTO opencg.relationship_edge" in sql
    ]
    assert len(edge_inserts) == 1
    args = edge_inserts[0][1]
    # Arg ordering matches the SQL: edge_id, tenant, type, from, to,
    # state, confidence, extractor_version.
    state = args[5]
    confidence = args[6]
    assert state == "confirmed"
    assert confidence == 1.0


@pytest.mark.asyncio
async def test_ambiguous_edge_lands_candidate():
    conn = _Conn()
    catalog = _store_with(conn)
    result = {
        "nodes": [
            {"id": "a", "label": "A()", "file_type": "code", "_origin": "ast", **_LOC},
            {"id": "b", "label": "B()", "file_type": "code", "_origin": "ast", **_LOC},
        ],
        "edges": [
            {
                "source": "a",
                "target": "b",
                "relation": "calls",
                "confidence": "AMBIGUOUS",
            }
        ],
    }
    concepts, edges = await write_code_graph(
        catalog=catalog,
        tenant="t",
        file_entity_id="file-uuid",
        graphify_result=result,
        **BINDING,
    )
    assert edges == 1
    edge_inserts = [a for s, a in conn.statements if "INSERT INTO opencg.relationship_edge" in s]
    state = edge_inserts[0][5]
    confidence = edge_inserts[0][6]
    assert state == "candidate"
    assert confidence == 0.5


@pytest.mark.asyncio
async def test_rewriting_an_edge_overwrites_its_state_even_when_tombstoned():
    # Pins today's behaviour (redesign-admin-graph-and-vectors, task 3.6): the
    # code writer's upsert sets the stored state to the extracted one, so a
    # relationship rejected in candidate review (tombstoned) comes back when the
    # file is re-ingested; `tombstoned_at` is left as it was.
    conn = _Conn()
    result = {
        "nodes": [
            {"id": "a", "label": "A()", "file_type": "code", "_origin": "ast", **_LOC},
            {"id": "b", "label": "B()", "file_type": "code", "_origin": "ast", **_LOC},
        ],
        "edges": [{"source": "a", "target": "b", "relation": "calls", "confidence": "AMBIGUOUS"}],
    }
    await write_code_graph(
        catalog=_store_with(conn),
        tenant="t",
        file_entity_id="file-uuid",
        graphify_result=result,
        **BINDING,
    )
    upsert = next(s for s, _ in conn.statements if "INSERT INTO opencg.relationship_edge" in s)
    conflict = upsert.split("ON CONFLICT", 1)[1]
    assert "state = EXCLUDED.state" in conflict
    assert "tombstoned_at" not in conflict


@pytest.mark.asyncio
async def test_inferred_edge_confirmed_at_lower_confidence():
    conn = _Conn()
    catalog = _store_with(conn)
    result = {
        "nodes": [
            {"id": "a", "label": "A()", "file_type": "code", "_origin": "ast", **_LOC},
            {"id": "b", "label": "B()", "file_type": "code", "_origin": "ast", **_LOC},
        ],
        "edges": [{"source": "a", "target": "b", "relation": "uses", "confidence": "INFERRED"}],
    }
    concepts, edges = await write_code_graph(
        catalog=catalog,
        tenant="t",
        file_entity_id="file-uuid",
        graphify_result=result,
        **BINDING,
    )
    assert edges == 1
    edge_args = next(a for s, a in conn.statements if "INSERT INTO opencg.relationship_edge" in s)
    assert edge_args[5] == "confirmed"
    assert edge_args[6] == 0.85


@pytest.mark.asyncio
async def test_relations_map_to_vocabulary():
    """contains/method → defined_in; imports_from → imports."""
    conn = _Conn()
    catalog = _store_with(conn)
    result = {
        "nodes": [
            {"id": "f", "label": "F()", "file_type": "code", "_origin": "ast", **_LOC},
            {"id": "c", "label": "C", "file_type": "code", "_origin": "ast", **_LOC},
        ],
        "edges": [
            {"source": "f", "target": "c", "relation": "contains", "confidence": "EXTRACTED"},
            {"source": "f", "target": "c", "relation": "method", "confidence": "EXTRACTED"},
            {"source": "f", "target": "c", "relation": "imports_from", "confidence": "EXTRACTED"},
            {"source": "f", "target": "c", "relation": "imports", "confidence": "EXTRACTED"},
            {"source": "f", "target": "c", "relation": "calls", "confidence": "EXTRACTED"},
            {"source": "f", "target": "c", "relation": "uses", "confidence": "EXTRACTED"},
        ],
    }
    await write_code_graph(
        catalog=catalog,
        tenant="t",
        file_entity_id="file-uuid",
        graphify_result=result,
        **BINDING,
    )
    edge_args = [a for s, a in conn.statements if "INSERT INTO opencg.relationship_edge" in s]
    types = [args[2] for args in edge_args]
    # Each mapping verified per the _RELATION_MAP table.
    expected_types = ["defined_in", "defined_in", "imports", "imports", "calls", "uses"]
    assert sorted(types) == sorted(expected_types)


@pytest.mark.asyncio
async def test_unknown_relation_dropped():
    conn = _Conn()
    catalog = _store_with(conn)
    result = {
        "nodes": [
            {"id": "a", "label": "A", "file_type": "code", "_origin": "ast", **_LOC},
            {"id": "b", "label": "B", "file_type": "code", "_origin": "ast", **_LOC},
        ],
        "edges": [
            {"source": "a", "target": "b", "relation": "smells_like", "confidence": "EXTRACTED"},
            {"source": "a", "target": "b", "relation": "calls", "confidence": "EXTRACTED"},
        ],
    }
    concepts, edges = await write_code_graph(
        catalog=catalog,
        tenant="t",
        file_entity_id="file-uuid",
        graphify_result=result,
        **BINDING,
    )
    assert edges == 1  # unknown relation skipped


@pytest.mark.asyncio
async def test_external_target_becomes_concept_on_the_fly():
    """`imports os` creates the `os` concept even though it isn't a node."""
    conn = _Conn()
    catalog = _store_with(conn)
    result = {
        "nodes": [
            {"id": "mod", "label": "mod.py", "file_type": "code", "_origin": "ast", **_LOC},
        ],
        "edges": [
            {"source": "mod", "target": "os", "relation": "imports", "confidence": "EXTRACTED"},
        ],
    }
    concepts, edges = await write_code_graph(
        catalog=catalog,
        tenant="t",
        file_entity_id="file-uuid",
        graphify_result=result,
        **BINDING,
    )
    # 1 node concept + 1 external target concept (os) = 2.
    assert concepts == 2
    assert edges == 1


def test_relation_map_covers_documented_set():
    """Sanity: the mapping table covers everything we documented in design.md."""
    assert set(_RELATION_MAP.keys()) == {
        "calls",
        "imports",
        "imports_from",
        "contains",
        "method",
        "uses",
    }


def test_confidence_map_covers_three_labels():
    assert set(_CONFIDENCE_MAP.keys()) == {"EXTRACTED", "INFERRED", "AMBIGUOUS"}
    assert _CONFIDENCE_MAP["EXTRACTED"] == ("confirmed", 1.0)
    assert _CONFIDENCE_MAP["AMBIGUOUS"][0] == "candidate"


def _args_of(conn: _Conn, needle: str) -> list[tuple]:
    return [args for sql, args in conn.statements if needle in sql]


@pytest.mark.asyncio
async def test_replaces_the_files_contribution_with_symbols_and_external_targets():
    conn = _Conn()
    result = {
        "nodes": [
            {
                "id": "mod_alpha",
                "label": "alpha()",
                "file_type": "code",
                "_origin": "ast",
                "source_file": "mod.py",
                "source_location": "L3",
            },
        ],
        "edges": [
            {"source": "mod_alpha", "target": "os", "relation": "imports"},
            {"source": "mod_alpha", "target": "os", "relation": "imports"},
        ],
    }
    await write_code_graph(
        catalog=_store_with(conn),
        tenant="t",
        file_entity_id="file-uuid",
        graphify_result=result,
        **BINDING,
    )

    assert conn.statements[0] == (
        "DELETE FROM opencg.concept_source WHERE entity_id = $1",
        ("file-uuid",),
    )
    assert conn.statements[1] == (
        "DELETE FROM opencg.relationship_evidence WHERE entity_id = $1",
        ("file-uuid",),
    )
    sources = _args_of(conn, "INSERT INTO opencg.concept_source")
    # (tenant, concept_id, entity_id, name, description, aliases, symbol_id,
    #  symbol_kind, extractor_version, entity_content_hash, entity_classification)
    assert [(a[2], a[3], a[6], a[7]) for a in sources] == [
        ("file-uuid", "alpha()", "mod_alpha", "function"),
        ("file-uuid", "os", None, None),
    ]
    assert all(a[9:] == ("file-hash", "confidential:legal") for a in sources)
    evidence = _args_of(conn, "INSERT INTO opencg.relationship_evidence")
    assert len(evidence) == 1
    assert evidence[0][5:] == ("file-hash", "confidential:legal")
    state = _args_of(conn, "INSERT INTO opencg.entity_graph_state")
    assert len(state) == 1
    assert state[0][:4] == ("file-uuid", "file-hash", "confidential:legal", "code")


@pytest.mark.asyncio
async def test_file_with_no_nodes_still_records_the_extraction():
    conn = _Conn()
    await write_code_graph(
        catalog=_store_with(conn),
        tenant="t",
        file_entity_id="file-uuid",
        graphify_result={"nodes": [], "edges": []},
        **BINDING,
    )

    assert len(_args_of(conn, "DELETE FROM opencg.concept_source")) == 1
    assert not _args_of(conn, "INSERT INTO opencg.concept_source")
    assert len(_args_of(conn, "INSERT INTO opencg.entity_graph_state")) == 1


@pytest.mark.asyncio
async def test_code_concepts_get_their_code_kind_and_a_code_extraction_row():
    conn = _Conn()
    result = {
        "nodes": [
            {
                "id": "f",
                "label": "settle()",
                "file_type": "code",
                "_origin": "ast",
                "source_file": "pay.py",
                "source_location": "L1",
            },
            {
                "id": "m",
                "label": ".refund()",
                "file_type": "code",
                "_origin": "ast",
                "source_file": "pay.py",
                "source_location": "L1",
            },
        ],
        "edges": [{"source": "f", "target": "m", "relation": "calls", "confidence": "EXTRACTED"}],
    }
    await write_code_graph(
        catalog=_store_with(conn),
        tenant="t",
        file_entity_id="file-uuid",
        graphify_result=result,
        **BINDING,
    )
    kinds = [args[1] for sql, args in conn.statements if "SET kind_id = $2" in sql]
    assert kinds == ["kind-function", "kind-method"]
    rows = [args for sql, args in conn.statements if "INSERT INTO opencg.graph_provenance (" in sql]
    assert sorted(r[1] for r in rows) == ["concept", "concept", "edge"]
    assert {r[3] for r in rows} == {"code_extraction"}
    assert all(str(r[5]).startswith("extractor:graphifyy/") for r in rows)
    snapshots = [args for sql, args in conn.statements if "FROM opencg.entity e" in sql]
    assert snapshots and all(args[2] == ["file-uuid"] for args in snapshots)


@pytest.mark.asyncio
async def test_a_domain_kind_set_by_an_owner_is_not_overwritten():
    conn = _Conn()
    await write_code_graph(
        catalog=_store_with(conn),
        tenant="t",
        file_entity_id="file-uuid",
        graphify_result={
            "nodes": [
                {
                    "id": "f",
                    "label": "settle()",
                    "file_type": "code",
                    "_origin": "ast",
                    "source_file": "pay.py",
                    "source_location": "L1",
                }
            ],
            "edges": [],
        },
        **BINDING,
    )
    [update] = [sql for sql, _ in conn.statements if "SET kind_id = $2" in sql]
    assert "kind_id IS NULL" in update and "kind_id = ANY(" in update


# --- graphifyy 0.9 output (upgrade-graphifyy, design D7, D8) ---------------


def _concept_names(conn: _Conn) -> list[str]:
    return [args[2] for sql, args in conn.statements if "INSERT INTO opencg.concept (" in sql]


def _stub(node_id: str, label: str) -> dict:
    return {
        "id": node_id,
        "label": label,
        "file_type": "code",
        "_origin": "ast",
        "source_file": "",
        "source_location": "",
    }


async def _write(result: dict) -> tuple[_Conn, int, int]:
    conn = _Conn()
    concepts, edges = await write_code_graph(
        catalog=_store_with(conn),
        tenant="t",
        file_entity_id="file-uuid",
        graphify_result=result,
        **BINDING,
    )
    return conn, concepts, edges


@pytest.mark.asyncio
async def test_unreferenced_stub_is_not_stored():
    conn, concepts, edges = await _write(
        {
            "nodes": [
                {"id": "mod", "label": "mod.py", "file_type": "code", "_origin": "ast", **_LOC},
                _stub("parametrize", "parametrize"),
            ],
            "edges": [{"source": "mod", "target": "parametrize", "relation": "references"}],
        }
    )
    assert _concept_names(conn) == ["mod.py"]
    assert (concepts, edges) == (1, 0)


@pytest.mark.asyncio
async def test_stub_behind_a_mapped_edge_keeps_its_label():
    conn, concepts, edges = await _write(
        {
            "nodes": [
                {"id": "mod", "label": "mod.py", "file_type": "code", "_origin": "ast", **_LOC},
                _stub("path", "Path"),
            ],
            "edges": [{"source": "mod", "target": "path", "relation": "imports_from"}],
        }
    )
    assert _concept_names(conn) == ["mod.py", "Path"]
    edge_args = [a for s, a in conn.statements if "INSERT INTO opencg.relationship_edge" in s]
    assert [a[2] for a in edge_args] == ["imports"]
    assert (concepts, edges) == (2, 1)


@pytest.mark.asyncio
async def test_file_node_without_a_line_is_stored():
    conn, _, edges = await _write(
        {
            "nodes": [
                {
                    "id": "schema",
                    "label": "schema.sql",
                    "file_type": "code",
                    "_origin": "ast",
                    "source_file": "schema.sql",
                    "source_location": None,
                },
                {
                    "id": "schema_users",
                    "label": "users",
                    "file_type": "code",
                    "_origin": "ast",
                    **_LOC,
                },
            ],
            "edges": [{"source": "schema", "target": "schema_users", "relation": "contains"}],
        }
    )
    assert _concept_names(conn) == ["schema.sql", "users"]
    edge_args = [a for s, a in conn.statements if "INSERT INTO opencg.relationship_edge" in s]
    assert [a[2] for a in edge_args] == ["defined_in"]
    assert edges == 1


@pytest.mark.asyncio
async def test_edge_from_a_node_that_is_not_stored_creates_nothing():
    conn, concepts, edges = await _write(
        {
            "nodes": [
                {"id": "mod", "label": "mod.py", "file_type": "code", "_origin": "ast", **_LOC}
            ],
            "edges": [{"source": "missing", "target": "os", "relation": "imports"}],
        }
    )
    assert _concept_names(conn) == ["mod.py"]
    assert (concepts, edges) == (1, 0)


@pytest.mark.asyncio
async def test_edge_to_a_blank_target_creates_nothing():
    conn, concepts, edges = await _write(
        {
            "nodes": [
                {"id": "mod", "label": "mod.py", "file_type": "code", "_origin": "ast", **_LOC}
            ],
            "edges": [{"source": "mod", "target": "  ", "relation": "imports"}],
        }
    )
    assert _concept_names(conn) == ["mod.py"]
    assert (concepts, edges) == (1, 0)


@pytest.mark.asyncio
async def test_rows_record_the_installed_graphifyy_release():
    installed = f"graphifyy/{importlib.metadata.version('graphifyy')}"
    conn, _, _ = await _write(
        {
            "nodes": [
                {"id": "a", "label": "A()", "file_type": "code", "_origin": "ast", **_LOC},
                {"id": "b", "label": "B()", "file_type": "code", "_origin": "ast", **_LOC},
            ],
            "edges": [{"source": "a", "target": "b", "relation": "calls"}],
        }
    )
    versions = {
        "concept": {a[7] for s, a in conn.statements if "INSERT INTO opencg.concept (" in s},
        "edge": {a[7] for s, a in conn.statements if "INSERT INTO opencg.relationship_edge" in s},
        "evidence": {
            a[3] for s, a in conn.statements if "INSERT INTO opencg.relationship_evidence" in s
        },
    }
    assert versions == {"concept": {installed}, "edge": {installed}, "evidence": {installed}}
