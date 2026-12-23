"""`POST /sandbox/chat` and `POST /sandbox/agent`: the answer and agent sandbox routes
(add-answer-sandbox D1, D2, D8, D9; add-agent-sandbox D1, D5, D8).

Tools run in-process as the caller. Each tool call asks OPA for the action an
MCP client's call would need (`retrieve`, `graph.read`), so a caller gets
exactly what MCP would give them, and a deny leaves an access audit row.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from opencg_shared import RetrievalRequest, record_request
from opencg_shared.authz import PolicyUnavailable, access_audit_row
from opencg_shared.metrics import record_sandbox_agent_run, record_sandbox_turn
from opencg_shared.types import (
    SandboxAgentRequest,
    SandboxChatRequest,
    SandboxErrorEvent,
    SandboxModel,
)
from pydantic import ValidationError
from starlette.background import BackgroundTask

from opencg_pipeline import security
from opencg_pipeline.sandbox.agent import run_agent
from opencg_pipeline.sandbox.graph_context import TraversalResult
from opencg_pipeline.sandbox.graph_links import linked_graph
from opencg_pipeline.sandbox.limits import (
    AGENT_LOCK_MARGIN_SECONDS,
    Busy,
    LimiterUnavailable,
    RateLimited,
)
from opencg_pipeline.sandbox.loop import ToolOutcome, run_question
from opencg_pipeline.sandbox.models import (
    Catalogue,
    chat_configured,
    resolve_model,
    serialise,
)
from opencg_pipeline.sandbox.tools import TOOL_ACTIONS, offered_tools

log = logging.getLogger(__name__)

router = APIRouter()

__all__ = ["chat_configured", "router"]

TOOL = "sandbox"
AGENT_TOOL = "sandbox-agent"
_RETRIEVE_KEYS = {"query", "top_k", "token_budget", "filters"}
_TRAVERSE_KEYS = {"concept_id", "types", "depth", "limit", "include_candidates"}
_LOOKUP_KEYS = {"query", "limit"}


def _refuse(status: int, code: str, message: str, headers: dict[str, str] | None = None):
    return HTTPException(
        status_code=status, detail={"code": code, "message": message}, headers=headers
    )


def _sse(name: str, payload: Any) -> str:
    return f"event: {name}\ndata: {payload.model_dump_json()}\n\n"


@router.get("/sandbox/models")
async def sandbox_models(request: Request) -> list[SandboxModel]:
    """The models the caller's tenant may use: its default first, then configuration order (D2, D7).

    Allowed to a caller holding `sandbox.chat` or `sandbox.agent` (D11), enforced by the
    guard. An empty list means no model for the tenant; the chat and agent routes then 503.
    """
    ident = security.auth_of(request).identity
    catalogue: Catalogue | None = getattr(request.app.state, "sandbox_models", None)
    if catalogue is None or not request.app.state.cfg.sandbox.enabled:
        return []
    default = catalogue.default_for(ident.tenant)
    default_id = default.id if default is not None else None
    return [serialise(e, default_id) for e in catalogue.for_tenant(ident.tenant)]


@router.post("/sandbox/chat")
async def sandbox_chat(body: SandboxChatRequest, request: Request) -> StreamingResponse:
    state = request.app.state
    sandbox_cfg = state.cfg.sandbox
    if not sandbox_cfg.enabled:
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
    chosen = resolve_model(state, ident, body.model)
    chat = chosen.chat
    lease = await _admit(
        request,
        limit_message=f"You have reached {sandbox_cfg.turns_per_hour} questions this hour.",
        on_rate_limited=lambda: record_sandbox_turn("rate_limited"),
    )
    limiter = state.sandbox_limiter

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
                think=chosen.think,
                tokens_per_char=state.cfg.retrieval.tokens_per_char,
                graph_lookup=graph_lookup,
                model_id=chosen.id,
                model_label=chosen.label,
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

    return _event_stream(stream(), limiter, lease)


@router.post("/sandbox/agent")
async def sandbox_agent(body: SandboxAgentRequest, request: Request) -> StreamingResponse:
    state = request.app.state
    sandbox_cfg = state.cfg.sandbox
    if not sandbox_cfg.enabled:
        raise _refuse(
            503,
            "sandbox_unavailable",
            "The sandbox needs a chat provider: set providers.chat (and its API key for "
            "Ollama Cloud) and sandbox.enabled.",
        )
    if len(body.goal) > sandbox_cfg.max_goal_chars:
        raise _refuse(
            422,
            "sandbox_goal_too_long",
            f"Goals are limited to {sandbox_cfg.max_goal_chars} characters.",
        )
    if len(body.input or "") > sandbox_cfg.max_input_chars:
        raise _refuse(
            422,
            "sandbox_input_too_long",
            f"Input is limited to {sandbox_cfg.max_input_chars} characters.",
        )

    if len(body.agents) > sandbox_cfg.max_agents:
        raise _refuse(
            422,
            "invalid_arguments",
            f"At most {sandbox_cfg.max_agents} downstream agents can be listed.",
        )

    ident = security.auth_of(request).identity
    chosen = resolve_model(state, ident, body.model)
    chat = chosen.chat
    lease = await _admit(
        request,
        busy_message="Your previous sandbox request is still running.",
        limit_message=f"You have reached {sandbox_cfg.agent_runs_per_hour} agent runs this hour.",
        on_rate_limited=lambda: record_sandbox_agent_run("rate_limited"),
        kind="agent_runs",
        limit=sandbox_cfg.agent_runs_per_hour,
        lock_ttl=sandbox_cfg.agent_max_seconds + AGENT_LOCK_MARGIN_SECONDS,
    )
    limiter = state.sandbox_limiter

    # One correlation ID covers every audit row of the run.
    cid = f"sbxa-{uuid.uuid4()}"

    async def run_tool(name: str, args: dict[str, Any]) -> ToolOutcome:
        return await _run_tool(request, cid, name, args, tool=AGENT_TOOL)

    async def graph_lookup(entity_ids: list[str], known_concept_ids: list[str]):
        return await linked_graph(request, entity_ids, known_concept_ids)

    async def stream() -> AsyncIterator[str]:
        try:
            async for name, payload in run_agent(
                chat=chat,
                tools=offered_tools(),
                run_tool=run_tool,
                goal=body.goal,
                input_text=body.input,
                agents=body.agents,
                sandbox_cfg=sandbox_cfg,
                correlation_id=cid,
                tenant=ident.tenant,
                think=chosen.think,
                tokens_per_char=state.cfg.retrieval.tokens_per_char,
                graph_lookup=graph_lookup,
                tracer=getattr(state, "tracer", None),
                model_id=chosen.id,
                model_label=chosen.label,
            ):
                yield _sse(name, payload)
        except Exception:
            log.exception("sandbox agent %s failed", cid)
            record_sandbox_agent_run("error")
            yield _sse(
                "error",
                SandboxErrorEvent(code="internal_error", message="The sandbox failed."),
            )
        finally:
            await limiter.release(lease)

    return _event_stream(stream(), limiter, lease)


def _event_stream(events: AsyncGenerator[str, None], limiter: Any, lease: Any) -> StreamingResponse:
    """Stream `events`; close them and free the in-flight lock even if the client leaves.

    A disconnect stops the response without closing the generator, so its own `finally`
    would wait for garbage collection and the caller would stay busy until the lock's TTL.
    """

    async def close() -> None:
        try:
            await events.aclose()
        finally:
            await limiter.release(lease)

    return StreamingResponse(
        events,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        background=BackgroundTask(close),
    )


async def _admit(
    request: Request,
    *,
    limit_message: str,
    on_rate_limited: Callable[[], None],
    busy_message: str = "Your previous question is still being answered.",
    kind: str = "turns",
    limit: int | None = None,
    lock_ttl: int | None = None,
):
    """Take the principal's single in-flight slot and count the request against `kind`."""
    ident = security.auth_of(request).identity
    extra: dict[str, Any] = {}
    if kind != "turns":
        extra = {"kind": kind, "limit": limit, "lock_ttl": lock_ttl}
    try:
        return await request.app.state.sandbox_limiter.admit(ident.tenant, ident.principal, **extra)
    except Busy:
        raise _refuse(409, "sandbox_busy", busy_message) from None
    except RateLimited as exc:
        on_rate_limited()
        raise _refuse(
            429,
            "sandbox_rate_limited",
            limit_message,
            headers={"Retry-After": str(exc.retry_after)},
        ) from None
    except LimiterUnavailable as exc:
        log.warning("sandbox limiter unavailable: %s", exc)
        raise _refuse(
            503,
            "sandbox_limiter_unavailable",
            "The sandbox's rate limiter is unavailable. Try again in a moment.",
        ) from None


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


async def _run_tool(
    request: Request, cid: str, name: str, args: dict[str, Any], *, tool: str = TOOL
) -> ToolOutcome:
    """Run one tool as the caller; `tool` tags the retrieval's audit row."""
    action = TOOL_ACTIONS.get(name)
    if action is None:
        return _error("unknown_tool", f"no tool named {name!r}")
    try:
        if name == "retrieve_for_context":
            return await _retrieve_tool(request, cid, args, tool)
        if name == "lookup_graph":
            return await _lookup_tool(request, cid, args)
        return await _traverse_tool(request, cid, args)
    except Exception:
        log.exception("sandbox %s: tool %s failed", cid, name)
        return _error("tool_failed", "the tool failed; see the pipeline logs")


async def _retrieve_tool(
    request: Request, cid: str, args: dict[str, Any], tool: str = TOOL
) -> ToolOutcome:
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
            tool=tool,
            query=query,
            top_k=top_k if top_k is not None else cfg.retrieval.default_top_k,
            token_budget=budget if budget is not None else cfg.retrieval.default_token_budget,
            filters=args.get("filters") or {},
        )
    except ValidationError:
        record_request(tool=tool, outcome="rejected")
        return _error("invalid_arguments", "top_k must be an integer from 1 to 200")
    try:
        filters = hybrid_retrieval.parse_filters(req.filters)
    except hybrid_retrieval.InvalidFilters as exc:
        record_request(tool=tool, outcome="rejected")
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
            record_request(tool=tool, outcome="error")
        return denied
    try:
        response, audit_id, explanation = await app_module.retrieve_audited(
            req, request, filters, explain=True
        )
    except HTTPException as exc:
        record_request(tool=tool, outcome="error")
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        return _error(detail.get("code", "retrieval_failed"), detail.get("message", "failed"))
    except Exception:
        record_request(tool=tool, outcome="error")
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
            start_concept_id=concept_id,
            depth=depth,
            nodes=dumped["nodes"],
            edges=dumped["edges"],
            payload=dumped,
        ),
    )


async def _lookup_tool(request: Request, cid: str, args: dict[str, Any]) -> ToolOutcome:
    from opencg_pipeline.graph import lookup_routes

    unknown = sorted(set(args) - _LOOKUP_KEYS)
    if unknown:
        return _error("invalid_arguments", f"unknown arguments: {', '.join(unknown)}")
    query = args.get("query")
    if not isinstance(query, str) or not query.strip() or len(query.strip()) > 500:
        return _error("invalid_arguments", "query is required, 1 to 500 characters")
    limit = args.get("limit", 10)
    if not _int_in(limit, 1, 50):
        return _error("invalid_arguments", "limit must be an integer from 1 to 50")

    denied = await _authorise(request, cid, "graph.read")
    if denied is not None:
        return denied
    try:
        result = await lookup_routes.lookup(request, q=query, limit=str(limit))
    except HTTPException as exc:
        return _error("invalid_arguments", str(exc.detail))
    dumped = result.model_dump(mode="json")
    nodes: dict[str, dict[str, Any]] = {}
    for concept in dumped["concepts"]:
        nodes.setdefault(concept["concept_id"], concept)
    for document in dumped["documents"]:
        for concept in document["concepts"]:
            nodes.setdefault(concept["concept_id"], concept)
    return ToolOutcome(
        ok=True,
        content=json.dumps(dumped, indent=1),
        traversal=TraversalResult(
            start_concept_id=None,
            depth=None,
            nodes=[
                {
                    "concept_id": n["concept_id"],
                    "name": n["name"],
                    "symbol_kind": n.get("symbol_kind"),
                }
                for n in nodes.values()
            ],
            payload=dumped,
        ),
    )
