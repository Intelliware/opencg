"""`induce-kinds` and `classify-concepts`: kind induction and classification on demand.

Both use the configured chat model and the ingestion embedder, so the work is
token-accounted under `kind_induction` and `concept_classify` like the
post-run hook (add-domain-ontology, D3 and D6).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from opencg_pipeline.graph.kinds import KindStore, OntologyRunner, OntologySummary
from opencg_pipeline.providers import OllamaChat, OllamaEmbeddings
from opencg_pipeline.storage.catalog import CatalogStore
from opencg_shared import openCGConfig


class ChatNotConfigured(RuntimeError):
    pass


def source_prefix(source: str) -> str:
    """`git://<repo>/` from a repository name or an already-prefixed source URI."""
    if "://" in source:
        return source if source.endswith("/") else source + "/"
    return f"git://{source.strip('/')}/"


async def _with_runner(
    cfg: openCGConfig, work: Callable[[OntologyRunner], Awaitable[OntologySummary]]
) -> OntologySummary:
    chat_cfg = cfg.providers.chat
    if chat_cfg is None:
        raise ChatNotConfigured("no chat provider is configured (providers.chat)")
    catalog = CatalogStore(cfg.postgres.url)
    chat = OllamaChat(
        base_url=chat_cfg.base_url,
        model=chat_cfg.model,
        api_key=chat_cfg.api_key,
        provider=chat_cfg.provider,
    )
    embeddings = OllamaEmbeddings(
        base_url=cfg.ollama.base_url,
        model=cfg.ollama.embedding_model,
        api_key=cfg.ollama.api_key,
        provider=cfg.embeddings_endpoint().provider,
    )
    await catalog.connect()
    try:
        runner = OntologyRunner(
            store=KindStore(catalog._require_pool(), cfg.tenant),
            cfg=cfg,
            chat=chat,
            embedder=embeddings,
        )
        return await work(runner)
    finally:
        await chat.close()
        await embeddings.close()
        await catalog.close()


def induce_sync(cfg: openCGConfig, source: str) -> OntologySummary:
    prefix = source_prefix(source)
    return asyncio.run(_with_runner(cfg, lambda r: r.induce(source_prefix=prefix)))


def classify_sync(cfg: openCGConfig, source: str | None, limit: int | None) -> OntologySummary:
    prefix = source_prefix(source) if source else None
    return asyncio.run(_with_runner(cfg, lambda r: r.classify(source_prefix=prefix, limit=limit)))


def describe(summary: OntologySummary) -> str:
    return (
        f"kinds_created={summary.kinds_created} kinds_reused={summary.kinds_reused} "
        f"concepts_kinded={summary.concepts_kinded} passes={summary.passes} "
        f"skipped={summary.skipped} errors={summary.errors}"
    )
