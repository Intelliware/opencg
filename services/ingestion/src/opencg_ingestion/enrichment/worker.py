"""The `enrichment-worker` entry point (add-background-enrichment, design D2, D8).

`build_runtime` is the registration list: each enrichment job adds its stream
consumer or schedule here. `serve` runs the runtime beside a small HTTP app
with `/healthz` and `/metrics` (single process, so the default Prometheus
registry applies: no multiprocess mode).
"""

from __future__ import annotations

import asyncio
import logging
import signal
from datetime import timedelta
from typing import Any

import uvicorn
from opencg_pipeline.registry import build_chat
from opencg_pipeline.storage.catalog import CatalogStore
from opencg_shared import openCGConfig
from opencg_shared.metrics import metrics_app
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from opencg_ingestion.enrichment import inference
from opencg_ingestion.enrichment.events import INGEST_STREAM
from opencg_ingestion.enrichment.freshness import SCHEDULE_NAME as FRESHNESS
from opencg_ingestion.enrichment.freshness import freshness_sweep
from opencg_ingestion.enrichment.runtime import Runtime
from opencg_ingestion.enrichment.usage_score import SCHEDULE_NAME as USAGE_SCORE
from opencg_ingestion.enrichment.usage_score import usage_score

log = logging.getLogger("opencg.enrichment.worker")

PORT = 8190
INGEST_GROUP = "enrichment"


async def _ack_without_work(fields: dict[str, str]) -> str:
    """Inference is off: acknowledge ingest events so the stream doesn't fill up."""
    return "skipped"


async def _no_dead_letter(fields: dict[str, str], error: str, attempts: int) -> None:
    return None


def _chat_client(cfg: openCGConfig) -> Any | None:
    """The chat client, or None when no chat endpoint is configured."""
    endpoint = cfg.endpoint_for("chat")
    if endpoint is None or not endpoint.base_url:
        log.warning("enrichment.inference.enabled is true but no chat endpoint is configured")
        return None
    return build_chat(endpoint)


def build_runtime(cfg: openCGConfig, *, valkey: Any, catalog: CatalogStore) -> Runtime:
    """Register every job. With `enrichment.enabled` false nothing is registered."""
    runtime = Runtime(
        valkey=valkey, pool=catalog._require_pool(), cfg=cfg.enrichment, tenant=cfg.tenant
    )
    if not cfg.enrichment.enabled:
        return runtime

    async def sweep() -> None:
        await freshness_sweep(catalog, tenant=cfg.tenant, cfg=cfg.enrichment.freshness)

    runtime.every(FRESHNESS, timedelta(minutes=cfg.enrichment.freshness.interval_minutes), sweep)

    async def score_usage() -> None:
        await usage_score(catalog._require_pool(), cfg=cfg.usage.score)

    # Runs whenever the worker does, so scores exist before anyone turns the boost on.
    runtime.every(USAGE_SCORE, timedelta(minutes=cfg.usage.score.interval_minutes), score_usage)
    if not cfg.enrichment.inference.enabled:
        # Always consume ingest events (design D9); with inference off they are acked.
        runtime.consume(INGEST_STREAM, INGEST_GROUP, _ack_without_work, _no_dead_letter)
        return runtime
    chat = _chat_client(cfg)
    if chat is not None:
        # Without a chat client no consumer is registered, so events stay unread
        # in the stream (never acked without a job) until an endpoint exists.
        runtime.consume(
            INGEST_STREAM,
            INGEST_GROUP,
            inference.make_event_handler(catalog, chat, cfg),
            inference.make_dead_letter(catalog, cfg),
            job=inference.JOB,
        )

    async def infer_recent() -> None:
        if chat is None:
            raise RuntimeError("no chat endpoint configured")
        await inference.run_recent(catalog, chat, cfg)

    runtime.every(
        inference.SCHEDULE_NAME,
        timedelta(hours=cfg.enrichment.inference.interval_hours),
        infer_recent,
    )
    return runtime


def health_app(*, catalog: CatalogStore, valkey: Any) -> Starlette:
    async def healthz(request):
        try:
            await catalog._require_pool().fetchval("SELECT 1")
            await valkey.ping()
        except Exception as exc:
            return JSONResponse({"status": "unavailable", "error": type(exc).__name__}, 503)
        return JSONResponse({"status": "ok"})

    return Starlette(routes=[Route("/healthz", healthz), Route("/metrics", metrics_app)])


async def open_dependencies(cfg: openCGConfig) -> tuple[CatalogStore, Any]:
    import redis.asyncio as redis

    catalog = CatalogStore(cfg.postgres.url)
    await catalog.connect()
    return catalog, redis.from_url(cfg.valkey.url, decode_responses=True)


async def serve(cfg: openCGConfig) -> None:
    catalog, valkey = await open_dependencies(cfg)
    runtime = build_runtime(cfg, valkey=valkey, catalog=catalog)
    server = uvicorn.Server(
        uvicorn.Config(
            health_app(catalog=catalog, valkey=valkey),
            host="0.0.0.0",
            port=PORT,
            log_level="warning",
        )
    )
    loop = asyncio.get_running_loop()

    def _shutdown() -> None:
        runtime.stop()
        server.should_exit = True

    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, _shutdown)
    log.info("enrichment worker up (enabled=%s)", cfg.enrichment.enabled)
    try:
        await asyncio.gather(runtime.run(), server.serve())
    finally:
        await valkey.aclose()
        await catalog.close()


async def run_schedule_once(cfg: openCGConfig, name: str) -> bool:
    """Run one schedule now, ignoring its interval (the smoke step uses this)."""
    catalog, valkey = await open_dependencies(cfg)
    try:
        runtime = build_runtime(cfg, valkey=valkey, catalog=catalog)
        return await runtime.run_schedule(name, force=True)
    finally:
        await valkey.aclose()
        await catalog.close()
