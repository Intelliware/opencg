"""The ingest-time document link writer (add-document-links, design D4).

A stateful fake asyncpg connection records every statement and keeps the
`document_link` rows and the document's `content_hash`, so a sequence of
imports behaves like re-ingests against one database.
"""

from __future__ import annotations

import json

import pytest
from opencg_ingestion import document_links
from opencg_ingestion.document_links import (
    DeclaredLink,
    import_document_links,
    link_id,
    write_document_links,
)
from opencg_shared import metrics

pytestmark = pytest.mark.asyncio

TENANT = "t"
DOC = "00000000-0000-0000-0000-0000000000d1"


class _Tx:
    def __init__(self, conn: _Conn) -> None:
        self._conn = conn

    async def __aenter__(self) -> _Conn:
        self._conn.snapshot = (dict(self._conn.links), list(self._conn.audit))
        return self._conn

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if exc_type is not None:  # roll back
            self._conn.links, self._conn.audit = self._conn.snapshot
            self._conn.rolled_back = True


class _Conn:
    def __init__(self, content_hash: str = "h1") -> None:
        self.content_hash = content_hash
        self.links: dict[str, dict] = {}
        self.audit: list[dict] = []
        self.statements: list[tuple[str, tuple]] = []
        self.rolled_back = False
        self.fail_on: str | None = None

    def _record(self, sql: str, args: tuple) -> None:
        self.statements.append((sql, args))
        if self.fail_on and self.fail_on in sql:
            raise RuntimeError("database error")

    async def fetchval(self, sql: str, *args):
        self._record(sql, args)
        assert "FOR UPDATE" in sql
        return self.content_hash

    async def fetch(self, sql: str, *args):
        self._record(sql, args)
        return [dict(row) for row in self.links.values() if row["source_entity_id"] == args[0]]

    async def execute(self, sql: str, *args):
        self._record(sql, args)
        if "INSERT INTO opencg.document_link" in sql:
            lid = str(args[0])
            self.links.setdefault(
                lid,
                {
                    "link_id": lid,
                    "source_entity_id": args[2],
                    "link_type": args[3],
                    "target_kind": args[4],
                    "target_ref": args[5],
                    "declared_in": args[6],
                    "source_revision": args[7],
                    "source_content_hash": args[8],
                },
            )
        elif "DELETE FROM opencg.document_link" in sql:
            del self.links[str(args[0])]
        elif "UPDATE opencg.document_link" in sql:
            for lid in args[1]:
                self.links[lid]["source_content_hash"] = args[0]
        elif "INSERT INTO opencg.graph_audit_log" in sql:
            assert "'document_link'" in sql
            self.audit.append(
                {
                    "actor": args[0],
                    "tenant": args[1],
                    "target_id": args[2],
                    "from_state": args[3],
                    "to_state": args[4],
                    "reason": args[5],
                    "before": json.loads(args[6]) if args[6] else None,
                    "after": json.loads(args[7]) if args[7] else None,
                }
            )
        else:  # pragma: no cover - an unexpected statement fails the test
            raise AssertionError(sql)

    def transaction(self) -> _Tx:
        return _Tx(self)

    def writes(self) -> list[str]:
        return [
            sql
            for sql, _ in self.statements
            if sql.lstrip().startswith(("INSERT", "UPDATE", "DELETE"))
        ]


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


class _Catalog:
    def __init__(self, conn: _Conn) -> None:
        self._pool = _Pool(conn)

    def _require_pool(self) -> _Pool:
        return self._pool


def related(*refs: str) -> list[DeclaredLink]:
    return [DeclaredLink("related_to", "doc_id", r, "front_matter:related") for r in refs]


async def write(conn: _Conn, links, *, content_hash: str = "h1", revision: str = "r1"):
    return await write_document_links(
        catalog=_Catalog(conn),
        tenant=TENANT,
        document_entity_id=DOC,
        content_hash=content_hash,
        source_revision=revision,
        links=links,
        correlation_id="ingest-1",
    )


async def test_first_import_inserts_and_audits():
    conn = _Conn()
    assert await write(conn, related("a", "b")) == ("ok", 2, 0)
    refs = sorted(r["target_ref"] for r in conn.links.values())
    assert refs == ["a", "b"]
    row = conn.links[link_id(TENANT, DOC, related("a")[0])]
    assert row["source_revision"] == "r1" and row["source_content_hash"] == "h1"
    assert row["declared_in"] == "front_matter:related"
    assert [(a["from_state"], a["to_state"], a["reason"]) for a in conn.audit] == [
        (None, "confirmed", "declared")
    ] * 2
    assert conn.audit[0]["actor"] == "ingestion"
    assert conn.audit[0]["after"]["correlation_id"] == "ingest-1"
    assert conn.audit[0]["after"]["target_ref"] == "a"


async def test_unchanged_reingest_writes_nothing():
    conn = _Conn()
    await write(conn, related("a", "b"))
    conn.statements.clear()
    assert await write(conn, related("a", "b"), revision="r2") == ("ok", 0, 0)
    assert conn.writes() == []
    assert len(conn.audit) == 2


async def test_add_and_withdraw_on_reingest():
    conn = _Conn()
    await write(conn, related("a", "b"))
    kept = conn.links[link_id(TENANT, DOC, related("b")[0])]
    conn.content_hash = "h2"
    assert await write(conn, related("b", "c"), content_hash="h2", revision="r2") == ("ok", 1, 1)
    assert sorted(r["target_ref"] for r in conn.links.values()) == ["b", "c"]
    b = conn.links[kept["link_id"]]
    assert b["source_revision"] == "r1"  # first declared there
    assert b["source_content_hash"] == "h2"  # rebound to the new text
    changes = [(a["after"] or a["before"])["target_ref"] for a in conn.audit[2:]]
    states = [(a["from_state"], a["to_state"]) for a in conn.audit[2:]]
    assert sorted(zip(changes, states, strict=False)) == [
        ("a", ("confirmed", "withdrawn")),
        ("c", (None, "confirmed")),
    ]
    withdrawal = next(a for a in conn.audit[2:] if a["to_state"] == "withdrawn")
    assert withdrawal["reason"] == "no longer declared"
    assert withdrawal["before"]["correlation_id"] == "ingest-1"


async def test_edited_text_with_same_links_rebinds_without_audit():
    conn = _Conn()
    await write(conn, related("a"))
    conn.content_hash = "h2"
    conn.statements.clear()
    assert await write(conn, related("a"), content_hash="h2") == ("ok", 0, 0)
    assert [w.split()[0] for w in conn.writes()] == ["UPDATE"]
    assert len(conn.audit) == 1
    assert next(iter(conn.links.values()))["source_content_hash"] == "h2"


async def test_empty_set_withdraws_everything():
    conn = _Conn()
    await write(conn, related("a", "b"))
    assert await write(conn, []) == ("ok", 0, 2)
    assert conn.links == {}


async def test_stale_run_writes_nothing():
    conn = _Conn(content_hash="h-newer")
    await write(conn, [])  # stale: nothing stored either way
    assert await write(conn, related("a"), content_hash="h-older") == ("stale", 0, 0)
    assert conn.links == {} and conn.audit == []
    assert conn.writes() == []


async def test_failure_rolls_back_and_is_counted():
    conn = _Conn()
    await write(conn, related("a"))
    conn.fail_on = "graph_audit_log"
    before = (
        metrics.REGISTRY.get_sample_value("opencg_document_link_writes_total", {"outcome": "error"})
        or 0.0
    )
    outcome = await import_document_links(
        catalog=_Catalog(conn),
        tenant=TENANT,
        document_entity_id=DOC,
        source_uri="git://handbook/a.md",
        text="---\nrelated: [b]\n---\n",
        content_hash="h1",
        source_revision="r2",
        front_matter_keys={"related": "related_to"},
        markdown_links=True,
    )
    assert outcome == "error"
    assert conn.rolled_back
    assert [r["target_ref"] for r in conn.links.values()] == ["a"]  # unchanged
    after = metrics.REGISTRY.get_sample_value(
        "opencg_document_link_writes_total", {"outcome": "error"}
    )
    assert after == before + 1


def _audit_count(outcome: str) -> float:
    return (
        metrics.REGISTRY.get_sample_value(
            "opencg_audit_writes_total", {"log": "graph", "outcome": outcome}
        )
        or 0.0
    )


async def test_audit_metric_counts_each_audit_row():
    conn = _Conn()
    before = _audit_count("ok")
    await write(conn, related("a", "b", "c"))
    assert _audit_count("ok") == before + 3


async def test_audit_metric_records_error_when_audit_fails():
    conn = _Conn()
    conn.fail_on = "graph_audit_log"
    ok, err = _audit_count("ok"), _audit_count("error")
    with pytest.raises(RuntimeError):
        await write(conn, related("a"))
    assert _audit_count("error") == err + 1
    assert _audit_count("ok") == ok


async def test_import_parses_and_counts():
    conn = _Conn()
    before = (
        metrics.REGISTRY.get_sample_value(
            "opencg_document_links_changed_total", {"change": "added"}
        )
        or 0.0
    )
    outcome = await import_document_links(
        catalog=_Catalog(conn),
        tenant=TENANT,
        document_entity_id=DOC,
        source_uri="git://handbook/docs/a.md",
        text="---\nid: a\nrefers_to: params\n---\nSee [b](b.md).\n",
        content_hash="h1",
        source_revision="r1",
        front_matter_keys={"refers_to": "refers_to"},
        markdown_links=True,
        correlation_id="ingest-9",
    )
    assert outcome == "ok"
    assert sorted((r["link_type"], r["target_ref"]) for r in conn.links.values()) == [
        ("links_to", "git://handbook/docs/b.md"),
        ("refers_to", "params"),
    ]
    after = metrics.REGISTRY.get_sample_value(
        "opencg_document_links_changed_total", {"change": "added"}
    )
    assert after == before + 2


async def test_module_makes_no_model_call():
    """Link import needs no chat or embedding client (design D4)."""
    source = open(document_links.__file__).read()
    assert "OllamaChat" not in source and "embed" not in source
