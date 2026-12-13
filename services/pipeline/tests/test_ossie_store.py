"""The Ossie import writer (`storage/ossie.py`): one transaction, states, idempotency.

`_Conn` keeps the tables the writer touches in memory and answers by SQL
shape, recording every statement, in the style of the fake `_Pool`/`_Conn`
in `test_catalog.py`. A failed transaction restores the state it started from.
"""

from __future__ import annotations

import copy
import hashlib
import json
from typing import Any

import pytest
from opencg_pipeline import security
from opencg_pipeline.graph.ossie import MAPPING_VERSION, plan_import
from opencg_pipeline.storage.graph import GraphStore
from opencg_pipeline.storage.ossie import ImportConflict, entity_id_for

pytestmark = pytest.mark.asyncio

DOC = """
version: 0.3.0.dev0
name: sales
datasets:
  - name: orders
    source: s.orders
    description: Customer orders
    fields:
      - {name: customer_id, expression: {sql: customer_id}}
      - {name: discount, expression: {sql: discount}}
      - {name: amount, expression: {sql: amount}}
  - name: customers
    source: s.customers
    fields:
      - {name: id, expression: {sql: id}}
relationships:
  - {name: orders_to_customers, from: orders, to: customers,
     from_columns: [customer_id], to_columns: [id]}
metrics:
  - name: revenue
    expression: {sql: "SUM(orders.amount)"}
"""

URI = "ossie://sales"
ENTITY = entity_id_for("default", URI)


class _Tx:
    def __init__(self, conn: _Conn) -> None:
        self.conn = conn

    async def __aenter__(self) -> _Conn:
        self.conn.snapshot = copy.deepcopy(self.conn.db)
        return self.conn

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if exc_type is not None:
            self.conn.db = self.conn.snapshot
            self.conn.rolled_back = True


class _Conn:
    def __init__(self) -> None:
        self.db: dict[str, Any] = {
            "entity": {},
            "graph_state": {},
            "concepts": {},  # dedupe key -> row
            "sources": [],
            "edges": {},  # (from, type, to) -> row
            "evidence": [],
            "links": {},  # (concept, entity) -> row
            "link_evidence": [],
            "kinds": [],
            "labels": [],
            "provenance": [],
            "inputs": [],
            "audit": [],
            "access": [],
            "vocab": {"defined_in", "references", "uses", "depends_on"},
            "link_vocab_live": True,
        }
        self.calls: list[str] = []
        self.rolled_back = False
        self.fail_on: str | None = None
        self.lock_keys: list[str] = []
        self.locked_concepts: list[list[str]] = []

    def transaction(self) -> _Tx:
        return _Tx(self)

    def _check(self, sql: str) -> None:
        self.calls.append(sql)
        if self.fail_on and self.fail_on in sql:
            raise RuntimeError("boom")

    # --- reads ---------------------------------------------------------------

    async def fetchrow(self, sql: str, *args: Any):
        self._check(sql)
        db = self.db
        if "FROM opencg.entity\n" in sql and "FOR NO KEY UPDATE" in sql:
            return db["entity"].get(args[2])
        if "FROM opencg.entity\n" in sql:
            row = db["entity"].get(args[2])
            if row is None or "tombstoned_at IS NULL" in sql:
                return None if row is None or row["tombstoned_at"] else dict(row)
            return {
                "entity_id": row["entity_id"],
                "source": args[1],
                "source_uri": args[2],
                "classification": row["classification"],
            }
        if "FROM opencg.entity_graph_state" in sql:
            return db["graph_state"].get(args[0])
        if "FROM opencg.concept\n" in sql and "dedupe_key = $2 FOR UPDATE" in sql:
            row = db["concepts"].get(args[1])
            keys = ("concept_id", "name", "state", "kind_id", "kind_provenance_id")
            return {k: row[k] for k in keys} if row else None
        if "FROM opencg.graph_provenance p WHERE p.provenance_id = $1" in sql:
            row = next((p for p in db["provenance"] if p["provenance_id"] == args[0]), None)
            if row is None:
                return None
            cited = [i["entity_ids"][0] for i in db["inputs"] if i["provenance_id"] == args[0]]
            return {
                "activity": row["activity"],
                "kind_id": (row.get("detail") or {}).get("kind_id"),
                "entity_id": cited[0] if cited else None,
            }
        if "SELECT kind_id::text, kind_provenance_id FROM opencg.concept" in sql:
            row = self._concept_by_id(args[0])
            return {"kind_id": row["kind_id"], "kind_provenance_id": row["kind_provenance_id"]}
        if "FROM opencg.concept_link\n" in sql:
            row = db["links"].get((args[1], args[2]))
            return {"link_id": row["link_id"], "state": row["state"]} if row else None
        if "FROM opencg.relationship_edge\n" in sql:
            row = db["edges"].get((args[1], args[2], args[3]))
            return {k: row[k] for k in ("edge_id", "state", "confidence")} if row else None
        raise AssertionError(f"unexpected fetchrow: {sql}")

    async def fetch(self, sql: str, *args: Any):
        self._check(sql)
        db = self.db
        if "FROM opencg.concept_source WHERE tenant = $2 AND entity_id" in sql:
            assert args[1] == "default"
            return [
                {"concept_id": s["concept_id"]} for s in db["sources"] if s["entity_id"] == args[0]
            ]
        if "FROM opencg.relationship_evidence WHERE tenant" in sql:
            assert args[1] == "ossie-import/%"
            assert args[2] == "default"
            ids = {
                e["edge_id"]
                for e in db["evidence"]
                if e["entity_id"] == args[0] and e["version"].startswith("ossie-import/")
            }
            return [{"edge_id": i} for i in ids]
        if "FROM opencg.concept_link_evidence ev" in sql:
            assert "e.tenant = $2" in sql and args[1] == "default"
            return [
                {"link_id": e["link_id"]} for e in db["link_evidence"] if e["entity_id"] == args[0]
            ]
        if "FROM opencg.concept_kind" in sql:
            return [
                {k: r[k] for k in ("kind_id", "dedupe_key", "origin", "state")}
                for r in db["kinds"]
                if r["dedupe_key"] in args[1] or r["kind_id"] in args[2]
            ]
        if "FROM opencg.relationship_vocab WHERE deprecated_at IS NULL" in sql:
            return [{"name": n} for n in sorted(db["vocab"])]
        dead = {c["concept_id"] for c in db["concepts"].values() if c["state"] == "tombstoned"}
        for table, rows in (
            ("opencg.concept t", [(r, ()) for r in db["concepts"].values()]),
            ("opencg.relationship_edge t", [(r, (k[0], k[2])) for k, r in db["edges"].items()]),
            ("opencg.concept_link t", [(r, (k[0],)) for k, r in db["links"].items()]),
        ):
            if f"FROM {table} WHERE" in sql:
                column = sql.split("SELECT t.", 1)[1].split("::", 1)[0]
                assert "t.state <> 'tombstoned'" in sql and "FOR UPDATE OF t" in sql
                ends_live = "NOT EXISTS" in sql
                return [
                    {"id": r[column], "state": r["state"]}
                    for r, ends in rows
                    if r[column] in args[0]
                    and r["state"] != "tombstoned"
                    and not (ends_live and dead & set(ends))
                ]
        raise AssertionError(f"unexpected fetch: {sql}")

    async def fetchval(self, sql: str, *args: Any):
        self._check(sql)
        db = self.db
        if "INSERT INTO opencg.concept (" in sql:
            if args[3] in db["concepts"] or any(
                r["concept_id"] == args[0] for r in db["concepts"].values()
            ):
                return None
            db["concepts"][args[3]] = {
                "concept_id": args[0],
                "name": args[2],
                "dedupe_key": args[3],
                "state": "confirmed",
                "kind_id": None,
                "kind_provenance_id": None,
            }
            return args[0]
        if "INSERT INTO opencg.concept_link (" in sql:
            key = (args[2], args[3])
            if key in db["links"] or any(r["link_id"] == args[0] for r in db["links"].values()):
                return None
            db["links"][key] = {
                "link_id": args[0],
                "concept_id": args[2],
                "entity_id": args[3],
                "origin": "import",
                "state": "confirmed",
            }
            return args[0]
        if "INSERT INTO opencg.relationship_edge (" in sql:
            key = (args[3], args[2], args[4])
            if key in db["edges"] or any(r["edge_id"] == args[0] for r in db["edges"].values()):
                return None
            db["edges"][key] = {
                "edge_id": args[0],
                "type": args[2],
                "state": "confirmed",
                "confidence": 1.0,
            }
            return args[0]
        if "INSERT INTO opencg.concept_kind" in sql:
            live = [
                k for k in db["kinds"] if k["dedupe_key"] == args[2] and k["state"] != "tombstoned"
            ]
            if live:
                return None
            db["kinds"].append(
                {
                    "kind_id": args[0],
                    "dedupe_key": args[2],
                    "parent_kind_id": args[3],
                    "origin": args[4],
                    "state": args[5],
                }
            )
            return args[0]
        if "INSERT INTO opencg.graph_provenance (" in sql:
            pid = len(db["provenance"]) + 1
            db["provenance"].append(
                {
                    "provenance_id": pid,
                    "target_kind": args[1],
                    "target_id": args[2],
                    "activity": args[3],
                    "activity_id": args[4],
                    "agent": args[5],
                    "detail": json.loads(args[6]),
                }
            )
            return pid
        if "FROM opencg.concept_link_vocab" in sql:
            return db["link_vocab_live"]
        if "FROM opencg.concept_source cs" in sql:
            current = {
                (e["entity_id"], e["content_hash"], e["classification"])
                for e in db["entity"].values()
            }
            others = sorted(
                src["entity_id"]
                for src in db["sources"]
                if src["concept_id"] == args[0]
                and src["entity_id"] != args[1]
                and db["graph_state"].get(src["entity_id"], {}).get("writer") == args[2]
                and (src["entity_id"], src["hash"], src["classification"]) in current
            )
            return others[0] if others else None
        raise AssertionError(f"unexpected fetchval: {sql}")

    # --- writes --------------------------------------------------------------

    async def execute(self, sql: str, *args: Any):
        self._check(sql)
        db = self.db
        if sql.lstrip().startswith("SELECT 1 FROM opencg.concept") and "FOR UPDATE" in sql:
            assert "WHERE tenant = $1 AND entity_id = $3" in sql and args[0] == "default"
            self.locked_concepts.append(list(args[1]))
            return
        if "pg_advisory_xact_lock" in sql:
            self.lock_keys.append(args[0])
            return
        if "INSERT INTO opencg.access_audit_log" in sql:
            db["access"].append(args)
        elif "INSERT INTO opencg.entity (" in sql:
            db["entity"][args[3]] = {
                "entity_id": args[0],
                "content_hash": args[7],
                "classification": args[8],
                "source_revision": args[4],
                "tombstoned_at": None,
                "body": args[6],
                "metadata": json.loads(args[9]),
            }
        elif "DELETE FROM opencg.concept_source" in sql:
            assert "tenant = $2" in sql and args[1] == "default"
            db["sources"] = [s for s in db["sources"] if s["entity_id"] != args[0]]
        elif "DELETE FROM opencg.relationship_evidence" in sql:
            assert args[1] == "ossie-import/%"
            assert args[2] == "default"
            db["evidence"] = [
                e
                for e in db["evidence"]
                if not (e["entity_id"] == args[0] and e["version"].startswith("ossie-import/"))
            ]
        elif "DELETE FROM opencg.concept_link_evidence" in sql:
            assert "e.tenant = $2" in sql and args[1] == "default"
            db["link_evidence"] = [e for e in db["link_evidence"] if e["entity_id"] != args[0]]
        elif "INSERT INTO opencg.kind_label" in sql:
            db["labels"].append(
                {"kind_id": args[2], "field": args[3], "value": args[4], "origin": args[7]}
            )
        elif "INSERT INTO opencg.graph_audit_log" in sql:
            db["audit"].append(
                {
                    "actor": args[0],
                    "target_kind": args[2],
                    "target_id": args[3],
                    "from_state": args[4],
                    "to_state": args[5],
                    "reason": args[6],
                    "after": json.loads(args[8]) if args[8] else None,
                }
            )
        elif "INSERT INTO opencg.graph_provenance_input" in sql:
            db["inputs"].append(
                {"provenance_id": args[0], "role": args[1], "entity_ids": list(args[2])}
            )
        elif "UPDATE opencg.concept SET state = 'confirmed'" in sql:
            self._concept_by_id(args[0])["state"] = "confirmed"
        elif "UPDATE opencg.concept SET kind_id = $2" in sql:
            row = self._concept_by_id(args[0])
            row["kind_id"], row["kind_provenance_id"] = args[1], args[2]
        elif "INSERT INTO opencg.concept_source" in sql:
            db["sources"].append(
                {
                    "concept_id": args[1],
                    "entity_id": args[2],
                    "name": args[3],
                    "description": args[4],
                    "aliases": args[5],
                    "hash": args[7],
                    "classification": args[8],
                }
            )
        elif "UPDATE opencg.concept_link SET state" in sql:
            next(r for r in db["links"].values() if r["link_id"] == args[0])["state"] = "confirmed"
        elif "INSERT INTO opencg.concept_link_evidence" in sql:
            db["link_evidence"].append(
                {
                    "link_id": args[0],
                    "entity_id": args[1],
                    "hash": args[2],
                    "classification": args[3],
                }
            )
        elif "INSERT INTO opencg.relationship_evidence" in sql:
            db["evidence"].append(
                {
                    "edge_id": args[0],
                    "entity_id": args[1],
                    "span": args[2],
                    "version": args[3],
                    "hash": args[4],
                    "classification": args[5],
                    "tenant": args[6],
                }
            )
        elif "UPDATE opencg.relationship_edge SET state" in sql:
            next(r for r in db["edges"].values() if r["edge_id"] == args[0])["state"] = "confirmed"
        elif "ag_catalog.cypher" in sql:
            return
        elif "INSERT INTO opencg.entity_graph_state" in sql:
            db["graph_state"][args[0]] = {
                "writer": args[3],
                "extractor_version": args[4],
                "content_hash": args[1],
                "classification": args[2],
                "tenant": args[5],
            }
        else:
            raise AssertionError(f"unexpected execute: {sql}")

    def _concept_by_id(self, concept_id: str) -> dict[str, Any]:
        return next(r for r in self.db["concepts"].values() if r["concept_id"] == concept_id)

    # --- helpers -------------------------------------------------------------

    def concept(self, key: str) -> dict[str, Any]:
        return self.db["concepts"][key]

    def kind_id(self, name: str) -> str:
        return next(k["kind_id"] for k in self.db["kinds"] if k["dedupe_key"] == name.lower())

    def writes(self) -> list[str]:
        return [c for c in self.calls if c.lstrip().startswith(("INSERT", "UPDATE", "DELETE"))]


class _Acquire:
    def __init__(self, conn: _Conn) -> None:
        self.conn = conn

    async def __aenter__(self) -> _Conn:
        return self.conn

    async def __aexit__(self, *exc: Any) -> None:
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


async def _import(
    conn: _Conn,
    doc: str = DOC,
    *,
    classification: str = "internal",
    revision: str | None = None,
    expected: str | None = "unset",
):
    content_hash = hashlib.sha256(doc.encode()).hexdigest()
    if expected == "unset":
        stored = conn.db["entity"].get(URI)
        expected = stored["classification"] if stored else None
    return await _store(conn).import_ossie(
        tenant="default",
        actor="alice",
        plan=plan_import(doc),
        document=doc,
        content_hash=content_hash,
        classification=classification,
        source_revision=revision or f"sha256:{content_hash[:12]}",
        expected_classification=expected,
    )


def _with_tax(doc: str) -> str:
    return doc.replace(
        "      - {name: amount, expression: {sql: amount}}\n",
        "      - {name: amount, expression: {sql: amount}}\n"
        "      - {name: tax, expression: {sql: tax}}\n",
    )


def _seed_concept(conn: _Conn, key: str, state: str, kind_id: str | None = None) -> str:
    concept_id = f"existing-{key}"
    conn.db["concepts"][key] = {
        "concept_id": concept_id,
        "name": key,
        "dedupe_key": key,
        "state": state,
        "kind_id": kind_id,
        "kind_provenance_id": None,
    }
    return concept_id


async def test_first_import_writes_the_model_and_its_terms():
    conn = _Conn()
    outcome = await _import(conn, revision="abc123")
    assert outcome.status == "imported"
    assert outcome.entity_id == ENTITY
    entity = conn.db["entity"][URI]
    assert entity["source_revision"] == "abc123"
    assert entity["body"] == DOC
    assert entity["metadata"] == {
        "ossie_version": "0.3.0.dev0",
        "model": "sales",
        "imported_by": "alice",
    }
    keys = {
        "orders",
        "orders.customer_id",
        "orders.discount",
        "orders.amount",
        "customers",
        "customers.id",
        "revenue",
    }
    assert set(conn.db["concepts"]) == keys
    assert all(c["state"] == "confirmed" for c in conn.db["concepts"].values())
    # Every source, evidence and link-evidence row cites the model, bound to its revision.
    digest = hashlib.sha256(DOC.encode()).hexdigest()
    for rows in (conn.db["sources"], conn.db["evidence"], conn.db["link_evidence"]):
        assert rows and all(
            (r["entity_id"], r["hash"], r["classification"]) == (ENTITY, digest, "internal")
            for r in rows
        )
    types = sorted(r["type"] for r in conn.db["edges"].values())
    assert types == ["defined_in"] * 4 + ["references", "uses"]
    assert conn.db["graph_state"][ENTITY] == {
        "writer": "ossie",
        "extractor_version": MAPPING_VERSION,
        "content_hash": digest,
        "classification": "internal",
        "tenant": "default",
    }


async def test_concepts_get_the_ossie_kinds_and_their_lineage_rows():
    conn = _Conn()
    await _import(conn)
    kinds = {k["dedupe_key"]: k for k in conn.db["kinds"]}
    assert set(kinds) == {"semantic model", "semantic dataset", "semantic field", "semantic metric"}
    assert all(k["origin"] == "ossie" and k["state"] == "confirmed" for k in kinds.values())
    parent = kinds["semantic model"]["kind_id"]
    assert kinds["semantic field"]["parent_kind_id"] == parent
    assert all(lb["origin"] == "ossie" for lb in conn.db["labels"])
    field = conn.concept("orders.amount")
    assert field["kind_id"] == kinds["semantic field"]["kind_id"]
    row = conn.db["provenance"][field["kind_provenance_id"] - 1]
    assert row["activity"] == "import"
    assert row["agent"] == f"importer:{MAPPING_VERSION}"
    assert row["detail"]["element"] == "datasets/orders/fields/amount"
    assert row["detail"]["refs"] == [{"element_kind": "kind", "element_id": field["kind_id"]}]
    assert {i["provenance_id"] for i in conn.db["inputs"]} == {
        p["provenance_id"] for p in conn.db["provenance"]
    }
    assert all(i["entity_ids"] == [ENTITY] for i in conn.db["inputs"])
    # One activity id for the whole import.
    assert len({p["activity_id"] for p in conn.db["provenance"]}) == 1


async def test_every_written_element_has_an_audit_row_with_identifiers_only():
    conn = _Conn()
    await _import(conn)
    audited = {(a["target_kind"], a["target_id"]) for a in conn.db["audit"]}
    for row in conn.db["concepts"].values():
        assert ("concept", row["concept_id"]) in audited
    for row in conn.db["edges"].values():
        assert ("edge", row["edge_id"]) in audited
    for row in conn.db["links"].values():
        assert ("link", row["link_id"]) in audited
    assert sum(1 for a in conn.db["audit"] if a["target_kind"] == "kind") == 4
    concept_audit = next(a for a in conn.db["audit"] if a["target_kind"] == "concept")
    assert concept_audit["actor"] == "alice"
    assert concept_audit["from_state"] is None and concept_audit["to_state"] == "confirmed"
    assert set(concept_audit["after"]) == {"entity_id", "source_revision", "element"}


async def test_the_pending_access_row_is_written_first_in_the_transaction():
    conn = _Conn()
    token = security._pending.set(
        {
            "correlation_id": "c",
            "service": "pipeline",
            "principal": "alice",
            "roles": ["admin"],
            "tenant": "default",
            "auth_method": "oidc",
            "action": "graph.import",
            "resource": None,
            "decision": "allow",
            "reason": "allowed",
            "policy_package": "opencg.admin",
            "policy_revision": "r",
        }
    )
    try:
        await _import(conn)
    finally:
        security._pending.reset(token)
    assert len(conn.db["access"]) == 1
    first_write = conn.writes()[0]
    assert "INSERT INTO opencg.access_audit_log" in first_write


async def test_an_unchanged_reimport_writes_nothing():
    conn = _Conn()
    await _import(conn)
    conn.calls.clear()
    token = security._pending.set(dict(_PENDING))
    try:
        outcome = await _import(conn)
        # Left for the guard, which writes the allow row after the handler.
        assert security._pending.get() is not None
    finally:
        security._pending.reset(token)
    assert outcome.status == "unchanged"
    assert outcome.entity_id == ENTITY
    assert conn.writes() == []


async def test_a_new_revision_or_classification_rewrites_everything():
    conn = _Conn()
    await _import(conn)
    lineage_before = len(conn.db["provenance"])
    outcome = await _import(conn, classification="public")
    assert outcome.status == "imported"
    assert {s["classification"] for s in conn.db["sources"]} == {"public"}
    assert len(conn.db["provenance"]) > lineage_before
    conn.calls.clear()
    assert (await _import(conn, classification="public", revision="v2")).status == "imported"


async def test_a_mapping_version_change_rewrites_an_unchanged_document():
    conn = _Conn()
    await _import(conn)
    conn.db["graph_state"][ENTITY]["extractor_version"] = "ossie-import/v0"
    assert (await _import(conn)).status == "imported"


async def test_a_changed_document_replaces_the_contribution_and_reports_removals():
    conn = _Conn()
    await _import(conn)
    discount = conn.concept("orders.discount")
    assert discount["kind_id"] is not None
    changed = DOC.replace("      - {name: discount, expression: {sql: discount}}\n", "").replace(
        "      - {name: amount, expression: {sql: amount}}\n",
        "      - {name: amount, expression: {sql: amount}}\n      - {name: tax, expression: {sql: tax}}\n",
    )
    conn.db["audit"].clear()
    outcome = await _import(conn, changed)
    assert outcome.removed == {"concepts": 1, "edges": 1, "links": 1}
    sourced = {s["concept_id"] for s in conn.db["sources"]}
    assert discount["concept_id"] not in sourced
    assert conn.concept("orders.tax")["concept_id"] in sourced
    # The removed concept keeps its state and loses the kind this model gave it.
    assert discount["state"] == "confirmed"
    assert discount["kind_id"] is None
    removed = [a for a in conn.db["audit"] if a["reason"] == "ossie import: removed from model"]
    assert {(a["target_kind"], a["from_state"], a["to_state"]) for a in removed} == {
        ("concept", "confirmed", "confirmed"),
        ("edge", "confirmed", "confirmed"),
        ("link", "confirmed", "confirmed"),
    }
    assert discount["concept_id"] in {a["target_id"] for a in removed}


async def test_a_tombstoned_element_is_not_reported_or_changed_as_removed():
    conn = _Conn()
    await _import(conn)
    discount = conn.concept("orders.discount")
    discount["state"] = "tombstoned"
    kind_before = discount["kind_id"]
    conn.db["audit"].clear()
    changed = DOC.replace("      - {name: discount, expression: {sql: discount}}\n", "")
    outcome = await _import(conn, changed)
    # Its edge to `orders` and its link were skipped with it, not removed.
    assert outcome.removed == {"concepts": 0, "edges": 0, "links": 0}
    assert discount["kind_id"] == kind_before
    assert discount["concept_id"] not in {a["target_id"] for a in conn.db["audit"]}


async def test_a_tombstoned_model_is_rewritten_and_its_tombstone_cleared():
    conn = _Conn()
    await _import(conn)
    conn.db["entity"][URI]["tombstoned_at"] = "2026-12-10"
    conn.calls.clear()
    outcome = await _import(conn)
    assert outcome.status == "imported"
    assert conn.db["entity"][URI]["tombstoned_at"] is None
    assert conn.writes()


async def test_a_candidate_is_promoted_and_a_tombstoned_concept_is_left_alone():
    conn = _Conn()
    candidate = _seed_concept(conn, "customers", "candidate")
    tombstoned = _seed_concept(conn, "orders.discount", "tombstoned")
    outcome = await _import(conn)
    assert conn.concept("customers")["state"] == "confirmed"
    promotion = next(a for a in conn.db["audit"] if a["target_id"] == candidate)
    assert (promotion["from_state"], promotion["to_state"]) == ("candidate", "confirmed")
    assert conn.concept("orders.discount")["state"] == "tombstoned"
    assert tombstoned not in {s["concept_id"] for s in conn.db["sources"]}
    assert tombstoned not in {p["target_id"] for p in conn.db["provenance"]}
    assert tombstoned not in {a["target_id"] for a in conn.db["audit"]}
    # Its defined_in edge to orders is skipped too.
    assert not any(k[0] == tombstoned for k in conn.db["edges"])
    assert outcome.skipped == 2


async def test_an_owners_kind_is_kept():
    conn = _Conn()
    _seed_concept(conn, "customers", "confirmed", kind_id="party-kind")
    await _import(conn)
    customers = conn.concept("customers")
    assert customers["kind_id"] == "party-kind"
    assert customers["kind_provenance_id"] is None
    row = next(p for p in conn.db["provenance"] if p["target_id"] == customers["concept_id"])
    assert "kind_id" not in row["detail"]


async def test_a_clashing_kind_of_another_origin_is_not_used():
    conn = _Conn()
    conn.db["kinds"].append(
        {
            "kind_id": "induced-1",
            "dedupe_key": "semantic dataset",
            "parent_kind_id": None,
            "origin": "induced",
            "state": "candidate",
        }
    )
    await _import(conn)
    assert conn.concept("orders")["kind_id"] is None
    assert conn.concept("orders.amount")["kind_id"] == conn.kind_id("Semantic field")


async def test_a_tombstoned_ossie_kind_is_not_recreated():
    conn = _Conn()
    await _import(conn)
    field_kind = conn.kind_id("Semantic field")
    next(k for k in conn.db["kinds"] if k["kind_id"] == field_kind)["state"] = "tombstoned"
    conn.db["graph_state"].clear()
    await _import(conn, _with_tax(DOC.replace("name: sales", "name: sales2")), expected=None)
    assert sum(1 for k in conn.db["kinds"] if k["dedupe_key"] == "semantic field") == 1
    assert conn.concept("orders.tax")["kind_id"] is None


async def test_a_renamed_ossie_kind_is_still_used_and_not_recreated():
    conn = _Conn()
    await _import(conn)
    field_kind = conn.kind_id("Semantic field")
    next(k for k in conn.db["kinds"] if k["kind_id"] == field_kind)["dedupe_key"] = "measure"
    await _import(conn, _with_tax(DOC.replace("name: sales", "name: sales2")), expected=None)
    assert sum(1 for k in conn.db["kinds"] if k["kind_id"] == field_kind) == 1
    assert not any(k["dedupe_key"] == "semantic field" for k in conn.db["kinds"])
    assert conn.concept("orders.amount")["kind_id"] == field_kind
    # A field only the second model declares gets the renamed kind from it.
    assert conn.concept("orders.tax")["kind_id"] == field_kind


async def test_children_get_no_parent_when_the_parent_kind_clashes():
    conn = _Conn()
    conn.db["kinds"].append(
        {
            "kind_id": "manual-1",
            "dedupe_key": "semantic model",
            "parent_kind_id": None,
            "origin": "manual",
            "state": "confirmed",
        }
    )
    await _import(conn)
    children = [k for k in conn.db["kinds"] if k["origin"] == "ossie"]
    assert len(children) == 3 and all(k["parent_kind_id"] is None for k in children)


async def test_existing_links_keep_their_origin_and_tombstoned_links_are_skipped():
    conn = _Conn()
    await _import(conn)
    orders = conn.concept("orders")["concept_id"]
    customers = conn.concept("customers")["concept_id"]
    conn.db["links"][(orders, ENTITY)].update(origin="manual", state="candidate")
    conn.db["links"][(customers, ENTITY)]["state"] = "tombstoned"
    conn.db["graph_state"].clear()
    await _import(conn)
    manual = conn.db["links"][(orders, ENTITY)]
    assert (manual["origin"], manual["state"]) == ("manual", "confirmed")
    assert manual["link_id"] in {e["link_id"] for e in conn.db["link_evidence"]}
    tombstoned = conn.db["links"][(customers, ENTITY)]
    assert tombstoned["state"] == "tombstoned"
    assert tombstoned["link_id"] not in {e["link_id"] for e in conn.db["link_evidence"]}


async def test_a_deprecated_type_or_link_type_writes_none_of_it():
    conn = _Conn()
    conn.db["vocab"].discard("references")
    conn.db["link_vocab_live"] = False
    await _import(conn)
    assert "references" not in {r["type"] for r in conn.db["edges"].values()}
    assert conn.db["links"] == {}


async def test_two_relationships_between_one_pair_are_one_edge_with_two_evidence_rows():
    doc = DOC.replace(
        "metrics:\n",
        "  - {name: customers_to_orders, from: customers, to: orders, cardinality: OneToMany,\n"
        "     from_columns: [id], to_columns: [customer_id]}\nmetrics:\n",
        1,
    )
    conn = _Conn()
    await _import(conn, doc)
    refs = [r for r in conn.db["edges"].values() if r["type"] == "references"]
    assert len(refs) == 1
    spans = sorted(e["span"] for e in conn.db["evidence"] if e["edge_id"] == refs[0]["edge_id"])
    assert spans == ["relationships/customers_to_orders", "relationships/orders_to_customers"]
    assert sum(1 for p in conn.db["provenance"] if p["target_id"] == refs[0]["edge_id"]) == 1


async def test_a_classification_change_since_the_check_is_a_conflict():
    conn = _Conn()
    await _import(conn)
    with pytest.raises(ImportConflict):
        await _import(conn, classification="public", expected="confidential:legal")
    # A model that appeared after a check that found none.
    other = _Conn()
    await _import(other)
    with pytest.raises(ImportConflict):
        await _import(other, revision="v2", expected=None)


_PENDING = {
    "correlation_id": "c",
    "service": "pipeline",
    "principal": "alice",
    "roles": ["admin"],
    "tenant": "default",
    "auth_method": "oidc",
    "action": "graph.import",
    "resource": None,
    "decision": "allow",
    "reason": "allowed",
    "policy_package": "opencg.admin",
    "policy_revision": "r",
}


async def test_a_failure_leaves_nothing():
    conn = _Conn()
    conn.fail_on = "INSERT INTO opencg.relationship_evidence"
    token = security._pending.set(dict(_PENDING))
    try:
        with pytest.raises(RuntimeError):
            await _import(conn)
    finally:
        security._pending.reset(token)
    assert conn.rolled_back
    # The allow row was inserted before the failure, and rolled back with the rest.
    assert any("INSERT INTO opencg.access_audit_log" in c for c in conn.calls)
    assert conn.db["access"] == []
    assert conn.db["entity"] == {} and conn.db["concepts"] == {}
    assert conn.db["audit"] == [] and conn.db["provenance"] == []


# --- Owner edits, kind ownership and locking (code review round 1) --------------


async def test_a_renamed_concept_does_not_block_the_next_import():
    conn = _Conn()
    await _import(conn)
    # An owner renames `orders.discount`: same id, new dedupe key.
    renamed = conn.db["concepts"].pop("orders.discount")
    renamed.update(name="Order discount", dedupe_key="order discount")
    conn.db["concepts"]["order discount"] = renamed
    edited = next(r for r in conn.db["edges"].values() if r["type"] == "references")
    # And moves the references edge onto other endpoints, keeping its id.
    for key in [k for k, r in conn.db["edges"].items() if r is edited]:
        conn.db["edges"][("elsewhere", "references", "other")] = conn.db["edges"].pop(key)
    outcome = await _import(conn, DOC + "\n# a new revision\n")
    assert outcome.status == "imported"
    readded = conn.concept("orders.discount")
    assert readded["concept_id"] != renamed["concept_id"]
    assert readded["state"] == "confirmed"
    references = [k for k, r in conn.db["edges"].items() if r["type"] == "references"]
    assert len(references) == 2
    assert conn.db["edges"][references[1]]["edge_id"] != edited["edge_id"]


async def test_an_ossie_kind_set_by_an_owner_is_kept():
    conn = _Conn()
    owner_pid = len(conn.db["provenance"]) + 1
    conn.db["provenance"].append(
        {"provenance_id": owner_pid, "activity": "edit", "target_id": "existing-orders"}
    )
    await _import(conn)  # creates the kinds
    metric_kind = conn.kind_id("Semantic metric")
    orders = conn.concept("orders")
    orders.update(kind_id=metric_kind, kind_provenance_id=owner_pid)
    await _import(conn, DOC + "\n# a new revision\n")
    assert orders["kind_id"] == metric_kind
    assert orders["kind_provenance_id"] == owner_pid
    # A kind the importer assigned is still the importer's to change.
    field = conn.concept("orders.amount")
    assert field["kind_id"] == conn.kind_id("Semantic field")


async def test_a_removed_concepts_kind_is_cleared_even_when_its_kind_was_tombstoned():
    conn = _Conn()
    await _import(conn)
    discount = conn.concept("orders.discount")
    field_kind = discount["kind_id"]
    next(k for k in conn.db["kinds"] if k["kind_id"] == field_kind)["state"] = "tombstoned"
    changed = DOC.replace("      - {name: discount, expression: {sql: discount}}\n", "")
    await _import(conn, changed)
    assert discount["kind_id"] is None and discount["kind_provenance_id"] is None


async def test_imports_take_one_lock_per_tenant():
    conn = _Conn()
    await _import(conn)
    await _import(conn, DOC.replace("name: sales", "name: other"), expected=None)
    # Keyed by the tenant alone, so two models that share concepts never deadlock.
    assert conn.lock_keys == ["ossie-import:default", "ossie-import:default"]
    assert "pg_advisory_xact_lock" in conn.calls[0]


async def test_the_entitlement_lookup_finds_a_tombstoned_model():
    conn = _Conn()
    await _import(conn, classification="confidential:legal")
    conn.db["entity"][URI]["tombstoned_at"] = "2026-12-10"
    found = await _store(conn).find_ossie_entity(tenant="default", source_uri=URI)
    assert found == {
        "entity_id": ENTITY,
        "source": "ossie",
        "source_uri": URI,
        "classification": "confidential:legal",
    }


# --- Kind ownership across models, locks (code review round 2) ------------------


SHARED = """
version: 0.3.0.dev0
name: billing
datasets:
  - name: customers
    source: b.customers
    fields:
      - {name: id, expression: {sql: id}}
"""


async def test_a_kind_merged_by_an_owner_is_neither_replaced_nor_released():
    conn = _Conn()
    await _import(conn)
    discount = conn.concept("orders.discount")
    # A kind merge moves the concept to the owner's kind and keeps the pointer.
    discount["kind_id"] = "owner-kind"
    await _import(conn, DOC + "\n# a new revision\n")
    assert discount["kind_id"] == "owner-kind"
    changed = DOC.replace("      - {name: discount, expression: {sql: discount}}\n", "")
    await _import(conn, changed)
    assert discount["kind_id"] == "owner-kind"


async def test_another_models_kind_is_kept_and_cleared_on_removal():
    conn = _Conn()
    await _import(conn)  # sales, internal: kinds `customers`
    customers = conn.concept("customers")
    pointer = customers["kind_provenance_id"]
    await _import_model(conn, SHARED, "ossie://billing", "confidential:legal")
    # The confidential model doesn't take over the internal model's assignment.
    assert customers["kind_provenance_id"] == pointer
    # Sales drops `customers`: its kind goes, and nothing is attributed to billing.
    changed = DOC.replace("relationships:", "relationships_dropped:").replace(
        "  - name: customers\n    source: s.customers\n    fields:\n"
        "      - {name: id, expression: {sql: id}}\n",
        "",
    )
    provenance_before = len(conn.db["provenance"])
    await _import(conn, changed)
    assert customers["kind_id"] is None and customers["kind_provenance_id"] is None
    added = conn.db["provenance"][provenance_before:]
    assert not any(
        p["target_id"] == customers["concept_id"] and "kind_id" in p["detail"] for p in added
    )


async def test_name_match_evidence_on_the_model_is_neither_dropped_nor_counted():
    conn = _Conn()
    await _import(conn)
    # The name matcher proposed `orders` implemented_by a code symbol, citing the model.
    conn.db["edges"][("existing-orders", "implemented_by", "code-orders")] = {
        "edge_id": "name-match-edge",
        "type": "implemented_by",
        "state": "candidate",
        "confidence": 0.8,
    }
    match = {
        "edge_id": "name-match-edge",
        "entity_id": ENTITY,
        "span": None,
        "version": "name-match/v1",
        "hash": "h",
        "classification": "internal",
    }
    conn.db["evidence"].append(dict(match))
    outcome = await _import(conn, DOC + "\n# a new revision\n")
    assert outcome.removed["edges"] == 0
    assert match in conn.db["evidence"]
    assert "name-match-edge" not in {a["target_id"] for a in conn.db["audit"]}


async def test_concepts_are_locked_up_front_before_any_source_row():
    conn = _Conn()
    await _import(conn)
    assert sorted(conn.locked_concepts[0]) == sorted(conn.db["concepts"])
    lock = next(i for i, c in enumerate(conn.calls) if c.lstrip().startswith("SELECT 1 FROM"))
    delete = next(i for i, c in enumerate(conn.calls) if "DELETE FROM opencg.concept_source" in c)
    assert lock < delete
    assert "ORDER BY concept_id" in conn.calls[lock]


async def _import_model(conn: _Conn, doc: str, uri: str, classification: str):
    content_hash = hashlib.sha256(doc.encode()).hexdigest()
    stored = conn.db["entity"].get(uri)
    return await _store(conn).import_ossie(
        tenant="default",
        actor="alice",
        plan=plan_import(doc),
        document=doc,
        content_hash=content_hash,
        classification=classification,
        source_revision=f"sha256:{content_hash[:12]}",
        expected_classification=stored["classification"] if stored else None,
    )
