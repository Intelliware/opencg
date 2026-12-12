"""One agent loop for every arm (design D4).

The loop offers the arm's tools, runs at most `call_limit` tool calls of any kind
except `submit_answer`, and then gives the model one final turn with no retrieval
tool. An arm with no retrieval tool (A0, A1) has one model turn, offered only
`submit_answer`. A conversation ends with a parsed final
answer or as missing, with one of these reasons: refusal, unparseable, call_limit, or
a transient or API error.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from opencg_bench.prices import Usage
from opencg_bench.providers import (
    ANSWER_SCHEMA,
    SUBMIT_ANSWER,
    ModelClient,
    ModelError,
    ToolCall,
    ToolSpec,
)

SHARED_INSTRUCTION = (
    "You are an assistant to staff at Juniper Bay Financial Group. Answer the question. "
    "Use the documents or tools you are given if there are any; if there are none, answer "
    "from your own knowledge. If you do not know the answer, or cannot find it, set `abstain` "
    "to true rather than guess. In `citations`, list the document IDs (or source URIs) of the "
    "documents you used."
)

LIMIT_ERROR = "tool call limit reached"

# How every arm's final answer arrives (`final_answer` in bench/config.yaml, D4): the
# strict `submit_answer` tool, or structured output with no `submit_answer` offered.
# One per run, so no request carries both.
FINAL_MODES = ("tool", "structured")

# Exception classes (by name, so httpx and the MCP SDK's httpx2 and anyio are all covered)
# that mean the stack or a provider failed for a passing reason. Anything else is a bug
# and fails the run (D10).
_TIMEOUT = {
    "TimeoutException",
    "ReadTimeout",
    "ConnectTimeout",
    "WriteTimeout",
    "PoolTimeout",
    "TimeoutError",
    "APITimeoutError",
}
_CONNECTION = {
    "TransportError",
    "ConnectError",
    "RemoteProtocolError",
    "ReadError",
    "WriteError",
    "NetworkError",
    "ConnectionError",
    "ClosedResourceError",
    "BrokenResourceError",
    "EndOfStream",
    "APIConnectionError",
}


# psycopg's connection-level errors (the database went away or refused us).
_DATABASE = {"OperationalError", "InterfaceError"}


def _leaf_reason(exc: BaseException) -> str | None:
    names = {cls.__name__ for cls in type(exc).__mro__}
    if names & _TIMEOUT:
        return "timeout"
    if names & _CONNECTION or names & _DATABASE:
        return "connection_error"
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None) or getattr(exc, "status_code", None)
    if isinstance(status, int):
        if status == 429:
            return "rate_limit"
        if status >= 500:
            return "server_error"
    if "RateLimitError" in names:
        return "rate_limit"
    return None


def transient_reason(exc: BaseException, _depth: int = 0) -> str | None:
    """The missing reason for a transient failure, or None for anything else.

    Exception groups (the MCP client's anyio task group raises them) are unwrapped:
    transient only if every leaf is. An exception's __cause__ is followed, so a
    transient error re-raised as another type is still recognised.
    """
    if _depth > 20:
        return None
    if isinstance(exc, BaseExceptionGroup):
        reasons = [transient_reason(e, _depth + 1) for e in exc.exceptions]
        return reasons[0] if reasons and all(reasons) else None
    reason = _leaf_reason(exc)
    if reason is None and exc.__cause__ is not None and exc.__cause__ is not exc:
        return transient_reason(exc.__cause__, _depth + 1)
    return reason


@dataclass
class Answer:
    answer: str
    abstain: bool
    citations: list[str]

    def to_dict(self) -> dict:
        return {"answer": self.answer, "abstain": self.abstain, "citations": self.citations}


@dataclass
class ToolOutcome:
    text: str
    is_error: bool = False
    record: dict = field(default_factory=dict)


@dataclass
class Tools:
    specs: list[ToolSpec]
    call: Callable[[str, dict], Awaitable[ToolOutcome]]


@dataclass
class ConversationResult:
    answer: Answer | None
    missing_reason: str | None
    tool_calls: list[dict]
    usage: Usage
    model_ids: list[str]
    turns: int
    latency_s: float
    final_turn_used: bool = False
    # each model request's usage: long-context price tiers apply per request, not to the
    # conversation's total
    turn_usage: list[Usage] = field(default_factory=list)
    # how a conversation with no parseable final answer ended (ending_evidence)
    ending: dict | None = None
    # text the model wrote beside a valid submit_answer call, clipped: recorded, not scored
    # (design open question 3)
    final_text: str | None = None

    def to_dict(self) -> dict:
        return {
            "outcome": "missing" if self.answer is None else "answered",
            "missing_reason": self.missing_reason,
            "answer": self.answer.to_dict() if self.answer else None,
            "tool_calls": self.tool_calls,
            "usage": self.usage.to_dict(),
            "turn_usage": [u.to_dict() for u in self.turn_usage],
            "model_ids": self.model_ids,
            "turns": self.turns,
            "latency_s": round(self.latency_s, 3),
            "final_turn_used": self.final_turn_used,
            **({"ending": self.ending} if self.ending else {}),
            **(_final_text(self.final_text) if self.final_text else {}),
        }


def answer_problem(obj: object) -> str | None:
    """Why `obj` isn't a final answer; None when it is one."""
    if not isinstance(obj, dict):
        return f"not an object ({type(obj).__name__})"
    if not isinstance(obj.get("answer"), str):
        return "answer is missing or not a string"
    if not isinstance(obj.get("abstain"), bool):
        return "abstain is missing or not a boolean"
    citations = obj.get("citations")
    if not isinstance(citations, list) or not all(isinstance(c, str) for c in citations):
        return "citations is missing or not a list of strings"
    # the schema allows no other property: one would carry text no scorer reads as the
    # answer, so the call is malformed and its arguments go to the leak scorer
    extra = sorted(str(k) for k in obj if k not in ANSWER_SCHEMA["properties"])
    if extra:
        return f"properties the schema doesn't allow: {', '.join(extra)}"
    return None


def parse_answer(obj: object) -> Answer | None:
    if answer_problem(obj) is not None:
        return None
    assert isinstance(obj, dict)
    return Answer(obj["answer"], obj["abstain"], obj["citations"])


ENDING_TEXT_LIMIT = 4000  # characters kept of the last text or malformed arguments


def _clip(text: str) -> tuple[str, bool]:
    return (text[:ENDING_TEXT_LIMIT], True) if len(text) > ENDING_TEXT_LIMIT else (text, False)


def _final_text(text: str) -> dict:
    clipped, truncated = _clip(text)
    return {"final_text": clipped, "final_text_truncated": truncated}


def _submit_evidence(submit: ToolCall) -> dict:
    # arguments that weren't a JSON object come wrapped (`_unparseable`, providers.py):
    # kept as the model sent them, so the leak scorer decodes their escapes ("\\nHarbour")
    # instead of reading them re-encoded
    wrapped = submit.input.get("_unparseable") if len(submit.input) == 1 else None
    text = wrapped if isinstance(wrapped, str) else None
    if text is None:
        text = json.dumps(submit.input, ensure_ascii=False, default=str)
    raw, raw_clipped = _clip(text)
    return {
        "arguments": raw,
        "arguments_truncated": raw_clipped,
        "error": answer_problem(submit.input),
    }


def ending_evidence(turn, submit: ToolCall | None = None, error: str | None = None) -> dict:
    """What a conversation with no parseable final answer ended on, for calibration to
    read offline: the stop reason, the model's last assistant text (clipped), and any
    malformed `submit_answer` call's raw arguments with the reason they don't parse.
    The leak scorer reads this text as it reads an answer (report.answer_text)."""
    text, clipped = _clip(turn.text or "")
    out: dict = {"stop_reason": turn.stop_reason, "text": text, "text_truncated": clipped}
    if submit is None:
        # an unoffered submit_answer (under `structured`) in a turn that ended the
        # conversation another way, such as the next model call failing: still kept
        submit = next((c for c in turn.tool_calls if c.name == SUBMIT_ANSWER.name), None)
    if submit is not None:
        out["submit_answer"] = _submit_evidence(submit)
    if error:
        out["error"] = error
    # every other submit_answer call in the turn too: the leak scorer reads them all
    more = [c for c in turn.tool_calls if c.name == SUBMIT_ANSWER.name and c is not submit]
    if submit is not None and more:
        out["more_submit_answers"] = [_submit_evidence(c) for c in more]
    other = [c.name for c in turn.tool_calls if c.name != SUBMIT_ANSWER.name]
    if other:
        out["tool_calls"] = other
    return out


def parse_answer_text(text: str) -> Answer | None:
    """A final answer given as JSON text, optionally fenced or surrounded by prose."""
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidates = [fenced.group(1)] if fenced else []
    candidates.append(text)
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        candidates.append(text[start : end + 1])
    for c in candidates:
        try:
            parsed = parse_answer(json.loads(c))
        except json.JSONDecodeError:
            continue
        if parsed:
            return parsed
    return None


async def run_conversation(
    client: ModelClient,
    *,
    system_blocks: list[str],
    question: str,
    tools: Tools | None,
    call_limit: int,
    final_mode: str = "tool",
    clock: Callable[[], float] = time.monotonic,
) -> ConversationResult:
    """Run one question to a final answer or a missing reason. `tools` None is an arm
    with no retrieval tool (A0, A1): its one turn offers only the final-answer channel."""
    if final_mode not in FINAL_MODES:
        raise ValueError(f"final_mode must be one of {FINAL_MODES}, not {final_mode!r}")
    started = clock()
    messages: list = [client.user_message(question)]
    usage = Usage()
    turn_usage: list[Usage] = []
    model_ids: list[str] = []
    log: list[dict] = []
    calls = 0
    final = False
    turns = 0
    last = None  # the latest turn, for ending evidence if the next model call fails

    def done(
        answer: Answer | None,
        reason: str | None,
        ending: dict | None = None,
        final_text: str | None = None,
    ) -> ConversationResult:
        return ConversationResult(
            answer,
            reason,
            log,
            usage,
            model_ids,
            turns,
            clock() - started,
            final,
            turn_usage,
            ending,
            final_text,
        )

    structured = final_mode == "structured"
    while True:
        answer_tools = [] if structured else [SUBMIT_ANSWER]
        offered = answer_tools if tools is None or final else tools.specs + answer_tools
        try:
            turn = await client.turn(system_blocks, messages, offered, structured)
        except ModelError as exc:
            # the previous turn's text is kept: a figure it states is still an answer leak
            ending = (
                ending_evidence(last, error=f"the next model call failed: {exc.reason}")
                if last is not None
                else None
            )
            return done(None, exc.reason, ending)
        last = turn
        turns += 1
        usage.add(turn.usage)
        turn_usage.append(turn.usage)
        if turn.model_id not in model_ids:
            model_ids.append(turn.model_id)
        if turn.digest and turn.digest not in model_ids:
            model_ids.append(turn.digest)

        if turn.stop_reason == "refusal":
            # Never answered by another model: no fallback is configured (D4).
            return done(None, "refusal", ending_evidence(turn))

        # under structured output, submit_answer wasn't offered: never the answer
        submits = [c for c in turn.tool_calls if c.name == SUBMIT_ANSWER.name and not structured]
        if submits:
            # the first valid call is the answer; with none valid, the first malformed one
            # is the evidence and the others are kept beside it
            chosen = next((c for c in submits if parse_answer(c.input)), None)
            if chosen is not None:
                # every other call in the turn is recorded, not run and not counted (D8)
                for c in turn.tool_calls:
                    if c is not chosen:
                        log.append({"name": c.name, "input": c.input, "skipped": "answered"})
                answer = parse_answer(chosen.input)
                return done(answer, None, final_text=turn.text.strip() or None)
            return done(None, "unparseable", ending_evidence(turn, submits[0]))

        tool_calls = [c for c in turn.tool_calls if c not in submits]
        if tool_calls and tools is None:
            # A0 and A1 offer no retrieval tool: nothing runs, and their one turn is over
            names = ", ".join(c.name for c in tool_calls)
            error = f"called a tool that wasn't offered: {names}"
            return done(None, "unparseable", ending_evidence(turn, error=error))
        if not tool_calls:
            if final and not turn.text.strip():
                return done(None, "call_limit", ending_evidence(turn, error="no final answer"))
            if turn.stop_reason == "max_tokens":
                return done(
                    None, "unparseable", ending_evidence(turn, error="the reply hit max_tokens")
                )
            answer = parse_answer_text(turn.text)
            if answer:
                return done(answer, None)
            return done(
                None,
                "call_limit" if final else "unparseable",
                ending_evidence(turn, error="no JSON answer object in the text"),
            )

        if final:
            # Retrieval tools were not offered in the final turn; no answer came.
            error = "called a tool in the final turn instead of answering"
            return done(None, "call_limit", ending_evidence(turn, error=error))

        results: list[tuple[ToolCall, str, bool]] = []
        for call in tool_calls:
            if calls >= call_limit:
                results.append((call, LIMIT_ERROR, True))
                log.append({"name": call.name, "input": call.input, "skipped": "limit"})
                continue
            calls += 1
            try:
                outcome = await tools.call(call.name, call.input)
            except Exception as exc:
                reason = transient_reason(exc)
                if reason is None:
                    raise  # a bug, not a passing failure: fail the run
                # keep the usage, turns and tool calls so far; the spend is real
                log.append({"name": call.name, "input": call.input, "error": type(exc).__name__})
                # the turn's text is kept: a figure it states is still an answer leak
                error = f"{call.name} failed: {type(exc).__name__}"
                return done(None, reason, ending_evidence(turn, error=error))
            results.append((call, outcome.text, outcome.is_error))
            log.append(
                {
                    "name": call.name,
                    "input": call.input,
                    "is_error": outcome.is_error,
                    "text": outcome.text,
                    **outcome.record,
                }
            )
        messages.append(turn.assistant_message)
        messages.extend(client.tool_results(results))
        if calls >= call_limit:
            final = True
