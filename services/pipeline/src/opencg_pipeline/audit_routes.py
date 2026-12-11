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

import re
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, Request
from pydantic import AfterValidator, AwareDatetime, BeforeValidator

from opencg_pipeline import security
from opencg_pipeline.storage.audit import MAX_AUDIT_ID, decode_cursor

router = APIRouter()

# ISO 8601 date and time only: pydantic alone also takes Unix timestamps as UTC.
_ISO_DATETIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T.+")
# Only the canonical spelling of an ID, so OPA, the access audit row and the store
# all see the same value (int() would also take "007", "+7" and "1_0").
_AUDIT_ID = r"^[1-9][0-9]{0,18}$"


def _iso_datetime(value: object) -> object:
    if isinstance(value, str) and not _ISO_DATETIME.fullmatch(value):
        raise ValueError("expected an ISO 8601 date and time with an offset")
    return value


def _in_utc_range(value: datetime) -> datetime:
    # asyncpg converts to UTC when binding; "0001-01-01T00:00:00+05:00" can't be.
    try:
        value.astimezone(UTC)
    except OverflowError:
        raise ValueError("time is out of range in UTC") from None
    return value


def _no_nul(value: str) -> str:
    # Postgres text can't hold NUL, so asyncpg would fail the query instead.
    if "\x00" in value:
        raise ValueError("NUL is not allowed")
    return value


IsoTime = Annotated[AwareDatetime, BeforeValidator(_iso_datetime), AfterValidator(_in_utc_range)]
Text = Annotated[str, AfterValidator(_no_nul)]


def _invalid(message: str) -> HTTPException:
    return HTTPException(status_code=422, detail={"code": "invalid_arguments", "message": message})


@router.get("/audit/search")
async def search_audit(
    request: Request,
    correlation_id: Annotated[Text | None, Query(min_length=1)] = None,
    principal: Annotated[Text | None, Query(min_length=1)] = None,
    tool: Annotated[Text | None, Query(min_length=1)] = None,
    entity_id: Annotated[uuid.UUID | None, Query()] = None,
    since: Annotated[IsoTime | None, Query()] = None,
    until: Annotated[IsoTime | None, Query()] = None,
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
async def place_legal_hold(request: Request, audit_id: str = Path(pattern=_AUDIT_ID)) -> dict:
    if int(audit_id) > MAX_AUDIT_ID:
        raise _invalid("audit_id is outside 1 to 2^63-1")
    result = await request.app.state.audit.place_legal_hold(
        int(audit_id),
        tenant=security.auth_of(request).identity.tenant,
        on_conn=security.insert_pending_access_row,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="not found")
    return result
