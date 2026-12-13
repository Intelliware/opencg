"""Name-match `implemented_by` edges (add-domain-ontology, D18).

After a run writes its graph, one deterministic pass compares every code
symbol's name with each domain concept's owner-set name and aliases and with
the names and aliases its current sources contributed. A shared dedupe key of
at least 4 characters proposes a candidate `implemented_by` edge from the
domain concept to the symbol's concept, with evidence for both sides:

- a `symbol` row citing each code file the symbol currently comes from;
- a `concept` row per source entity whose contributed name or alias matched.
  A match through owner-set text, which anyone who sees the concept sees,
  writes a `concept` row citing the code file instead (span `matched:owner`),
  so the concept side never narrows visibility below the symbol side.

Each new evidence batch gets a `name_match` lineage row citing the same
entities. Re-running the pass adds nothing. An owner-tombstoned edge is left
alone.
"""

from __future__ import annotations

import logging
import re
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from opencg_pipeline.graph.age import reflect_edge
from opencg_pipeline.graph.entitlement import normalise_name
from opencg_pipeline.graph.lineage import ref, write_provenance

from opencg_ingestion.graph_sources import insert_role_evidence

log = logging.getLogger(__name__)

MATCHER_VERSION = "1"
AGENT = f"matcher:implemented_by@{MATCHER_VERSION}"
MIN_KEY = 4
CONFIDENCE = 0.5
_EDGE_NS = uuid.UUID("6e3a4d1e-0000-0000-0000-000000000011")

_SYMBOLS_SQL = """
SELECT c.concept_id::text, c.name, cs.entity_id::text,
       cs.entity_content_hash, cs.entity_classification
FROM opencg.concept c
JOIN opencg.concept_source cs ON cs.concept_id = c.concept_id
JOIN opencg.entity e ON e.entity_id = cs.entity_id
WHERE c.tenant = $1 AND c.symbol_id IS NOT NULL AND c.state <> 'tombstoned'
  AND cs.symbol_id IS NOT NULL
  AND cs.entity_content_hash = e.content_hash
  AND cs.entity_classification = e.classification
"""

_DOMAIN_SQL = """
SELECT c.concept_id::text, c.owner_name, c.owner_aliases,
       cs.entity_id::text AS source_id, cs.name AS source_name, cs.aliases AS source_aliases,
       cs.entity_content_hash, cs.entity_classification
FROM opencg.concept c
LEFT JOIN opencg.concept_kind k ON k.kind_id = c.kind_id
LEFT JOIN opencg.concept_source cs ON cs.concept_id = c.concept_id
  AND cs.symbol_id IS NULL
  AND EXISTS (
    SELECT 1 FROM opencg.entity e
    WHERE e.entity_id = cs.entity_id
      AND e.content_hash = cs.entity_content_hash
      AND e.classification = cs.entity_classification
  )
WHERE c.tenant = $1 AND c.symbol_id IS NULL AND c.state <> 'tombstoned'
  AND (k.kind_id IS NULL OR k.origin <> 'code')
"""


def symbol_key(name: str) -> str:
    """A symbol label's dedupe key: `.method()` and `function()` lose the punctuation."""
    s = name.strip()
    s = re.sub(r"\(\)$", "", s)
    s = s.lstrip(".")
    return normalise_name(s)


@dataclass
class _Symbol:
    concept_id: str
    files: dict[str, tuple[str, str]] = field(default_factory=dict)


@dataclass
class _Match:
    owner: bool = False
    sources: dict[str, tuple[str, str]] = field(default_factory=dict)
    keys: set[str] = field(default_factory=set)


def match(
    symbol_rows: list[dict], domain_rows: list[dict]
) -> tuple[dict[str, _Symbol], dict[tuple[str, str], _Match]]:
    """(symbols, {(domain concept, symbol concept): how the domain side matched})."""
    symbols: dict[str, _Symbol] = {}
    by_key: dict[str, set[str]] = defaultdict(set)
    for row in symbol_rows:
        key = symbol_key(row["name"] or "")
        if len(key) < MIN_KEY:
            continue
        sym = symbols.setdefault(row["concept_id"], _Symbol(row["concept_id"]))
        sym.files[row["entity_id"]] = (row["entity_content_hash"], row["entity_classification"])
        by_key[key].add(row["concept_id"])
    matches: dict[tuple[str, str], _Match] = {}

    def hit(concept_id: str, text: str | None, source: tuple[str, str, str] | None) -> None:
        key = normalise_name(text or "")
        if len(key) < MIN_KEY:
            return
        for symbol_id in by_key.get(key, ()):
            if symbol_id == concept_id:
                continue
            m = matches.setdefault((concept_id, symbol_id), _Match())
            m.keys.add(key)
            if source is None:
                m.owner = True
            else:
                m.sources[source[0]] = (source[1], source[2])

    for row in domain_rows:
        concept_id = row["concept_id"]
        hit(concept_id, row.get("owner_name"), None)
        for alias in row.get("owner_aliases") or []:
            hit(concept_id, alias, None)
        if row.get("source_id"):
            source = (
                row["source_id"],
                row["entity_content_hash"],
                row["entity_classification"],
            )
            hit(concept_id, row.get("source_name"), source)
            for alias in row.get("source_aliases") or []:
                hit(concept_id, alias, source)
    return symbols, matches


async def propose_implemented_by(conn: Any, tenant: str) -> int:
    """Run the pass inside the caller's transaction; returns the edges that gained evidence."""
    symbol_rows = [dict(r) for r in await conn.fetch(_SYMBOLS_SQL, tenant)]
    if not symbol_rows:
        return 0
    domain_rows = [dict(r) for r in await conn.fetch(_DOMAIN_SQL, tenant)]
    symbols, matches = match(symbol_rows, domain_rows)
    activity_id = str(uuid.uuid4())
    touched = 0
    for (concept_id, symbol_id), how in sorted(matches.items()):
        sym = symbols[symbol_id]
        edge_id = str(uuid.uuid5(_EDGE_NS, f"{tenant}:{concept_id}:implemented_by:{symbol_id}"))
        row = await conn.fetchrow(
            """
            WITH ins AS (
              INSERT INTO opencg.relationship_edge (
                edge_id, tenant, type, from_concept_id, to_concept_id,
                state, confidence, extractor_version
              ) VALUES ($1, $2, 'implemented_by', $3, $4, 'candidate', $6, $5)
              ON CONFLICT (tenant, from_concept_id, type, to_concept_id) DO NOTHING
              RETURNING edge_id::text, state, true AS created
            )
            SELECT edge_id, state, created FROM ins
            UNION ALL
            SELECT edge_id::text, state, false FROM opencg.relationship_edge
            WHERE tenant = $2 AND from_concept_id = $3 AND type = 'implemented_by'
              AND to_concept_id = $4 AND NOT EXISTS (SELECT 1 FROM ins)
            """,
            edge_id,
            tenant,
            concept_id,
            symbol_id,
            AGENT,
            CONFIDENCE,
        )
        if row is None or row["state"] == "tombstoned":
            continue
        edge_id = row["edge_id"]
        if row["created"]:
            await reflect_edge(
                conn,
                edge_id=edge_id,
                tenant=tenant,
                relationship_type="implemented_by",
                from_concept_id=concept_id,
                to_concept_id=symbol_id,
                state="candidate",
                confidence=CONFIDENCE,
            )
        new_inputs: list[str] = []
        for file_id, (content_hash, classification) in sorted(sym.files.items()):
            binding = {"content_hash": content_hash, "classification": classification}
            if await insert_role_evidence(
                conn,
                tenant=tenant,
                edge_id=edge_id,
                entity_id=file_id,
                role="symbol",
                span=None,
                extractor_version=AGENT,
                **binding,
            ):
                new_inputs.append(file_id)
            if how.owner and await insert_role_evidence(
                conn,
                tenant=tenant,
                edge_id=edge_id,
                entity_id=file_id,
                role="concept",
                span="matched:owner",
                extractor_version=AGENT,
                **binding,
            ):
                new_inputs.append(file_id)
        for source_id, (content_hash, classification) in sorted(how.sources.items()):
            if await insert_role_evidence(
                conn,
                tenant=tenant,
                edge_id=edge_id,
                entity_id=source_id,
                role="concept",
                span="matched:source",
                extractor_version=AGENT,
                content_hash=content_hash,
                classification=classification,
            ):
                new_inputs.append(source_id)
        if not new_inputs:
            continue
        await write_provenance(
            conn,
            tenant=tenant,
            target_kind="edge",
            target_id=edge_id,
            activity="name_match",
            agent=AGENT,
            activity_id=activity_id,
            entity_ids=sorted(set(new_inputs)),
            detail={
                "keys": sorted(how.keys),
                "owner_text": how.owner,
                "refs": [ref("concept", concept_id), ref("concept", symbol_id)],
            },
        )
        touched += 1
    return touched


async def run_name_match(pool: Any, tenant: str) -> int:
    """The pass in its own transaction; best-effort, never fails a run."""
    try:
        async with pool.acquire() as conn, conn.transaction():
            touched = await propose_implemented_by(conn, tenant)
    except Exception as exc:
        log.warning("name-match pass failed: %s", exc)
        return 0
    if touched:
        log.info("name-match pass: %d implemented_by edges gained evidence", touched)
    return touched
