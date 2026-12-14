"""`backfill-descriptions` (add-entity-descriptions, design D11), on a fake pool."""

from __future__ import annotations

import json
from typing import Any

import pytest
from click.testing import CliRunner
from opencg_ingestion import backfill, cli
from opencg_ingestion.backfill import (
    MissingDescriptionColumn,
    backfill_descriptions,
    recompute,
)

PARENT = "00000000-0000-0000-0000-000000000001"
CHUNK = "00000000-0000-0000-0000-000000000002"
OTHER = "00000000-0000-0000-0000-000000000003"

POLICY = (
    "---\ntitle: P\nsummary: How employees report suspected wrongdoing.\n"
    "owner: Chief Human Resources Officer\nclassification: confidential:hr\n"
    "doc_type: policy\n---\n# P\n\nBody.\n"
)
CHUNK_TEXT = "## Escalation\n\nEscalate to the duty manager within one hour of the report."
SCHEMA_COLUMNS = [
    {"table_schema": "opencg", "table_name": t, "column_name": c}
    for t, c in [
        ("audit_log", "estimated_cost_usd"),
        ("audit_log", "usage_by_provider"),
        ("audit_log", "auth_method"),
        ("access_audit_log", "id"),
        ("entity", "search_tsv"),
        ("entity", "description"),
        ("entity_edit_log", "edit_id"),
    ]
]


class _Conn:
    def __init__(self, db: _Db) -> None:
        self.db = db

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        if "information_schema" in sql:
            return [r for r in self.db.columns if r["table_name"] in args[0]]
        tenant, after, limit = args
        rows = sorted(self.db.rows.values(), key=lambda r: r["entity_id"])
        rows = [r for r in rows if after is None or r["entity_id"] > after][:limit]
        self.db.batches += 1
        out = []
        for r in rows:
            parent = self.db.rows.get(r["parent_entity_id"]) if r["parent_entity_id"] else None
            out.append(
                {
                    "entity_id": r["entity_id"],
                    "parent_entity_id": r["parent_entity_id"],
                    "body": r["body"],
                    "metadata": json.dumps(r["metadata"]),  # asyncpg returns JSONB as text
                    "description": r["description"],
                    "owner": r["owner"],
                    "parent_body": parent["body"] if parent else None,
                }
            )
        return out

    async def execute(self, sql: str, *args: Any) -> None:
        assert sql.strip().startswith("UPDATE opencg.entity")
        # Only description, owner and metadata are written.
        assert "SET description = $3, owner = $4, metadata = $5::jsonb" in sql
        tenant, entity_id, description, owner, metadata = args
        row = self.db.rows[entity_id]
        row.update(description=description, owner=owner, metadata=json.loads(metadata))
        self.db.updates.append(entity_id)


class _Acquire:
    def __init__(self, conn: _Conn) -> None:
        self.conn = conn

    async def __aenter__(self) -> _Conn:
        return self.conn

    async def __aexit__(self, *exc: object) -> None:
        return None


class _Db:
    def __init__(self, rows: list[dict[str, Any]], *, columns=None) -> None:
        self.rows = {r["entity_id"]: r for r in rows}
        self.columns = SCHEMA_COLUMNS if columns is None else columns
        self.updates: list[str] = []
        self.batches = 0

    def acquire(self) -> _Acquire:
        return _Acquire(_Conn(self))


def _row(entity_id: str, body: str, *, parent: str | None = None, **extra: Any) -> dict:
    return {
        "entity_id": entity_id,
        "parent_entity_id": parent,
        "body": body,
        "metadata": {"path": "policy.md", "ext": ".md", "size": len(body), **extra},
        "description": None,
        "owner": None,
        # Columns the backfill must never touch.
        "title": "P",
        "content_hash": "hash",
        "updated_at": "2026-12-01",
        "classification": "internal",
        "tombstoned_at": "2026-12-02" if entity_id == OTHER else None,
    }


def _catalogue() -> _Db:
    return _Db(
        [
            _row(PARENT, POLICY),
            _row(CHUNK, CHUNK_TEXT, parent=PARENT, chunk_index=0, heading_path="Escalation"),
            _row(OTHER, '{"a": 1}'),  # tombstoned JSON file: read, gets no description
        ]
    )


@pytest.mark.asyncio
async def test_first_pass_updates_changed_rows_and_second_pass_none():
    db = _catalogue()
    before = {k: dict(v) for k, v in db.rows.items()}

    first = await backfill_descriptions(db, tenant="default", batch_size=2)

    assert first.read == 3
    assert db.batches == 2  # keyset batches of two
    parent, chunk, other = db.rows[PARENT], db.rows[CHUNK], db.rows[OTHER]
    assert parent["description"] == "How employees report suspected wrongdoing."
    assert parent["owner"] == "Chief Human Resources Officer"
    assert parent["metadata"]["front_matter"] == {"doc_type": "policy"}
    assert parent["metadata"]["description_source"] == "front_matter"
    assert chunk["description"].startswith("Escalate to the duty manager")
    assert chunk["owner"] == "Chief Human Resources Officer"  # from the parent row
    assert "front_matter" not in chunk["metadata"]
    assert chunk["metadata"]["heading_path"] == "Escalation"  # other keys kept
    assert other["description"] is None
    assert "description_source" not in other["metadata"]
    # The JSON row gains `description_derived: null`, so all three change once.
    assert first.changed == 3
    assert first.by_source == {"front_matter": 1, "first_paragraph": 1, "null": 1}
    for entity_id, row in db.rows.items():
        for column in ("title", "body", "content_hash", "updated_at", "classification"):
            assert row[column] == before[entity_id][column]
        assert row["tombstoned_at"] == before[entity_id]["tombstoned_at"]

    db.updates.clear()
    second = await backfill_descriptions(db, tenant="default", batch_size=2)
    assert second.changed == 0
    assert db.updates == []


@pytest.mark.asyncio
async def test_dry_run_writes_nothing():
    db = _catalogue()
    summary = await backfill_descriptions(db, tenant="default", dry_run=True)
    assert summary.changed == 3
    assert db.updates == []
    assert db.rows[PARENT]["description"] is None
    assert "would change=3" in summary.report(dry_run=True)


@pytest.mark.asyncio
async def test_missing_column_refuses_and_writes_nothing():
    db = _catalogue()
    db.columns = [c for c in SCHEMA_COLUMNS if c["column_name"] != "description"]
    with pytest.raises(MissingDescriptionColumn, match="096_entity_description.sql"):
        await backfill_descriptions(db, tenant="default")
    assert db.updates == [] and db.batches == 0


@pytest.mark.asyncio
async def test_edited_description_is_kept_and_derived_refreshed():
    db = _catalogue()
    db.rows[PARENT].update(
        description="An admin's text.",
        metadata={
            "path": "policy.md",
            "description_source": "edited",
            "description_derived": "stale",
            "description_derived_source": "first_paragraph",
            "description_edited_by": "alice",
            "description_edited_at": "2026-12-11T00:00:00+00:00",
        },
    )
    await backfill_descriptions(db, tenant="default")
    meta = db.rows[PARENT]["metadata"]
    assert db.rows[PARENT]["description"] == "An admin's text."
    assert meta["description_source"] == "edited"
    assert meta["description_derived"] == "How employees report suspected wrongdoing."
    assert meta["description_derived_source"] == "front_matter"
    assert meta["description_edited_by"] == "alice"


def test_recompute_drops_a_stale_front_matter_on_a_chunk():
    row = {
        "entity_id": CHUNK,
        "parent_entity_id": PARENT,
        "body": CHUNK_TEXT,
        "metadata": {"path": "policy.md", "front_matter": {"doc_type": "x"}},
        "description": None,
    }
    _, owner, meta = recompute(row, parent_owner="CFO")
    assert owner == "CFO"
    assert "front_matter" not in meta


def test_cli_missing_column_exits_non_zero_naming_the_script(monkeypatch):
    async def refuse(cfg, *, dry_run, batch_size):
        raise MissingDescriptionColumn(
            "opencg.entity.description missing; apply 096_entity_description.sql"
        )

    monkeypatch.setattr(cli, "load_config", lambda: object())
    monkeypatch.setattr(cli, "_backfill", refuse)
    result = CliRunner().invoke(cli.main, ["backfill-descriptions"])
    assert result.exit_code != 0
    assert "096_entity_description.sql" in result.output


def test_cli_prints_counts(monkeypatch):
    calls: list[dict] = []

    async def fake(cfg, *, dry_run, batch_size):
        calls.append({"dry_run": dry_run, "batch_size": batch_size})
        summary = backfill.BackfillSummary(read=3, changed=1)
        summary.by_source.update({"front_matter": 2, "null": 1})
        return summary

    monkeypatch.setattr(cli, "load_config", lambda: object())
    monkeypatch.setattr(cli, "_backfill", fake)
    result = CliRunner().invoke(
        cli.main, ["backfill-descriptions", "--dry-run", "--batch-size", "7"]
    )
    assert result.exit_code == 0, result.output
    assert calls == [{"dry_run": True, "batch_size": 7}]
    assert "read=3 would change=1 by_source: front_matter=2 null=1" in result.output
