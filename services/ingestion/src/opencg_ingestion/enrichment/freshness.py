"""The freshness sweep (add-background-enrichment, requirement "Freshness sweep").

`stale` means "the source did not re-confirm this document within the
threshold", not "wrong". Ingest sets `fresh` itself on every upsert; this sweep
only moves live rows between `fresh` and `stale`.
"""

from __future__ import annotations

import logging
from typing import Any

from opencg_shared.config import EnrichmentFreshnessCfg
from opencg_shared.metrics import record_freshness_transition

log = logging.getLogger("opencg.enrichment.freshness")

SCHEDULE_NAME = "freshness_sweep"


async def freshness_sweep(catalog: Any, *, tenant: str, freshness: EnrichmentFreshnessCfg) -> None:
    to_stale, to_fresh = await catalog.sweep_freshness(
        tenant=tenant,
        per_source_days=dict(freshness.per_source),
        default_days=freshness.stale_after_days,
    )
    record_freshness_transition("stale", to_stale)
    record_freshness_transition("fresh", to_fresh)
    log.info("freshness sweep: %d to stale, %d to fresh", to_stale, to_fresh)
