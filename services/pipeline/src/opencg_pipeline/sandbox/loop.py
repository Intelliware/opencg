"""The sandbox agent loop (design D3) as a stream of trace events (design D6).

Independent of FastAPI: the route supplies the chat client and a tool runner
that executes tools as the caller. Nothing here logs question or answer text.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx
from opencg_shared import ContextFragment, StageUsage, UsageEnvelope, summarise_by_provider
from opencg_shared.config import SandboxCfg
from opencg_shared.metrics import record_sandbox_turn, record_stage_tokens
from opencg_shared.types import (
    RetrievalExplanation,
    SandboxContextBlock,
    SandboxContextEvent,
    SandboxErrorEvent,
    SandboxFragment,
    SandboxHistoryTurn,
    SandboxLimits,
    SandboxModelTurnEvent,
    SandboxStartEvent,
    SandboxToolCallEvent,
    SandboxToolCallRef,
    SandboxToolResultEvent,
    SandboxUsageEvent,
)
from pydantic import BaseModel

from opencg_pipeline.providers import ChatTurn, ToolCall
from opencg_pipeline.sandbox.citations import FragmentLabels, build_answer, render_fragments
from opencg_pipeline.sandbox.graph_context import GraphContext, LinkLookup, TraversalResult
from opencg_pipeline.sandbox.prompt import FINAL_INSTRUCTION, PROMPT_VERSION, SYSTEM_PROMPT
from opencg_pipeline.sandbox.tools import ToolSpec
from opencg_pipeline.util import estimate_tokens

log = logging.getLogger(__name__)

STAGE = "sandbox_answer"

Event = tuple[str, BaseModel]


class ChatModel(Protocol):
    @property
    def model(self) -> str: ...
    @property
    def provider(self) -> str: ...
    async def turn(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        *,
        think: bool = False,
    ) -> ChatTurn: ...


@dataclass
class ToolOutcome:
    """What a tool returned. `fragments` are labelled by the loop; `content` is the
    result text for tools without fragments, or the error message."""

    ok: bool
    content: str = ""
    error_code: str | None = None
    fragments: list[ContextFragment] | None = None
    audit_id: int | None = None
    correlation_id: str | None = None
    usage: UsageEnvelope | None = None
    # For the trace only: retrieval's explanation (keyed by entity; the loop adds the
    # labels) and a traversal's start, depth and entitled result.
    explanation: RetrievalExplanation | None = None
    traversal: TraversalResult | None = None
    extra: dict[str, Any] = field(default_factory=dict)


ToolRunner = Callable[[str, dict[str, Any]], Awaitable[ToolOutcome]]


def provider_error_code(exc: BaseException) -> tuple[str, str]:
    """(code, message safe to show) for a failed model call."""
    if isinstance(exc, httpx.TimeoutException):
        return "provider_timeout", "The chat model did not answer in time."
    if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429:
        return "rate_limited", "The chat provider is rate limiting requests; try again later."
    return "provider_error", "The chat model returned an error."


class _Window:
    """The messages sent to the model and, in parallel, their context blocks."""

    def __init__(self, tokens_per_char: float) -> None:
        self.messages: list[dict[str, Any]] = []
        self.blocks: list[SandboxContextBlock] = []
        self._tpc = tokens_per_char

    def add(self, message: dict[str, Any], kind: str, text: str) -> None:
        self.messages.append(message)
        self.blocks.append(
            SandboxContextBlock(
                role=message["role"],
                kind=kind,  # type: ignore[arg-type]
                tokens=estimate_tokens(text, tokens_per_char=self._tpc),
                text=text,
            )
        )

    def event(self, turn: int, tools: list[str]) -> SandboxContextEvent:
        return SandboxContextEvent(
            turn=turn,
            blocks=list(self.blocks),
            total_tokens=sum(b.tokens for b in self.blocks),
            tools_offered=tools,
        )


def _call_text(call: ToolCall) -> str:
    args = call.raw_arguments if call.arguments is None else json.dumps(call.arguments)
    return f"{call.name}({args})"


async def run_question(
    *,
    chat: ChatModel,
    tools: tuple[ToolSpec, ...],
    run_tool: ToolRunner,
    question: str,
    history: list[SandboxHistoryTurn],
    sandbox_cfg: SandboxCfg,
    correlation_id: str,
    tenant: str,
    think: bool,
    tokens_per_char: float = 0.25,
    graph_lookup: LinkLookup | None = None,
) -> AsyncIterator[Event]:
    """Yield `(event name, payload)` pairs; the first is `start`, the last `answer` or `error`."""
    tool_names = [t.name for t in tools]
    by_name = {t.name: t for t in tools}
    ollama_tools = [t.ollama() for t in tools]
    yield (
        "start",
        SandboxStartEvent(
            correlation_id=correlation_id,
            model=chat.model,
            provider=chat.provider,
            prompt_version=PROMPT_VERSION,
            reasoning_requested=think,
            tools=tool_names,
            limits=SandboxLimits(
                max_tool_calls=sandbox_cfg.max_tool_calls,
                max_history_turns=sandbox_cfg.max_history_turns,
                max_question_chars=sandbox_cfg.max_question_chars,
                turns_per_hour=sandbox_cfg.turns_per_hour,
            ),
        ),
    )

    window = _Window(tokens_per_char)
    window.add({"role": "system", "content": SYSTEM_PROMPT}, "system", SYSTEM_PROMPT)
    for past in history:
        window.add({"role": "user", "content": past.question}, "history", past.question)
        window.add({"role": "assistant", "content": past.answer}, "history", past.answer)
    window.add({"role": "user", "content": question}, "question", question)

    labels = FragmentLabels()
    graph = GraphContext(graph_lookup)
    model_stages: list[StageUsage] = []
    tool_stages: dict[str, StageUsage] = {}
    calls_run = 0
    call_seq = 0
    turn_no = 0
    offer_tools = True

    def usage_event() -> SandboxUsageEvent:
        answer = StageUsage(stage=STAGE, model=chat.model, provider=chat.provider)
        priced = True
        for st in model_stages:
            answer.tokens_in += st.tokens_in
            answer.tokens_out += st.tokens_out
            answer.latency_ms += st.latency_ms
            if st.cost_usd is None:
                priced = False
            else:
                answer.cost_usd = (answer.cost_usd or 0.0) + st.cost_usd
        if not priced:
            answer.cost_usd = None
        stages = [answer, *tool_stages.values()]
        by_provider, cost, complete = summarise_by_provider(stages)
        return SandboxUsageEvent(
            usage=UsageEnvelope(
                total_tokens_in=sum(s.tokens_in for s in stages),
                total_tokens_out=sum(s.tokens_out for s in stages),
                total_latency_ms=sum(s.latency_ms for s in stages),
                by_stage=stages,
                by_provider=by_provider,
                estimated_cost_usd=cost,
                cost_complete=complete,
            )
        )

    while True:
        turn_no += 1
        offered = tool_names if offer_tools else []
        if not offer_tools:
            window.add(
                {"role": "system", "content": FINAL_INSTRUCTION}, "system", FINAL_INSTRUCTION
            )
        yield "context", window.event(turn_no, offered)
        try:
            result = await chat.turn(
                window.messages, ollama_tools if offer_tools else None, think=think
            )
        except Exception as exc:
            code, message = provider_error_code(exc)
            log.warning("sandbox %s: model call failed: %s", correlation_id, type(exc).__name__)
            record_sandbox_turn("error")
            yield "usage", usage_event()
            yield "error", SandboxErrorEvent(code=code, message=message)
            return

        cost = record_stage_tokens(
            stage=STAGE,
            tenant=tenant,
            tokens_in=result.tokens_in,
            tokens_out=result.tokens_out,
            model=result.model,
            provider=result.provider,
        )
        model_stages.append(
            StageUsage(
                stage=STAGE,
                model=result.model,
                provider=result.provider,
                tokens_in=result.tokens_in,
                tokens_out=result.tokens_out,
                latency_ms=result.latency_ms,
                cost_usd=cost,
            )
        )
        calls = result.tool_calls if offer_tools else []
        refs = []
        for call in calls:
            call_seq += 1
            call.id = f"c{call_seq}"
            refs.append(SandboxToolCallRef(call_id=call.id, tool=call.name))
        yield (
            "model_turn",
            SandboxModelTurnEvent(
                turn=turn_no,
                text=result.text,
                reasoning=result.reasoning if think else None,
                tool_calls=refs,
                tools_offered=offer_tools,
                stop_reason=result.stop_reason,
                tokens_in=result.tokens_in,
                tokens_out=result.tokens_out,
                latency_ms=result.latency_ms,
                cost_usd=cost,
            ),
        )

        if not calls:
            answer = build_answer(result.text, labels)
            record_sandbox_turn("abstained" if answer.abstained else "answered")
            yield "usage", usage_event()
            yield "answer", answer
            return

        window.add(
            {
                "role": "assistant",
                "content": result.text,
                "tool_calls": [
                    {"function": {"name": c.name, "arguments": c.arguments or {}}} for c in calls
                ],
            },
            "assistant",
            "\n".join(filter(None, [result.text, *(_call_text(c) for c in calls)])),
        )
        for call in calls:
            yield (
                "tool_call",
                SandboxToolCallEvent(
                    call_id=call.id,
                    turn=turn_no,
                    tool=call.name,
                    arguments=call.arguments,
                    raw_arguments=call.raw_arguments,
                ),
            )
            if calls_run >= sandbox_cfg.max_tool_calls:
                outcome = ToolOutcome(
                    ok=False,
                    error_code="tool_call_limit",
                    content=(
                        f"Not run: the limit of {sandbox_cfg.max_tool_calls} tool calls per question "
                        "was reached. Answer from the fragments you have."
                    ),
                )
            else:
                calls_run += 1
                if call.arguments is None:
                    outcome = ToolOutcome(
                        ok=False,
                        error_code="invalid_arguments",
                        content=f"Error (invalid_arguments): {call.error}",
                    )
                elif call.name not in by_name:
                    outcome = ToolOutcome(
                        ok=False,
                        error_code="unknown_tool",
                        content=f"Error (unknown_tool): no tool named {call.name!r}; "
                        f"available: {', '.join(tool_names)}",
                    )
                else:
                    outcome = await run_tool(call.name, call.arguments)

            fragments = []
            explanation = None
            content = outcome.content
            if outcome.ok and outcome.fragments is not None:
                fragments = labels.label(outcome.fragments)
                content = render_fragments(fragments)
                if outcome.explanation is not None:
                    explanation = _labelled(outcome.explanation, fragments)
            if outcome.usage is not None:
                for st in outcome.usage.by_stage:
                    _add_stage(tool_stages, st)
            window.add(
                {"role": "tool", "content": content, "tool_name": call.name}, "tool_result", content
            )
            yield (
                "tool_result",
                SandboxToolResultEvent(
                    call_id=call.id,
                    tool=call.name,
                    outcome="ok" if outcome.ok else "error",
                    error_code=outcome.error_code,
                    content=content,
                    tokens=window.blocks[-1].tokens,
                    fragments=fragments,
                    audit_id=outcome.audit_id,
                    correlation_id=outcome.correlation_id,
                    usage=outcome.usage,
                    explanation=explanation,
                ),
            )
            if outcome.ok and (fragments or outcome.traversal is not None):
                yield (
                    "graph_context",
                    await graph.add(
                        call_id=call.id, fragments=fragments, traversal=outcome.traversal
                    ),
                )
        if calls_run >= sandbox_cfg.max_tool_calls:
            offer_tools = False


def _labelled(
    explanation: RetrievalExplanation, fragments: list[SandboxFragment]
) -> RetrievalExplanation:
    """The explanation with each fragment's label from the sandbox's own labelling."""
    label_of = {f.entity_id: f.label for f in fragments}
    return explanation.model_copy(
        update={
            "fragments": [
                f.model_copy(update={"label": label_of.get(f.entity_id, f.label)})
                for f in explanation.fragments
            ]
        }
    )


def _add_stage(acc: dict[str, StageUsage], st: StageUsage) -> None:
    cur = acc.get(st.stage)
    if cur is None:
        acc[st.stage] = st.model_copy()
        return
    cur.tokens_in += st.tokens_in
    cur.tokens_out += st.tokens_out
    cur.latency_ms += st.latency_ms
    if cur.cost_usd is not None and st.cost_usd is not None:
        cur.cost_usd += st.cost_usd
    elif st.model:
        cur.cost_usd = None
