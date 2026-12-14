"""Publish ingest events to the enrichment stream (add-background-enrichment, D5).

Best-effort by design: a failure is logged, counted and swallowed, so Valkey
being down never fails or noticeably slows an ingest. A lost event only delays
enrichment; the scheduled job picks the document up from Postgres.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from opencg_shared import openCGConfig
from opencg_shared.metrics import record_enrichment_event
from opencg_shared.types import IngestEvent

log = logging.getLogger("opencg.enrichment.events")

INGEST_STREAM = "opencg:enrichment:ingest-events"
MAXLEN = 100_000
PUBLISH_TIMEOUT_SECONDS = 2.0


class EventPublisher:
    def __init__(self, client: Any, *, stream: str = INGEST_STREAM) -> None:
        self._client = client
        self._stream = stream

    @classmethod
    def from_config(cls, cfg: openCGConfig) -> EventPublisher | None:
        """A publisher on the configured Valkey, or None when enrichment is off."""
        if not cfg.enrichment.enabled or not cfg.valkey.url:
            return None
        import redis.asyncio as redis

        client = redis.from_url(
            cfg.valkey.url,
            decode_responses=True,
            socket_connect_timeout=PUBLISH_TIMEOUT_SECONDS,
            socket_timeout=PUBLISH_TIMEOUT_SECONDS,
        )
        return cls(client)

    async def publish(self, event: IngestEvent) -> bool:
        """Add one event to the stream; False (never an exception) when it fails."""
        try:
            await asyncio.wait_for(
                self._client.xadd(
                    self._stream, event.model_dump(), maxlen=MAXLEN, approximate=True
                ),
                timeout=PUBLISH_TIMEOUT_SECONDS,
            )
        except Exception as exc:
            log.warning(
                "could not publish %s for entity %s: %s",
                event.type,
                event.entity_id,
                type(exc).__name__,
            )
            record_enrichment_event(event.type, "error")
            return False
        record_enrichment_event(event.type, "published")
        return True

    async def close(self) -> None:
        close = getattr(self._client, "aclose", None)
        if close is not None:
            try:
                await close()
            except Exception:
                log.debug("closing the Valkey client failed", exc_info=True)
