from __future__ import annotations

from opencg_pipeline.stages.hybrid_retrieval import reciprocal_rank_fusion


def test_rrf_combines_rankings():
    scores = reciprocal_rank_fusion([["a", "b", "c"], ["b", "a", "d"]])
    # 'a' is rank 0 in list 1 and rank 1 in list 2; 'b' is the opposite.
    # Both should score identically and beat c, d.
    assert scores["a"] == scores["b"]
    assert scores["a"] > scores["c"]
    assert scores["a"] > scores["d"]


def test_rrf_single_list():
    scores = reciprocal_rank_fusion([["x", "y"]])
    assert scores["x"] > scores["y"]


def test_weights_of_one_equal_unweighted_fusion():
    lists = [["a", "b", "c"], ["b", "a", "d"]]
    assert reciprocal_rank_fusion(lists, weights=[1.0, 1.0]) == reciprocal_rank_fusion(lists)


def test_weights_scale_each_list():
    scores = reciprocal_rank_fusion([["a"], ["b"]], weights=[0.5, 2.0])
    assert scores["a"] == 0.5 / 61 and scores["b"] == 2.0 / 61


def test_weights_need_one_per_list():
    import pytest

    with pytest.raises(ValueError):
        reciprocal_rank_fusion([["a"], ["b"]], weights=[1.0])
