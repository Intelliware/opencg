"""Qdrant client wrapper."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass

from qdrant_client import AsyncQdrantClient, models

from opencg_pipeline.util import reciprocal_rank_fusion

_DELETE_BATCH = 500

log = logging.getLogger(__name__)

# The payload field entitlement filters on (fix-entitled-list-paging, design D4).
CLASSIFICATION_FIELD = "classification"


@dataclass
class VectorHit:
    entity_id: str
    score: float
    payload: dict
    collection: str | None = None


class VectorSearchHits(list[VectorHit]):
    """Hit list carrying the sorted names of the collections actually queried."""

    def __init__(self, hits: list[VectorHit] = (), *, collections: list[str] = ()) -> None:
        super().__init__(hits)
        self.collections: list[str] = sorted(set(collections))


class VectorIndex:
    def __init__(
        self, *, url: str, collection_prefix: str, vector_size: int, distance: str = "cosine"
    ) -> None:
        self._client = AsyncQdrantClient(url=url)
        self._prefix = collection_prefix
        self._vector_size = vector_size
        self._distance = (
            models.Distance.COSINE if distance.lower() == "cosine" else models.Distance.DOT
        )
        # Collections already known to carry the classification index, so the
        # ingest path's per-upsert `ensure_collection` costs no extra round trip.
        self._indexed: set[str] = set()

    def _collection(self, source: str) -> str:
        return f"{self._prefix}{source}"

    async def ensure_collection(self, source: str) -> None:
        coll = self._collection(source)
        if coll in self._indexed:
            return
        if not await self._client.collection_exists(coll):
            await self._client.create_collection(
                collection_name=coll,
                vectors_config=models.VectorParams(size=self._vector_size, distance=self._distance),
            )
        await self._ensure_classification_index(coll)

    async def _ensure_classification_index(self, coll: str) -> None:
        """A keyword payload index on `classification`, created when missing.

        Idempotent; existing points are unchanged.
        """
        info = await self._client.get_collection(collection_name=coll)
        if CLASSIFICATION_FIELD not in (info.payload_schema or {}):
            await self._client.create_payload_index(
                collection_name=coll,
                field_name=CLASSIFICATION_FIELD,
                field_schema=models.PayloadSchemaType.KEYWORD,
            )
        self._indexed.add(coll)

    async def ensure_classification_indexes(self) -> list[str]:
        """Index `classification` on every existing collection under the prefix.

        Run at pipeline startup so collections created before the index
        existed gain it. Returns the collections checked.
        """
        names = [
            c.name
            for c in (await self._client.get_collections()).collections
            if not self._prefix or c.name.startswith(self._prefix)
        ]
        for coll in names:
            await self._ensure_classification_index(coll)
        return names

    async def upsert(
        self, *, source: str, entity_id: str, vector: list[float], payload: dict
    ) -> None:
        await self.ensure_collection(source)
        await self._client.upsert(
            collection_name=self._collection(source),
            points=[
                models.PointStruct(id=entity_id, vector=vector, payload=payload),
            ],
        )

    async def delete(self, *, source: str, entity_ids: list[str]) -> None:
        """Delete points by ID, in batches. An ID with no point is a no-op in Qdrant."""
        if not entity_ids:
            return
        coll = self._collection(source)
        if not await self._client.collection_exists(coll):
            return
        for start in range(0, len(entity_ids), _DELETE_BATCH):
            await self._client.delete(
                collection_name=coll,
                points_selector=models.PointIdsList(
                    points=list(entity_ids[start : start + _DELETE_BATCH])
                ),
            )

    async def vector_of(self, *, source: str, entity_id: str) -> list[float] | None:
        """The stored vector of one point (point id = entity id), or None."""
        coll = self._collection(source)
        if not await self._client.collection_exists(coll):
            return None
        points = await self._client.retrieve(
            collection_name=coll, ids=[entity_id], with_vectors=True, with_payload=False
        )
        if not points or points[0].vector is None:
            return None
        vec = points[0].vector
        return [float(x) for x in vec] if isinstance(vec, list) else None

    async def vectors_for(self, hits: list[VectorHit]) -> dict[str, list[float]]:
        """Stored vectors of exactly these hits, by entity ID (add-vector-projection, D3).

        One Qdrant `retrieve` per collection, for the given IDs only and without
        payloads, so a vector the caller may not see is never read. A hit whose
        point has vanished is absent from the result.
        """
        by_collection: dict[str, list[str]] = {}
        for hit in hits:
            if hit.collection:
                by_collection.setdefault(hit.collection, []).append(hit.entity_id)
        found: dict[str, list[float]] = {}
        for coll, ids in by_collection.items():
            points = await self._client.retrieve(
                collection_name=coll, ids=ids, with_vectors=True, with_payload=False
            )
            for p in points:
                if isinstance(p.vector, list):
                    found[str(p.id)] = [float(x) for x in p.vector]
        return found

    async def search(
        self,
        *,
        sources: list[str] | None,
        vector: list[float],
        limit: int,
        filters: dict | None = None,
    ) -> VectorSearchHits:
        # Iterate per source — in the thin MVP we keep one collection per source
        # and rank-fuse across them. A future change consolidates to a single
        # collection with a payload filter on `source`.
        hits: list[VectorHit] = []
        queried: list[str] = []
        targets = sources or [c.name for c in (await self._client.get_collections()).collections]
        for src in targets:
            coll = src if src.startswith(self._prefix) else self._collection(src)
            if not await self._client.collection_exists(coll):
                continue
            queried.append(coll)
            qfilter = self._build_filter(filters)
            results = await self._client.query_points(
                collection_name=coll,
                query=vector,
                limit=limit,
                query_filter=qfilter,
            )
            for p in results.points:
                hits.append(
                    VectorHit(
                        entity_id=str(p.id),
                        score=float(p.score),
                        payload=dict(p.payload or {}),
                        collection=coll,
                    )
                )
        # Truncate after the cross-source merge.
        hits.sort(key=lambda h: h.score, reverse=True)
        return VectorSearchHits(hits[:limit], collections=queried)

    async def search_all(
        self,
        *,
        vector: list[float],
        limit: int,
        filters: dict | None = None,
        classifications: Iterable[str] | None = None,
    ) -> VectorSearchHits:
        """Cross-collection search with RRF fusion.

        Used by the admin-side `/search/vector` endpoint. Queries every
        collection matching the configured prefix (or every collection if no
        prefix), gathers per-collection rankings, fuses with Reciprocal Rank
        Fusion, then attaches the fused score and returns the top `limit`.

        `classifications`, the caller's entitled set, is ANDed with `filters`
        as a payload filter, so points outside it never take a result slot.
        An empty set matches nothing; `None` applies no entitlement filter.
        """
        entitled = None if classifications is None else sorted(classifications)
        if entitled is not None and not entitled:
            return VectorSearchHits([], collections=[])
        all_collections = (await self._client.get_collections()).collections
        target_names = [
            c.name for c in all_collections if not self._prefix or c.name.startswith(self._prefix)
        ]

        qfilter = self._build_filter(filters, classifications=entitled)
        rankings: list[list[str]] = []
        # Keep a hit lookup so we can rebuild the merged payload/collection at
        # the end without a second round-trip.
        lookup: dict[str, VectorHit] = {}
        for coll in target_names:
            results = await self._client.query_points(
                collection_name=coll,
                query=vector,
                limit=limit,
                query_filter=qfilter,
            )
            ranking: list[str] = []
            for p in results.points:
                eid = str(p.id)
                ranking.append(eid)
                # First hit wins for payload/collection (it has the highest
                # per-collection score for that point).
                if eid not in lookup:
                    lookup[eid] = VectorHit(
                        entity_id=eid,
                        score=float(p.score),
                        payload=dict(p.payload or {}),
                        collection=coll,
                    )
            if ranking:
                rankings.append(ranking)

        fused = reciprocal_rank_fusion(rankings)
        merged: list[VectorHit] = []
        for eid, fused_score in sorted(fused.items(), key=lambda kv: kv[1], reverse=True):
            hit = lookup[eid]
            hit.score = fused_score
            merged.append(hit)
        return VectorSearchHits(merged[:limit], collections=target_names)

    def _build_filter(
        self, filters: dict | None, *, classifications: list[str] | None = None
    ) -> models.Filter | None:
        must: list[models.Condition] = []
        for k, v in (filters or {}).items():
            if isinstance(v, list):
                must.append(models.FieldCondition(key=k, match=models.MatchAny(any=list(v))))
            else:
                must.append(models.FieldCondition(key=k, match=models.MatchValue(value=v)))
        if classifications is not None:
            # ANDed with the caller's own filters: a caller filter on a hidden
            # classification therefore matches nothing.
            must.append(
                models.FieldCondition(
                    key=CLASSIFICATION_FIELD, match=models.MatchAny(any=list(classifications))
                )
            )
        if not must:
            return None
        return models.Filter(must=must)

    async def collection_snapshot_id(self, source: str) -> str | None:
        """Return the current snapshot id for the source collection if any."""
        coll = self._collection(source)
        try:
            snaps = await self._client.list_snapshots(collection_name=coll)
            if snaps:
                return snaps[-1].name
        except Exception:
            return None
        return None

    async def close(self) -> None:
        await self._client.close()
