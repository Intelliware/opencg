from __future__ import annotations

import pytest
from opencg_ingestion import text_graph_writer
from opencg_ingestion.text_graph_writer import write_text_graph
from opencg_pipeline.storage.catalog import CatalogStore
from opencg_shared import ExtractionResult


class _Tx:
    def __init__(self, conn: _Conn) -> None:
        self._conn = conn

    async def __aenter__(self) -> _Conn:
        self._conn.tx_started = True
        return self._conn

    async def __aexit__(self, exc_type, exc, tb) -> None:
        self._conn.tx_finished = True
        self._conn.rolled_back = exc_type is not None


class _Conn:
    def __init__(
        self,
        returned_concepts: list[dict[str, str]] | None = None,
        returned_edges: list[dict[str, object]] | None = None,
    ) -> None:
        self.statements: list[tuple[str, tuple[object, ...]]] = []
        self.returned_concepts = list(returned_concepts or [])
        self.returned_edges = list(returned_edges or [])
        self.tx_started = False
        self.tx_finished = False
        self.rolled_back = False

    async def execute(self, sql: str, *args: object) -> None:
        self.statements.append((sql, args))

    async def fetchrow(self, sql: str, *args: object) -> dict[str, object]:
        self.statements.append((sql, args))
        if "INSERT INTO opencg.relationship_edge" in sql:
            if self.returned_edges:
                return self.returned_edges.pop(0)
            return {
                "edge_id": str(args[0]),
                "state": "candidate",
                "confidence": args[6],
            }
        if self.returned_concepts:
            return self.returned_concepts.pop(0)
        return {"concept_id": str(args[0]), "state": "candidate"}

    async def fetchval(self, sql: str, *args: object) -> object:
        self.statements.append((sql, args))
        if "parent_entity_id" in sql:
            return "doc-1"
        if "INSERT INTO opencg.graph_provenance " in sql:
            return len(self.statements)
        if "INSERT INTO opencg.concept_link " in sql:
            return str(args[0])
        return None

    async def fetch(self, sql: str, *args: object) -> list[dict[str, object]]:
        self.statements.append((sql, args))
        return []

    def transaction(self) -> _Tx:
        return _Tx(self)


class _Acquire:
    def __init__(self, conn: _Conn) -> None:
        self._conn = conn

    async def __aenter__(self) -> _Conn:
        return self._conn

    async def __aexit__(self, *exc: object) -> None:
        return None


class _Pool:
    def __init__(self, conn: _Conn) -> None:
        self._conn = conn

    def acquire(self) -> _Acquire:
        return _Acquire(self._conn)


BINDING = {"content_hash": "hash-1", "classification": "confidential:legal"}


def _catalog(conn: _Conn) -> CatalogStore:
    catalog = CatalogStore("postgresql://unused")
    catalog._pool = _Pool(conn)  # type: ignore[assignment]
    return catalog


def _result() -> ExtractionResult:
    return ExtractionResult.model_validate(
        {
            "concepts": [
                {
                    "name": " Prompt   Caching ",
                    "description": "Caches model prompts.",
                    "aliases": ["prompt cache"],
                },
                {"name": "Token Store"},
            ],
            "relations": [
                {
                    "from": "Prompt Caching",
                    "relation": "depends_on",
                    "to": "Token Store",
                    "evidence_span": "Prompt caching depends on the token store.",
                    "confidence": 0.9,
                }
            ],
        }
    )


@pytest.mark.asyncio
async def test_writes_normalized_concepts_edge_evidence_and_age():
    conn = _Conn()
    concepts, edges = await write_text_graph(
        catalog=_catalog(conn),
        tenant="default",
        chunk_entity_id="chunk-1",
        result=_result(),
        extractor_version="text-extractor/gemma3:4b",
        **BINDING,
    )

    assert (concepts, edges) == (2, 1)
    concept_insert = next(
        args for sql, args in conn.statements if "INSERT INTO opencg.concept" in sql
    )
    assert concept_insert[3] == "prompt caching"
    assert concept_insert[5] == ["prompt cache"]
    assert any("ag_catalog.cypher" in sql for sql, _ in conn.statements)
    assert any("INSERT INTO opencg.relationship_evidence" in sql for sql, _ in conn.statements)
    assert conn.tx_started and conn.tx_finished and not conn.rolled_back


@pytest.mark.asyncio
async def test_uses_authoritative_concept_ids_after_dedupe_conflict():
    conn = _Conn(
        returned_concepts=[
            {"concept_id": "existing-code-id", "state": "confirmed"},
            {"concept_id": "stored-token-id", "state": "candidate"},
        ],
        returned_edges=[
            {
                "edge_id": "existing-code-edge",
                "state": "confirmed",
                "confidence": 1.0,
            }
        ],
    )
    await write_text_graph(
        catalog=_catalog(conn),
        tenant="default",
        chunk_entity_id="chunk-1",
        result=_result(),
        extractor_version="text-extractor/test",
        **BINDING,
    )

    edge_insert = next(
        args for sql, args in conn.statements if "INSERT INTO opencg.relationship_edge" in sql
    )
    assert edge_insert[3:5] == ("existing-code-id", "stored-token-id")
    evidence_insert = next(
        args for sql, args in conn.statements if "INSERT INTO opencg.relationship_evidence" in sql
    )
    assert evidence_insert[0] == "existing-code-edge"
    reflected = [args[0] for sql, args in conn.statements if "MERGE (concept:Concept" in sql]
    assert '"concept_id": "existing-code-id"' in reflected[0]
    assert '"state": "confirmed"' in reflected[0]
    edge_reflection = next(
        args[0] for sql, args in conn.statements if "MERGE (source)-[edge:depends_on" in sql
    )
    assert '"edge_id": "existing-code-edge"' in edge_reflection
    assert '"state": "confirmed"' in edge_reflection


@pytest.mark.asyncio
async def test_re_extraction_keeps_a_rejected_candidate_tombstoned():
    # Pins today's behaviour (redesign-admin-graph-and-vectors, task 3.6): the
    # text writer's upsert never touches `state`, so a candidate rejected in
    # review (tombstoned) stays tombstoned when the same triple is extracted
    # again. It still gains the chunk as evidence, and the graph mirror keeps
    # the stored state.
    conn = _Conn(
        returned_edges=[{"edge_id": "rejected-edge", "state": "tombstoned", "confidence": 0.9}]
    )
    await write_text_graph(
        catalog=_catalog(conn),
        tenant="default",
        chunk_entity_id="chunk-1",
        result=_result(),
        extractor_version="text-extractor/test",
        **BINDING,
    )

    upsert = next(
        sql for sql, _ in conn.statements if "INSERT INTO opencg.relationship_edge" in sql
    )
    conflict = upsert.split("ON CONFLICT", 1)[1]
    assert "state" not in conflict.replace("RETURNING edge_id::text, state", "")
    evidence = next(
        args for sql, args in conn.statements if "INSERT INTO opencg.relationship_evidence" in sql
    )
    assert evidence[0] == "rejected-edge"
    edge_reflection = next(
        args[0] for sql, args in conn.statements if "MERGE (source)-[edge:depends_on" in sql
    )
    assert '"state": "tombstoned"' in edge_reflection


@pytest.mark.asyncio
async def test_invalid_vocabulary_name_rolls_back_transaction():
    conn = _Conn()
    result = _result()
    result.relations[0].relation = "not-valid"

    with pytest.raises(ValueError, match="invalid AGE edge label"):
        await write_text_graph(
            catalog=_catalog(conn),
            tenant="default",
            chunk_entity_id="chunk-1",
            result=result,
            extractor_version="text-extractor/test",
            **BINDING,
        )

    assert conn.rolled_back


@pytest.mark.asyncio
async def test_age_failure_rolls_back_transaction(monkeypatch):
    conn = _Conn()

    async def fail_age(*args, **kwargs):
        raise RuntimeError("AGE unavailable")

    monkeypatch.setattr(text_graph_writer, "reflect_edge", fail_age)

    with pytest.raises(RuntimeError, match="AGE unavailable"):
        await write_text_graph(
            catalog=_catalog(conn),
            tenant="default",
            chunk_entity_id="chunk-1",
            result=_result(),
            extractor_version="text-extractor/test",
            **BINDING,
        )

    assert conn.rolled_back


def _sql_index(conn: _Conn, needle: str) -> int:
    return next(i for i, (sql, _) in enumerate(conn.statements) if needle in sql)


def _args_of(conn: _Conn, needle: str) -> list[tuple[object, ...]]:
    return [args for sql, args in conn.statements if needle in sql]


@pytest.mark.asyncio
async def test_replaces_the_chunks_contribution_bound_to_its_revision():
    conn = _Conn()
    await write_text_graph(
        catalog=_catalog(conn),
        tenant="default",
        chunk_entity_id="chunk-1",
        result=_result(),
        extractor_version="text-extractor/v1/test",
        **BINDING,
    )

    # The chunk's earlier rows go first, in the same transaction.
    assert _args_of(conn, "DELETE FROM opencg.concept_source") == [("chunk-1",)]
    assert _args_of(conn, "DELETE FROM opencg.relationship_evidence") == [("chunk-1",)]
    first_insert = _sql_index(conn, "INSERT INTO opencg.concept (")
    assert _sql_index(conn, "DELETE FROM opencg.relationship_evidence") < first_insert

    sources = _args_of(conn, "INSERT INTO opencg.concept_source")
    # (tenant, concept_id, entity_id, name, description, aliases, symbol_id,
    #  symbol_kind, extractor_version, entity_content_hash, entity_classification)
    assert [(a[2], a[3], a[4], a[5]) for a in sources] == [
        ("chunk-1", "Prompt   Caching", "Caches model prompts.", ["prompt cache"]),
        ("chunk-1", "Token Store", None, []),
    ]
    assert all(a[9:] == ("hash-1", "confidential:legal") for a in sources)

    evidence = _args_of(conn, "INSERT INTO opencg.relationship_evidence")
    assert len(evidence) == 1
    assert evidence[0][1] == "chunk-1"
    assert evidence[0][5:] == ("hash-1", "confidential:legal")

    state = _args_of(conn, "INSERT INTO opencg.entity_graph_state")
    assert state == [("chunk-1", "hash-1", "confidential:legal", "text", "text-extractor/v1/test")]
    assert conn.tx_started and conn.tx_finished and not conn.rolled_back


@pytest.mark.asyncio
async def test_empty_result_still_clears_and_records_the_extraction():
    conn = _Conn()
    counts = await write_text_graph(
        catalog=_catalog(conn),
        tenant="default",
        chunk_entity_id="chunk-1",
        result=ExtractionResult(),
        extractor_version="text-extractor/v1/test",
        **BINDING,
    )

    assert counts == (0, 0)
    assert _args_of(conn, "DELETE FROM opencg.concept_source") == [("chunk-1",)]
    assert _args_of(conn, "DELETE FROM opencg.relationship_evidence") == [("chunk-1",)]
    assert not _args_of(conn, "INSERT INTO opencg.concept_source")
    assert _args_of(conn, "INSERT INTO opencg.entity_graph_state") == [
        ("chunk-1", "hash-1", "confidential:legal", "text", "text-extractor/v1/test")
    ]


@pytest.mark.asyncio
async def test_relation_only_endpoint_gets_a_name_only_source():
    conn = _Conn()
    result = ExtractionResult.model_validate(
        {
            "concepts": [{"name": "Payments API", "description": "Public API"}],
            "relations": [
                {
                    "from": "Payments API",
                    "relation": "depends_on",
                    "to": "Ledger",
                    "confidence": 0.8,
                }
            ],
        }
    )
    await write_text_graph(
        catalog=_catalog(conn),
        tenant="default",
        chunk_entity_id="chunk-1",
        result=result,
        extractor_version="text-extractor/v1/test",
        **BINDING,
    )

    sources = _args_of(conn, "INSERT INTO opencg.concept_source")
    ledger = next(a for a in sources if a[3] == "Ledger")
    assert ledger[4] is None and ledger[5] == []
    assert ledger[9:] == ("hash-1", "confidential:legal")


@pytest.mark.asyncio
async def test_repeated_relation_in_one_chunk_writes_one_evidence_row():
    conn = _Conn()
    result = _result()
    result.relations.append(result.relations[0].model_copy())
    await write_text_graph(
        catalog=_catalog(conn),
        tenant="default",
        chunk_entity_id="chunk-1",
        result=result,
        extractor_version="text-extractor/v1/test",
        **BINDING,
    )

    assert len(_args_of(conn, "INSERT INTO opencg.relationship_evidence")) == 1


def _provenance(conn: _Conn) -> list[tuple[object, ...]]:
    return [args for sql, args in conn.statements if "INSERT INTO opencg.graph_provenance (" in sql]


@pytest.mark.asyncio
async def test_each_concept_and_edge_gets_one_extraction_lineage_row_in_the_write():
    conn = _Conn()
    await write_text_graph(
        catalog=_catalog(conn),
        tenant="default",
        chunk_entity_id="chunk-1",
        result=_result(),
        extractor_version="text-extractor/v2/gemma4:31b",
        agent="model:ollama-cloud/gemma4:31b@text-extractor/v2",
        **BINDING,
    )
    rows = _provenance(conn)
    targets = sorted(str(args[1]) for args in rows)
    assert targets == ["concept", "concept", "edge"]
    assert {args[3] for args in rows} == {"extraction"}
    assert {args[5] for args in rows} == {"model:ollama-cloud/gemma4:31b@text-extractor/v2"}
    assert len({args[4] for args in rows}) == 1
    snapshots = [args for sql, args in conn.statements if "FROM opencg.entity e" in sql]
    assert snapshots and all(args[2] == ["chunk-1"] for args in snapshots)
    assert conn.tx_started and conn.tx_finished and not conn.rolled_back


@pytest.mark.asyncio
async def test_concepts_get_a_candidate_mentioned_in_link_to_the_chunks_document():
    conn = _Conn()
    await write_text_graph(
        catalog=_catalog(conn),
        tenant="default",
        chunk_entity_id="chunk-1",
        result=_result(),
        extractor_version="text-extractor/test",
        **BINDING,
    )
    links = [args for sql, args in conn.statements if "INSERT INTO opencg.concept_link " in sql]
    assert len(links) == 2
    assert all("doc-1" in args for args in links)
    evidence = [
        args for sql, args in conn.statements if "concept_link_evidence" in sql and "INSERT" in sql
    ]
    assert evidence and all("chunk-1" in args for args in evidence)


@pytest.mark.asyncio
async def test_lineage_rolls_back_with_a_failed_graph_write():
    conn = _Conn()
    result = _result()
    result.relations[0].relation = "not-valid"
    with pytest.raises(ValueError):
        await write_text_graph(
            catalog=_catalog(conn),
            tenant="default",
            chunk_entity_id="chunk-1",
            result=result,
            extractor_version="text-extractor/test",
            **BINDING,
        )
    assert _provenance(conn) and conn.rolled_back


@pytest.mark.asyncio
async def test_the_extractor_vocabulary_leaves_out_import_only_types():
    conn = _Conn()
    assert await text_graph_writer.load_vocabulary(_catalog(conn), "default") == []
    sql, args = conn.statements[-1]
    assert "deprecated_at IS NULL" in sql and "name <> ALL($1::text[])" in sql
    assert args == (["references"],)
