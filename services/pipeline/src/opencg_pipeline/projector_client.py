"""Client for the projector sidecar (add-vector-projection, design D4).

It sends vectors and nothing else: no entity IDs, titles, payload or identity.
Any failure to get a usable answer is `ProjectorUnavailable`, which the route
turns into a generic 503.
"""

from __future__ import annotations

import math

import httpx

__all__ = ["ProjectorUnavailable", "project"]


_METHODS = frozenset({"umap", "pca", "none"})


class ProjectorUnavailable(Exception):
    """The sidecar is down, too slow, errored or returned something unusable."""


async def project(
    client: httpx.AsyncClient, vectors: list[list[float]]
) -> tuple[str, list[list[float]]]:
    """POST the vectors to `/project`; return `(method, coords)` in input order."""
    try:
        resp = await client.post("/project", json={"vectors": vectors})
    except httpx.HTTPError as exc:
        raise ProjectorUnavailable(type(exc).__name__) from None
    if resp.status_code != 200:
        raise ProjectorUnavailable(f"status {resp.status_code}")
    try:
        body = resp.json()
        method = str(body["method"])
        coords = [[float(x), float(y)] for x, y in body["coords"]]
    except (ValueError, KeyError, TypeError):
        raise ProjectorUnavailable("malformed response") from None
    if method not in _METHODS:
        raise ProjectorUnavailable("unknown method")
    if len(coords) != len(vectors):
        raise ProjectorUnavailable("wrong number of coordinates")
    if any(not math.isfinite(c) or abs(c) > 1 for pt in coords for c in pt):
        raise ProjectorUnavailable("coordinate out of range")
    return method, coords
