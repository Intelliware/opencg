"""What both graph writers record about an entity's contribution (add-graph-entitlement).

A writer replaces an entity's whole contribution in its own transaction:

1. `clear_contribution` deletes the entity's `concept_source`,
   `relationship_evidence` and `concept_link_evidence` rows;
2. `record_concept_source` writes one row per concept the entity yields, and
   the writer inserts its evidence rows, each bound to the entity revision
   (`content_hash`, `classification`) the extraction read;
3. `record_graph_state` notes that revision in `entity_graph_state`, also when
   the extraction yielded nothing.

Graph reads count a row only while its binding still matches the entity, and
build every concept and edge from those rows (design D1, D4, D10).

Lineage (`graph_provenance`) is the exception: it is append-only history, so a
re-extraction adds rows rather than replacing them (add-domain-ontology, D7).
"""

from __future__ import annotations

import uuid
from typing import Any

_LINK_NS = uuid.UUID("6e3a4d1e-0000-0000-0000-000000000012")


async def clear_contribution(conn: Any, tenant: str, entity_id: str) -> None:
    await conn.execute(
        "DELETE FROM opencg.concept_source WHERE tenant = $1 AND entity_id = $2",
        tenant,
        entity_id,
    )
    await conn.execute(
        "DELETE FROM opencg.relationship_evidence WHERE tenant = $1 AND entity_id = $2",
        tenant,
        entity_id,
    )
    await conn.execute(
        "DELETE FROM opencg.concept_link_evidence cle USING opencg.entity e "
        "WHERE cle.entity_id = $2 AND e.entity_id = cle.entity_id AND e.tenant = $1",
        tenant,
        entity_id,
    )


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
    tenant: str,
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
          tenant, edge_id, entity_id, span, extractor_version, confidence,
          entity_content_hash, entity_classification
        ) VALUES ($8, $1, $2, $3, $4, $5, $6, $7)
        """,
        edge_id,
        entity_id,
        span,
        extractor_version,
        confidence,
        content_hash,
        classification,
        tenant,
    )


async def insert_role_evidence(
    conn: Any,
    *,
    tenant: str,
    edge_id: str,
    entity_id: str,
    role: str,
    span: str | None,
    extractor_version: str,
    content_hash: str,
    classification: str,
) -> bool:
    """A name-match evidence row (`symbol` or `concept`), once per edge, entity and role."""
    inserted = await conn.fetchval(
        """
        INSERT INTO opencg.relationship_evidence (
          tenant, edge_id, entity_id, span, extractor_version, confidence,
          entity_content_hash, entity_classification, role
        )
        SELECT $8, $1, $2, $3, $4, NULL, $5, $6, $7
        WHERE NOT EXISTS (
          SELECT 1 FROM opencg.relationship_evidence
          WHERE tenant = $8 AND edge_id = $1 AND entity_id = $2 AND role = $7
            AND entity_content_hash IS NOT DISTINCT FROM $5
            AND entity_classification IS NOT DISTINCT FROM $6
        )
        RETURNING true
        """,
        edge_id,
        entity_id,
        span,
        extractor_version,
        content_hash,
        classification,
        role,
        tenant,
    )
    return bool(inserted)


def mentioned_in_link_id(tenant: str, concept_id: str, entity_id: str) -> str:
    return str(uuid.uuid5(_LINK_NS, f"{tenant}:{concept_id}:mentioned_in:{entity_id}"))


async def propose_mentioned_in(
    conn: Any,
    *,
    tenant: str,
    concept_id: str,
    document_id: str,
    chunk_id: str,
    content_hash: str,
    classification: str,
) -> str:
    """A candidate `mentioned_in` link to the chunk's document, with the chunk as evidence."""
    link_id = await conn.fetchval(
        """
        INSERT INTO opencg.concept_link (
          link_id, tenant, concept_id, link_type, entity_id, origin, state
        ) VALUES ($1, $2, $3, 'mentioned_in', $4, 'extraction', 'candidate')
        ON CONFLICT (tenant, concept_id, link_type, (COALESCE(entity_id::text, target_iri)))
        DO UPDATE SET updated_at = now()
        RETURNING link_id::text
        """,
        mentioned_in_link_id(tenant, concept_id, document_id),
        tenant,
        concept_id,
        document_id,
    )
    await conn.execute(
        """
        INSERT INTO opencg.concept_link_evidence (
          link_id, entity_id, entity_content_hash, entity_classification
        ) VALUES ($1, $2, $3, $4)
        ON CONFLICT (link_id, entity_id) DO UPDATE SET
          entity_content_hash = EXCLUDED.entity_content_hash,
          entity_classification = EXCLUDED.entity_classification,
          created_at = now()
        """,
        link_id,
        chunk_id,
        content_hash,
        classification,
    )
    return str(link_id)


async def record_graph_state(
    conn: Any,
    *,
    tenant: str,
    entity_id: str,
    content_hash: str,
    classification: str,
    writer: str,
    extractor_version: str,
) -> None:
    await conn.execute(
        """
        INSERT INTO opencg.entity_graph_state (
          entity_id, content_hash, classification, writer, extractor_version, tenant
        ) VALUES ($1, $2, $3, $4, $5, $6)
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
        tenant,
    )
