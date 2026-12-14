"""Optional model-written community summaries (design D7).

Written after a run's members and before it becomes current, keyed by `run_id`,
so a summary only ever describes the membership it was written for. Every
current source entity of every prompt member (owner-set text included) and every
current evidence entity of every edge line in the prompt is recorded with its
hash and classification; the pipeline gates reads on them.

Best-effort like the graph extractor: an error or empty answer logs, counts
`outcome="error"`, leaves no summary for that community and carries on. Every
model call is token-accounted under the stage `graph_community_summary`.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from opencg_shared.config import CommunitiesCfg
from opencg_shared.metrics import record_community_summary, record_stage_tokens
from opentelemetry import trace

log = logging.getLogger(__name__)
tracer = trace.get_tracer(__name__)

STAGE = "graph_community_summary"
PROMPT_VERSION = "community-summary-v1"
MAX_WORDS = 80
TIMEOUT_SECONDS = 60.0

SYSTEM_PROMPT = (
    "You describe a group of related concepts from a knowledge graph. Write at most "
    f"{MAX_WORDS} words saying what the group is about. Use only the facts given. "
    "Do not invent names, details or relationships."
)

_CONCEPTS_SQL = """
SELECT concept_id::text AS concept_id, name, description, owner_name, owner_description
FROM opencg.concept
WHERE tenant = $1 AND concept_id = ANY($2::uuid[])
"""

# Current sources only: the recorded hash and classification still match the entity.
_SOURCES_SQL = """
SELECT cs.concept_id::text AS concept_id, cs.entity_id::text AS entity_id,
       cs.name, cs.description, cs.last_seen_at,
       en.content_hash AS content_hash, COALESCE(en.classification, '') AS classification
FROM opencg.concept_source cs
JOIN opencg.entity en ON en.entity_id = cs.entity_id
WHERE cs.tenant = $1 AND cs.concept_id = ANY($2::uuid[])
  AND cs.entity_content_hash IS NOT NULL
  AND cs.entity_content_hash = en.content_hash
  AND cs.entity_classification IS NOT DISTINCT FROM en.classification
"""

_EDGES_SQL = """
SELECT ed.edge_id::text AS edge_id, ed.type AS type,
       ed.from_concept_id::text AS a, ed.to_concept_id::text AS b,
       ev.entity_id::text AS entity_id, en.content_hash AS content_hash,
       COALESCE(en.classification, '') AS classification
FROM opencg.relationship_edge ed
JOIN opencg.relationship_evidence ev ON ev.edge_id = ed.edge_id
JOIN opencg.entity en ON en.entity_id = ev.entity_id
WHERE ed.tenant = $1 AND ed.state = 'confirmed' AND ed.tombstoned_at IS NULL
  AND ed.from_concept_id = ANY($2::uuid[]) AND ed.to_concept_id = ANY($2::uuid[])
  AND ev.entity_content_hash IS NOT NULL
  AND ev.entity_content_hash = en.content_hash
  AND ev.entity_classification IS NOT DISTINCT FROM en.classification
"""

_PREVIOUS_SQL = """
SELECT s.community_id::text AS community_id, s.run_id::text AS run_id, s.summary,
       s.input_fingerprint, s.source_count, s.model, s.provider, s.prompt_version
FROM opencg.community_summary s
JOIN opencg.community_run r ON r.run_id = s.run_id
WHERE r.tenant = $1 AND r.is_current AND s.community_id = ANY($2::uuid[])
"""


@dataclass(frozen=True)
class Prompt:
    user: str
    fingerprint: str
    sources: tuple[tuple[str, str, str], ...]  # (entity_id, content_hash, classification), sorted


async def build_prompt(
    conn: Any, tenant: str, members: frozenset[str], *, max_members: int
) -> Prompt | None:
    """The prompt for one community, or None when nothing could be recorded as a source."""
    ids = sorted(members)
    concepts = {r["concept_id"]: r for r in await conn.fetch(_CONCEPTS_SQL, tenant, ids)}
    by_concept: dict[str, list[Any]] = {}
    for r in await conn.fetch(_SOURCES_SQL, tenant, ids):
        by_concept.setdefault(r["concept_id"], []).append(r)
    edge_rows = list(await conn.fetch(_EDGES_SQL, tenant, ids))

    degree = {m: 0 for m in ids}
    for e in {r["edge_id"]: r for r in edge_rows}.values():
        degree[e["a"]] = degree.get(e["a"], 0) + 1
        degree[e["b"]] = degree.get(e["b"], 0) + 1
    prompt_ids = sorted((m for m in ids if m in concepts), key=lambda m: (-degree[m], m))
    prompt_ids = sorted(prompt_ids[:max_members])
    in_prompt = set(prompt_ids)
    if any(not by_concept.get(m) for m in prompt_ids):
        # A member with no current source would be named from the stored merged name, which
        # carries no recorded source (and so no classification gate).
        return None

    names: dict[str, tuple[str, str]] = {}
    for m in prompt_ids:
        c = concepts[m]
        name, description = c["owner_name"], c["owner_description"]
        if not name or not description:
            latest = sorted(
                by_concept.get(m, []), key=lambda r: (r["last_seen_at"], r["entity_id"])
            )
            for r in reversed(latest):
                if not name and r["name"]:
                    name = r["name"]
                if not description and r["description"]:
                    description = r["description"]
        names[m] = (name or c["name"], description or "")

    lines = ["Concepts:"]
    for m in prompt_ids:
        name, description = names[m]
        lines.append(f"- {name}: {description}" if description else f"- {name}")

    edge_lines: dict[str, str] = {}
    sources: set[tuple[str, str, str]] = set()
    for m in prompt_ids:
        for r in by_concept.get(m, []):
            sources.add((r["entity_id"], r["content_hash"], r["classification"]))
    for r in sorted(edge_rows, key=lambda r: (r["edge_id"], r["entity_id"])):
        if r["a"] not in in_prompt or r["b"] not in in_prompt:
            continue
        edge_lines[r["edge_id"]] = f"- {names[r['a']][0]} {r['type']} {names[r['b']][0]}"
        sources.add((r["entity_id"], r["content_hash"], r["classification"]))
    if edge_lines:
        lines.append("Relationships:")
        lines.extend(sorted(edge_lines.values()))
    if not sources:
        return None

    user = "\n".join(lines)
    ordered = tuple(sorted(sources))
    h = hashlib.sha256()
    h.update(PROMPT_VERSION.encode())
    for m in prompt_ids:
        h.update(f"m:{m}\n".encode())
    h.update(user.encode())
    for s in ordered:
        h.update(("s:" + "|".join(s) + "\n").encode())
    return Prompt(user, h.hexdigest(), ordered)


def _clip(text: str) -> str:
    return " ".join(text.split()[:MAX_WORDS])


async def _insert(
    conn: Any,
    *,
    run_id: str,
    community_id: str,
    tenant: str,
    summary: str,
    fingerprint: str,
    sources: tuple[tuple[str, str, str], ...],
    model: str,
    provider: str,
) -> None:
    async with conn.transaction():
        await conn.execute(
            """
            INSERT INTO opencg.community_summary
              (run_id, community_id, tenant, summary, input_fingerprint, source_count,
               model, provider, prompt_version)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
            """,
            run_id,
            community_id,
            tenant,
            summary,
            fingerprint,
            len(sources),
            model,
            provider,
            PROMPT_VERSION,
        )
        await conn.executemany(
            """
            INSERT INTO opencg.community_summary_source
              (run_id, community_id, entity_id, entity_content_hash, entity_classification)
            VALUES ($1, $2, $3, $4, $5)
            """,
            [(run_id, community_id, e, h, c) for e, h, c in sources],
        )


async def _reuse(conn: Any, run_id: str, community_id: str, tenant: str, prev: Any) -> None:
    async with conn.transaction():
        await conn.execute(
            """
            INSERT INTO opencg.community_summary
              (run_id, community_id, tenant, summary, input_fingerprint, source_count,
               model, provider, prompt_version)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
            """,
            run_id,
            community_id,
            tenant,
            prev["summary"],
            prev["input_fingerprint"],
            prev["source_count"],
            prev["model"],
            prev["provider"],
            prev["prompt_version"],
        )
        await conn.execute(
            """
            INSERT INTO opencg.community_summary_source
              (run_id, community_id, entity_id, entity_content_hash, entity_classification)
            SELECT $1, community_id, entity_id, entity_content_hash, entity_classification
            FROM opencg.community_summary_source
            WHERE run_id = $2 AND community_id = $3
            """,
            run_id,
            prev["run_id"],
            community_id,
        )


async def _generate(chat: Any, tenant: str, community_id: str, prompt: Prompt) -> str | None:
    with tracer.start_as_current_span("ingestion.community_summary") as span:
        span.set_attribute("opencg.community_id", community_id)
        span.set_attribute("gen_ai.request.model", getattr(chat, "model", "unknown"))
        result = await asyncio.wait_for(
            chat.chat(system=SYSTEM_PROMPT, user=prompt.user), timeout=TIMEOUT_SECONDS
        )
        span.set_attribute("gen_ai.usage.input_tokens", result.tokens_in)
        span.set_attribute("gen_ai.usage.output_tokens", result.tokens_out)
        record_stage_tokens(
            stage=STAGE,
            tenant=tenant,
            model=result.model,
            provider=result.provider,
            tokens_in=result.tokens_in,
            tokens_out=result.tokens_out,
        )
        text = _clip((result.content or "").strip())
        return text or None


async def write_summaries(
    conn: Any,
    ccfg: CommunitiesCfg,
    chat: Any,
    *,
    tenant: str,
    run_id: str,
    communities: dict[str, frozenset[str]],
) -> None:
    """Summarise up to `max_per_run` communities, largest first. Never raises per community."""
    scfg = ccfg.summaries
    ranked = sorted(communities, key=lambda c: (-len(communities[c]), c))
    chosen, over_budget = ranked[: scfg.max_per_run], ranked[scfg.max_per_run :]
    record_community_summary(tenant, "skipped", len(over_budget))
    if not chosen:
        return
    previous = {
        r["community_id"]: r for r in await conn.fetch(_PREVIOUS_SQL, tenant, sorted(chosen))
    }
    for cid in chosen:
        try:
            prompt = await build_prompt(
                conn, tenant, communities[cid], max_members=scfg.max_members_in_prompt
            )
            if prompt is None:
                record_community_summary(tenant, "skipped")
                continue
            prev = previous.get(cid)
            if (
                prev is not None
                and prev["input_fingerprint"] == prompt.fingerprint
                and prev["prompt_version"] == PROMPT_VERSION
                and prev["source_count"] == len(prompt.sources)
            ):
                await _reuse(conn, run_id, cid, tenant, prev)
                record_community_summary(tenant, "reused")
                continue
            text = await _generate(chat, tenant, cid, prompt)
            if text is None:
                log.warning("empty community summary", extra={"community_id": cid})
                record_community_summary(tenant, "error")
                continue
            await _insert(
                conn,
                run_id=run_id,
                community_id=cid,
                tenant=tenant,
                summary=text,
                fingerprint=prompt.fingerprint,
                sources=prompt.sources,
                model=getattr(chat, "model", "unknown"),
                provider=getattr(chat, "provider", "unknown"),
            )
            record_community_summary(tenant, "generated")
        except Exception:  # best-effort: log, count, continue
            log.exception("community summary failed", extra={"community_id": cid})
            record_community_summary(tenant, "error")


def make_after_members(
    ccfg: CommunitiesCfg, chat: Any, tenant: str
) -> Callable[[Any, str, dict[str, frozenset[str]]], Awaitable[None]]:
    """The `after_members` hook for `run_job`; a no-op unless summaries are enabled."""

    async def hook(conn: Any, run_id: str, communities: dict[str, frozenset[str]]) -> None:
        if not ccfg.summaries.enabled or chat is None:
            return
        await write_summaries(
            conn, ccfg, chat, tenant=tenant, run_id=run_id, communities=communities
        )

    return hook
