"""Document links against a real Postgres (add-document-links, design D4, D5, D7).

Skipped unless OPENCG_TEST_POSTGRES_URL names a scratch Postgres 16 database
with the init scripts applied (a throwaway `apache/age` container, never the
shared stack):

    OPENCG_TEST_POSTGRES_URL=postgresql://<user>:<password>@<host>:<port>/<db> \\
      uv run --all-packages pytest services/ingestion/tests/test_document_links_postgres.py

Each test runs in one transaction that is always rolled back, under a run-unique
tenant, so the database is left as it was.
"""

from __future__ import annotations

import json
import os
import uuid

import asyncpg
import pytest
import pytest_asyncio
from opencg_ingestion.document_links import declared_links, write_document_links
from opencg_pipeline.storage import document_links as store

URL = os.environ.get("OPENCG_TEST_POSTGRES_URL")
KEYS = {"refers_to": "refers_to", "related": "related_to"}

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(not URL, reason="OPENCG_TEST_POSTGRES_URL is not set"),
]


class _Acquire:
    def __init__(self, conn) -> None:
        self._conn = conn

    async def __aenter__(self):
        return self._conn

    async def __aexit__(self, *exc: object) -> None:
        return None


class _Catalog:
    """The writer's catalogue, narrowed to the test's connection and transaction."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def _require_pool(self):
        return self

    def acquire(self) -> _Acquire:
        return _Acquire(self._conn)


@pytest_asyncio.fixture
async def db():
    conn = await asyncpg.connect(URL)
    tx = conn.transaction()
    await tx.start()
    try:
        yield conn, f"t-{uuid.uuid4().hex[:8]}"
    finally:
        await tx.rollback()
        await conn.close()


async def doc(
    conn,
    tenant: str,
    uri: str,
    *,
    body: str = "",
    doc_id: str | None = None,
    classification: str = "internal",
    content_hash: str = "h1",
) -> str:
    eid = str(uuid.uuid4())
    meta = {"doc_id": doc_id} if doc_id else {}
    await conn.execute(
        """
        INSERT INTO opencg.entity (entity_id, tenant, source, source_uri, title, body,
                                   content_hash, classification, metadata)
        VALUES ($1, $2, 'git', $3, $4, $5, $6, $7, $8::jsonb)
        """,
        eid,
        tenant,
        uri,
        uri.rsplit("/", 1)[-1],
        body,
        content_hash,
        classification,
        json.dumps(meta),
    )
    return eid


async def chunk(conn, tenant: str, parent: str, uri: str, *, content_hash="h1", cls="internal"):
    eid = str(uuid.uuid4())
    await conn.execute(
        """
        INSERT INTO opencg.entity (entity_id, tenant, source, source_uri, parent_entity_id,
                                   title, body, content_hash, classification)
        VALUES ($1, $2, 'git', $3, $4, 'chunk', 'text', $5, $6)
        """,
        eid,
        tenant,
        uri,
        parent,
        content_hash,
        cls,
    )
    return eid


async def import_links(conn, tenant, eid, uri, body, content_hash="h1"):
    links = declared_links(body, source_uri=uri, front_matter_keys=KEYS)
    return await write_document_links(
        catalog=_Catalog(conn),
        tenant=tenant,
        document_entity_id=eid,
        content_hash=content_hash,
        source_revision="r1",
        links=links,
        correlation_id="test",
    )


def targets(rows):
    return sorted((r["link_type"], r["to_source_uri"]) for r in rows)


async def test_import_resolve_and_audit(db):
    conn, t = db
    body = "---\nid: a\nrefers_to: x\nrelated: [b, missing]\n---\nSee [c](../c.md).\n"
    a = await doc(conn, t, "git://r1/docs/a.md", body=body, doc_id="a")
    x = await doc(conn, t, "git://r2/x.md", doc_id="x", classification="confidential:retail")
    b = await doc(conn, t, "git://r1/b.md", doc_id="b")
    c = await doc(conn, t, "git://r1/c.md")
    assert await import_links(conn, t, a, "git://r1/docs/a.md", body) == ("ok", 4, 0)
    assert await import_links(conn, t, a, "git://r1/docs/a.md", body) == ("ok", 0, 0)
    audits = await conn.fetchval(
        "SELECT count(*) FROM opencg.graph_audit_log WHERE tenant = $1 AND target_kind = 'document_link'",
        t,
    )
    assert audits == 4

    out = await store.load_document_links(
        conn, tenant=t, document_ids=[a], direction="outgoing", per_document=50
    )
    # `missing` has no holder, so it is unresolved and absent.
    assert targets(out) == [
        ("links_to", "git://r1/c.md"),
        ("refers_to", "git://r2/x.md"),
        ("related_to", "git://r1/b.md"),
    ]
    to_x = next(r for r in out if r["to_entity_id"] == x)
    assert to_x["from_entity_id"] == a and to_x["document_id"] == a
    assert to_x["to_classification"] == "confidential:retail" and to_x["to_doc_id"] == "x"
    assert store.endpoint(to_x, "to")["source_uri"] == "git://r2/x.md"

    inc = await store.load_document_links(
        conn, tenant=t, document_ids=[x, b, c], direction="incoming", per_document=50
    )
    assert sorted((r["document_id"], r["from_entity_id"]) for r in inc) == sorted(
        [(x, a), (b, a), (c, a)]
    )


async def test_duplicate_id_breaks_but_never_redirects(db):
    conn, t = db
    body = "---\nrefers_to: x\n---\n"
    a = await doc(conn, t, "git://r1/a.md", body=body)
    await doc(conn, t, "git://r2/x.md", doc_id="x")
    await import_links(conn, t, a, "git://r1/a.md", body)
    out = await store.load_document_links(
        conn, tenant=t, document_ids=[a], direction="outgoing", per_document=50
    )
    assert targets(out) == [("refers_to", "git://r2/x.md")]
    # A same-repository duplicate breaks the link for everyone.
    dup = await doc(conn, t, "git://r1/x.md", doc_id="x")
    for direction, ids in (("outgoing", [a]), ("incoming", [dup])):
        rows = await store.load_document_links(
            conn, tenant=t, document_ids=ids, direction=direction, per_document=50
        )
        assert rows == []
    # Tombstoning the duplicate restores the link.
    await conn.execute("UPDATE opencg.entity SET tombstoned_at = now() WHERE entity_id = $1", dup)
    out = await store.load_document_links(
        conn, tenant=t, document_ids=[a], direction="outgoing", per_document=50
    )
    assert targets(out) == [("refers_to", "git://r2/x.md")]


async def test_stale_links_tombstones_and_self_links(db):
    conn, t = db
    body = "---\nid: a\nrefers_to: [x, a]\n---\n[me](a.md)\n"
    a = await doc(conn, t, "git://r1/a.md", body=body, doc_id="a")
    x = await doc(conn, t, "git://r1/x.md", doc_id="x")
    await import_links(conn, t, a, "git://r1/a.md", body)
    # Self declarations are never stored.
    assert (
        await conn.fetchval(
            "SELECT count(*) FROM opencg.document_link WHERE source_entity_id = $1", a
        )
        == 1
    )
    # New text whose import hasn't run: the old links are not current.
    await conn.execute("UPDATE opencg.entity SET content_hash = 'h2' WHERE entity_id = $1", a)
    for direction, ids in (("outgoing", [a]), ("incoming", [x])):
        assert (
            await store.load_document_links(
                conn, tenant=t, document_ids=ids, direction=direction, per_document=50
            )
            == []
        )
    # The import of the new text rebinds them.
    assert await import_links(conn, t, a, "git://r1/a.md", body, content_hash="h2") == ("ok", 0, 0)
    out = await store.load_document_links(
        conn, tenant=t, document_ids=[a], direction="outgoing", per_document=50
    )
    assert targets(out) == [("refers_to", "git://r1/x.md")]
    # A tombstoned declaring document has no links in either direction.
    await conn.execute("UPDATE opencg.entity SET tombstoned_at = now() WHERE entity_id = $1", a)
    assert (
        await store.load_document_links(
            conn, tenant=t, document_ids=[x], direction="incoming", per_document=50
        )
        == []
    )


async def test_stale_run_writes_nothing(db):
    conn, t = db
    body = "---\nrefers_to: x\n---\n"
    a = await doc(conn, t, "git://r1/a.md", body=body, content_hash="h-new")
    assert await import_links(conn, t, a, "git://r1/a.md", body, content_hash="h-old") == (
        "stale",
        0,
        0,
    )
    assert (
        await conn.fetchval("SELECT count(*) FROM opencg.document_link WHERE tenant = $1", t) == 0
    )


async def test_per_document_window(db):
    conn, t = db
    refs = [f"d{i:02d}" for i in range(5)]
    body = "---\nrelated: [" + ", ".join(refs) + "]\n---\n"
    a = await doc(conn, t, "git://r1/a.md", body=body)
    b = await doc(conn, t, "git://r1/b.md", body="---\nrelated: [d00]\n---\n")
    for r in refs:
        await doc(conn, t, f"git://r1/{r}.md", doc_id=r)
    await import_links(conn, t, a, "git://r1/a.md", body)
    await import_links(conn, t, b, "git://r1/b.md", "---\nrelated: [d00]\n---\n")
    out = await store.load_document_links(
        conn, tenant=t, document_ids=[a, b], direction="outgoing", per_document=2
    )
    by_doc: dict[str, list[str]] = {}
    for r in out:
        by_doc.setdefault(r["document_id"], []).append(r["to_source_uri"])
    assert by_doc == {a: ["git://r1/d00.md", "git://r1/d01.md"], b: ["git://r1/d00.md"]}


async def test_find_documents_and_contributions(db):
    conn, t = db
    d = await doc(conn, t, "git://r1/a.md", doc_id="a")
    live = await chunk(conn, t, d, "git://r1/a.md#chunk=0")
    stale = await chunk(conn, t, d, "git://r1/a.md#chunk=1", content_hash="h0")
    odd = await doc(conn, t, "git://r1/odd.md", doc_id=str(uuid.uuid4()))
    odd_id = await conn.fetchval(
        "SELECT metadata->>'doc_id' FROM opencg.entity WHERE entity_id = $1", odd
    )

    async def found(q):
        return [r["entity_id"] for r in await store.find_documents(conn, tenant=t, q=q, limit=10)]

    assert await found(d) == [d]
    assert await found(live) == [d]
    assert await found(stale) == []
    assert await found("git://r1/a.md#chunk=3") == [d]
    assert await found("a") == [d]
    assert await found(odd_id) == [odd]
    via = (await store.find_documents(conn, tenant=t, q=live, limit=10))[0]
    assert via["via_chunk_id"] == live and via["chunk_classification"] == "internal"

    async def concept(name, aliases=()):
        cid = str(uuid.uuid4())
        await conn.execute(
            "INSERT INTO opencg.concept (concept_id, tenant, name, dedupe_key, state) "
            "VALUES ($1, $2, $3, $4, 'candidate')",
            cid,
            t,
            name,
            name.lower(),
        )
        return cid

    async def source(cid, eid, *, content_hash="h1", aliases=()):
        await conn.execute(
            "INSERT INTO opencg.concept_source (tenant, concept_id, entity_id, name, aliases, "
            "entity_content_hash, entity_classification) VALUES ($1, $2, $3, 'n', $4, $5, 'internal')",
            t,
            cid,
            eid,
            list(aliases),
            content_hash,
        )

    heloc = await concept("Home equity line")
    legacy = await concept("Legacy Rate")
    symbol = await concept("module.fn")
    await source(heloc, live, aliases=["HELOC", "50%_off"])
    await source(legacy, stale, content_hash="h0")  # the stale chunk's own revision
    await source(symbol, d)  # a code file's symbols sit on the document row
    rows = await store.document_contributions(conn, tenant=t, document_ids=[d], per_document=10)
    assert sorted(r["concept_id"] for r in rows) == sorted([heloc, symbol])

    cands = await store.concept_candidates(conn, tenant=t, q="heloc", scan_limit=10)
    assert [c["concept_id"] for c in cands] == [heloc]
    assert [
        c["concept_id"]
        for c in await store.concept_candidates(conn, tenant=t, q="50%_", scan_limit=10)
    ] == [heloc]
    assert await store.concept_candidates(conn, tenant=t, q="5_%", scan_limit=10) == []
