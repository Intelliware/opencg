"""Postgres-backed catalog access. Used by stage 3 (hybrid retrieval BM25)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, NamedTuple

import asyncpg

_AGE_SERVER_SETTINGS = {"search_path": 'ag_catalog, "$user", public'}

# Coverage's term support: the query's English lexemes in query order (stop words
# have none; a hyphenated word or a URL is judged by its parts, not as a whole; one
# entry per stem, under its first spelling), and how many of the texts contain each.
TERM_SUPPORT_SQL = """
WITH terms AS (
  SELECT DISTINCT ON (d.lexemes[1]) d.token, d.lexemes[1] AS lexeme, d.ord
  FROM ts_debug('english', $1) WITH ORDINALITY
       AS d(alias, description, token, dictionaries, dictionary, lexemes, ord)
  WHERE cardinality(d.lexemes) > 0
    AND d.alias NOT IN ('asciihword', 'hword', 'numhword', 'url')
  ORDER BY d.lexemes[1], d.ord
), picked AS (SELECT token, lexeme, ord FROM terms ORDER BY ord LIMIT $3),
fragments AS (
  SELECT tsvector_to_array(to_tsvector('english', f)) AS lexemes
  FROM unnest($2::text[]) AS f
)
SELECT p.token, count(fr.lexemes) AS fragments
FROM picked p LEFT JOIN fragments fr ON p.lexeme = ANY(fr.lexemes)
GROUP BY p.token, p.ord
ORDER BY p.ord
"""


@dataclass
class CatalogHit:
    entity_id: str
    source: str
    source_uri: str
    title: str | None
    text: str
    score: float
    classification: str
    tenant: str = ""


class EntityState(NamedTuple):
    """One catalogue row's tenant, tombstone and classification (no content)."""

    tenant: str
    tombstoned_at: datetime | None
    classification: str


# An admin-edited description survives re-ingest (add-entity-descriptions, D16).
_EDITED = "opencg.entity.metadata->>'description_source' = 'edited'"
_KEEP_EDIT = """(EXCLUDED.metadata - 'description_source') || jsonb_build_object(
                 'description_source', 'edited',
                 'description_derived_source', EXCLUDED.metadata->'description_source',
                 'description_edited_by', opencg.entity.metadata->'description_edited_by',
                 'description_edited_at', opencg.entity.metadata->'description_edited_at')"""

_EDIT_KEYS = ("description_derived_source", "description_edited_by", "description_edited_at")


# The entity list item's columns (EntityListItem).
@dataclass(frozen=True)
class EntityWrite:
    """What `insert_entity` found: the stored hash before the write (None when new)."""

    previous_hash: str | None
    changed: bool

    @property
    def created(self) -> bool:
        return self.previous_hash is None

    def __bool__(self) -> bool:
        return self.changed


_LIST_COLUMNS = """entity_id::text, tenant, source, source_uri, title,
               classification, freshness_state, updated_at, tombstoned_at,
               description, owner, metadata->'front_matter'->>'doc_type' AS doc_type,
               quality_score, quality_rating_count"""

# Entity list orders (`GET /entities?sort=`). `quality`: highest first, unrated last.
LIST_ORDERS = {
    "updated": "updated_at DESC, entity_id",
    "quality": "quality_score DESC NULLS LAST, updated_at DESC, entity_id",
}

# The quality score (add-document-understanding D7): the mean of each principal's
# latest score on the entity's current understanding text, and their number.
# $1 tenant, $2 entity_id, $3 understanding_hash (NULL gives null and 0).
_RECOMPUTE_QUALITY_SQL = """
WITH latest AS (
  SELECT DISTINCT ON (principal_id) principal_id, score
  FROM opencg.understanding_rating
  WHERE tenant = $1 AND entity_id = $2 AND understanding_hash = $3
  ORDER BY principal_id, created_at DESC
)
UPDATE opencg.entity
SET quality_score = (SELECT round(avg(score)::numeric, 2) FROM latest),
    quality_rating_count = (SELECT count(*) FROM latest)
WHERE tenant = $1 AND entity_id = $2
RETURNING quality_score, quality_rating_count
"""

_MY_RATING_SQL = """
SELECT score, comment, created_at
FROM opencg.understanding_rating
WHERE tenant = $1 AND entity_id = $2 AND understanding_hash = $3 AND principal_id = $4
ORDER BY created_at DESC
LIMIT 1
"""


def understanding_hash(text: str) -> str:
    """SHA-256 of an understanding's text: what a rating is tied to."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class RatingConflict(Exception):
    """The entity can't be rated: `not_a_document`, `tombstoned` or `no_understanding`."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


async def store_understanding_on(
    conn: Any, *, tenant: str, entity_id: str, text: str, meta: dict[str, Any]
) -> bool:
    """Write an understanding on `conn` (in its own transaction); False when the row is gone.

    When the text's hash differs from the stored one, the quality score is
    recomputed from ratings of the new text: normally none, so null and 0. The
    older ratings stay in the table (D7).
    """
    new_hash = meta.get("understanding_hash") or understanding_hash(text)
    meta = {**meta, "understanding_hash": new_hash}
    async with conn.transaction():
        current = await conn.fetchrow(
            """SELECT understanding_meta->>'understanding_hash' AS understanding_hash
               FROM opencg.entity
               WHERE tenant = $1 AND entity_id = $2
               FOR UPDATE""",
            tenant,
            entity_id,
        )
        if current is None:
            return False
        await conn.execute(
            """UPDATE opencg.entity
               SET understanding = $3, understanding_meta = $4::jsonb
               WHERE tenant = $1 AND entity_id = $2""",
            tenant,
            entity_id,
            text,
            json.dumps(meta),
        )
        if current["understanding_hash"] != new_hash:
            await conn.fetchrow(_RECOMPUTE_QUALITY_SQL, tenant, entity_id, new_hash)
    return True


async def record_understanding_failure_on(
    conn: Any, *, tenant: str, entity_id: str, reason: str
) -> None:
    """Note the last failed attempt in `understanding_meta`; the text is left as it is."""
    await conn.execute(
        """UPDATE opencg.entity
           SET understanding_meta = coalesce(understanding_meta, '{}'::jsonb)
                                    || jsonb_build_object('last_error', $3::text,
                                                          'last_error_at', now())
           WHERE tenant = $1 AND entity_id = $2""",
        tenant,
        entity_id,
        reason,
    )


def _decode_metadata(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return {}
    return dict(value) if isinstance(value, dict) else {}


def edited_metadata(
    metadata: dict[str, Any], text: str | None, *, principal: str, edited_at: str
) -> tuple[str | None, dict[str, Any]]:
    """(new description, new metadata) for an edit (`text`) or a reset (`None`)."""
    meta = dict(metadata)
    edited = meta.get("description_source") == "edited"
    if text is None:
        if not edited:
            # Nothing to reset: the description is already the rule's text.
            return meta.get("description_derived"), meta
        derived_source = meta.get("description_derived_source")
        for key in _EDIT_KEYS:
            meta.pop(key, None)
        if derived_source:
            meta["description_source"] = derived_source
        else:
            meta.pop("description_source", None)
        return meta.get("description_derived"), meta
    if not edited:
        meta["description_derived_source"] = meta.get("description_source")
    meta["description_source"] = "edited"
    meta["description_edited_by"] = principal
    meta["description_edited_at"] = edited_at
    return text, meta


_SWEEP_COMMON = """
  tenant = $1 AND tombstoned_at IS NULL
  AND last_verified_at {cmp} now() - make_interval(
        days => COALESCE(($3::jsonb ->> source)::int, $2))
"""

_SWEEP_TO_STALE_SQL = (
    "UPDATE opencg.entity SET freshness_state = 'stale' WHERE freshness_state = 'fresh' AND"
    + _SWEEP_COMMON.format(cmp="<")
    + "RETURNING 1"
)
_SWEEP_TO_FRESH_SQL = (
    "UPDATE opencg.entity SET freshness_state = 'fresh' WHERE freshness_state = 'stale' AND"
    + _SWEEP_COMMON.format(cmp=">=")
    + "RETURNING 1"
)

_RECENT_DOCUMENTS_SQL = """
SELECT e.entity_id::text, e.source, e.source_uri, e.title, e.content_hash
FROM opencg.entity e
WHERE e.tenant = $1 AND e.parent_entity_id IS NULL AND e.tombstoned_at IS NULL
  AND e.updated_at >= now() - make_interval(hours => $4)
  AND NOT EXISTS (
    SELECT 1 FROM opencg.enrichment_job_state j
    WHERE j.tenant = e.tenant AND j.entity_id = e.entity_id AND j.job = $2
      AND j.content_hash = e.content_hash AND j.job_version = $3
      AND j.status IN ('ok', 'skipped'))
ORDER BY e.updated_at ASC
LIMIT $5
"""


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

    async def insert_entity(self, *, tenant: str, **row: Any) -> EntityWrite:
        """Upsert one entity and report what the row was before.

        `EntityWrite.previous_hash` is the stored `content_hash` (None for a new
        row), read under the row lock in the same transaction, so a caller can
        tell a new, changed and unchanged document apart (add-background-enrichment
        D5). `EntityWrite.changed` is True when an existing row's content or
        classification changed, and is also the instance's truthiness.

        A change deletes the entity's graph contributions (`concept_source`,
        `relationship_evidence`, `entity_graph_state`) in the same transaction, so
        nothing extracted from the old revision survives a failed re-extraction
        (add-graph-entitlement, design D10).

        A row whose description an admin edited (`metadata.description_source =
        'edited'`) keeps its description and edit keys; the rule's text still
        refreshes `metadata.description_derived`, and the rule's source is kept
        in `description_derived_source` for a later reset (add-entity-descriptions D16).
        """
        classification = row.get("classification", "internal")
        sql = f"""
        INSERT INTO opencg.entity (
          entity_id, tenant, source, source_uri, source_revision,
          parent_entity_id, title, body, content_hash, classification,
          owner, metadata, description
        ) VALUES (
          $1, $2, $3, $4, $5,
          $6, $7, $8, $9, $10,
          $11, $12, $13
        )
        ON CONFLICT (tenant, source, source_uri) DO UPDATE SET
          body = EXCLUDED.body,
          title = EXCLUDED.title,
          content_hash = EXCLUDED.content_hash,
          classification = EXCLUDED.classification,
          owner = EXCLUDED.owner,
          description = CASE WHEN {_EDITED}
                             THEN opencg.entity.description
                             ELSE EXCLUDED.description END,
          metadata = CASE WHEN {_EDITED}
                          THEN {_KEEP_EDIT}
                          ELSE EXCLUDED.metadata END,
          source_revision = EXCLUDED.source_revision,
          updated_at = now(),
          last_verified_at = now(),
          freshness_state = 'fresh',
          tombstoned_at = NULL
        """
        pool = self._require_pool()
        async with pool.acquire() as conn, conn.transaction():
            previous = await conn.fetchrow(
                """
                SELECT entity_id::text, content_hash, classification
                FROM opencg.entity
                WHERE tenant = $1 AND source = $2 AND source_uri = $3
                FOR UPDATE
                """,
                tenant,
                row["source"],
                row["source_uri"],
            )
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
                classification,
                row.get("owner"),
                json.dumps(row.get("metadata") or {}),
                row.get("description"),
            )
            changed = previous is not None and (
                previous["content_hash"] != row["content_hash"]
                or previous["classification"] != classification
            )
            if changed:
                await delete_graph_contributions(conn, previous["entity_id"])
        return EntityWrite(
            previous_hash=previous["content_hash"] if previous is not None else None,
            changed=changed,
        )

    async def sweep_freshness(
        self, *, tenant: str, per_source_days: dict[str, int], default_days: int
    ) -> tuple[int, int]:
        """Move live entities between `fresh` and `stale`; return (to_stale, to_fresh).

        The threshold is `per_source_days[source]`, else `default_days`. `unknown`
        and tombstoned rows are never touched (add-background-enrichment D1).
        """
        thresholds = json.dumps(per_source_days)
        pool = self._require_pool()
        async with pool.acquire() as conn:
            stale = await conn.fetch(_SWEEP_TO_STALE_SQL, tenant, default_days, thresholds)
            fresh = await conn.fetch(_SWEEP_TO_FRESH_SQL, tenant, default_days, thresholds)
        return len(stale), len(fresh)

    async def recent_documents_for_job(
        self,
        *,
        tenant: str,
        job: str,
        job_version: str,
        recent_hours: int,
        limit: int,
    ) -> list[dict[str, Any]]:
        """Live parent documents updated within `recent_hours` with no `ok` or
        `skipped` job-state row at their current hash and `job_version`, oldest first."""
        pool = self._require_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                _RECENT_DOCUMENTS_SQL, tenant, job, job_version, recent_hours, limit
            )
        return [dict(r) for r in rows]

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
        quality_max: float | None = None,
        sort: str = "updated",
        classifications: Iterable[str],
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        """Admin-side list with indexed filters. Returns (rows, total).

        Only rows whose classification is in `classifications` (the caller's
        entitled set, from OPA) are eligible, so every page is full while
        visible rows remain and `total` counts visible rows only. `entity_id`
        breaks `updated_at` ties so pages never overlap or skip.

        `quality_max` keeps rows whose quality score is at or below it (unrated
        rows have none, so they drop out); `sort` is a key of `LIST_ORDERS`.
        """
        pool = self._require_pool()
        # Build WHERE clause with optional filters; each filter only kicks in if
        # supplied, and they all reference indexed columns
        # (`entity_classification_ix` serves the entitled set).
        clauses = ["tenant = $1", "classification = ANY($2::text[])"]
        params: list[Any] = [tenant, sorted(classifications)]
        if source is not None:
            params.append(source)
            clauses.append(f"source = ${len(params)}")
        if classification is not None:
            params.append(classification)
            clauses.append(f"classification = ${len(params)}")
        if freshness_state is not None:
            params.append(freshness_state)
            clauses.append(f"freshness_state = ${len(params)}")
        if quality_max is not None:
            params.append(quality_max)
            clauses.append(f"quality_score <= ${len(params)}")
        where = " AND ".join(clauses)
        order = LIST_ORDERS[sort]

        list_sql = f"""
        SELECT {_LIST_COLUMNS}
        FROM opencg.entity
        WHERE {where}
        ORDER BY {order}
        LIMIT ${len(params) + 1} OFFSET ${len(params) + 2}
        """
        count_sql = f"SELECT count(*) FROM opencg.entity WHERE {where}"

        async with pool.acquire() as conn:
            rows = await conn.fetch(list_sql, *params, limit, offset)
            total = await conn.fetchval(count_sql, *params)
        return [dict(r) for r in rows], int(total or 0)

    async def count_entities_by_source(
        self, *, tenant: str, classifications: Iterable[str]
    ) -> list[dict[str, Any]]:
        """Entity counts per source over the caller's entitled classifications.

        Counts the same rows as an unfiltered `list_entities` (tombstoned rows
        included), sorted by count descending, then source.
        """
        pool = self._require_pool()
        sql = """
        SELECT source, count(*) AS count
        FROM opencg.entity
        WHERE tenant = $1 AND classification = ANY($2::text[])
        GROUP BY source
        ORDER BY count DESC, source
        """
        async with pool.acquire() as conn:
            rows = await conn.fetch(sql, tenant, sorted(classifications))
        return [{"source": r["source"], "count": int(r["count"])} for r in rows]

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
               last_verified_at, tombstoned_at, description, owner,
               metadata->'front_matter'->>'doc_type' AS doc_type,
               understanding, understanding_meta, quality_score, quality_rating_count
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
            data["metadata"] = _decode_metadata(data.get("metadata"))
            if data.get("understanding_meta") is not None:
                data["understanding_meta"] = _decode_metadata(data["understanding_meta"])
            parent = None
            if data.get("parent_entity_id"):
                parent_row = await conn.fetchrow(
                    """SELECT entity_id::text, title, source_uri, description
                       FROM opencg.entity
                       WHERE tenant = $1 AND entity_id = $2""",
                    tenant,
                    data["parent_entity_id"],
                )
                if parent_row is not None:
                    parent = dict(parent_row)
            children = await conn.fetch(
                """SELECT entity_id::text, title, source_uri, description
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

    async def get_entity_access_fields(
        self, *, tenant: str, entity_id: str
    ) -> dict[str, Any] | None:
        """Minimal fields for an entitlement check, tombstoned rows included.

        Returns no title or body so nothing sensitive is loaded before the
        policy decides.
        """
        pool = self._require_pool()
        sql = """
        SELECT entity_id::text, tenant, classification, source, source_uri
        FROM opencg.entity
        WHERE tenant = $1 AND entity_id = $2
        """
        async with pool.acquire() as conn:
            row = await conn.fetchrow(sql, tenant, entity_id)
        return dict(row) if row is not None else None

    async def tombstone(
        self,
        *,
        tenant: str,
        entity_id: str,
        expected_classification: str | None = None,
        on_conn: Any | None = None,
        written_before: datetime | None = None,
    ) -> dict[str, Any] | None:
        """Soft delete. Idempotent — re-tombstoning preserves the original timestamp.

        When `expected_classification` is given, the update matches only if the
        row still holds that classification; otherwise nothing changes and `None`
        is returned. `on_conn(conn)` runs in the same transaction after a
        successful update (the pipeline writes its access audit row there). With
        `written_before`, only a live row last written before that time is
        tombstoned, so a row another writer touched since is left alone and gets
        no audit row.
        """
        pool = self._require_pool()
        args: list[Any] = [tenant, entity_id]
        where = "tenant = $1 AND entity_id = $2"
        if expected_classification is not None:
            args.append(expected_classification)
            where += f" AND classification = ${len(args)}"
        if written_before is not None:
            args.append(written_before)
            where += f" AND tombstoned_at IS NULL AND updated_at < ${len(args)}"
        sql = f"""
        UPDATE opencg.entity
        SET tombstoned_at = COALESCE(tombstoned_at, now())
        WHERE {where}
        RETURNING {_LIST_COLUMNS}
        """
        async with pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(sql, *args)
            if row is not None and on_conn is not None:
                await on_conn(conn)
        return dict(row) if row else None

    async def live_child_ids(self, *, tenant: str, parent_entity_id: str) -> list[str]:
        """The live (not tombstoned) chunks under one parent entity."""
        pool = self._require_pool()
        sql = """
        SELECT entity_id::text
        FROM opencg.entity
        WHERE tenant = $1 AND parent_entity_id = $2::uuid AND tombstoned_at IS NULL
        ORDER BY entity_id
        """
        async with pool.acquire() as conn:
            rows = await conn.fetch(sql, tenant, parent_entity_id)
        return [row["entity_id"] for row in rows]

    async def edit_description(
        self,
        *,
        tenant: str,
        entity_id: str,
        text: str | None,
        principal: str,
        correlation_id: str | None,
        on_conn: Any | None = None,
    ) -> dict[str, Any] | None:
        """Set an entity's description (`text`) or reset it to the rule's text (`None`).

        The update and its `entity_edit_log` row share one transaction, as does
        `on_conn(conn)` (the pipeline's access audit row). Returns the updated
        list item, or None when the row doesn't exist. Last write wins.
        """
        pool = self._require_pool()
        async with pool.acquire() as conn, conn.transaction():
            current = await conn.fetchrow(
                """SELECT description, metadata
                   FROM opencg.entity
                   WHERE tenant = $1 AND entity_id = $2
                   FOR UPDATE""",
                tenant,
                entity_id,
            )
            if current is None:
                return None
            old = current["description"]
            new, metadata = edited_metadata(
                _decode_metadata(current["metadata"]),
                text,
                principal=principal,
                edited_at=datetime.now(UTC).isoformat(timespec="seconds"),
            )
            row = await conn.fetchrow(
                f"""UPDATE opencg.entity
                    SET description = $3, metadata = $4::jsonb
                    WHERE tenant = $1 AND entity_id = $2
                    RETURNING {_LIST_COLUMNS}""",
                tenant,
                entity_id,
                new,
                json.dumps(metadata),
            )
            await conn.execute(
                """INSERT INTO opencg.entity_edit_log (
                     tenant, entity_id, field, old_value, new_value,
                     principal_id, correlation_id
                   ) VALUES ($1, $2, 'description', $3, $4, $5, $6)""",
                tenant,
                entity_id,
                old,
                new,
                principal,
                correlation_id,
            )
            if on_conn is not None:
                await on_conn(conn)
        return dict(row) if row else None

    async def now(self) -> datetime:
        """The database clock, so run-start comparisons with `updated_at` share one clock."""
        pool = self._require_pool()
        async with pool.acquire() as conn:
            return await conn.fetchval("SELECT now()")

    async def stale_entities(
        self, *, tenant: str, source: str, uri_prefix: str, written_before: datetime
    ) -> list[tuple[str, str | None]]:
        """Live `(entity_id, parent_entity_id)` rows under `uri_prefix` last written
        before `written_before`, chunks first.

        `starts_with`, not LIKE: a repository name may contain `_` or `%`.
        """
        pool = self._require_pool()
        sql = """
        SELECT entity_id::text, parent_entity_id::text
        FROM opencg.entity
        WHERE tenant = $1 AND source = $2
          AND starts_with(source_uri, $3)
          AND tombstoned_at IS NULL
          AND updated_at < $4
        ORDER BY (parent_entity_id IS NULL), entity_id
        """
        async with pool.acquire() as conn:
            rows = await conn.fetch(sql, tenant, source, uri_prefix, written_before)
        return [(r["entity_id"], r["parent_entity_id"]) for r in rows]

    async def tombstoned_chunk_ids(self, *, tenant: str, source: str, uri_prefix: str) -> list[str]:
        """IDs of every tombstoned chunk under `uri_prefix` (whose vector points serve nothing)."""
        pool = self._require_pool()
        sql = """
        SELECT entity_id::text
        FROM opencg.entity
        WHERE tenant = $1 AND source = $2
          AND starts_with(source_uri, $3)
          AND parent_entity_id IS NOT NULL
          AND tombstoned_at IS NOT NULL
        """
        async with pool.acquire() as conn:
            rows = await conn.fetch(sql, tenant, source, uri_prefix)
        return [r["entity_id"] for r in rows]

    async def understanding_state(self, *, tenant: str, entity_id: str) -> Any | None:
        """The stored `understanding_meta` of one entity (for the skip rule), or None."""
        pool = self._require_pool()
        async with pool.acquire() as conn:
            return await conn.fetchval(
                """SELECT understanding_meta FROM opencg.entity
                   WHERE tenant = $1 AND entity_id = $2""",
                tenant,
                entity_id,
            )

    async def store_understanding(
        self, *, tenant: str, entity_id: str, text: str, meta: dict[str, Any]
    ) -> bool:
        pool = self._require_pool()
        async with pool.acquire() as conn:
            return await store_understanding_on(
                conn, tenant=tenant, entity_id=entity_id, text=text, meta=meta
            )

    async def record_understanding_failure(
        self, *, tenant: str, entity_id: str, reason: str
    ) -> None:
        pool = self._require_pool()
        async with pool.acquire() as conn:
            await record_understanding_failure_on(
                conn, tenant=tenant, entity_id=entity_id, reason=reason
            )

    async def my_rating(
        self, *, tenant: str, entity_id: str, understanding: str | None, principal: str
    ) -> dict[str, Any] | None:
        """The caller's latest rating of this understanding text, or None."""
        if not understanding:
            return None
        pool = self._require_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                _MY_RATING_SQL, tenant, entity_id, understanding_hash(understanding), principal
            )
        return dict(row) if row else None

    async def rate_understanding(
        self,
        *,
        tenant: str,
        entity_id: str,
        principal: str,
        score: int,
        comment: str | None,
        correlation_id: str | None,
        on_conn: Any | None = None,
    ) -> dict[str, Any] | None:
        """Record a rating of the current understanding and recompute the quality score.

        One transaction, under a row lock on the entity (D7): the rating row, the
        new `quality_score` and `quality_rating_count`, and `on_conn(conn)` (the
        pipeline's access audit row). Returns `{quality_score,
        quality_rating_count, my_rating}`, or None when the row doesn't exist.
        Raises `RatingConflict` for a chunk, a tombstoned document or a document
        with no understanding.
        """
        pool = self._require_pool()
        async with pool.acquire() as conn, conn.transaction():
            current = await conn.fetchrow(
                """SELECT parent_entity_id::text, tombstoned_at, understanding
                   FROM opencg.entity
                   WHERE tenant = $1 AND entity_id = $2
                   FOR UPDATE""",
                tenant,
                entity_id,
            )
            if current is None:
                return None
            if current["parent_entity_id"] is not None:
                raise RatingConflict("not_a_document", "only a document's understanding is rated")
            if current["tombstoned_at"] is not None:
                raise RatingConflict("tombstoned", "a tombstoned document can't be rated")
            if not current["understanding"]:
                raise RatingConflict("no_understanding", "this document has no understanding yet")
            rated_hash = understanding_hash(current["understanding"])
            mine = await conn.fetchrow(
                """INSERT INTO opencg.understanding_rating (
                     tenant, entity_id, understanding_hash, principal_id,
                     score, comment, correlation_id
                   ) VALUES ($1, $2, $3, $4, $5, $6, $7)
                   RETURNING score, comment, created_at""",
                tenant,
                entity_id,
                rated_hash,
                principal,
                score,
                comment,
                correlation_id,
            )
            quality = await conn.fetchrow(_RECOMPUTE_QUALITY_SQL, tenant, entity_id, rated_hash)
            if on_conn is not None:
                await on_conn(conn)
        return {
            "quality_score": quality["quality_score"] if quality else None,
            "quality_rating_count": quality["quality_rating_count"] if quality else 0,
            "my_rating": dict(mine),
        }

    async def live_entity_ids(self, *, tenant: str, entity_ids: list[str]) -> set[str]:
        """The subset of `entity_ids` that exist and are not tombstoned.

        An admin tombstone leaves the Qdrant point in place, and the ingestion
        sweep deletes points only best-effort, so anything served from the
        vector index must pass through this before it reaches a caller.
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

    async def query_term_support(
        self, *, query: str, texts: list[str], max_terms: int
    ) -> list[tuple[str, int]]:
        """The query's content words, as typed, and how many of `texts` contain each.

        Pure text search (add-answerability-check, design D2): no table is read, so
        only the texts the caller already receives are counted.
        """
        pool = self._require_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(TERM_SUPPORT_SQL, query, texts, max_terms)
        return [(r["token"], int(r["fragments"])) for r in rows]

    async def entity_states(self, *, entity_ids: list[str]) -> dict[str, EntityState]:
        """`entity_id -> EntityState` for the IDs that exist, in any tenant.

        Deliberately not tenant-filtered: it is how a vector hit is checked
        against the catalogue, the source of truth, so a hit from another
        tenant is seen as such (add-multi-tenancy-foundations, design D4). It returns IDs
        and states only, never content, and callers must drop other tenants'
        rows before using a hit.
        """
        if not entity_ids:
            return {}
        pool = self._require_pool()
        sql = """
        SELECT entity_id::text, tenant, tombstoned_at, classification
        FROM opencg.entity
        WHERE entity_id = ANY($1::uuid[])
        """
        async with pool.acquire() as conn:
            rows = await conn.fetch(sql, entity_ids)
        return {
            row["entity_id"]: EntityState(
                row["tenant"], row["tombstoned_at"], row["classification"]
            )
            for row in rows
        }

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

    async def live_entities_for_entitlement(
        self, *, tenant: str, entity_ids: list[str]
    ) -> dict[str, dict[str, Any]]:
        """Return live (non-tombstoned) entity metadata needed for OPA entitlement.

        Includes the row's `tenant`, which the policy requires on every candidate.
        """
        if not entity_ids:
            return {}
        pool = self._require_pool()
        sql = """
        SELECT entity_id::text, tenant, classification, source, source_uri
        FROM opencg.entity
        WHERE tenant = $1 AND entity_id = ANY($2::uuid[]) AND tombstoned_at IS NULL
        """
        async with pool.acquire() as conn:
            rows = await conn.fetch(sql, tenant, entity_ids)
        return {row["entity_id"]: dict(row) for row in rows}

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
                tenant=r["tenant"],
            )
            for r in rows
        ]


async def delete_graph_contributions(conn: Any, entity_id: str) -> None:
    """Delete everything the graph writers recorded for one entity (design D1, D10)."""
    await conn.execute("DELETE FROM opencg.concept_source WHERE entity_id = $1", entity_id)
    await conn.execute("DELETE FROM opencg.relationship_evidence WHERE entity_id = $1", entity_id)
    await conn.execute("DELETE FROM opencg.entity_graph_state WHERE entity_id = $1", entity_id)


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
        "SELECT entity_id::text, tenant, source, source_uri, title, body, classification,\n"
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
