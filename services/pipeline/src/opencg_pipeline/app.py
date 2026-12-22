"""FastAPI app — the retrieval pipeline."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager, suppress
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
from opencg_shared.logs import configure_logging, request_log_middleware
from opencg_shared.metrics import FEEDBACK, observe_stage, record_profile_mismatch
from opencg_shared.types import RetrievalExplanation
from opentelemetry import trace
from starlette.datastructures import State
from starlette.routing import Route

from opencg_pipeline import admin_routes, audit_routes, feedback_routes, security
from opencg_pipeline.graph import community_routes, ontology_routes, ossie_routes
from opencg_pipeline.graph import lookup_routes as graph_lookup_routes
from opencg_pipeline.graph import routes as graph_routes
from opencg_pipeline.providers import ChatProvider, EmbeddingProvider, OllamaChat, Reranker
from opencg_pipeline.registry import build_chat, build_embeddings, build_intent, build_reranker
from opencg_pipeline.sandbox import routes as sandbox_routes
from opencg_pipeline.sandbox.limits import SandboxLimiter, ValkeyLimitStore
from opencg_pipeline.sandbox.valkey import Valkey
from opencg_pipeline.stages import (
    assemble,
    compress,
    coverage,
    entitle,
    hybrid_retrieval,
    identity,
    intent,
    rerank,
    routing,
    supersession,
    usage_boost,
)
from opencg_pipeline.stages.explain import build as build_explanation
from opencg_pipeline.storage import audit_partitions, schema
from opencg_pipeline.storage.audit import AuditStore
from opencg_pipeline.storage.catalog import CatalogStore
from opencg_pipeline.storage.graph import GraphStore
from opencg_pipeline.storage.vector import VectorIndex
from opencg_pipeline.util import estimate_tokens, hash_context, sha256_text, snapshot_fingerprint

# JSON lines on stderr from import on, so uvicorn's start-up lines are JSON too.
configure_logging("opencg-pipeline")
log = logging.getLogger(__name__)

_VERSION = "0.0.0"


def build_intent_for(cfg: openCGConfig) -> ChatProvider | None:
    """The intent client when the classifier is on; None when it is off.

    Raises at start-up when it is on and `providers.intent` is unset: falling back to
    `providers.chat` would send every query to that (often hosted) endpoint unasked.
    """
    if not cfg.retrieval.intent.enabled:
        return None
    endpoint = cfg.endpoint_for("intent")
    if endpoint is None:
        raise RuntimeError(
            "retrieval.intent.enabled is true but providers.intent is not set; set "
            "OPENCG__PROVIDERS__INTENT__BASE_URL and OPENCG__PROVIDERS__INTENT__MODEL "
            "(the classifier never uses providers.chat)"
        )
    return build_intent(endpoint, cfg.retrieval.intent.timeout_seconds)


@asynccontextmanager
async def lifespan(app: FastAPI):
    cfg = load_config()
    cfg.warn_if_chat_unset(logging.getLogger(__name__))
    # Refuse unsafe auth configuration before serving anything (design D1, D1a).
    auth_settings = settings_from_env(
        tenant=cfg.tenant, stub_principal=cfg.identity.principal, stub_roles=cfg.identity.roles
    )
    startup_checks(auth_settings)
    routing.check_startup(cfg.routing.structured, auth_settings)
    authenticator = Authenticator(auth_settings)
    opa = OpaClient()
    tracer = setup_otel(
        "opencg-pipeline",
        cfg.telemetry.service_namespace,
        config_endpoint=cfg.telemetry.otlp_endpoint,
        export_logs=cfg.telemetry.export_logs,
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
    embeddings = build_embeddings(cfg)
    reranker = build_reranker(cfg.endpoint_for("rerank"), cfg.retrieval.rerank)
    intent_client = build_intent_for(cfg)
    ingestion_url = os.environ.get("OPENCG__INGESTION__URL", "http://ingestion:8100")
    ingestion_client = httpx.AsyncClient(base_url=ingestion_url, timeout=30.0)
    projector_client = httpx.AsyncClient(
        base_url=cfg.projector.url, timeout=cfg.projector.timeout_s
    )
    await catalog.connect()
    await audit.connect()
    await graph.connect()
    # Existing collections gain the `classification` and `tenant` payload
    # indexes that vector search filters on (fix-entitled-list-paging D4;
    # add-multi-tenancy-foundations D4). Best-effort: search still works without them,
    # only slower, and ingest creates them on the next upsert.
    try:
        await vector.ensure_payload_indexes()
    except Exception as exc:  # startup must not fail on Qdrant
        log.warning("could not ensure the Qdrant payload indexes: %s", exc)
    app.state.cfg = cfg
    app.state.tracer = tracer
    app.state.catalog = catalog
    app.state.audit = audit
    app.state.graph = graph
    app.state.vector = vector
    app.state.embeddings = embeddings
    app.state.reranker = reranker
    app.state.intent = intent_client
    app.state.ingestion_client = ingestion_client
    app.state.projector_client = projector_client
    app.state.authenticator = authenticator
    app.state.opa = opa
    app.state.audit_pool = audit._pool_required()
    sandbox_chat, sandbox_think = await build_sandbox_chat(cfg)
    app.state.sandbox_chat = sandbox_chat
    app.state.sandbox_think = sandbox_think
    limit_store = ValkeyLimitStore(Valkey(cfg.valkey.url))
    app.state.sandbox_limiter = SandboxLimiter(
        limit_store, turns_per_hour=cfg.sandbox.turns_per_hour
    )
    # Tests replace this with an in-process fake MCP server.
    app.state.structured_transport = None
    partition_task = asyncio.create_task(
        audit_partitions.maintain(app.state.audit_pool, cfg.audit.partitions),
        name="audit-partition-maintenance",
    )
    try:
        yield
    finally:
        partition_task.cancel()
        with suppress(asyncio.CancelledError):
            await partition_task
        if sandbox_chat is not None:
            await sandbox_chat.close()
        await limit_store.close()
        await catalog.close()
        await audit.close()
        await graph.close()
        await vector.close()
        await embeddings.close()
        if reranker is not None:
            await reranker.close()
        if intent_client is not None:
            await intent_client.close()
        await ingestion_client.aclose()
        await projector_client.aclose()
        await authenticator.close()
        await opa.close()


async def build_sandbox_chat(cfg: openCGConfig) -> tuple[OllamaChat | None, bool]:
    """The answer sandbox's chat client from `providers.chat`, and whether to request
    reasoning text. None when the sandbox is off or no chat provider is configured."""
    endpoint = cfg.endpoint_for("chat")
    if not cfg.sandbox.enabled or not sandbox_routes.chat_configured(endpoint):
        log.info("answer sandbox unavailable: disabled or no chat provider configured")
        return None, False
    chat = build_chat(endpoint)
    if not isinstance(chat, OllamaChat):
        # Tool calling is built on Ollama's /api/chat; other adapters can't serve it yet.
        log.info("answer sandbox unavailable: providers.chat adapter has no tool-calling support")
        if chat is not None:
            await chat.close()
        return None, False
    think = "thinking" in await chat.capabilities()
    return chat, think


app = FastAPI(
    title="opencg-pipeline",
    lifespan=lifespan,
    dependencies=[Depends(security.guard, scope="function")],
)
app.router.routes.append(Route("/metrics", metrics_app))


# One request line per request (route template, never the path or query string);
# it also tags FastAPI's request span with the caller's correlation ID.
app.middleware("http")(request_log_middleware)


app.include_router(admin_routes.router)
app.include_router(graph_routes.router)
app.include_router(community_routes.router)
app.include_router(ontology_routes.router)
app.include_router(ossie_routes.router)
app.include_router(graph_lookup_routes.router)
# Before `GET /audit/{audit_id}` below, which would otherwise capture `/audit/search`.
app.include_router(audit_routes.router)
app.include_router(feedback_routes.router)
app.include_router(sandbox_routes.router)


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
    embeddings: EmbeddingProvider = app.state.embeddings
    return {
        "status": "ready",
        "tenant": cfg.tenant,
        "embedding_model": embeddings.model,
        "embedding_provider": embeddings.provider,
        "embedding_adapter": cfg.embeddings_endpoint().adapter,
        "vector_size": cfg.qdrant.vector_size,
    }


@app.exception_handler(RequestValidationError)
async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    # Count rejected /retrieve calls; keep FastAPI's usual 422 body.
    if request.url.path == "/retrieve":
        record_request(tool="retrieve_for_context", outcome="rejected")
    elif request.url.path == "/feedback":
        FEEDBACK.labels(rating="unknown", outcome="invalid").inc()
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
    model_versions: dict
    # Why each fragment was returned, when the in-process caller asked (add-answer-sandbox D17).
    explanation: RetrievalExplanation | None = None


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
    include_superseded: bool = False,
    stage: str = "hybrid_retrieval",
    plan: intent.RetrievalPlan | None = None,
    explain: bool = False,
) -> RetrievalCoreResult:
    """Run hybrid retrieval -> entitle -> assemble without writing an audit row."""
    cfg: openCGConfig = state.cfg
    tracer: trace.Tracer = state.tracer
    catalog: CatalogStore = state.catalog
    vector: VectorIndex = state.vector
    embeddings: EmbeddingProvider = state.embeddings
    reranker: Reranker | None = getattr(state, "reranker", None)
    basics = cfg.retrieval.basics
    profile = cfg.embeddings.profile
    eff_top_k = top_k or cfg.retrieval.default_top_k
    eff_budget = token_budget or cfg.retrieval.default_token_budget
    by_stage: list[StageUsage] = []
    # With rerank on, retrieval and entitlement work on the rerank pool.
    pool = rerank.pool_size(eff_top_k, cfg.retrieval.rerank.candidates) if reranker else eff_top_k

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
                pool,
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
                **(
                    {
                        "dense_weight": plan.dense,
                        "keyword_weight": plan.keyword,
                        "boost_sources": frozenset(plan.sources),
                        "source_boost": cfg.retrieval.intent.source_boost,
                    }
                    if plan
                    else {}
                ),
            ),
        )
        span.set_attribute("dense_count", retr_tel["dense_count"])
        span.set_attribute("lexical_count", retr_tel["lexical_count"])
        span.set_attribute("fused_count", retr_tel["fused_count"])
        span.set_attribute("tombstoned_filtered", retr_tel["tombstoned_filtered"])
        span.set_attribute("wrong_tenant", retr_tel["wrong_tenant"])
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

    # ----- Supersession: superseded versions ranked after current ones --------
    sup: supersession.SupersessionOutcome | None = None
    if cfg.retrieval.supersession.enabled:
        sup, sup_usage = await supersession.run_stage(
            tracer=tracer,
            correlation_id=correlation_id,
            catalog=catalog,
            tenant=ident.tenant,
            candidates=candidates,
            include_superseded=include_superseded,
        )
        by_stage.append(sup_usage)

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
                candidates=sup.ordered if sup else candidates,
                top_k=pool if basics.entitle_backfill else None,
                short_of=eff_top_k if reranker else None,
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

    allowed, overflow, sup_drops = supersession.apply(
        sup, ent.allowed, ent.overflow, tenant=ident.tenant
    )

    # ----- Stage 5a: rerank (optional; falls back to fused order) ------------
    reranked: rerank.RerankOutcome | None = None
    if reranker is not None:
        t0 = time.perf_counter()
        with stage_span(tracer, "pipeline.rerank", correlation_id) as span:
            reranked = await rerank.run(
                reranker=reranker,
                query=query,
                candidates=allowed,
                top_k=eff_top_k,
                max_chars=cfg.retrieval.rerank.max_chars,
            )
            rerank_usage = rerank.stage_usage(
                reranked, reranker, tenant=ident.tenant, latency_ms=_elapsed_ms(t0)
            )
            attrs = rerank.span_attributes(reranked, reranker, cost_usd=rerank_usage.cost_usd)
            for key, value in attrs.items():
                span.set_attribute(key, value)
            span.set_attribute("latency_ms", rerank_usage.latency_ms)
        observe_stage("rerank", time.perf_counter() - t0)
        by_stage.append(rerank_usage)
        allowed = reranked.kept
        if sup is not None:
            # History mode keeps superseded versions ranked last, after rerank too.
            allowed, _, _ = supersession.exclude(sup, allowed, [])

    # ----- Stage 5a': usage boost (optional; entitled candidates only) ------
    if cfg.retrieval.usage_boost.enabled:
        t0 = time.perf_counter()
        with stage_span(tracer, "pipeline.usage_boost", correlation_id) as span:
            boost = await usage_boost.run(
                pool=state.audit_pool,
                tenant=ident.tenant,
                candidates=allowed,
                weight=cfg.retrieval.usage_boost.weight,
                base_scores=reranked.scores if reranked is not None and reranked.called else None,
            )
            for key, value in boost.span_attributes(cfg.retrieval.usage_boost.weight).items():
                span.set_attribute(key, value)
        observe_stage("usage_boost", time.perf_counter() - t0)
        by_stage.append(StageUsage(stage="usage_boost", latency_ms=_elapsed_ms(t0)))
        allowed = boost.candidates
        trace.get_current_span().set_attribute("usage_boosted", boost.boosted)
        if sup is not None:
            # History mode keeps superseded versions ranked last, after the boost too.
            allowed, _, _ = supersession.exclude(sup, allowed, [])

    # ----- Stage 5b: compress (optional; whole fragments first) --------------
    compressed: compress.CompressOutcome | None = None
    if cfg.retrieval.compression.enabled:
        t0 = time.perf_counter()
        with stage_span(tracer, "pipeline.compress", correlation_id) as span:
            compressed = compress.run(
                candidates=allowed,
                token_budget=eff_budget,
                tokens_per_char=cfg.retrieval.tokens_per_char,
            )
            for key, value in compressed.span_attributes().items():
                span.set_attribute(key, value)
        observe_stage("compress", time.perf_counter() - t0)
        by_stage.append(StageUsage(stage="compress", latency_ms=_elapsed_ms(t0)))
        allowed = compressed.kept

    # ----- Stage 6: assemble (token budget) -----------------------------------
    t0 = time.perf_counter()
    with stage_span(tracer, "pipeline.assemble", correlation_id) as span:
        kept, budget_decisions = assemble.run(
            candidates=allowed,
            token_budget=eff_budget,
            tokens_per_char=cfg.retrieval.tokens_per_char,
        )
        span.set_attribute("candidates_in", len(allowed))
        span.set_attribute("kept", len(kept))
        span.set_attribute("budget", eff_budget)
    observe_stage("assemble", time.perf_counter() - t0)
    by_stage.append(StageUsage(stage="assemble", latency_ms=_elapsed_ms(t0)))

    # Every candidate, in retrieval order, with one decision: deny (policy), drop
    # (beyond_top_k, superseded, rerank_cut, duplicate, budget_exhausted) or include.
    by_id = {
        d["entity_id"]: d
        for d in [
            *ent.denied,
            *overflow,
            *sup_drops,
            *(reranked.decisions if reranked else []),
            *(compressed.decisions if compressed else []),
            *budget_decisions,
        ]
    }
    _annotate_decisions(by_id, reranked, compressed)
    decisions = _ordered_decisions(by_id, candidates)
    explanation: RetrievalExplanation | None = None
    if explain:
        may_search = await _may_search_audit(state, ident, auth_method)
        explanation = build_explanation(
            candidates=candidates,
            denied=ent.denied,
            decisions=decisions,
            kept=kept,
            rerank_scores=reranked.scores if reranked else {},
            sup=sup,
            tokens_per_char=cfg.retrieval.tokens_per_char,
            entitlement_removed=len(ent.denied) if may_search else None,
        )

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
            version=sup.versions.get(c.entity_id) if sup else None,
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
        "supersession": supersession.mode_of(
            enabled=cfg.retrieval.supersession.enabled,
            include_superseded=include_superseded,
        ),
        **({"compress": "1"} if compressed else {}),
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
    model_versions = {
        "embeddings": retr_tel["embed_model"],
        **({"reranker": reranker.model} if reranker and reranked and not reranked.fallback else {}),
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
        model_versions=model_versions,
        explanation=explanation,
    )


async def _may_search_audit(state: State, ident: IdentityContext, auth_method: str) -> bool:
    """Whether the caller is allowed `audit.search` (admins by default), the decision
    `/audit/search` uses. False when the policy can't say: the entitlement count stays
    hidden."""
    try:
        decision = await state.opa.decide(
            identity=ident, auth_method=auth_method, action="audit.search"
        )
    except PolicyUnavailable as exc:
        log.warning("audit.search check for the retrieval explanation failed: %s", exc)
        return False
    return decision.allow


async def _retrieve(
    req: RetrievalRequest, request: Request, filters: dict[str, list[str]]
) -> RetrievalResponse:
    response, _audit_id, _ = await retrieve_audited(req, request, filters)
    return response


async def retrieve_audited(
    req: RetrievalRequest,
    request: Request,
    filters: dict[str, list[str]],
    *,
    explain: bool = False,
) -> tuple[RetrievalResponse, int, RetrievalExplanation | None]:
    """Run retrieval as the request's caller; return the response, its audit row's ID and,
    when `explain` is set, why each fragment was returned (add-answer-sandbox D17).

    `/retrieve` and the answer sandbox's `retrieve_for_context` tool both run this. Only
    in-process callers can ask for the explanation; it never changes the response.
    """
    cfg: openCGConfig = app.state.cfg
    catalog: CatalogStore = app.state.catalog
    tracer: trace.Tracer = app.state.tracer
    audit: AuditStore = app.state.audit
    cid = req.correlation_id
    auth = security.auth_of(request)
    # oidc / api-key: identity from the token only; none: the body's, else the stub.
    ident_in = security.body_identity_or(request, req.identity)
    await security.require_listed_tenant(request, "pipeline", ident_in, auth.auth_method)
    req = req.model_copy(update={"identity": ident_in})

    request_start = time.perf_counter()
    by_stage: list[StageUsage] = []

    if getattr(request.state, "policy_unavailable", False):
        await _write_error_audit(audit, req, auth.auth_method, "policy_unavailable", request_start)
        raise security.policy_unavailable_response(
            security.SERVICE, security.route_action_of(request)
        )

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

        # ----- Stage 2: intent (off by default; fails open to today's retrieval) ---
        intent_out: intent.IntentOutcome | None = None
        if cfg.retrieval.intent.enabled:
            intent_out, intent_usage = await intent.stage(
                tracer=tracer,
                correlation_id=cid,
                tenant=ident.tenant,
                client=getattr(app.state, "intent", None),
                settings=cfg.retrieval.intent,
                query=req.query,
            )
            by_stage.append(intent_usage)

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
                include_superseded=req.include_superseded,
                stage="hybrid_retrieval",
                plan=intent_out.plan if intent_out else None,
                explain=explain,
            )
        except _EntitlePolicyUnavailable as exc:
            await _write_error_audit(
                audit,
                req,
                auth.auth_method,
                "policy_unavailable",
                request_start,
                exc.candidates,
                intent_out,
            )
            raise security.policy_unavailable_response(
                security.SERVICE, security.route_action_of(request)
            ) from None

        by_stage.extend(core.by_stage)
        kept = core.kept

        # ----- Coverage (answerability; off by default, no model call) -----------
        answerability = None
        if cfg.retrieval.coverage.enabled:
            answerability, coverage_usage = await coverage.stage(
                tracer=tracer,
                correlation_id=cid,
                catalog=catalog,
                tenant=ident.tenant,
                query=req.query,
                kept=kept,
                settings=cfg.retrieval.coverage,
            )
            by_stage.append(coverage_usage)

        # ----- Structured-data routing (off by default; after coverage) ----------
        routed = routing.RoutingOutcome()
        if cfg.routing.structured.enabled:
            routed = await routing.stage(
                tracer=tracer,
                correlation_id=cid,
                structured=cfg.routing.structured,
                coverage=answerability,
                query=req.query,
                identity=ident,
                auth=auth,
                opa=app.state.opa,
                audit_pool=app.state.audit_pool,
                client_version=_VERSION,
                transport=getattr(app.state, "structured_transport", None),
            )
            if routed.usage is not None:
                by_stage.append(routed.usage)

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
                **_intent_plan(intent_out, routed.audit),
                "request": {
                    "top_k": core.top_k,
                    "token_budget": core.token_budget,
                    "filters": core.filters,
                    "include_superseded": req.include_superseded,
                },
            },
            "retriever_versions": core.retriever_versions,
            "model_versions": {
                **core.model_versions,
                **({"intent": intent_out.model} if intent_out and intent_out.used_model else {}),
            },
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
        audit_id = await audit.write(audit_row, context_fragments=context_fragments)

        record_request(tool=req.tool, outcome="ok")

        response = RetrievalResponse(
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
            coverage=answerability,
            routing=routed.routing,
        )
        return response, audit_id, core.explanation


def _retriever_versions(cfg: openCGConfig, req: RetrievalRequest) -> dict:
    return {
        "pipeline": _VERSION,
        "supersession": supersession.mode_of(
            enabled=cfg.retrieval.supersession.enabled,
            include_superseded=req.include_superseded,
        ),
    }


def _ordered_decisions(by_id: dict[str, dict], candidates: list) -> list[dict]:
    """One decision per candidate in retrieval order, each with a numeric `score`.

    Not every stage records a score (rerank, supersession and compress drops do not),
    but `reconstruct` replay treats a decision without one as unverifiable.
    """
    for c in candidates:
        if c.entity_id in by_id:
            by_id[c.entity_id].setdefault("score", c.score)
    return [by_id[c.entity_id] for c in candidates if c.entity_id in by_id]


def _annotate_decisions(
    by_id: dict[str, dict],
    reranked: rerank.RerankOutcome | None,
    compressed: compress.CompressOutcome | None,
) -> None:
    """Add what earlier stages recorded to each candidate's single, final decision."""
    for entity_id, decision in by_id.items():
        if reranked and entity_id in reranked.scores:
            decision["rerank_score"] = reranked.scores[entity_id]
        if compressed and entity_id in compressed.truncated and decision["decision"] == "include":
            decision["truncated"] = True
            decision["original_tokens"] = compressed.truncated[entity_id]


def _intent_plan(intent_out: intent.IntentOutcome | None, routing: dict | None = None) -> dict:
    """The audit row's `intent_plan`, built once (design D9, D11): the classifier's keys
    replace the `mvp` marker when the stage ran, and `routing` is added when it triggered."""
    plan = intent_out.audit() if intent_out else {"mvp": "hybrid_only"}
    if routing:
        plan["routing"] = routing
    return plan


async def _write_error_audit(
    audit: AuditStore,
    req: RetrievalRequest,
    auth_method: str,
    error_code: str,
    started: float,
    candidates: list | None = None,
    intent_out: intent.IntentOutcome | None = None,
) -> None:
    """Fail-closed retrieval still leaves an audit row (outcome = error, no fragments).

    `intent_out` is set only for rows written after the intent stage ran."""
    await audit.write(
        {
            "correlation_id": req.correlation_id,
            "tenant": req.identity.tenant,
            "principal": req.identity.principal,
            "roles": list(req.identity.roles),
            "tool": req.tool,
            "query": req.query,
            "intent_plan": _intent_plan(intent_out),
            "retriever_versions": _retriever_versions(app.state.cfg, req),
            **(
                {"model_versions": {"intent": intent_out.model}}
                if intent_out and intent_out.used_model
                else {}
            ),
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
    tenant = security.tenant_of(request)
    rows = await app.state.audit.list_recent(tenant, limit=limit)
    return {"items": rows}


@app.get("/audit/{audit_id}")
async def audit_detail(audit_id: int, request: Request) -> dict:
    tenant = security.tenant_of(request)
    row = await app.state.audit.get(audit_id, tenant=tenant)
    if not row:
        raise HTTPException(status_code=404, detail="not found")
    return row
