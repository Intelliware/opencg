"""The supersession lookup query (add-supersession-aware-retrieval, design D3 and D8).

The SQL itself was checked against Postgres 16 (tasks.md 3.3); these tests pin its
shape, its arguments and when each statement runs.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from opencg_pipeline.storage.catalog import (
    SUPERSESSION_DOCUMENTS_SQL,
    SUPERSESSION_LINKS_SQL,
    CatalogStore,
)


class _Acquire:
    def __init__(self, conn: _Conn) -> None:
        self._conn = conn

    async def __aenter__(self) -> _Conn:
        return self._conn

    async def __aexit__(self, *exc: object) -> None:
        return None


class _Conn:
    """Records SQL + args so tests can assert on what was sent."""

    def __init__(self, fetch_rows: list[list[dict[str, Any]]]) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self._fetch = list(fetch_rows)

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        self.calls.append((sql, args))
        return self._fetch.pop(0) if self._fetch else []


class _Pool:
    def __init__(self, conn: _Conn) -> None:
        self._conn = conn

    def acquire(self) -> _Acquire:
        return _Acquire(self._conn)


def _store_with(conn: _Conn) -> CatalogStore:
    store = CatalogStore("postgresql://unused")
    store._pool = _Pool(conn)  # type: ignore[assignment]
    return store


@pytest.mark.asyncio
async def test_lookup_with_no_candidates_runs_no_query():
    conn = _Conn([])
    assert await _store_with(conn).supersession_links(tenant="t", entity_ids=[]) == ({}, {})
    assert conn.calls == []


@pytest.mark.asyncio
async def test_lookup_reads_documents_then_their_successors():
    meta_old = json.dumps({"path": "fee-v1.md", "doc_id": "fee-v1", "superseded_by": ["fee"]})
    meta_new = json.dumps({"path": "fee.md", "doc_id": "fee", "supersedes": ["fee-v1"]})
    conn = _Conn(
        [
            [
                {"entity_id": "c-old", "document_id": "d-old", "metadata": meta_old},
                {"entity_id": "c-old-2", "document_id": "d-old", "metadata": meta_old},
                {"entity_id": "c-new", "document_id": "d-new", "metadata": meta_new},
            ],
            [
                {"document_id": "d-old", "successor_id": "d-new-b"},
                {"document_id": "d-old", "successor_id": "d-new"},
            ],
        ]
    )
    docs, succ = await _store_with(conn).supersession_links(
        tenant="t", entity_ids=["c-old", "c-old-2", "c-new", "c-plain"]
    )
    assert conn.calls[0] == (
        SUPERSESSION_DOCUMENTS_SQL,
        ("t", ["c-old", "c-old-2", "c-new", "c-plain"]),
    )
    assert conn.calls[1] == (SUPERSESSION_LINKS_SQL, ("t", ["d-new", "d-old"]))
    assert docs["c-old"] == {"document": "d-old", "doc_id": "fee-v1", "superseded_by": ["fee"]}
    assert "path" not in docs["c-new"]
    assert succ == {"d-old": ["d-new", "d-new-b"]}


@pytest.mark.asyncio
async def test_lookup_skips_links_when_no_document_can_be_superseded():
    meta = {"path": "x.md", "supersedes": ["old"]}  # no doc_id, no superseded_by
    conn = _Conn([[{"entity_id": "c", "document_id": "d", "metadata": meta}]])
    docs, succ = await _store_with(conn).supersession_links(tenant="t", entity_ids=["c"])
    assert len(conn.calls) == 1
    assert docs == {"c": {"document": "d", "supersedes": ["old"]}}
    assert succ == {}


def test_lookup_sql_applies_every_link_rule():
    docs = " ".join(SUPERSESSION_DOCUMENTS_SQL.split())
    assert "coalesce(e.parent_entity_id, e.entity_id)" in docs
    assert "d.parent_entity_id IS NULL AND d.tombstoned_at IS NULL" in docs
    links = " ".join(SUPERSESSION_LINKS_SQL.split())
    for rule in (
        "s.metadata @> jsonb_build_object('doc_id', ref.doc_id)",
        "jsonb_build_object('supersedes', jsonb_build_array(d.metadata->>'doc_id'))",
        "s.tenant = $1 AND s.parent_entity_id IS NULL",
        "s.tombstoned_at IS NULL",
        "s.entity_id <> d.entity_id",
        "s.source = d.source",
        "s.classification = d.classification",
        "split_part(s.source_uri, '/', 3) = d.repo",
        "s.source_uri ~ '^[^/]+://'",
        "CASE WHEN source_uri ~ '^[^/]+://' THEN split_part(source_uri, '/', 3) ELSE '' END",
        "d.repo <> ''",
        "NOT coalesce(d.metadata->'supersedes' ? (s.metadata->>'doc_id'), false)",
        "NOT coalesce(s.metadata->'superseded_by' ? (d.metadata->>'doc_id'), false)",
    ):
        assert rule in links, rule
