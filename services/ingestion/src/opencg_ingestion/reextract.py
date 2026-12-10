"""Re-run text graph extraction over existing catalog chunks.

A chunk is skipped only when `opencg.entity_graph_state` holds a record for its
current `content_hash` and `classification` at the current or a newer extractor
version, so chunks extracted before those records existed (including ones that
yielded concepts but no edges) are processed. `force` re-extracts every
selected chunk.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from datetime import datetime

from opencg_pipeline.graph.extract import PROMPT_VERSION, extract_for_chunk
from opencg_pipeline.graph.kinds import ExtractionKinds, load_extraction_kinds
from opencg_pipeline.graph.lineage import model_agent
from opencg_pipeline.providers import OllamaChat, OllamaEmbeddings
from opencg_pipeline.storage.catalog import CatalogStore
from opencg_pipeline.storage.vector import VectorIndex
from opencg_shared import openCGConfig, record_stage_tokens

from opencg_ingestion.text_graph_writer import load_vocabulary, write_text_graph

log = logging.getLogger(__name__)


@dataclass
class ReextractSummary:
    succeeded: int = 0
    failed: int = 0
    skipped: int = 0


def current_extractor_version(model: str) -> str:
    return f"{PROMPT_VERSION}/{model}"


def version_is_current_or_newer(existing: str | None, current: str) -> bool:
    if not existing:
        return False
    pattern = re.compile(r"^text-extractor/v(\d+)(?:/|$)")
    existing_match = pattern.match(existing)
    current_match = pattern.match(current)
    if existing_match and current_match:
        return int(existing_match.group(1)) >= int(current_match.group(1))
    return existing == current


def is_current(row: dict, version: str) -> bool:
    """True when the chunk's graph record matches its revision at `version` or newer."""
    return (
        row.get("state_content_hash") is not None
        and row.get("state_content_hash") == row.get("content_hash")
        and row.get("state_classification") == row.get("classification")
        and version_is_current_or_newer(row.get("state_extractor_version"), version)
    )


async def reextract_chunks(
    cfg: openCGConfig,
    *,
    source: str | None = None,
    since: datetime | None = None,
    force: bool = False,
) -> ReextractSummary:
    chat_cfg = cfg.providers.chat
    if not cfg.providers.extraction.enabled or chat_cfg is None:
        return ReextractSummary()
    catalog = CatalogStore(cfg.postgres.url)
    chat = OllamaChat(
        base_url=chat_cfg.base_url,
        model=chat_cfg.model,
        api_key=chat_cfg.api_key,
        provider=chat_cfg.provider,
    )
    vectors = VectorIndex(
        url=cfg.qdrant.url,
        collection_prefix=cfg.qdrant.collection_prefix,
        vector_size=cfg.qdrant.vector_size,
        distance=cfg.qdrant.distance,
    )
    embeddings = OllamaEmbeddings(
        base_url=cfg.ollama.base_url,
        model=cfg.ollama.embedding_model,
        api_key=cfg.ollama.api_key,
        provider=cfg.embeddings_endpoint().provider,
    )
    version = current_extractor_version(chat_cfg.model)
    await catalog.connect()
    try:
        vocabulary = await load_vocabulary(catalog, cfg.tenant)
        kinds = await load_extraction_kinds(catalog._require_pool(), cfg, embeddings)
        rows = await _list_chunks(
            catalog,
            tenant=cfg.tenant,
            source=source,
            since=since,
        )
        return await reextract_rows(
            catalog,
            chat,
            rows,
            cfg=cfg,
            vocabulary=vocabulary,
            version=version,
            force=force,
            kinds=kinds,
            vectors=vectors,
            embeddings=embeddings,
        )
    finally:
        await chat.close()
        await vectors.close()
        await embeddings.close()
        await catalog.close()


async def reextract_rows(
    catalog: CatalogStore,
    chat: OllamaChat,
    rows: list[dict],
    *,
    cfg: openCGConfig,
    vocabulary: list[str],
    version: str,
    force: bool,
    kinds: ExtractionKinds | None = None,
    vectors: VectorIndex | None = None,
    embeddings: OllamaEmbeddings | None = None,
) -> ReextractSummary:
    summary = ReextractSummary()
    chat_cfg = cfg.providers.chat
    agent = model_agent(
        chat_cfg.provider if chat_cfg else None,
        chat_cfg.model if chat_cfg else None,
        PROMPT_VERSION,
    )
    for row in rows:
        if not force and is_current(row, version):
            summary.skipped += 1
            continue
        try:
            subset = []
            if kinds is not None:
                vector = await chunk_vector(row, cfg=cfg, vectors=vectors, embeddings=embeddings)
                subset = kinds.subset(vector, row["classification"])
            result, _ = await extract_for_chunk(
                chunk_text=row["body"],
                chunk_entity_id=row["entity_id"],
                vocabulary=vocabulary,
                chat=chat,
                tenant=cfg.tenant,
                min_confidence=cfg.providers.extraction.min_confidence,
                timeout_seconds=cfg.providers.extraction.timeout_seconds,
                kinds=subset,
                allow_new_kinds=cfg.graph.ontology.grounding == "annotate",
            )
            await write_text_graph(
                catalog=catalog,
                tenant=cfg.tenant,
                chunk_entity_id=row["entity_id"],
                result=result,
                extractor_version=version,
                content_hash=row["content_hash"],
                classification=row["classification"],
                agent=agent,
                kinds=kinds,
            )
            summary.succeeded += 1
        except Exception as exc:
            summary.failed += 1
            log.warning("re-extract failed for chunk %s: %s", row["entity_id"], exc)
    return summary


async def chunk_vector(
    row: dict,
    *,
    cfg: openCGConfig,
    vectors: VectorIndex | None,
    embeddings: OllamaEmbeddings | None,
) -> list[float] | None:
    """The chunk's stored vector (D19); embedded, token-accounted, when it is missing."""
    if vectors is not None:
        try:
            stored = await vectors.vector_of(
                source=row.get("source") or "git", entity_id=row["entity_id"]
            )
        except Exception as exc:
            log.info("vector lookup failed for chunk %s: %s", row["entity_id"], exc)
            stored = None
        if stored:
            return stored
    if embeddings is None:
        return None
    emb = await embeddings.embed(row["body"])
    record_stage_tokens(
        stage="ingest_embed",
        tenant=cfg.tenant,
        tokens_in=emb.tokens_in,
        tokens_out=0,
        model=emb.model,
        provider=emb.provider,
    )
    return list(emb.vector)


def reextract_sync(
    cfg: openCGConfig,
    *,
    source: str | None = None,
    since: datetime | None = None,
    force: bool = False,
) -> ReextractSummary:
    return asyncio.run(reextract_chunks(cfg, source=source, since=since, force=force))


async def _list_chunks(
    catalog: CatalogStore,
    *,
    tenant: str,
    source: str | None,
    since: datetime | None,
) -> list[dict]:
    clauses = [
        "entity.tenant = $1",
        "entity.parent_entity_id IS NOT NULL",
        "entity.tombstoned_at IS NULL",
    ]
    params: list[object] = [tenant]
    if source:
        params.append(source)
        clauses.append(f"entity.source = ${len(params)}")
    if since:
        params.append(since)
        clauses.append(f"entity.updated_at >= ${len(params)}")
    async with catalog._require_pool().acquire() as conn:
        rows = await conn.fetch(
            f"""
            SELECT entity.entity_id::text, entity.body, entity.source,
                   entity.content_hash, entity.classification,
                   state.content_hash AS state_content_hash,
                   state.classification AS state_classification,
                   state.extractor_version AS state_extractor_version
            FROM opencg.entity entity
            LEFT JOIN opencg.entity_graph_state state
              ON state.entity_id = entity.entity_id
            WHERE {' AND '.join(clauses)}
            ORDER BY entity.updated_at, entity.entity_id
            """,
            *params,
        )
    return [dict(row) for row in rows]
