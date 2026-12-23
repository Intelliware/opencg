"""Kind and link writes in `storage/ontology.py`: audit, edit lineage, label rules."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

import pytest
from opencg_pipeline.storage.graph import GraphStore

INTO = "11111111-1111-1111-1111-111111111111"
FROM = "22222222-2222-2222-2222-222222222222"
LABEL = "33333333-3333-3333-3333-333333333333"
LINK = "44444444-4444-4444-4444-444444444444"


def _kind(kind_id: str, state: str = "candidate") -> dict[str, Any]:
    now = datetime(2026, 12, 10)
    return {
        "kind_id": kind_id,
        "tenant": "default",
        "dedupe_key": "payment rail",
        "parent_kind_id": None,
        "iri": None,
        "origin": "induced",
        "state": state,
        "created_at": now,
        "updated_at": now,
        "tombstoned_at": None,
    }


class _Tx:
    def __init__(self, conn: _Conn) -> None:
        self.conn = conn

    async def __aenter__(self) -> _Conn:
        return self.conn

    async def __aexit__(self, exc_type, exc, tb) -> None:
        self.conn.rolled_back = exc_type is not None


class _Conn:
    """Answers by SQL shape; records every statement."""

    def __init__(self, kinds: dict[str, dict[str, Any]], *, from_labels=(), into_keys=()) -> None:
        self.kinds = kinds
        self.from_labels = list(from_labels)
        self.into_keys = list(into_keys)
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.rolled_back = False
        self.link_conflict = False

    async def fetchrow(self, sql: str, *args: Any):
        self.calls.append((sql, args))
        if "FROM opencg.concept_kind k" in sql:
            row = self.kinds.get(args[1])
            return dict(row) if row else None
        if "FROM opencg.kind_label l" in sql:
            return {
                "label_id": LABEL,
                "kind_id": INTO,
                "field": "alias",
                "value": "Payment network",
                "dedupe_key": "payment network",
                "state": "candidate",
                "origin": "induced",
                "provenance_id": 7,
                "created_at": datetime(2026, 12, 10),
            }
        return None

    async def fetch(self, sql: str, *args: Any):
        self.calls.append((sql, args))
        if "SELECT dedupe_key FROM opencg.kind_label" in sql:
            return [{"dedupe_key": k} for k in self.into_keys]
        if "SELECT label_id::text, dedupe_key FROM opencg.kind_label" in sql:
            return [{"label_id": i, "dedupe_key": k} for i, k in self.from_labels]
        return []

    async def fetchval(self, sql: str, *args: Any):
        self.calls.append((sql, args))
        if "INSERT INTO opencg.graph_provenance " in sql:
            return len(self.calls)
        if "INSERT INTO opencg.concept_kind" in sql:
            return args[0]
        if "FROM opencg.concept_link_vocab" in sql:
            return True
        return None

    async def execute(self, sql: str, *args: Any):
        self.calls.append((sql, args))
        if "UPDATE opencg.concept_kind" in sql and "state = 'tombstoned'" in sql:
            self.kinds[args[0]] = {**self.kinds[args[0]], "state": "tombstoned"}
        elif "UPDATE opencg.concept_kind" in sql and "SET state = $2" in sql:
            self.kinds[args[0]] = {**self.kinds[args[0]], "state": args[1]}

    def transaction(self) -> _Tx:
        return _Tx(self)

    def sql(self, needle: str) -> list[tuple[Any, ...]]:
        return [args for sql, args in self.calls if needle in sql]

    def lineage(self) -> list[dict[str, Any]]:
        return [
            {
                "target_kind": a[1],
                "target_id": a[2],
                "activity": a[3],
                "agent": a[5],
                "detail": json.loads(a[6]),
            }
            for a in self.sql("INSERT INTO opencg.graph_provenance (")
        ]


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


@pytest.mark.asyncio
async def test_a_rename_keeps_the_old_name_as_an_alias_and_writes_an_edit_row():
    conn = _Conn({INTO: _kind(INTO)})
    await _store(conn).patch_kind(
        tenant="default",
        kind_id=INTO,
        actor="alice",
        reason=None,
        changes={"name": "Payment scheme"},
    )
    assert conn.sql("SET field = 'alias'") == [(INTO,)]
    inserted = conn.sql("INSERT INTO opencg.kind_label")
    assert [(a[3], a[4], a[6]) for a in inserted] == [("name", "Payment scheme", "confirmed")]
    assert conn.sql("INSERT INTO opencg.graph_audit_log")
    [row] = conn.lineage()
    assert row["activity"] == "edit" and row["agent"] == "principal:alice"
    assert row["detail"]["fields"] == ["name"]
    assert "Payment scheme" not in json.dumps(row["detail"])


@pytest.mark.asyncio
async def test_a_new_definition_rejects_the_old_one():
    conn = _Conn({INTO: _kind(INTO)})
    await _store(conn).patch_kind(
        tenant="default",
        kind_id=INTO,
        actor="alice",
        reason=None,
        changes={"definition": "How money moves"},
    )
    assert conn.sql("SET state = 'rejected'") == [(INTO,)]
    [label] = conn.sql("INSERT INTO opencg.kind_label")
    assert label[3:5] == ("definition", "How money moves") and label[5] is None


@pytest.mark.asyncio
async def test_editing_a_tombstoned_kind_is_a_missing_kind():
    conn = _Conn({INTO: _kind(INTO, "tombstoned")})
    assert (
        await _store(conn).patch_kind(
            tenant="default", kind_id=INTO, actor="alice", reason=None, changes={"name": "X"}
        )
        is None
    )
    assert not conn.lineage()


@pytest.mark.asyncio
async def test_promoting_a_kind_confirms_its_name_and_definition_not_its_aliases():
    conn = _Conn({INTO: _kind(INTO)})
    after = await _store(conn).transition_kind(
        tenant="default", kind_id=INTO, state="confirmed", actor="alice", reason=None
    )
    assert after["state"] == "confirmed"
    [confirm] = [sql for sql, _ in conn.calls if "kind_label SET state = 'confirmed'" in sql]
    assert "field IN ('name', 'definition')" in confirm
    assert conn.lineage()[0]["detail"] == {"from_state": "candidate", "to_state": "confirmed"}


@pytest.mark.asyncio
async def test_rejecting_an_alias_writes_a_label_edit_row():
    conn = _Conn({INTO: _kind(INTO, "confirmed")})
    after = await _store(conn).review_alias(
        tenant="default", kind_id=INTO, label_id=LABEL, state="rejected", actor="alice", reason=None
    )
    assert after["state"] == "rejected"
    assert conn.sql("UPDATE opencg.kind_label SET state = $2") == [(LABEL, "rejected")]
    [row] = conn.lineage()
    assert (row["target_kind"], row["target_id"]) == ("kind_label", LABEL)
    assert row["detail"]["refs"] == [{"element_kind": "kind", "element_id": INTO}]


@pytest.mark.asyncio
async def test_a_merge_moves_labels_with_their_provenance_and_records_them():
    conn = _Conn(
        {INTO: _kind(INTO, "confirmed"), FROM: _kind(FROM)},
        from_labels=[("label-a", "payment network"), ("label-b", "payment rail")],
        into_keys=["payment rail"],
    )
    after = await _store(conn).merge_kinds(
        tenant="default", into_id=INTO, from_ids=[FROM], actor="alice", reason=None
    )
    assert after["kind_id"] == INTO
    [move] = conn.sql("SET kind_id = $1, field = 'alias', state = 'confirmed'")
    assert move == (INTO, ["label-a"])
    assert not [sql for sql, _ in conn.calls if "provenance_id =" in sql and "kind_label" in sql]
    assert conn.sql("UPDATE opencg.concept SET kind_id = $1 WHERE kind_id = $2") == [(INTO, FROM)]
    assert conn.kinds[FROM]["state"] == "tombstoned"
    rows = {r["target_id"]: r for r in conn.lineage()}
    assert rows[FROM]["activity"] == rows[INTO]["activity"] == "merge"
    assert rows[FROM]["detail"]["moved_label_ids"] == ["label-a"]
    assert rows[INTO]["detail"]["merged_ids"] == [FROM]


@pytest.mark.asyncio
async def test_a_duplicate_link_is_reported_as_link_exists():
    conn = _Conn({})
    with pytest.raises(ValueError, match="link_exists"):
        await _store(conn).create_link(
            tenant="default",
            concept_id=LINK,
            actor="alice",
            link_type="implemented_by",
            entity_id=None,
            target_iri="https://svc.example/pay",
            label=None,
            state="confirmed",
        )
    assert conn.rolled_back and not conn.lineage()


class _TenantConn(_Conn):
    """Kinds and links exist only in `acme`; another tenant's ids return no rows."""

    OWN_KIND = "00000000-0000-0000-0000-00000000aaa1"
    OWN_LINK = "00000000-0000-0000-0000-00000000bbb1"
    FOREIGN = "00000000-0000-0000-0000-00000000ccc1"

    async def fetch(self, sql: str, *args: Any):
        self.calls.append((sql, args))
        if "FROM opencg.concept_kind k" in sql:
            return [
                {"kind_id": k, "parent_kind_id": None, "state": "accepted"}
                for k in args[1]
                if args[0] == "acme" and k == self.OWN_KIND
            ]
        if "FROM opencg.concept_link cl" in sql:
            return [
                {"link_id": i, "entity_id": None}
                for i in args[1]
                if args[0] == "acme" and i == self.OWN_LINK
            ]
        return []


@pytest.mark.asyncio
async def test_ontology_inputs_never_read_another_tenants_labels_evidence_or_provenance():
    conn = _TenantConn({})
    c = _TenantConn
    await _store(conn).load_ontology_inputs(
        tenant="acme",
        kind_ids=[c.OWN_KIND, c.FOREIGN],
        link_ids=[c.OWN_LINK, c.FOREIGN],
        provenance_ids=[41],
        entity_ids=[],
        merged_concept_ids=[],
    )
    (labels,) = conn.sql("FROM opencg.kind_label l")
    assert labels == ("acme", [c.OWN_KIND])
    (evidence,) = conn.sql("FROM opencg.concept_link_evidence ev")
    assert evidence == ("acme", [c.OWN_LINK])
    (inputs,) = conn.sql("FROM opencg.graph_provenance_input i")
    assert inputs[0] == "acme"
    for needle in ("l.tenant = $1", "e.tenant = $1", "p.tenant = $1"):
        assert any(needle in sql for sql, _ in conn.calls), needle
