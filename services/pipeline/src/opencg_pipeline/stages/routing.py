"""Structured-data routing: point a data question at the configured MCP server, or ask it.

Runs after coverage, only when coverage is weak and the question reads as a data
question (add-structured-data-routing). OPA decides `route.structured` before any hint
or forward; a forward sends the caller's own token, and only after its access row is
written. No model call.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx
from opencg_shared import Coverage, IdentityContext, Routing, StageUsage, stage_span
from opencg_shared.auth import AuthenticatedIdentity, AuthSettings, ConfigError
from opencg_shared.authz import PolicyUnavailable, access_audit_row
from opencg_shared.config import StructuredRoutingCfg
from opencg_shared.metrics import observe_stage, record_structured_routing
from opentelemetry import trace

from opencg_pipeline import security
from opencg_pipeline.structured_client import StructuredCallError, call_tool

__all__ = ["ACTION", "RoutingOutcome", "check_startup", "has_cue", "note_for", "stage"]

log = logging.getLogger(__name__)

ACTION = "route.structured"
_WORD = re.compile(r"[^\W_]+")


def _words(text: str) -> list[str]:
    return [w.lower() for w in _WORD.findall(text)]


def _entry_matches(entry: list[str], words: list[str]) -> bool:
    if not entry:
        return False
    *head, last = entry
    endings = (last, f"{last}s", f"{last}es")
    n = len(entry)
    return any(
        words[i : i + n - 1] == head and words[i + n - 1] in endings
        for i in range(len(words) - n + 1)
    )


def has_cue(question: str, cues: list[str], terms: list[str]) -> bool:
    """True when the question holds a cue or term, by the word rules in design D3."""
    words = _words(question)
    return any(_entry_matches(_words(entry), words) for entry in [*cues, *terms])


def note_for(status: str, structured: StructuredRoutingCfg) -> str:
    """The sentence for the model. Quotes only configured strings, never the question."""
    name, tool = structured.name, structured.tool
    description = structured.description.rstrip(" .")
    detail = f": {description}" if description else ""
    if status == "forwarded":
        return (
            f'openCG asked the structured-data server "{name}" this question as you; its answer '
            f'is in "result". Answer from "result" and cite it as "{name}": the coverage note is '
            "about the document fragments only, not this answer."
        )
    if status == "failed":
        return (
            f'openCG could not get an answer from the structured-data server "{name}". '
            f'It may answer the question directly with its tool "{tool}"{detail}.'
        )
    return (
        "The returned fragments don't answer this well, and it reads as a question about "
        f'figures held in a database. The structured-data server "{name}" may answer it with '
        f'its tool "{tool}"{detail}.'
    )


def _routing(structured: StructuredRoutingCfg, status: str, **extra: Any) -> Routing:
    return Routing(
        server=structured.name,
        tool=structured.tool,
        description=structured.description,
        status=status,
        note=note_for(status, structured),
        **extra,
    )


def check_startup(structured: StructuredRoutingCfg, settings: AuthSettings) -> None:
    """Refuse forward mode where it would be unsafe (design D2). Hint mode always starts."""
    if not (structured.enabled and structured.mode == "forward"):
        return
    if settings.mode == "none":
        raise ConfigError(
            "routing.structured.mode=forward needs OPENCG__AUTH__MODE=oidc: in none mode no "
            "caller has a token to forward. Use mode=hint, or turn on OIDC"
        )
    if urlparse(structured.url).scheme == "http" and settings.environment not in ("dev", "test"):
        raise ConfigError(
            "routing.structured.url uses plain http, which would send callers' tokens in clear; "
            f"use https (allowed only when OPENCG__ENVIRONMENT is dev or test, not "
            f"{settings.environment})"
        )
    if structured.audience == settings.audience:
        raise ConfigError(
            "routing.structured.audience equals OPENCG__AUTH__OIDC__AUDIENCE, so every token "
            "openCG accepts would pass the audience test; give the structured-data server its "
            "own audience"
        )


@dataclass(frozen=True)
class RoutingOutcome:
    """The response's routing, and, when routing triggered, its usage entry and audit summary."""

    routing: Routing | None = None
    usage: StageUsage | None = None
    audit: dict[str, Any] | None = None


async def stage(
    *,
    tracer: trace.Tracer,
    correlation_id: str,
    structured: StructuredRoutingCfg,
    coverage: Coverage | None,
    query: str,
    identity: IdentityContext,
    auth: AuthenticatedIdentity,
    opa: Any,
    audit_pool: Any,
    client_version: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> RoutingOutcome:
    """Run routing as a pipeline stage. Not triggered: an empty outcome, with no span,
    usage or count. Triggered: always returns the retrieval's fragments untouched."""
    if (
        coverage is None
        or coverage.level not in structured.levels
        or not has_cue(query, structured.cues, structured.terms)
    ):
        return RoutingOutcome()
    t0 = time.perf_counter()
    result_sha: str | None = None
    with stage_span(
        tracer, "pipeline.routing", correlation_id, server=structured.name, mode=structured.mode
    ) as span:
        outcome, routed, result_sha = await _route(
            span=span,
            correlation_id=correlation_id,
            structured=structured,
            query=query,
            identity=identity,
            auth=auth,
            opa=opa,
            audit_pool=audit_pool,
            client_version=client_version,
            transport=transport,
        )
        span.set_attribute("outcome", outcome)
        span.set_attribute("latency_ms", int((time.perf_counter() - t0) * 1000))
    elapsed = time.perf_counter() - t0
    observe_stage("routing", elapsed)
    record_structured_routing(identity.tenant, outcome)
    audit: dict[str, Any] = {"mode": structured.mode, "outcome": outcome}
    # Readers can read audit rows, so a caller denied the server never learns its name there.
    if outcome not in ("denied", "policy_unavailable"):
        audit["server"] = structured.name
    if result_sha:
        audit["result_sha256"] = result_sha
    return RoutingOutcome(
        routing=routed,
        usage=StageUsage(stage="routing", latency_ms=int(elapsed * 1000)),
        audit=audit,
    )


async def _route(
    *,
    span: trace.Span,
    correlation_id: str,
    structured: StructuredRoutingCfg,
    query: str,
    identity: IdentityContext,
    auth: AuthenticatedIdentity,
    opa: Any,
    audit_pool: Any,
    client_version: str,
    transport: httpx.AsyncBaseTransport | None,
) -> tuple[str, Routing | None, str | None]:
    try:
        decision = await opa.decide(
            identity=identity, auth_method=auth.auth_method, action=ACTION, resource=structured.name
        )
    except PolicyUnavailable:
        log.warning("structured routing skipped: policy unavailable")
        span.set_attribute("error.reason", "policy_unavailable")
        return "policy_unavailable", None, None
    row = access_audit_row(
        correlation_id=correlation_id,
        service=security.SERVICE,
        identity=identity,
        auth_method=auth.auth_method,
        action=ACTION,
        resource=structured.name,
        decision=decision,
    )
    if not decision.allow:
        try:
            await security.write_access_row(audit_pool, row)
        except Exception:
            # Logged and counted by write_access_row; nothing left openCG.
            span.set_attribute("error.reason", "audit_write_failed")
        return "denied", None, None
    if structured.mode == "hint":
        return "suggested", _routing(structured, "suggested"), None
    if not (auth.auth_method == "oidc" and auth.bearer and structured.audience in auth.audiences):
        return "no_credential", _routing(structured, "suggested"), None
    try:
        await security.write_access_row(audit_pool, row)
    except Exception:
        span.set_attribute("error.reason", "audit_write_failed")
        return "failed", _routing(structured, "failed"), None
    try:
        text = await call_tool(
            url=structured.url,
            tool=structured.tool,
            arguments={structured.argument: query},
            authorization=auth.bearer,
            correlation_id=correlation_id,
            timeout=structured.timeout_seconds,
            client_version=client_version,
            transport=transport,
        )
    except StructuredCallError as exc:
        # The reason only: never the question, the token or the server's response.
        log.warning("structured routing forward failed: %s", exc.reason)
        span.set_attribute("error.reason", exc.reason)
        return "failed", _routing(structured, "failed"), None
    cut = text[: structured.max_result_chars]
    routed = _routing(structured, "forwarded", result=cut, truncated=len(text) > len(cut))
    return "forwarded", routed, hashlib.sha256(text.encode()).hexdigest()
