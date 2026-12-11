"""Audit search and legal hold (add-audit-search).

`GET /audit/search` is the investigator's read of `opencg.audit_log`: filters by
correlation ID, principal, tool, entity and time, a keyset page at a time. It is
its own OPA action (`audit.search`, admin-only by default) and returns only
audit columns that `GET /audit/{id}` already returns under `audit.read`.

`POST /audit/{audit_id}/legal-hold` sets `legal_hold`, the one column the
immutability trigger lets change, and never back. Its access audit row is
written in the same transaction.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, Request
from pydantic import AwareDatetime

from opencg_pipeline import security
from opencg_pipeline.storage.audit import MAX_AUDIT_ID, decode_cursor

router = APIRouter()


def _invalid(message: str) -> HTTPException:
    return HTTPException(status_code=422, detail={"code": "invalid_arguments", "message": message})


@router.get("/audit/search")
async def search_audit(
    request: Request,
    correlation_id: str | None = Query(default=None, min_length=1),
    principal: str | None = Query(default=None, min_length=1),
    tool: str | None = Query(default=None, min_length=1),
    entity_id: Annotated[uuid.UUID | None, Query()] = None,
    since: Annotated[AwareDatetime | None, Query()] = None,
    until: Annotated[AwareDatetime | None, Query()] = None,
    before: str | None = Query(default=None, min_length=1),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict:
    if since is not None and until is not None and since >= until:
        raise _invalid("since must be earlier than until")
    try:
        cursor = decode_cursor(before) if before is not None else None
    except ValueError:
        raise _invalid("malformed cursor") from None
    rows, next_cursor = await request.app.state.audit.search(
        tenant=security.auth_of(request).identity.tenant,
        correlation_id=correlation_id,
        principal=principal,
        tool=tool,
        entity_id=str(entity_id) if entity_id is not None else None,
        since=since,
        until=until,
        before=cursor,
        limit=limit,
    )
    return {"items": rows, "next_cursor": next_cursor}


@router.post("/audit/{audit_id}/legal-hold")
async def place_legal_hold(request: Request, audit_id: int = Path(ge=1, le=MAX_AUDIT_ID)) -> dict:
    result = await request.app.state.audit.place_legal_hold(
        audit_id,
        tenant=security.auth_of(request).identity.tenant,
        on_conn=security.insert_pending_access_row,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="not found")
    return result
