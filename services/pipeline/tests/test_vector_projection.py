"""POST /search/vector/projection (add-vector-projection): entitlement, sidecar, failure."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

import httpx
import pytest
from authfakes import FakeOpa, authenticator, guarded_app
from fastapi.testclient import TestClient
from opencg_pipeline import admin_routes, projector_client
from opencg_pipeline.storage.vector import VectorHit, VectorIndex
from opencg_shared import metrics
from opencg_shared.authz import PolicyUnavailable
from test_admin_routes import (
    FakeCatalog,
    FakeEmbeddings,
    FakeVector,
    _mount,
    _reader_opa,
)

EMBED = [0.1, 0.2]


def _hit(eid: str, score: float, classification: str = "internal", **extra) -> VectorHit:
    return VectorHit(
        entity_id=eid,
        score=score,
        payload={
            "source": "git",
            "source_uri": f"git://x/{eid}",
            "title": f"title-{eid}",
            "text": eid,
            "classification": classification,
            **extra,
        },
        collection="default__git",
    )


@dataclass
class ProjVector(FakeVector):
    """FakeVector plus `vectors_for`, recording the IDs it was asked for."""

    missing: frozenset[str] = frozenset()
    requested: list[list[str]] = field(default_factory=list)

    async def vectors_for(self, hits):
        self.requested.append([h.entity_id for h in hits])
        return {
            h.entity_id: [float(i), 1.0]
            for i, h in enumerate(hits)
            if h.entity_id not in self.missing
        }


class Sidecar:
    """An httpx mock transport standing in for the projector."""

    def __init__(self, behaviour="ok"):
        self.behaviour = behaviour
        self.bodies: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.bodies.append(json.loads(request.content))
        if self.behaviour == "timeout":
            raise httpx.ReadTimeout("slow")
        if self.behaviour == "connect":
            raise httpx.ConnectError("down")
        if self.behaviour == "5xx":
            return httpx.Response(500, text="boom")
        n = len(self.bodies[-1]["vectors"])
        coords = [[-1 + 2 * i / max(n - 1, 1), 0.5] for i in range(n)]
        return httpx.Response(200, json={"method": "pca" if n < 10 else "umap", "coords": coords})


def _client(vector, sidecar, **kw):
    client = _mount(vector=vector, **kw)
    client.app.state.projector_client = httpx.AsyncClient(
        base_url="http://projector:8000", transport=httpx.MockTransport(sidecar)
    )
    return client


def _calls(outcome: str) -> float:
    return metrics.PROJECTION_CALLS.labels(outcome=outcome)._value.get()


def test_same_ids_and_order_as_the_list():
    hits = [_hit(f"e{i:02d}", 1 - i / 100) for i in range(12)]
    vector = ProjVector(hits=hits)
    client = _client(vector, Sidecar(), catalog=FakeCatalog(tombstoned=frozenset({"e03"})))

    listed = client.post("/search/vector", json={"query": "q", "top_k": 10}).json()["hits"]
    mapped = client.post("/search/vector/projection", json={"query": "q", "top_k": 10})

    body = mapped.json()
    assert mapped.status_code == 200
    assert [p["entity_id"] for p in body["points"]] == [h["entity_id"] for h in listed]
    assert [p["rank"] for p in body["points"]] == list(range(1, 11))
    assert body["method"] == "umap" and len(body["points"]) == 10
    assert set(body["query_point"]) == {"x", "y"}
    assert body["usage"]["by_stage"][0]["stage"] == "vector_projection"
    assert client.app.state.tracer.attributes["projection_method"] == "umap"


def test_default_top_k_is_fifty():
    vector = ProjVector(hits=[_hit(f"e{i:03d}", 1 - i / 1000) for i in range(80)])
    body = _client(vector, Sidecar()).post("/search/vector/projection", json={"query": "q"}).json()
    assert len(body["points"]) == 50


def test_point_carries_parent_and_chunk():
    vector = ProjVector(
        hits=[_hit("a", 0.9, parent_entity_id="doc", chunk_index=3), _hit("b", 0.8)]
    )
    pts = (
        _client(vector, Sidecar())
        .post("/search/vector/projection", json={"query": "q"})
        .json()["points"]
    )
    assert (pts[0]["parent_entity_id"], pts[0]["chunk_index"]) == ("doc", 3)
    assert (pts[1]["parent_entity_id"], pts[1]["chunk_index"]) == (None, None)


def test_reader_sees_no_confidential_point_and_no_vector_read():
    hits = [_hit("pub", 0.9), _hit("legal-1", 0.8, "confidential:legal"), _hit("int", 0.7)]
    vector = ProjVector(hits=hits)
    sidecar = Sidecar()
    client = _client(vector, sidecar, opa=_reader_opa())

    resp = client.post("/search/vector/projection", json={"query": "q", "top_k": 10})
    listed = client.post("/search/vector", json={"query": "q", "top_k": 10}).json()["hits"]

    assert (
        [p["entity_id"] for p in resp.json()["points"]]
        == ["pub", "int"]
        == [h["entity_id"] for h in listed]
    )
    assert "legal-1" not in resp.text and "title-legal-1" not in resp.text
    assert vector.requested[0] == ["pub", "int"]  # vectors fetched for allowed IDs only
    # query vector plus two hits, as numbers only
    assert len(sidecar.bodies[0]["vectors"]) == 3
    assert set(sidecar.bodies[0]) == {"vectors"}
    assert "legal" not in json.dumps(sidecar.bodies[0])


def test_nothing_entitled_skips_the_sidecar():
    sidecar = Sidecar()
    vector = ProjVector(hits=[_hit("x", 0.9, "confidential:legal")])
    before = _calls("empty")
    body = (
        _client(vector, sidecar, opa=_reader_opa())
        .post("/search/vector/projection", json={"query": "q"})
        .json()
    )
    assert body["method"] == "none" and body["points"] == []
    assert body["query_point"] == {"x": 0.0, "y": 0.0}
    assert sidecar.bodies == [] and vector.requested == []
    assert _calls("empty") == before + 1


def test_every_vector_missing_is_empty_without_a_sidecar_call():
    sidecar = Sidecar()
    vector = ProjVector(hits=[_hit("a", 0.9), _hit("b", 0.8)], missing=frozenset({"a", "b"}))
    client = _client(vector, sidecar)
    body = client.post("/search/vector/projection", json={"query": "q"}).json()
    assert body["method"] == "none" and body["points"] == []
    assert sidecar.bodies == []
    assert client.app.state.tracer.attributes["projection_missing"] == 2


def test_a_vanished_vector_drops_only_that_point():
    vector = ProjVector(
        hits=[_hit("a", 0.9), _hit("b", 0.8), _hit("c", 0.7)], missing=frozenset({"b"})
    )
    client = _client(vector, Sidecar())
    pts = client.post("/search/vector/projection", json={"query": "q"}).json()["points"]
    assert [(p["entity_id"], p["rank"]) for p in pts] == [("a", 1), ("c", 3)]
    assert client.app.state.tracer.attributes["projection_missing"] == 1


@pytest.mark.parametrize("behaviour", ["timeout", "connect", "5xx"])
def test_sidecar_failure_is_a_generic_503(behaviour):
    before = _calls("unavailable")
    client = _client(ProjVector(hits=[_hit("a", 0.9), _hit("b", 0.8)]), Sidecar(behaviour))
    resp = client.post("/search/vector/projection", json={"query": "q"})
    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "projection_unavailable"
    assert "hits" not in resp.text and "a" not in resp.json()["detail"]["message"].split()
    assert _calls("unavailable") == before + 1


def _tokens_in() -> float:
    return sum(
        s.value
        for m in metrics.TOKENS.collect()
        for s in m.samples
        if s.name.endswith("_total")
        and s.labels.get("stage") == "vector_projection"
        and s.labels.get("direction") == "in"
    )


def test_sidecar_failure_still_records_the_embedding_tokens():
    before = _tokens_in()
    client = _client(ProjVector(hits=[_hit("a", 0.9), _hit("b", 0.8)]), Sidecar("5xx"))
    assert client.post("/search/vector/projection", json={"query": "q"}).status_code == 503
    assert _tokens_in() == before + 7
    attrs = client.app.state.tracer.attributes
    assert attrs["tokens_in"] == 7 and attrs["model"] == "m"


def test_unauthenticated_request_embeds_nothing_and_calls_no_sidecar():
    emb, sidecar = FakeEmbeddings(), Sidecar()
    app = guarded_app(auth=authenticator(OPENCG__AUTH__MODE="oidc"))
    app.include_router(admin_routes.router)
    app.state.vector = ProjVector(hits=[_hit("a", 0.9)])
    app.state.embeddings = emb
    app.state.projector_client = httpx.AsyncClient(
        base_url="http://projector:8000", transport=httpx.MockTransport(sidecar)
    )
    resp = TestClient(app).post("/search/vector/projection", json={"query": "q"})
    assert resp.status_code == 401
    assert emb.calls == 0 and sidecar.bodies == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        {"method": "tsne", "coords": [[0, 0]]},
        {"method": "pca", "coords": [[2, 0]]},
        {"method": "pca", "coords": [[float("nan"), 0]]},
    ],
)
async def test_client_rejects_bad_method_or_coordinates(body):
    def handler(req):
        return httpx.Response(200, content=json.dumps(body))

    c = httpx.AsyncClient(base_url="http://p", transport=httpx.MockTransport(handler))
    with pytest.raises(projector_client.ProjectorUnavailable):
        await projector_client.project(c, [[1.0]])


class _DownOpa(FakeOpa):
    async def entitled_classifications(self, **kw):
        raise PolicyUnavailable("down")


def test_policy_down_is_503_without_a_sidecar_call():
    sidecar = Sidecar()
    resp = _client(ProjVector(hits=[_hit("a", 0.9)]), sidecar, opa=_DownOpa()).post(
        "/search/vector/projection", json={"query": "q"}
    )
    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "policy_unavailable"
    assert sidecar.bodies == []


def test_validation_and_embedding_count():
    emb = FakeEmbeddings()
    client = _client(ProjVector(hits=[_hit("a", 0.9)]), Sidecar(), embeddings=emb)
    assert client.post("/search/vector/projection", json={"query": ""}).status_code == 422
    assert (
        client.post("/search/vector/projection", json={"query": "q", "top_k": 101}).status_code
        == 422
    )
    client.post("/search/vector/projection", json={"query": "q"})
    assert emb.calls == 1


@pytest.mark.asyncio
async def test_client_body_is_vectors_only_and_checks_count():
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json={"method": "pca", "coords": [[0, 0]]})

    c = httpx.AsyncClient(base_url="http://p", transport=httpx.MockTransport(handler))
    with pytest.raises(projector_client.ProjectorUnavailable):  # one coord for two vectors
        await projector_client.project(c, [[1.0], [2.0]])
    assert seen == [{"vectors": [[1.0], [2.0]]}]


@pytest.mark.asyncio
async def test_vectors_for_asks_only_for_the_given_ids_per_collection():
    class P:
        def __init__(self, i, v):
            self.id, self.vector = i, v

    class Client:
        def __init__(self):
            self.calls = []

        async def retrieve(self, *, collection_name, ids, with_vectors, with_payload):
            self.calls.append((collection_name, list(ids), with_vectors, with_payload))
            return [P(i, [1.0, 2.0]) for i in ids if i != "gone"]

    idx = VectorIndex.__new__(VectorIndex)
    idx._client = Client()
    hits = [
        VectorHit("a", 1, {}, "c1"),
        VectorHit("b", 1, {}, "c2"),
        VectorHit("gone", 1, {}, "c1"),
    ]
    out = await idx.vectors_for(hits)
    assert idx._client.calls == [("c1", ["a", "gone"], True, False), ("c2", ["b"], True, False)]
    assert set(out) == {"a", "b"}
