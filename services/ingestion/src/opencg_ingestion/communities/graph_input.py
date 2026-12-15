"""The detection input: confirmed concepts and their confirmed, evidenced edges (design D1)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

# Concepts that are confirmed and not tombstoned.
_CONCEPTS_SQL = """
SELECT concept_id::text AS concept_id
FROM opencg.concept
WHERE tenant = $1 AND state = 'confirmed' AND tombstoned_at IS NULL
"""

# Confirmed edges between confirmed concepts with at least one *current* evidence
# row: the evidence still matches its entity's content hash and classification
# (add-graph-entitlement, design D10).
_EDGES_SQL = """
SELECT ed.from_concept_id::text AS a, ed.to_concept_id::text AS b
FROM opencg.relationship_edge ed
JOIN opencg.concept ca ON ca.concept_id = ed.from_concept_id
JOIN opencg.concept cb ON cb.concept_id = ed.to_concept_id
WHERE ed.tenant = $1 AND ed.state = 'confirmed' AND ed.tombstoned_at IS NULL
  AND ca.state = 'confirmed' AND ca.tombstoned_at IS NULL
  AND cb.state = 'confirmed' AND cb.tombstoned_at IS NULL
  AND EXISTS (
    SELECT 1
    FROM opencg.relationship_evidence ev
    JOIN opencg.entity en ON en.entity_id = ev.entity_id
    WHERE ev.edge_id = ed.edge_id
      AND ev.entity_content_hash IS NOT NULL
      AND ev.entity_content_hash = en.content_hash
      AND ev.entity_classification IS NOT DISTINCT FROM en.classification
  )
"""


@dataclass(frozen=True)
class GraphInput:
    concepts: tuple[str, ...]  # sorted, only concepts with at least one edge
    edges: tuple[tuple[str, str], ...]  # sorted, undirected, deduplicated, no self-loops
    fingerprint: str


def fingerprint(concepts: tuple[str, ...], edges: tuple[tuple[str, str], ...]) -> str:
    h = hashlib.sha256()
    for c in concepts:
        h.update(f"c:{c}\n".encode())
    for a, b in edges:
        h.update(f"e:{a}|{b}\n".encode())
    return h.hexdigest()


async def read_graph_input(conn: Any, tenant: str) -> GraphInput:
    """Read the graph. Parallel edges of different types count once; isolated concepts drop out."""
    confirmed = {r["concept_id"] for r in await conn.fetch(_CONCEPTS_SQL, tenant)}
    pairs: set[tuple[str, str]] = set()
    for row in await conn.fetch(_EDGES_SQL, tenant):
        a, b = row["a"], row["b"]
        if a == b or a not in confirmed or b not in confirmed:
            continue
        pairs.add((a, b) if a < b else (b, a))
    edges = tuple(sorted(pairs))
    nodes = tuple(sorted({n for pair in edges for n in pair}))
    return GraphInput(nodes, edges, fingerprint(nodes, edges))
