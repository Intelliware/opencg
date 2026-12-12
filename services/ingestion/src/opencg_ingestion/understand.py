"""A model-written understanding of a document (add-document-understanding).

One chat call per parent document asks `providers.chat` for at most 100 words
saying what the document is, what it covers, who it is for and what it relies
on (design D2). The reply is cut to the word limit in code (D3), so the limit
holds whatever the model does.

Best-effort like the graph extractor (D5): a timeout, provider error or bad
reply increments `opencg_understanding_errors_total{reason}`, logs a warning
naming the source URI and returns `None`. It never raises to the caller.
Every call is token-accounted under the stage `understand`.

Both the ingest hook (`pipeline_runner.py`) and the backfill
(`backfill_understanding.py`) call `understand_document()`.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from opencg_shared.config import UnderstandingCfg
from opencg_shared.metrics import STAGE_LATENCY, UNDERSTANDING_ERRORS, record_stage_tokens
from opencg_shared.otel import current_correlation_id
from opentelemetry import trace

from opencg_ingestion.markdown import front_matter

log = logging.getLogger(__name__)
tracer = trace.get_tracer(__name__)

STAGE = "understand"
PROMPT_VERSION = "understanding-v1"
CHARS_PER_TOKEN = 4  # the providers module's fallback estimate
MIN_WORDS = 10
MIN_SENTENCE_CUT_WORDS = 60
ELLIPSIS = "…"
# Front-matter fields the prompt carries, when present (D2). `owner` is the
# entity's own column, parsed from the same front matter.
PROMPT_FIELDS = ("doc_type", "owner", "version", "effective")

SYSTEM_PROMPT = (
    "You read one document and say what a reader takes from it. Reply with ONLY a "
    'JSON object {"understanding": "<text>"}. The text is plain prose, one '
    "paragraph, at most {max_words} words, with no lists, headings or line breaks. "
    "Say, in this order: (1) what kind of document it is and its purpose; (2) what "
    "it covers, naming the main rules, steps, figures or decisions without quoting "
    "them at length; (3) who it is for; (4) which other documents, systems or "
    "policies it relies on, by name. Use only what the document says."
)

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {"understanding": {"type": "string"}},
    "required": ["understanding"],
}

_WS = re.compile(r"\s+")
_SENTENCE_END = re.compile("[.!?][\"')\\]\u201d\u2019]*$")


@dataclass(frozen=True)
class Understanding:
    text: str
    meta: dict[str, Any]


@dataclass(frozen=True)
class Outcome:
    """One attempt: the understanding, or the failure reason; tokens whenever the model replied."""

    understanding: Understanding | None = None
    reason: str | None = None  # timeout, provider or parse
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float | None = None  # None: unpriced, or no reply


def text_hash(text: str) -> str:
    """SHA-256 of the understanding text: what a rating is tied to (D6)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def body_without_front_matter(body: str) -> str:
    _, offset = front_matter(body or "")
    return (body or "")[offset:].strip()


def build_user_message(
    *,
    title: str | None,
    body: str,
    fields: dict[str, Any] | None,
    max_input_tokens: int,
) -> tuple[str, bool]:
    """(user message, input_truncated): the title, chosen front-matter fields, the body."""
    lines = [f"Title: {title}"] if title else []
    for key in PROMPT_FIELDS:
        value = (fields or {}).get(key)
        if value in (None, "", []):
            continue
        if isinstance(value, list):
            value = ", ".join(str(v) for v in value)
        lines.append(f"{key}: {value}")
    text = body_without_front_matter(body)
    max_chars = max_input_tokens * CHARS_PER_TOKEN
    truncated = len(text) > max_chars
    if truncated:
        text = text[:max_chars]
    header = "\n".join(lines)
    return (f"{header}\n\n{text}" if header else text), truncated


def estimate_input_tokens(body: str, max_input_tokens: int) -> int:
    """The dry run's estimate: the body (capped) plus the system prompt, at 4 chars a token."""
    body_tokens = min(len(body_without_front_matter(body)) // CHARS_PER_TOKEN, max_input_tokens)
    return body_tokens + len(SYSTEM_PROMPT) // CHARS_PER_TOKEN


def limit_words(text: str, max_words: int) -> tuple[str, bool]:
    """(text, clipped): cut to `max_words` words (D3).

    Over the limit, cut at the last sentence end at or before word `max_words`
    when that keeps at least 60 words (or `max_words`, if lower); otherwise cut
    at word `max_words` and add an ellipsis.
    """
    words = _WS.sub(" ", text).strip().split(" ")
    if len(words) <= max_words:
        return " ".join(words), False
    floor = min(MIN_SENTENCE_CUT_WORDS, max_words)
    for end in range(max_words, floor - 1, -1):
        if _SENTENCE_END.search(words[end - 1]):
            return " ".join(words[:end]), True
    return " ".join(words[:max_words]).rstrip(",;:") + ELLIPSIS, True


def parse_reply(raw: str, max_words: int) -> tuple[str, bool] | None:
    """(text, clipped), or None when the reply isn't usable (a parse failure)."""
    s = (raw or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s)
        s = re.sub(r"\s*```\s*$", "", s)
    first, last = s.find("{"), s.rfind("}")
    if first == -1 or last <= first:
        return None
    try:
        data = json.loads(s[first : last + 1])
    except json.JSONDecodeError:
        return None
    value = data.get("understanding") if isinstance(data, dict) else None
    if not isinstance(value, str):
        return None
    text, clipped = limit_words(value, max_words)
    if len(text.split()) < MIN_WORDS:
        return None
    return text, clipped


def is_current(meta: Any, *, content_hash: str, model: str) -> bool:
    """The skip rule (D4): the stored understanding was written for this content, model and prompt."""
    if isinstance(meta, str):
        try:
            meta = json.loads(meta)
        except json.JSONDecodeError:
            return False
    if not isinstance(meta, dict):
        return False
    return (
        meta.get("understanding_hash") is not None
        and meta.get("content_hash") == content_hash
        and meta.get("model") == model
        and meta.get("prompt_version") == PROMPT_VERSION
    )


def _fail(span: trace.Span, reason: str, source_uri: str, detail: object) -> None:
    UNDERSTANDING_ERRORS.labels(reason=reason).inc()
    span.set_attribute("error.reason", reason)
    log.warning("understanding failed (%s) for %s: %s", reason, source_uri, detail)


async def understand_document(
    *,
    chat: Any,
    understanding_cfg: UnderstandingCfg,
    tenant: str,
    entity_id: str,
    source_uri: str,
    title: str | None,
    body: str,
    content_hash: str,
    fields: dict[str, Any] | None = None,
) -> Outcome:
    """The understanding, or a counted failure with its reason.

    Never raises: every failure is counted, logged and returned as its reason
    (`timeout`, `provider` or `parse`). A parse failure still spent tokens, and
    the outcome carries them.
    """
    user, truncated = build_user_message(
        title=title, body=body, fields=fields, max_input_tokens=understanding_cfg.max_input_tokens
    )
    system = SYSTEM_PROMPT.replace("{max_words}", str(understanding_cfg.max_words))
    started = time.perf_counter()
    with tracer.start_as_current_span("ingestion.understand") as span:
        correlation_id = current_correlation_id()
        if correlation_id:
            span.set_attribute("correlation_id", correlation_id)
        span.set_attribute("stage", STAGE)
        span.set_attribute("tenant", tenant)
        span.set_attribute("entity_id", entity_id)
        span.set_attribute("model", chat.model)
        span.set_attribute("provider", chat.provider)
        span.set_attribute("prompt_version", PROMPT_VERSION)
        span.set_attribute("input_truncated", truncated)
        try:
            result = await asyncio.wait_for(
                chat.chat(system=system, user=user, response_schema=RESPONSE_SCHEMA),
                timeout=understanding_cfg.timeout_seconds,
            )
        except TimeoutError:
            _fail(
                span, "timeout", source_uri, f"no reply in {understanding_cfg.timeout_seconds:.0f}s"
            )
            return Outcome(reason="timeout")
        except Exception as exc:  # best-effort: never fail the ingest
            _fail(span, "provider", source_uri, exc)
            return Outcome(reason="provider")

        latency_seconds = time.perf_counter() - started
        STAGE_LATENCY.labels(stage=STAGE).observe(latency_seconds)
        cost = record_stage_tokens(
            stage=STAGE,
            tenant=tenant,
            model=result.model,
            provider=result.provider,
            tokens_in=result.tokens_in,
            tokens_out=result.tokens_out,
        )
        span.set_attribute("model", result.model)
        span.set_attribute("provider", result.provider)
        span.set_attribute("tokens_in", result.tokens_in)
        span.set_attribute("tokens_out", result.tokens_out)
        span.set_attribute("latency_ms", latency_seconds * 1000)
        span.set_attribute("cost_usd", cost if cost is not None else -1.0)
        span.set_attribute("cost_priced", cost is not None)

        usage = {"tokens_in": result.tokens_in, "tokens_out": result.tokens_out, "cost_usd": cost}
        parsed = parse_reply(result.content, understanding_cfg.max_words)
        if parsed is None:
            _fail(span, "parse", source_uri, f"unusable reply ({len(result.content)} chars)")
            return Outcome(reason="parse", **usage)
        text, clipped = parsed
        span.set_attribute("clipped", clipped)
        meta = {
            "model": result.model,
            "provider": result.provider,
            "prompt_version": PROMPT_VERSION,
            "content_hash": content_hash,
            "understanding_hash": text_hash(text),
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "tokens_in": result.tokens_in,
            "tokens_out": result.tokens_out,
            "input_truncated": truncated,
            "clipped": clipped,
        }
        return Outcome(understanding=Understanding(text=text, meta=meta), **usage)
