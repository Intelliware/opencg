"""`POST /sandbox/chat`: the answer sandbox route (add-answer-sandbox D1, D2, D8, D9).

Tools run in-process as the caller. Each tool call asks OPA for the action an
MCP client's call would need (`retrieve`, `graph.read`), so a caller gets
exactly what MCP would give them, and a deny leaves an access audit row.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from opencg_shared import RetrievalRequest, record_request
from opencg_shared.authz import PolicyUnavailable, access_audit_row
from opencg_shared.config import ProviderEndpoint
from opencg_shared.metrics import record_sandbox_turn
from opencg_shared.types import SandboxChatRequest, SandboxErrorEvent
from pydantic import ValidationError

from opencg_pipeline import security
from opencg_pipeline.sandbox.graph_context import TraversalResult
from opencg_pipeline.sandbox.graph_links import linked_graph
from opencg_pipeline.sandbox.limits import Busy, LimiterUnavailable, RateLimited
from opencg_pipeline.sandbox.loop import ToolOutcome, run_question
from opencg_pipeline.sandbox.tools import TOOL_ACTIONS, offered_tools

log = logging.getLogger(__name__)

router = APIRouter()

TOOL = "sandbox"
_RETRIEVE_KEYS = {"query", "top_k", "token_budget", "filters"}
_TRAVERSE_KEYS = {"concept_id", "types", "depth", "limit", "include_candidates"}


def chat_configured(endpoint: ProviderEndpoint | None) -> bool:
    """A chat endpoint with a model; an Ollama Cloud endpoint also needs its API key."""
    if endpoint is None or not endpoint.model or not endpoint.base_url:
        return False
    return endpoint.provider != "ollama-cloud" or bool(endpoint.api_key)


def _refuse(status: int, code: str, message: str, headers: dict[str, str] | None = None):
    return HTTPException(
        status_code=status, detail={"code": code, "message": message}, headers=headers
    )


def _sse(name: str, payload: Any) -> str:
    return f"event: {name}\ndata: {payload.model_dump_json()}\n\n"


@router.post("/sandbox/chat")
async def sandbox_chat(body: SandboxChatRequest, request: Request) -> StreamingResponse:
    state = request.app.state
    sandbox_cfg = state.cfg.sandbox
    chat = getattr(state, "sandbox_chat", None)
    if not sandbox_cfg.enabled or chat is None:
        raise _refuse(
            503,
            "sandbox_unavailable",
            "The sandbox needs a chat provider: set providers.chat (and its API key for "
            "Ollama Cloud) and sandbox.enabled.",
        )
    if len(body.question) > sandbox_cfg.max_question_chars:
        raise _refuse(
            422,
            "sandbox_question_too_long",
            f"Questions are limited to {sandbox_cfg.max_question_chars} characters.",
        )
    if len(body.history) > sandbox_cfg.max_history_turns:
        raise _refuse(
            422,
            "sandbox_history_too_long",
            f"At most {sandbox_cfg.max_history_turns} earlier turns can be sent.",
        )
    history_chars = sum(len(t.question) + len(t.answer) for t in body.history)
    if history_chars > sandbox_cfg.max_history_chars:
        raise _refuse(
            422,
            "sandbox_history_too_long",
            f"Earlier turns are limited to {sandbox_cfg.max_history_chars} characters in total.",
        )

    ident = security.auth_of(request).identity
    limiter = state.sandbox_limiter
    try:
        lease = await limiter.admit(ident.tenant, ident.principal)
    except Busy:
        raise _refuse(
            409, "sandbox_busy", "Your previous question is still being answered."
        ) from None
    except RateLimited as exc:
        record_sandbox_turn("rate_limited")
        raise _refuse(
            429,
            "sandbox_rate_limited",
            f"You have reached {sandbox_cfg.turns_per_hour} questions this hour.",
            headers={"Retry-After": str(exc.retry_after)},
        ) from None
    except LimiterUnavailable as exc:
        log.warning("sandbox limiter unavailable: %s", exc)
        raise _refuse(
            503,
            "sandbox_limiter_unavailable",
            "The sandbox's rate limiter is unavailable. Try again in a moment.",
        ) from None

    cid = f"sbx-{uuid.uuid4()}"

    async def run_tool(name: str, args: dict[str, Any]) -> ToolOutcome:
        return await _run_tool(request, cid, name, args)

    async def graph_lookup(entity_ids: list[str], known_concept_ids: list[str]):
        return await linked_graph(request, entity_ids, known_concept_ids)

    async def stream() -> AsyncIterator[str]:
        try:
            async for name, payload in run_question(
                chat=chat,
                tools=offered_tools(),
                run_tool=run_tool,
                question=body.question,
                history=body.history,
                sandbox_cfg=sandbox_cfg,
                correlation_id=cid,
                tenant=ident.tenant,
                think=bool(getattr(state, "sandbox_think", False)),
                tokens_per_char=state.cfg.retrieval.tokens_per_char,
                graph_lookup=graph_lookup,
            ):
                yield _sse(name, payload)
        except Exception:
            log.exception("sandbox %s failed", cid)
            record_sandbox_turn("error")
            yield _sse(
                "error",
                SandboxErrorEvent(code="internal_error", message="The sandbox failed."),
            )
        finally:
            await limiter.release(lease)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


def _error(code: str, message: str) -> ToolOutcome:
    return ToolOutcome(ok=False, error_code=code, content=f"Error ({code}): {message}")


async def _authorise(request: Request, cid: str, action: str) -> ToolOutcome | None:
    """Ask OPA for the tool's action as MCP's route would; None when allowed."""
    auth = security.auth_of(request)
    try:
        decision = await request.app.state.opa.decide(
            identity=auth.identity, auth_method=auth.auth_method, action=action, resource=None
        )
    except PolicyUnavailable:
        return _error("policy_unavailable", "the access policy could not be evaluated")
    if decision.allow:
        return None
    row = access_audit_row(
        correlation_id=cid,
        service=security.SERVICE,
        identity=auth.identity,
        auth_method=auth.auth_method,
        action=action,
        resource=None,
        decision=decision,
    )
    await security.write_access_row(request.app.state.audit_pool, row)
    return _error("forbidden", f"you are not allowed to {action}")


async def _run_tool(request: Request, cid: str, name: str, args: dict[str, Any]) -> ToolOutcome:
    action = TOOL_ACTIONS.get(name)
    if action is None:
        return _error("unknown_tool", f"no tool named {name!r}")
    try:
        if name == "retrieve_for_context":
            return await _retrieve_tool(request, cid, args)
        return await _traverse_tool(request, cid, args)
    except Exception:
        log.exception("sandbox %s: tool %s failed", cid, name)
        return _error("tool_failed", "the tool failed; see the pipeline logs")


async def _retrieve_tool(request: Request, cid: str, args: dict[str, Any]) -> ToolOutcome:
    from opencg_pipeline import app as app_module
    from opencg_pipeline.stages import hybrid_retrieval

    unknown = sorted(set(args) - _RETRIEVE_KEYS)
    if unknown:
        return _error("invalid_arguments", f"unknown arguments: {', '.join(unknown)}")
    query = args.get("query")
    if not isinstance(query, str) or not query.strip():
        return _error("invalid_arguments", "query is required and must be a non-empty string")
    top_k = args.get("top_k")
    if top_k is not None and (not isinstance(top_k, int) or isinstance(top_k, bool)):
        return _error("invalid_arguments", "top_k must be an integer from 1 to 200")
    budget = args.get("token_budget")
    if budget is not None and (
        not isinstance(budget, int) or isinstance(budget, bool) or budget < 100
    ):
        return _error("invalid_arguments", "token_budget must be an integer of at least 100")

    auth = security.auth_of(request)
    cfg = request.app.state.cfg
    try:
        req = RetrievalRequest(
            correlation_id=cid,
            identity=auth.identity,
            tool=TOOL,
            query=query,
            top_k=top_k if top_k is not None else cfg.retrieval.default_top_k,
            token_budget=budget if budget is not None else cfg.retrieval.default_token_budget,
            filters=args.get("filters") or {},
        )
    except ValidationError:
        record_request(tool=TOOL, outcome="rejected")
        return _error("invalid_arguments", "top_k must be an integer from 1 to 200")
    try:
        filters = hybrid_retrieval.parse_filters(req.filters)
    except hybrid_retrieval.InvalidFilters as exc:
        record_request(tool=TOOL, outcome="rejected")
        return _error("invalid_arguments", str(exc))

    t0 = time.perf_counter()
    auth_method = auth.auth_method
    denied = await _authorise(request, cid, "retrieve")
    if denied is not None:
        if denied.error_code == "policy_unavailable":
            # As /retrieve does: a fail-closed retrieval still leaves an audit row.
            await app_module._write_error_audit(
                request.app.state.audit, req, auth_method, "policy_unavailable", t0
            )
            record_request(tool=TOOL, outcome="error")
        return denied
    try:
        response, audit_id, explanation = await app_module.retrieve_audited(
            req, request, filters, explain=True
        )
    except HTTPException as exc:
        record_request(tool=TOOL, outcome="error")
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        return _error(detail.get("code", "retrieval_failed"), detail.get("message", "failed"))
    except Exception:
        record_request(tool=TOOL, outcome="error")
        raise
    return ToolOutcome(
        ok=True,
        fragments=list(response.fragments),
        audit_id=audit_id,
        correlation_id=response.correlation_id,
        usage=response.usage,
        explanation=explanation,
    )


def _int_in(value: Any, lo: int, hi: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and lo <= value <= hi


async def _traverse_tool(request: Request, cid: str, args: dict[str, Any]) -> ToolOutcome:
    from opencg_pipeline.graph import routes as graph_routes

    unknown = sorted(set(args) - _TRAVERSE_KEYS)
    if unknown:
        return _error("invalid_arguments", f"unknown arguments: {', '.join(unknown)}")
    concept_id = args.get("concept_id")
    if not isinstance(concept_id, str) or not concept_id.strip():
        return _error("invalid_arguments", "concept_id is required and must be a non-empty string")
    types = args.get("types")
    if types is not None and (
        not isinstance(types, list) or not all(isinstance(t, str) and t for t in types)
    ):
        return _error("invalid_arguments", "types must be a list of relationship type names")
    depth = args.get("depth", 2)
    limit = args.get("limit", 50)
    include = args.get("include_candidates", False)
    if not _int_in(depth, 1, 4):
        return _error("invalid_arguments", "depth must be an integer from 1 to 4")
    if not _int_in(limit, 1, 200):
        return _error("invalid_arguments", "limit must be an integer from 1 to 200")
    if not isinstance(include, bool):
        return _error("invalid_arguments", "include_candidates must be true or false")

    denied = await _authorise(request, cid, "graph.read")
    if denied is not None:
        return denied
    try:
        result = await graph_routes.traverse(
            request,
            concept_id=concept_id,
            types=",".join(types) if types else None,
            depth=depth,
            limit=limit,
            include_candidates=include,
        )
    except HTTPException as exc:
        if exc.status_code == 404:
            return _error("concept_not_found", f"concept not found: {concept_id}")
        return _error("invalid_arguments", str(exc.detail))
    dumped = result.model_dump(mode="json")
    return ToolOutcome(
        ok=True,
        content=json.dumps(dumped, indent=1),
        traversal=TraversalResult(
            start_concept_id=concept_id, depth=depth, nodes=dumped["nodes"], edges=dumped["edges"]
        ),
    )
