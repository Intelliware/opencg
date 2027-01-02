"""The sandbox chat loop (design D3) as a stream of trace events (design D6).

Independent of FastAPI: the route supplies the chat client and a tool runner
that executes tools as the caller; `engine.Session` does the work the agent loop
shares. Nothing here logs question or answer text.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator

from opencg_shared.config import SandboxCfg
from opencg_shared.metrics import record_sandbox_turn
from opencg_shared.types import (
    SandboxErrorEvent,
    SandboxHistoryTurn,
    SandboxLimits,
    SandboxStartEvent,
    SandboxToolCallEvent,
)
from pydantic import BaseModel

from opencg_pipeline.sandbox.citations import build_answer
from opencg_pipeline.sandbox.engine import (
    ChatModel,
    Session,
    ToolOutcome,
    ToolRunner,
    provider_error_code,
)
from opencg_pipeline.sandbox.graph_context import LinkLookup
from opencg_pipeline.sandbox.prompt import FINAL_INSTRUCTION, PROMPT_VERSION, SYSTEM_PROMPT
from opencg_pipeline.sandbox.tools import ToolSpec

__all__ = ["STAGE", "ChatModel", "ToolOutcome", "ToolRunner", "provider_error_code", "run_question"]

log = logging.getLogger(__name__)

STAGE = "sandbox_answer"

Event = tuple[str, BaseModel]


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
    model_id: str | None = None,
    model_label: str | None = None,
) -> AsyncIterator[Event]:
    """Yield `(event name, payload)` pairs; the first is `start`, the last `answer` or `error`."""
    tool_names = [t.name for t in tools]
    ollama_tools = [t.ollama() for t in tools]
    yield (
        "start",
        SandboxStartEvent(
            correlation_id=correlation_id,
            model=chat.model,
            provider=chat.provider,
            id=model_id,
            label=model_label,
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

    session = Session(
        chat=chat,
        tools=tool_names,
        run_tool=run_tool,
        stage=STAGE,
        tenant=tenant,
        think=think,
        tokens_per_char=tokens_per_char,
        graph_lookup=graph_lookup,
    )
    window = session.window
    window.add({"role": "system", "content": SYSTEM_PROMPT}, "system", SYSTEM_PROMPT)
    for past in history:
        window.add({"role": "user", "content": past.question}, "history", past.question)
        window.add({"role": "assistant", "content": past.answer}, "history", past.answer)
    window.add({"role": "user", "content": question}, "question", question)

    calls_run = 0
    turn_no = 0
    offer_tools = True

    while True:
        turn_no += 1
        offered = tool_names if offer_tools else []
        if not offer_tools:
            window.add(
                {"role": "system", "content": FINAL_INSTRUCTION}, "system", FINAL_INSTRUCTION
            )
        yield "context", window.event(turn_no, offered)
        try:
            result, cost = await session.call_model(ollama_tools if offer_tools else None)
        except Exception as exc:
            code, message = provider_error_code(exc)
            log.warning("sandbox %s: model call failed: %s", correlation_id, type(exc).__name__)
            record_sandbox_turn("error")
            yield "usage", session.usage_event()
            yield "error", SandboxErrorEvent(code=code, message=message)
            return

        calls = result.tool_calls if offer_tools else []
        refs = session.assign_call_ids(calls)
        yield (
            "model_turn",
            session.model_turn_event(
                turn=turn_no, result=result, cost=cost, refs=refs, tools_offered=offer_tools
            ),
        )

        if not calls:
            answer = build_answer(result.text, session.labels)
            record_sandbox_turn("abstained" if answer.abstained else "answered")
            yield "usage", session.usage_event()
            yield "answer", answer
            return

        session.add_assistant(result, calls)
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
            preset = None
            if calls_run >= sandbox_cfg.max_tool_calls:
                preset = ToolOutcome(
                    ok=False,
                    error_code="tool_call_limit",
                    content=(
                        f"Not run: the limit of {sandbox_cfg.max_tool_calls} tool calls per question "
                        "was reached. Answer from the fragments you have."
                    ),
                )
            else:
                calls_run += 1
            executed = await session.execute(call, preset=preset)
            yield "tool_result", executed.result
            graph_event = await session.graph_event(executed)
            if graph_event is not None:
                yield "graph_context", graph_event
        if calls_run >= sandbox_cfg.max_tool_calls:
            offer_tools = False
