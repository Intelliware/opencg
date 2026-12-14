"""The community detection job (design D3, D4).

One run per tenant at a time (session advisory lock on one dedicated
connection, released in `finally`). Lock, reads and writes stay on the event
loop; only Louvain runs in a worker thread, over plain Python data.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from opencg_shared.config import CommunitiesCfg
from opencg_shared.metrics import observe_stage, record_community_run

from opencg_ingestion.communities.detect import detect
from opencg_ingestion.communities.graph_input import read_graph_input
from opencg_ingestion.communities.ids import match_ids

log = logging.getLogger(__name__)

ALGORITHM = "louvain"
STAGE = "graph_communities"

# Called after a run's members are written and before it becomes current
# (summaries, design D7). Receives the run ID and {community_id: member ids}.
# It must not raise; a failure there never changes the run's status.
AfterMembers = Callable[[Any, str, dict[str, frozenset[str]]], Awaitable[None]]


@dataclass(frozen=True)
class RunResult:
    outcome: str  # succeeded | skipped | failed | locked
    run_id: str | None = None
    community_count: int = 0
    error: str | None = None


def lock_key(tenant: str) -> int:
    """A signed 64-bit advisory lock key derived from the tenant."""
    digest = hashlib.sha256(f"opencg.communities:{tenant}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


def _parameters(ccfg: CommunitiesCfg) -> dict[str, Any]:
    return {
        "resolution": ccfg.resolution,
        "seed": ccfg.seed,
        "min_size": ccfg.min_size,
        "max_members": ccfg.max_members,
    }


async def _previous_communities(conn: Any, tenant: str) -> dict[str, frozenset[str]]:
    rows = await conn.fetch(
        """
        SELECT m.community_id::text AS community_id, m.concept_id::text AS concept_id
        FROM opencg.community_member m
        JOIN opencg.community_run r ON r.run_id = m.run_id
        WHERE r.tenant = $1 AND r.is_current
        """,
        tenant,
    )
    grouped: dict[str, set[str]] = {}
    for row in rows:
        grouped.setdefault(row["community_id"], set()).add(row["concept_id"])
    return {k: frozenset(v) for k, v in grouped.items()}


async def run_job(
    conn: Any,
    ccfg: CommunitiesCfg,
    *,
    tenant: str,
    trigger: str,
    force: bool = False,
    after_members: AfterMembers | None = None,
) -> RunResult:
    """Run detection once on `conn` (a connection nobody else is using)."""
    if not await conn.fetchval("SELECT pg_try_advisory_lock($1)", lock_key(tenant)):
        log.info("community detection already running for tenant %s; skipping", tenant)
        return RunResult("locked")
    run_id = str(uuid.uuid4())
    started = time.monotonic()
    try:
        return await _run_locked(conn, ccfg, tenant, trigger, force, run_id, after_members, started)
    except asyncio.CancelledError:
        # Shutdown mid-run: mark the run failed so no 'running' row is left behind.
        with contextlib.suppress(Exception):
            await asyncio.shield(_finish(conn, run_id, status="failed", error="cancelled"))
        record_community_run(tenant, "failed")
        raise
    except Exception as exc:  # the run records its error; current assignments stay
        log.exception("community detection failed")
        await _finish(conn, run_id, status="failed", error=f"{type(exc).__name__}: {exc}"[:500])
        record_community_run(tenant, "failed")
        return RunResult("failed", run_id=run_id, error=str(exc))
    finally:
        observe_stage(STAGE, time.monotonic() - started)
        await conn.fetchval("SELECT pg_advisory_unlock($1)", lock_key(tenant))


async def _finish(conn: Any, run_id: str, **fields: Any) -> None:
    cols = list(fields)
    sets = ", ".join(f"{c} = ${i + 2}" for i, c in enumerate(cols))
    await conn.execute(
        f"UPDATE opencg.community_run SET {sets}, finished_at = now() WHERE run_id = $1",
        run_id,
        *(fields[c] for c in cols),
    )


async def _run_locked(
    conn: Any,
    ccfg: CommunitiesCfg,
    tenant: str,
    trigger: str,
    force: bool,
    run_id: str,
    after_members: AfterMembers | None,
    started: float,
) -> RunResult:
    await conn.execute(
        """
        INSERT INTO opencg.community_run (run_id, tenant, status, trigger, algorithm, parameters)
        VALUES ($1, $2, 'running', $3, $4, $5::jsonb)
        """,
        run_id,
        tenant,
        trigger,
        ALGORITHM,
        json.dumps(_parameters(ccfg)),
    )
    graph = await read_graph_input(conn, tenant)
    last = await conn.fetchval(
        """
        SELECT fingerprint FROM opencg.community_run
        WHERE tenant = $1 AND status = 'succeeded' AND is_current
        """,
        tenant,
    )
    if last == graph.fingerprint and not force:
        await _finish(conn, run_id, status="skipped", fingerprint=graph.fingerprint)
        record_community_run(tenant, "skipped")
        return RunResult("skipped", run_id=run_id)

    communities, modularity = await asyncio.to_thread(
        detect,
        graph.concepts,
        graph.edges,
        resolution=ccfg.resolution,
        seed=ccfg.seed,
        min_size=ccfg.min_size,
        max_members=ccfg.max_members,
    )
    previous = await _previous_communities(conn, tenant)
    ids = match_ids(communities, previous)
    by_id = dict(zip(ids, communities, strict=True))

    async with conn.transaction():
        await conn.executemany(
            "INSERT INTO opencg.community (run_id, community_id, tenant, size) "
            "VALUES ($1, $2, $3, $4)",
            [(run_id, cid, tenant, len(m)) for cid, m in by_id.items()],
        )
        await conn.executemany(
            "INSERT INTO opencg.community_member (run_id, community_id, concept_id) "
            "VALUES ($1, $2, $3)",
            [(run_id, cid, concept) for cid, m in by_id.items() for concept in sorted(m)],
        )
    if after_members is not None:
        try:
            await after_members(conn, run_id, by_id)
        except Exception:  # a summary failure never changes the run's status
            log.exception("community summaries failed; the run carries on")

    async with conn.transaction():
        await conn.execute(
            "UPDATE opencg.community_run SET is_current = false WHERE tenant = $1 AND is_current",
            tenant,
        )
        await conn.execute(
            """
            UPDATE opencg.community_run
            SET status = 'succeeded', is_current = true, fingerprint = $2, concept_count = $3,
                edge_count = $4, community_count = $5, modularity = $6, finished_at = now()
            WHERE run_id = $1
            """,
            run_id,
            graph.fingerprint,
            len(graph.concepts),
            len(graph.edges),
            len(by_id),
            modularity,
        )
        # Keep the current run and the one before it (design D4).
        await conn.execute(
            """
            DELETE FROM opencg.community_run
            WHERE tenant = $1 AND status <> 'running' AND run_id NOT IN (
              SELECT run_id FROM opencg.community_run
              WHERE tenant = $1 AND status = 'succeeded'
              ORDER BY started_at DESC LIMIT 2
            )
            """,
            tenant,
        )
    record_community_run(tenant, "succeeded")
    log.info(
        "community detection finished",
        extra={"run_id": run_id, "communities": len(by_id), "seconds": time.monotonic() - started},
    )
    return RunResult("succeeded", run_id=run_id, community_count=len(by_id))


async def schedule_loop(
    ccfg: CommunitiesCfg,
    run_once: Callable[[], Awaitable[RunResult]],
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Run `run_once` every `every_minutes`, first run one interval after start-up.

    Returns at once when disabled or the interval is 0. Cancelled on shutdown.
    """
    if not ccfg.enabled or ccfg.every_minutes <= 0:
        return
    while True:
        await sleep(ccfg.every_minutes * 60)
        try:
            await run_once()
        except Exception:  # one bad run never stops the schedule
            log.exception("scheduled community detection raised")


@contextlib.asynccontextmanager
async def _summary_hook(cfg: Any):
    """The summaries hook (None when off or no chat endpoint); closes the chat client after."""
    ccfg = cfg.graph.communities
    endpoint = cfg.endpoint_for("chat") if ccfg.summaries.enabled else None
    if endpoint is None:
        yield None
        return
    from opencg_pipeline.registry import build_chat

    from opencg_ingestion.communities.summaries import make_after_members

    chat = build_chat(endpoint)
    try:
        yield make_after_members(ccfg, chat, cfg.tenant)
    finally:
        await chat.close()


async def run_on_pool(pool: Any, cfg: Any, *, trigger: str, force: bool = False) -> RunResult:
    """One run on a connection acquired from `pool`; the lock never outlives it."""
    async with _summary_hook(cfg) as hook, pool.acquire() as conn:
        return await run_job(
            conn,
            cfg.graph.communities,
            tenant=cfg.tenant,
            trigger=trigger,
            force=force,
            after_members=hook,
        )


async def run_on_url(url: str, cfg: Any, *, trigger: str, force: bool = False) -> RunResult:
    """One run on a direct connection (the CLI)."""
    import asyncpg

    conn = await asyncpg.connect(url)
    try:
        async with _summary_hook(cfg) as hook:
            return await run_job(
                conn,
                cfg.graph.communities,
                tenant=cfg.tenant,
                trigger=trigger,
                force=force,
                after_members=hook,
            )
    finally:
        await conn.close()
