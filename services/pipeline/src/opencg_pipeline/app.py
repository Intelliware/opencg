"""FastAPI app — the retrieval pipeline."""

from __future__ import annotations

import logging
import os
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from opencg_shared import (
    ContextFragment,
    IdentityContext,
    RetrievalRequest,
    RetrievalResponse,
    StageUsage,
    UsageEnvelope,
    extract_context,
    load_config,
    metrics_app,
    openCGConfig,
    record_request,
    record_stage_tokens,
    setup_otel,
    stage_span,
    summarise_by_provider,
)
from opencg_shared.auth import Authenticator, settings_from_env, startup_checks
from opencg_shared.authz import OpaClient, PolicyUnavailable
from opencg_shared.metrics import observe_stage, record_profile_mismatch
from opencg_shared.otel import CORRELATION_HEADER, tag_request_span
from opentelemetry import trace
from starlette.datastructures import State
from starlette.routing import Route

from opencg_pipeline import admin_routes, audit_routes, security
from opencg_pipeline.graph import routes as graph_routes
from opencg_pipeline.providers import OllamaEmbeddings
from opencg_pipeline.stages import assemble, entitle, hybrid_retrieval, identity
from opencg_pipeline.storage import schema
from opencg_pipeline.storage.audit import AuditStore
from opencg_pipeline.storage.catalog import CatalogStore
from opencg_pipeline.storage.graph import GraphStore
from opencg_pipeline.storage.vector import VectorIndex
from opencg_pipeline.util import estimate_tokens, hash_context, sha256_text, snapshot_fingerprint

log = logging.getLogger(__name__)

_VERSION = "0.0.0"


@asynccontextmanager
async def lifespan(app: FastAPI):
    cfg = load_config()
    cfg.warn_if_chat_unset(logging.getLogger(__name__))
    # Refuse unsafe auth configuration before serving anything (design D1, D1a).
    auth_settings = settings_from_env(
        tenant=cfg.tenant, stub_principal=cfg.identity.principal, stub_roles=cfg.identity.roles
    )
    startup_checks(auth_settings)
    authenticator = Authenticator(auth_settings)
    opa = OpaClient()
    tracer = setup_otel(
        "opencg-pipeline",
        cfg.telemetry.service_namespace,
        config_endpoint=cfg.telemetry.otlp_endpoint,
    )
    catalog = CatalogStore(cfg.postgres.url)
    audit = AuditStore(cfg.postgres.url)
    graph = GraphStore(cfg.postgres.url)
    vector = VectorIndex(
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
    ingestion_url = os.environ.get("OPENCG__INGESTION__URL", "http://ingestion:8100")
    ingestion_client = httpx.AsyncClient(base_url=ingestion_url, timeout=30.0)
    await catalog.connect()
    await audit.connect()
    await graph.connect()
    app.state.cfg = cfg
    app.state.tracer = tracer
    app.state.catalog = catalog
    app.state.audit = audit
    app.state.graph = graph
    app.state.vector = vector
    app.state.embeddings = embeddings
    app.state.ingestion_client = ingestion_client
    app.state.authenticator = authenticator
    app.state.opa = opa
    app.state.audit_pool = audit._pool_required()
    try:
        yield
    finally:
        await catalog.close()
        await audit.close()
        await graph.close()
        await vector.close()
        await embeddings.close()
        await ingestion_client.aclose()
        await authenticator.close()
        await opa.close()


app = FastAPI(
    title="opencg-pipeline",
    lifespan=lifespan,
    dependencies=[Depends(security.guard, scope="function")],
)
app.router.routes.append(Route("/metrics", metrics_app))


@app.middleware("http")
async def _tag_correlation_id(request: Request, call_next):
    # FastAPI traces each request itself; tag its span so it (and, through
    # CorrelationIdSpanProcessor, its children) carry the caller's ID.
    tag_request_span(request.headers.get(CORRELATION_HEADER))
    return await call_next(request)


app.include_router(admin_routes.router)
app.include_router(graph_routes.router)
# Before `GET /audit/{audit_id}` below, which would otherwise capture `/audit/search`.
app.include_router(audit_routes.router)


@app.get("/healthz")
async def healthz() -> dict:
    return {"status": "ok"}


@app.get("/readyz")
async def readyz() -> dict:
    cfg: openCGConfig = app.state.cfg
    # Touch each backend cheaply. Errors surface as 503.
    try:
        async with app.state.catalog._require_pool().acquire() as conn:  # type: ignore[attr-defined]
            await conn.execute("SELECT 1")
            missing = await schema.missing_schema(conn)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"postgres: {exc}") from exc
    if missing:
        raise HTTPException(status_code=503, detail=schema.describe(missing))
    if not await app.state.opa.ready():
        raise HTTPException(status_code=503, detail="opa: not reachable")
    try:
        await app.state.vector._client.get_collections()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"qdrant: {exc}") from exc
    return {
        "status": "ready",
        "tenant": cfg.tenant,
        "embedding_model": cfg.ollama.embedding_model,
        "vector_size": cfg.qdrant.vector_size,
    }


@app.exception_handler(RequestValidationError)
async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    # Count rejected /retrieve calls; keep FastAPI's usual 422 body.
    if request.url.path == "/retrieve":
        record_request(tool="retrieve_for_context", outcome="rejected")
    return JSONResponse(status_code=422, content={"detail": jsonable_errors(exc)})


def jsonable_errors(exc: RequestValidationError) -> list:
    from fastapi.encoders import jsonable_encoder

    return jsonable_encoder(exc.errors())


@app.post("/retrieve", response_model=RetrievalResponse)
async def retrieve(req: RetrievalRequest, request: Request) -> RetrievalResponse:
    # Validate filters before any model call or audit row (improve-retrieval-basics D6).
    try:
        filters = hybrid_retrieval.parse_filters(req.filters)
    except hybrid_retrieval.InvalidFilters as exc:
        record_request(tool=req.tool, outcome="rejected")
        raise HTTPException(
            status_code=422, detail={"code": "invalid_arguments", "message": str(exc)}
        ) from None
    try:
        return await _retrieve(req, request, filters)
    except Exception:
        record_request(tool=req.tool, outcome="error")
        raise


_profile_mismatch_warned: set[str] = set()


def _warn_profile_mismatch(count: int, profile: str) -> None:
    """Log once per process: the index holds vectors from another embedding profile."""
    if profile not in _profile_mismatch_warned:
        _profile_mismatch_warned.add(profile)
        log.warning(
            "%d dense hits were embedded under a profile other than %r, or under an "
            "edited document prefix or template; re-ingest every source to finish the "
            "migration (docs/OPERATIONS.md)",
            count,
            profile,
        )


def _elapsed_ms(t0: float) -> int:
    return int((time.perf_counter() - t0) * 1000)


@dataclass(frozen=True)
class RetrievalCoreResult:
    """Output of `retrieve_core` shared by `/retrieve` and audit replay reruns."""

    fragments: list[ContextFragment]
    candidates: list[hybrid_retrieval.Candidate]
    kept: list[hybrid_retrieval.Candidate]
    decisions: list[dict]
    telemetry: dict
    by_stage: list[StageUsage]
    vector_collection: str
    vector_snapshot_id: str
    retriever_versions: dict
    top_k: int
    token_budget: int
    filters: dict[str, list[str]]
    context_hash: str


class _EntitlePolicyUnavailable(PolicyUnavailable):
    def __init__(self, message: str, candidates: list[hybrid_retrieval.Candidate]) -> None:
        super().__init__(message)
        self.candidates = candidates


async def retrieve_core(
    state: State,
    *,
    ident: IdentityContext,
    auth_method: str,
    correlation_id: str,
    tool: str,
    query: str,
    top_k: int | None,
    token_budget: int | None,
    filters: dict[str, list[str]],
    stage: str = "hybrid_retrieval",
) -> RetrievalCoreResult:
    """Run hybrid retrieval -> entitle -> assemble without writing an audit row."""
    cfg: openCGConfig = state.cfg
    tracer: trace.Tracer = state.tracer
    catalog: CatalogStore = state.catalog
    vector: VectorIndex = state.vector
    embeddings: OllamaEmbeddings = state.embeddings
    basics = cfg.retrieval.basics
    profile = cfg.embeddings.profile
    eff_top_k = top_k or cfg.retrieval.default_top_k
    eff_budget = token_budget or cfg.retrieval.default_token_budget
    by_stage: list[StageUsage] = []

    span_name = "pipeline.hybrid_retrieval" if stage == "hybrid_retrieval" else f"pipeline.{stage}"

    # ----- Stage 3: hybrid retrieval -------------------------------------------
    t0 = time.perf_counter()
    with stage_span(tracer, span_name, correlation_id) as span:
        candidates, retr_tel = await hybrid_retrieval.run(
            tenant=ident.tenant,
            query=query,
            top_k=eff_top_k,
            catalog=catalog,
            vector=vector,
            embeddings=embeddings,
            limit=hybrid_retrieval.candidate_limit(
                eff_top_k,
                backfill=basics.entitle_backfill,
                overfetch=cfg.retrieval.entitle_overfetch,
            ),
            options=hybrid_retrieval.RetrievalOptions(
                chunks_only=basics.lexical_chunks_only,
                english_fts=basics.english_fts,
                query_prefix=profile.query_prefix if basics.query_prefix else "",
                profile_name=profile.name,
                profile_fingerprint=profile.document_fingerprint,
                filters=filters,
            ),
        )
        span.set_attribute("dense_count", retr_tel["dense_count"])
        span.set_attribute("lexical_count", retr_tel["lexical_count"])
        span.set_attribute("fused_count", retr_tel["fused_count"])
        span.set_attribute("tombstoned_filtered", retr_tel["tombstoned_filtered"])
        span.set_attribute("profile_mismatch", retr_tel["profile_mismatch"])
        span.set_attribute("model", retr_tel["embed_model"])
        span.set_attribute("provider", retr_tel["embed_provider"])
        span.set_attribute("tokens_in", retr_tel["embed_tokens_in"])
    observe_stage(stage, time.perf_counter() - t0)
    if retr_tel["profile_mismatch"] and stage == "hybrid_retrieval":
        record_profile_mismatch(ident.tenant, retr_tel["profile_mismatch"])
        _warn_profile_mismatch(retr_tel["profile_mismatch"], cfg.embeddings.profile.name)
    embed_cost = record_stage_tokens(
        stage=stage,
        tenant=ident.tenant,
        tokens_in=retr_tel["embed_tokens_in"],
        tokens_out=0,
        model=retr_tel["embed_model"],
        provider=retr_tel["embed_provider"],
    )
    by_stage.append(
        StageUsage(
            stage=stage,
            model=retr_tel["embed_model"],
            provider=retr_tel["embed_provider"],
            tokens_in=retr_tel["embed_tokens_in"],
            latency_ms=_elapsed_ms(t0),
            cost_usd=embed_cost,
        )
    )

    # ----- Stage 5: entitle (one OPA call; denied never use budget) -----------
    t0 = time.perf_counter()
    with stage_span(tracer, "pipeline.entitle", correlation_id) as span:
        try:
            ent = await entitle.run(
                opa=state.opa,
                identity=ident,
                auth_method=auth_method,
                tool=tool,
                correlation_id=correlation_id,
                candidates=candidates,
                top_k=eff_top_k if basics.entitle_backfill else None,
            )
        except PolicyUnavailable as exc:
            log.warning("entitlement unavailable: %s", exc)
            span.set_attribute("error.reason", "policy_unavailable")
            raise _EntitlePolicyUnavailable(str(exc), candidates) from None
        span.set_attribute("candidates_in", len(candidates))
        span.set_attribute("denied", len(ent.denied))
        span.set_attribute("requested", ent.requested)
        span.set_attribute("allowed", len(ent.allowed))
        span.set_attribute("short", ent.short)
        span.set_attribute("policy_revision", ent.result.revision)
        span.set_attribute("latency_ms", _elapsed_ms(t0))
    observe_stage("entitle", time.perf_counter() - t0)
    by_stage.append(StageUsage(stage="entitle", latency_ms=_elapsed_ms(t0)))

    # ----- Stage 6: assemble (token budget) -----------------------------------
    t0 = time.perf_counter()
    with stage_span(tracer, "pipeline.assemble", correlation_id) as span:
        kept, budget_decisions = assemble.run(
            candidates=ent.allowed,
            token_budget=eff_budget,
            tokens_per_char=cfg.retrieval.tokens_per_char,
        )
        span.set_attribute("candidates_in", len(ent.allowed))
        span.set_attribute("kept", len(kept))
        span.set_attribute("budget", eff_budget)
    observe_stage("assemble", time.perf_counter() - t0)
    by_stage.append(StageUsage(stage="assemble", latency_ms=_elapsed_ms(t0)))

    # Every candidate, in retrieval order: deny (policy), drop (budget) or include.
    by_id = {d["entity_id"]: d for d in [*ent.denied, *ent.overflow, *budget_decisions]}
    decisions = [by_id[c.entity_id] for c in candidates if c.entity_id in by_id]

    fragments = [
        ContextFragment(
            entity_id=c.entity_id,
            source=c.source,
            source_uri=c.source_uri,
            title=c.title,
            text=c.text,
            score=c.score,
            tokens=estimate_tokens(c.text, tokens_per_char=cfg.retrieval.tokens_per_char),
            classification=c.classification,
        )
        for c in kept
    ]
    context_hash = hash_context([f.model_dump() for f in fragments])
    collections = retr_tel.get("collections") or []
    vector_collection = ",".join(collections)
    vector_snapshot_id = snapshot_fingerprint(
        profile.document_fingerprint,
        collections,
        [(c.entity_id, c.score) for c in candidates],
    )
    retriever_versions = {
        "pipeline": _VERSION,
        "embed_profile": profile.name,
        "embed_profile_fingerprint": profile.document_fingerprint,
        "chunks_only": basics.lexical_chunks_only,
        "english_fts": basics.english_fts,
        "query_prefix": basics.query_prefix,
        "entitle_backfill": basics.entitle_backfill,
        "entitle_overfetch": cfg.retrieval.entitle_overfetch,
        "tokens_per_char": cfg.retrieval.tokens_per_char,
        "policy_revision": ent.result.revision,
    }
    return RetrievalCoreResult(
        fragments=fragments,
        candidates=candidates,
        kept=kept,
        decisions=decisions,
        telemetry=retr_tel,
        by_stage=by_stage,
        vector_collection=vector_collection,
        vector_snapshot_id=vector_snapshot_id,
        retriever_versions=retriever_versions,
        top_k=eff_top_k,
        token_budget=eff_budget,
        filters=filters,
        context_hash=context_hash,
    )


async def _retrieve(
    req: RetrievalRequest, request: Request, filters: dict[str, list[str]]
) -> RetrievalResponse:
    tracer: trace.Tracer = app.state.tracer
    audit: AuditStore = app.state.audit
    cid = req.correlation_id
    auth = security.auth_of(request)
    # oidc / api-key: identity from the token only; none: the body's, else the stub.
    ident_in = security.body_identity_or(request, req.identity)
    req = req.model_copy(update={"identity": ident_in})

    request_start = time.perf_counter()
    by_stage: list[StageUsage] = []

    if getattr(request.state, "policy_unavailable", False):
        await _write_error_audit(audit, req, auth.auth_method, "policy_unavailable", request_start)
        raise _policy_unavailable()

    # Continue the caller's trace (the MCP server sends W3C traceparent).
    parent = extract_context(request.headers)
    with stage_span(
        tracer,
        "pipeline.retrieve",
        cid,
        context=parent,
        tenant=req.identity.tenant,
        principal=req.identity.principal,
        auth_method=auth.auth_method,
        tool=req.tool,
    ):
        # ----- Stage 1: identity ---------------------------------------------------
        t0 = time.perf_counter()
        with stage_span(
            tracer,
            "pipeline.identity",
            cid,
            principal=req.identity.principal,
            tenant=req.identity.tenant,
            auth_method=auth.auth_method,
        ):
            ident = identity.run(req)
        observe_stage("identity", time.perf_counter() - t0)
        by_stage.append(StageUsage(stage="identity", latency_ms=_elapsed_ms(t0)))

        try:
            core = await retrieve_core(
                app.state,
                ident=ident,
                auth_method=auth.auth_method,
                correlation_id=cid,
                tool=req.tool,
                query=req.query,
                top_k=req.top_k,
                token_budget=req.token_budget,
                filters=filters,
                stage="hybrid_retrieval",
            )
        except _EntitlePolicyUnavailable as exc:
            await _write_error_audit(
                audit, req, auth.auth_method, "policy_unavailable", request_start, exc.candidates
            )
            raise _policy_unavailable() from None

        by_stage.extend(core.by_stage)

        # ----- Stage 7: build response + write audit -------------------------------
        total_in = sum(s.tokens_in for s in by_stage)
        total_out = sum(s.tokens_out for s in by_stage)
        total_lat = int((time.perf_counter() - request_start) * 1000)
        by_provider, estimated_cost, cost_complete = summarise_by_provider(by_stage)

        audit_row = {
            "correlation_id": cid,
            "tenant": ident.tenant,
            "principal": ident.principal,
            "roles": list(ident.roles),
            "tool": req.tool,
            "query": req.query,
            "intent_plan": {
                "mvp": "hybrid_only",
                "request": {
                    "top_k": core.top_k,
                    "token_budget": core.token_budget,
                    "filters": core.filters,
                },
            },
            "retriever_versions": core.retriever_versions,
            "model_versions": {"embeddings": core.telemetry["embed_model"]},
            "vector_collection": core.vector_collection,
            "vector_snapshot_id": core.vector_snapshot_id,
            "candidate_ids": [c.entity_id for c in core.candidates],
            "candidate_decisions": core.decisions,
            "final_entity_ids": [c.entity_id for c in core.kept],
            "fragment_provenance": {
                c.entity_id: {
                    "title": c.title,
                    "source": c.source,
                    "source_uri": c.source_uri,
                    "classification": c.classification,
                }
                for c in core.kept
            },
            "final_context_hash": core.context_hash,
            "tokens_in": total_in,
            "tokens_out": total_out,
            "latency_ms": total_lat,
            "outcome": "ok",
            "auth_method": auth.auth_method,
            "estimated_cost_usd": estimated_cost,
            "usage_by_provider": [p.model_dump() for p in by_provider],
        }
        context_fragments = [
            {"text_sha256": sha256_text(c.text), "text": c.text} for c in core.kept
        ]
        await audit.write(audit_row, context_fragments=context_fragments)

        record_request(tool=req.tool, outcome="ok")

        return RetrievalResponse(
            correlation_id=cid,
            fragments=core.fragments,
            usage=UsageEnvelope(
                total_tokens_in=total_in,
                total_tokens_out=total_out,
                total_latency_ms=total_lat,
                by_stage=by_stage,
                by_provider=by_provider,
                estimated_cost_usd=estimated_cost,
                cost_complete=cost_complete,
            ),
            final_context_hash=core.context_hash,
            vector_collection=core.vector_collection,
            vector_snapshot_id=core.vector_snapshot_id,
        )


def _policy_unavailable() -> HTTPException:
    return HTTPException(
        status_code=503,
        detail={
            "code": "policy_unavailable",
            "message": "the access policy could not be evaluated",
        },
    )


async def _write_error_audit(
    audit: AuditStore,
    req: RetrievalRequest,
    auth_method: str,
    error_code: str,
    started: float,
    candidates: list | None = None,
) -> None:
    """Fail-closed retrieval still leaves an audit row (outcome = error, no fragments)."""
    await audit.write(
        {
            "correlation_id": req.correlation_id,
            "tenant": req.identity.tenant,
            "principal": req.identity.principal,
            "roles": list(req.identity.roles),
            "tool": req.tool,
            "query": req.query,
            "intent_plan": {"mvp": "hybrid_only"},
            "retriever_versions": {"pipeline": _VERSION},
            "candidate_ids": [c.entity_id for c in candidates or []],
            "candidate_decisions": [],
            "final_entity_ids": [],
            "final_context_hash": hash_context([]),
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "outcome": "error",
            "error_code": error_code,
            "auth_method": auth_method,
        }
    )


@app.get("/audit/recent")
async def audit_recent(request: Request, limit: int = 50) -> dict:
    # Scoped to the caller's tenant (from the token's tenant claim when configured).
    tenant = security.auth_of(request).identity.tenant
    rows = await app.state.audit.list_recent(tenant, limit=limit)
    return {"items": rows}


@app.get("/audit/{audit_id}")
async def audit_detail(audit_id: int, request: Request) -> dict:
    tenant = security.auth_of(request).identity.tenant
    row = await app.state.audit.get(audit_id, tenant=tenant)
    if not row:
        raise HTTPException(status_code=404, detail="not found")
    return row
