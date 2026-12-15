"""Shared helpers (token estimation, hashing)."""

from __future__ import annotations

import hashlib
import math
from collections.abc import Iterable


def estimate_tokens(text: str, *, tokens_per_char: float = 0.25) -> int:
    """Rough token count when no real tokenizer is wired in."""
    if not text:
        return 0
    return max(1, math.ceil(len(text) * tokens_per_char))


def reciprocal_rank_fusion(
    ranked_lists: list[list[str]], *, k: int = 60, weights: list[float] | None = None
) -> dict[str, float]:
    """RRF fusion: combine multiple ranked lists into a single score map.

    `weights` (one per list, default all 1.0) multiplies each list's contribution;
    with none, or all 1.0, the scores are those of unweighted fusion.
    """
    if weights is not None and len(weights) != len(ranked_lists):
        raise ValueError("weights must have one entry per ranked list")
    scores: dict[str, float] = {}
    for i, ranking in enumerate(ranked_lists):
        weight = 1.0 if weights is None else weights[i]
        for rank, eid in enumerate(ranking):
            contribution = 1.0 / (k + rank + 1)
            scores[eid] = scores.get(eid, 0.0) + (
                contribution if weight == 1.0 else weight * contribution
            )
    return scores


def hash_context(fragments: list[dict]) -> str:
    """Deterministic hash of an ordered fragment list — feeds final_context_hash."""
    h = hashlib.sha256()
    for f in fragments:
        h.update(f["entity_id"].encode())
        h.update(b"\0")
        h.update(str(f.get("score", 0.0)).encode())
        h.update(b"\0")
        h.update(f.get("text", "").encode())
        h.update(b"\x1e")
    return h.hexdigest()


def sha256_text(text: str) -> str:
    """Lowercase 64-character hex SHA-256 of UTF-8 fragment text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def snapshot_fingerprint(
    profile_fingerprint: str | None,
    collections: Iterable[str],
    candidates: Iterable[tuple[str, float]],
) -> str:
    """Deterministic `rs1:<sha256>` fingerprint of the retrieval's candidate list."""
    h = hashlib.sha256()
    h.update(b"rs1\0")
    h.update((profile_fingerprint or "").encode("utf-8"))
    h.update(b"\x1e")
    for coll in sorted(set(collections)):
        h.update(coll.encode("utf-8"))
        h.update(b"\0")
    h.update(b"\x1e")
    for entity_id, score in candidates:
        h.update(str(entity_id).encode("utf-8"))
        h.update(b"\0")
        h.update(str(float(score)).encode("utf-8"))
        h.update(b"\x1e")
    return f"rs1:{h.hexdigest()}"
