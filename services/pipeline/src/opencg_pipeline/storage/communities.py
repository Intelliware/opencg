"""Stored community rows for the read side (add-graph-communities, design D5 to D7).

These reads return stored rows only; nothing here decides visibility. Every
route passes what they return through `graph/communities.py`, which puts the
members, intra-community edges and summary sources into one entitlement
decision before anything reaches a caller.
"""

from __future__ import annotations

import uuid
from typing import Any


def _uuids(values: list[str]) -> list[str]:
    out = []
    for value in values:
        try:
            uuid.UUID(str(value))
        except ValueError:
            continue
        out.append(str(value))
    return out


class CommunityStoreMixin:
    """Mixed into `GraphStore`; uses its `_require_pool`."""

    _require_pool: Any

    async def current_community_run(self, *, tenant: str) -> dict[str, Any] | None:
        """The tenant's current successful run (`run_id`, `finished_at`), or None."""
        async with self._require_pool().acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT run_id::text, finished_at
                FROM opencg.community_run
                WHERE tenant = $1 AND is_current AND status = 'succeeded'
                """,
                tenant,
            )
        return dict(row) if row else None

    async def community_window(self, *, tenant: str, run_id: str, limit: int) -> list[str]:
        """The first `limit` stored communities of a run, in `community_id` order (D6)."""
        async with self._require_pool().acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT community_id::text
                FROM opencg.community
                WHERE run_id = $1::uuid AND tenant = $2
                ORDER BY community_id
                LIMIT $3
                """,
                run_id,
                tenant,
                limit,
            )
        return [row["community_id"] for row in rows]

    async def communities_of_concepts(
        self, *, tenant: str, run_id: str, concept_ids: list[str]
    ) -> dict[str, str]:
        """Stored community id by concept id, for the concepts that have one."""
        concept_ids = _uuids(concept_ids)
        if not concept_ids:
            return {}
        async with self._require_pool().acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT m.concept_id::text, m.community_id::text
                FROM opencg.community_member m
                JOIN opencg.community c
                  ON c.run_id = m.run_id AND c.community_id = m.community_id
                WHERE m.run_id = $1::uuid AND c.tenant = $2
                  AND m.concept_id = ANY($3::uuid[])
                """,
                run_id,
                tenant,
                concept_ids,
            )
        return {row["concept_id"]: row["community_id"] for row in rows}

    async def load_communities(
        self,
        *,
        tenant: str,
        run_id: str,
        community_ids: list[str],
        summaries: bool,
    ) -> dict[str, dict[str, Any]]:
        """Members, confirmed intra-community edges and (optionally) summaries.

        Returns `{community_id: {"size", "members", "edges", "summary"}}`.
        `size` is the stored member count at run time; `members` are concept
        rows (any state, the caller drops non-confirmed ones); `edges` are
        confirmed edges whose two ends are members of the same community;
        `summary` is `{"summary", "source_count", "sources": [...]}` or None.
        """
        ids = list(dict.fromkeys(community_ids))
        out: dict[str, dict[str, Any]] = {}
        if not ids:
            return out
        async with self._require_pool().acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT community_id::text, size
                FROM opencg.community
                WHERE run_id = $1::uuid AND tenant = $2 AND community_id = ANY($3::uuid[])
                """,
                run_id,
                tenant,
                ids,
            )
            for row in rows:
                out[row["community_id"]] = {
                    "size": row["size"],
                    "members": [],
                    "edges": [],
                    "summary": None,
                }
            if not out:
                return out
            found = list(out)
            members = await conn.fetch(
                """
                SELECT m.community_id::text, c.concept_id::text, c.tenant, c.name,
                       c.dedupe_key, c.state, c.confidence, c.aliases, c.symbol_id,
                       c.symbol_kind, c.updated_at, c.tombstoned_at, c.kind_id::text
                FROM opencg.community_member m
                JOIN opencg.concept c ON c.concept_id = m.concept_id
                WHERE m.run_id = $1::uuid AND m.community_id = ANY($2::uuid[])
                  AND c.tenant = $3
                ORDER BY c.concept_id
                """,
                run_id,
                found,
                tenant,
            )
            for row in members:
                data = dict(row)
                out[data.pop("community_id")]["members"].append(data)
            edges = await conn.fetch(
                """
                SELECT ma.community_id::text, e.edge_id::text, e.tenant, e.type,
                       e.from_concept_id::text, e.to_concept_id::text, e.state,
                       e.confidence, e.extractor_version, e.created_at, e.updated_at,
                       e.tombstoned_at
                FROM opencg.relationship_edge e
                JOIN opencg.community_member ma
                  ON ma.run_id = $1::uuid AND ma.concept_id = e.from_concept_id
                JOIN opencg.community_member mb
                  ON mb.run_id = $1::uuid AND mb.concept_id = e.to_concept_id
                 AND mb.community_id = ma.community_id
                WHERE ma.community_id = ANY($2::uuid[]) AND e.tenant = $3
                  AND e.state = 'confirmed'
                ORDER BY e.edge_id
                """,
                run_id,
                found,
                tenant,
            )
            for row in edges:
                data = dict(row)
                out[data.pop("community_id")]["edges"].append(data)
            if summaries:
                rows = await conn.fetch(
                    """
                    SELECT community_id::text, summary, source_count
                    FROM opencg.community_summary
                    WHERE run_id = $1::uuid AND community_id = ANY($2::uuid[])
                      AND tenant = $3
                    """,
                    run_id,
                    found,
                    tenant,
                )
                for row in rows:
                    out[row["community_id"]]["summary"] = {
                        "summary": row["summary"],
                        "source_count": row["source_count"],
                        "sources": [],
                    }
                sources = await conn.fetch(
                    """
                    SELECT community_id::text, entity_id::text, entity_content_hash,
                           entity_classification
                    FROM opencg.community_summary_source
                    WHERE run_id = $1::uuid AND community_id = ANY($2::uuid[])
                    """,
                    run_id,
                    found,
                )
                for row in sources:
                    data = dict(row)
                    summary = out[data.pop("community_id")]["summary"]
                    if summary is not None:
                        summary["sources"].append(data)
        return out
