"""Writes an Ossie import plan in one transaction (add-ossie-import, D3, D5 to D10).

A mixin on `GraphStore`. The model is one catalogue entity (source `ossie`),
and every row the import writes cites it, bound to its content hash and
classification, so `graph/entitlement.py` decides who sees each imported term.
Like the ingestion writers, an import replaces the entity's whole contribution;
an import whose document, classification, revision and mapping version are
all unchanged writes nothing.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from typing import Any

import asyncpg

from opencg_pipeline.graph.age import reflect_concept, reflect_edge
from opencg_pipeline.graph.entitlement import normalise_name
from opencg_pipeline.graph.kinds import KindTx
from opencg_pipeline.graph.lineage import ref, write_provenance
from opencg_pipeline.graph.ossie import (
    AGENT,
    KIND_DEFINITIONS,
    KIND_MODEL,
    KIND_NAMES,
    MAPPING_VERSION,
    SOURCE,
    OssiePlan,
)

log = logging.getLogger(__name__)

# The ingestion writers' id namespaces, so one name is one concept whichever writer sees it.
_CONCEPT_NS = uuid.UUID("6e3a4d1e-0000-0000-0000-000000000010")
_EDGE_NS = uuid.UUID("6e3a4d1e-0000-0000-0000-000000000011")
_LINK_NS = uuid.UUID("6e3a4d1e-0000-0000-0000-000000000012")
_ENTITY_NS = uuid.UUID("6e3a4d1e-0000-0000-0000-000000000013")
_KIND_NS = uuid.UUID("6e3a4d1e-0000-0000-0000-0000000000df")

WRITER = "ossie"
# The importer's evidence rows, under any mapping version.
_OWN_EVIDENCE = MAPPING_VERSION.split("/", 1)[0] + "/%"
_REASON = "ossie import"
_REMOVED = "ossie import: removed from model"


class ImportConflict(Exception):
    """The stored model's classification changed after the entitlement check."""


@dataclass
class ImportOutcome:
    status: str
    entity_id: str
    source_revision: str
    removed: dict[str, int] = field(default_factory=lambda: {"concepts": 0, "edges": 0, "links": 0})
    skipped: int = 0


def entity_id_for(tenant: str, source_uri: str) -> str:
    return str(uuid.uuid5(_ENTITY_NS, f"{tenant}:{SOURCE}:{source_uri}"))


def _concept_id(tenant: str, key: str) -> str:
    return str(uuid.uuid5(_CONCEPT_NS, f"{tenant}:{key}"))


def _edge_id(tenant: str, from_id: str, etype: str, to_id: str) -> str:
    return str(uuid.uuid5(_EDGE_NS, f"{tenant}:{from_id}:{etype}:{to_id}"))


def _link_id(tenant: str, concept_id: str, entity_id: str) -> str:
    return str(uuid.uuid5(_LINK_NS, f"{tenant}:{concept_id}:defined_in:{entity_id}"))


async def _audit(conn: Any, **kwargs: Any) -> None:
    from opencg_pipeline.storage.graph import _write_audit

    await _write_audit(conn, **kwargs)


async def ossie_kind_ids(conn: Any, tenant: str, actor: str) -> dict[str, str | None]:
    """`{"dataset"|"field"|"metric": kind_id or None}`, creating the kinds on first use (D7).

    None means no kind is assigned: a live kind of another origin holds the
    name, or an owner tombstoned the Ossie kind. A child gets no parent when
    `Semantic model` is unavailable.
    """
    names = [KIND_MODEL, *KIND_NAMES.values()]
    keys = {name: normalise_name(name) for name in names}
    ids = {name: str(uuid.uuid5(_KIND_NS, f"{tenant}:{keys[name]}")) for name in names}
    rows = await conn.fetch(
        """
        SELECT kind_id::text, dedupe_key, origin, state FROM opencg.concept_kind
        WHERE tenant = $1 AND (dedupe_key = ANY($2::text[]) OR kind_id = ANY($3::uuid[]))
        """,
        tenant,
        list(keys.values()),
        list(ids.values()),
    )
    by_id = {r["kind_id"]: r for r in rows}
    live = {r["dedupe_key"]: r for r in rows if r["state"] != "tombstoned"}
    tx = KindTx(conn, tenant)
    found: dict[str, str | None] = {}
    for name in names:
        # Our own row first, by its fixed id: an owner may have renamed or
        # tombstoned it, and a tombstoned kind is never brought back.
        own = by_id.get(ids[name])
        if own is not None:
            found[name] = None if own["state"] == "tombstoned" else own["kind_id"]
            continue
        row = live.get(keys[name])
        if row is not None:
            if row["origin"] != WRITER:
                log.warning("ossie import: kind %r exists with origin %s", name, row["origin"])
            found[name] = row["kind_id"] if row["origin"] == WRITER else None
            continue
        parent = found.get(KIND_MODEL) if name != KIND_MODEL else None
        stored = await tx.create_kind(
            kind_id=ids[name],
            name=name,
            definition=KIND_DEFINITIONS[name],
            origin=WRITER,
            state="confirmed",
            embedding=None,
            provenance_id=None,
            parent_kind_id=parent,
        )
        if stored != ids[name]:
            # Another writer took the name since the read above (imports themselves
            # are serialised per tenant). Only an Ossie kind is used; `create_kind`
            # answers "None" when that row was tombstoned meanwhile.
            origin = (
                await conn.fetchval(
                    "SELECT origin FROM opencg.concept_kind WHERE kind_id = $1", stored
                )
                if stored not in (None, "None")
                else None
            )
            found[name] = stored if origin == WRITER else None
            continue
        found[name] = stored
        await _audit(
            conn,
            actor=actor,
            tenant=tenant,
            target_kind="kind",
            target_id=stored,
            from_state=None,
            to_state="confirmed",
            reason=_REASON,
            before=None,
            after={"kind_id": stored, "origin": WRITER},
        )
    return {element: found[name] for element, name in KIND_NAMES.items()}


class OssieStoreMixin:
    """Ossie model imports. Requires `_require_pool()`."""

    def _require_pool(self) -> asyncpg.Pool:  # pragma: no cover - provided by GraphStore
        raise NotImplementedError

    async def find_ossie_entity(self, *, tenant: str, source_uri: str) -> dict[str, Any] | None:
        async with self._require_pool().acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT entity_id::text, tenant, source, source_uri, classification
                FROM opencg.entity
                WHERE tenant = $1 AND source = $2 AND source_uri = $3
                """,
                tenant,
                SOURCE,
                source_uri,
            )
        return dict(row) if row else None

    async def import_ossie(
        self,
        *,
        tenant: str,
        actor: str,
        plan: OssiePlan,
        document: str,
        content_hash: str,
        classification: str,
        source_revision: str,
        expected_classification: str | None,
    ) -> ImportOutcome:
        """Write `plan` as the model's whole contribution, or nothing when unchanged.

        `expected_classification` is the stored model's classification when the
        caller's entitlement was checked (None: no model was stored).
        """
        uri = plan.source_uri
        async with self._require_pool().acquire() as conn, conn.transaction():
            # One import at a time per tenant: two models that share concepts
            # would otherwise lock them in opposite orders and deadlock.
            await conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))", f"ossie-import:{tenant}"
            )
            previous = await conn.fetchrow(
                """
                SELECT entity_id::text, content_hash, classification, source_revision,
                       tombstoned_at
                FROM opencg.entity
                WHERE tenant = $1 AND source = $2 AND source_uri = $3
                FOR NO KEY UPDATE
                """,
                tenant,
                SOURCE,
                uri,
            )
            if (previous["classification"] if previous else None) != expected_classification:
                raise ImportConflict
            if previous is not None and await _unchanged(
                conn, previous, content_hash, classification, source_revision
            ):
                return ImportOutcome("unchanged", previous["entity_id"], source_revision)

            # The access audit row lands with the import even if no graph audit row follows.
            from opencg_pipeline.security import insert_pending_access_row

            await insert_pending_access_row(conn)
            entity_id = previous["entity_id"] if previous else entity_id_for(tenant, uri)
            await _upsert_entity(
                conn,
                tenant=tenant,
                entity_id=entity_id,
                uri=uri,
                plan=plan,
                document=document,
                content_hash=content_hash,
                classification=classification,
                source_revision=source_revision,
                actor=actor,
            )
            # Lock every concept the import may touch, in id order, before any
            # source row: the order a concept merge takes them in.
            await conn.execute(
                """
                SELECT 1 FROM opencg.concept
                WHERE tenant = $1
                  AND (dedupe_key = ANY($2::text[])
                    OR concept_id IN (
                      SELECT concept_id FROM opencg.concept_source
                      WHERE tenant = $1 AND entity_id = $3))
                ORDER BY concept_id
                FOR UPDATE
                """,
                tenant,
                [c.key for c in plan.concepts],
                entity_id,
            )
            before = await _contribution(conn, tenant, entity_id)
            await conn.execute(
                "DELETE FROM opencg.concept_source WHERE tenant = $2 AND entity_id = $1",
                entity_id,
                tenant,
            )
            await conn.execute(
                "DELETE FROM opencg.relationship_evidence ev USING opencg.entity e "
                "WHERE e.entity_id = ev.entity_id AND e.tenant = $3 "
                "AND ev.entity_id = $1 AND ev.extractor_version LIKE $2",
                entity_id,
                _OWN_EVIDENCE,
                tenant,
            )
            await conn.execute(
                "DELETE FROM opencg.concept_link_evidence ev USING opencg.entity e "
                "WHERE e.entity_id = ev.entity_id AND e.tenant = $2 AND ev.entity_id = $1",
                entity_id,
                tenant,
            )
            writer = _Writer(
                conn,
                tenant=tenant,
                actor=actor,
                plan=plan,
                entity_id=entity_id,
                binding=(content_hash, classification),
                source_revision=source_revision,
            )
            await writer.write()
            removed = await writer.removed(before)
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
                WRITER,
                MAPPING_VERSION,
            )
        return ImportOutcome("imported", entity_id, source_revision, removed, writer.skipped)


async def _unchanged(
    conn: Any,
    previous: Any,
    content_hash: str,
    classification: str,
    source_revision: str,
) -> bool:
    if (
        previous["tombstoned_at"] is not None
        or previous["content_hash"] != content_hash
        or previous["classification"] != classification
        or previous["source_revision"] != source_revision
    ):
        return False
    state = await conn.fetchrow(
        """
        SELECT writer, extractor_version, content_hash, classification
        FROM opencg.entity_graph_state WHERE entity_id = $1
        """,
        previous["entity_id"],
    )
    return (
        state is not None
        and state["writer"] == WRITER
        and state["extractor_version"] == MAPPING_VERSION
        and state["content_hash"] == content_hash
        and state["classification"] == classification
    )


async def _upsert_entity(
    conn: Any,
    *,
    tenant: str,
    entity_id: str,
    uri: str,
    plan: OssiePlan,
    document: str,
    content_hash: str,
    classification: str,
    source_revision: str,
    actor: str,
) -> None:
    import json

    await conn.execute(
        """
        INSERT INTO opencg.entity (
          entity_id, tenant, source, source_uri, source_revision, title, body,
          content_hash, classification, metadata
        ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10::jsonb)
        ON CONFLICT (tenant, source, source_uri) DO UPDATE SET
          body = EXCLUDED.body,
          title = EXCLUDED.title,
          content_hash = EXCLUDED.content_hash,
          classification = EXCLUDED.classification,
          metadata = EXCLUDED.metadata,
          source_revision = EXCLUDED.source_revision,
          updated_at = now(),
          last_verified_at = now(),
          freshness_state = 'fresh',
          tombstoned_at = NULL
        """,
        entity_id,
        tenant,
        SOURCE,
        uri,
        source_revision,
        plan.model,
        document,
        content_hash,
        classification,
        json.dumps({"ossie_version": plan.version, "model": plan.model, "imported_by": actor}),
    )


async def _contribution(conn: Any, tenant: str, entity_id: str) -> dict[str, set[str]]:
    """What the entity contributed before this import: concept, edge and link ids."""
    concepts = await conn.fetch(
        "SELECT concept_id::text FROM opencg.concept_source WHERE tenant = $2 AND entity_id = $1",
        entity_id,
        tenant,
    )
    # Only the importer's own evidence: the name matcher also cites the model's
    # entity, for `implemented_by` edges this import must neither drop nor count.
    edges = await conn.fetch(
        "SELECT DISTINCT ev.edge_id::text FROM opencg.relationship_evidence ev "
        "JOIN opencg.entity e ON e.entity_id = ev.entity_id "
        "WHERE e.tenant = $3 AND ev.entity_id = $1 AND ev.extractor_version LIKE $2",
        entity_id,
        _OWN_EVIDENCE,
        tenant,
    )
    links = await conn.fetch(
        "SELECT ev.link_id::text FROM opencg.concept_link_evidence ev "
        "JOIN opencg.entity e ON e.entity_id = ev.entity_id "
        "WHERE e.tenant = $2 AND ev.entity_id = $1",
        entity_id,
        tenant,
    )
    return {
        "concepts": {r["concept_id"] for r in concepts},
        "edges": {r["edge_id"] for r in edges},
        "links": {r["link_id"] for r in links},
    }


async def _insert_or_find(
    conn: Any, insert: Any, select: tuple[Any, ...], preferred_id: str
) -> tuple[bool, Any]:
    """Insert a row under its deterministic id, else find it by its natural key.

    When an owner's edit has moved another row onto the deterministic id, the
    natural key finds nothing and the row is inserted under a fresh id.
    """
    inserted = await insert(preferred_id)
    row = await conn.fetchrow(*select)
    if row is None:
        inserted = await insert(str(uuid.uuid4()))
        row = await conn.fetchrow(*select)
    if row is None:  # pragma: no cover - only a concurrent writer could cause this
        raise RuntimeError("ossie import: could not insert or find a graph row")
    return inserted is not None, row


async def _import_owner(conn: Any, kind_id: Any, provenance_id: Any) -> str | None:
    """The model whose import assigned a concept's current kind, else None.

    The lineage row must be an `import` that assigned this very kind: an owner's
    edit or kind merge since (which keeps the pointer) makes the kind theirs.
    """
    if kind_id is None or provenance_id is None:
        return None
    row = await conn.fetchrow(
        """
        SELECT p.activity, p.detail->>'kind_id' AS kind_id,
               (SELECT i.entity_id::text FROM opencg.graph_provenance_input i
                WHERE i.provenance_id = p.provenance_id AND i.entity_id IS NOT NULL
                LIMIT 1) AS entity_id
        FROM opencg.graph_provenance p WHERE p.provenance_id = $1
        """,
        provenance_id,
    )
    if row is None or row["activity"] != "import" or row["kind_id"] != str(kind_id):
        return None
    return row["entity_id"]


class _Writer:
    """One import's concept, kind, link and edge writes, on the caller's transaction."""

    def __init__(
        self,
        conn: Any,
        *,
        tenant: str,
        actor: str,
        plan: OssiePlan,
        entity_id: str,
        binding: tuple[str, str],
        source_revision: str,
    ) -> None:
        self.conn = conn
        self.tenant = tenant
        self.actor = actor
        self.plan = plan
        self.entity_id = entity_id
        self.content_hash, self.classification = binding
        self.source_revision = source_revision
        self.activity_id = str(uuid.uuid4())
        self.concept_ids: dict[str, str] = {}  # plan key -> concept id, for written concepts
        self.written: dict[str, set[str]] = {"concepts": set(), "edges": set(), "links": set()}
        self.skipped = 0

    def _after(self, element: str | None = None) -> dict[str, Any]:
        after: dict[str, Any] = {
            "entity_id": self.entity_id,
            "source_revision": self.source_revision,
        }
        if element is not None:
            after["element"] = element
        return after

    async def _lineage(
        self, target_kind: str, target_id: str, element: str, extra: dict[str, Any] | None = None
    ) -> int:
        return await write_provenance(
            self.conn,
            tenant=self.tenant,
            target_kind=target_kind,
            target_id=target_id,
            activity="import",
            agent=AGENT,
            activity_id=self.activity_id,
            entity_ids=[self.entity_id],
            detail={"element": element, "ossie_version": self.plan.version, **(extra or {})},
        )

    async def write(self) -> None:
        kinds = await ossie_kind_ids(self.conn, self.tenant, self.actor)
        link_type_live = bool(
            await self.conn.fetchval(
                "SELECT true FROM opencg.concept_link_vocab "
                "WHERE name = 'defined_in' AND deprecated_at IS NULL"
            )
        )
        for concept in self.plan.concepts:
            await self._concept(concept, kinds.get(concept.element), link_type_live)
        rows = await self.conn.fetch(
            "SELECT name FROM opencg.relationship_vocab WHERE deprecated_at IS NULL"
        )
        live_types = {r["name"] for r in rows}
        evidenced: set[str] = set()
        for edge in self.plan.edges:
            await self._edge(edge, live_types, evidenced)

    async def _concept(self, concept: Any, kind_id: str | None, link_type_live: bool) -> None:
        conn, tenant = self.conn, self.tenant
        select = (
            """
            SELECT concept_id::text, name, state, kind_id::text, kind_provenance_id
            FROM opencg.concept
            WHERE tenant = $1 AND dedupe_key = $2 FOR UPDATE
            """,
            tenant,
            concept.key,
        )

        async def insert(concept_id: str) -> str | None:
            # No conflict target: an owner rename keeps the id but changes the
            # dedupe key, so the deterministic id can collide on the key's behalf.
            return await conn.fetchval(
                """
                INSERT INTO opencg.concept (
                  concept_id, tenant, name, dedupe_key, description, aliases, state,
                  confidence, extractor_version, source_entity_id
                ) VALUES ($1, $2, $3, $4, $5, $6, 'confirmed', 1.0, $7, $8)
                ON CONFLICT DO NOTHING
                RETURNING concept_id::text
                """,
                concept_id,
                tenant,
                concept.name,
                concept.key,
                concept.description,
                list(concept.aliases),
                MAPPING_VERSION,
                self.entity_id,
            )

        inserted, row = await _insert_or_find(
            conn, insert, select, _concept_id(tenant, concept.key)
        )
        if row["state"] == "tombstoned":
            self.skipped += 1
            return
        concept_id = row["concept_id"]
        from_state = None if inserted else row["state"]
        if row["state"] == "candidate":
            await conn.execute(
                "UPDATE opencg.concept SET state = 'confirmed', tombstoned_at = NULL, "
                "updated_at = now() WHERE concept_id = $1",
                concept_id,
            )
        await reflect_concept(
            conn, concept_id=concept_id, tenant=tenant, name=row["name"], state="confirmed"
        )
        await conn.execute(
            """
            INSERT INTO opencg.concept_source (
              tenant, concept_id, entity_id, name, description, aliases,
              extractor_version, entity_content_hash, entity_classification
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
            ON CONFLICT (concept_id, entity_id) DO UPDATE SET
              name = EXCLUDED.name,
              description = EXCLUDED.description,
              aliases = EXCLUDED.aliases,
              extractor_version = EXCLUDED.extractor_version,
              entity_content_hash = EXCLUDED.entity_content_hash,
              entity_classification = EXCLUDED.entity_classification,
              last_seen_at = now()
            """,
            tenant,
            concept_id,
            self.entity_id,
            concept.name,
            concept.description,
            list(concept.aliases),
            MAPPING_VERSION,
            self.content_hash,
            self.classification,
        )
        # Only an unkinded concept, or one whose kind this model's import set, is
        # (re)kinded; an owner's kind and another model's import kind are kept (D7).
        assign = kind_id is not None and (
            row["kind_id"] is None
            or await _import_owner(conn, row["kind_id"], row["kind_provenance_id"])
            == self.entity_id
        )
        extra = {"kind_id": kind_id, "refs": [ref("kind", kind_id)]} if assign else None
        pid = await self._lineage("concept", concept_id, concept.path, extra)
        if assign:
            await conn.execute(
                "UPDATE opencg.concept SET kind_id = $2, kind_provenance_id = $3 "
                "WHERE concept_id = $1",
                concept_id,
                kind_id,
                pid,
            )
        await _audit(
            conn,
            actor=self.actor,
            tenant=tenant,
            target_kind="concept",
            target_id=concept_id,
            from_state=from_state,
            to_state="confirmed",
            reason=_REASON,
            before=None,
            after=self._after(concept.path),
        )
        self.concept_ids[concept.key] = concept_id
        self.written["concepts"].add(concept_id)
        if link_type_live:
            await self._link(concept_id, concept.path)

    async def _link(self, concept_id: str, element: str) -> None:
        conn = self.conn

        async def insert(link_id: str) -> str | None:
            # No conflict target: a retargeted link keeps its id.
            return await conn.fetchval(
                """
                INSERT INTO opencg.concept_link (
                  link_id, tenant, concept_id, link_type, entity_id, origin, state, confidence
                ) VALUES ($1, $2, $3, 'defined_in', $4, 'import', 'confirmed', 1.0)
                ON CONFLICT DO NOTHING
                RETURNING link_id::text
                """,
                link_id,
                self.tenant,
                concept_id,
                self.entity_id,
            )

        select = (
            """
            SELECT link_id::text, state FROM opencg.concept_link
            WHERE tenant = $1 AND concept_id = $2 AND link_type = 'defined_in'
              AND entity_id = $3
            FOR UPDATE
            """,
            self.tenant,
            concept_id,
            self.entity_id,
        )
        inserted, row = await _insert_or_find(
            conn, insert, select, _link_id(self.tenant, concept_id, self.entity_id)
        )
        if row["state"] == "tombstoned":
            self.skipped += 1
            return
        link_id = row["link_id"]
        if row["state"] == "candidate":
            await conn.execute(
                "UPDATE opencg.concept_link SET state = 'confirmed', updated_at = now() "
                "WHERE link_id = $1",
                link_id,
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
            self.entity_id,
            self.content_hash,
            self.classification,
        )
        await self._lineage("link", link_id, element, {"refs": [ref("concept", concept_id)]})
        await _audit(
            self.conn,
            actor=self.actor,
            tenant=self.tenant,
            target_kind="link",
            target_id=link_id,
            from_state=None if inserted else row["state"],
            to_state="confirmed",
            reason=_REASON,
            before=None,
            after=self._after(element),
        )
        self.written["links"].add(link_id)

    async def _edge(self, edge: Any, live_types: set[str], evidenced: set[str]) -> None:
        conn, tenant = self.conn, self.tenant
        from_id = self.concept_ids.get(edge.from_key)
        to_id = self.concept_ids.get(edge.to_key)
        if from_id is None or to_id is None or edge.type not in live_types:
            self.skipped += 1
            return

        async def insert(edge_id: str) -> str | None:
            # No conflict target: an edited edge keeps its id under a new triple.
            return await conn.fetchval(
                """
                INSERT INTO opencg.relationship_edge (
                  edge_id, tenant, type, from_concept_id, to_concept_id,
                  state, confidence, extractor_version
                ) VALUES ($1, $2, $3, $4, $5, 'confirmed', 1.0, $6)
                ON CONFLICT DO NOTHING
                RETURNING edge_id::text
                """,
                edge_id,
                tenant,
                edge.type,
                from_id,
                to_id,
                MAPPING_VERSION,
            )

        select = (
            """
            SELECT edge_id::text, state, confidence FROM opencg.relationship_edge
            WHERE tenant = $1 AND from_concept_id = $2 AND type = $3 AND to_concept_id = $4
            FOR UPDATE
            """,
            tenant,
            from_id,
            edge.type,
            to_id,
        )
        inserted, row = await _insert_or_find(
            conn, insert, select, _edge_id(tenant, from_id, edge.type, to_id)
        )
        if row["state"] == "tombstoned":
            self.skipped += 1
            return
        edge_id = row["edge_id"]
        await conn.execute(
            """
            INSERT INTO opencg.relationship_evidence (
              edge_id, entity_id, span, extractor_version, confidence,
              entity_content_hash, entity_classification
            ) VALUES ($1, $2, $3, $4, 1.0, $5, $6)
            """,
            edge_id,
            self.entity_id,
            edge.span,
            MAPPING_VERSION,
            self.content_hash,
            self.classification,
        )
        if edge_id in evidenced:
            return
        evidenced.add(edge_id)
        if row["state"] == "candidate":
            await conn.execute(
                "UPDATE opencg.relationship_edge SET state = 'confirmed', "
                "confidence = GREATEST(confidence, 1.0), updated_at = now() WHERE edge_id = $1",
                edge_id,
            )
        await reflect_edge(
            conn,
            edge_id=edge_id,
            tenant=tenant,
            relationship_type=edge.type,
            from_concept_id=from_id,
            to_concept_id=to_id,
            state="confirmed",
            confidence=1.0,
        )
        await self._lineage("edge", edge_id, edge.span)
        await _audit(
            conn,
            actor=self.actor,
            tenant=tenant,
            target_kind="edge",
            target_id=edge_id,
            from_state=None if inserted else row["state"],
            to_state="confirmed",
            reason=_REASON,
            before=None,
            after=self._after(edge.span),
        )
        self.written["edges"].add(edge_id)

    async def removed(self, before: dict[str, set[str]]) -> dict[str, int]:
        """Audit live elements the model contributed before and no longer does (D9).

        States stay. Tombstoned elements are left alone: no audit row, no kind change.
        """
        counts: dict[str, int] = {}
        # An edge or link on a tombstoned concept was skipped, not removed.
        tables = {
            "concepts": ("concept", "opencg.concept", "concept_id", ""),
            "edges": (
                "edge",
                "opencg.relationship_edge",
                "edge_id",
                " AND NOT EXISTS (SELECT 1 FROM opencg.concept c WHERE c.state = 'tombstoned'"
                " AND c.concept_id IN (t.from_concept_id, t.to_concept_id))",
            ),
            "links": (
                "link",
                "opencg.concept_link",
                "link_id",
                " AND NOT EXISTS (SELECT 1 FROM opencg.concept c WHERE c.state = 'tombstoned'"
                " AND c.concept_id = t.concept_id)",
            ),
        }
        for group, (target_kind, table, column, live_ends) in tables.items():
            gone = sorted(before[group] - self.written[group])
            rows = []
            if gone:
                rows = await self.conn.fetch(
                    f"SELECT t.{column}::text AS id, t.state FROM {table} t "
                    f"WHERE t.{column} = ANY($1::uuid[]) AND t.state <> 'tombstoned'{live_ends} "
                    f"ORDER BY t.{column} FOR UPDATE OF t",
                    gone,
                )
            counts[group] = len(rows)
            if group == "concepts":
                for r in rows:
                    await self._release_kind(r["id"])
            for r in rows:
                await _audit(
                    self.conn,
                    actor=self.actor,
                    tenant=self.tenant,
                    target_kind=target_kind,
                    target_id=r["id"],
                    from_state=r["state"],
                    to_state=r["state"],
                    reason=_REMOVED,
                    before=None,
                    after=self._after(),
                )
        return counts

    async def _release_kind(self, concept_id: str) -> None:
        """A concept this model no longer declares loses the kind its import set (D9).

        Judged by lineage, so a kind tombstoned since is cleared too, and a kind
        an owner or another model set is kept.
        """
        conn = self.conn
        row = await conn.fetchrow(
            "SELECT kind_id::text, kind_provenance_id FROM opencg.concept WHERE concept_id = $1",
            concept_id,
        )
        if await _import_owner(conn, row["kind_id"], row["kind_provenance_id"]) != self.entity_id:
            return
        await conn.execute(
            "UPDATE opencg.concept SET kind_id = $2, kind_provenance_id = $3 WHERE concept_id = $1",
            concept_id,
            None,
            None,
        )
