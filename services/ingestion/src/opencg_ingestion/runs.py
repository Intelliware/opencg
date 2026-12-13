"""In-memory run history. Capped per tenant, thread-safe via asyncio lock.

Durability across container restarts is explicitly deferred to the
background-enrichment follow-up change (see
openspec/changes/add-admin-vector-and-content/design.md D2).
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Iterator
from datetime import UTC, datetime
from uuid import uuid4

from opencg_shared import IngestionRun, IngestionRunStatus, IngestionRunTrigger


class RunStore:
    def __init__(self, *, cap: int = 100) -> None:
        self._cap = cap
        # One deque per tenant, so a busy tenant cannot evict another's history.
        self._runs: dict[str, deque[IngestionRun]] = {}
        self._lock = asyncio.Lock()

    async def add(
        self,
        *,
        tenant: str,
        connector: str,
        repo: str | None,
        classification: str = "internal",
        requested_by: str | None = None,
        source: str | None = None,
        trigger: IngestionRunTrigger = "manual",
    ) -> IngestionRun:
        run = IngestionRun(
            run_id=str(uuid4()),
            connector=connector,
            repo=repo,
            started_at=datetime.now(tz=UTC),
            status="queued",
            classification=classification,
            requested_by=requested_by,
            source=source,
            trigger=trigger,
        )
        async with self._lock:
            self._runs.setdefault(tenant, deque(maxlen=self._cap)).appendleft(run)
        return run

    async def update(
        self,
        run_id: str,
        *,
        status: IngestionRunStatus | None = None,
        parents: int | None = None,
        chunks: int | None = None,
        tombstoned: int | None = None,
        error: str | None = None,
        embed_errors: int | None = None,
        finished: bool = False,
        kinds_created: int | None = None,
        kinds_reused: int | None = None,
        concepts_kinded: int | None = None,
    ) -> IngestionRun | None:
        async with self._lock:
            for runs in self._runs.values():
                for i, r in enumerate(runs):
                    if r.run_id != run_id:
                        continue
                    # Build a new copy because pydantic models are mutable but
                    # callers might be iterating.
                    updates: dict = {}
                    if status is not None:
                        updates["status"] = status
                    if parents is not None:
                        updates["parents"] = parents
                    if chunks is not None:
                        updates["chunks"] = chunks
                    if tombstoned is not None:
                        updates["tombstoned"] = tombstoned
                    if error is not None:
                        updates["error"] = error
                    if embed_errors is not None:
                        updates["embed_errors"] = embed_errors
                    for key, value in (
                        ("kinds_created", kinds_created),
                        ("kinds_reused", kinds_reused),
                        ("concepts_kinded", concepts_kinded),
                    ):
                        if value is not None:
                            updates[key] = value
                    if finished:
                        updates["finished_at"] = datetime.now(tz=UTC)
                    new = r.model_copy(update=updates)
                    runs[i] = new
                    return new
        return None

    async def list_recent(self, tenant: str) -> list[IngestionRun]:
        async with self._lock:
            return list(self._runs.get(tenant, ()))

    def __len__(self) -> int:
        return sum(len(runs) for runs in self._runs.values())

    def __iter__(self) -> Iterator[IngestionRun]:
        return iter([run for runs in self._runs.values() for run in runs])
