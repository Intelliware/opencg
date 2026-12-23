"""The sandbox agent loop (add-agent-sandbox D1 to D5) as a stream of trace events.

Independent of FastAPI, like the chat loop, and built on the same `engine.Session`:
the route supplies the chat client and a tool runner that executes openCG's tools as the
caller. `submit_report` is the sandbox's own tool; it never reaches openCG and does not
count against the tool-call budget. The agent's plan, intents and report are its own
words; this module only reads them. Nothing here logs the goal, the input or the report.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import AsyncIterator, Callable
from typing import Any

from opencg_shared.config import SandboxCfg
from opencg_shared.metrics import record_sandbox_agent_run
from opencg_shared.types import (
    SandboxAgentLimits,
    SandboxAgentSpec,
    SandboxErrorEvent,
    SandboxLimits,
    SandboxPlanEvent,
    SandboxReportCitation,
    SandboxReportEvent,
    SandboxReportFinding,
    SandboxStartEvent,
    SandboxStepEvent,
    SandboxToolCallEvent,
    SandboxWorkItem,
)
from opentelemetry import trace
from pydantic import BaseModel

from opencg_pipeline.providers import ToolCall
from opencg_pipeline.sandbox.agent_prompt import (
    AGENT_FINAL_INSTRUCTION,
    AGENT_PROMPT_VERSION,
    AGENT_SYSTEM_PROMPT,
    goal_message,
    intents_for,
    parse_turn_text,
)
from opencg_pipeline.sandbox.engine import (
    ChatModel,
    Executed,
    Session,
    ToolOutcome,
    ToolRunner,
    provider_error_code,
)
from opencg_pipeline.sandbox.graph_context import LinkLookup
from opencg_pipeline.sandbox.tools import ToolSpec

log = logging.getLogger(__name__)

STAGE = "sandbox_agent"
REPORT_TOOL_NAME = "submit_report"
SIMULATE_TOOL_NAME = "simulate_action"
NO_REPORT = "no report submitted"

Event = tuple[str, BaseModel]

REPORT_TOOL = ToolSpec(
    name=REPORT_TOOL_NAME,
    description=(
        "Submit your final report and end the run. Give an outcome (done: the goal is met; "
        "partial: part of it is; cannot_complete: it is not), findings that each cite the "
        "labels they rest on, work_items (the work you would hand to downstream agents, each "
        "grounded in context labels), gaps (what you could not find) and next_actions."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "outcome": {"type": "string", "enum": ["done", "partial", "cannot_complete"]},
            "findings": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "text": {"type": "string"},
                        "citations": {
                            "type": "array",
                            "minItems": 1,
                            "items": {
                                "type": "string",
                                "description": "A fragment or graph node label, such as F2 or N4.",
                            },
                        },
                    },
                    "required": ["text", "citations"],
                },
            },
            "work_items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string", "description": "A short id, such as w1."},
                        "agent": {"type": "string", "description": "The downstream agent."},
                        "action": {"type": "string"},
                        "inputs": {"type": "object"},
                        "context": {
                            "type": "array",
                            "items": {
                                "type": "string",
                                "description": "A fragment or graph node label it relies on.",
                            },
                        },
                        "depends_on": {
                            "type": "array",
                            "items": {"type": "string", "description": "A work item id."},
                        },
                    },
                    "required": ["id", "agent", "action", "context"],
                },
            },
            "gaps": {"type": "array", "items": {"type": "string"}},
            "next_actions": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["outcome", "findings"],
        "additionalProperties": False,
    },
)

SIMULATE_TOOL = ToolSpec(
    name=SIMULATE_TOOL_NAME,
    description=(
        "Record an action you would hand to a downstream agent. It is never executed and "
        "nothing outside this conversation is called: use it to show the work you would "
        "delegate, grounded in the context labels you retrieved."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "agent": {"type": "string", "description": "The downstream agent."},
            "action": {"type": "string", "description": "What it would be asked to do."},
            "inputs": {"type": "object", "description": "The arguments it would be given."},
            "rationale": {"type": "string", "description": "Why this action."},
            "context": {
                "type": "array",
                "items": {
                    "type": "string",
                    "description": "A fragment or graph node label it relies on.",
                },
            },
        },
        "required": ["agent", "action"],
        "additionalProperties": False,
    },
)

_OUTCOMES = {"done", "partial", "cannot_complete"}
_LABEL = re.compile(r"\b([FN])\s*(\d+)\b", re.IGNORECASE)
_BRACKETED = re.compile(r"\[\s*([FN]\d+)\s*\]", re.IGNORECASE)


class ReportArgs(BaseModel):
    outcome: str
    findings: list[SandboxReportFinding]
    work_items: list[SandboxWorkItem] = []
    gaps: list[str]
    next_actions: list[str]


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        value = [value]
    return [str(v).strip() for v in value if str(v).strip()] if isinstance(value, list) else []


def normalise_label(raw: str) -> str:
    """`[f2]`, `F 2` and `f2` all read as `F2`; anything else is kept as written."""
    match = _LABEL.fullmatch(raw.strip().strip("[]()").strip())
    return f"{match.group(1).upper()}{match.group(2)}" if match else raw.strip()


def _work_items(raw: Any) -> list[SandboxWorkItem]:
    items: list[SandboxWorkItem] = []
    for n, item in enumerate(raw if isinstance(raw, list) else [], start=1):
        if not isinstance(item, dict):
            continue
        agent, action = item.get("agent"), item.get("action")
        if not isinstance(agent, str) or not agent.strip():
            continue
        if not isinstance(action, str) or not action.strip():
            continue
        item_id = item.get("id")
        inputs = item.get("inputs")
        items.append(
            SandboxWorkItem(
                id=str(item_id).strip() if item_id not in (None, "") else f"w{n}",
                agent=agent.strip(),
                action=action.strip(),
                inputs=inputs if isinstance(inputs, dict) else None,
                context=list(
                    dict.fromkeys(normalise_label(c) for c in _strings(item.get("context")))
                ),
                depends_on=_strings(item.get("depends_on")),
            )
        )
    return items


def parse_report(args: dict[str, Any] | None) -> ReportArgs | str:
    """The agent's `submit_report` arguments, or why they can't be read."""
    if not isinstance(args, dict):
        return "the arguments were not a JSON object"
    outcome = args.get("outcome")
    if outcome not in _OUTCOMES:
        return "outcome must be done, partial or cannot_complete"
    findings: list[SandboxReportFinding] = []
    raw_findings = args.get("findings")
    for item in raw_findings if isinstance(raw_findings, list) else []:
        text = item.get("text") if isinstance(item, dict) else item
        if not isinstance(text, str) or not text.strip():
            continue
        cited = _strings(item.get("citations")) if isinstance(item, dict) else []
        cited += _BRACKETED.findall(text)
        labels = list(dict.fromkeys(normalise_label(c) for c in cited))
        findings.append(SandboxReportFinding(text=text.strip(), citations=labels))
    return ReportArgs(
        outcome=outcome,
        findings=findings,
        work_items=_work_items(args.get("work_items")),
        gaps=_strings(args.get("gaps")),
        next_actions=_strings(args.get("next_actions")),
    )


def build_report(
    report: ReportArgs | None, session: Session, *, reason: str | None, budget_reached: bool
) -> SandboxReportEvent:
    """The `report` event: the agent's words, with its citations resolved against the run."""
    if report is None:
        return SandboxReportEvent(
            outcome="cannot_complete", reason=reason, budget_reached=budget_reached
        )
    citations: list[SandboxReportCitation] = []
    unknown: list[str] = []
    ids = {w.id for w in report.work_items}
    for item in report.work_items:
        if missing := [d for d in item.depends_on if d not in ids]:
            # Kept as written; the page shows the dependency the agent stated.
            log.info("sandbox agent work item %s depends on unknown ids %s", item.id, missing)
    cited = [c for f in report.findings for c in f.citations]
    cited += [c for w in report.work_items for c in w.context]
    for label in dict.fromkeys(cited):
        if label[:1] == "F" and (frag := session.labels.get(label)) is not None:
            citations.append(
                SandboxReportCitation(
                    label=label, kind="fragment", target_id=frag.entity_id, title=frag.title
                )
            )
        elif label[:1] == "N" and (node := session.graph.node_by_label(label)) is not None:
            citations.append(
                SandboxReportCitation(label=label, kind="node", target_id=node[0], title=node[1])
            )
        else:
            unknown.append(label)
    return SandboxReportEvent(
        outcome=report.outcome,  # type: ignore[arg-type]
        findings=report.findings,
        work_items=report.work_items,
        gaps=report.gaps,
        next_actions=report.next_actions,
        citations=citations,
        unknown_citations=unknown,
        reason=reason,
        budget_reached=budget_reached,
    )


def simulate(call: ToolCall) -> tuple[ToolOutcome, str | None]:
    """A `simulate_action` call, recorded and never executed: the fixed result and the
    downstream agent, or an argument error and no agent. Calls nothing and audits nothing."""
    args = call.arguments
    agent = args.get("agent") if isinstance(args, dict) else None
    action = args.get("action") if isinstance(args, dict) else None
    if (
        not isinstance(agent, str)
        or not agent.strip()
        or not isinstance(action, str)
        or not action.strip()
    ):
        return (
            ToolOutcome(
                ok=False,
                error_code="invalid_arguments",
                content="Error (invalid_arguments): agent and action are required strings. "
                "Not simulated.",
            ),
            None,
        )
    agent, action = agent.strip(), action.strip()
    return (
        ToolOutcome(
            ok=True,
            content=(
                f'Simulated, not executed: the orchestrator\'s harness would hand "{action}" '
                f"to {agent} outside openCG."
            ),
        ),
        agent,
    )


def _found_something(executed: Executed) -> bool:
    """Whether a call that ran returned fragments, graph nodes or documents."""
    if executed.fragments:
        return True
    traversal = executed.outcome.traversal
    if executed.outcome.ok and traversal is not None:
        beyond_start = [n for n in traversal.nodes if n["concept_id"] != traversal.start_concept_id]
        documents = (traversal.payload or {}).get("documents")
        return bool(beyond_start or documents)
    return False


def _call_key(call: ToolCall) -> str:
    args = (
        call.raw_arguments if call.arguments is None else json.dumps(call.arguments, sort_keys=True)
    )
    return f"{call.name}:{args}"


async def run_agent(
    *,
    chat: ChatModel,
    tools: tuple[ToolSpec, ...],
    run_tool: ToolRunner,
    goal: str,
    input_text: str | None,
    sandbox_cfg: SandboxCfg,
    correlation_id: str,
    tenant: str,
    think: bool,
    agents: list[SandboxAgentSpec] | None = None,
    tokens_per_char: float = 0.25,
    graph_lookup: LinkLookup | None = None,
    tracer: trace.Tracer | None = None,
    clock: Callable[[], float] = time.monotonic,
    model_id: str | None = None,
    model_label: str | None = None,
) -> AsyncIterator[Event]:
    """Yield `(event name, payload)` pairs; the first is `start`, the last `report` or `error`."""
    span = (
        tracer.start_span(
            "pipeline.sandbox_agent",
            attributes={"correlation_id": correlation_id, "stage": STAGE, "tenant": tenant},
        )
        if tracer
        else trace.INVALID_SPAN
    )
    session = Session(
        chat=chat,
        tools=[t.name for t in tools],
        run_tool=run_tool,
        stage=STAGE,
        tenant=tenant,
        think=think,
        tokens_per_char=tokens_per_char,
        graph_lookup=graph_lookup,
    )
    outcome = "error"
    try:
        async for event in _run(
            session=session,
            tools=tools,
            goal=goal,
            input_text=input_text,
            agents=agents or [],
            sandbox_cfg=sandbox_cfg,
            correlation_id=correlation_id,
            think=think,
            clock=clock,
            model_id=model_id,
            model_label=model_label,
        ):
            if event[0] == "report":
                outcome = event[1].outcome  # type: ignore[attr-defined]
            yield event
    finally:
        usage = session.usage_event().usage.by_stage[0]
        span.set_attribute("tokens_in", usage.tokens_in)
        span.set_attribute("tokens_out", usage.tokens_out)
        span.set_attribute("outcome", outcome)
        span.end()


async def _run(
    *,
    session: Session,
    tools: tuple[ToolSpec, ...],
    goal: str,
    input_text: str | None,
    agents: list[SandboxAgentSpec],
    sandbox_cfg: SandboxCfg,
    correlation_id: str,
    think: bool,
    clock: Callable[[], float],
    model_id: str | None = None,
    model_label: str | None = None,
) -> AsyncIterator[Event]:
    chat = session.chat
    window = session.window
    tool_names = [t.name for t in tools]
    offered_all = [*tool_names, SIMULATE_TOOL_NAME, REPORT_TOOL_NAME]
    ollama_all = [t.ollama() for t in tools] + [SIMULATE_TOOL.ollama(), REPORT_TOOL.ollama()]
    ollama_report = [REPORT_TOOL.ollama()]
    started = clock()

    yield (
        "start",
        SandboxStartEvent(
            correlation_id=correlation_id,
            model=chat.model,
            provider=chat.provider,
            id=model_id,
            label=model_label,
            prompt_version=AGENT_PROMPT_VERSION,
            reasoning_requested=think,
            tools=offered_all,
            limits=SandboxLimits(
                max_tool_calls=sandbox_cfg.agent_max_tool_calls,
                max_history_turns=0,
                max_question_chars=sandbox_cfg.max_goal_chars,
                turns_per_hour=sandbox_cfg.agent_runs_per_hour,
            ),
            mode="agent",
            agent_limits=SandboxAgentLimits(
                max_tool_calls=sandbox_cfg.agent_max_tool_calls,
                max_seconds=sandbox_cfg.agent_max_seconds,
                runs_per_hour=sandbox_cfg.agent_runs_per_hour,
                max_goal_chars=sandbox_cfg.max_goal_chars,
                max_input_chars=sandbox_cfg.max_input_chars,
                max_agents=sandbox_cfg.max_agents,
            ),
        ),
    )

    window.add({"role": "system", "content": AGENT_SYSTEM_PROMPT}, "system", AGENT_SYSTEM_PROMPT)
    first = goal_message(goal, input_text, [(a.name, a.description) for a in agents])
    window.add({"role": "user", "content": first}, "question", first)

    calls_run = 0  # tool calls that ran; the budget counts these
    step_no = 0  # every tool call the agent made, run or refused
    turn_no = 0
    plan_revision = -1
    plan: list[str] | None = None
    seen: set[str] = set()
    force_final = False
    budget_reached = False

    def over_budget() -> bool:
        return (
            calls_run >= sandbox_cfg.agent_max_tool_calls
            or clock() - started >= sandbox_cfg.agent_max_seconds
        )

    async def finish(report: SandboxReportEvent) -> AsyncIterator[Event]:
        record_sandbox_agent_run(report.outcome)
        yield "usage", session.usage_event()
        yield "report", report

    while True:
        turn_no += 1
        budget_reached = budget_reached or over_budget()
        final = budget_reached or force_final
        if final:
            window.add(
                {"role": "system", "content": AGENT_FINAL_INSTRUCTION},
                "system",
                AGENT_FINAL_INSTRUCTION,
            )
        yield "context", window.event(turn_no, [REPORT_TOOL_NAME] if final else offered_all)
        try:
            result, cost = await session.call_model(ollama_report if final else ollama_all)
        except Exception as exc:
            code, message = provider_error_code(exc)
            log.warning(
                "sandbox agent %s: model call failed: %s", correlation_id, type(exc).__name__
            )
            record_sandbox_agent_run("error")
            yield "usage", session.usage_event()
            yield "error", SandboxErrorEvent(code=code, message=message)
            return

        calls = result.tool_calls
        refs = session.assign_call_ids(calls)
        yield (
            "model_turn",
            session.model_turn_event(
                turn=turn_no, result=result, cost=cost, refs=refs, tools_offered=not final
            ),
        )
        said = parse_turn_text(result.text)
        if said.plan and said.plan != plan:
            plan_revision += 1
            plan = said.plan
            yield (
                "plan",
                SandboxPlanEvent(
                    revision=plan_revision,
                    turn=turn_no,
                    steps=said.plan,
                    reason=said.reason if plan_revision else None,
                ),
            )

        submitted = next((c for c in calls if c.name == REPORT_TOOL_NAME), None)
        if submitted is not None:
            parsed = parse_report(submitted.arguments)
            if isinstance(parsed, ReportArgs):
                async for event in finish(
                    build_report(parsed, session, reason=None, budget_reached=budget_reached)
                ):
                    yield event
                return
            if final:
                async for event in finish(
                    build_report(
                        None,
                        session,
                        reason=f"the submitted report could not be read: {parsed}",
                        budget_reached=budget_reached,
                    )
                ):
                    yield event
                return
            session.add_assistant(result, [submitted])
            window.add(
                {
                    "role": "tool",
                    "content": f"Error (invalid_report): {parsed}",
                    "tool_name": REPORT_TOOL_NAME,
                },
                "tool_result",
                f"Error (invalid_report): {parsed}",
            )
            force_final = True
            continue

        if not calls and not final:
            # The agent answered in prose: give it the one report-only call.
            session.add_assistant(result, [])
            force_final = True
            continue

        intents = intents_for(said.intents, len(calls))
        if calls:
            session.add_assistant(result, calls)
        for call, intent in zip(calls, intents, strict=True):
            step_no += 1
            key = _call_key(call)
            repeat = key in seen
            seen.add(key)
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
            refused = final or over_budget()
            budget_reached = budget_reached or refused
            preset = None
            simulated_for: str | None = None
            if refused:
                preset = ToolOutcome(
                    ok=False,
                    error_code="tool_call_limit",
                    content="Not run: the tool-call or time budget for this run was reached. "
                    "Call submit_report now with what you have.",
                )
            else:
                calls_run += 1
                if call.name == SIMULATE_TOOL_NAME:
                    preset, simulated_for = simulate(call)
            executed = await session.execute(call, step=step_no, preset=preset)
            yield "tool_result", executed.result
            yield (
                "step",
                SandboxStepEvent(
                    step=step_no,
                    call_id=call.id,
                    tool=call.name,
                    intent=intent,
                    dead_end=not refused
                    and call.name != SIMULATE_TOOL_NAME
                    and not _found_something(executed),
                    repeat=repeat,
                    over_budget=refused,
                    simulated=simulated_for is not None,
                    agent=simulated_for,
                ),
            )
            graph_event = await session.graph_event(executed)
            if graph_event is not None:
                yield "graph_context", graph_event

        if final:
            async for event in finish(
                build_report(None, session, reason=NO_REPORT, budget_reached=budget_reached)
            ):
                yield event
            return
