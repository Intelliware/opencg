import math

import numpy as np
import pytest
from fastapi.testclient import TestClient
from opencg_projector import app as app_mod
from opencg_projector.projection import InvalidInput, project


def _vecs(n, dim=16, seed=1):
    return np.random.default_rng(seed).normal(size=(n, dim)).tolist()


def _in_range(coords):
    assert all(math.isfinite(c) and -1.0 <= c <= 1.0 for xy in coords for c in xy)


def test_deterministic_umap():
    a = project(_vecs(30), seed=7)
    b = project(_vecs(30), seed=7)
    assert a[0] == "umap"
    assert a == b
    _in_range(a[1])


@pytest.mark.parametrize(
    "n,method", [(1, "none"), (2, "none"), (3, "pca"), (9, "pca"), (10, "umap")]
)
def test_cut_overs(n, method):
    m, coords = project(_vecs(n))
    assert m == method
    assert len(coords) == n
    _in_range(coords)


def test_fixed_positions():
    assert project(_vecs(1)) == ("none", [[0.0, 0.0]])
    assert project(_vecs(2)) == ("none", [[-1.0, 0.0], [1.0, 0.0]])


def test_scaled_to_unit_square():
    _, coords = project(_vecs(40))
    for axis in (0, 1):
        col = [c[axis] for c in coords]
        assert min(col) == pytest.approx(-1.0) and max(col) == pytest.approx(1.0)


def test_identical_and_zero_inputs_are_finite():
    for vecs in ([[1.0, 2.0, 3.0]] * 12, [[0.0, 0.0, 0.0]] * 12, [[1.0, 0.0]] * 5):
        _, coords = project(vecs)
        _in_range(coords)
        assert all(c == [0.0, 0.0] for c in coords)
    mixed = [*_vecs(11), [0.0] * 16]
    _in_range(project(mixed)[1])


def test_umap_failure_falls_back_to_pca(monkeypatch):
    from opencg_projector import projection

    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(projection, "_umap", boom)
    method, coords = project(_vecs(20))
    assert method == "pca"
    _in_range(coords)


@pytest.mark.parametrize(
    "vecs",
    [[], _vecs(202), [[1.0, 2.0], [1.0]], [[0.0] * 4097], [[float("nan"), 1.0]], [[]]],
)
def test_invalid_inputs(vecs):
    with pytest.raises(InvalidInput):
        project(vecs)


def test_max_vectors_accepted():
    assert project(_vecs(201, dim=8))[0] == "umap"


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(app_mod, "_warm_up", lambda: None)
    with TestClient(app_mod.app) as c:
        yield c


def test_http_project_and_metrics(client):
    assert client.get("/healthz").json() == {"status": "ok"}
    r = client.post("/project", json={"vectors": _vecs(12), "seed": 3})
    assert r.status_code == 200
    assert r.json()["method"] == "umap" and len(r.json()["coords"]) == 12
    bad = client.post("/project", json={"vectors": []})
    assert bad.status_code == 422
    body = client.get("/metrics").text
    assert 'opencg_projection_requests_total{method="umap",outcome="ok"}' in body
    assert 'opencg_projection_requests_total{method="",outcome="invalid"}' in body
    assert "opencg_projection_seconds_count" in body


def test_startup_blocks_on_warm_up_so_healthz_is_ok_once_serving(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    monkeypatch.setattr(
        app_mod, "_POOL", ThreadPoolExecutor(max_workers=1)
    )  # earlier tests shut it
    warmed = []
    monkeypatch.setattr(app_mod, "_warm_up", lambda: warmed.append(True))
    with TestClient(app_mod.app) as c:  # entering runs the lifespan, which warms up
        assert warmed == [True]
        assert c.get("/healthz").status_code == 200
