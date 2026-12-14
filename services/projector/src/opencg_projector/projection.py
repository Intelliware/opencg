"""Pure projection: vectors in, 2D coordinates in [-1, 1] out (design D4)."""

from __future__ import annotations

import warnings

import numpy as np

MAX_VECTORS = 201
MAX_DIM = 4096
UMAP_MIN = 10  # from this many vectors up, UMAP; below, PCA
DEFAULT_SEED = 42


class InvalidInput(ValueError):
    """The request can't be projected (maps to 422)."""


def validate(vectors: list[list[float]]) -> np.ndarray:
    if not vectors:
        raise InvalidInput("vectors must not be empty")
    if len(vectors) > MAX_VECTORS:
        raise InvalidInput(f"at most {MAX_VECTORS} vectors")
    dim = len(vectors[0])
    if dim == 0 or dim > MAX_DIM:
        raise InvalidInput(f"dimension must be 1 to {MAX_DIM}")
    if any(len(v) != dim for v in vectors):
        raise InvalidInput("vectors must all have the same dimension")
    arr = np.asarray(vectors, dtype=np.float64)
    if not np.isfinite(arr).all():
        raise InvalidInput("vectors must be finite")
    return arr


def _normalise(arr: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    safe = np.where(norms == 0.0, 1.0, norms)  # a zero vector stays zero
    return arr / safe


def _scale(coords: np.ndarray) -> np.ndarray:
    """Centre each axis and scale to [-1, 1]; a zero-spread axis becomes 0."""
    out = np.zeros_like(coords, dtype=np.float64)
    for axis in range(coords.shape[1]):
        col = coords[:, axis]
        lo, hi = float(col.min()), float(col.max())
        spread = hi - lo
        if spread > 1e-12 and np.isfinite(spread):
            out[:, axis] = (col - (lo + hi) / 2.0) / (spread / 2.0)
    return np.nan_to_num(np.clip(out, -1.0, 1.0), nan=0.0, posinf=0.0, neginf=0.0)


def _pca(arr: np.ndarray) -> np.ndarray:
    centred = arr - arr.mean(axis=0, keepdims=True)
    # SVD is deterministic up to sign; fix the sign so reruns agree.
    _, _, vt = np.linalg.svd(centred, full_matrices=False)
    comps = np.zeros((2, arr.shape[1]))
    k = min(2, vt.shape[0])
    comps[:k] = vt[:k]
    for i in range(k):
        j = int(np.argmax(np.abs(comps[i])))
        if comps[i, j] < 0:
            comps[i] = -comps[i]
    return centred @ comps.T


def _umap(arr: np.ndarray, seed: int) -> np.ndarray:
    import umap  # imported lazily: numba start-up is paid at warm-up

    n = arr.shape[0]
    reducer = umap.UMAP(
        n_components=2,
        n_neighbors=min(15, n - 1),
        min_dist=0.1,
        metric="cosine",
        random_state=seed,
        n_jobs=1,
    )
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return np.asarray(reducer.fit_transform(arr), dtype=np.float64)


def project(vectors: list[list[float]], seed: int | None = None) -> tuple[str, list[list[float]]]:
    """Return `(method, coords)` with coords in input order."""
    arr = validate(vectors)
    n = arr.shape[0]
    if n == 1:
        return "none", [[0.0, 0.0]]
    if n == 2:
        return "none", [[-1.0, 0.0], [1.0, 0.0]]
    arr = _normalise(arr)
    if float(np.ptp(arr, axis=0).max()) < 1e-12:
        # Identical inputs: nothing to lay out, so every point is the origin.
        return ("umap" if n >= UMAP_MIN else "pca"), [[0.0, 0.0] for _ in range(n)]
    method = "pca"
    coords = None
    if n >= UMAP_MIN:
        try:
            coords = _umap(arr, DEFAULT_SEED if seed is None else seed)
            if not np.isfinite(coords).all():
                coords = None
            else:
                method = "umap"
        except Exception:
            coords = None  # fall back to PCA, never fail the map
    if coords is None:
        coords = _pca(arr)
        method = "pca"
    return method, _scale(coords).tolist()
