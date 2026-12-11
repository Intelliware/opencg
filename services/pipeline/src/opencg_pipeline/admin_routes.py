"""Admin-side HTTP endpoints for the pipeline service.

These power the admin UI (`/vectors`, `/entities`, `/ingestion`). They are
read-mostly: entity list/detail are pure reads, tombstone is a soft-delete,
vector search uses the same embeddings client the retrieve path uses but
writes no audit row, and the ingestion endpoints are thin proxies to the
ingestion service over the compose network.
"""

from __future__ import annotations

import time
import uuid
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
    StageUsage,
    UnderstandingRatingRequest,
    UnderstandingRatingResponse,
    UsageEnvelope,
    VectorSearchHit,
    VectorSearchResponse,
    extract_context,
    record_stage_tokens,
    summarise_by_provider,
)
from opencg_shared.authz import PolicyUnavailable
from opencg_shared.metrics import UNDERSTANDING_RATINGS, observe_stage
from pydantic import BaseModel, Field, ValidationError

from opencg_pipeline import security
from opencg_pipeline.stages.hybrid_retrieval import drop_tombstoned, overfetch_limit
from opencg_pipeline.storage.catalog import RatingConflict

router = APIRouter()

_VECTOR_TOP_K_CAP = 100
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
    cfg = request.app.state.cfg
    rows, total = await request.app.state.catalog.list_entities(
        tenant=cfg.tenant,
        source=source,
        classification=classification,
        freshness_state=freshness_state,
        quality_max=quality_max,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    # Entitlement: a row the caller may not retrieve is not listed either.
    # `total` drops the hidden rows on this page; hidden rows on other pages
    # still count (OPA decides per row, so it cannot be pushed into SQL).
    allowed = await _allowed_ids(request, rows, tool="entity.list")
    items = [EntityListItem.model_validate(r) for r in rows if str(r["entity_id"]) in allowed]
    total -= len(rows) - len(items)
    return EntityListResponse(items=items, total=total, limit=limit, offset=offset)


@router.get("/entities/{entity_id}", response_model=Entity)
async def get_entity(request: Request, entity_id: str) -> Entity:
    cfg = request.app.state.cfg
    row = await request.app.state.catalog.get_entity_with_lineage(
        tenant=cfg.tenant, entity_id=entity_id
    )
    # An entity the caller may not retrieve is "not found", like a missing one.
    if row is None or str(row["entity_id"]) not in await _allowed_ids(
        request, [row], tool="entity.get"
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
        tenant=cfg.tenant, entity_id=entity_id, limit=20
    )
    row["audit_appearances"] = [
        EntityAuditAppearance.model_validate(item).model_dump() for item in appearances
    ]
    # Only the caller's own rating of the current text; never other people's.
    row["my_rating"] = await request.app.state.catalog.my_rating(
        tenant=cfg.tenant,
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
    cfg = request.app.state.cfg
    catalog = request.app.state.catalog
    text = _description_text(body)
    row = await catalog.get_entity_with_lineage(tenant=cfg.tenant, entity_id=entity_id)
    if row is None or str(row["entity_id"]) not in await _allowed_ids(
        request, [row], tool="entity.edit"
    ):
        raise HTTPException(status_code=404, detail="entity not found")
    if row.get("tombstoned_at") is not None:
        raise HTTPException(
            status_code=409,
            detail={"code": "tombstoned", "message": "a tombstoned entity can't be edited"},
        )
    updated = await catalog.edit_description(
        tenant=cfg.tenant,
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
    cfg = request.app.state.cfg
    catalog = request.app.state.catalog
    rating = _rating_request(body)
    comment = (rating.comment or "").strip() or None
    row = await catalog.get_entity_with_lineage(tenant=cfg.tenant, entity_id=entity_id)
    if row is None or str(row["entity_id"]) not in await _allowed_ids(
        request, [row], tool="entity.rate"
    ):
        raise HTTPException(status_code=404, detail="entity not found")
    try:
        result = await catalog.rate_understanding(
            tenant=cfg.tenant,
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
    UNDERSTANDING_RATINGS.labels(tenant=cfg.tenant, score=str(rating.score)).inc()
    return UnderstandingRatingResponse.model_validate(result)


@router.delete("/entities/{entity_id}", response_model=EntityListItem)
async def tombstone_entity(request: Request, entity_id: str) -> EntityListItem:
    cfg = request.app.state.cfg
    row = await request.app.state.catalog.tombstone(
        tenant=cfg.tenant, entity_id=entity_id, on_conn=security.insert_pending_access_row
    )
    if row is None:
        raise HTTPException(status_code=404, detail="entity not found")
    return EntityListItem.model_validate(row)


async def _allowed_ids(
    request: Request, candidates: list[dict], tool: str, correlation_id: str | None = None
) -> set[str]:
    """Entity ids the caller may see (one OPA call); 503 when policy is unavailable.

    Every route that returns catalog content goes through this, not only
    `/retrieve`: `/search/vector`, `GET /entities` and `GET /entities/{id}`.
    """
    if not candidates:
        return set()
    auth = security.auth_of(request)
    try:
        result = await request.app.state.opa.entitle(
            identity=auth.identity,
            auth_method=auth.auth_method,
            request={
                "tool": tool,
                "correlation_id": correlation_id
                or request.headers.get("x-correlation-id")
                or f"req-{uuid.uuid4()}",
            },
            candidates=[
                {
                    "entity_id": str(c["entity_id"]),
                    "classification": str(c.get("classification") or "internal"),
                    "source": str(c.get("source") or ""),
                    "source_uri": str(c.get("source_uri") or ""),
                }
                for c in candidates
            ],
        )
    except PolicyUnavailable as exc:
        raise HTTPException(
            status_code=503, detail={"code": "policy_unavailable", "message": str(exc)}
        ) from None
    return {eid for eid, d in result.decisions.items() if d.allow}


async def _entitled_hits(request: Request, hits: list, correlation_id: str) -> tuple[list, int]:
    """Drop vector hits the caller may not retrieve."""
    allowed = await _allowed_ids(
        request,
        [{**h.payload, "entity_id": h.entity_id} for h in hits],
        tool="search.vector",
        correlation_id=correlation_id,
    )
    kept = [h for h in hits if h.entity_id in allowed]
    return kept, len(hits) - len(kept)


@router.post("/search/vector", response_model=VectorSearchResponse)
async def vector_search(request: Request, payload: VectorSearchRequest) -> VectorSearchResponse:
    embeddings = request.app.state.embeddings
    vector_index = request.app.state.vector
    tracer = request.app.state.tracer
    cfg = request.app.state.cfg
    correlation_id = request.headers.get("x-correlation-id") or f"vector-{uuid.uuid4()}"

    with tracer.start_as_current_span(
        "pipeline.vector_search", context=extract_context(request.headers)
    ) as span:
        span.set_attribute("correlation_id", correlation_id)
        t0 = time.perf_counter()
        # Same query embedding profile as /retrieve, so both search the same space.
        prefix = cfg.embeddings.profile.query_prefix if cfg.retrieval.basics.query_prefix else ""
        emb = await embeddings.embed(f"{prefix}{payload.query}")
        hits = await vector_index.search_all(
            vector=emb.vector, limit=overfetch_limit(payload.top_k), filters=payload.filters
        )
        hits, tombstoned_filtered = await drop_tombstoned(
            hits, catalog=request.app.state.catalog, tenant=cfg.tenant, limit=payload.top_k
        )
        hits, entitlement_filtered = await _entitled_hits(request, hits, correlation_id)
        latency_ms = int((time.perf_counter() - t0) * 1000)
        span.set_attribute("model", emb.model)
        span.set_attribute("provider", emb.provider)
        span.set_attribute("tokens_in", emb.tokens_in)
        span.set_attribute("latency_ms", latency_ms)
        span.set_attribute("hits", len(hits))
        span.set_attribute("tombstoned_filtered", tombstoned_filtered)
        span.set_attribute("entitlement_filtered", entitlement_filtered)
    observe_stage("vector_search", time.perf_counter() - t0)

    cost = record_stage_tokens(
        stage="vector_search",
        tenant=cfg.tenant,
        tokens_in=emb.tokens_in,
        tokens_out=0,
        model=emb.model,
        provider=emb.provider,
    )

    stages = [
        StageUsage(
            stage="vector_search",
            model=emb.model,
            provider=emb.provider,
            tokens_in=emb.tokens_in,
            latency_ms=latency_ms,
            cost_usd=cost,
        )
    ]
    by_provider, estimated, complete = summarise_by_provider(stages)

    return VectorSearchResponse(
        hits=[
            VectorSearchHit(
                entity_id=h.entity_id,
                score=h.score,
                source=str(h.payload.get("source", "")),
                source_uri=str(h.payload.get("source_uri", "")),
                title=h.payload.get("title"),
                classification=str(h.payload.get("classification", "internal")),
                snippet=_snippet(h.payload.get("text")),
                collection=h.collection,
            )
            for h in hits
        ],
        model=emb.model,
        provider=emb.provider,
        tokens_in=emb.tokens_in,
        cost_usd=cost,
        usage=UsageEnvelope(
            total_tokens_in=emb.tokens_in,
            total_latency_ms=latency_ms,
            by_stage=stages,
            by_provider=by_provider,
            estimated_cost_usd=estimated,
            cost_complete=complete,
        ),
    )


# --- Ingestion proxies -----------------------------------------------------


async def _proxy(request: Request, method: str, path: str, json: Any | None = None) -> Any:
    client: httpx.AsyncClient = request.app.state.ingestion_client
    try:
        # Forward the caller's credentials: ingestion authorizes on its own (D9).
        resp = await client.request(
            method, path, json=json, headers=security.forward_headers(request)
        )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502, detail={"upstream": "unreachable", "error": str(exc)}
        ) from exc
    if resp.status_code >= 500:
        raise HTTPException(
            status_code=502,
            detail={"upstream_status": resp.status_code, "body": resp.text[:2000]},
        )
    if resp.status_code >= 400:
        # Forward 4xx (e.g. bad request from caller) as-is.
        raise HTTPException(status_code=resp.status_code, detail=resp.json())
    return resp.json()


@router.get("/ingestion/connectors")
async def proxy_connectors(request: Request) -> Any:
    return await _proxy(request, "GET", "/connectors")


@router.post("/ingestion/git/run")
async def proxy_run_git(request: Request, body: dict[str, Any]) -> Any:
    return await _proxy(request, "POST", "/run/git", json=body)


@router.get("/ingestion/runs/recent")
async def proxy_runs_recent(request: Request) -> Any:
    return await _proxy(request, "GET", "/runs/recent")
