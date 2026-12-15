from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest
from opencg_pipeline.storage.vector import VectorIndex


@dataclass
class _Collection:
    name: str


@dataclass
class _Point:
    id: str
    score: float
    payload: dict[str, Any]


@dataclass
class _QueryResult:
    points: list[_Point]


class _Collections:
    def __init__(self, names: list[str]) -> None:
        self.collections = [_Collection(n) for n in names]


class _FakeQdrant:
    """Captures calls and returns canned per-collection rankings."""

    def __init__(self, *, collections: list[str], per_collection: dict[str, list[_Point]]) -> None:
        self._collections = collections
        self._per_collection = per_collection
        self.queries: list[tuple[str, dict[str, Any]]] = []

    async def get_collections(self) -> _Collections:
        return _Collections(self._collections)

    async def query_points(
        self, *, collection_name: str, query: list[float], limit: int, query_filter: Any = None
    ) -> _QueryResult:
        self.queries.append(
            (collection_name, {"query": query, "limit": limit, "filter": query_filter})
        )
        points = self._per_collection.get(collection_name, [])
        return _QueryResult(points=points[:limit])

    async def collection_exists(self, name: str) -> bool:
        return True


def _vi_with(fake: _FakeQdrant, prefix: str = "default__") -> VectorIndex:
    vi = VectorIndex(url="http://unused", collection_prefix=prefix, vector_size=4)
    vi._client = fake  # type: ignore[assignment]
    return vi


@pytest.mark.asyncio
async def test_search_all_only_queries_prefixed_collections():
    fake = _FakeQdrant(
        collections=["default__git", "default__confluence", "other__noise"],
        per_collection={
            "default__git": [_Point(id="g1", score=0.9, payload={"source": "git"})],
            "default__confluence": [_Point(id="c1", score=0.8, payload={"source": "confluence"})],
            "other__noise": [_Point(id="x1", score=1.0, payload={})],
        },
    )
    hits = await _vi_with(fake).search_all(vector=[0.1] * 4, limit=5, tenant="default")

    queried = [name for name, _ in fake.queries]
    assert "default__git" in queried and "default__confluence" in queried
    assert "other__noise" not in queried
    ids = [h.entity_id for h in hits]
    assert "x1" not in ids


@pytest.mark.asyncio
async def test_search_all_rrf_fuses_across_collections():
    # An entity appearing rank-1 in one collection AND rank-2 in another should
    # beat one that only shows up rank-1 in a single collection.
    fake = _FakeQdrant(
        collections=["default__git", "default__confluence"],
        per_collection={
            "default__git": [
                _Point(id="A", score=0.99, payload={"source": "git"}),
                _Point(id="B", score=0.50, payload={"source": "git"}),
            ],
            "default__confluence": [
                _Point(id="B", score=0.95, payload={"source": "confluence"}),
                _Point(id="A", score=0.40, payload={"source": "confluence"}),
            ],
        },
    )
    hits = await _vi_with(fake).search_all(vector=[0.0] * 4, limit=5, tenant="default")
    # A and B both rank 1 in one list and rank 2 in the other → equal fused scores;
    # both should beat anything from one list only.
    ids = [h.entity_id for h in hits]
    assert set(ids[:2]) == {"A", "B"}


@pytest.mark.asyncio
async def test_search_all_attaches_collection_and_payload():
    fake = _FakeQdrant(
        collections=["default__git"],
        per_collection={
            "default__git": [_Point(id="g1", score=0.9, payload={"title": "t", "text": "x"})],
        },
    )
    hits = await _vi_with(fake).search_all(vector=[0.0] * 4, limit=5, tenant="default")
    assert hits[0].collection == "default__git"
    assert hits[0].payload["title"] == "t"


@pytest.mark.asyncio
async def test_search_all_top_k_truncation():
    fake = _FakeQdrant(
        collections=["default__git"],
        per_collection={
            "default__git": [
                _Point(id=f"e{i}", score=1.0 / (i + 1), payload={}) for i in range(20)
            ],
        },
    )
    hits = await _vi_with(fake).search_all(vector=[0.0] * 4, limit=5, tenant="default")
    assert len(hits) == 5


@pytest.mark.asyncio
async def test_search_all_with_filter_pushes_down():
    fake = _FakeQdrant(
        collections=["default__git"],
        per_collection={"default__git": [_Point(id="g1", score=0.9, payload={})]},
    )
    await _vi_with(fake).search_all(
        vector=[0.0] * 4, limit=5, tenant="default", filters={"source": "git"}
    )
    _, kwargs = fake.queries[0]
    assert kwargs["filter"] is not None


@pytest.mark.asyncio
async def test_search_reports_all_queried_collections_sorted():
    fake = _FakeQdrant(
        collections=["opencg_web", "opencg_git"],
        per_collection={
            "opencg_git": [_Point(id="g1", score=0.9, payload={"source": "git"})],
            "opencg_web": [],
        },
    )
    hits = await _vi_with(fake, prefix="opencg_").search(
        sources=None, vector=[0.1] * 4, limit=5, tenant="default"
    )
    assert hits.collections == ["opencg_git", "opencg_web"]


@pytest.mark.asyncio
async def test_search_payload_filter_does_not_narrow_reported_collections():
    fake = _FakeQdrant(
        collections=["opencg_web", "opencg_git"],
        per_collection={
            "opencg_git": [_Point(id="g1", score=0.9, payload={"source": "git"})],
            "opencg_web": [],
        },
    )
    hits = await _vi_with(fake, prefix="opencg_").search(
        sources=None, vector=[0.1] * 4, limit=5, filters={"source": "git"}, tenant="default"
    )
    assert hits.collections == ["opencg_git", "opencg_web"]
    assert {name for name, _ in fake.queries} == {"opencg_git", "opencg_web"}


@pytest.mark.asyncio
async def test_search_all_reports_prefix_matched_collections_sorted():
    fake = _FakeQdrant(
        collections=["opencg_web", "other", "opencg_git"],
        per_collection={"opencg_git": [], "opencg_web": [], "other": []},
    )
    hits = await _vi_with(fake, prefix="opencg_").search_all(
        vector=[0.1] * 4, limit=5, tenant="default"
    )
    assert hits.collections == ["opencg_git", "opencg_web"]


# --- entitled classification filter (fix-entitled-list-paging, design D4) ----

from qdrant_client import models  # noqa: E402


def _matches(payload: dict[str, Any], qfilter: models.Filter | None) -> bool:
    """Evaluate the `must` FieldConditions the wrapper builds, as Qdrant would."""
    if qfilter is None:
        return True
    for cond in qfilter.must or []:
        value = payload.get(cond.key)
        if isinstance(cond.match, models.MatchAny):
            if value not in cond.match.any:
                return False
        elif value != cond.match.value:
            return False
    return True


class _FilteringQdrant(_FakeQdrant):
    """Applies the query filter before the limit, like Qdrant."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.payload_schema: dict[str, dict[str, Any]] = {}
        self.index_calls: list[tuple[str, str, Any]] = []
        self.created: list[str] = []
        self.existing: set[str] = set(self._collections)

    async def query_points(
        self, *, collection_name: str, query: list[float], limit: int, query_filter: Any = None
    ) -> _QueryResult:
        self.queries.append(
            (collection_name, {"query": query, "limit": limit, "filter": query_filter})
        )
        points = [
            p
            for p in self._per_collection.get(collection_name, [])
            if _matches(p.payload, query_filter)
        ]
        return _QueryResult(points=points[:limit])

    async def collection_exists(self, name: str) -> bool:
        return name in self.existing

    async def create_collection(self, *, collection_name: str, vectors_config: Any) -> None:
        self.created.append(collection_name)
        self.existing.add(collection_name)

    async def get_collection(self, *, collection_name: str) -> Any:
        @dataclass
        class _Info:
            payload_schema: dict[str, Any]

        return _Info(payload_schema=dict(self.payload_schema.get(collection_name, {})))

    async def create_payload_index(
        self, *, collection_name: str, field_name: str, field_schema: Any
    ) -> None:
        self.index_calls.append((collection_name, field_name, field_schema))
        self.payload_schema.setdefault(collection_name, {})[field_name] = field_schema


def _ranked(classes: list[str]) -> list[_Point]:
    return [
        _Point(id=f"p{i}", score=1.0 - i / 100, payload={"classification": c, "tenant": "default"})
        for i, c in enumerate(classes)
    ]


@pytest.mark.asyncio
async def test_hidden_points_do_not_take_result_slots():
    # 13 of the 20 nearest points are confidential:payments.
    classes = ["confidential:payments"] * 13 + ["internal"] * 7 + ["public"] * 20
    fake = _FilteringQdrant(
        collections=["default__git"], per_collection={"default__git": _ranked(classes)}
    )
    hits = await _vi_with(fake).search_all(
        vector=[0.0] * 4, limit=20, tenant="default", classifications={"public", "internal"}
    )

    assert len(hits) == 20
    assert {h.payload["classification"] for h in hits} == {"public", "internal"}
    _, kwargs = fake.queries[0]
    cond = next(c for c in kwargs["filter"].must if c.key == "classification")
    assert sorted(cond.match.any) == ["internal", "public"]


@pytest.mark.asyncio
async def test_caller_filter_on_a_hidden_classification_returns_nothing():
    fake = _FilteringQdrant(
        collections=["default__git"],
        per_collection={"default__git": _ranked(["confidential:legal", "internal"])},
    )
    hits = await _vi_with(fake).search_all(
        vector=[0.0] * 4,
        limit=5,
        tenant="default",
        filters={"classification": "confidential:legal"},
        classifications={"public", "internal"},
    )

    assert hits == []
    must = fake.queries[0][1]["filter"].must
    assert len(must) == 3  # the caller's filter, the entitled set AND the tenant


@pytest.mark.asyncio
async def test_empty_classification_set_queries_nothing():
    fake = _FilteringQdrant(
        collections=["default__git"], per_collection={"default__git": _ranked(["public"])}
    )
    hits = await _vi_with(fake).search_all(
        vector=[0.0] * 4, limit=5, tenant="default", classifications=set()
    )

    assert hits == []
    assert fake.queries == []


@pytest.mark.asyncio
async def test_no_classifications_means_no_entitlement_filter():
    fake = _FilteringQdrant(
        collections=["default__git"], per_collection={"default__git": _ranked(["public"])}
    )
    await _vi_with(fake).search_all(vector=[0.0] * 4, limit=5, tenant="default")
    # No entitlement filter, but the tenant condition is always there.
    must = fake.queries[0][1]["filter"].must
    assert [c.key for c in must] == ["tenant"]


@pytest.mark.asyncio
async def test_existing_collections_gain_the_classification_index():
    points = _ranked(["public", "internal"])
    fake = _FilteringQdrant(
        collections=["default__git", "default__wiki", "other__noise"],
        per_collection={"default__git": points},
    )
    fake.payload_schema["default__wiki"] = {"classification": "keyword"}
    checked = await _vi_with(fake).ensure_payload_indexes()

    assert checked == ["default__git", "default__wiki"]
    # Only a missing index is created; points are unchanged.
    assert [c[:2] for c in fake.index_calls] == [
        ("default__git", "classification"),
        ("default__git", "tenant"),
        ("default__wiki", "tenant"),
    ]
    assert fake._per_collection["default__git"] == points


@pytest.mark.asyncio
async def test_ensure_collection_creates_the_index_once():
    fake = _FilteringQdrant(collections=[], per_collection={})
    vi = _vi_with(fake)
    await vi.ensure_collection("git")
    await vi.ensure_collection("git")

    assert fake.created == ["default__git"]
    assert [c[:2] for c in fake.index_calls] == [
        ("default__git", "classification"),
        ("default__git", "tenant"),
    ]
    # The tenant index is Qdrant's tenant-aware keyword index.
    assert fake.index_calls[1][2].is_tenant is True


# --- tenant scope (add-multi-tenancy-foundations, design D4) -----------------------------


def _tenant_points() -> list[_Point]:
    return [
        _Point(id="a1", score=0.9, payload={"tenant": "acme"}),
        _Point(id="d1", score=0.8, payload={"tenant": "default"}),
        _Point(id="a2", score=0.7, payload={"tenant": "acme"}),
        _Point(id="untagged", score=0.6, payload={}),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["search_all", "search"])
async def test_a_search_returns_only_the_callers_tenant(method: str):
    fake = _FilteringQdrant(
        collections=["default__git"], per_collection={"default__git": _tenant_points()}
    )
    vi = _vi_with(fake)
    extra = {"sources": ["git"]} if method == "search" else {}
    hits = await getattr(vi, method)(vector=[0.0] * 4, limit=10, tenant="acme", **extra)

    assert [h.entity_id for h in hits] == ["a1", "a2"]
    cond = fake.queries[0][1]["filter"].must[-1]
    assert (cond.key, cond.match.value) == ("tenant", "acme")


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["search_all", "search"])
async def test_a_caller_filter_cannot_name_a_tenant(method: str):
    fake = _FilteringQdrant(
        collections=["default__git"], per_collection={"default__git": _tenant_points()}
    )
    extra = {"sources": ["git"]} if method == "search" else {}
    with pytest.raises(ValueError, match="tenant"):
        await getattr(_vi_with(fake), method)(
            vector=[0.0] * 4, limit=10, tenant="acme", filters={"tenant": "default"}, **extra
        )
    assert fake.queries == []
