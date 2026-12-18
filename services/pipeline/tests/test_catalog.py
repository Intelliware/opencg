from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from opencg_pipeline.storage.catalog import CatalogStore


class _Acquire:
    def __init__(self, conn: _Conn) -> None:
        self._conn = conn

    async def __aenter__(self) -> _Conn:
        return self._conn

    async def __aexit__(self, *exc: object) -> None:
        return None


class _Conn:
    """Records SQL + args so tests can assert on what was sent."""

    def __init__(
        self,
        *,
        fetch_rows: list[list[dict[str, Any]]] | None = None,
        fetchrow_rows: list[dict[str, Any] | None] | None = None,
        fetchval_rows: list[Any] | None = None,
    ) -> None:
        self.calls: list[tuple[str, str, tuple[Any, ...]]] = []
        self._fetch = list(fetch_rows or [])
        self._fetchrow = list(fetchrow_rows or [])
        self._fetchval = list(fetchval_rows or [])

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        self.calls.append(("fetch", sql, args))
        return self._fetch.pop(0) if self._fetch else []

    async def fetchrow(self, sql: str, *args: Any) -> dict[str, Any] | None:
        self.calls.append(("fetchrow", sql, args))
        return self._fetchrow.pop(0) if self._fetchrow else None

    async def fetchval(self, sql: str, *args: Any) -> Any:
        self.calls.append(("fetchval", sql, args))
        return self._fetchval.pop(0) if self._fetchval else None

    async def execute(self, sql: str, *args: Any) -> None:
        self.calls.append(("execute", sql, args))

    def transaction(self) -> _Tx:
        return _Tx()


class _Tx:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *exc: object) -> None:
        return None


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
async def test_list_entities_no_filters():
    conn = _Conn(
        fetch_rows=[
            [
                {
                    "entity_id": "e1",
                    "tenant": "default",
                    "source": "git",
                    "source_uri": "git://x/README.md",
                    "title": "README.md",
                    "classification": "internal",
                    "freshness_state": "fresh",
                    "updated_at": datetime(2026, 6, 11),
                    "tombstoned_at": None,
                }
            ]
        ],
        fetchval_rows=[1],
    )
    rows, total = await _store_with(conn).list_entities(
        tenant="default", classifications={"public", "internal"}
    )

    assert total == 1
    assert rows[0]["entity_id"] == "e1"

    list_sql = conn.calls[0][1]
    assert "tenant = $1" in list_sql
    assert "classification = ANY($2::text[])" in list_sql
    assert "source = " not in list_sql
    # Pagination params come after the tenant and entitled classifications.
    assert conn.calls[0][2] == ("default", ["internal", "public"], 50, 0)


@pytest.mark.asyncio
async def test_list_entities_all_filters_param_ordering():
    conn = _Conn(fetch_rows=[[]], fetchval_rows=[0])
    await _store_with(conn).list_entities(
        tenant="default",
        source="git",
        classification="internal",
        freshness_state="fresh",
        classifications={"public", "internal"},
        limit=10,
        offset=20,
    )

    sql, args = conn.calls[0][1], conn.calls[0][2]
    assert "classification = ANY($2::text[])" in sql
    assert "source = $3" in sql
    assert "classification = $4" in sql
    assert "freshness_state = $5" in sql
    assert "LIMIT $6 OFFSET $7" in sql
    assert args == ("default", ["internal", "public"], "git", "internal", "fresh", 10, 20)


@pytest.mark.asyncio
async def test_list_entities_count_uses_the_same_entitled_filter():
    """`total` counts eligible rows only: the count query carries the same set."""
    conn = _Conn(fetch_rows=[[]], fetchval_rows=[5600])
    _, total = await _store_with(conn).list_entities(
        tenant="default", classifications=["public", "internal"], limit=50, offset=100
    )

    assert total == 5600
    kind, count_sql, count_args = conn.calls[1]
    assert kind == "fetchval"
    assert "count(*)" in count_sql
    assert "classification = ANY($2::text[])" in count_sql
    assert count_args == ("default", ["internal", "public"])


@pytest.mark.asyncio
async def test_list_entities_sorts_stably_with_an_entity_id_tie_breaker():
    conn = _Conn(fetch_rows=[[]], fetchval_rows=[0])
    await _store_with(conn).list_entities(tenant="default", classifications={"internal"})

    assert "ORDER BY updated_at DESC, entity_id" in conn.calls[0][1]


@pytest.mark.asyncio
async def test_count_entities_by_source_groups_visible_rows():
    conn = _Conn(fetch_rows=[[{"source": "git", "count": 5600}, {"source": "wiki", "count": 3}]])
    rows = await _store_with(conn).count_entities_by_source(
        tenant="default", classifications={"public", "internal"}
    )

    assert rows == [{"source": "git", "count": 5600}, {"source": "wiki", "count": 3}]
    assert len(conn.calls) == 1
    kind, sql, args = conn.calls[0]
    assert kind == "fetch"
    assert "classification = ANY($2::text[])" in sql
    assert "GROUP BY source" in sql
    assert "ORDER BY count DESC, source" in sql
    # Same rows as an unfiltered list: tombstoned rows are counted too.
    assert "tombstoned_at" not in sql
    assert args == ("default", ["internal", "public"])


@pytest.mark.asyncio
async def test_entity_states_reads_tenant_and_tombstone_by_id_alone():
    when = datetime(2026, 1, 1, tzinfo=UTC)
    conn = _Conn(
        fetch_rows=[
            [
                {
                    "entity_id": "a",
                    "tenant": "acme",
                    "tombstoned_at": None,
                    "classification": "public",
                },
                {
                    "entity_id": "b",
                    "tenant": "default",
                    "tombstoned_at": when,
                    "classification": "internal",
                },
            ]
        ]
    )
    states = await _store_with(conn).entity_states(entity_ids=["a", "b"])

    assert states == {"a": ("acme", None, "public"), "b": ("default", when, "internal")}
    _, sql, args = conn.calls[0]
    # Not tenant-filtered, by design: the caller compares each row's tenant.
    assert "tenant = $" not in sql and "tombstoned_at IS NULL" not in sql
    assert "entity_id = ANY($1::uuid[])" in sql
    assert args == (["a", "b"],)


@pytest.mark.asyncio
async def test_entity_states_empty_input_skips_the_database():
    store = CatalogStore("postgresql://unused")
    assert await store.entity_states(entity_ids=[]) == {}


@pytest.mark.asyncio
async def test_get_entity_with_lineage_parent_and_children():
    parent_id = "p1"
    chunk_row = {
        "entity_id": "c1",
        "tenant": "default",
        "source": "git",
        "source_uri": "git://x/file#chunk=0",
        "source_revision": "abc",
        "parent_entity_id": parent_id,
        "title": "file (chunk 0)",
        "body": "chunk body",
        "content_hash": "h",
        "classification": "internal",
        "freshness_state": "fresh",
        "metadata": json.dumps({"chunk_index": 0}),
        "created_at": datetime(2026, 6, 11),
        "updated_at": datetime(2026, 6, 11),
        "ingested_at": datetime(2026, 6, 11),
        "last_verified_at": datetime(2026, 6, 11),
        "tombstoned_at": None,
    }
    parent_ref = {"entity_id": parent_id, "title": "file", "source_uri": "git://x/file"}
    conn = _Conn(
        fetchrow_rows=[chunk_row, parent_ref],
        fetch_rows=[[]],  # no children
    )
    out = await _store_with(conn).get_entity_with_lineage(tenant="default", entity_id="c1")

    assert out is not None
    assert out["entity_id"] == "c1"
    # Metadata is decoded from JSON string into dict.
    assert out["metadata"] == {"chunk_index": 0}
    assert out["lineage"]["parent"]["entity_id"] == parent_id
    assert out["lineage"]["children"] == []


@pytest.mark.asyncio
async def test_get_entity_with_lineage_parent_with_chunks():
    parent_row = {
        "entity_id": "p1",
        "tenant": "default",
        "source": "git",
        "source_uri": "git://x/file",
        "source_revision": "abc",
        "parent_entity_id": None,
        "title": "file",
        "body": "full body",
        "content_hash": "h",
        "classification": "internal",
        "freshness_state": "fresh",
        "metadata": "{}",
        "created_at": datetime(2026, 6, 11),
        "updated_at": datetime(2026, 6, 11),
        "ingested_at": datetime(2026, 6, 11),
        "last_verified_at": datetime(2026, 6, 11),
        "tombstoned_at": None,
    }
    children = [
        {"entity_id": "c1", "title": "file (chunk 0)", "source_uri": "git://x/file#chunk=0"},
        {"entity_id": "c2", "title": "file (chunk 1)", "source_uri": "git://x/file#chunk=1"},
    ]
    conn = _Conn(fetchrow_rows=[parent_row], fetch_rows=[children])

    out = await _store_with(conn).get_entity_with_lineage(tenant="default", entity_id="p1")

    assert out is not None
    assert out["lineage"]["parent"] is None
    assert len(out["lineage"]["children"]) == 2
    assert out["lineage"]["children"][0]["entity_id"] == "c1"


@pytest.mark.asyncio
async def test_get_entity_with_lineage_missing_returns_none():
    conn = _Conn(fetchrow_rows=[None])
    out = await _store_with(conn).get_entity_with_lineage(tenant="default", entity_id="missing")
    assert out is None


@pytest.mark.asyncio
async def test_tombstone_idempotent_uses_coalesce():
    conn = _Conn(
        fetchrow_rows=[
            {
                "entity_id": "e1",
                "tenant": "default",
                "source": "git",
                "source_uri": "git://x/y",
                "title": "y",
                "classification": "internal",
                "freshness_state": "fresh",
                "updated_at": datetime(2026, 6, 11),
                "tombstoned_at": datetime(2026, 6, 11),
            }
        ]
    )
    out = await _store_with(conn).tombstone(tenant="default", entity_id="e1")
    assert out is not None and out["tombstoned_at"] is not None
    # COALESCE means re-tombstoning preserves the original timestamp.
    assert "COALESCE(tombstoned_at, now())" in conn.calls[0][1]


@pytest.mark.asyncio
async def test_tombstone_missing_returns_none():
    conn = _Conn(fetchrow_rows=[None])
    out = await _store_with(conn).tombstone(tenant="default", entity_id="missing")
    assert out is None


@pytest.mark.asyncio
async def test_get_entity_access_fields_selects_four_columns_without_tombstone_filter():
    row = {
        "entity_id": "e1",
        "classification": "confidential:legal",
        "source": "git",
        "source_uri": "git://x/contract.md",
    }
    conn = _Conn(fetchrow_rows=[row])
    out = await _store_with(conn).get_entity_access_fields(tenant="default", entity_id="e1")
    assert out == row
    kind, sql, args = conn.calls[0]
    assert kind == "fetchrow"
    assert args == ("default", "e1")
    lower = sql.lower()
    assert "tombstoned_at" not in lower
    assert "title" not in lower
    assert "body" not in lower


@pytest.mark.asyncio
async def test_get_entity_access_fields_missing_returns_none():
    conn = _Conn(fetchrow_rows=[None])
    out = await _store_with(conn).get_entity_access_fields(tenant="default", entity_id="missing")
    assert out is None


@pytest.mark.asyncio
async def test_tombstone_binds_expected_classification_only_when_given():
    conn_without = _Conn(fetchrow_rows=[None])
    await _store_with(conn_without).tombstone(tenant="default", entity_id="e1")
    _, sql_without, args_without = conn_without.calls[0]
    assert "classification =" not in sql_without
    assert args_without == ("default", "e1")

    called = False

    async def on_conn(_conn):
        nonlocal called
        called = True

    conn_with = _Conn(
        fetchrow_rows=[
            {
                "entity_id": "e1",
                "tenant": "default",
                "source": "git",
                "source_uri": "git://x/y",
                "title": "y",
                "classification": "internal",
                "freshness_state": "fresh",
                "updated_at": datetime(2026, 6, 11),
                "tombstoned_at": datetime(2026, 6, 11),
            }
        ]
    )
    out = await _store_with(conn_with).tombstone(
        tenant="default",
        entity_id="e1",
        expected_classification="internal",
        on_conn=on_conn,
    )
    assert out is not None
    assert called is True
    _, sql_with, args_with = conn_with.calls[0]
    assert "AND classification = $3" in sql_with
    assert args_with == ("default", "e1", "internal")


@pytest.mark.asyncio
async def test_tombstone_classification_mismatch_returns_none_and_skips_on_conn():
    called = False

    async def on_conn(_conn):
        nonlocal called
        called = True

    conn = _Conn(fetchrow_rows=[None])
    out = await _store_with(conn).tombstone(
        tenant="default",
        entity_id="e1",
        expected_classification="internal",
        on_conn=on_conn,
    )
    assert out is None
    assert called is False


@pytest.mark.asyncio
async def test_tombstone_without_guard_keeps_the_admin_sql():
    conn = _Conn(fetchrow_rows=[None])
    await _store_with(conn).tombstone(tenant="default", entity_id="e1")
    _, sql, args = conn.calls[0]
    assert "updated_at <" not in sql and "tombstoned_at IS NULL" not in sql
    assert args == ("default", "e1")


@pytest.mark.asyncio
async def test_tombstone_written_before_guards_live_older_rows_only():
    started = datetime(2026, 12, 10, 12, 0)
    conn = _Conn(fetchrow_rows=[None])
    audited: list[object] = []

    async def on_conn(c):
        audited.append(c)

    out = await _store_with(conn).tombstone(
        tenant="default", entity_id="e1", on_conn=on_conn, written_before=started
    )
    _, sql, args = conn.calls[0]
    assert "AND tombstoned_at IS NULL AND updated_at < $3" in sql
    assert args == ("default", "e1", started)
    # A row rewritten (or tombstoned) since is not updated, so no audit row.
    assert out is None and audited == []


@pytest.mark.asyncio
async def test_tombstone_runs_on_conn_inside_the_update_transaction():
    conn = _Conn(fetchrow_rows=[{"entity_id": "e1", "tombstoned_at": datetime(2026, 12, 10)}])
    audited: list[object] = []

    async def on_conn(c):
        audited.append(c)

    await _store_with(conn).tombstone(
        tenant="default", entity_id="e1", on_conn=on_conn, written_before=datetime(2026, 12, 11)
    )
    assert audited == [conn]


@pytest.mark.asyncio
async def test_now_reads_the_database_clock():
    started = datetime(2026, 12, 10, 12, 0)
    conn = _Conn(fetchval_rows=[started])
    assert await _store_with(conn).now() == started
    assert conn.calls[0][1] == "SELECT now()"


@pytest.mark.asyncio
async def test_stale_entities_is_prefix_scoped_live_and_chunks_first():
    started = datetime(2026, 12, 10, 12, 0)
    conn = _Conn(
        fetch_rows=[
            [
                {"entity_id": "c1", "parent_entity_id": "p1"},
                {"entity_id": "p1", "parent_entity_id": None},
            ]
        ]
    )
    rows = await _store_with(conn).stale_entities(
        tenant="default", source="git", uri_prefix="git://my_repo%/", written_before=started
    )
    assert rows == [("c1", "p1"), ("p1", None)]
    _, sql, args = conn.calls[0]
    # starts_with takes `_` and `%` literally; LIKE would read them as wildcards.
    assert "starts_with(source_uri, $3)" in sql and "LIKE" not in sql
    assert "tombstoned_at IS NULL" in sql and "updated_at < $4" in sql
    assert "ORDER BY (parent_entity_id IS NULL), entity_id" in sql
    assert args == ("default", "git", "git://my_repo%/", started)


@pytest.mark.asyncio
async def test_tombstoned_chunk_ids_is_prefix_scoped():
    conn = _Conn(fetch_rows=[[{"entity_id": "c1"}, {"entity_id": "c2"}]])
    ids = await _store_with(conn).tombstoned_chunk_ids(
        tenant="default", source="git", uri_prefix="git://a_b/"
    )
    assert ids == ["c1", "c2"]
    _, sql, args = conn.calls[0]
    assert "tenant = $1 AND source = $2" in sql
    assert "starts_with(source_uri, $3)" in sql and "LIKE" not in sql
    assert "parent_entity_id IS NOT NULL" in sql and "tombstoned_at IS NOT NULL" in sql
    assert args == ("default", "git", "git://a_b/")


@pytest.mark.asyncio
async def test_get_evidence_chunks_returns_entity_refs():
    conn = _Conn(
        fetch_rows=[
            [
                {
                    "entity_id": "chunk-1",
                    "title": "README (chunk 0)",
                    "source_uri": "git://repo/README.md#chunk=0",
                }
            ]
        ]
    )
    rows = await _store_with(conn).get_evidence_chunks(tenant="default", edge_id="edge-1")

    assert rows == [
        {
            "entity_id": "chunk-1",
            "title": "README (chunk 0)",
            "source_uri": "git://repo/README.md#chunk=0",
        }
    ]
    assert conn.calls[0][2] == ("default", "edge-1")


@pytest.mark.asyncio
async def test_live_entity_ids_returns_untombstoned_subset():
    conn = _Conn(fetch_rows=[[{"entity_id": "a"}]])
    live = await _store_with(conn).live_entity_ids(tenant="default", entity_ids=["a", "b", "c"])

    assert live == {"a"}
    kind, sql, args = conn.calls[0]
    assert kind == "fetch"
    assert "entity_id = ANY($2::uuid[])" in sql
    assert "tombstoned_at IS NULL" in sql
    assert args == ("default", ["a", "b", "c"])


@pytest.mark.asyncio
async def test_live_entity_ids_empty_input_skips_the_database():
    store = CatalogStore("postgresql://unused")
    assert await store.live_entity_ids(tenant="default", entity_ids=[]) == set()


# --- coverage term support (add-answerability-check, design D2) ---------------


@pytest.mark.asyncio
async def test_query_term_support_binds_query_texts_and_limit():
    conn = _Conn(
        fetch_rows=[[{"token": "Kestrel", "fragments": 0}, {"token": "fee", "fragments": 2}]]
    )
    store = _store_with(conn)
    rows = await store.query_term_support(
        query="What is the Kestrel fee?", texts=["Fees\nThe fee is $45.", "fee table"], max_terms=32
    )
    assert rows == [("Kestrel", 0), ("fee", 2)]
    (kind, sql, args) = conn.calls[0]
    assert kind == "fetch"
    assert args == ("What is the Kestrel fee?", ["Fees\nThe fee is $45.", "fee table"], 32)
    # The query's words, English stemming, one entry per stem, query order.
    assert "ts_debug('english', $1) WITH ORDINALITY" in sql
    assert "DISTINCT ON (d.lexemes[1])" in sql
    assert "cardinality(d.lexemes) > 0" in sql
    assert "LIMIT $3" in sql
    assert "ORDER BY p.ord" in sql
    # Hyphenated words and URLs count by their parts only.
    assert "d.alias NOT IN ('asciihword', 'hword', 'numhword', 'url')" in sql
    # Only the texts passed in are matched: no table is read.
    assert "to_tsvector('english', f)" in sql
    assert "unnest($2::text[])" in sql
    assert "opencg.entity" not in sql
    # Every term comes back, with zero when no text contains it: count(*) would count
    # the LEFT JOIN's null row as one fragment.
    assert "LEFT JOIN fragments fr ON p.lexeme = ANY(fr.lexemes)" in sql
    assert "count(fr.lexemes) AS fragments" in sql
    assert "count(*)" not in sql


# --- keyword leg SQL (improve-retrieval-basics, design D1, D2, D6) ------------

from opencg_pipeline.storage.catalog import lexical_search_sql  # noqa: E402


def _lex(**overrides):
    kwargs = {
        "tenant": "default",
        "query": "mortgage rates",
        "limit": 30,
        "chunks_only": True,
        "english": True,
        "filters": None,
    } | overrides
    return lexical_search_sql(**kwargs)


def test_lexical_sql_default_is_chunks_only_any_term_english():
    sql, args = _lex()
    assert args == ["default", "mortgage rates", 30]
    assert "parent_entity_id IS NOT NULL" in sql
    assert "search_tsv @@" in sql
    assert "ts_rank_cd(search_tsv" in sql
    assert "to_tsvector('english', $2)" in sql
    assert "'simple', coalesce(title" not in sql
    assert "body % $2" in sql  # trigram fallback kept


def test_lexical_sql_takes_lexemes_as_they_are():
    sql, _ = _lex()
    # to_tsquery would split '/a/b?key=foo' into a phrase; a ::tsquery cast doesn't.
    assert "to_tsquery(" not in sql
    assert "' | ')::tsquery" in sql
    assert "replace(replace(l, '\\', '\\\\'), '''', '''''')" in sql


def test_lexical_sql_ranks_distinct_terms_before_ts_rank_cd():
    sql, _ = _lex()
    order = sql.split("ORDER BY", 1)[1]
    matched = "length(search_tsv) - length(ts_delete(search_tsv, (SELECT lexemes FROM q)))"
    assert order.index(matched) < order.index("rank DESC")


def test_lexical_sql_title_trigram_can_use_its_index():
    for english in (True, False):
        sql, _ = _lex(english=english)
        assert "OR title % $2)" in sql
        assert "coalesce(title,'') % $2" not in sql


def test_lexical_sql_switches_off_restore_the_old_query():
    sql, _ = _lex(chunks_only=False, english=False)
    assert "parent_entity_id" not in sql
    assert "search_tsv" not in sql
    assert "plainto_tsquery('simple', $2)" in sql
    assert "to_tsvector('simple', coalesce(title,'') || ' ' || body)" in sql
    assert "ORDER BY rank DESC NULLS LAST" in sql


def test_lexical_sql_filters_bind_as_text_arrays():
    sql, args = _lex(filters={"source": ["git"], "classification": ["public", "internal"]})
    assert args[3:] == [["git"], ["public", "internal"]]
    assert "source = ANY($4::text[])" in sql
    assert "classification = ANY($5::text[])" in sql


def _entity_row(**overrides: Any) -> dict[str, Any]:
    row = {
        "entity_id": "new-id",
        "source": "git",
        "source_uri": "git://x/doc.md#chunk=0",
        "body": "text",
        "content_hash": "h2",
        "classification": "public",
    }
    row.update(overrides)
    return row


def _graph_deletes(conn: _Conn) -> list[tuple[str, tuple[Any, ...]]]:
    return [(sql, args) for kind, sql, args in conn.calls if sql.lstrip().startswith("DELETE")]


@pytest.mark.asyncio
async def test_insert_entity_content_change_deletes_graph_contributions():
    previous = {"entity_id": "kept-id", "content_hash": "h1", "classification": "public"}
    conn = _Conn(fetchrow_rows=[previous])
    changed = await _store_with(conn).insert_entity(tenant="default", **_entity_row())

    assert changed.changed is True
    deletes = _graph_deletes(conn)
    assert [sql for sql, _ in deletes] == [
        "DELETE FROM opencg.concept_source WHERE entity_id = $1",
        "DELETE FROM opencg.relationship_evidence WHERE entity_id = $1",
        "DELETE FROM opencg.entity_graph_state WHERE entity_id = $1",
    ]
    # The upsert keeps the stored entity id, so the deletes use it.
    assert all(args == ("kept-id",) for _, args in deletes)
    assert "FOR UPDATE" in conn.calls[0][1]


@pytest.mark.asyncio
async def test_insert_entity_classification_change_deletes_graph_contributions():
    previous = {
        "entity_id": "kept-id",
        "content_hash": "h2",
        "classification": "confidential:legal",
    }
    conn = _Conn(fetchrow_rows=[previous])
    changed = await _store_with(conn).insert_entity(tenant="default", **_entity_row())

    assert changed.changed is True
    assert len(_graph_deletes(conn)) == 3


@pytest.mark.asyncio
async def test_insert_entity_unchanged_reingest_keeps_graph_contributions():
    previous = {"entity_id": "kept-id", "content_hash": "h2", "classification": "public"}
    conn = _Conn(fetchrow_rows=[previous])
    changed = await _store_with(conn).insert_entity(tenant="default", **_entity_row())

    assert changed.changed is False
    assert _graph_deletes(conn) == []


@pytest.mark.asyncio
async def test_insert_entity_new_row_deletes_nothing():
    conn = _Conn(fetchrow_rows=[None])
    changed = await _store_with(conn).insert_entity(tenant="default", **_entity_row())

    assert changed.changed is False
    assert _graph_deletes(conn) == []
    upsert = next(args for kind, sql, args in conn.calls if "INSERT INTO opencg.entity" in sql)
    assert upsert[9] == "public"


@pytest.mark.asyncio
async def test_live_child_ids_reads_live_chunks_of_one_parent():
    conn = _Conn(fetch_rows=[[{"entity_id": "c1"}, {"entity_id": "c2"}]])
    store = _store_with(conn)
    ids = await store.live_child_ids(tenant="t", parent_entity_id="p")
    assert ids == ["c1", "c2"]
    ((kind, sql, args),) = conn.calls
    assert kind == "fetch"
    assert "parent_entity_id = $2::uuid" in sql
    assert "tombstoned_at IS NULL" in sql
    assert args == ("t", "p")


# --- descriptions (add-entity-descriptions) -----------------------------------


def _upsert(conn: _Conn) -> tuple[str, str, tuple[Any, ...]]:
    return next(c for c in conn.calls if c[0] == "execute" and "INSERT INTO opencg.entity" in c[1])


@pytest.mark.asyncio
async def test_insert_entity_binds_description_and_owner():
    conn = _Conn()
    await _store_with(conn).insert_entity(
        tenant="default",
        entity_id="e1",
        source="git",
        source_uri="git://x/policy.md",
        title="P",
        body="b",
        content_hash="h",
        owner="Chief Human Resources Officer",
        description="How employees report suspected wrongdoing.",
        metadata={"description_source": "front_matter", "front_matter": {"doc_type": "policy"}},
    )
    kind, sql, args = _upsert(conn)
    assert kind == "execute"
    assert "owner, metadata, description" in sql
    assert args[10] == "Chief Human Resources Officer"
    assert json.loads(args[11])["front_matter"] == {"doc_type": "policy"}  # JSONB as a string
    assert args[12] == "How employees report suspected wrongdoing."


@pytest.mark.asyncio
async def test_insert_entity_upsert_keeps_an_edited_description():
    conn = _Conn()
    await _store_with(conn).insert_entity(
        tenant="default", entity_id="e1", source="git", source_uri="u", body="b", content_hash="h"
    )
    sql = _upsert(conn)[1]
    edited = "opencg.entity.metadata->>'description_source' = 'edited'"
    assert f"description = CASE WHEN {edited}" in sql
    assert "THEN opencg.entity.description" in sql
    assert "ELSE EXCLUDED.description END" in sql
    # The edit keys survive; the rule's text and source are refreshed beside them.
    assert "'description_derived_source', EXCLUDED.metadata->'description_source'" in sql
    assert "'description_edited_by', opencg.entity.metadata->'description_edited_by'" in sql
    assert "owner = EXCLUDED.owner" in sql
    assert _upsert(conn)[2][12] is None  # no description given


@pytest.mark.asyncio
async def test_list_entities_selects_description_owner_and_doc_type_without_body():
    conn = _Conn(fetch_rows=[[]], fetchval_rows=[0])
    await _store_with(conn).list_entities(tenant="default", classifications=["internal"])
    sql = conn.calls[0][1]
    assert "description, owner, metadata->'front_matter'->>'doc_type' AS doc_type" in sql
    assert "body" not in sql


@pytest.mark.asyncio
async def test_detail_and_lineage_select_descriptions():
    row = {"entity_id": "p1", "parent_entity_id": "p0", "metadata": "{}", "description": "d"}
    conn = _Conn(fetchrow_rows=[row, {"entity_id": "p0", "description": "pd"}], fetch_rows=[[]])
    out = await _store_with(conn).get_entity_with_lineage(tenant="default", entity_id="p1")
    entity_sql, parent_sql, children_sql = (c[1] for c in conn.calls)
    assert "description, owner" in entity_sql
    assert "AS doc_type" in entity_sql
    assert "source_uri, description" in parent_sql
    assert "source_uri, description" in children_sql
    assert out["lineage"]["parent"]["description"] == "pd"


def _edit_conn(description: str | None, metadata: dict[str, Any]) -> _Conn:
    return _Conn(
        fetchrow_rows=[
            {"description": description, "metadata": json.dumps(metadata)},
            {"entity_id": "e1", "description": "returned"},
        ]
    )


@pytest.mark.asyncio
async def test_edit_description_updates_and_logs_in_one_transaction():
    conn = _edit_conn(
        "A", {"path": "p.md", "description_source": "front_matter", "description_derived": "A"}
    )
    hooked: list[Any] = []

    async def on_conn(c):
        hooked.append(c)

    out = await _store_with(conn).edit_description(
        tenant="default",
        entity_id="e1",
        text="B",
        principal="alice",
        correlation_id="corr-1",
        on_conn=on_conn,
    )
    assert out == {"entity_id": "e1", "description": "returned"}
    select, update, log = conn.calls
    assert "FOR UPDATE" in select[1]
    assert update[1].strip().startswith("UPDATE opencg.entity")
    assert update[2][2] == "B"
    meta = json.loads(update[2][3])
    assert meta["description_source"] == "edited"
    assert meta["description_derived_source"] == "front_matter"
    assert meta["description_edited_by"] == "alice"
    assert meta["description_edited_at"]
    assert meta["description_derived"] == "A"
    assert "INSERT INTO opencg.entity_edit_log" in log[1]
    assert log[2] == ("default", "e1", "A", "B", "alice", "corr-1")
    assert hooked == [conn]


@pytest.mark.asyncio
async def test_edit_description_reset_restores_the_derived_text_and_source():
    conn = _edit_conn(
        "B",
        {
            "description_source": "edited",
            "description_derived": "A",
            "description_derived_source": "first_paragraph",
            "description_edited_by": "alice",
            "description_edited_at": "2026-12-11T00:00:00+00:00",
        },
    )
    await _store_with(conn).edit_description(
        tenant="default", entity_id="e1", text=None, principal="bob", correlation_id=None
    )
    _, update, log = conn.calls
    assert update[2][2] == "A"
    assert json.loads(update[2][3]) == {
        "description_source": "first_paragraph",
        "description_derived": "A",
    }
    assert log[2][2:5] == ("B", "A", "bob")


@pytest.mark.asyncio
async def test_edit_description_reset_without_a_derived_source_drops_it():
    conn = _edit_conn(
        "B",
        {
            "description_source": "edited",
            "description_derived": None,
            "description_derived_source": None,
        },
    )
    await _store_with(conn).edit_description(
        tenant="default", entity_id="e1", text=None, principal="bob", correlation_id=None
    )
    update = conn.calls[1]
    assert update[2][2] is None
    assert "description_source" not in json.loads(update[2][3])


@pytest.mark.asyncio
async def test_edit_description_missing_row_returns_none():
    conn = _Conn(fetchrow_rows=[None])
    out = await _store_with(conn).edit_description(
        tenant="default", entity_id="nope", text="B", principal="a", correlation_id=None
    )
    assert out is None
    assert len(conn.calls) == 1  # no update, no log row


# --- understandings and ratings (add-document-understanding, design D7) -------

from datetime import timedelta  # noqa: E402
from decimal import ROUND_HALF_UP, Decimal  # noqa: E402

from opencg_pipeline.storage.catalog import (  # noqa: E402
    LIST_ORDERS,
    RatingConflict,
    understanding_hash,
)


class _RatingDb(_Conn):
    """A stateful fake for one entity and its ratings.

    It interprets the statements the rating and understanding paths send, so
    the scenarios can be checked end to end; the SQL text is checked separately.
    """

    def __init__(self, *, understanding: str | None = "Text one.", **entity: Any) -> None:
        super().__init__()
        self.entity: dict[str, Any] = {
            "parent_entity_id": None,
            "tombstoned_at": None,
            "understanding": understanding,
            "understanding_meta": (
                {"understanding_hash": understanding_hash(understanding)} if understanding else None
            ),
            "quality_score": None,
            "quality_rating_count": 0,
            **entity,
        }
        self.ratings: list[dict[str, Any]] = []
        self._clock = datetime(2026, 12, 11, tzinfo=UTC)

    async def fetchrow(self, sql: str, *args: Any) -> dict[str, Any] | None:
        self.calls.append(("fetchrow", sql, args))
        if "FOR UPDATE" in sql and "understanding_hash" in sql:
            return {
                "understanding_hash": (self.entity["understanding_meta"] or {}).get(
                    "understanding_hash"
                )
            }
        if "FOR UPDATE" in sql:
            return {
                k: self.entity[k] for k in ("parent_entity_id", "tombstoned_at", "understanding")
            }
        if sql.strip().startswith("INSERT INTO opencg.understanding_rating"):
            tenant, entity_id, h, principal, score, comment, corr = args
            self._clock += timedelta(seconds=1)
            row = {
                "understanding_hash": h,
                "principal_id": principal,
                "score": score,
                "comment": comment,
                "created_at": self._clock,
            }
            self.ratings.append(row)
            return {"score": score, "comment": comment, "created_at": self._clock}
        if "WITH latest AS" in sql:
            h = args[2]
            latest: dict[str, int] = {}
            for r in sorted(self.ratings, key=lambda r: r["created_at"]):
                if r["understanding_hash"] == h:
                    latest[r["principal_id"]] = r["score"]
            if latest:
                mean = Decimal(sum(latest.values())) / len(latest)
                score = mean.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            else:
                score = None
            self.entity["quality_score"] = score
            self.entity["quality_rating_count"] = len(latest)
            return {"quality_score": score, "quality_rating_count": len(latest)}
        raise AssertionError(f"unexpected fetchrow: {sql}")

    async def execute(self, sql: str, *args: Any) -> None:
        self.calls.append(("execute", sql, args))
        if "SET understanding = $3" in sql:
            self.entity["understanding"] = args[2]
            self.entity["understanding_meta"] = json.loads(args[3])
            return
        raise AssertionError(f"unexpected execute: {sql}")


async def _rate(store: CatalogStore, principal: str, score: int, comment: str | None = None):
    return await store.rate_understanding(
        tenant="default",
        entity_id="e1",
        principal=principal,
        score=score,
        comment=comment,
        correlation_id="corr-1",
    )


@pytest.mark.asyncio
async def test_rating_replaced_counts_each_principal_once():
    db = _RatingDb()
    store = _store_with(db)
    await _rate(store, "alice", 2)
    await _rate(store, "alice", 4)
    out = await _rate(store, "bob", 5)
    assert out["quality_score"] == Decimal("4.50")
    assert out["quality_rating_count"] == 2
    assert out["my_rating"]["score"] == 5
    assert len(db.ratings) == 3  # every rating row stays


@pytest.mark.asyncio
async def test_rating_is_one_transaction_under_a_row_lock_with_the_audit_hook():
    db = _RatingDb()
    hooked: list[Any] = []

    async def on_conn(c):
        hooked.append(c)

    await _store_with(db).rate_understanding(
        tenant="default",
        entity_id="e1",
        principal="alice",
        score=3,
        comment="Close, but misses the escalation step.",
        correlation_id="corr-1",
        on_conn=on_conn,
    )
    lock, insert, recompute = (c[1] for c in db.calls)
    assert "FOR UPDATE" in lock
    assert "INSERT INTO opencg.understanding_rating" in insert
    assert db.calls[1][2][2] == understanding_hash("Text one.")
    assert db.calls[1][2][5] == "Close, but misses the escalation step."
    assert "DISTINCT ON (principal_id)" in recompute
    assert "ORDER BY principal_id, created_at DESC" in recompute
    assert "round(avg(score)::numeric, 2)" in recompute
    assert hooked == [db]


@pytest.mark.parametrize(
    ("entity", "code"),
    [
        ({"parent_entity_id": "p0"}, "not_a_document"),
        ({"tombstoned_at": datetime(2026, 12, 1, tzinfo=UTC)}, "tombstoned"),
        ({"understanding": None}, "no_understanding"),
    ],
)
@pytest.mark.asyncio
async def test_rating_conflicts(entity, code):
    db = _RatingDb(**entity)
    with pytest.raises(RatingConflict) as err:
        await _rate(_store_with(db), "alice", 3)
    assert err.value.code == code
    assert db.ratings == []


@pytest.mark.asyncio
async def test_rating_a_missing_entity_is_none():
    conn = _Conn(fetchrow_rows=[None])
    assert await _rate(_store_with(conn), "alice", 3) is None


@pytest.mark.asyncio
async def test_regeneration_resets_the_score_and_keeps_old_ratings():
    db = _RatingDb()
    store = _store_with(db)
    await _rate(store, "alice", 4)
    await _rate(store, "bob", 5)
    assert db.entity["quality_rating_count"] == 2
    new = "Text two, a different reading of the document."
    await store.store_understanding(
        tenant="default",
        entity_id="e1",
        text=new,
        meta={"model": "m", "understanding_hash": understanding_hash(new)},
    )
    assert db.entity["understanding"] == new
    assert db.entity["quality_score"] is None
    assert db.entity["quality_rating_count"] == 0
    assert len(db.ratings) == 2


@pytest.mark.asyncio
async def test_storing_the_same_text_keeps_the_score():
    db = _RatingDb()
    store = _store_with(db)
    await _rate(store, "alice", 4)
    db.calls.clear()
    await store.store_understanding(
        tenant="default", entity_id="e1", text="Text one.", meta={"model": "m2"}
    )
    assert db.entity["quality_rating_count"] == 1
    assert not any("WITH latest AS" in c[1] for c in db.calls)
    # The hash is filled in when the caller leaves it out.
    assert db.entity["understanding_meta"]["understanding_hash"] == understanding_hash("Text one.")


@pytest.mark.asyncio
async def test_failure_note_leaves_the_text():
    conn = _Conn()
    await _store_with(conn).record_understanding_failure(
        tenant="default", entity_id="e1", reason="timeout"
    )
    [(kind, sql, args)] = conn.calls
    assert kind == "execute"
    assert "SET understanding_meta = coalesce(understanding_meta" in sql
    assert "understanding =" not in sql
    assert args == ("default", "e1", "timeout")


@pytest.mark.asyncio
async def test_my_rating_is_the_callers_latest_on_the_current_text():
    conn = _Conn(fetchrow_rows=[{"score": 3, "comment": None, "created_at": "t"}])
    out = await _store_with(conn).my_rating(
        tenant="default", entity_id="e1", understanding="Text one.", principal="alice"
    )
    assert out == {"score": 3, "comment": None, "created_at": "t"}
    sql, args = conn.calls[0][1], conn.calls[0][2]
    assert "principal_id = $4" in sql and "ORDER BY created_at DESC" in sql
    assert args == ("default", "e1", understanding_hash("Text one."), "alice")


@pytest.mark.asyncio
async def test_my_rating_without_an_understanding_reads_nothing():
    conn = _Conn()
    out = await _store_with(conn).my_rating(
        tenant="default", entity_id="e1", understanding=None, principal="alice"
    )
    assert out is None and conn.calls == []


@pytest.mark.asyncio
async def test_list_sorted_by_quality_puts_unrated_last():
    conn = _Conn(fetch_rows=[[]], fetchval_rows=[0])
    await _store_with(conn).list_entities(
        tenant="default", classifications={"internal"}, sort="quality"
    )
    sql = conn.calls[0][1]
    assert "ORDER BY quality_score DESC NULLS LAST, updated_at DESC, entity_id" in sql
    assert "quality_score, quality_rating_count" in sql
    assert LIST_ORDERS["updated"] == "updated_at DESC, entity_id"


@pytest.mark.asyncio
async def test_list_quality_max_filters_at_or_below():
    conn = _Conn(fetch_rows=[[]], fetchval_rows=[0])
    await _store_with(conn).list_entities(
        tenant="default", classifications={"internal"}, quality_max=2.5
    )
    list_call, count_call = conn.calls
    assert "quality_score <= $3" in list_call[1]
    assert list_call[2][:3] == ("default", ["internal"], 2.5)
    assert "quality_score <= $3" in count_call[1]


@pytest.mark.asyncio
async def test_detail_selects_understanding_and_decodes_its_meta():
    row = {
        "entity_id": "p1",
        "parent_entity_id": None,
        "metadata": "{}",
        "understanding": "u",
        "understanding_meta": json.dumps({"model": "m"}),
    }
    conn = _Conn(fetchrow_rows=[row], fetch_rows=[[]])
    out = await _store_with(conn).get_entity_with_lineage(tenant="default", entity_id="p1")
    assert (
        "understanding, understanding_meta, quality_score, quality_rating_count"
        in (conn.calls[0][1])
    )
    assert out["understanding_meta"] == {"model": "m"}


@pytest.mark.asyncio
async def test_insert_entity_reports_the_previous_hash():
    """add-background-enrichment D5: new, changed and unchanged are told apart."""
    new = await _store_with(_Conn(fetchrow_rows=[None])).insert_entity(
        tenant="default", **_entity_row()
    )
    assert new.previous_hash is None and new.created and not new.changed

    prior = {"entity_id": "kept-id", "content_hash": "old", "classification": "public"}
    changed = await _store_with(_Conn(fetchrow_rows=[prior])).insert_entity(
        tenant="default", **_entity_row()
    )
    assert changed.previous_hash == "old" and changed.changed and not changed.created

    same = {**prior, "content_hash": _entity_row()["content_hash"]}
    unchanged = await _store_with(_Conn(fetchrow_rows=[same])).insert_entity(
        tenant="default", **_entity_row()
    )
    assert unchanged.previous_hash == same["content_hash"]
    assert not unchanged.changed and not unchanged.created


@pytest.mark.asyncio
async def test_sweep_freshness_runs_one_statement_per_direction():
    """add-background-enrichment: bulk transitions, per-source thresholds as JSON."""
    conn = _Conn(fetch_rows=[[{"?column?": 1}] * 12, [{"?column?": 1}]])
    to_stale, to_fresh = await _store_with(conn).sweep_freshness(
        tenant="default", per_source_days={"git": 14}, default_days=30
    )
    assert (to_stale, to_fresh) == (12, 1)
    stale_sql, fresh_sql = conn.calls[0][1], conn.calls[1][1]
    assert "SET freshness_state = 'stale'" in stale_sql and "freshness_state = 'fresh'" in stale_sql
    assert "SET freshness_state = 'fresh'" in fresh_sql and "freshness_state = 'stale'" in fresh_sql
    for sql in (stale_sql, fresh_sql):
        assert "tombstoned_at IS NULL" in sql  # tombstoned rows are untouched
    assert conn.calls[0][2] == ("default", 30, '{"git": 14}')


@pytest.mark.asyncio
async def test_recent_documents_for_job_binds_cap_and_skips_processed():
    conn = _Conn(fetch_rows=[[{"entity_id": "d1"}]])
    rows = await _store_with(conn).recent_documents_for_job(
        tenant="default", job="relationship_inference", job_version="v1", recent_hours=48, limit=200
    )
    assert rows == [{"entity_id": "d1"}]
    _, sql, args = conn.calls[0]
    assert args == ("default", "relationship_inference", "v1", 48, 200)
    assert "ORDER BY e.updated_at ASC" in sql and "parent_entity_id IS NULL" in sql
    assert "j.status IN ('ok', 'skipped')" in sql
