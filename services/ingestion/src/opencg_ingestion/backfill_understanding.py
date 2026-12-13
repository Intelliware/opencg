"""Backfill document understandings from stored bodies (add-document-understanding, D4).

Reads live parent documents in keyset batches by `entity_id`, applies the skip
rule (unless `force`), and asks the chat model for each remaining document
through the same `understand_document()` ingestion uses. After every batch it
reports documents generated, skipped and failed, tokens in and out, and cost so
far. Stopping and rerunning resumes, because documents already done are skipped.
`dry_run` makes no chat call: it counts the documents that would be called and
estimates their input tokens from body sizes.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from opencg_pipeline.storage import schema
from opencg_pipeline.storage.catalog import (
    record_understanding_failure_on,
    store_understanding_on,
)
from opencg_shared.config import UnderstandingCfg

from opencg_ingestion.understand import estimate_input_tokens, is_current, understand_document

SCRIPT = "097_document_understanding.sql"

_BATCH_SQL = """
SELECT entity_id::text, source_uri, title, body, content_hash, owner,
       metadata->'front_matter' AS front_matter, understanding_meta
FROM opencg.entity
WHERE tenant = $1 AND parent_entity_id IS NULL AND tombstoned_at IS NULL
  AND ($2::uuid IS NULL OR entity_id > $2::uuid)
ORDER BY entity_id
LIMIT $3
"""


class MissingUnderstandingColumn(RuntimeError):
    """The catalogue lacks what 097_document_understanding.sql adds."""


@dataclass
class UnderstandingBackfillSummary:
    read: int = 0
    generated: int = 0
    skipped: int = 0
    failed: int = 0
    to_call: int = 0  # dry run: documents that would be called
    tokens_in: int = 0
    tokens_out: int = 0
    estimated_tokens_in: int = 0
    cost_usd: float = 0.0
    cost_complete: bool = True

    def report(self, *, dry_run: bool) -> str:
        if dry_run:
            return (
                f"Backfill understandings (dry run): read={self.read} "
                f"would_call={self.to_call} skipped={self.skipped} "
                f"estimated_tokens_in={self.estimated_tokens_in}"
            )
        cost = f"{self.cost_usd:.4f}" + ("" if self.cost_complete else " (some calls unpriced)")
        return (
            f"Backfill understandings: read={self.read} generated={self.generated} "
            f"skipped={self.skipped} failed={self.failed} tokens_in={self.tokens_in} "
            f"tokens_out={self.tokens_out} cost_usd={cost}"
        )


def _json(value: Any) -> dict[str, Any] | None:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return None
    return dict(value) if isinstance(value, dict) else None


async def backfill_understanding(
    pool: Any,
    *,
    chat: Any | None,
    understanding_cfg: UnderstandingCfg,
    tenant: str,
    model: str,
    limit: int | None = None,
    force: bool = False,
    dry_run: bool = False,
    batch_size: int = 50,
    echo: Callable[[str], None] = print,
) -> UnderstandingBackfillSummary:
    """Generate understandings for live parent documents of `tenant`.

    `limit` caps the number of documents called (or, in a dry run, counted).
    `model` is the chat model the skip rule compares against.
    """
    async with pool.acquire() as conn:
        missing = await schema.missing_schema(conn)
    if SCRIPT in missing:
        raise MissingUnderstandingColumn(
            f"{', '.join(missing[SCRIPT])} missing; apply infra/postgres/init/{SCRIPT} "
            f"(make db-apply SQL={SCRIPT})"
        )
    if chat is None and not dry_run:
        raise ValueError("a chat client is needed unless dry_run is set")
    summary = UnderstandingBackfillSummary()
    after: str | None = None
    while True:
        async with pool.acquire() as conn:
            rows = [dict(r) for r in await conn.fetch(_BATCH_SQL, tenant, after, batch_size)]
            for row in rows:
                if limit is not None and summary.to_call >= limit:
                    echo(summary.report(dry_run=dry_run))
                    return summary
                summary.read += 1
                if not force and is_current(
                    row.get("understanding_meta"), content_hash=row["content_hash"], model=model
                ):
                    summary.skipped += 1
                    continue
                summary.to_call += 1
                if dry_run:
                    summary.estimated_tokens_in += estimate_input_tokens(
                        row.get("body") or "", understanding_cfg.max_input_tokens
                    )
                    continue
                fields = _json(row.get("front_matter")) or {}
                if row.get("owner"):
                    fields["owner"] = row["owner"]
                outcome = await understand_document(
                    chat=chat,
                    understanding_cfg=understanding_cfg,
                    tenant=tenant,
                    entity_id=row["entity_id"],
                    source_uri=row.get("source_uri") or row["entity_id"],
                    title=row.get("title"),
                    body=row.get("body") or "",
                    content_hash=row["content_hash"],
                    fields=fields,
                )
                summary.tokens_in += outcome.tokens_in
                summary.tokens_out += outcome.tokens_out
                if outcome.cost_usd is not None:
                    summary.cost_usd += outcome.cost_usd
                elif outcome.tokens_in or outcome.tokens_out:
                    summary.cost_complete = False
                result = outcome.understanding
                if result is None:
                    summary.failed += 1
                    await record_understanding_failure_on(
                        conn,
                        tenant=tenant,
                        entity_id=row["entity_id"],
                        reason=outcome.reason or "provider",
                    )
                    continue
                await store_understanding_on(
                    conn,
                    tenant=tenant,
                    entity_id=row["entity_id"],
                    text=result.text,
                    meta=result.meta,
                )
                summary.generated += 1
        echo(summary.report(dry_run=dry_run))
        if len(rows) < batch_size:
            return summary
        after = rows[-1]["entity_id"]
