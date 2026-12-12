from __future__ import annotations

from typing import Any

import pytest
from opencg_pipeline.storage.vector import VectorIndex
from qdrant_client import models


class _FakeQdrant:
    def __init__(self, *, exists: bool = True) -> None:
        self.exists = exists
        self.deletes: list[tuple[str, Any]] = []

    async def collection_exists(self, name: str) -> bool:
        return self.exists

    async def delete(self, *, collection_name: str, points_selector: Any) -> None:
        self.deletes.append((collection_name, points_selector))


def _vi_with(fake: _FakeQdrant) -> VectorIndex:
    vi = VectorIndex(url="http://unused", collection_prefix="default__", vector_size=4)
    vi._client = fake  # type: ignore[assignment]
    return vi


@pytest.mark.asyncio
async def test_delete_batches_point_ids_in_the_source_collection():
    fake = _FakeQdrant()
    ids = [f"id-{i}" for i in range(1201)]
    await _vi_with(fake).delete(source="git", entity_ids=ids)

    assert [name for name, _ in fake.deletes] == ["default__git"] * 3
    batches = [selector.points for _, selector in fake.deletes]
    assert all(isinstance(s, models.PointIdsList) for _, s in fake.deletes)
    assert [len(b) for b in batches] == [500, 500, 201]
    assert [i for b in batches for i in b] == ids


@pytest.mark.asyncio
async def test_delete_with_no_ids_makes_no_call():
    fake = _FakeQdrant()
    await _vi_with(fake).delete(source="git", entity_ids=[])
    assert fake.deletes == []


@pytest.mark.asyncio
async def test_delete_skips_a_missing_collection():
    fake = _FakeQdrant(exists=False)
    await _vi_with(fake).delete(source="git", entity_ids=["a"])
    assert fake.deletes == []
