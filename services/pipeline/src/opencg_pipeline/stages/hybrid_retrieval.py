"""Stage 3 (thin MVP): hybrid retrieval = dense (Qdrant) + lexical (Postgres FTS),
fused with Reciprocal Rank Fusion.

The intent stage's plan sets the dense and keyword leg weights and boosts fragments
from its preferred sources; the default plan is plain RRF. Rerank runs later. With
entitlement backfill (improve-retrieval-basics, design D5) this stage returns more
than top_k fused candidates and the entitle stage keeps the first top_k allowed ones.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterable
from dataclasses import dataclass, field

from opencg_shared.metrics import WRONG_TENANT_HITS

from opencg_pipeline.providers import EmbeddingProvider
from opencg_pipeline.storage.catalog import CatalogHit, CatalogStore
from opencg_pipeline.storage.vector import VectorHit, VectorIndex
from opencg_pipeline.util import reciprocal_rank_fusion

__all__ = [
    "FILTER_KEYS",
    "Candidate",
    "InvalidFilters",
    "RetrievalOptions",
    "candidate_limit",
    "count_profile_mismatch",
    "drop_tombstoned",
    "keep_visible_live",
    "overfetch_limit",
    "parse_filters",
    "reciprocal_rank_fusion",
    "run",
]

_OVERFETCH_CAP = 200

log = logging.getLogger(__name__)


def count_wrong_tenant(stage: str, wrong_tenant: int) -> None:
    """Count hits whose catalogue row is another tenant's (expected always zero).

    The vector filter already scopes by tenant, so a non-zero count means the
    Qdrant payload and the catalogue disagree (add-multi-tenancy-foundations, design D4).
    """
    if wrong_tenant:
        WRONG_TENANT_HITS.labels(stage=stage).inc(wrong_tenant)
        log.error("%d %s hit(s) belong to another tenant than the caller's", wrong_tenant, stage)


def overfetch_limit(top_k: int) -> int:
    """How many vector hits to request so dropping tombstoned ones still leaves top_k."""
    return min(2 * top_k, max(top_k, _OVERFETCH_CAP))


async def drop_tombstoned(
    hits: list[VectorHit], *, catalog: CatalogStore, tenant: str, limit: int
) -> tuple[list[VectorHit], int, int]:
    """Keep hits whose catalogue row is the caller's and live, in order, up to `limit`.

    Tombstoning only marks the Postgres row; the Qdrant point is unchanged.
    Returns (kept, tombstoned or missing dropped, other-tenant dropped). Kept
    hits carry the catalogue row's tenant.
    """
    states = await catalog.entity_states(entity_ids=[h.entity_id for h in hits])
    kept: list[VectorHit] = []
    tombstoned = wrong_tenant = 0
    for h in hits:
        st = states.get(h.entity_id)
        if st is None or (st.tenant == tenant and st.tombstoned_at is not None):
            tombstoned += 1
        elif st.tenant != tenant:
            wrong_tenant += 1
        else:
            h.payload = {**h.payload, "tenant": st.tenant}
            kept.append(h)
    return kept[:limit], tombstoned, wrong_tenant


async def keep_visible_live(
    hits: list[VectorHit],
    *,
    catalog: CatalogStore,
    tenant: str,
    classifications: Iterable[str],
    limit: int,
) -> tuple[list[VectorHit], int, int, int]:
    """Keep hits whose catalogue row is the caller's, live and visible, in order, up to `limit`.

    One catalogue query. A hit is dropped when its row is tombstoned or
    missing, belongs to another tenant, or has a classification outside
    `classifications` (a stale Qdrant payload: the catalogue is the source of
    truth). Kept hits carry the catalogue classification and tenant. Returns
    (kept, tombstoned or missing dropped, dropped by the classification check,
    other-tenant dropped).
    """
    allowed = set(classifications)
    states = await catalog.entity_states(entity_ids=[h.entity_id for h in hits])
    kept: list[VectorHit] = []
    tombstoned = hidden = wrong_tenant = 0
    for h in hits:
        st = states.get(h.entity_id)
        if st is None or (st.tenant == tenant and st.tombstoned_at is not None):
            tombstoned += 1
        elif st.tenant != tenant:
            wrong_tenant += 1
        elif st.classification not in allowed:
            hidden += 1
        else:
            h.payload = {**h.payload, "classification": st.classification, "tenant": st.tenant}
            kept.append(h)
    return kept[:limit], tombstoned, hidden, wrong_tenant


@dataclass
class Candidate:
    entity_id: str
    score: float
    source: str
    source_uri: str
    title: str | None
    text: str
    classification: str
    via: list[str]
    # The dense leg's cosine similarity; `score` is the rank-only fusion score.
    dense_score: float | None = None
    # The catalogue row's tenant, for the policy backstop (design D7).
    tenant: str = ""
    # 1-based positions in each leg's own result list, before entitlement; they feed
    # the explanation, which renumbers them over the candidates a caller may read.
    dense_rank: int | None = None
    lexical_rank: int | None = None
    lexical_score: float | None = None


@dataclass(frozen=True)
class RetrievalOptions:
    """The improve-retrieval-basics switches and settings that shape one search."""

    chunks_only: bool = True
    english_fts: bool = True
    query_prefix: str = ""
    profile_name: str | None = None
    profile_fingerprint: str | None = None
    filters: dict[str, list[str]] = field(default_factory=dict)
    # The intent plan (add-intent-classifier): fusion weights per leg (0 skips the leg)
    # and a soft boost for preferred sources. Defaults are today's retrieval.
    dense_weight: float = 1.0
    keyword_weight: float = 1.0
    boost_sources: frozenset[str] = frozenset()
    source_boost: float = 1.0


FILTER_KEYS = ("source", "classification")


class InvalidFilters(ValueError):
    """`filters` named an unknown key or a value that isn't a string or list of strings."""


def parse_filters(filters: dict | None) -> dict[str, list[str]]:
    """Validate `filters` (design D6): each known key maps to a non-empty list of strings."""
    parsed: dict[str, list[str]] = {}
    for key, value in (filters or {}).items():
        if key not in FILTER_KEYS:
            raise InvalidFilters(
                f"unknown filter {key!r}; supported filters: {', '.join(FILTER_KEYS)}"
            )
        values = [value] if isinstance(value, str) else value
        if (
            not isinstance(values, list)
            or not values
            or not all(isinstance(v, str) and v for v in values)
        ):
            raise InvalidFilters(
                f"filter {key!r} must be a non-empty string or a non-empty list of strings"
            )
        parsed[key] = values
    return parsed


def candidate_limit(top_k: int, *, backfill: bool, overfetch: int) -> int:
    """How many fused candidates to return: extra ones let entitlement backfill.

    Never more than 200, with or without backfill, even when `top_k` is larger:
    the cap bounds the OPA request and the audit row.
    """
    return min(top_k * overfetch if backfill else top_k, _OVERFETCH_CAP)


def count_profile_mismatch(
    hits: list[VectorHit], profile_name: str | None, fingerprint: str | None = None
) -> int:
    """Dense hits embedded under another profile, an edited one, or none recorded."""
    if not profile_name:
        return 0
    return sum(
        1
        for h in hits
        if h.payload.get("embed_profile") != profile_name
        or (fingerprint is not None and h.payload.get("embed_profile_fingerprint") != fingerprint)
    )


async def run(
    *,
    tenant: str,
    query: str,
    top_k: int,
    catalog: CatalogStore,
    vector: VectorIndex,
    embeddings: EmbeddingProvider,
    limit: int | None = None,
    options: RetrievalOptions | None = None,
) -> tuple[list[Candidate], dict]:
    """Returns (candidates, telemetry).

    Each leg fetches `limit` (default `top_k`) results, and up to `limit` fused
    candidates are returned; the entitle stage cuts them to `top_k` allowed.
    telemetry includes per-leg counts, model usage and the profile mismatch count.
    """
    opts = options or RetrievalOptions()
    n = limit or top_k
    vector_filters = dict(opts.filters) or None

    # Dense leg: embed query, search Qdrant. Lexical leg: Postgres FTS+trgm.
    # Both run in parallel.
    async def dense_leg() -> (
        tuple[list[VectorHit], int, int, list[str], int, str, str, float | None]
    ):
        if opts.dense_weight <= 0:  # the plan skips this leg: no embedding, no search
            return [], 0, 0, [], 0, embeddings.model, embeddings.provider, None
        emb = await embeddings.embed(f"{opts.query_prefix}{query}")
        hits = await vector.search(
            sources=None,
            vector=emb.vector,
            limit=overfetch_limit(n),
            tenant=tenant,
            filters=vector_filters,
        )
        if hasattr(hits, "collections"):
            collections = sorted(set(hits.collections))
        else:
            collections = sorted({h.collection for h in hits if h.collection})
        kept, dropped, wrong = await drop_tombstoned(hits, catalog=catalog, tenant=tenant, limit=n)
        count_wrong_tenant("retrieve", wrong)
        return (
            kept,
            dropped,
            wrong,
            collections,
            emb.tokens_in,
            emb.model,
            emb.provider,
            emb.cost_usd,
        )

    async def lexical_leg() -> list[CatalogHit]:
        if opts.keyword_weight <= 0:
            return []
        return await catalog.lexical_search(
            tenant=tenant,
            query=query,
            limit=n,
            chunks_only=opts.chunks_only,
            english=opts.english_fts,
            filters=opts.filters or None,
        )

    (
        (
            dense_hits,
            tombstoned_filtered,
            wrong_tenant,
            collections,
            embed_tokens_in,
            embed_model,
            embed_provider,
            embed_cost,
        ),
        lexical_hits,
    ) = await asyncio.gather(dense_leg(), lexical_leg())

    dense_ranking = [h.entity_id for h in dense_hits]
    lexical_ranking = [h.entity_id for h in lexical_hits]
    weighted = (opts.dense_weight, opts.keyword_weight) != (1.0, 1.0)
    fused = reciprocal_rank_fusion(
        [dense_ranking, lexical_ranking],
        weights=[opts.dense_weight, opts.keyword_weight] if weighted else None,
    )

    # Build a lookup over both result sets so we have full text + metadata.
    lookup: dict[str, Candidate] = {}
    for rank, h in enumerate(dense_hits, start=1):
        lookup[h.entity_id] = Candidate(
            entity_id=h.entity_id,
            score=fused.get(h.entity_id, 0.0),
            source=h.payload.get("source", "unknown"),
            source_uri=h.payload.get("source_uri", ""),
            title=h.payload.get("title"),
            text=h.payload.get("text", ""),
            classification=h.payload.get("classification", "internal"),
            via=["dense"],
            dense_score=h.score,
            tenant=h.payload.get("tenant", ""),
            dense_rank=rank,
        )
    for rank, c in enumerate(lexical_hits, start=1):
        if c.entity_id in lookup:
            lookup[c.entity_id].via.append("lexical")
            lookup[c.entity_id].lexical_rank = rank
            lookup[c.entity_id].lexical_score = c.score
            # Prefer Postgres text if Qdrant payload was missing it.
            if not lookup[c.entity_id].text:
                lookup[c.entity_id].text = c.text
                lookup[c.entity_id].title = c.title
            continue
        lookup[c.entity_id] = Candidate(
            entity_id=c.entity_id,
            score=fused.get(c.entity_id, 0.0),
            source=c.source,
            source_uri=c.source_uri,
            title=c.title,
            text=c.text,
            classification=c.classification,
            via=["lexical"],
            tenant=c.tenant,
            lexical_rank=rank,
            lexical_score=c.score,
        )

    # A preferred source only reorders: no candidate is removed, and a caller's
    # `source` filter always wins over the plan's preference.
    if opts.boost_sources and "source" not in opts.filters:
        for c in lookup.values():
            if c.source in opts.boost_sources:
                c.score *= opts.source_boost

    candidates = sorted(lookup.values(), key=lambda c: c.score, reverse=True)[:n]

    telemetry = {
        "dense_count": len(dense_hits),
        "lexical_count": len(lexical_hits),
        "fused_count": len(candidates),
        "tombstoned_filtered": tombstoned_filtered,
        "wrong_tenant": wrong_tenant,
        "profile_mismatch": count_profile_mismatch(
            dense_hits, opts.profile_name, opts.profile_fingerprint
        ),
        "embed_tokens_in": embed_tokens_in,
        "embed_model": embed_model,
        "embed_provider": embed_provider,
        "embed_cost_usd": embed_cost,
        "collections": collections,
        "profile_name": opts.profile_name,
        "profile_fingerprint": opts.profile_fingerprint,
    }
    return candidates, telemetry
