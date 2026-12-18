"""FastAPI server for the ingestion service.

Exposes a small HTTP surface used by the admin UI (via the pipeline proxy):
  GET  /healthz      — liveness
  GET  /readyz       — readiness (storage backends reachable)
  GET  /connectors   — supported + deferred connectors, with each configured
                       source's status
  POST /run/git      — start a git ingest in the background
  GET  /runs         — paged run history (Postgres), filterable by source and status
  GET  /runs/recent  — the 100 newest runs

The `opencg-ingest` Click CLI still works via `docker compose exec`; both
share the same `pipeline_runner.run_sync` code path. When configured sources
have schedules, the lifespan also runs the scheduler (`scheduler.py`).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request
from opencg_pipeline.providers import model_unavailable_warning
from opencg_pipeline.registry import build_embeddings
from opencg_pipeline.security import auth_of, make_guard, principal_of, tenant_of
from opencg_pipeline.storage import schema
from opencg_pipeline.storage.catalog import CatalogStore
from opencg_shared import (
    ConnectorStatus,
    IngestionRun,
    IngestionRunPage,
    load_config,
    metrics_app,
    openCGConfig,
    record_stage_tokens,
    setup_otel,
)
from opencg_shared.auth import Authenticator, settings_from_env, startup_checks
from opencg_shared.authz import OpaClient, is_valid_classification
from opencg_shared.logs import configure_logging, correlation_scope, request_log_middleware
from opencg_shared.metrics import record_ingestion_run, record_run_record_error
from pydantic import BaseModel, Field
from qdrant_client import AsyncQdrantClient
from starlette.routing import Route

from opencg_ingestion import ontology
from opencg_ingestion.connectors.registry import CONNECTORS, DEFERRED
from opencg_ingestion.pipeline_runner import RunActor
from opencg_ingestion.pipeline_runner import run as ingest_run
from opencg_ingestion.repo_url import RepoUrlError, validate_repo_url
from opencg_ingestion.runs import STATUSES, InvalidCursor, RunStore
from opencg_ingestion.scheduler import Scheduler, status_of
from opencg_ingestion.source_state import SourceStateStore
from opencg_ingestion.sources import ResolvedSource, resolve_sources
from opencg_ingestion.sync import SCHEDULER_ACTOR, run_source

# JSON lines on stderr from import on, so uvicorn's start-up lines are JSON too.
configure_logging("opencg-ingestion")
log = logging.getLogger(__name__)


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
    # An invalid source stops startup, naming the source and the field.
    sources = resolve_sources(cfg)
    cfg.warn_if_chat_unset(log)
    catalog = CatalogStore(cfg.postgres.url)
    await catalog.connect()
    runs = RunStore(
        catalog._require_pool(), cfg.tenant, retention_days=cfg.ingestion.runs.retention_days
    )
    app.state.cfg = cfg
    app.state.runs = runs
    app.state.catalog = catalog
    app.state.sources = sources
    app.state.state_store = SourceStateStore(catalog._require_pool())
    app.state.authenticator = Authenticator(auth_settings)
    app.state.opa = OpaClient()
    app.state.audit_pool = catalog._require_pool()
    app.state.scheduler = None
    scheduler_task = None
    await recover_run_history(runs, cfg.tenancy.tenants)
    if cfg.ingestion.scheduler.enabled and any(r.source.schedule for r in sources.values()):
        scheduler = Scheduler(
            [r.source for r in sources.values()],
            tenant=cfg.tenant,
            load_states=lambda: app.state.state_store.load_all(cfg.tenant),
            run_one=run_configured,
        )
        app.state.scheduler = scheduler
        scheduler_task = asyncio.create_task(scheduler.run_forever())
    communities_task = None
    if cfg.graph.communities.enabled and cfg.graph.communities.every_minutes > 0:
        from opencg_ingestion.communities.job import run_on_pool, schedule_loop

        pool = catalog._require_pool()
        communities_task = asyncio.create_task(
            schedule_loop(cfg.graph.communities, lambda: run_on_pool(pool, cfg, trigger="schedule"))
        )
    app.state.communities_task = communities_task
    try:
        yield
    finally:
        if communities_task is not None:
            communities_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await communities_task
        if scheduler_task is not None:
            scheduler_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await scheduler_task
        await catalog.close()
        await app.state.authenticator.close()
        await app.state.opa.close()


class RunRecordUnavailable(RuntimeError):
    """The run record could not be created, so the run was not started."""


async def recover_run_history(runs: RunStore, tenants: list[str] | None = None) -> None:
    """Startup: mark runs a restart cut short `interrupted`, then prune old history.

    Failures are logged and counted and never stop startup (design D4, D5).
    """
    try:
        interrupted = []
        for tenant in tenants or [None]:
            interrupted += await runs.recover_interrupted(tenant)
    except Exception as exc:
        record_run_record_error("recover")
        log.warning("could not mark interrupted runs: %s", type(exc).__name__)
    else:
        for connector in interrupted:
            record_ingestion_run(connector=connector, status="interrupted")
        if interrupted:
            log.warning("marked %d run(s) interrupted by a restart", len(interrupted))
    await prune_run_history(runs, tenants)


async def prune_run_history(runs: RunStore, tenants: list[str] | None = None) -> None:
    try:
        for tenant in tenants or [None]:
            await runs.prune(tenant)
    except Exception as exc:
        record_run_record_error("prune")
        log.warning("could not prune run history: %s", type(exc).__name__)


async def record_update(runs: RunStore, run_id: str, **fields) -> None:
    """Best-effort update of a run record: the ingest never fails because of it."""
    try:
        await runs.update(run_id, **fields)
    except Exception as exc:
        record_run_record_error("update")
        log.warning("could not update run %s: %s", run_id, type(exc).__name__)
    else:
        if fields.get("finished"):
            t = fields.get("tenant")
            await prune_run_history(runs, [t] if t else None)


# Every route except health and metrics is authenticated and authorized (design D9):
# calling port 8100 directly cannot bypass policy.
ROUTE_ACTIONS = {
    ("GET", "/connectors"): "ingestion.read",
    ("GET", "/runs"): "ingestion.read",
    ("GET", "/runs/recent"): "ingestion.read",
    ("POST", "/run/git"): "ingestion.run",
    ("POST", "/ontology/induce"): "graph.write",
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
async def connectors(request: Request) -> list[ConnectorStatus]:
    tenant = tenant_of(request)
    sources: dict[str, ResolvedSource] = getattr(app.state, "sources", {})
    scheduler: Scheduler | None = getattr(app.state, "scheduler", None)
    running = scheduler.running if scheduler else set()
    states: dict | None = {}
    if sources:
        try:
            states = await app.state.state_store.load_all(tenant)
        except Exception as exc:
            log.warning("could not read connector_state for /connectors: %s", exc)
            states = None
    now = datetime.now(UTC)
    enabled = scheduler is not None

    def statuses(connector: str) -> list:
        return [
            status_of(
                r.source,
                (states or {}).get(name),
                tenant=tenant,
                running=name in running,
                enabled=enabled,
                state_known=states is not None,
                now=now,
            )
            for name, r in sources.items()
            if r.source.connector == connector
        ]

    listed = [
        ConnectorStatus(name=name, supported=True, sources=statuses(name)) for name in CONNECTORS
    ]
    listed += [
        ConnectorStatus(name=name, supported=False, reason=reason)
        for name, reason in DEFERRED.items()
    ]
    return listed


async def run_configured(source, trigger: str) -> None:
    """One scheduled run of a configured source, recorded in the run history."""
    cfg: openCGConfig = app.state.cfg
    runs: RunStore = app.state.runs
    # `repo` stays empty: a configured URL is not exposed (design D10).
    try:
        run = await runs.add(
            connector=source.connector,
            repo=None,
            source=source.name,
            trigger=trigger,
            classification=source.classification,
            requested_by=SCHEDULER_ACTOR.principal,
        )
    except Exception as exc:
        # No run without a record: skip this tick, the scheduler tries again later.
        record_run_record_error("add")
        log.warning(
            "run history unavailable, skipped source %r: %s", source.name, type(exc).__name__
        )
        raise RunRecordUnavailable(f"run history is unavailable: {type(exc).__name__}") from exc
    await record_update(runs, run.run_id, status="running")
    try:
        summary = await run_source(
            source, cfg, cfg.tenant, run_id=run.run_id, actor=SCHEDULER_ACTOR
        )
    except Exception as exc:
        await record_update(runs, run.run_id, status="failed", error=str(exc), finished=True)
        raise
    await record_update(
        runs,
        run.run_id,
        status="succeeded",
        parents=summary.parents,
        chunks=summary.chunks,
        tombstoned=summary.tombstoned,
        embed_errors=summary.embed_errors,
        finished=True,
    )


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
    tenant = tenant_of(request)
    try:
        run = await runs.add(
            tenant=tenant,
            connector="git",
            repo=req.repo_url,
            classification=req.classification,
            requested_by=principal_of(request),
        )
    except Exception as exc:
        record_run_record_error("add")
        log.warning("run history unavailable, git run refused: %s", type(exc).__name__)
        raise HTTPException(
            status_code=503,
            detail={"code": "run_history_unavailable", "message": "run history is unavailable"},
        ) from exc
    auth = auth_of(request)
    actor = RunActor(
        principal=auth.identity.principal,
        roles=tuple(auth.identity.roles),
        auth_method=auth.auth_method,
    )

    async def task() -> None:
        with correlation_scope(run.run_id):
            try:
                await record_update(runs, run.run_id, status="running", tenant=tenant)
                summary = await ingest_run(
                    req.repo_url,
                    cfg,
                    tenant,
                    run_id=run.run_id,
                    classification=req.classification,
                    actor=actor,
                )
                await record_update(
                    runs,
                    run.run_id,
                    status="succeeded",
                    parents=summary.parents,
                    chunks=summary.chunks,
                    tombstoned=summary.tombstoned,
                    embed_errors=summary.embed_errors,
                    kinds_created=summary.kinds_created,
                    kinds_reused=summary.kinds_reused,
                    concepts_kinded=summary.concepts_kinded,
                    finished=True,
                    tenant=tenant,
                )
            except Exception as exc:
                # The type and the repository, not the message or traceback: a
                # failure while processing a document can quote it. The run
                # history keeps the error for the admin UI.
                log.error("git ingest failed for %s: %s", req.repo_url, type(exc).__name__)
                await record_update(
                    runs,
                    run.run_id,
                    status="failed",
                    error=str(exc),
                    finished=True,
                    tenant=tenant,
                )

    bg.add_task(task)
    return run


class KindInduceRequest(BaseModel):
    source: str = Field(min_length=1)


@app.post("/ontology/induce", status_code=202)
async def induce_kinds(req: KindInduceRequest, request: Request, bg: BackgroundTasks) -> dict:
    """Kind induction for one source, in the background (add-domain-ontology, I16).

    Runs for the caller's tenant: the chunks read and the kinds, labels and
    assignments written are that tenant's (add-multi-tenancy-foundations, D1).
    """
    cfg = app.state.cfg.for_tenant(tenant_of(request))
    if not cfg.providers.extraction.enabled or cfg.endpoint_for("chat") is None:
        raise HTTPException(
            status_code=409,
            detail={"code": "extraction_disabled", "message": "kind induction needs a chat model"},
        )
    prefix = ontology.source_prefix(req.source)

    async def task() -> None:
        with correlation_scope(f"induce-{uuid.uuid4()}"):
            try:
                summary = await ontology.induce(cfg, prefix)
            except Exception as exc:
                log.warning("kind induction failed for %s: %s", prefix, type(exc).__name__)
                return
            log.info("kind induction for %s: %s", prefix, ontology.describe(summary))

    bg.add_task(task)
    return {"status": "accepted", "source": prefix}


def _bad_query(code: str, message: str) -> HTTPException:
    return HTTPException(status_code=400, detail={"code": code, "message": message})


@app.get("/runs", response_model=IngestionRunPage)
async def runs_page(
    request: Request,
    limit: str = "50",
    before: str | None = None,
    source: str | None = None,
    status: str | None = None,
) -> IngestionRunPage:
    """Run history, newest first, with keyset paging (add-durable-ingestion-runs D6)."""
    try:
        size = int(limit)
    except ValueError:
        size = 0
    if not 1 <= size <= 200:
        raise _bad_query("invalid_limit", "limit must be a whole number from 1 to 200")
    if status is not None and status not in STATUSES:
        raise _bad_query("invalid_status", f"status must be one of: {', '.join(STATUSES)}")
    try:
        runs, next_before = await app.state.runs.list_page(
            limit=size,
            before=before,
            source=source or None,
            status=status or None,
            tenant=tenant_of(request),
        )
    except InvalidCursor as exc:
        raise _bad_query("invalid_cursor", str(exc)) from exc
    return IngestionRunPage(runs=runs, next_before=next_before)


@app.get("/runs/recent", response_model=list[IngestionRun])
async def runs_recent(request: Request) -> list[IngestionRun]:
    return await app.state.runs.list_recent(tenant_of(request))
