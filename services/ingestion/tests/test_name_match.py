"""Name-match `implemented_by` proposals (add-domain-ontology, D18)."""

from __future__ import annotations

from typing import Any

import pytest
from opencg_ingestion import name_match
from opencg_ingestion.name_match import match, propose_implemented_by, run_name_match, symbol_key


def _symbol(concept_id: str, name: str, file_id: str = "file-1", cls: str = "public") -> dict:
    return {
        "concept_id": concept_id,
        "name": name,
        "entity_id": file_id,
        "entity_content_hash": f"h-{file_id}",
        "entity_classification": cls,
    }


def _domain(
    concept_id: str,
    *,
    owner_name: str | None = None,
    owner_aliases: list[str] | None = None,
    source_id: str | None = None,
    source_name: str | None = None,
    source_aliases: list[str] | None = None,
    cls: str = "public",
) -> dict:
    return {
        "concept_id": concept_id,
        "owner_name": owner_name,
        "owner_aliases": owner_aliases or [],
        "source_id": source_id,
        "source_name": source_name,
        "source_aliases": source_aliases or [],
        "entity_content_hash": f"h-{source_id}" if source_id else None,
        "entity_classification": cls if source_id else None,
    }


def test_symbol_keys_drop_call_and_method_punctuation():
    assert symbol_key("settle_batch()") == symbol_key("settle_batch")
    assert symbol_key(".settle()") == "settle"


def test_a_contributed_alias_matching_a_symbol_proposes_a_match():
    symbols, matches = match(
        [_symbol("sym", "InteracGateway")],
        [
            _domain(
                "interac",
                source_id="chunk-1",
                source_name="Interac",
                source_aliases=["InteracGateway"],
            )
        ],
    )
    assert set(matches) == {("interac", "sym")}
    how = matches[("interac", "sym")]
    assert how.sources == {"chunk-1": ("h-chunk-1", "public")} and not how.owner
    assert symbols["sym"].files == {"file-1": ("h-file-1", "public")}


def test_short_keys_never_match():
    _, matches = match([_symbol("sym", "id()")], [_domain("c", owner_name="ID")])
    assert matches == {}


def test_an_owner_name_match_is_marked_as_owner_text():
    _, matches = match([_symbol("sym", "Ledger")], [_domain("c", owner_name="ledger")])
    assert matches[("c", "sym")].owner is True
    assert matches[("c", "sym")].sources == {}


class _Conn:
    def __init__(
        self, symbols: list[dict], domain: list[dict], *, edge_state: str | None = None
    ) -> None:
        self.symbols = symbols
        self.domain = domain
        self.edge_state = edge_state
        self.evidence: set[tuple[str, str, str]] = set()
        self.provenance: list[tuple] = []
        self.edges: list[tuple] = []
        self.calls: list[str] = []

    async def fetch(self, sql: str, *args: Any) -> list[dict]:
        return self.symbols if "c.symbol_id IS NOT NULL" in sql else self.domain

    async def fetchrow(self, sql: str, *args: Any) -> dict | None:
        if "INSERT INTO opencg.relationship_edge" in sql:
            self.edges.append(args)
            if self.edge_state is not None:
                return {"edge_id": args[0], "state": self.edge_state, "created": False}
            return {"edge_id": args[0], "state": "candidate", "created": len(self.edges) == 1}
        return None

    async def fetchval(self, sql: str, *args: Any) -> Any:
        if "relationship_evidence" in sql:
            key = (args[0], args[1], args[6])
            if key in self.evidence:
                return False
            self.evidence.add(key)
            return True
        if "INSERT INTO opencg.graph_provenance " in sql:
            self.provenance.append(args)
            return len(self.provenance)
        return None

    async def execute(self, sql: str, *args: Any) -> None:
        self.calls.append(sql)


async def _no_age(*args: Any, **kwargs: Any) -> None:
    return None


@pytest.mark.asyncio
async def test_a_match_writes_evidence_for_both_sides_and_one_lineage_row(monkeypatch):
    monkeypatch.setattr(name_match, "reflect_edge", _no_age)
    conn = _Conn(
        [_symbol("sym", "InteracGateway")],
        [
            _domain(
                "interac",
                source_id="chunk-1",
                source_name="InteracGateway",
                cls="confidential:payments",
            )
        ],
    )
    assert await propose_implemented_by(conn, "default") == 1
    roles = {(entity, role) for _, entity, role in conn.evidence}
    assert roles == {("file-1", "symbol"), ("chunk-1", "concept")}
    assert len(conn.provenance) == 1
    assert conn.edges[0][5] == name_match.CONFIDENCE


@pytest.mark.asyncio
async def test_rerunning_the_pass_adds_nothing(monkeypatch):
    monkeypatch.setattr(name_match, "reflect_edge", _no_age)
    conn = _Conn(
        [_symbol("sym", "InteracGateway")],
        [_domain("interac", source_id="chunk-1", source_name="InteracGateway")],
    )
    await propose_implemented_by(conn, "default")
    assert await propose_implemented_by(conn, "default") == 0
    assert len(conn.provenance) == 1


@pytest.mark.asyncio
async def test_an_owner_text_match_cites_the_code_file_on_the_concept_side(monkeypatch):
    monkeypatch.setattr(name_match, "reflect_edge", _no_age)
    conn = _Conn([_symbol("sym", "Ledger")], [_domain("c", owner_name="Ledger")])
    await propose_implemented_by(conn, "default")
    assert {(e, r) for _, e, r in conn.evidence} == {("file-1", "symbol"), ("file-1", "concept")}


@pytest.mark.asyncio
async def test_a_tombstoned_edge_is_left_alone(monkeypatch):
    monkeypatch.setattr(name_match, "reflect_edge", _no_age)
    conn = _Conn(
        [_symbol("sym", "Ledger")], [_domain("c", owner_name="Ledger")], edge_state="tombstoned"
    )
    assert await propose_implemented_by(conn, "default") == 0
    assert conn.evidence == set() and conn.provenance == []


class _BrokenPool:
    def acquire(self):
        raise RuntimeError("db down")


@pytest.mark.asyncio
async def test_the_pass_never_fails_a_run():
    assert await run_name_match(_BrokenPool(), "default") == 0
