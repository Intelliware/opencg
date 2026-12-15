"""The relationship-inference job (add-background-enrichment, design D3, D6, D7).

`run_job` infers relations for one document; it raises on model errors so the
stream can retry and the scheduled loop can record. Everything that records a
failure goes through `state.record_failure`.
"""

from __future__ import annotations

import logging
from typing import Any

from opencg_pipeline.graph.infer import PROMPT_VERSION, DocConcept, infer_for_document
from opencg_pipeline.providers import ChatProvider
from opencg_pipeline.storage.catalog import CatalogStore
from opencg_shared import openCGConfig

from opencg_ingestion.enrichment import state
from opencg_ingestion.text_graph_writer import load_vocabulary, write_inferred_edges

log = logging.getLogger("opencg.enrichment.inference")

JOB = "relationship_inference"
JOB_VERSION = PROMPT_VERSION
SCHEDULE_NAME = "relationship_inference_recent"
SNIPPET_CHARS = 300

_DOCUMENT_SQL = """
SELECT entity_id::text, title, content_hash, classification
FROM opencg.entity
WHERE tenant = $1 AND entity_id = $2::uuid
  AND parent_entity_id IS NULL AND tombstoned_at IS NULL
"""

_CONCEPTS_SQL = """
SELECT cs.concept_id::text AS concept_id, cs.name, cs.description,
       ch.entity_id::text AS chunk_id, ch.body, ch.content_hash, ch.classification
FROM opencg.concept_source cs
JOIN opencg.concept c ON c.concept_id = cs.concept_id
JOIN opencg.entity ch ON ch.entity_id = cs.entity_id
WHERE cs.tenant = $1 AND ch.parent_entity_id = $2::uuid
  AND cs.entity_content_hash = ch.content_hash
  AND cs.entity_classification = ch.classification
  AND cs.name IS NOT NULL
  AND ch.tombstoned_at IS NULL AND c.state <> 'tombstoned'
ORDER BY cs.name, ch.entity_id
"""


def _snippet(body: str, name: str) -> str:
    at = body.lower().find(name.lower())
    if at < 0:
        return " ".join(body[:SNIPPET_CHARS].split())
    start = max(0, at - SNIPPET_CHARS // 3)
    return " ".join(body[start : start + SNIPPET_CHARS].split())


def collect_concepts(
    rows: list[dict[str, Any]], max_concepts: int
) -> tuple[list[DocConcept], dict[str, tuple[str, str]]]:
    """Group a document's concept-source rows by concept; chunk revisions by chunk id."""
    grouped: dict[str, dict[str, Any]] = {}
    chunks: dict[str, tuple[str, str]] = {}
    for row in rows:
        chunks[row["chunk_id"]] = (row["content_hash"], row["classification"])
        g = grouped.setdefault(
            row["concept_id"],
            {"name": row["name"], "description": row["description"], "chunks": [], "snippet": ""},
        )
        if row["chunk_id"] not in g["chunks"]:
            g["chunks"].append(row["chunk_id"])
        if not g["snippet"]:
            g["snippet"] = _snippet(row["body"] or "", row["name"])
    ranked = sorted(grouped.items(), key=lambda kv: (-len(kv[1]["chunks"]), kv[1]["name"]))
    concepts = [
        DocConcept(cid, g["name"], g["description"], tuple(g["chunks"]), g["snippet"])
        for cid, g in ranked[:max_concepts]
    ]
    return concepts, chunks


def enough_cross_chunk_concepts(concepts: list[DocConcept]) -> bool:
    """At least two concepts, coming from at least two different chunks."""
    return len(concepts) >= 2 and len({ch for c in concepts for ch in c.chunk_ids}) >= 2


async def run_job(
    catalog: CatalogStore, chat: ChatProvider, cfg: openCGConfig, *, entity_id: str
) -> str:
    """Infer for one document: 'ok' or 'skipped'. Raises on a model error."""
    pool = catalog._require_pool()
    tenant = cfg.tenant
    doc = await pool.fetchrow(_DOCUMENT_SQL, tenant, entity_id)
    if doc is None:  # gone or tombstoned since the event
        return "skipped"
    content_hash = doc["content_hash"]
    if await state.job_is_current(
        pool,
        tenant=tenant,
        entity_id=entity_id,
        job=JOB,
        content_hash=content_hash,
        job_version=JOB_VERSION,
    ):
        return "skipped"
    icfg = cfg.enrichment.inference
    rows = [dict(r) for r in await pool.fetch(_CONCEPTS_SQL, tenant, entity_id)]
    concepts, chunks = collect_concepts(rows, icfg.max_concepts)
    if not enough_cross_chunk_concepts(concepts):
        await state.upsert_job_state(
            pool,
            tenant=tenant,
            entity_id=entity_id,
            job=JOB,
            content_hash=content_hash,
            job_version=JOB_VERSION,
            status="skipped",
            error="too_few_concepts",
        )
        return "skipped"
    vocabulary = await load_vocabulary(catalog, tenant)
    relations = await infer_for_document(
        title=doc["title"] or "",
        concepts=concepts,
        vocabulary=vocabulary,
        chat=chat,
        tenant=tenant,
        min_confidence=cfg.providers.extraction.min_confidence,
        timeout_seconds=icfg.timeout_seconds,
        entity_id=entity_id,
    )
    await write_inferred_edges(
        catalog=catalog,
        tenant=tenant,
        relations=relations,
        extractor_version=f"{PROMPT_VERSION}/{chat.model}",
        chunks=chunks,
    )
    await state.upsert_job_state(
        pool,
        tenant=tenant,
        entity_id=entity_id,
        job=JOB,
        content_hash=content_hash,
        job_version=JOB_VERSION,
        status="ok",
    )
    return "ok"


def reason_for(exc_or_message: BaseException | str) -> str:
    text = (
        type(exc_or_message).__name__ + " " + str(exc_or_message)
        if isinstance(exc_or_message, BaseException)
        else exc_or_message
    ).lower()
    if "timeout" in text or "timed out" in text:
        return "timeout"
    if "invalid json" in text:
        return "parse"
    return "provider"


def make_event_handler(catalog: CatalogStore, chat: ChatProvider, cfg: openCGConfig):
    """Stream handler: run the job for `document_created` and `document_updated` events."""

    async def handle(fields: dict[str, str]) -> str:
        if fields.get("type") not in ("document_created", "document_updated"):
            return "skipped"
        return await run_job(catalog, chat, cfg, entity_id=fields["entity_id"])

    return handle


def make_dead_letter(catalog: CatalogStore, cfg: openCGConfig):
    """After the runtime gives up on an entry, record the failure once (design D3)."""

    async def dead_letter(fields: dict[str, str], error: str, attempts: int) -> None:
        await state.record_failure(
            catalog._require_pool(),
            job=JOB,
            tenant=cfg.tenant,
            entity_id=fields["entity_id"],
            content_hash=fields.get("content_hash", ""),
            job_version=JOB_VERSION,
            attempts=attempts,
            error=error,
            reason=reason_for(error),
        )

    return dead_letter


async def run_recent(catalog: CatalogStore, chat: ChatProvider, cfg: openCGConfig) -> None:
    """The scheduled run: recent documents without a current job-state row, capped.

    A document's error is recorded and the run continues, so one bad document
    never fails the schedule.
    """
    icfg = cfg.enrichment.inference
    docs = await catalog.recent_documents_for_job(
        tenant=cfg.tenant,
        job=JOB,
        job_version=JOB_VERSION,
        recent_hours=icfg.recent_hours,
        limit=icfg.max_documents_per_run,
    )
    done = failed = 0
    for doc in docs:
        try:
            await run_job(catalog, chat, cfg, entity_id=doc["entity_id"])
            done += 1
        except Exception as exc:
            failed += 1
            log.warning("inference failed for entity %s: %s", doc["entity_id"], type(exc).__name__)
            await state.record_failure(
                catalog._require_pool(),
                job=JOB,
                tenant=cfg.tenant,
                entity_id=doc["entity_id"],
                content_hash=doc["content_hash"],
                job_version=JOB_VERSION,
                attempts=1,
                error=str(exc) or type(exc).__name__,
                reason=reason_for(exc),
            )
    log.info("relationship inference run: %d done, %d failed of %d", done, failed, len(docs))
