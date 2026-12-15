"""`POST /feedback` (add-usage-feedback, design D1-D2, D6).

A rating is bound to the caller's own recent retrieval and only to fragments that
retrieval returned. A missing, someone else's or expired correlation ID all answer
`404 retrieval_not_found`; an entity outside the retrieval is `422`.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request
from opencg_shared import FeedbackRequest, FeedbackResponse
from opencg_shared.metrics import FEEDBACK

from opencg_pipeline import security
from opencg_pipeline.storage import feedback

log = logging.getLogger(__name__)
router = APIRouter()


def _fail(rating: str, outcome: str, status: int, code: str, message: str) -> HTTPException:
    FEEDBACK.labels(rating=rating, outcome=outcome).inc()
    return HTTPException(status_code=status, detail={"code": code, "message": message})


@router.post("/feedback", response_model=FeedbackResponse)
async def submit_feedback(req: FeedbackRequest, request: Request) -> FeedbackResponse:
    cfg = request.app.state.cfg
    pool = request.app.state.audit_pool
    ident = security.body_identity_or(request, req.identity)
    try:
        retrieval = await feedback.find_retrieval(
            pool,
            correlation_id=req.correlation_id,
            tenant=ident.tenant,
            principal=ident.principal,
            max_age_hours=cfg.usage.feedback.max_age_hours,
        )
    except Exception:
        FEEDBACK.labels(rating=req.rating, outcome="error").inc()
        raise
    if retrieval is None:
        raise _fail(
            req.rating,
            "not_found",
            404,
            "retrieval_not_found",
            "no recent retrieval of yours has that correlation_id",
        )
    # Duplicates collapse; order is kept.
    wanted = (
        list(dict.fromkeys(req.entity_ids))
        if req.entity_ids
        else sorted(retrieval.final_entity_ids)
    )
    outside = [e for e in wanted if e not in retrieval.final_entity_ids]
    if outside:
        raise _fail(
            req.rating,
            "not_in_retrieval",
            422,
            "entity_not_in_retrieval",
            "entity_ids must be fragments that retrieval returned",
        )
    if not wanted:
        raise _fail(
            req.rating,
            "invalid",
            422,
            "no_fragments",
            "that retrieval returned no fragments to rate",
        )
    try:
        feedback_id = await feedback.insert(
            pool,
            tenant=ident.tenant,
            principal=ident.principal,
            correlation_id=req.correlation_id,
            retrieval=retrieval,
            entity_ids=wanted,
            rating=req.rating,
            notes=(req.notes or "").strip() or None,
            channel=req.channel,
        )
    except Exception:
        FEEDBACK.labels(rating=req.rating, outcome="error").inc()
        raise
    FEEDBACK.labels(rating=req.rating, outcome="ok").inc()
    return FeedbackResponse(feedback_id=feedback_id, rated_entity_ids=wanted)
