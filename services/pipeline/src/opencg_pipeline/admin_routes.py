"""Admin-side HTTP endpoints for the pipeline service.

These power the admin UI (`/vectors`, `/entities`, `/ingestion`). They are
read-mostly: entity list/detail are pure reads, tombstone is an entitlement-
checked soft-delete (denied entities answer 404 and record an access audit
deny row), vector search uses the same embeddings client the retrieve path
uses but writes no audit row, and the ingestion endpoints are thin proxies to
the ingestion service over the compose network.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, Body, HTTPException, Query, Request
from opencg_shared import (
    Entity,
    EntityAuditAppearance,
    EntityLineage,
    EntityListItem,
    EntityListResponse,
    EntityRef,
    EntitySourceCount,
    EntitySourceCountsResponse,
    StageUsage,
    UnderstandingRatingRequest,
    UnderstandingRatingResponse,
    UsageEnvelope,
    VectorProjectionPoint,
    VectorProjectionQueryPoint,
    VectorProjectionRequest,
    VectorProjectionResponse,
    VectorSearchHit,
    VectorSearchResponse,
    extract_context,
    record_stage_tokens,
    summarise_by_provider,
)
from opencg_shared.authz import AdminDecision, access_audit_row
from opencg_shared.metrics import UNDERSTANDING_RATINGS, observe_stage, record_projection_call
from pydantic import BaseModel, Field, ValidationError

from opencg_pipeline import projector_client, security
from opencg_pipeline.policy import entitle_entities, entitled_classifications
from opencg_pipeline.stages.hybrid_retrieval import (
    count_wrong_tenant,
    keep_visible_live,
    overfetch_limit,
)
from opencg_pipeline.storage.catalog import RatingConflict

router = APIRouter()

_VECTOR_TOP_K_CAP = 100
# The most points one vector search scans while refilling after tombstones
# (fix-entitled-list-paging, design D4): ten times the largest top_k.
_VECTOR_SCAN_LIMIT = 1000
_SNIPPET_CHARS = 280


class VectorSearchRequest(BaseModel):
    query: str = Field(min_length=1)
    top_k: int = Field(default=20, ge=1, le=_VECTOR_TOP_K_CAP)
    filters: dict[str, Any] | None = None


def _snippet(text: str | None) -> str:
    if not text:
        return ""
    s = text.strip().replace("\n", " ").replace("\r", " ")
    return s[:_SNIPPET_CHARS] + ("…" if len(s) > _SNIPPET_CHARS else "")


@router.get("/entities", response_model=EntityListResponse)
async def list_entities(
    request: Request,
    source: str | None = Query(default=None),
    classification: str | None = Query(default=None),
    freshness_state: str | None = Query(default=None),
    quality_max: float | None = Query(default=None, ge=1, le=5),
    sort: Literal["updated", "quality"] = Query(default="updated"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> EntityListResponse:
    tenant = security.tenant_of(request)
    # Entitlement: a row the caller may not retrieve is not listed either.
    # OPA names the caller's classifications once and Postgres filters on
    # them, so every page is full and `total` counts visible rows only
    # (fix-entitled-list-paging, design D3).
    entitled = await entitled_classifications(request, tool="entity.list")
    if not entitled.classifications:
        return EntityListResponse(items=[], total=0, limit=limit, offset=offset)
    rows, total = await request.app.state.catalog.list_entities(
        tenant=tenant,
        source=source,
        classification=classification,
        freshness_state=freshness_state,
        quality_max=quality_max,
        sort=sort,
        classifications=entitled.classifications,
        limit=limit,
        offset=offset,
    )
    items = [EntityListItem.model_validate(r) for r in rows]
    return EntityListResponse(items=items, total=total, limit=limit, offset=offset)


# Registered before `/entities/{entity_id}` so "sources" is not read as an id.
@router.get("/entities/sources", response_model=EntitySourceCountsResponse)
async def list_entity_sources(request: Request) -> EntitySourceCountsResponse:
    """Visible entity counts per source; the same rows as an unfiltered list (design D5)."""
    tenant = security.tenant_of(request)
    entitled = await entitled_classifications(request, tool="entity.sources")
    if not entitled.classifications:
        return EntitySourceCountsResponse(items=[], total=0)
    rows = await request.app.state.catalog.count_entities_by_source(
        tenant=tenant, classifications=entitled.classifications
    )
    items = sorted(
        (EntitySourceCount.model_validate(r) for r in rows), key=lambda r: (-r.count, r.source)
    )
    return EntitySourceCountsResponse(items=items, total=sum(r.count for r in items))


@router.get("/entities/{entity_id}", response_model=Entity)
async def get_entity(request: Request, entity_id: str) -> Entity:
    tenant = security.tenant_of(request)
    row = await request.app.state.catalog.get_entity_with_lineage(
        tenant=tenant, entity_id=entity_id
    )
    # An entity the caller may not retrieve is "not found", like a missing one.
    if (
        row is None
        or str(row["entity_id"])
        not in (await entitle_entities(request, [row], tool="entity.get")).allowed
    ):
        raise HTTPException(status_code=404, detail="entity not found")
    # Normalise lineage children into EntityRef-shaped dicts the Pydantic model
    # can consume directly.
    lineage_in = row.get("lineage") or {}
    lineage = EntityLineage(
        parent=EntityRef.model_validate(lineage_in["parent"]) if lineage_in.get("parent") else None,
        children=[EntityRef.model_validate(c) for c in lineage_in.get("children", [])],
    )
    row["lineage"] = lineage.model_dump()
    appearances = await request.app.state.audit.list_for_entity(
        tenant=tenant, entity_id=entity_id, limit=20
    )
    row["audit_appearances"] = [
        EntityAuditAppearance.model_validate(item).model_dump() for item in appearances
    ]
    # Only the caller's own rating of the current text; never other people's.
    row["my_rating"] = await request.app.state.catalog.my_rating(
        tenant=tenant,
        entity_id=entity_id,
        understanding=row.get("understanding"),
        principal=security.principal_of(request),
    )
    return Entity.model_validate(row)


_DESCRIPTION_MAX_CHARS = 300


def _description_text(body: Any) -> str | None:
    """The validated `PATCH /entities/{id}` description: trimmed text, or None to reset."""

    def invalid(message: str) -> HTTPException:
        return HTTPException(
            status_code=422, detail={"code": "invalid_arguments", "message": message}
        )

    if not isinstance(body, dict) or set(body) != {"description"}:
        raise invalid('the body must be {"description": <text or null>} and nothing else')
    value = body["description"]
    if value is None:
        return None
    if not isinstance(value, str):
        raise invalid("description must be a string or null")
    text = value.strip()
    if not text:
        raise invalid("description must not be empty; send null to reset it")
    if len(text) > _DESCRIPTION_MAX_CHARS:
        raise invalid(f"description must be at most {_DESCRIPTION_MAX_CHARS} characters")
    if "\n" in text or "\r" in text:
        raise invalid("description must be one line")
    return text


@router.patch("/entities/{entity_id}", response_model=EntityListItem)
async def edit_entity_description(
    request: Request, entity_id: str, body: Annotated[Any, Body()] = None
) -> EntityListItem:
    """Set or reset an entity's description (add-entity-descriptions, design D16).

    The `entity.edit` action is checked by the guard; the entity must also pass
    the caller's entitlement, so a hidden entity is a 404, as on reads.
    """
    tenant = security.tenant_of(request)
    catalog = request.app.state.catalog
    text = _description_text(body)
    row = await catalog.get_entity_with_lineage(tenant=tenant, entity_id=entity_id)
    if (
        row is None
        or str(row["entity_id"])
        not in (await entitle_entities(request, [row], tool="entity.edit")).allowed
    ):
        raise HTTPException(status_code=404, detail="entity not found")
    if row.get("tombstoned_at") is not None:
        raise HTTPException(
            status_code=409,
            detail={"code": "tombstoned", "message": "a tombstoned entity can't be edited"},
        )
    updated = await catalog.edit_description(
        tenant=tenant,
        entity_id=entity_id,
        text=text,
        principal=security.principal_of(request),
        correlation_id=request.headers.get("x-correlation-id"),
        on_conn=security.insert_pending_access_row,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="entity not found")
    return EntityListItem.model_validate(updated)


def _rating_request(body: Any) -> UnderstandingRatingRequest:
    """The validated rating body; anything else is a 422 `invalid_arguments`."""
    try:
        # Strict: "4", 4.0 and true are not scores.
        return UnderstandingRatingRequest.model_validate(body, strict=True)
    except ValidationError:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_arguments",
                "message": 'the body must be {"score": 1-5, "comment": <optional text, '
                "at most 500 characters>} and nothing else",
            },
        ) from None


@router.post(
    "/entities/{entity_id}/understanding/rating", response_model=UnderstandingRatingResponse
)
async def rate_understanding(
    request: Request, entity_id: str, body: Annotated[Any, Body()] = None
) -> UnderstandingRatingResponse:
    """Rate a document's understanding from 1 to 5 (add-document-understanding, D7).

    The `entity.rate` action is checked by the guard; the entity must also pass
    the caller's entitlement, so a hidden document is a 404, as on reads.
    """
    tenant = security.tenant_of(request)
    catalog = request.app.state.catalog
    rating = _rating_request(body)
    comment = (rating.comment or "").strip() or None
    row = await catalog.get_entity_with_lineage(tenant=tenant, entity_id=entity_id)
    if (
        row is None
        or str(row["entity_id"])
        not in (await entitle_entities(request, [row], tool="entity.rate")).allowed
    ):
        raise HTTPException(status_code=404, detail="entity not found")
    try:
        result = await catalog.rate_understanding(
            tenant=tenant,
            entity_id=entity_id,
            principal=security.principal_of(request),
            score=rating.score,
            comment=comment,
            correlation_id=request.headers.get("x-correlation-id"),
            on_conn=security.insert_pending_access_row,
        )
    except RatingConflict as exc:
        raise HTTPException(
            status_code=409, detail={"code": exc.code, "message": exc.message}
        ) from None
    if result is None:
        raise HTTPException(status_code=404, detail="entity not found")
    UNDERSTANDING_RATINGS.labels(tenant=tenant, score=str(rating.score)).inc()
    return UnderstandingRatingResponse.model_validate(result)


@router.delete("/entities/{entity_id}", response_model=EntityListItem)
async def tombstone_entity(request: Request, entity_id: str) -> EntityListItem:
    tenant = security.tenant_of(request)
    fields = await request.app.state.catalog.get_entity_access_fields(
        tenant=tenant, entity_id=entity_id
    )
    if fields is None:
        raise HTTPException(status_code=404, detail="entity not found")

    correlation_id = request.headers.get("x-correlation-id") or f"req-{uuid.uuid4()}"
    result = await entitle_entities(
        request, [fields], tool="entity.tombstone", correlation_id=correlation_id
    )
    eid = str(fields["entity_id"])
    if eid not in result.reasons:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "policy_unavailable",
                "message": f"OPA gave no decision for candidate {eid}",
            },
        )
    if eid not in result.allowed:
        auth = security.auth_of(request)
        deny_row = access_audit_row(
            correlation_id=correlation_id,
            service=security.SERVICE,
            identity=auth.identity,
            auth_method=auth.auth_method,
            action="entity.tombstone",
            resource=eid,
            decision=AdminDecision(
                allow=False,
                reason=result.reasons[eid],
                package=result.package,
                revision=result.revision,
            ),
        )
        await security.write_access_row(request.app.state.audit_pool, deny_row)
        raise HTTPException(status_code=404, detail="entity not found")

    judged_classification = str(fields.get("classification") or "internal")
    row = await request.app.state.catalog.tombstone(
        tenant=tenant,
        entity_id=entity_id,
        expected_classification=judged_classification,
        on_conn=security.insert_pending_access_row,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="entity not found")
    return EntityListItem.model_validate(row)


@dataclass
class _EntitledVectorHits:
    """The kept hits of one vector search, shared by the list and the map (design D2)."""

    hits: list
    emb: Any
    tombstoned_filtered: int
    entitlement_filtered: int
    wrong_tenant: int
    scan_rounds: int
    latency_ms: int
    model: str
    provider: str
    tokens_in: int
    tenant: str


async def _entitled_vector_hits(
    request: Request,
    payload: VectorSearchRequest | VectorProjectionRequest,
    span,
    *,
    tool: str,
    correlation_id: str,
    t0: float,
) -> _EntitledVectorHits:
    """Embed, search, and keep only live hits the caller may read.

    Both `/search/vector` and `/search/vector/projection` call this, so the map
    shows exactly the hits the list shows.
    """
    embeddings = request.app.state.embeddings
    cfg = request.app.state.cfg
    tenant = security.tenant_of(request)
    if "tenant" in (payload.filters or {}):
        # The caller's tenant is the only scope; a filter cannot name another.
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_arguments",
                "message": "filters cannot name a tenant; the search is scoped to yours",
            },
        )
    # The caller's classifications first, so an outage or an empty set
    # costs no embedding call (fix-entitled-list-paging, design D4).
    entitled = await entitled_classifications(request, tool=tool, correlation_id=correlation_id)
    span.set_attribute("policy_revision", entitled.revision)
    span.set_attribute("entitled_classifications", len(entitled.classifications))
    hits: list = []
    tombstoned_filtered = entitlement_filtered = wrong_tenant = scan_rounds = 0
    emb = None
    if entitled.classifications:
        # Same query embedding profile as /retrieve, so both search the same space.
        prefix = cfg.embeddings.profile.query_prefix if cfg.retrieval.basics.query_prefix else ""
        emb = await embeddings.embed(f"{prefix}{payload.query}")
        (
            hits,
            tombstoned_filtered,
            entitlement_filtered,
            wrong_tenant,
            scan_rounds,
        ) = await _visible_hits(request, emb.vector, payload, entitled.classifications, tenant)
        count_wrong_tenant("vector_search", wrong_tenant)
    span.set_attribute("wrong_tenant", wrong_tenant)
    span.set_attribute("scan_rounds", scan_rounds)
    latency_ms = int((time.perf_counter() - t0) * 1000)
    return _EntitledVectorHits(
        hits=hits,
        emb=emb,
        tombstoned_filtered=tombstoned_filtered,
        entitlement_filtered=entitlement_filtered,
        wrong_tenant=wrong_tenant,
        scan_rounds=scan_rounds,
        latency_ms=latency_ms,
        model=emb.model if emb else embeddings.model,
        provider=emb.provider if emb else embeddings.provider,
        tokens_in=emb.tokens_in if emb else 0,
        tenant=tenant,
    )


def _usage_for(
    stage: str, found: _EntitledVectorHits, latency_ms: int
) -> tuple[float | None, UsageEnvelope]:
    """Record the embedding's tokens under `stage` and build the usage envelope."""
    emb = found.emb
    cost = (
        record_stage_tokens(
            stage=stage,
            tenant=found.tenant,
            tokens_in=emb.tokens_in,
            tokens_out=0,
            model=emb.model,
            provider=emb.provider,
        )
        if emb
        else 0.0
    )
    stages = [
        StageUsage(
            stage=stage,
            model=found.model,
            provider=found.provider,
            tokens_in=found.tokens_in,
            latency_ms=latency_ms,
            cost_usd=cost,
        )
    ]
    by_provider, estimated, complete = summarise_by_provider(stages)
    return cost, UsageEnvelope(
        total_tokens_in=found.tokens_in,
        total_latency_ms=latency_ms,
        by_stage=stages,
        by_provider=by_provider,
        estimated_cost_usd=estimated,
        cost_complete=complete,
    )


def _hit_fields(h) -> dict[str, Any]:
    return {
        "entity_id": h.entity_id,
        "score": h.score,
        "source": str(h.payload.get("source", "")),
        "source_uri": str(h.payload.get("source_uri", "")),
        "title": h.payload.get("title"),
        "classification": str(h.payload.get("classification", "internal")),
        "snippet": _snippet(h.payload.get("text")),
        "collection": h.collection,
    }


@router.post("/search/vector", response_model=VectorSearchResponse)
async def vector_search(request: Request, payload: VectorSearchRequest) -> VectorSearchResponse:
    tracer = request.app.state.tracer
    correlation_id = request.headers.get("x-correlation-id") or f"vector-{uuid.uuid4()}"

    with tracer.start_as_current_span(
        "pipeline.vector_search", context=extract_context(request.headers)
    ) as span:
        span.set_attribute("correlation_id", correlation_id)
        t0 = time.perf_counter()
        found = await _entitled_vector_hits(
            request, payload, span, tool="search.vector", correlation_id=correlation_id, t0=t0
        )
        span.set_attribute("model", found.model)
        span.set_attribute("provider", found.provider)
        span.set_attribute("tokens_in", found.tokens_in)
        span.set_attribute("latency_ms", found.latency_ms)
        span.set_attribute("hits", len(found.hits))
        span.set_attribute("tombstoned_filtered", found.tombstoned_filtered)
        span.set_attribute("entitlement_filtered", found.entitlement_filtered)
    observe_stage("vector_search", time.perf_counter() - t0)
    cost, usage = _usage_for("vector_search", found, found.latency_ms)

    return VectorSearchResponse(
        hits=[VectorSearchHit(**_hit_fields(h)) for h in found.hits],
        model=found.model,
        provider=found.provider,
        tokens_in=found.tokens_in,
        cost_usd=cost,
        usage=usage,
    )


@router.post("/search/vector/projection", response_model=VectorProjectionResponse)
async def vector_projection(
    request: Request, payload: VectorProjectionRequest
) -> VectorProjectionResponse:
    """A 2D map of the hits `/search/vector` would return (add-vector-projection)."""
    tracer = request.app.state.tracer
    correlation_id = request.headers.get("x-correlation-id") or f"projection-{uuid.uuid4()}"

    with tracer.start_as_current_span(
        "pipeline.vector_projection", context=extract_context(request.headers)
    ) as span:
        span.set_attribute("correlation_id", correlation_id)
        t0 = time.perf_counter()
        found = await _entitled_vector_hits(
            request, payload, span, tool="search.vector", correlation_id=correlation_id, t0=t0
        )
        # Vectors are read for the kept hits only (design D3).
        vectors: dict[str, list[float]] = {}
        if found.hits:
            vectors = await request.app.state.vector.vectors_for(found.hits)
        kept = [(rank, h) for rank, h in enumerate(found.hits, start=1) if h.entity_id in vectors]
        span.set_attribute("projection_missing", len(found.hits) - len(kept))
        # The embedding already ran, so its accounting holds on every outcome.
        span.set_attribute("model", found.model)
        span.set_attribute("provider", found.provider)
        span.set_attribute("tokens_in", found.tokens_in)
        method = "none"
        query_xy = [0.0, 0.0]
        coords: list[list[float]] = []
        projection_ms = 0
        if kept:
            t1 = time.perf_counter()
            try:
                method, all_coords = await projector_client.project(
                    request.app.state.projector_client,
                    [found.emb.vector, *(vectors[h.entity_id] for _, h in kept)],
                )
            except projector_client.ProjectorUnavailable:
                record_projection_call("unavailable")
                span.set_attribute("projection_method", "unavailable")
                failed_s = time.perf_counter() - t0
                observe_stage("vector_projection", failed_s)
                _usage_for("vector_projection", found, int(failed_s * 1000))
                raise HTTPException(
                    status_code=503,
                    detail={
                        "code": "projection_unavailable",
                        "message": "The projection service is not available.",
                    },
                ) from None
            projection_ms = int((time.perf_counter() - t1) * 1000)
            query_xy, coords = all_coords[0], all_coords[1:]
            record_projection_call("ok")
        else:
            record_projection_call("empty")
        span.set_attribute("hits", len(kept))
        span.set_attribute("entitlement_filtered", found.entitlement_filtered)
        span.set_attribute("tombstoned_filtered", found.tombstoned_filtered)
        span.set_attribute("projection_method", method)
        span.set_attribute("projection_ms", projection_ms)
    total_s = time.perf_counter() - t0
    observe_stage("vector_projection", total_s)
    cost, usage = _usage_for("vector_projection", found, int(total_s * 1000))

    points = []
    for (rank, h), (x, y) in zip(kept, coords, strict=True):
        parent = h.payload.get("parent_entity_id")
        chunk = h.payload.get("chunk_index")
        points.append(
            VectorProjectionPoint(
                **_hit_fields(h),
                parent_entity_id=str(parent) if parent else None,
                chunk_index=chunk
                if isinstance(chunk, int) and not isinstance(chunk, bool)
                else None,
                rank=rank,
                x=x,
                y=y,
            )
        )
    return VectorProjectionResponse(
        method=method,
        query_point=VectorProjectionQueryPoint(x=query_xy[0], y=query_xy[1]),
        points=points,
        model=found.model,
        provider=found.provider,
        tokens_in=found.tokens_in,
        cost_usd=cost,
        usage=usage,
    )


async def _visible_hits(
    request: Request,
    vector: list[float],
    payload: VectorSearchRequest,
    classifications: frozenset[str],
    tenant: str,
) -> tuple[list, int, int, int, int]:
    """Up to `top_k` live, visible hits in fused-score order (design D4).

    Qdrant filters on the entitled classifications, so hidden points never
    take a slot. Tombstoned hits (and stale payloads the catalogue catches)
    are dropped afterwards; while that leaves fewer than `top_k` and Qdrant
    returned a full batch, ask again for twice as many points, up to
    `_VECTOR_SCAN_LIMIT`. Returns (hits, tombstoned_filtered,
    entitlement_filtered, wrong_tenant, scan_rounds) for the last round.
    """
    limit = min(overfetch_limit(payload.top_k), _VECTOR_SCAN_LIMIT)
    rounds = 0
    while True:
        rounds += 1
        raw = await request.app.state.vector.search_all(
            vector=vector,
            limit=limit,
            tenant=tenant,
            filters=payload.filters,
            classifications=classifications,
        )
        hits, tombstoned, hidden, wrong_tenant = await keep_visible_live(
            raw,
            catalog=request.app.state.catalog,
            tenant=tenant,
            classifications=classifications,
            limit=payload.top_k,
        )
        if len(hits) >= payload.top_k or len(raw) < limit or limit >= _VECTOR_SCAN_LIMIT:
            return hits, tombstoned, hidden, wrong_tenant, rounds
        limit = min(limit * 2, _VECTOR_SCAN_LIMIT)


# --- Ingestion proxies -----------------------------------------------------


async def proxy_ingestion(
    request: Request,
    method: str,
    path: str,
    json: Any | None = None,
    *,
    params: dict[str, str] | None = None,
    pass_503: bool = False,
) -> Any:
    """Call the ingestion service. `pass_503` forwards an upstream 503 (with its body)
    instead of folding it into 502, so a client can tell "run history is unavailable,
    retry later" from "ingestion is unreachable"."""
    client: httpx.AsyncClient = request.app.state.ingestion_client
    try:
        # Forward the caller's credentials: ingestion authorizes on its own (D9).
        resp = await client.request(
            method, path, json=json, params=params, headers=security.forward_headers(request)
        )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502, detail={"upstream": "unreachable", "error": str(exc)}
        ) from exc
    if pass_503 and resp.status_code == 503:
        raise HTTPException(status_code=503, detail=_json_or_text(resp))
    if resp.status_code >= 500:
        raise HTTPException(
            status_code=502,
            detail={"upstream_status": resp.status_code, "body": resp.text[:2000]},
        )
    if resp.status_code >= 400:
        # Forward 4xx (e.g. bad request from caller) as-is.
        raise HTTPException(status_code=resp.status_code, detail=resp.json())
    return resp.json()


def _json_or_text(resp: httpx.Response) -> Any:
    try:
        return resp.json()
    except ValueError:
        return resp.text[:2000]


@router.get("/ingestion/connectors")
async def proxy_connectors(request: Request) -> Any:
    return await proxy_ingestion(request, "GET", "/connectors")


@router.post("/ingestion/git/run")
async def proxy_run_git(request: Request, body: dict[str, Any]) -> Any:
    return await proxy_ingestion(request, "POST", "/run/git", json=body, pass_503=True)


@router.get("/ingestion/runs")
async def proxy_runs(request: Request) -> Any:
    """Paged run history: `limit`, `before`, `source` and `status` go to ingestion as given."""
    params = {
        key: value
        for key in ("limit", "before", "source", "status")
        if (value := request.query_params.get(key)) is not None
    }
    return await proxy_ingestion(request, "GET", "/runs", params=params)


@router.get("/ingestion/runs/recent")
async def proxy_runs_recent(request: Request) -> Any:
    return await proxy_ingestion(request, "GET", "/runs/recent")
