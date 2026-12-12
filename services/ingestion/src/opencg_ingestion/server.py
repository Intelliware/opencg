"""FastAPI server for the ingestion service.

Exposes a small HTTP surface used by the admin UI (via the pipeline proxy):
  GET  /healthz      — liveness
  GET  /readyz       — readiness (storage backends reachable)
  GET  /connectors   — supported + deferred connectors
  POST /run/git      — start a git ingest in the background
  GET  /runs/recent  — in-memory history of recent runs

The `opencg-ingest` Click CLI still works via `docker compose exec`; both
share the same `pipeline_runner.run_sync` code path.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request
from opencg_pipeline.providers import model_unavailable_warning
from opencg_pipeline.registry import build_embeddings
from opencg_pipeline.security import auth_of, make_guard, principal_of
from opencg_pipeline.storage import schema
from opencg_pipeline.storage.catalog import CatalogStore
from opencg_shared import (
    ConnectorStatus,
    IngestionRun,
    load_config,
    metrics_app,
    openCGConfig,
    record_stage_tokens,
    setup_otel,
)
from opencg_shared.auth import Authenticator, settings_from_env, startup_checks
from opencg_shared.authz import OpaClient, is_valid_classification
from opencg_shared.logs import configure_logging, correlation_scope, request_log_middleware
from pydantic import BaseModel, Field
from qdrant_client import AsyncQdrantClient
from starlette.routing import Route

from opencg_ingestion.pipeline_runner import RunActor
from opencg_ingestion.pipeline_runner import run as ingest_run
from opencg_ingestion.repo_url import RepoUrlError, validate_repo_url
from opencg_ingestion.runs import RunStore

# JSON lines on stderr from import on, so uvicorn's start-up lines are JSON too.
configure_logging("opencg-ingestion")
log = logging.getLogger(__name__)


_DEFERRED_REASONS = {
    "confluence": "deferred: ships with add-confluence-connector",
    "custom-api": "deferred: ships with add-custom-api-connector",
    "web": "deferred: ships with add-web-indexer",
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    cfg = load_config()
    auth_settings = settings_from_env(
        tenant=cfg.tenant, stub_principal=cfg.identity.principal, stub_roles=cfg.identity.roles
    )
    startup_checks(auth_settings)
    setup_otel(
        "opencg-ingestion",
        cfg.telemetry.service_namespace,
        config_endpoint=cfg.telemetry.otlp_endpoint,
        export_logs=cfg.telemetry.export_logs,
    )
    cfg.warn_if_chat_unset(log)
    runs = RunStore(cap=100)
    catalog = CatalogStore(cfg.postgres.url)
    await catalog.connect()
    app.state.cfg = cfg
    app.state.runs = runs
    app.state.catalog = catalog
    app.state.authenticator = Authenticator(auth_settings)
    app.state.opa = OpaClient()
    app.state.audit_pool = catalog._require_pool()
    try:
        yield
    finally:
        await catalog.close()
        await app.state.authenticator.close()
        await app.state.opa.close()


# Every route except health and metrics is authenticated and authorized (design D9):
# calling port 8100 directly cannot bypass policy.
ROUTE_ACTIONS = {
    ("GET", "/connectors"): "ingestion.read",
    ("GET", "/runs/recent"): "ingestion.read",
    ("POST", "/run/git"): "ingestion.run",
}
guard = make_guard("ingestion", ROUTE_ACTIONS)

app = FastAPI(
    title="opencg-ingestion", lifespan=lifespan, dependencies=[Depends(guard, scope="function")]
)
app.router.routes.append(Route("/metrics", metrics_app))


# One request line per request (route template, never the path or query string);
# it also tags FastAPI's request span with the caller's correlation ID.
app.middleware("http")(request_log_middleware)


@app.get("/healthz")
async def healthz() -> dict:
    return {"status": "ok"}


@app.get("/readyz")
async def readyz() -> dict:
    cfg: openCGConfig = app.state.cfg
    # Postgres
    try:
        async with app.state.catalog._require_pool().acquire() as conn:  # type: ignore[attr-defined]
            await conn.execute("SELECT 1")
            missing = await schema.missing_schema(conn)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"postgres: {exc}") from exc
    if missing:
        raise HTTPException(status_code=503, detail=schema.describe(missing))
    # Qdrant
    qdrant = AsyncQdrantClient(url=cfg.qdrant.url)
    try:
        await qdrant.get_collections()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"qdrant: {exc}") from exc
    finally:
        await qdrant.close()
    # Embeddings: a real call, so its tokens are counted like any other.
    embeddings = build_embeddings(cfg)
    try:
        emb = await embeddings.embed("readyz")
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"embeddings: {exc}") from exc
    finally:
        await embeddings.close()
    record_stage_tokens(
        stage="readyz_probe",
        tenant=cfg.tenant,
        tokens_in=emb.tokens_in,
        tokens_out=0,
        model=emb.model,
        provider=emb.provider,
    )
    body: dict = {"status": "ready"}
    warning = model_unavailable_warning()
    if warning:
        body["warnings"] = [warning]
    return body


@app.get("/connectors", response_model=list[ConnectorStatus])
async def connectors() -> list[ConnectorStatus]:
    return [
        ConnectorStatus(name="git", supported=True),
        ConnectorStatus(name="confluence", supported=False, reason=_DEFERRED_REASONS["confluence"]),
        ConnectorStatus(name="custom-api", supported=False, reason=_DEFERRED_REASONS["custom-api"]),
        ConnectorStatus(name="web", supported=False, reason=_DEFERRED_REASONS["web"]),
    ]


class GitRunRequest(BaseModel):
    repo_url: str = Field(min_length=8)
    classification: str = "internal"


@app.post("/run/git", response_model=IngestionRun)
async def run_git(req: GitRunRequest, bg: BackgroundTasks, request: Request) -> IngestionRun:
    cfg: openCGConfig = app.state.cfg
    runs: RunStore = app.state.runs
    if not is_valid_classification(req.classification):
        raise HTTPException(
            status_code=400,
            detail={
                "code": "invalid_classification",
                "message": "classification must be public, internal or confidential:<domain> "
                "(domain: lowercase letters, digits and hyphens)",
            },
        )
    try:
        validate_repo_url(
            req.repo_url,
            allowed_hosts=cfg.ingestion.git.allowed_hosts,
            local_roots=cfg.ingestion.git.local_roots,
        )
    except RepoUrlError as exc:
        raise HTTPException(
            status_code=422, detail={"code": "repo_url_rejected", "message": str(exc)}
        ) from exc
    run = await runs.add(
        connector="git",
        repo=req.repo_url,
        classification=req.classification,
        requested_by=principal_of(request),
    )
    auth = auth_of(request)
    actor = RunActor(
        principal=auth.identity.principal,
        roles=tuple(auth.identity.roles),
        auth_method=auth.auth_method,
    )

    async def task() -> None:
        with correlation_scope(run.run_id):
            try:
                await runs.update(run.run_id, status="running")
                summary = await ingest_run(
                    req.repo_url,
                    cfg,
                    run_id=run.run_id,
                    classification=req.classification,
                    actor=actor,
                )
                await runs.update(
                    run.run_id,
                    status="succeeded",
                    parents=summary.parents,
                    chunks=summary.chunks,
                    tombstoned=summary.tombstoned,
                    finished=True,
                )
            except Exception as exc:
                # The type and the repository, not the message or traceback: a
                # failure while processing a document can quote it. The run
                # history keeps the error for the admin UI.
                log.error("git ingest failed for %s: %s", req.repo_url, type(exc).__name__)
                await runs.update(
                    run.run_id,
                    status="failed",
                    error=str(exc),
                    finished=True,
                )

    bg.add_task(task)
    return run


@app.get("/runs/recent", response_model=list[IngestionRun])
async def runs_recent() -> list[IngestionRun]:
    return await app.state.runs.list_recent()
