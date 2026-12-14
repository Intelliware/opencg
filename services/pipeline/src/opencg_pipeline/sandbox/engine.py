"""What the chat loop and the agent loop share (add-answer-sandbox D3, add-agent-sandbox D1).

`Session` holds one question's or run's state: the message window and its context
blocks, fragment and node labels, graph context, model-call and tool-call
accounting. It runs one tool call as the caller and builds the events for it. The
loops decide what to offer, when to stop and what the ending is. Independent of
FastAPI. Nothing here logs question, goal, input or answer text.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx
from opencg_shared import ContextFragment, StageUsage, UsageEnvelope, summarise_by_provider
from opencg_shared.metrics import record_stage_tokens
from opencg_shared.types import (
    RetrievalExplanation,
    SandboxContextBlock,
    SandboxContextEvent,
    SandboxFragment,
    SandboxGraphContextEvent,
    SandboxModelTurnEvent,
    SandboxToolCallRef,
    SandboxToolResultEvent,
    SandboxUsageEvent,
)

from opencg_pipeline.providers import ChatTurn, ToolCall
from opencg_pipeline.sandbox.citations import FragmentLabels, render_fragments
from opencg_pipeline.sandbox.graph_context import GraphContext, LinkLookup, TraversalResult
from opencg_pipeline.util import estimate_tokens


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
    """What a tool returned. `fragments` are labelled by the session; `content` is the
    result text for tools without fragments, or the error message."""

    ok: bool
    content: str = ""
    error_code: str | None = None
    fragments: list[ContextFragment] | None = None
    audit_id: int | None = None
    correlation_id: str | None = None
    usage: UsageEnvelope | None = None
    # For the trace only: retrieval's explanation (keyed by entity; the session adds the
    # labels) and the graph nodes a traversal or lookup returned.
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


class Window:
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


def call_text(call: ToolCall) -> str:
    args = call.raw_arguments if call.arguments is None else json.dumps(call.arguments)
    return f"{call.name}({args})"


def labelled(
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


def add_stage(acc: dict[str, StageUsage], st: StageUsage) -> None:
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


@dataclass
class Executed:
    """One tool call's outcome and its `tool_result` event."""

    outcome: ToolOutcome
    fragments: list[SandboxFragment]
    result: SandboxToolResultEvent
    call_id: str
    step: int | None

    @property
    def wants_graph_context(self) -> bool:
        return self.outcome.ok and bool(self.fragments or self.outcome.traversal is not None)


class Session:
    def __init__(
        self,
        *,
        chat: ChatModel,
        tools: list[str],
        run_tool: ToolRunner,
        stage: str,
        tenant: str,
        think: bool,
        tokens_per_char: float,
        graph_lookup: LinkLookup | None = None,
    ) -> None:
        self.chat = chat
        self.tool_names = list(tools)
        self._run_tool = run_tool
        self.stage = stage
        self.tenant = tenant
        self.think = think
        self.window = Window(tokens_per_char)
        self.labels = FragmentLabels()
        self.graph = GraphContext(graph_lookup)
        self.model_stages: list[StageUsage] = []
        self.tool_stages: dict[str, StageUsage] = {}
        self._call_seq = 0

    # --- model calls ---------------------------------------------------------------

    async def call_model(self, tools: list[dict[str, Any]] | None) -> tuple[ChatTurn, float | None]:
        """One chat-model call over the window; its tokens are counted under `stage`."""
        result = await self.chat.turn(self.window.messages, tools, think=self.think)
        cost = record_stage_tokens(
            stage=self.stage,
            tenant=self.tenant,
            tokens_in=result.tokens_in,
            tokens_out=result.tokens_out,
            model=result.model,
            provider=result.provider,
        )
        self.model_stages.append(
            StageUsage(
                stage=self.stage,
                model=result.model,
                provider=result.provider,
                tokens_in=result.tokens_in,
                tokens_out=result.tokens_out,
                latency_ms=result.latency_ms,
                cost_usd=cost,
            )
        )
        return result, cost

    def assign_call_ids(self, calls: list[ToolCall]) -> list[SandboxToolCallRef]:
        refs = []
        for call in calls:
            self._call_seq += 1
            call.id = f"c{self._call_seq}"
            refs.append(SandboxToolCallRef(call_id=call.id, tool=call.name))
        return refs

    def model_turn_event(
        self,
        *,
        turn: int,
        result: ChatTurn,
        cost: float | None,
        refs: list[SandboxToolCallRef],
        tools_offered: bool,
    ) -> SandboxModelTurnEvent:
        return SandboxModelTurnEvent(
            turn=turn,
            text=result.text,
            reasoning=result.reasoning if self.think else None,
            tool_calls=refs,
            tools_offered=tools_offered,
            stop_reason=result.stop_reason,
            tokens_in=result.tokens_in,
            tokens_out=result.tokens_out,
            latency_ms=result.latency_ms,
            cost_usd=cost,
        )

    def add_assistant(self, result: ChatTurn, calls: list[ToolCall]) -> None:
        self.window.add(
            {
                "role": "assistant",
                "content": result.text,
                "tool_calls": [
                    {"function": {"name": c.name, "arguments": c.arguments or {}}} for c in calls
                ],
            },
            "assistant",
            "\n".join(filter(None, [result.text, *(call_text(c) for c in calls)])),
        )

    def usage_event(self) -> SandboxUsageEvent:
        answer = StageUsage(stage=self.stage, model=self.chat.model, provider=self.chat.provider)
        priced = True
        for st in self.model_stages:
            answer.tokens_in += st.tokens_in
            answer.tokens_out += st.tokens_out
            answer.latency_ms += st.latency_ms
            if st.cost_usd is None:
                priced = False
            else:
                answer.cost_usd = (answer.cost_usd or 0.0) + st.cost_usd
        if not priced:
            answer.cost_usd = None
        stages = [answer, *self.tool_stages.values()]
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

    # --- tool calls ----------------------------------------------------------------

    async def execute(
        self, call: ToolCall, *, step: int | None = None, refusal: ToolOutcome | None = None
    ) -> Executed:
        """Run one tool call as the caller (or record `refusal` in its place), label what
        it returned, add it to the window and build its `tool_result` event."""
        if refusal is not None:
            outcome = refusal
        elif call.arguments is None:
            outcome = ToolOutcome(
                ok=False,
                error_code="invalid_arguments",
                content=f"Error (invalid_arguments): {call.error}",
            )
        elif call.name not in self.tool_names:
            outcome = ToolOutcome(
                ok=False,
                error_code="unknown_tool",
                content=f"Error (unknown_tool): no tool named {call.name!r}; "
                f"available: {', '.join(self.tool_names)}",
            )
        else:
            outcome = await self._run_tool(call.name, call.arguments)

        fragments: list[SandboxFragment] = []
        explanation = None
        content = outcome.content
        if outcome.ok and outcome.fragments is not None:
            fragments = self.labels.label(outcome.fragments)
            content = render_fragments(fragments)
            if outcome.explanation is not None:
                explanation = labelled(outcome.explanation, fragments)
        if outcome.ok:
            self.graph.reach(
                call_id=call.id, fragments=fragments, traversal=outcome.traversal, step=step
            )
            if outcome.traversal is not None and outcome.traversal.payload is not None:
                content = self.graph.render(outcome.traversal)
        if outcome.usage is not None:
            for st in outcome.usage.by_stage:
                add_stage(self.tool_stages, st)
        self.window.add(
            {"role": "tool", "content": content, "tool_name": call.name}, "tool_result", content
        )
        result = SandboxToolResultEvent(
            call_id=call.id,
            tool=call.name,
            outcome="ok" if outcome.ok else "error",
            error_code=outcome.error_code,
            content=content,
            tokens=self.window.blocks[-1].tokens,
            fragments=fragments,
            audit_id=outcome.audit_id,
            correlation_id=outcome.correlation_id,
            usage=outcome.usage,
            explanation=explanation,
        )
        return Executed(outcome, fragments, result, call.id, step)

    async def graph_event(self, executed: Executed) -> SandboxGraphContextEvent | None:
        """The `graph_context` event after a call that returned fragments or graph nodes."""
        if not executed.wants_graph_context:
            return None
        return await self.graph.event()
