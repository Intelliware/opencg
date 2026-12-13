"""Declared document links and graph lookup reads (add-document-links, D5, D7, D9).

Every function takes an asyncpg connection, so a caller can run them, with
`GraphStore.load_entitlement_inputs`, in one read-only `REPEATABLE READ`
transaction (`lookup_snapshot`) and decide entitlement on exactly the rows it
returns.

Resolution (design D5), the same for every caller:

- only *current* links count: `source_content_hash` equals the declaring
  document's `content_hash`, and the declaring document is live;
- a `doc_id` reference resolves when exactly one live document row in the
  tenant has that `metadata->>'doc_id'`;
- a `uri` reference resolves to the live document row with the declaring
  document's `source` and that `source_uri`;
- self links are dropped.

A returned link row carries both endpoints' entity fields, the shape
`policy.entitle_entities` takes (`entity_id`, `classification`, `source`,
`source_uri`, `tenant`), so `add-graph-enriched-retrieval` can add them to its own single
entitlement call and filter with `graph.document_links.visible_links`.
"""

from __future__ import annotations

import contextlib
import re
import uuid
from collections.abc import AsyncIterator, Iterable
from typing import Any

# Endpoint columns, prefixed `from_` (the declaring document) and `to_` (the target).
_ENDPOINT = ("entity_id", "source", "source_uri", "title", "classification", "doc_id", "tenant")

# The target of each current link of a declaring document `d`, resolved per D5.
# Needs `cand` with columns link_id, link_type, declared_in, target_kind,
# target_ref and the declaring document's columns d_*.
_RESOLVE = """
resolved AS (
  SELECT cand.*, m.ids[1] AS target_id
  FROM cand
  JOIN LATERAL (
    SELECT array_agg(x.entity_id) AS ids
    FROM (
      SELECT e.entity_id
      FROM opencg.entity e
      WHERE cand.target_kind = 'doc_id'
        AND e.tenant = $1
        AND e.parent_entity_id IS NULL
        AND e.tombstoned_at IS NULL
        AND (e.metadata->>'doc_id') IS NOT NULL
        AND e.metadata->>'doc_id' = cand.target_ref
      UNION ALL
      SELECT e.entity_id
      FROM opencg.entity e
      WHERE cand.target_kind = 'uri'
        AND e.tenant = $1
        AND e.source = cand.d_source
        AND e.source_uri = cand.target_ref
        AND e.parent_entity_id IS NULL
        AND e.tombstoned_at IS NULL
      LIMIT 2
    ) x
  ) m ON cardinality(m.ids) = 1
  WHERE m.ids[1] <> cand.d_entity_id
)
"""

_CAND_COLUMNS = """
  l.link_id, l.link_type, l.declared_in, l.target_kind, l.target_ref,
  d.entity_id AS d_entity_id, d.source AS d_source
"""

_SELECT_ENDPOINTS = """
  r.link_id::text, r.link_type, r.declared_in,
  f.entity_id::text AS from_entity_id, f.source AS from_source,
  f.source_uri AS from_source_uri, f.title AS from_title,
  f.classification AS from_classification, f.tenant AS from_tenant, f.metadata->>'doc_id' AS from_doc_id,
  t.entity_id::text AS to_entity_id, t.source AS to_source,
  t.source_uri AS to_source_uri, t.title AS to_title,
  t.classification AS to_classification, t.tenant AS to_tenant, t.metadata->>'doc_id' AS to_doc_id
"""

OUTGOING_SQL = f"""
WITH cand AS (
  SELECT {_CAND_COLUMNS}
  FROM opencg.entity d
  JOIN opencg.document_link l
    ON l.source_entity_id = d.entity_id AND l.source_content_hash = d.content_hash
  WHERE d.tenant = $1
    AND l.tenant = $1
    AND d.entity_id = ANY($2::uuid[])
    AND d.parent_entity_id IS NULL
    AND d.tombstoned_at IS NULL
),
{_RESOLVE},
ranked AS (
  SELECT {_SELECT_ENDPOINTS},
         r.d_entity_id::text AS document_id,
         row_number() OVER (
           PARTITION BY r.d_entity_id ORDER BY r.link_type, t.source_uri, r.link_id
         ) AS rn
  FROM resolved r
  JOIN opencg.entity f ON f.entity_id = r.d_entity_id
  JOIN opencg.entity t ON t.entity_id = r.target_id
)
SELECT * FROM ranked WHERE rn <= $3
ORDER BY document_id, rn
"""

INCOMING_SQL = f"""
WITH targets AS (
  SELECT e.entity_id, e.source, e.source_uri, e.metadata->>'doc_id' AS doc_id
  FROM opencg.entity e
  WHERE e.tenant = $1
    AND e.entity_id = ANY($2::uuid[])
    AND e.parent_entity_id IS NULL
    AND e.tombstoned_at IS NULL
),
cand AS (
  SELECT DISTINCT ON (l.link_id) {_CAND_COLUMNS}
  FROM opencg.document_link l
  JOIN opencg.entity d
    ON d.entity_id = l.source_entity_id AND l.source_content_hash = d.content_hash
  JOIN targets tg
    ON (l.target_kind = 'doc_id' AND l.target_ref = tg.doc_id)
    OR (l.target_kind = 'uri' AND l.target_ref = tg.source_uri)
  WHERE l.tenant = $1
    AND d.tenant = $1
    AND d.parent_entity_id IS NULL
    AND d.tombstoned_at IS NULL
),
{_RESOLVE},
ranked AS (
  SELECT {_SELECT_ENDPOINTS},
         r.target_id::text AS document_id,
         row_number() OVER (
           PARTITION BY r.target_id ORDER BY r.link_type, f.source_uri, r.link_id
         ) AS rn
  FROM resolved r
  JOIN opencg.entity f ON f.entity_id = r.d_entity_id
  JOIN opencg.entity t ON t.entity_id = r.target_id
  WHERE r.target_id = ANY($2::uuid[])
)
SELECT * FROM ranked WHERE rn <= $3
ORDER BY document_id, rn
"""


def _uuids(values: Iterable[Any]) -> list[str]:
    out = []
    for value in values:
        try:
            out.append(str(uuid.UUID(str(value))))
        except ValueError:
            continue
    return list(dict.fromkeys(out))


async def load_document_links(
    conn: Any,
    *,
    tenant: str,
    document_ids: Iterable[str],
    direction: str,
    per_document: int,
) -> list[dict[str, Any]]:
    """Current, resolved links of each document in `document_ids` (design D5, D9).

    `direction` is "outgoing" (links the documents declare) or "incoming" (links
    that resolve to them). Each document's links are windowed separately, at most
    `per_document`, ordered by link type, then the other document's `source_uri`,
    then `link_id`. Each row has `document_id` (the document in the set),
    `link_id`, `link_type`, `declared_in` and both endpoints' fields, prefixed
    `from_` (the declaring document) and `to_` (the target).
    """
    ids = _uuids(document_ids)
    if not ids:
        return []
    if direction == "outgoing":
        sql = OUTGOING_SQL
    elif direction == "incoming":
        sql = INCOMING_SQL
    else:
        raise ValueError(f"unknown direction {direction!r}")
    rows = await conn.fetch(sql, tenant, ids, per_document)
    return [{k: v for k, v in dict(row).items() if k != "rn"} for row in rows]


def endpoint(row: dict[str, Any], side: str) -> dict[str, Any]:
    """One endpoint of a link row (`side` "from" or "to"), as an entity row."""
    return {key: row.get(f"{side}_{key}") for key in _ENDPOINT}


# --- Lookup reads (design D7) ------------------------------------------------

DOCUMENT_COLUMNS = """
  e.entity_id::text, e.tenant, e.source, e.source_uri, e.title, e.classification,
  e.content_hash, e.metadata->>'doc_id' AS doc_id
"""

FIND_BY_ID_SQL = f"""
SELECT {DOCUMENT_COLUMNS}, NULL::text AS via_chunk_id,
       NULL::text AS chunk_classification, NULL::text AS chunk_source,
       NULL::text AS chunk_source_uri, NULL::text AS chunk_tenant
FROM opencg.entity e
WHERE e.tenant = $1 AND e.entity_id = $2::uuid
  AND e.parent_entity_id IS NULL AND e.tombstoned_at IS NULL
UNION ALL
SELECT {DOCUMENT_COLUMNS}, c.entity_id::text AS via_chunk_id,
       c.classification AS chunk_classification, c.source AS chunk_source,
       c.source_uri AS chunk_source_uri, c.tenant AS chunk_tenant
FROM opencg.entity c
JOIN opencg.entity e ON e.entity_id = c.parent_entity_id
WHERE c.tenant = $1 AND e.tenant = $1 AND c.entity_id = $2::uuid
  AND c.tombstoned_at IS NULL
  AND c.content_hash = e.content_hash
  AND c.classification = e.classification
  AND e.parent_entity_id IS NULL AND e.tombstoned_at IS NULL
"""

FIND_BY_URI_SQL = f"""
SELECT {DOCUMENT_COLUMNS}
FROM opencg.entity e
WHERE e.tenant = $1 AND e.source_uri = $2
  AND e.parent_entity_id IS NULL AND e.tombstoned_at IS NULL
ORDER BY e.source_uri, e.entity_id
LIMIT $3
"""

FIND_BY_DOC_ID_SQL = f"""
SELECT {DOCUMENT_COLUMNS}
FROM opencg.entity e
WHERE e.tenant = $1 AND (e.metadata->>'doc_id') IS NOT NULL AND e.metadata->>'doc_id' = $2
  AND e.parent_entity_id IS NULL AND e.tombstoned_at IS NULL
ORDER BY e.source_uri, e.entity_id
LIMIT $3
"""


async def find_documents(conn: Any, *, tenant: str, q: str, limit: int) -> list[dict[str, Any]]:
    """Live documents `q` names, by every reference kind at once (design D7).

    A UUID matches a document by ID, or a live chunk at its document's revision
    (the row then carries `via_chunk_id` and the chunk's entitlement fields);
    a string with `://` matches a `source_uri` without its `#fragment`; and `q`
    is always tried as a `doc_id`. At most `limit` documents, ordered by
    `source_uri`.
    """
    found: dict[str, dict[str, Any]] = {}
    try:
        as_uuid = str(uuid.UUID(q))
    except ValueError:
        as_uuid = None
    if as_uuid is not None:
        for row in await conn.fetch(FIND_BY_ID_SQL, tenant, as_uuid):
            found.setdefault(row["entity_id"], dict(row))
    if "://" in q:
        uri = q.split("#", 1)[0]
        for row in await conn.fetch(FIND_BY_URI_SQL, tenant, uri, limit):
            found.setdefault(row["entity_id"], dict(row))
    for row in await conn.fetch(FIND_BY_DOC_ID_SQL, tenant, q, limit):
        found.setdefault(row["entity_id"], dict(row))
    ordered = sorted(found.values(), key=lambda r: (r["source_uri"], r["entity_id"]))
    return ordered[:limit]


DOCUMENT_CONCEPTS_SQL = """
WITH contributors AS (
  SELECT d.entity_id AS document_id, d.entity_id, d.classification, d.source,
         d.source_uri, d.content_hash, d.tenant
  FROM opencg.entity d
  WHERE d.tenant = $1 AND d.entity_id = ANY($2::uuid[])
    AND d.parent_entity_id IS NULL AND d.tombstoned_at IS NULL
  UNION ALL
  SELECT d.entity_id, c.entity_id, c.classification, c.source, c.source_uri, c.content_hash,
         c.tenant
  FROM opencg.entity d
  JOIN opencg.entity c ON c.parent_entity_id = d.entity_id
  WHERE d.tenant = $1 AND c.tenant = $1 AND d.entity_id = ANY($2::uuid[])
    AND d.parent_entity_id IS NULL AND d.tombstoned_at IS NULL
    AND c.tombstoned_at IS NULL
    AND c.content_hash = d.content_hash
    AND c.classification = d.classification
),
ranked AS (
  SELECT k.document_id::text AS document_id, cs.concept_id::text AS concept_id,
         k.entity_id::text AS entity_id, k.classification, k.source, k.source_uri, k.tenant,
         row_number() OVER (
           PARTITION BY k.document_id ORDER BY cs.last_seen_at DESC, cs.concept_id, k.entity_id
         ) AS rn
  FROM contributors k
  JOIN opencg.concept_source cs
    ON cs.entity_id = k.entity_id
   AND cs.entity_content_hash = k.content_hash
   AND cs.entity_classification = k.classification
   AND cs.tenant = $1
  JOIN opencg.concept c ON c.concept_id = cs.concept_id
  WHERE c.tenant = $1 AND c.state <> 'tombstoned'
)
SELECT document_id, concept_id, entity_id, classification, source, source_uri, tenant
FROM ranked WHERE rn <= $3
ORDER BY document_id, rn
"""


async def document_contributions(
    conn: Any, *, tenant: str, document_ids: Iterable[str], per_document: int
) -> list[dict[str, Any]]:
    """Current concept contributions of each document and its live chunks (design D7).

    Sources on the document row itself (code files) and on its live chunks whose
    `content_hash` and `classification` equal the document's, bound to that
    revision, of concepts that aren't tombstoned. At most `per_document` rows per
    document, most recently seen first.
    """
    ids = _uuids(document_ids)
    if not ids:
        return []
    rows = await conn.fetch(DOCUMENT_CONCEPTS_SQL, tenant, ids, per_document)
    return [dict(row) for row in rows]


def like_pattern(q: str) -> str:
    """A case-insensitive `ILIKE` pattern matching `q` literally, whitespace squeezed."""
    squeezed = re.sub(r"\s+", " ", q.strip())
    escaped = squeezed.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


CONCEPT_CANDIDATES_SQL = """
SELECT c.concept_id::text, c.tenant, c.name, c.dedupe_key, c.state, c.confidence,
       c.aliases, c.symbol_id, c.symbol_kind, c.updated_at, c.tombstoned_at
FROM opencg.concept c
WHERE c.tenant = $1
  AND c.state <> 'tombstoned'
  AND (
    c.name ILIKE $2 ESCAPE '\\'
    OR c.owner_name ILIKE $2 ESCAPE '\\'
    OR EXISTS (SELECT 1 FROM unnest(c.owner_aliases) a WHERE a ILIKE $2 ESCAPE '\\')
    OR EXISTS (
      SELECT 1 FROM opencg.concept_source cs
      WHERE cs.concept_id = c.concept_id
        AND cs.tenant = c.tenant
        AND (cs.name ILIKE $2 ESCAPE '\\'
             OR EXISTS (SELECT 1 FROM unnest(cs.aliases) a WHERE a ILIKE $2 ESCAPE '\\'))
    )
  )
ORDER BY c.updated_at DESC, c.concept_id
LIMIT $3
"""


async def concept_candidates(
    conn: Any, *, tenant: str, q: str, scan_limit: int
) -> list[dict[str, Any]]:
    """Concepts whose stored, owner-set or source names or aliases contain `q` (design D7).

    Matched before entitlement, in `GET /graph/concepts` order; the route keeps
    only those whose projected name or aliases contain `q`.
    """
    rows = await conn.fetch(CONCEPT_CANDIDATES_SQL, tenant, like_pattern(q), scan_limit)
    return [dict(row) for row in rows]


@contextlib.asynccontextmanager
async def lookup_snapshot(pool: Any) -> AsyncIterator[Any]:
    """One connection in a read-only `REPEATABLE READ` transaction (design D7)."""
    async with pool.acquire() as conn:
        async with conn.transaction(isolation="repeatable_read", readonly=True):
            yield conn
