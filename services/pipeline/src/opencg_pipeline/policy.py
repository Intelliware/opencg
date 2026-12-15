"""Entity entitlement decisions, shared by the entity, vector-search and graph routes.

`entitle_entities` sends every candidate entity to `opencg.entitlement` in one
OPA call, with the same input shape `/retrieve` uses. `entitled_classifications`
asks the same package, once per request, which classifications the caller may
see, so list and search routes can filter in Postgres and Qdrant instead of
deciding row by row (fix-entitled-list-paging, design D1 and D6).

Any failure is a `503` whose body is always `POLICY_UNAVAILABLE`: the policy
client's message can name an entity the caller may not see, so it goes to the
log and the current span only (add-graph-entitlement, design D2).
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from fastapi import HTTPException, Request
from opencg_shared.authz import ClassificationFilter, PolicyUnavailable
from opentelemetry import trace

log = logging.getLogger(__name__)

POLICY_UNAVAILABLE = {"code": "policy_unavailable", "message": "access policy unavailable"}


def policy_unavailable() -> HTTPException:
    return HTTPException(status_code=503, detail=dict(POLICY_UNAVAILABLE))


def _fail_closed(request: Request, tool: str, exc: Exception) -> HTTPException:
    from opencg_pipeline import security  # local: security imports this module

    security.record_policy_unavailable(security.SERVICE, security.route_action_of(request))
    log.warning("entitlement policy unavailable for %s: %s", tool, exc)
    span = trace.get_current_span()
    span.set_attribute("error.reason", "policy_unavailable")
    span.set_attribute("error.type", type(exc).__name__)
    return policy_unavailable()


def _correlation_id(request: Request, correlation_id: str | None) -> str:
    return correlation_id or request.headers.get("x-correlation-id") or f"req-{uuid.uuid4()}"


@dataclass(frozen=True)
class Entitlement:
    """The entity ids the caller may see, and the decision's package and revision."""

    allowed: frozenset[str]
    package: str = "opencg.entitlement"
    revision: str = ""
    # Every decided entity id to OPA's reason, allowed or not; an id OPA gave no decision for is absent.
    reasons: Mapping[str, str] = field(default_factory=dict)


async def entitle_entities(
    request: Request,
    candidates: Iterable[Mapping[str, Any]],
    *,
    tool: str,
    correlation_id: str | None = None,
    always: bool = False,
) -> Entitlement:
    """One OPA call over `candidates` (`entity_id`, `classification`, `source`, `source_uri`, `tenant`).

    `tenant` is the database row's tenant, never the caller's: the policy
    denies any candidate whose tenant is missing or not the principal's.

    With no candidates OPA is not called, unless `always` is set (a caller that
    needs the policy revision for an audit row).
    """
    cands = [
        {
            "entity_id": str(c["entity_id"]),
            "classification": str(c.get("classification") or "internal"),
            "source": str(c.get("source") or ""),
            "source_uri": str(c.get("source_uri") or ""),
            "tenant": str(c.get("tenant") or ""),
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
            request={"tool": tool, "correlation_id": _correlation_id(request, correlation_id)},
            candidates=cands,
        )
    except PolicyUnavailable as exc:
        raise _fail_closed(request, tool, exc) from None
    return Entitlement(
        allowed=frozenset(eid for eid, d in result.decisions.items() if d.allow),
        package=result.package,
        revision=result.revision,
        reasons={eid: d.reason for eid, d in result.decisions.items()},
    )


async def entitled_classifications(
    request: Request, *, tool: str, correlation_id: str | None = None
) -> ClassificationFilter:
    """The caller's entitled classifications, from one OPA call (design D1).

    An empty set is a valid answer: the caller may see nothing. Exact only
    while entitlement depends on classification and roles alone (design D2),
    which `infra/opa/policies/entitlement_test.rego` enforces.
    """
    auth = request.state.auth
    try:
        return await request.app.state.opa.entitled_classifications(
            identity=auth.identity,
            auth_method=auth.auth_method,
            request={"tool": tool, "correlation_id": _correlation_id(request, correlation_id)},
        )
    except PolicyUnavailable as exc:
        raise _fail_closed(request, tool, exc) from None
