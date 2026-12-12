"""What both graph writers record about an entity's contribution (add-graph-entitlement).

A writer replaces an entity's whole contribution in its own transaction:

1. `clear_contribution` deletes the entity's `concept_source` and
   `relationship_evidence` rows;
2. `record_concept_source` writes one row per concept the entity yields, and
   the writer inserts its evidence rows, each bound to the entity revision
   (`content_hash`, `classification`) the extraction read;
3. `record_graph_state` notes that revision in `entity_graph_state`, also when
   the extraction yielded nothing.

Graph reads count a row only while its binding still matches the entity, and
build every concept and edge from those rows (design D1, D4, D10).
"""

from __future__ import annotations

from typing import Any


async def clear_contribution(conn: Any, entity_id: str) -> None:
    await conn.execute("DELETE FROM opencg.concept_source WHERE entity_id = $1", entity_id)
    await conn.execute("DELETE FROM opencg.relationship_evidence WHERE entity_id = $1", entity_id)


async def record_concept_source(
    conn: Any,
    *,
    tenant: str,
    concept_id: str,
    entity_id: str,
    name: str | None,
    content_hash: str,
    classification: str,
    extractor_version: str | None,
    description: str | None = None,
    aliases: list[str] | None = None,
    symbol_id: str | None = None,
    symbol_kind: str | None = None,
) -> None:
    """One entity's contribution to one concept; a second mention in the same write merges in."""
    await conn.execute(
        """
        INSERT INTO opencg.concept_source (
          tenant, concept_id, entity_id, name, description, aliases,
          symbol_id, symbol_kind, extractor_version,
          entity_content_hash, entity_classification
        ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
        ON CONFLICT (concept_id, entity_id) DO UPDATE SET
          name = COALESCE(opencg.concept_source.name, EXCLUDED.name),
          description = COALESCE(EXCLUDED.description, opencg.concept_source.description),
          aliases = ARRAY(
            SELECT DISTINCT a
            FROM unnest(opencg.concept_source.aliases || EXCLUDED.aliases) AS a
          ),
          symbol_id = COALESCE(EXCLUDED.symbol_id, opencg.concept_source.symbol_id),
          symbol_kind = COALESCE(EXCLUDED.symbol_kind, opencg.concept_source.symbol_kind),
          extractor_version = EXCLUDED.extractor_version,
          entity_content_hash = EXCLUDED.entity_content_hash,
          entity_classification = EXCLUDED.entity_classification,
          last_seen_at = now()
        """,
        tenant,
        concept_id,
        entity_id,
        name,
        description,
        list(aliases or []),
        symbol_id,
        symbol_kind,
        extractor_version,
        content_hash,
        classification,
    )


async def insert_evidence(
    conn: Any,
    *,
    edge_id: str,
    entity_id: str,
    span: str | None,
    extractor_version: str,
    confidence: float,
    content_hash: str,
    classification: str,
) -> None:
    await conn.execute(
        """
        INSERT INTO opencg.relationship_evidence (
          edge_id, entity_id, span, extractor_version, confidence,
          entity_content_hash, entity_classification
        ) VALUES ($1, $2, $3, $4, $5, $6, $7)
        """,
        edge_id,
        entity_id,
        span,
        extractor_version,
        confidence,
        content_hash,
        classification,
    )


async def record_graph_state(
    conn: Any,
    *,
    entity_id: str,
    content_hash: str,
    classification: str,
    writer: str,
    extractor_version: str,
) -> None:
    await conn.execute(
        """
        INSERT INTO opencg.entity_graph_state (
          entity_id, content_hash, classification, writer, extractor_version
        ) VALUES ($1, $2, $3, $4, $5)
        ON CONFLICT (entity_id) DO UPDATE SET
          content_hash = EXCLUDED.content_hash,
          classification = EXCLUDED.classification,
          writer = EXCLUDED.writer,
          extractor_version = EXCLUDED.extractor_version,
          recorded_at = now()
        """,
        entity_id,
        content_hash,
        classification,
        writer,
        extractor_version,
    )
