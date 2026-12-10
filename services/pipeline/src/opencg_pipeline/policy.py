"""Entity entitlement decisions, shared by the entity, vector-search and graph routes.

`entitle_entities` sends every candidate entity to `opencg.entitlement` in one
OPA call, with the same input shape `/retrieve` uses. Any failure, including an
undecided candidate, is a `503` whose body is always `POLICY_UNAVAILABLE`: the
policy client's message can name an entity the caller may not see, so it goes
to the log and the current span only (add-graph-entitlement, design D2).
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException, Request
from opencg_shared.authz import PolicyUnavailable
from opentelemetry import trace

log = logging.getLogger(__name__)

POLICY_UNAVAILABLE = {"code": "policy_unavailable", "message": "access policy unavailable"}


def policy_unavailable() -> HTTPException:
    return HTTPException(status_code=503, detail=dict(POLICY_UNAVAILABLE))


@dataclass(frozen=True)
class Entitlement:
    """The entity ids the caller may see, and the decision's package and revision."""

    allowed: frozenset[str]
    package: str = "opencg.entitlement"
    revision: str = ""


async def entitle_entities(
    request: Request,
    candidates: Iterable[Mapping[str, Any]],
    *,
    tool: str,
    correlation_id: str | None = None,
    always: bool = False,
) -> Entitlement:
    """One OPA call over `candidates` (`entity_id`, `classification`, `source`, `source_uri`).

    With no candidates OPA is not called, unless `always` is set (a caller that
    needs the policy revision for an audit row).
    """
    cands = [
        {
            "entity_id": str(c["entity_id"]),
            "classification": str(c.get("classification") or "internal"),
            "source": str(c.get("source") or ""),
            "source_uri": str(c.get("source_uri") or ""),
        }
        for c in candidates
    ]
    if not cands and not always:
        return Entitlement(allowed=frozenset())
    auth = request.state.auth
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
            candidates=cands,
        )
    except PolicyUnavailable as exc:
        log.warning("entitlement policy unavailable for %s: %s", tool, exc)
        span = trace.get_current_span()
        span.set_attribute("error.reason", "policy_unavailable")
        span.set_attribute("error.detail", str(exc))
        raise policy_unavailable() from None
    return Entitlement(
        allowed=frozenset(eid for eid, d in result.decisions.items() if d.allow),
        package=result.package,
        revision=result.revision,
    )
