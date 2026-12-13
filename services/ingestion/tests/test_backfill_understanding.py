"""`backfill-understanding` (add-document-understanding, design D4), on a fake pool.

The chat client is a stub: no test here makes a real model call.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from click.testing import CliRunner
from opencg_ingestion import backfill_understanding as bu
from opencg_ingestion import cli
from opencg_ingestion.backfill_understanding import (
    MissingUnderstandingColumn,
    backfill_understanding,
)
from opencg_pipeline.providers import ChatResult
from opencg_shared.config import UnderstandingCfg

MODEL = "gemma4:31b"
REPLY = json.dumps(
    {
        "understanding": "A procedure for escalating suspected fraud to the duty manager "
        "within one hour, for branch staff, relying on the Fraud Policy."
    }
)
SCHEMA = [
    ("audit_log", "estimated_cost_usd"),
    ("audit_log", "usage_by_provider"),
    ("audit_log", "auth_method"),
    ("access_audit_log", "id"),
    ("entity", "search_tsv"),
    ("entity", "description"),
    ("entity_edit_log", "edit_id"),
    ("entity", "understanding"),
    ("understanding_rating", "rating_id"),
]


def _uuid(i: int) -> str:
    return f"00000000-0000-0000-0000-{i:012d}"


class _Db:
    def __init__(self, n: int, *, columns=SCHEMA) -> None:
        self.columns = [
            {"table_schema": "opencg", "table_name": t, "column_name": c} for t, c in columns
        ]
        self.rows: dict[str, dict[str, Any]] = {
            _uuid(i): {
                "entity_id": _uuid(i),
                "source_uri": f"git://repo/{i}.md",
                "title": f"Doc {i}",
                "body": "x" * 4000,
                "content_hash": f"h{i}",
                "owner": None,
                "front_matter": None,
                "understanding": None,
                "understanding_meta": None,
            }
            for i in range(1, n + 1)
        }
        self.failures: list[tuple[str, str]] = []


class _Tx:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None


class _Conn:
    def __init__(self, db: _Db) -> None:
        self.db = db

    def transaction(self) -> _Tx:
        return _Tx()

    async def fetch(self, sql: str, *args: Any):
        if "information_schema" in sql:
            return [r for r in self.db.columns if r["table_name"] in args[0]]
        assert "parent_entity_id IS NULL AND tombstoned_at IS NULL" in sql
        tenant, after, limit = args
        rows = sorted(self.db.rows.values(), key=lambda r: r["entity_id"])
        rows = [r for r in rows if after is None or r["entity_id"] > after][:limit]
        return [
            {
                **r,
                # asyncpg returns JSONB as text
                "understanding_meta": json.dumps(r["understanding_meta"])
                if r["understanding_meta"] is not None
                else None,
            }
            for r in rows
        ]

    async def fetchrow(self, sql: str, *args: Any):
        if "FOR UPDATE" in sql:
            row = self.db.rows.get(args[1])
            if row is None:
                return None
            return {
                "understanding_hash": (row["understanding_meta"] or {}).get("understanding_hash")
            }
        # The quality recompute: no ratings in these tests.
        return {"quality_score": None, "quality_rating_count": 0}

    async def execute(self, sql: str, *args: Any) -> None:
        if "last_error" in sql:
            self.db.failures.append((args[1], args[2]))
            return
        assert "SET understanding = $3, understanding_meta = $4::jsonb" in sql
        tenant, entity_id, text, meta = args
        row = self.db.rows[entity_id]
        row.update(understanding=text, understanding_meta=json.loads(meta))


class _Acquire:
    def __init__(self, conn: _Conn) -> None:
        self.conn = conn

    async def __aenter__(self) -> _Conn:
        return self.conn

    async def __aexit__(self, *exc) -> None:
        return None


class _Pool:
    def __init__(self, db: _Db) -> None:
        self.conn = _Conn(db)

    def acquire(self) -> _Acquire:
        return _Acquire(self.conn)


class _Chat:
    model = MODEL
    provider = "ollama-cloud"

    def __init__(self, *, fail_after: int | None = None, reply: str = REPLY) -> None:
        self.calls = 0
        self.fail_after = fail_after
        self.reply = reply

    async def chat(self, **kwargs):
        if self.fail_after is not None and self.calls >= self.fail_after:
            raise KeyboardInterrupt  # the operator stops the run
        self.calls += 1
        return ChatResult(
            content=self.reply, tokens_in=1000, tokens_out=50, model=MODEL, provider=self.provider
        )


async def _run(db: _Db, chat: _Chat | None, **kwargs):
    lines: list[str] = []
    summary = await backfill_understanding(
        _Pool(db),
        chat=chat,
        understanding_cfg=UnderstandingCfg(),
        tenant="default",
        model=MODEL,
        echo=lines.append,
        **kwargs,
    )
    return summary, lines


@pytest.mark.asyncio
async def test_first_run_generates_and_reports_each_batch():
    db = _Db(5)
    chat = _Chat()
    summary, lines = await _run(db, chat, batch_size=2)
    assert chat.calls == 5
    assert summary.generated == 5
    assert (summary.tokens_in, summary.tokens_out) == (5000, 250)
    assert all(r["understanding"] for r in db.rows.values())
    assert len(lines) == 3  # one line per batch: 2 + 2 + 1
    assert "generated=2" in lines[0] and "tokens_in=2000" in lines[0] and "cost_usd=" in lines[0]


@pytest.mark.asyncio
async def test_second_run_makes_no_call():
    db = _Db(4)
    await _run(db, _Chat())
    chat = _Chat()
    summary, _ = await _run(db, chat)
    assert chat.calls == 0
    assert summary.skipped == 4
    assert summary.generated == 0


@pytest.mark.asyncio
async def test_interrupted_run_resumes_without_calling_again():
    db = _Db(5)
    with pytest.raises(KeyboardInterrupt):
        await _run(db, _Chat(fail_after=3), batch_size=2)
    assert sum(1 for r in db.rows.values() if r["understanding"]) == 3
    chat = _Chat()
    summary, _ = await _run(db, chat, batch_size=2)
    assert chat.calls == 2  # only the two not yet done
    assert summary.skipped == 3


@pytest.mark.asyncio
async def test_force_regenerates_current_understandings():
    db = _Db(2)
    await _run(db, _Chat())
    chat = _Chat()
    await _run(db, chat, force=True)
    assert chat.calls == 2


@pytest.mark.asyncio
async def test_dry_run_makes_no_call_and_estimates_tokens():
    db = _Db(3)
    summary, lines = await _run(db, None, dry_run=True)
    assert summary.to_call == 3
    assert summary.estimated_tokens_in > 3 * 1000  # 4,000 chars each is 1,000 tokens
    assert all(r["understanding"] is None for r in db.rows.values())
    assert "would_call=3" in lines[-1]


@pytest.mark.asyncio
async def test_limit_caps_the_calls():
    db = _Db(5)
    chat = _Chat()
    summary, _ = await _run(db, chat, limit=2)
    assert chat.calls == 2
    assert summary.generated == 2


@pytest.mark.asyncio
async def test_failures_are_counted_and_noted_but_the_run_goes_on():
    db = _Db(2)
    summary, _ = await _run(db, _Chat(reply='{"understanding": "Too short."}'))
    assert summary.failed == 2
    assert summary.tokens_in == 2000  # a parse failure still spent tokens
    assert [reason for _, reason in db.failures] == ["parse", "parse"]
    assert all(r["understanding"] is None for r in db.rows.values())


@pytest.mark.asyncio
async def test_refuses_to_start_without_the_column():
    db = _Db(1, columns=[c for c in SCHEMA if c != ("entity", "understanding")])
    with pytest.raises(MissingUnderstandingColumn, match="097_document_understanding.sql"):
        await _run(db, _Chat())


def test_cli_names_the_script_when_the_column_is_missing(monkeypatch):
    async def missing(*args, **kwargs):
        raise MissingUnderstandingColumn(
            "opencg.entity.understanding missing; apply "
            "infra/postgres/init/097_document_understanding.sql"
        )

    monkeypatch.setattr(cli, "_backfill_understanding", missing)
    result = CliRunner().invoke(cli.main, ["backfill-understanding", "--dry-run"])
    assert result.exit_code == 1
    assert "097_document_understanding.sql" in result.output


def test_cli_passes_its_options(monkeypatch):
    seen: dict[str, Any] = {}

    async def fake(cfg, **kwargs):
        seen.update(kwargs)
        return bu.UnderstandingBackfillSummary(read=1, to_call=1)

    monkeypatch.setattr(cli, "_backfill_understanding", fake)
    result = CliRunner().invoke(
        cli.main,
        ["backfill-understanding", "--limit", "5", "--force", "--dry-run", "--batch-size", "10"],
    )
    assert result.exit_code == 0, result.output
    assert seen == {"limit": 5, "force": True, "dry_run": True, "batch_size": 10}
    assert "would_call=1" in result.output
