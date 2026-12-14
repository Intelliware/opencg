"""Cross-chunk relationship inference for one document (add-background-enrichment, D7).

The per-chunk extractor never sees two chunks at once. This module asks the chat
model for relations between concepts that earlier extraction already found in
*different* chunks of one document. It creates no concepts: the model may only
name concepts from the list it is given.

Model errors are not swallowed here; the caller (a stream consumer or the
scheduled loop) decides how to record them.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, field

from opencg_shared.metrics import STAGE_LATENCY, record_stage_tokens
from opencg_shared.otel import current_correlation_id
from opentelemetry import trace

from opencg_pipeline.graph.extract import _normalize, parse_response
from opencg_pipeline.providers import ChatProvider

log = logging.getLogger(__name__)
tracer = trace.get_tracer(__name__)

STAGE = "relationship_inference"
# Bumped when the prompt or filter changes; the job's version in job-state.
PROMPT_VERSION = "relationship-inference/v1"

_RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "relations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "from": {"type": "string"},
                    "relation": {"type": "string"},
                    "to": {"type": "string"},
                    "evidence_span": {"type": "string"},
                    "confidence": {"type": "number"},
                },
                "required": ["from", "relation", "to", "confidence"],
            },
        }
    },
    "required": ["relations"],
}


@dataclass(frozen=True)
class DocConcept:
    concept_id: str
    name: str
    description: str | None
    chunk_ids: tuple[str, ...]  # chunks of this document that mention it
    snippet: str = ""


@dataclass(frozen=True)
class InferredRelation:
    from_concept_id: str
    to_concept_id: str
    relation: str
    confidence: float
    evidence_span: str | None
    chunk_ids: tuple[str, ...] = field(default=())  # one chunk of each end


def build_prompt(
    title: str, concepts: Sequence[DocConcept], vocabulary: list[str]
) -> tuple[str, str]:
    vocab_str = ", ".join(sorted(vocabulary))
    system = (
        "You connect concepts found in different sections of one document. "
        'Produce ONLY a JSON object {"relations": [{"from","relation","to",'
        '"evidence_span"?,"confidence"}]}. "from" and "to" MUST be names copied '
        "exactly from the concept list; never invent a concept. Relate concepts "
        "only when the document clearly supports it. `confidence` is in [0,1]. "
        f"Use relation names from this vocabulary only: {vocab_str}. Output JSON only."
    )
    lines = [f"Document: {title}", "Concepts:"]
    for c in concepts:
        line = f"- {c.name}"
        if c.description:
            line += f": {c.description}"
        if c.snippet:
            line += f' (context: "{c.snippet}")'
        lines.append(line)
    return system, "\n".join(lines)


def filter_relations(
    raw: Sequence,
    concepts: Sequence[DocConcept],
    *,
    vocabulary: Sequence[str],
    min_confidence: float,
) -> list[InferredRelation]:
    """Keep relations between listed concepts from different chunks, in vocabulary."""
    by_name = {_normalize(c.name): c for c in concepts}
    allowed = set(vocabulary)
    kept: list[InferredRelation] = []
    seen: set[tuple[str, str, str]] = set()
    for r in raw:
        a, b = by_name.get(_normalize(r.from_)), by_name.get(_normalize(r.to))
        if a is None or b is None or a.concept_id == b.concept_id:
            continue
        if r.relation not in allowed or float(r.confidence) < min_confidence:
            continue
        pair = next(
            ((x, y) for x in a.chunk_ids for y in b.chunk_ids if x != y),
            None,
        )
        if pair is None:  # every mention is in the same chunk: the extractor's job
            continue
        key = (a.concept_id, r.relation, b.concept_id)
        if key in seen:
            continue
        seen.add(key)
        kept.append(
            InferredRelation(
                a.concept_id, b.concept_id, r.relation, float(r.confidence), r.evidence_span, pair
            )
        )
    return kept


async def infer_for_document(
    *,
    title: str,
    concepts: Sequence[DocConcept],
    vocabulary: list[str],
    chat: ChatProvider,
    tenant: str,
    min_confidence: float,
    timeout_seconds: float,
    entity_id: str | None = None,
) -> list[InferredRelation]:
    """One chat call for one document. Raises on timeout, provider error or bad JSON."""
    system, user = build_prompt(title, concepts, vocabulary)
    started = time.perf_counter()
    with tracer.start_as_current_span("enrichment.relationship_inference") as span:
        correlation_id = current_correlation_id()
        if correlation_id:
            span.set_attribute("correlation_id", correlation_id)
        span.set_attribute("stage", STAGE)
        span.set_attribute("tenant", tenant)
        span.set_attribute("prompt_version", PROMPT_VERSION)
        span.set_attribute("concepts_in_prompt", len(concepts))
        if entity_id:
            span.set_attribute("entity_id", entity_id)
        try:
            result = await asyncio.wait_for(
                chat.chat(system=system, user=user, response_schema=_RESPONSE_SCHEMA),
                timeout=timeout_seconds,
            )
        except TimeoutError:
            span.set_attribute("error.reason", "timeout")
            raise
        STAGE_LATENCY.labels(stage=STAGE).observe(time.perf_counter() - started)
        # Counted before the reply is judged: a rejected reply still cost tokens.
        record_stage_tokens(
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
        parsed = parse_response(result.content)
        if parsed is None:
            span.set_attribute("error.reason", "parse")
            raise ValueError("relationship inference returned invalid JSON")
        return filter_relations(
            parsed.relations, concepts, vocabulary=vocabulary, min_confidence=min_confidence
        )
