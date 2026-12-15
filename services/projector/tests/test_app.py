"""The sidecar's request guards (no lifespan, so no warm-up)."""

from __future__ import annotations

from fastapi.testclient import TestClient
from opencg_projector.app import MAX_BODY_BYTES, app

client = TestClient(app)


def test_out_of_range_seed_is_422():
    resp = client.post("/project", json={"vectors": [[1.0]], "seed": -1})
    assert resp.status_code == 422
    assert client.post("/project", json={"vectors": [[1.0]], "seed": 2**32}).status_code == 422


def test_malformed_body_is_422():
    assert client.post("/project", json={"nope": 1}).status_code == 422


def test_oversized_body_is_refused_before_parsing():
    resp = client.post(
        "/project", content=b"x", headers={"content-length": str(MAX_BODY_BYTES + 1)}
    )
    assert resp.status_code == 413


def test_healthz_is_ok():
    assert client.get("/healthz").json() == {"status": "ok"}
