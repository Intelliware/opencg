from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pytest
from opencg_pipeline.stages import hybrid_retrieval
from opencg_pipeline.storage.catalog import CatalogHit, EntityState
from opencg_pipeline.storage.vector import VectorHit


@dataclass
class _Embedding:
    vector: list[float]
    tokens_in: int = 3
    model: str = "nomic-embed-text"
    provider: str = "ollama"
    cost_usd: float | None = 0.0


class _Embeddings:
    model = "nomic-embed-text"
    provider = "ollama"

    def __init__(self) -> None:
        self.inputs: list[str] = []

    async def embed(self, text: str) -> _Embedding:
        self.inputs.append(text)
        return _Embedding(vector=[0.1, 0.2])


class _Vector:
    def __init__(self, hits: list[VectorHit]) -> None:
        self._hits = hits
        self.limits: list[int] = []
        self.filters: list[Any] = []
        self.tenants: list[str] = []

    async def search(
        self, *, sources: Any, vector: list[float], limit: int, tenant: str, filters: Any = None
    ) -> list[VectorHit]:
        self.tenants.append(tenant)
        self.limits.append(limit)
        self.filters.append(filters)
        return self._hits[:limit]


class _Catalog:
    def __init__(self, *, tombstoned: set[str], lexical: list[CatalogHit] | None = None) -> None:
        self._tombstoned = tombstoned
        self._lexical = lexical or []
        self.lexical_calls: list[dict[str, Any]] = []

    async def entity_states(self, *, entity_ids: list[str]) -> dict[str, EntityState]:
        return {
            eid: EntityState(
                "default", datetime.now(UTC) if eid in self._tombstoned else None, "internal"
            )
            for eid in entity_ids
        }

    async def lexical_search(self, *, tenant: str, query: str, limit: int, **kwargs: Any):
        self.lexical_calls.append({"query": query, "limit": limit, **kwargs})
        return self._lexical


def _hit(
    eid: str, score: float, profile: str | None = None, fingerprint: str | None = None
) -> VectorHit:
    payload = {"source": "git", "source_uri": f"git://r/{eid}", "text": eid}
    if profile:
        payload["embed_profile"] = profile
    if fingerprint:
        payload["embed_profile_fingerprint"] = fingerprint
    return VectorHit(entity_id=eid, score=score, payload=payload, collection="default__git")


async def _run(
    vector: _Vector,
    catalog: _Catalog,
    top_k: int = 3,
    embeddings: _Embeddings | None = None,
    **kwargs: Any,
):
    return await hybrid_retrieval.run(
        tenant="default",
        query="amber-context protocol",
        top_k=top_k,
        catalog=catalog,  # type: ignore[arg-type]
        vector=vector,  # type: ignore[arg-type]
        embeddings=embeddings or _Embeddings(),  # type: ignore[arg-type]
        **kwargs,
    )


@pytest.mark.asyncio
async def test_tombstoned_dense_hit_never_becomes_a_candidate():
    vector = _Vector([_hit("a", 0.9), _hit("dead", 0.8), _hit("b", 0.7), _hit("c", 0.6)])
    candidates, telemetry = await _run(vector, _Catalog(tombstoned={"dead"}))

    ids = [c.entity_id for c in candidates]
    assert "dead" not in ids
    assert ids == ["a", "b", "c"]
    assert telemetry["tombstoned_filtered"] == 1
    assert telemetry["dense_count"] == 3


@pytest.mark.asyncio
async def test_dense_leg_overfetches_to_refill_top_k():
    vector = _Vector([_hit(str(i), 1 - i / 10) for i in range(10)])
    await _run(vector, _Catalog(tombstoned=set()), top_k=3)
    assert vector.limits == [6]


@pytest.mark.asyncio
async def test_lexical_leg_is_unchanged():
    lexical = [
        CatalogHit(
            entity_id="lex",
            source="git",
            source_uri="git://r/lex",
            title=None,
            text="lexical only",
            score=1.0,
            classification="internal",
        )
    ]
    candidates, _ = await _run(_Vector([]), _Catalog(tombstoned=set(), lexical=lexical))
    assert [(c.entity_id, c.via) for c in candidates] == [("lex", ["lexical"])]


@pytest.mark.asyncio
async def test_dense_hits_keep_their_cosine_score_and_keyword_hits_have_none():
    lexical = [
        CatalogHit(
            entity_id=eid,
            source="git",
            source_uri=f"git://r/{eid}",
            title=None,
            text=eid,
            score=1.0,
            classification="internal",
        )
        for eid in ("a", "lex")
    ]
    vector = _Vector([_hit("a", 0.82), _hit("b", 0.41)])
    candidates, _ = await _run(vector, _Catalog(tombstoned=set(), lexical=lexical))
    by_id = {c.entity_id: c for c in candidates}
    assert by_id["a"].dense_score == 0.82
    assert by_id["a"].via == ["dense", "lexical"]
    assert by_id["b"].dense_score == 0.41
    assert by_id["lex"].dense_score is None
    # The fused score stays rank-based, unrelated to the cosine score.
    assert by_id["a"].score != 0.82


def test_overfetch_limit_is_capped_but_never_below_top_k():
    assert hybrid_retrieval.overfetch_limit(10) == 20
    assert hybrid_retrieval.overfetch_limit(150) == 200
    assert hybrid_retrieval.overfetch_limit(300) == 300


# --- improve-retrieval-basics ----------------------------------------------


def test_candidate_limit_overfetches_for_backfill_and_caps_at_200():
    assert hybrid_retrieval.candidate_limit(10, backfill=True, overfetch=3) == 30
    assert hybrid_retrieval.candidate_limit(100, backfill=True, overfetch=3) == 200
    assert hybrid_retrieval.candidate_limit(250, backfill=True, overfetch=3) == 200
    assert hybrid_retrieval.candidate_limit(250, backfill=True, overfetch=1) == 200
    assert hybrid_retrieval.candidate_limit(10, backfill=True, overfetch=1) == 10
    assert hybrid_retrieval.candidate_limit(10, backfill=False, overfetch=3) == 10
    assert hybrid_retrieval.candidate_limit(250, backfill=False, overfetch=3) == 200


@pytest.mark.asyncio
async def test_limit_widens_both_legs_and_the_fused_list():
    vector = _Vector([_hit(str(i), 1 - i / 100) for i in range(40)])
    catalog = _Catalog(tombstoned=set())
    candidates, _ = await _run(vector, catalog, top_k=3, limit=9)
    assert len(candidates) == 9
    assert vector.limits == [18]
    assert catalog.lexical_calls[0]["limit"] == 9


@pytest.mark.asyncio
async def test_query_prefix_is_embedded_and_lexical_query_is_not_prefixed():
    embeddings = _Embeddings()
    catalog = _Catalog(tombstoned=set())
    opts = hybrid_retrieval.RetrievalOptions(query_prefix="search_query: ")
    await _run(_Vector([]), catalog, embeddings=embeddings, options=opts)
    assert embeddings.inputs == ["search_query: amber-context protocol"]
    assert catalog.lexical_calls[0]["query"] == "amber-context protocol"


@pytest.mark.asyncio
async def test_switches_and_filters_reach_both_legs():
    vector = _Vector([])
    catalog = _Catalog(tombstoned=set())
    opts = hybrid_retrieval.RetrievalOptions(
        chunks_only=False, english_fts=False, filters={"classification": ["public"]}
    )
    await _run(vector, catalog, options=opts)
    assert vector.filters == [{"classification": ["public"]}]
    call = catalog.lexical_calls[0]
    assert call["chunks_only"] is False
    assert call["english"] is False
    assert call["filters"] == {"classification": ["public"]}


@pytest.mark.asyncio
async def test_no_filters_means_no_vector_filter():
    vector = _Vector([])
    await _run(vector, _Catalog(tombstoned=set()))
    assert vector.filters == [None]


@pytest.mark.asyncio
async def test_profile_mismatch_counts_hits_from_another_or_no_profile():
    vector = _Vector([_hit("a", 0.9, "nomic-v1"), _hit("b", 0.8, "old"), _hit("c", 0.7)])
    opts = hybrid_retrieval.RetrievalOptions(profile_name="nomic-v1")
    _, telemetry = await _run(vector, _Catalog(tombstoned=set()), options=opts)
    assert telemetry["profile_mismatch"] == 2


@pytest.mark.asyncio
async def test_profile_mismatch_counts_hits_from_an_edited_template():
    vector = _Vector(
        [
            _hit("a", 0.9, "nomic-v1", "abc"),
            _hit("b", 0.8, "nomic-v1", "edited"),
            _hit("c", 0.7, "nomic-v1"),
        ]
    )
    opts = hybrid_retrieval.RetrievalOptions(profile_name="nomic-v1", profile_fingerprint="abc")
    _, telemetry = await _run(vector, _Catalog(tombstoned=set()), options=opts)
    assert telemetry["profile_mismatch"] == 2


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        (None, {}),
        ({}, {}),
        ({"source": "git"}, {"source": ["git"]}),
        ({"classification": ["public", "internal"]}, {"classification": ["public", "internal"]}),
    ],
)
def test_parse_filters_accepts_declared_keys(filters, expected):
    assert hybrid_retrieval.parse_filters(filters) == expected


@pytest.mark.parametrize(
    "filters",
    [
        {"owner": "x"},
        {"source": 3},
        {"source": []},
        {"classification": ["public", 1]},
        {"classification": ""},
    ],
)
def test_parse_filters_rejects_unknown_keys_and_bad_values(filters):
    with pytest.raises(hybrid_retrieval.InvalidFilters):
        hybrid_retrieval.parse_filters(filters)


@pytest.mark.asyncio
async def test_hybrid_retrieval_telemetry_reports_queried_collections_and_profile():
    from opencg_pipeline.storage.vector import VectorSearchHits

    class _CollVector(_Vector):
        async def search(self, *, sources, vector, limit, filters=None, tenant):
            hits = await super().search(
                sources=sources, vector=vector, limit=limit, filters=filters, tenant=tenant
            )
            return VectorSearchHits(hits, collections=["opencg_web", "opencg_git"])

    vector = _CollVector([_hit("a", 0.9, "nomic-v1", "fp-1")])
    opts = hybrid_retrieval.RetrievalOptions(
        profile_name="nomic-v1",
        profile_fingerprint="fp-1",
        filters={"source": ["git"]},
    )
    _, telemetry = await _run(vector, _Catalog(tombstoned=set()), options=opts)
    assert telemetry["collections"] == ["opencg_git", "opencg_web"]
    assert telemetry["profile_name"] == "nomic-v1"
    assert telemetry["profile_fingerprint"] == "fp-1"


def _lex(eid: str, source: str = "git") -> CatalogHit:
    return CatalogHit(
        entity_id=eid,
        score=0.5,
        source=source,
        source_uri=f"{source}://r/{eid}",
        title=eid,
        text=eid,
        classification="internal",
    )


@pytest.mark.asyncio
async def test_default_options_fuse_exactly_as_unweighted():
    vector = _Vector([_hit("a", 0.9), _hit("b", 0.8)])
    catalog = _Catalog(tombstoned=set(), lexical=[_lex("b"), _lex("c")])
    plain, _ = await _run(vector, catalog)
    ones, _ = await _run(
        vector,
        catalog,
        options=hybrid_retrieval.RetrievalOptions(dense_weight=1.0, keyword_weight=1.0),
    )
    assert [(c.entity_id, c.score) for c in plain] == [(c.entity_id, c.score) for c in ones]


@pytest.mark.asyncio
async def test_weights_reach_fusion():
    vector = _Vector([_hit("d", 0.9)])
    catalog = _Catalog(tombstoned=set(), lexical=[_lex("k")])
    candidates, _ = await _run(
        vector,
        catalog,
        options=hybrid_retrieval.RetrievalOptions(dense_weight=0.7, keyword_weight=1.3),
    )
    scores = {c.entity_id: c.score for c in candidates}
    assert scores["d"] == pytest.approx(0.7 / 61) and scores["k"] == pytest.approx(1.3 / 61)
    assert [c.entity_id for c in candidates] == ["k", "d"]


@pytest.mark.asyncio
async def test_zero_dense_weight_skips_the_embedding_and_the_search():
    vector = _Vector([_hit("d", 0.9)])
    catalog = _Catalog(tombstoned=set(), lexical=[_lex("k")])
    embeddings = _Embeddings()
    candidates, tel = await _run(
        vector,
        catalog,
        embeddings=embeddings,
        options=hybrid_retrieval.RetrievalOptions(dense_weight=0.0),
    )
    assert embeddings.inputs == [] and vector.limits == []
    assert [c.entity_id for c in candidates] == ["k"]
    assert tel["embed_tokens_in"] == 0 and tel["dense_count"] == 0


@pytest.mark.asyncio
async def test_zero_keyword_weight_skips_the_lexical_search():
    vector = _Vector([_hit("d", 0.9)])
    catalog = _Catalog(tombstoned=set(), lexical=[_lex("k")])
    candidates, _ = await _run(
        vector, catalog, options=hybrid_retrieval.RetrievalOptions(keyword_weight=0.0)
    )
    assert catalog.lexical_calls == [] and [c.entity_id for c in candidates] == ["d"]


@pytest.mark.asyncio
async def test_preferred_source_is_boosted_and_nothing_is_dropped():
    vector = _Vector([_hit("g", 0.9)])
    catalog = _Catalog(tombstoned=set(), lexical=[_lex("w", "wiki")])
    opts = hybrid_retrieval.RetrievalOptions(boost_sources=frozenset({"wiki"}), source_boost=1.5)
    candidates, _ = await _run(vector, catalog, options=opts)
    scores = {c.entity_id: c.score for c in candidates}
    assert scores["w"] == pytest.approx(1.5 / 61) and scores["g"] == pytest.approx(1 / 61)
    assert [c.entity_id for c in candidates] == ["w", "g"]


@pytest.mark.asyncio
async def test_a_source_filter_switches_the_boost_off():
    vector = _Vector([_hit("g", 0.9)])
    catalog = _Catalog(tombstoned=set(), lexical=[_lex("w", "wiki")])
    opts = hybrid_retrieval.RetrievalOptions(
        boost_sources=frozenset({"wiki"}), source_boost=1.5, filters={"source": ["git"]}
    )
    candidates, _ = await _run(vector, catalog, options=opts)
    assert {c.entity_id: c.score for c in candidates}["w"] == pytest.approx(1 / 61)
