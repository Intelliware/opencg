"""The supersession link rules against a real Postgres (design D3, D8).

Skipped unless OPENCG_TEST_POSTGRES_URL names a scratch Postgres 16 database:

    OPENCG_TEST_POSTGRES_URL=postgresql://<user>@<host>/<db> \\
      uv run --package opencg-pipeline pytest services/pipeline/tests/test_supersession_postgres.py

Everything runs in one transaction that is always rolled back, under a run-unique
tenant, and `opencg.entity` and the index are created only if missing, so the
database is left as it was.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from pathlib import Path

import asyncpg
import pytest
from opencg_pipeline.storage.catalog import SUPERSESSION_LINKS_SQL, CatalogStore

URL = os.environ.get("OPENCG_TEST_POSTGRES_URL")
INIT = Path(__file__).resolve().parents[3] / "infra/postgres/init"

pytestmark = pytest.mark.skipif(not URL, reason="OPENCG_TEST_POSTGRES_URL is not set")


class _Acquire:
    def __init__(self, conn) -> None:
        self._conn = conn

    async def __aenter__(self):
        return self._conn

    async def __aexit__(self, *exc: object) -> None:
        return None


class _OneConnection:
    """CatalogStore's pool, narrowed to the test's connection and its transaction."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def acquire(self) -> _Acquire:
        return _Acquire(self._conn)


@pytest.mark.asyncio
async def test_link_rules_on_postgres():
    conn = await asyncpg.connect(URL)
    tx = conn.transaction()
    await tx.start()
    try:
        await _run(conn)
    finally:
        await tx.rollback()
        await conn.close()


async def _run(conn) -> None:
    tenant = f"sup-test-{uuid.uuid4().hex[:12]}"
    ns = uuid.uuid4()

    names: dict[str, str] = {}  # every inserted row's ID -> its name

    def uid(name: str) -> str:
        return str(uuid.uuid5(ns, name))

    if not await conn.fetchval("SELECT to_regclass('opencg.entity') IS NOT NULL"):
        ddl = (INIT / "020_catalog.sql").read_text()
        await conn.execute("CREATE SCHEMA IF NOT EXISTS opencg")
        await conn.execute(re.search(r"CREATE TABLE opencg\.entity \(.*?\);", ddl, re.S)[0])
    index_sql = (INIT / "095_supersession_index.sql").read_text()
    await conn.execute(index_sql)
    await conn.execute(index_sql)  # re-running is safe

    async def row(
        name, uri, *, cls="internal", owner=tenant, tomb=False, parent=None, source="git", **meta
    ):
        names[uid(owner + name)] = name
        await conn.execute(
            """INSERT INTO opencg.entity (entity_id, tenant, source, source_uri, body,
               content_hash, classification, metadata, parent_entity_id, tombstoned_at)
               VALUES ($1, $2, $8, $3, 'b', 'h', $4, $5::jsonb, $6,
                       CASE WHEN $7 THEN now() END)""",
            uid(owner + name),
            owner,
            uri,
            cls,
            json.dumps(meta),
            uid(owner + parent) if parent else None,
            tomb,
            source,
        )

    async def doc(name, repo="pricing", **kw):
        await row(name, f"git://{repo}-{tenant}/{name}.md", **kw)

    await doc("fee-v1", doc_id="fee-v1", superseded_by=["fee"])  # declared on the old one
    await doc("fee", doc_id="fee", supersedes=["fee-v1"])
    await row("fee-v1#0", f"git://pricing-{tenant}/fee-v1.md#chunk=0", parent="fee-v1")
    await doc("rate-v1", doc_id="rate-v1")  # declared only on the new one
    await doc("rate", doc_id="rate", supersedes=["rate-v1"])
    await doc("lost-v1", doc_id="lost-v1", superseded_by=["missing"])  # not ingested
    await doc("tomb-v1", doc_id="tomb-v1", superseded_by=["tomb"])  # tombstoned
    await doc("tomb", doc_id="tomb", tomb=True)
    await doc("x-v1", doc_id="x-v1")  # another repository
    await doc("handbook", repo="handbook", doc_id="handbook", supersedes=["x-v1"])
    await doc("conf", cls="confidential:payments", doc_id="conf")  # another classification
    await doc("pub", cls="public", doc_id="pub", supersedes=["conf"])
    await doc("a", doc_id="a", supersedes=["b"])  # mutual claims
    await doc("b", doc_id="b", supersedes=["a"])
    await doc("v1", doc_id="v1", superseded_by=["v2"])  # a chain
    await doc("v2", doc_id="v2", supersedes=["v1"], superseded_by=["v3"])
    await doc("v3", doc_id="v3", supersedes=["v2"])
    await doc("t-v1", doc_id="t-v1", superseded_by=["t"])  # another tenant
    await row("t", f"git://pricing-{tenant}/t.md", owner=tenant + "-other", doc_id="t")
    await doc("scalar-v1", doc_id="scalar-v1", superseded_by="fee")  # not a list
    await row("na-v1", f"na-v1-{tenant}.md", doc_id="na-v1", superseded_by=["na"])  # no scheme
    await row("na", f"na-{tenant}.md", doc_id="na")
    await row("sl-v1", f"a/{tenant}/c", doc_id="sl-v1", superseded_by=["sl"])  # schemeless
    await row("sl", f"q/{tenant}/c", doc_id="sl")
    await doc("src-v1", doc_id="src-v1", superseded_by=["src"])  # another source
    await row("src", f"web://pricing-{tenant}/src.md", source="web", doc_id="src")
    await row("src2", f"git://pricing-{tenant}/src2.md", source="web", doc_id="src2-new",
              supersedes=["src2-v1"])  # fmt: skip
    await doc("src2-v1", doc_id="src2-v1")
    await doc("plain")

    ids = {i: n for i, n in names.items() if i != uid(tenant + "-other" + "t")}
    store = CatalogStore("postgresql://unused")
    store._pool = _OneConnection(conn)  # type: ignore[assignment]
    docs, successors = await store.supersession_links(tenant=tenant, entity_ids=list(ids))

    assert {ids[d]: sorted(ids[s] for s in ss) for d, ss in successors.items()} == {
        "fee-v1": ["fee"],
        "rate-v1": ["rate"],
        "v1": ["v2"],
        "v2": ["v3"],
    }
    assert ids[docs[uid(tenant + "fee-v1#0")]["document"]] == "fee-v1"  # a chunk's document
    assert uid(tenant + "plain") not in docs
    assert docs[uid(tenant + "v2")]["supersedes"] == ["v1"]

    await conn.execute("SET LOCAL enable_seqscan = off")
    plan = "\n".join(
        r[0]
        for r in await conn.fetch(
            "EXPLAIN " + SUPERSESSION_LINKS_SQL, tenant, [uid(tenant + "fee-v1")]
        )
    )
    assert plan.count("entity_document_metadata_ix") == 2  # both branches use the index
