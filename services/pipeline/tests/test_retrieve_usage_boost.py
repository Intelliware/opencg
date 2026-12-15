"""/retrieve with the usage-boost stage (add-usage-feedback)."""

from __future__ import annotations

from authfakes import FakeOpa
from opencg_pipeline import app as app_module
from opencg_shared import metrics
from test_feedback import _Conn, _Pool
from test_retrieve_rerank import (
    _EXPORTER,
    FakeReranker,
    _body,
    _client,
    _hit,
    _span,
    _state,  # noqa: F401  (autouse fixture)
)


def _boosted(outcome: str) -> float:
    return (
        metrics.REGISTRY.get_sample_value(
            "opencg_retrieval_usage_boosted_total", {"outcome": outcome}
        )
        or 0.0
    )


def _setup(hits, scores, *, on=True, **kw):
    client, audit, catalog, opa = _client(hits, **kw)
    app = app_module.app
    app.state.cfg.retrieval.usage_boost.enabled = on
    app.state.audit_pool = _Pool(
        _Conn(None, scores=[{"entity_id": k, "score": v} for k, v in scores.items()])
    )
    return client, audit, catalog, opa


def _ids(resp):
    return [f["entity_id"] for f in resp.json()["fragments"]]


def test_off_keeps_fused_order_and_on_reorders():
    hits = [_hit(f"E{i}") for i in range(4)]
    client, *_ = _setup(hits, {"E3": 1.0}, on=False)
    assert _ids(client.post("/retrieve", json=_body(4))) == ["E0", "E1", "E2", "E3"]
    assert not _spans("pipeline.usage_boost")
    _EXPORTER.clear()
    b0, u0 = _boosted("boosted"), _boosted("unscored")
    client, *_ = _setup(hits, {"E3": 1.0})
    assert _ids(client.post("/retrieve", json=_body(4))) == ["E3", "E0", "E1", "E2"]
    assert _boosted("boosted") - b0 == 1 and _boosted("unscored") - u0 == 3
    assert _span("pipeline.retrieve").attributes["usage_boosted"] == 1
    assert _span("pipeline.usage_boost").attributes["usage_boosted"] == 1


def _spans(name):
    from test_retrieve_rerank import _spans as s

    return s(name)


def test_denied_candidates_stay_out_and_their_ratings_are_not_read():
    hits = [_hit("secret", "confidential:legal"), _hit("a"), _hit("b")]
    opa = FakeOpa(deny_classifications={"confidential:legal"})
    client, *_ = _setup(hits, {"secret": 1.0, "b": 1.0}, opa=opa)
    conn = app_module.app.state.audit_pool.conn
    resp = client.post("/retrieve", json=_body(3))
    assert _ids(resp) == ["b", "a"]
    assert "secret" not in conn.calls[0][2][1]


def test_rerank_order_is_kept_when_nothing_is_boosted():
    hits = [_hit(f"E{i}") for i in range(4)]
    fake = FakeReranker(lambda n: [0.1, 0.2, 0.9, 0.5][:n])
    client, *_ = _setup(hits, {}, reranker=fake)
    assert _ids(client.post("/retrieve", json=_body(4))) == ["E2", "E3", "E1", "E0"]


def test_boost_multiplies_the_rerank_score_not_the_fused_one():
    hits = [_hit(f"E{i}") for i in range(3)]
    # rerank: E2 0.9 > E1 0.8 > E0 0.1; E0 has the best usage but cannot overtake 0.8 at 1.2x
    fake = FakeReranker(lambda n: [0.1, 0.8, 0.9][:n])
    client, *_ = _setup(hits, {"E0": 1.0, "E1": 1.0}, reranker=fake)
    assert _ids(client.post("/retrieve", json=_body(3))) == ["E1", "E2", "E0"]


def test_negative_rerank_scores_are_boosted_towards_zero():
    hits = [_hit(f"E{i}") for i in range(2)]
    fake = FakeReranker(lambda n: [-2.0, -1.9][:n])  # E1 first
    client, *_ = _setup(hits, {"E0": 1.0}, reranker=fake)  # -2.0 / 1.2 = -1.67 > -1.9
    assert _ids(client.post("/retrieve", json=_body(2))) == ["E0", "E1"]


def test_works_with_compression_and_assembly():
    hits = [_hit(f"E{i}") for i in range(4)]
    client, *_ = _setup(hits, {"E3": 1.0}, compression=True)
    resp = client.post("/retrieve", json=_body(4))
    assert resp.status_code == 200 and _ids(resp)[0] == "E3"


def test_history_mode_still_ranks_superseded_versions_last():
    hits = [_hit(f"E{i}") for i in range(4)]
    client, _, catalog, _ = _setup(hits, {"E0": 1.0})  # the superseded one has the best usage

    async def links(*, tenant: str, entity_ids: list[str]):
        return {"E0": {"document": "E0", "doc_id": "fee-v1", "superseded_by": ["fee"]}}, {
            "E0": ["E1"]
        }

    catalog.supersession_links = links
    resp = client.post("/retrieve", json={**_body(4), "include_superseded": True})
    assert resp.status_code == 200
    assert _ids(resp)[-1] == "E0"
