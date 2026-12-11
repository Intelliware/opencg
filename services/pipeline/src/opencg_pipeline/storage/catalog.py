"""Postgres-backed catalog access. Used by stage 3 (hybrid retrieval BM25)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import asyncpg

_AGE_SERVER_SETTINGS = {"search_path": 'ag_catalog, "$user", public'}


@dataclass
class CatalogHit:
    entity_id: str
    source: str
    source_uri: str
    title: str | None
    text: str
    score: float
    classification: str


class CatalogStore:
    def __init__(self, dsn: str) -> None:
        self._dsn = dsn
        self._pool: asyncpg.Pool | None = None

    async def connect(self) -> None:
        if self._pool is None:
            self._pool = await asyncpg.create_pool(
                self._dsn,
                min_size=1,
                max_size=8,
                server_settings=_AGE_SERVER_SETTINGS,
            )

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    def _require_pool(self) -> asyncpg.Pool:
        if self._pool is None:
            raise RuntimeError("CatalogStore.connect() must be called first")
        return self._pool

    async def insert_entity(self, *, tenant: str, **row: Any) -> None:
        sql = """
        INSERT INTO opencg.entity (
          entity_id, tenant, source, source_uri, source_revision,
          parent_entity_id, title, body, content_hash, classification,
          owner, metadata
        ) VALUES (
          $1, $2, $3, $4, $5,
          $6, $7, $8, $9, $10,
          $11, $12
        )
        ON CONFLICT (tenant, source, source_uri) DO UPDATE SET
          body = EXCLUDED.body,
          title = EXCLUDED.title,
          content_hash = EXCLUDED.content_hash,
          classification = EXCLUDED.classification,
          owner = EXCLUDED.owner,
          metadata = EXCLUDED.metadata,
          source_revision = EXCLUDED.source_revision,
          updated_at = now(),
          last_verified_at = now(),
          freshness_state = 'fresh',
          tombstoned_at = NULL
        """
        pool = self._require_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                sql,
                row["entity_id"],
                tenant,
                row["source"],
                row["source_uri"],
                row.get("source_revision"),
                row.get("parent_entity_id"),
                row.get("title"),
                row["body"],
                row["content_hash"],
                row.get("classification", "internal"),
                row.get("owner"),
                json.dumps(row.get("metadata") or {}),
            )

    async def get_entity(self, *, tenant: str, entity_id: str) -> dict[str, Any] | None:
        pool = self._require_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """SELECT entity_id::text, source, source_uri, title, body,
                          classification, content_hash, metadata, updated_at
                   FROM opencg.entity
                   WHERE tenant = $1 AND entity_id = $2 AND tombstoned_at IS NULL""",
                tenant,
                entity_id,
            )
            return dict(row) if row else None

    async def list_entities(
        self,
        *,
        tenant: str,
        source: str | None = None,
        classification: str | None = None,
        freshness_state: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        """Admin-side list with indexed filters. Returns (rows, total)."""
        pool = self._require_pool()
        # Build WHERE clause with optional filters; each filter only kicks in if
        # supplied, and they all reference indexed columns.
        clauses = ["tenant = $1"]
        params: list[Any] = [tenant]
        if source is not None:
            params.append(source)
            clauses.append(f"source = ${len(params)}")
        if classification is not None:
            params.append(classification)
            clauses.append(f"classification = ${len(params)}")
        if freshness_state is not None:
            params.append(freshness_state)
            clauses.append(f"freshness_state = ${len(params)}")
        where = " AND ".join(clauses)

        list_sql = f"""
        SELECT entity_id::text, tenant, source, source_uri, title,
               classification, freshness_state, updated_at, tombstoned_at
        FROM opencg.entity
        WHERE {where}
        ORDER BY updated_at DESC
        LIMIT ${len(params) + 1} OFFSET ${len(params) + 2}
        """
        count_sql = f"SELECT count(*) FROM opencg.entity WHERE {where}"

        async with pool.acquire() as conn:
            rows = await conn.fetch(list_sql, *params, limit, offset)
            total = await conn.fetchval(count_sql, *params)
        return [dict(r) for r in rows], int(total or 0)

    async def get_entity_with_lineage(
        self, *, tenant: str, entity_id: str
    ) -> dict[str, Any] | None:
        """Single entity for the admin detail page (tombstoned rows included).

        Returns the entity columns plus a `lineage` block with parent (if any)
        and children (chunks under this entity, if any).
        """
        pool = self._require_pool()
        entity_sql = """
        SELECT entity_id::text, tenant, source, source_uri, source_revision,
               parent_entity_id::text, title, body, content_hash, classification,
               freshness_state, metadata, created_at, updated_at, ingested_at,
               last_verified_at, tombstoned_at
        FROM opencg.entity
        WHERE tenant = $1 AND entity_id = $2
        """
        async with pool.acquire() as conn:
            row = await conn.fetchrow(entity_sql, tenant, entity_id)
            if row is None:
                return None
            data = dict(row)
            # metadata comes back as a JSON string from asyncpg — decode for the
            # response shape.
            if isinstance(data.get("metadata"), str):
                try:
                    data["metadata"] = json.loads(data["metadata"])
                except json.JSONDecodeError:
                    data["metadata"] = {}
            parent = None
            if data.get("parent_entity_id"):
                parent_row = await conn.fetchrow(
                    """SELECT entity_id::text, title, source_uri
                       FROM opencg.entity
                       WHERE tenant = $1 AND entity_id = $2""",
                    tenant,
                    data["parent_entity_id"],
                )
                if parent_row is not None:
                    parent = dict(parent_row)
            children = await conn.fetch(
                """SELECT entity_id::text, title, source_uri
                   FROM opencg.entity
                   WHERE tenant = $1 AND parent_entity_id = $2
                   ORDER BY (metadata->>'chunk_index')::int NULLS LAST, source_uri
                   LIMIT 500""",
                tenant,
                entity_id,
            )
            data["lineage"] = {
                "parent": parent,
                "children": [dict(c) for c in children],
            }
            return data

    async def tombstone(
        self, *, tenant: str, entity_id: str, on_conn: Any | None = None
    ) -> dict[str, Any] | None:
        """Soft delete. Idempotent — re-tombstoning preserves the original timestamp.

        `on_conn(conn)` runs in the same transaction after a successful update
        (the pipeline writes its access audit row there).
        """
        pool = self._require_pool()
        sql = """
        UPDATE opencg.entity
        SET tombstoned_at = COALESCE(tombstoned_at, now())
        WHERE tenant = $1 AND entity_id = $2
        RETURNING entity_id::text, tenant, source, source_uri, title,
                  classification, freshness_state, updated_at, tombstoned_at
        """
        async with pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(sql, tenant, entity_id)
            if row is not None and on_conn is not None:
                await on_conn(conn)
        return dict(row) if row else None

    async def live_entity_ids(self, *, tenant: str, entity_ids: list[str]) -> set[str]:
        """The subset of `entity_ids` that exist and are not tombstoned.

        Tombstoning never touches Qdrant, so anything served from the vector
        index must pass through this before it reaches a caller.
        """
        if not entity_ids:
            return set()
        pool = self._require_pool()
        sql = """
        SELECT entity_id::text
        FROM opencg.entity
        WHERE tenant = $1 AND entity_id = ANY($2::uuid[]) AND tombstoned_at IS NULL
        """
        async with pool.acquire() as conn:
            rows = await conn.fetch(sql, tenant, entity_ids)
        return {row["entity_id"] for row in rows}

    async def supersession_links(
        self, *, tenant: str, entity_ids: list[str]
    ) -> tuple[dict[str, dict[str, Any]], dict[str, list[str]]]:
        """Declared versions for retrieval candidates (add-supersession-aware-retrieval, D8).

        Returns (documents, successors): each candidate whose live document row declares
        a version key, mapped to that document's entity ID and declared keys; and each
        such document mapped to the live documents that supersede it under design D3.
        """
        if not entity_ids:
            return {}, {}
        pool = self._require_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(SUPERSESSION_DOCUMENTS_SQL, tenant, entity_ids)
            documents: dict[str, dict[str, Any]] = {}
            for row in rows:
                meta = row["metadata"]
                meta = json.loads(meta) if isinstance(meta, str) else dict(meta or {})
                documents[row["entity_id"]] = {
                    "document": row["document_id"],
                    **{k: meta[k] for k in VERSION_KEYS if k in meta},
                }
            linkable = sorted(
                {d["document"] for d in documents.values() if "doc_id" in d or "superseded_by" in d}
            )
            successors: dict[str, list[str]] = {}
            if linkable:
                for row in await conn.fetch(SUPERSESSION_LINKS_SQL, tenant, linkable):
                    successors.setdefault(row["document_id"], []).append(row["successor_id"])
        return documents, {doc: sorted(ids) for doc, ids in successors.items()}

    async def get_evidence_chunks(self, *, tenant: str, edge_id: str) -> list[dict[str, Any]]:
        """Return compact catalog references supporting a graph edge."""
        pool = self._require_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT entity.entity_id::text, entity.title, entity.source_uri
                FROM opencg.relationship_evidence evidence
                JOIN opencg.relationship_edge edge
                  ON edge.edge_id = evidence.edge_id
                JOIN opencg.entity entity
                  ON entity.entity_id = evidence.entity_id
                WHERE edge.tenant = $1 AND edge.edge_id = $2
                ORDER BY evidence.created_at, evidence.evidence_id
                """,
                tenant,
                edge_id,
            )
        return [dict(row) for row in rows]

    async def lexical_search(
        self,
        *,
        tenant: str,
        query: str,
        limit: int,
        chunks_only: bool = True,
        english: bool = True,
        filters: dict[str, list[str]] | None = None,
    ) -> list[CatalogHit]:
        """The keyword leg of hybrid retrieval: Postgres full-text search plus trigrams.

        - `chunks_only` leaves out whole-document rows (`parent_entity_id IS NULL`),
          whose chunks are indexed in their own right; the dense leg only ever
          returns chunks.
        - `english` matches ANY of the query's English lexemes against the stored,
          title-weighted `search_tsv` column (080_retrieval_fts.sql), and ranks by
          the number of distinct query lexemes matched, then ts_rank_cd. Off, it is
          the original 'simple' configuration, all terms.
        - `filters` maps `source` / `classification` to allowed values.
        """
        pool = self._require_pool()
        sql, args = lexical_search_sql(
            tenant=tenant,
            query=query,
            limit=limit,
            chunks_only=chunks_only,
            english=english,
            filters=filters,
        )
        async with pool.acquire() as conn:
            rows = await conn.fetch(sql, *args)
        return [
            CatalogHit(
                entity_id=r["entity_id"],
                source=r["source"],
                source_uri=r["source_uri"],
                title=r["title"],
                text=r["body"],
                score=float(r["rank"] or 0.0),
                classification=r["classification"],
            )
            for r in rows
        ]


# The query's English lexemes, and a tsquery matching any of them. The tsquery is
# built by casting quoted text, which takes each lexeme as it is: to_tsquery
# would parse a quoted lexeme again and split a URL or path lexeme into a
# phrase. A query with no lexemes (only stop words) gives NULL: no full-text
# match, and the trigram fallback still runs.
_ANY_TERM_TSQUERY = r"""
SELECT lexemes,
       CASE WHEN lexemes IS NULL THEN NULL
            ELSE array_to_string(ARRAY(
                   SELECT '''' || replace(replace(l, '\', '\\'), '''', '''''') || ''''
                   FROM unnest(lexemes) AS l), ' | ')::tsquery
       END
FROM (SELECT array_agg(lexeme) AS lexemes
      FROM unnest(tsvector_to_array(to_tsvector('english', $2))) AS lexeme) AS s
"""

_SIMPLE_TSQUERY = "SELECT NULL::text[], plainto_tsquery('simple', $2)"
_SIMPLE_VECTOR = "to_tsvector('simple', coalesce(title,'') || ' ' || body)"

# How many distinct query lexemes a row contains. With an any-term query,
# ts_rank_cd counts every occurrence, so a row repeating one term would outrank
# a row containing two different terms; this count is ranked first.
_MATCHED_TERMS = "length(search_tsv) - length(ts_delete(search_tsv, (SELECT lexemes FROM q)))"


def lexical_search_sql(
    *,
    tenant: str,
    query: str,
    limit: int,
    chunks_only: bool,
    english: bool,
    filters: dict[str, list[str]] | None,
) -> tuple[str, list[Any]]:
    """The keyword-leg SQL and its arguments (split out so tests can check it)."""
    if english:
        tsq, vector = _ANY_TERM_TSQUERY, "search_tsv"
        order = "coalesce(" + _MATCHED_TERMS + ", 0) DESC, rank DESC NULLS LAST"
    else:
        tsq, vector = _SIMPLE_TSQUERY, _SIMPLE_VECTOR
        order = "rank DESC NULLS LAST"
    args: list[Any] = [tenant, query, limit]
    where = ["tenant = $1", "tombstoned_at IS NULL"]
    if chunks_only:
        where.append("parent_entity_id IS NOT NULL")
    for column in ("source", "classification"):
        values = (filters or {}).get(column)
        if values:
            args.append(list(values))
            where.append(f"{column} = ANY(${len(args)}::text[])")
    # Bare `title`, not coalesce(title, ''), so the title trigram index applies.
    where.append(f"({vector} @@ (SELECT tsq FROM q) OR body % $2 OR title % $2)")
    sql = (
        f"WITH q(lexemes, tsq) AS ({tsq.strip()})\n"
        "SELECT entity_id::text, source, source_uri, title, body, classification,\n"
        f"       ts_rank_cd({vector}, (SELECT tsq FROM q)) AS rank\n"
        "FROM opencg.entity\n"
        "WHERE " + "\n  AND ".join(where) + "\n"
        f"ORDER BY {order}\n"
        "LIMIT $3"
    )
    return sql, args


# --- Supersession lookup (add-supersession-aware-retrieval, design D3 and D8) ---------

VERSION_KEYS = ("doc_id", "version", "effective", "supersedes", "superseded_by")

# Each candidate's live document row (the candidate itself for a document row), when
# it declares a version key.
SUPERSESSION_DOCUMENTS_SQL = """
SELECT e.entity_id::text AS entity_id, d.entity_id::text AS document_id, d.metadata
FROM opencg.entity e
JOIN opencg.entity d ON d.entity_id = coalesce(e.parent_entity_id, e.entity_id)
WHERE e.tenant = $1 AND e.entity_id = ANY($2::uuid[])
  AND d.tenant = $1 AND d.parent_entity_id IS NULL AND d.tombstoned_at IS NULL
  AND (d.metadata ? 'doc_id' OR d.metadata ? 'supersedes' OR d.metadata ? 'superseded_by')
"""

# The live documents that supersede each given document: named by its `superseded_by`,
# or naming it in their `supersedes`; same tenant, source, repository (the non-empty
# authority of a scheme:// URI) and classification; never itself, never a mutual claim. Containment
# (@>) on document rows lets entity_document_metadata_ix serve both branches.
SUPERSESSION_LINKS_SQL = """
WITH d AS (
  SELECT entity_id, source, classification, metadata,
         CASE WHEN source_uri ~ '^[^/]+://' THEN split_part(source_uri, '/', 3) ELSE '' END
           AS repo
  FROM opencg.entity
  WHERE tenant = $1 AND entity_id = ANY($2::uuid[])
),
pairs AS (
  SELECT d.entity_id AS document_id, s.entity_id AS successor_id
  FROM d
  CROSS JOIN LATERAL jsonb_array_elements_text(
    CASE WHEN jsonb_typeof(d.metadata->'superseded_by') = 'array'
         THEN d.metadata->'superseded_by' ELSE '[]'::jsonb END
  ) AS ref(doc_id)
  JOIN opencg.entity s
    ON s.tenant = $1 AND s.parent_entity_id IS NULL
   AND s.metadata @> jsonb_build_object('doc_id', ref.doc_id)
  UNION
  SELECT d.entity_id, s.entity_id
  FROM d
  JOIN opencg.entity s
    ON s.tenant = $1 AND s.parent_entity_id IS NULL
   AND s.metadata @> jsonb_build_object('supersedes', jsonb_build_array(d.metadata->>'doc_id'))
  WHERE d.metadata->>'doc_id' IS NOT NULL
)
SELECT p.document_id::text AS document_id, p.successor_id::text AS successor_id
FROM pairs p
JOIN d ON d.entity_id = p.document_id
JOIN opencg.entity s ON s.entity_id = p.successor_id
WHERE s.tombstoned_at IS NULL
  AND d.repo <> ''
  AND s.entity_id <> d.entity_id
  AND s.source = d.source
  AND s.classification = d.classification
  AND s.source_uri ~ '^[^/]+://'
  AND split_part(s.source_uri, '/', 3) = d.repo
  AND NOT coalesce(d.metadata->'supersedes' ? (s.metadata->>'doc_id'), false)
  AND NOT coalesce(s.metadata->'superseded_by' ? (d.metadata->>'doc_id'), false)
"""
