"""Stable community IDs across runs: greedy Jaccard matching (design D4)."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping, Sequence

MATCH_THRESHOLD = 0.5


def match_ids(
    new: Sequence[frozenset[str]],
    old: Mapping[str, frozenset[str]],
    *,
    new_id: Callable[[], str] = lambda: str(uuid.uuid4()),
    threshold: float = MATCH_THRESHOLD,
) -> list[str]:
    """An ID per new community: an old one when overlap >= threshold, else a fresh one.

    Pairs are taken from the highest Jaccard overlap down; each old ID is used once.
    Ties break on the old ID, then the new community's index, so the result is
    deterministic.
    """
    scored: list[tuple[float, str, int]] = []
    for i, members in enumerate(new):
        for old_id, old_members in old.items():
            inter = len(members & old_members)
            if inter:
                scored.append((inter / len(members | old_members), old_id, i))
    scored.sort(key=lambda t: (-t[0], t[1], t[2]))
    assigned: dict[int, str] = {}
    used: set[str] = set()
    for score, old_id, i in scored:
        if score < threshold:
            break
        if i in assigned or old_id in used:
            continue
        assigned[i] = old_id
        used.add(old_id)
    return [assigned.get(i) or new_id() for i in range(len(new))]
