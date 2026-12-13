"""Persists a graphifyy `{nodes, edges}` result into our concept + edge
tables.

graphifyy's relation names (`calls`, `imports`, `imports_from`, `contains`,
`method`) are richer than the three new vocabulary entries this change
adds. The writer maps them to a smaller in-vocab set so every edge type
satisfies the FK on `relationship_vocab`:

    calls          → calls               (new vocab)
    imports        → imports             (new vocab)
    imports_from   → imports             (mapped onto new vocab)
    contains       → defined_in          (existing vocab)
    method         → defined_in          (existing vocab)
    uses           → uses                (new vocab)

Anything we cannot map is dropped with a log.

Auto-confirm policy (D2 in design.md):
    EXTRACTED  → state="confirmed",  confidence=1.0
    INFERRED   → state="confirmed",  confidence=0.85
    AMBIGUOUS  → state="candidate",  confidence=0.5

Each call replaces the file entity's whole contribution (`concept_source`,
evidence and `entity_graph_state`, see graph_sources.py). Auto-confirmation
says nothing about who may see a symbol: graph reads show it only to callers
entitled to a current source.

Each symbol gets its built-in code kind (Module, Class, Function or Method)
unless it already has a non-code kind, and each concept and edge gets a
`code_extraction` lineage row citing the file (add-domain-ontology, D2, D7).
"""

from __future__ import annotations

import logging
import re
import unicodedata
import uuid
from typing import Any

from opencg_pipeline.graph.age import reflect_concept, reflect_edge
from opencg_pipeline.graph.kinds import code_kind_ids
from opencg_pipeline.graph.lineage import ref, write_provenance
from opencg_pipeline.storage.catalog import CatalogStore

from opencg_ingestion.graph_sources import (
    clear_contribution,
    insert_evidence,
    record_concept_source,
    record_graph_state,
)
from opencg_ingestion.graphifyy_adapter import extractor_version

log = logging.getLogger(__name__)


_CONCEPT_NS = uuid.UUID("6e3a4d1e-0000-0000-0000-000000000010")
_EDGE_NS = uuid.UUID("6e3a4d1e-0000-0000-0000-000000000011")


_RELATION_MAP: dict[str, str] = {
    "calls": "calls",
    "imports": "imports",
    "imports_from": "imports",
    "contains": "defined_in",
    "method": "defined_in",
    "uses": "uses",
}


_CONFIDENCE_MAP: dict[str, tuple[str, float]] = {
    "EXTRACTED": ("confirmed", 1.0),
    "INFERRED": ("confirmed", 0.85),
    "AMBIGUOUS": ("candidate", 0.5),
}


def _normalize(name: str) -> str:
    """Dedupe-key normalisation: lowercase + Unicode-fold + squeeze whitespace."""
    s = unicodedata.normalize("NFKC", name).strip().lower()
    s = re.sub(r"\s+", " ", s)
    return s


def _concept_uuid(tenant: str, dedupe_key: str) -> str:
    return str(uuid.uuid5(_CONCEPT_NS, f"{tenant}:{dedupe_key}"))


def _edge_uuid(tenant: str, from_id: str, etype: str, to_id: str) -> str:
    return str(uuid.uuid5(_EDGE_NS, f"{tenant}:{from_id}:{etype}:{to_id}"))


def _is_stub(node: dict[str, Any]) -> bool:
    """A name the file references but doesn't define (upgrade-graphifyy, D7)."""
    return not node.get("source_file") and not node.get("source_location")


def _kind_from_label(label: str | None) -> str | None:
    if not label:
        return None
    if label.endswith("()"):
        return "method" if label.startswith(".") else "function"
    return "class"


_MODULE_LABEL = re.compile(r"\.[A-Za-z0-9]+$")


def _code_kind(label: str, symbol_kind: str | None) -> str:
    """The built-in kind of a symbol: mirrors the backfill in 100_ontology.sql."""
    if symbol_kind in ("method", "function"):
        return symbol_kind
    if _MODULE_LABEL.search(label):
        return "module"
    return "class" if symbol_kind == "class" else "module"


async def _set_code_kind(
    conn: Any, concept_id: str, kind_id: str, provenance_id: int, code_kinds: list[str]
) -> None:
    await conn.execute(
        """
        UPDATE opencg.concept SET kind_id = $2, kind_provenance_id = $3
        WHERE concept_id = $1
          AND (kind_id IS NULL OR (kind_id = ANY($4::uuid[]) AND kind_id <> $2))
        """,
        concept_id,
        kind_id,
        provenance_id,
        code_kinds,
    )


async def write_code_graph(
    *,
    catalog: CatalogStore,
    tenant: str,
    file_entity_id: str,
    graphify_result: dict[str, Any],
    content_hash: str,
    classification: str,
) -> tuple[int, int]:
    """Persist nodes + edges into Postgres. Returns (concepts_written, edges_written).

    All writes happen in a single transaction obtained from the catalog's
    pool, so a partial failure rolls back cleanly. `content_hash` and
    `classification` are the file revision graphifyy read.
    """
    code_nodes = [
        n
        for n in graphify_result.get("nodes", [])
        if n.get("_origin") == "ast" and n.get("file_type") == "code"
    ]
    nodes = [n for n in code_nodes if not _is_stub(n)]
    stub_labels = {n["id"]: n.get("label") or n["id"] for n in code_nodes if _is_stub(n)}
    edges = list(graphify_result.get("edges", []))

    # Build a graphify-id → (concept_uuid, label) map so edges can resolve
    # endpoints without round-trips.
    id_to_concept: dict[str, tuple[str, str]] = {}

    pool = catalog._require_pool()
    concepts_written = 0
    edges_written = 0
    version = extractor_version()
    agent = f"extractor:{version}"
    activity_id = str(uuid.uuid4())
    evidenced: set[str] = set()

    async with pool.acquire() as conn:
        async with conn.transaction():
            await clear_contribution(conn, tenant, file_entity_id)
            kind_ids = await code_kind_ids(conn, tenant)
            all_code_kinds = list(kind_ids.values())

            async def lineage(target_kind: str, target_id: str, detail: dict | None = None) -> int:
                return await write_provenance(
                    conn,
                    tenant=tenant,
                    target_kind=target_kind,
                    target_id=target_id,
                    activity="code_extraction",
                    agent=agent,
                    activity_id=activity_id,
                    entity_ids=[file_entity_id],
                    detail=detail,
                )

            for node in nodes:
                label = node.get("label") or node.get("id") or ""
                if not label:
                    continue
                dedupe = _normalize(label)
                if not dedupe:
                    continue
                concept_id = _concept_uuid(tenant, dedupe)
                id_to_concept[node["id"]] = (concept_id, label)
                kind = _kind_from_label(label)
                await conn.execute(
                    """
                    INSERT INTO opencg.concept (
                      concept_id, tenant, name, dedupe_key, description,
                      state, confidence, extractor_version,
                      symbol_id, symbol_kind, source_entity_id
                    ) VALUES (
                      $1, $2, $3, $4, $5,
                      $6, $7, $8,
                      $9, $10, $11
                    )
                    ON CONFLICT (tenant, dedupe_key) DO UPDATE SET
                      symbol_id = COALESCE(EXCLUDED.symbol_id, opencg.concept.symbol_id),
                      symbol_kind = COALESCE(EXCLUDED.symbol_kind, opencg.concept.symbol_kind),
                      extractor_version = EXCLUDED.extractor_version,
                      updated_at = now()
                    """,
                    concept_id,
                    tenant,
                    label,
                    dedupe,
                    None,
                    "confirmed",
                    1.0,
                    extractor_version(),
                    node["id"],
                    kind,
                    file_entity_id,
                )
                await reflect_concept(
                    conn,
                    concept_id=concept_id,
                    tenant=tenant,
                    name=label,
                    state="confirmed",
                )
                await record_concept_source(
                    conn,
                    tenant=tenant,
                    concept_id=concept_id,
                    entity_id=file_entity_id,
                    name=label,
                    symbol_id=node["id"],
                    symbol_kind=kind,
                    extractor_version=version,
                    content_hash=content_hash,
                    classification=classification,
                )
                code_kind = kind_ids[_code_kind(label, kind)]
                pid = await lineage(
                    "concept", concept_id, {"kind_id": code_kind, "refs": [ref("kind", code_kind)]}
                )
                await _set_code_kind(conn, concept_id, code_kind, pid, all_code_kinds)
                concepts_written += 1

            for edge in edges:
                relation = edge.get("relation", "")
                mapped = _RELATION_MAP.get(relation)
                if mapped is None:
                    # Unknown relation type — skip.
                    log.debug("unknown graphify relation %r — skipping", relation)
                    continue
                from_node = id_to_concept.get(edge.get("source"))
                if from_node is None:
                    continue
                # graphify can emit edges whose target is an external module
                # name (e.g., `imports os`) or a stub node. Create a concept on
                # the fly for that target if it isn't in our node lookup.
                to_node = id_to_concept.get(edge.get("target"))
                if to_node is None and edge.get("target"):
                    target_label = stub_labels.get(edge["target"], edge["target"])
                    target_dedupe = _normalize(target_label)
                    if not target_dedupe:
                        continue
                    target_concept_id = _concept_uuid(tenant, target_dedupe)
                    await conn.execute(
                        """
                        INSERT INTO opencg.concept (
                          concept_id, tenant, name, dedupe_key,
                          state, confidence, extractor_version,
                          source_entity_id
                        ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8)
                        ON CONFLICT (tenant, dedupe_key) DO NOTHING
                        """,
                        target_concept_id,
                        tenant,
                        target_label,
                        target_dedupe,
                        "confirmed",
                        1.0,
                        extractor_version(),
                        file_entity_id,
                    )
                    await reflect_concept(
                        conn,
                        concept_id=target_concept_id,
                        tenant=tenant,
                        name=target_label,
                        state="confirmed",
                    )
                    await record_concept_source(
                        conn,
                        tenant=tenant,
                        concept_id=target_concept_id,
                        entity_id=file_entity_id,
                        name=target_label,
                        extractor_version=version,
                        content_hash=content_hash,
                        classification=classification,
                    )
                    await lineage("concept", target_concept_id)
                    to_node = (target_concept_id, target_label)
                    id_to_concept[edge["target"]] = to_node
                    concepts_written += 1
                if to_node is None:
                    continue
                conf_label = edge.get("confidence", "EXTRACTED")
                state, conf_value = _CONFIDENCE_MAP.get(conf_label, ("confirmed", 1.0))
                edge_id = _edge_uuid(tenant, from_node[0], mapped, to_node[0])
                await conn.execute(
                    """
                    INSERT INTO opencg.relationship_edge (
                      edge_id, tenant, type, from_concept_id, to_concept_id,
                      state, confidence, extractor_version
                    ) VALUES (
                      $1, $2, $3, $4, $5, $6, $7, $8
                    )
                    ON CONFLICT (tenant, from_concept_id, type, to_concept_id) DO UPDATE SET
                      state = EXCLUDED.state,
                      confidence = GREATEST(opencg.relationship_edge.confidence, EXCLUDED.confidence),
                      extractor_version = EXCLUDED.extractor_version,
                      updated_at = now()
                    """,
                    edge_id,
                    tenant,
                    mapped,
                    from_node[0],
                    to_node[0],
                    state,
                    conf_value,
                    extractor_version(),
                )
                await reflect_edge(
                    conn,
                    edge_id=edge_id,
                    tenant=tenant,
                    relationship_type=mapped,
                    from_concept_id=from_node[0],
                    to_concept_id=to_node[0],
                    state=state,
                    confidence=conf_value,
                )
                if edge_id not in evidenced:
                    evidenced.add(edge_id)
                    await insert_evidence(
                        conn,
                        tenant=tenant,
                        edge_id=edge_id,
                        entity_id=file_entity_id,
                        span=edge.get("source_location"),
                        extractor_version=version,
                        confidence=conf_value,
                        content_hash=content_hash,
                        classification=classification,
                    )
                    await lineage("edge", edge_id)
                edges_written += 1
            await record_graph_state(
                conn,
                tenant=tenant,
                entity_id=file_entity_id,
                content_hash=content_hash,
                classification=classification,
                writer="code",
                extractor_version=version,
            )

    return concepts_written, edges_written
