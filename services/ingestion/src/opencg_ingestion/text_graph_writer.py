"""Persists an LLM-extractor `ExtractionResult` into the same concept +
edge tables that `graph_writer.py` (code-side) uses.

Differences from the code writer:
- Concepts and edges land in `state = "candidate"` by default — the LLM
  output is non-deterministic, so reviewers should triage before edges
  enter traversal results. (Configurable per-call via `auto_confirm`.)
- The mapping pass is trivial: relation names are already in-vocabulary
  thanks to `filter_result` in the extractor.
- All writes use a single Postgres transaction; partial failure rolls back.
- Each call replaces the chunk's whole contribution: its `concept_source`,
  evidence and link-evidence rows, bound to the chunk revision the extractor
  read, and its `entity_graph_state` record, also for an empty result
  (graph_sources.py).
- In the same transaction it appends lineage: an `extraction` row per concept
  and edge the chunk yields, citing the chunk; proposes a candidate
  `mentioned_in` link from each concept to the chunk's document; and kinds the
  concepts whose extracted `kind` the grounding mode accepts (add-domain-ontology).
"""

from __future__ import annotations

import logging
import re
import unicodedata
import uuid
from typing import Any

from opencg_pipeline.graph.age import reflect_concept, reflect_edge
from opencg_pipeline.graph.extract import PROMPT_VERSION
from opencg_pipeline.graph.kinds import ExtractionKinds
from opencg_pipeline.graph.lineage import model_agent, write_provenance
from opencg_pipeline.storage.catalog import CatalogStore
from opencg_shared import ExtractionResult

from opencg_ingestion.graph_sources import (
    clear_contribution,
    insert_evidence,
    propose_mentioned_in,
    record_concept_source,
    record_graph_state,
)

log = logging.getLogger(__name__)

_CONCEPT_NS = uuid.UUID("6e3a4d1e-0000-0000-0000-000000000010")
_EDGE_NS = uuid.UUID("6e3a4d1e-0000-0000-0000-000000000011")


def _normalize(name: str) -> str:
    s = unicodedata.normalize("NFKC", name).strip().lower()
    s = re.sub(r"\s+", " ", s)
    return s


def _concept_uuid(tenant: str, dedupe_key: str) -> str:
    return str(uuid.uuid5(_CONCEPT_NS, f"{tenant}:{dedupe_key}"))


def _edge_uuid(tenant: str, from_id: str, etype: str, to_id: str) -> str:
    return str(uuid.uuid5(_EDGE_NS, f"{tenant}:{from_id}:{etype}:{to_id}"))


async def write_text_graph(
    *,
    catalog: CatalogStore,
    tenant: str,
    chunk_entity_id: str,
    result: ExtractionResult,
    extractor_version: str,
    content_hash: str,
    classification: str,
    agent: str | None = None,
    kinds: ExtractionKinds | None = None,
) -> tuple[int, int]:
    """Replace the chunk's contribution with this result. Returns (concepts, edges).

    `content_hash` and `classification` are the chunk revision the extractor
    read; every row written is bound to them. `agent` names the model in the
    lineage rows; `kinds` resolves each concept's extracted kind (none when
    omitted).
    """
    pool = catalog._require_pool()
    agent = agent or model_agent(None, None, PROMPT_VERSION)
    activity_id = str(uuid.uuid4())
    seen: set[tuple[str, str]] = set()
    concepts_written = 0
    edges_written = 0
    # Track which concept names we've inserted in this batch so subsequent
    # relation endpoint inserts can resolve without a SELECT round-trip.
    name_to_id: dict[str, str] = {}
    evidenced: set[str] = set()
    binding = {"content_hash": content_hash, "classification": classification}

    async with pool.acquire() as conn:
        async with conn.transaction():
            await clear_contribution(conn, chunk_entity_id)
            document_id = await conn.fetchval(
                "SELECT parent_entity_id::text FROM opencg.entity WHERE entity_id = $1",
                chunk_entity_id,
            )

            async def lineage(target_kind: str, target_id: str) -> None:
                if (target_kind, target_id) in seen:
                    return
                seen.add((target_kind, target_id))
                await write_provenance(
                    conn,
                    tenant=tenant,
                    target_kind=target_kind,
                    target_id=target_id,
                    activity="extraction",
                    agent=agent,
                    activity_id=activity_id,
                    entity_ids=[chunk_entity_id],
                )
                if target_kind == "concept" and document_id:
                    await propose_mentioned_in(
                        conn,
                        tenant=tenant,
                        concept_id=target_id,
                        document_id=document_id,
                        chunk_id=chunk_entity_id,
                        **binding,
                    )

            for c in result.concepts:
                dedupe = _normalize(c.name)
                if not dedupe:
                    continue
                concept_id = _concept_uuid(tenant, dedupe)
                stored_concept = await conn.fetchrow(
                    """
                    INSERT INTO opencg.concept (
                      concept_id, tenant, name, dedupe_key, description,
                      aliases, state, confidence, extractor_version,
                      source_entity_id
                    ) VALUES (
                      $1, $2, $3, $4, $5, $6, $7, $8, $9, $10
                    )
                    ON CONFLICT (tenant, dedupe_key) DO UPDATE SET
                      description = COALESCE(EXCLUDED.description, opencg.concept.description),
                      aliases = COALESCE(
                        (SELECT array_agg(DISTINCT a)
                         FROM unnest(opencg.concept.aliases || EXCLUDED.aliases) AS a),
                        '{}'::text[]
                      ),
                      extractor_version = EXCLUDED.extractor_version,
                      updated_at = now()
                    RETURNING concept_id::text, state
                    """,
                    concept_id,
                    tenant,
                    c.name.strip(),
                    dedupe,
                    c.description,
                    list(c.aliases),
                    "candidate",
                    None,
                    extractor_version,
                    chunk_entity_id,
                )
                concept_id = str(stored_concept["concept_id"])
                name_to_id[dedupe] = concept_id
                await reflect_concept(
                    conn,
                    concept_id=concept_id,
                    tenant=tenant,
                    name=c.name.strip(),
                    state=str(stored_concept["state"]),
                )
                await record_concept_source(
                    conn,
                    tenant=tenant,
                    concept_id=concept_id,
                    entity_id=chunk_entity_id,
                    name=c.name.strip(),
                    description=c.description,
                    aliases=list(c.aliases),
                    extractor_version=extractor_version,
                    **binding,
                )
                await lineage("concept", concept_id)
                if kinds is not None and c.kind and c.kind.strip():
                    await kinds.assign(
                        conn,
                        tenant=tenant,
                        concept_id=concept_id,
                        kind_name=c.kind.strip(),
                        chunk_id=chunk_entity_id,
                        agent=agent,
                        activity_id=activity_id,
                    )
                concepts_written += 1

            for r in result.relations:
                from_dedupe = _normalize(r.from_)
                to_dedupe = _normalize(r.to)
                if not from_dedupe or not to_dedupe:
                    continue
                # Resolve endpoints; insert on-the-fly concept rows for ones
                # the extractor mentioned only as relation endpoints.
                from_id = name_to_id.get(from_dedupe) or await _ensure_concept(
                    conn,
                    tenant=tenant,
                    name=r.from_,
                    dedupe=from_dedupe,
                    extractor_version=extractor_version,
                    chunk_entity_id=chunk_entity_id,
                    **binding,
                )
                name_to_id.setdefault(from_dedupe, from_id)
                await lineage("concept", from_id)
                to_id = name_to_id.get(to_dedupe) or await _ensure_concept(
                    conn,
                    tenant=tenant,
                    name=r.to,
                    dedupe=to_dedupe,
                    extractor_version=extractor_version,
                    chunk_entity_id=chunk_entity_id,
                    **binding,
                )
                name_to_id.setdefault(to_dedupe, to_id)
                await lineage("concept", to_id)
                edge_id = _edge_uuid(tenant, from_id, r.relation, to_id)
                stored_edge = await conn.fetchrow(
                    """
                    INSERT INTO opencg.relationship_edge (
                      edge_id, tenant, type, from_concept_id, to_concept_id,
                      state, confidence, extractor_version
                    ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                    ON CONFLICT (tenant, from_concept_id, type, to_concept_id) DO UPDATE SET
                      confidence = GREATEST(opencg.relationship_edge.confidence, EXCLUDED.confidence),
                      extractor_version = EXCLUDED.extractor_version,
                      updated_at = now()
                    RETURNING edge_id::text, state, confidence
                    """,
                    edge_id,
                    tenant,
                    r.relation,
                    from_id,
                    to_id,
                    "candidate",
                    float(r.confidence),
                    extractor_version,
                )
                edge_id = str(stored_edge["edge_id"])
                await reflect_edge(
                    conn,
                    edge_id=edge_id,
                    tenant=tenant,
                    relationship_type=r.relation,
                    from_concept_id=from_id,
                    to_concept_id=to_id,
                    state=str(stored_edge["state"]),
                    confidence=float(stored_edge["confidence"]),
                )
                if edge_id not in evidenced:
                    evidenced.add(edge_id)
                    await insert_evidence(
                        conn,
                        edge_id=edge_id,
                        entity_id=chunk_entity_id,
                        span=r.evidence_span,
                        extractor_version=extractor_version,
                        confidence=float(r.confidence),
                        **binding,
                    )
                    await lineage("edge", edge_id)
                edges_written += 1
            await record_graph_state(
                conn,
                entity_id=chunk_entity_id,
                writer="text",
                extractor_version=extractor_version,
                **binding,
            )
    return concepts_written, edges_written


async def _ensure_concept(
    conn: Any,
    *,
    tenant: str,
    name: str,
    dedupe: str,
    extractor_version: str,
    chunk_entity_id: str,
    content_hash: str,
    classification: str,
) -> str:
    """A concept the chunk mentions only as a relation endpoint: a name-only source."""
    concept_id = _concept_uuid(tenant, dedupe)
    stored_concept = await conn.fetchrow(
        """
        WITH inserted AS (
          INSERT INTO opencg.concept (
            concept_id, tenant, name, dedupe_key,
            state, confidence, extractor_version, source_entity_id
          ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
          ON CONFLICT (tenant, dedupe_key) DO NOTHING
          RETURNING concept_id, state
        )
        SELECT concept_id::text, state FROM inserted
        UNION ALL
        SELECT concept_id::text, state
        FROM opencg.concept
        WHERE tenant = $2 AND dedupe_key = $4
        LIMIT 1
        """,
        concept_id,
        tenant,
        name.strip(),
        dedupe,
        "candidate",
        None,
        extractor_version,
        chunk_entity_id,
    )
    concept_id = str(stored_concept["concept_id"])
    await reflect_concept(
        conn,
        concept_id=concept_id,
        tenant=tenant,
        name=name.strip(),
        state=str(stored_concept["state"]),
    )
    await record_concept_source(
        conn,
        tenant=tenant,
        concept_id=concept_id,
        entity_id=chunk_entity_id,
        name=name.strip(),
        extractor_version=extractor_version,
        content_hash=content_hash,
        classification=classification,
    )
    return concept_id


# --- Vocabulary loader -----------------------------------------------------


# Types only an importer writes: never offered to, or accepted from, the text
# extractor (`references` is an Ossie key relationship, add-ossie-import D6).
IMPORT_ONLY_TYPES = ("references",)


async def load_vocabulary(catalog: CatalogStore, tenant: str) -> list[str]:
    """Fetch active (non-deprecated) vocabulary names the text extractor may use.

    Tenant is unused at the schema level (vocab is global), but accepted
    for symmetry with other helpers in case we tenant-scope it later.
    """
    pool = catalog._require_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT name FROM opencg.relationship_vocab "
            "WHERE deprecated_at IS NULL AND name <> ALL($1::text[]) ORDER BY name",
            list(IMPORT_ONLY_TYPES),
        )
    return [r["name"] for r in rows]


INFERRED_ACTOR = "enrichment-worker"


async def write_inferred_edges(
    *,
    catalog: CatalogStore,
    tenant: str,
    relations: list[Any],
    extractor_version: str,
    chunks: dict[str, tuple[str, str]],
) -> tuple[int, int]:
    """Write cross-chunk relations between existing concepts (add-background-enrichment D7).

    Creates no concepts. A new edge is a `candidate` with its AGE reflection and
    a graph audit row (actor `enrichment-worker`). An existing edge, in any
    state, only gains evidence: its state, confidence and `extractor_version`
    stay as they are, and it gets no reflection or audit row. `chunks` maps each
    chunk id to its (content_hash, classification). Returns (new_edges,
    evidence_rows_added). One transaction, so a failure writes nothing.
    """
    from opencg_pipeline.storage.graph import _insert_graph_audit
    from opencg_shared.metrics import record_audit_write

    new_edges = evidence_added = 0
    async with catalog._require_pool().acquire() as conn, conn.transaction():
        for r in relations:
            edge_id = _edge_uuid(tenant, r.from_concept_id, r.relation, r.to_concept_id)
            inserted = await conn.fetchval(
                """
                INSERT INTO opencg.relationship_edge (
                  edge_id, tenant, type, from_concept_id, to_concept_id,
                  state, confidence, extractor_version
                ) VALUES ($1, $2, $3, $4, $5, 'candidate', $6, $7)
                ON CONFLICT (tenant, from_concept_id, type, to_concept_id) DO NOTHING
                RETURNING edge_id::text
                """,
                edge_id,
                tenant,
                r.relation,
                r.from_concept_id,
                r.to_concept_id,
                float(r.confidence),
                extractor_version,
            )
            if inserted is not None:
                new_edges += 1
                await reflect_edge(
                    conn,
                    edge_id=inserted,
                    tenant=tenant,
                    relationship_type=r.relation,
                    from_concept_id=r.from_concept_id,
                    to_concept_id=r.to_concept_id,
                    state="candidate",
                    confidence=float(r.confidence),
                )
                await _insert_graph_audit(
                    conn,
                    actor=INFERRED_ACTOR,
                    tenant=tenant,
                    target_kind="edge",
                    target_id=inserted,
                    from_state=None,
                    to_state="candidate",
                    reason="relationship inference",
                    before=None,
                    after={
                        "type": r.relation,
                        "from_concept_id": r.from_concept_id,
                        "to_concept_id": r.to_concept_id,
                        "confidence": float(r.confidence),
                        "extractor_version": extractor_version,
                    },
                )
                record_audit_write("graph", "ok")
                stored_id = inserted
            else:
                stored_id = await conn.fetchval(
                    """SELECT edge_id::text FROM opencg.relationship_edge
                       WHERE tenant = $1 AND from_concept_id = $2 AND type = $3
                         AND to_concept_id = $4""",
                    tenant,
                    r.from_concept_id,
                    r.relation,
                    r.to_concept_id,
                )
            for chunk_id in r.chunk_ids:
                content_hash, classification = chunks[chunk_id]
                added = await conn.fetchval(
                    """
                    INSERT INTO opencg.relationship_evidence (
                      edge_id, entity_id, span, extractor_version, confidence,
                      entity_content_hash, entity_classification
                    )
                    SELECT $1, $2, $3, $4, $5, $6, $7
                    WHERE NOT EXISTS (
                      SELECT 1 FROM opencg.relationship_evidence
                      WHERE edge_id = $1 AND entity_id = $2 AND extractor_version = $4
                        AND entity_content_hash = $6)
                    RETURNING 1
                    """,
                    stored_id,
                    chunk_id,
                    r.evidence_span,
                    extractor_version,
                    float(r.confidence),
                    content_hash,
                    classification,
                )
                evidence_added += 1 if added else 0
    return new_edges, evidence_added
