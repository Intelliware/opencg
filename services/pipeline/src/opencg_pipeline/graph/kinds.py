"""Concept kinds: induction, consolidation, classification and kind-aware extraction.

add-domain-ontology, design D3 to D6 and D14/D15. The pieces:

- `KindCatalogue`: a tenant's live kinds with their published text, embeddings
  and the chunk classifications their model-written labels cite. It answers
  "which kinds may this chunk's prompt carry" (D5's eligibility rule) and
  "which kind does this name mean" (dedupe key on names and confirmed aliases).
- `consolidate`: matches a proposed kind by dedupe key, then by embedding
  similarity, before creating a candidate kind; a reused kind gets the proposed
  name as a *candidate* alias (D4, D15).
- `induce_kinds`: groups a source's concepts by chunk classification, samples
  each group, asks the chat model for a small taxonomy, consolidates it, assigns
  the model's examples under the grounding mode and classifies the rest (D3).
- `classify_concepts`: assigns kinds to unkinded concepts in batches (D6).
- `ExtractionKinds`: the per-chunk kind subset for the text extractor and the
  assignment of the kind each extracted concept names (D5).

Database access goes through `KindStore` (one transaction per pass) and
`KindTx`, so the logic can be tested against an in-memory store. Every chat call
records `opencg_tokens_total` under `kind_induction` or `concept_classify` and
span attributes; every failure is logged and counted, never raised to an ingest.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import random
import re
import time
import uuid
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from opencg_shared import openCGConfig, record_stage_tokens
from opencg_shared.metrics import STAGE_LATENCY, record_kind_assignment, record_kind_induction
from opencg_shared.otel import current_correlation_id
from opentelemetry import trace

from opencg_pipeline.graph.entitlement import normalise_name
from opencg_pipeline.graph.lineage import model_agent, ref, write_provenance

log = logging.getLogger(__name__)
tracer = trace.get_tracer(__name__)

INDUCTION_STAGE = "kind_induction"
CLASSIFY_STAGE = "concept_classify"
INDUCTION_PROMPT_VERSION = "kind-induction/v1"
CLASSIFY_PROMPT_VERSION = "concept-classify/v1"
CLASSIFY_BATCH = 25
_KINDS_PER_CLASSIFY_BATCH = 24
_MAX_KINDS_IN_INDUCTION_PROMPT = 60

# Names too generic to be a kind; the induction prompt bans them too.
GENERIC_KIND_NAMES = frozenset(
    {
        "category",
        "class",
        "code",
        "concept",
        "element",
        "entity",
        "function",
        "general",
        "item",
        "kind",
        "method",
        "misc",
        "miscellaneous",
        "module",
        "noun",
        "object",
        "other",
        "stuff",
        "term",
        "thing",
        "topic",
        "type",
        "unknown",
    }
)
# The built-in Ossie kinds' names (add-ossie-import, D7): never induced or
# extracted, and kept out of the induction prompt's ban list.
RESERVED_KIND_NAMES = frozenset(
    {"semantic model", "semantic dataset", "semantic field", "semantic metric"}
)

CODE_KIND_NAMES = ("Module", "Class", "Function", "Method")
_CODE_NS = uuid.UUID("6e3a4d1e-0000-0000-0000-0000000000cf")


class Chat(Protocol):
    async def chat(self, *, system: str | None, user: str, response_schema: dict | None = None): ...


class Embedder(Protocol):
    async def embed(self, text: str): ...


# --- The catalogue -----------------------------------------------------------


@dataclass
class KindEntry:
    kind_id: str
    state: str
    origin: str
    name: str
    name_key: str
    definition: str | None = None
    aliases: list[str] = field(default_factory=list)
    alias_keys: set[str] = field(default_factory=set)
    # Candidate and rejected alias keys: never matched, never proposed again.
    pending_alias_keys: set[str] = field(default_factory=set)
    rejected_alias_keys: set[str] = field(default_factory=set)
    embedding: list[float] | None = None
    # Classifications the name and definition labels cite; empty = no inputs.
    input_classes: set[str] = field(default_factory=set)

    def eligible_for(self, classification: str) -> bool:
        """D5: no source inputs, or inputs of `classification` only."""
        return not self.input_classes or self.input_classes == {classification}

    def prompt_line(self) -> str:
        return f"- {self.name}: {self.definition}" if self.definition else f"- {self.name}"


def cosine(a: Sequence[float] | None, b: Sequence[float] | None) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


class KindCatalogue:
    """A tenant's live (non-tombstoned) kinds, built from kind and label rows."""

    def __init__(self, entries: Iterable[KindEntry] = ()) -> None:
        self._entries: dict[str, KindEntry] = {e.kind_id: e for e in entries}

    @classmethod
    def from_rows(cls, rows: Iterable[Mapping[str, Any]]) -> KindCatalogue:
        """One row per (kind, label): kind columns plus `field`, `value`,
        `label_state`, `label_dedupe_key` and `input_classes`."""
        entries: dict[str, KindEntry] = {}
        for row in rows:
            kind_id = str(row["kind_id"])
            entry = entries.get(kind_id)
            if entry is None:
                emb = row.get("kind_embedding")
                entry = entries[kind_id] = KindEntry(
                    kind_id=kind_id,
                    state=row["state"],
                    origin=row["origin"],
                    name="",
                    name_key=row.get("dedupe_key") or "",
                    embedding=[float(x) for x in emb] if emb else None,
                )
            fld, value, label_state = row.get("field"), row.get("value"), row.get("label_state")
            if fld is None or value is None:
                continue
            key = row.get("label_dedupe_key") or normalise_name(value)
            classes = {c for c in (row.get("input_classes") or []) if c}
            if fld == "name" and label_state != "rejected":
                entry.name, entry.name_key = value, key
                entry.input_classes |= classes
            elif fld == "definition" and label_state != "rejected":
                entry.definition = value
                entry.input_classes |= classes
            elif fld == "alias":
                if label_state == "confirmed":
                    entry.aliases.append(value)
                    entry.alias_keys.add(key)
                elif label_state == "rejected":
                    entry.rejected_alias_keys.add(key)
                else:
                    entry.pending_alias_keys.add(key)
        return cls(e for e in entries.values() if e.name)

    def __len__(self) -> int:
        return len(self._entries)

    def __iter__(self):
        return iter(self._entries.values())

    def get(self, kind_id: str) -> KindEntry | None:
        return self._entries.get(str(kind_id))

    def add(self, entry: KindEntry) -> None:
        self._entries[entry.kind_id] = entry

    def _domain(self) -> list[KindEntry]:
        # Code and Ossie kinds are assigned only by their own writers.
        return [e for e in self._entries.values() if e.origin not in ("code", "ossie")]

    def held_by_writer(self, name: str) -> bool:
        """Whether a live code or Ossie kind is named `name`, under any rename."""
        key = normalise_name(name)
        return bool(key) and any(
            e.name_key == key
            for e in self._entries.values()
            if e.origin in ("code", "ossie") and e.state != "tombstoned"
        )

    def match(self, name: str) -> KindEntry | None:
        """The domain kind whose name or confirmed alias has `name`'s dedupe key."""
        key = normalise_name(name)
        if not key:
            return None
        domain = self._domain()
        by_name = next((e for e in domain if e.name_key == key), None)
        return by_name or next((e for e in domain if key in e.alias_keys), None)

    def nearest(self, vector: Sequence[float] | None) -> tuple[KindEntry | None, float]:
        best, score = None, 0.0
        for entry in self._domain():
            s = cosine(vector, entry.embedding)
            if s > score:
                best, score = entry, s
        return best, score

    def eligible(self, classification: str, *, strict: bool = False) -> list[KindEntry]:
        return [
            e
            for e in self._domain()
            if e.eligible_for(classification) and (e.state == "confirmed" or not strict)
        ]

    def subset(
        self,
        vector: Sequence[float] | None,
        classification: str,
        k: int,
        *,
        strict: bool = False,
    ) -> list[KindEntry]:
        """D5: up to `k` eligible kinds nearest `vector`, confirmed ones first."""
        if k <= 0:
            return []
        ranked = sorted(
            self.eligible(classification, strict=strict),
            key=lambda e: (e.state == "confirmed", cosine(vector, e.embedding), e.name),
            reverse=True,
        )
        return ranked[:k]


# --- Storage -----------------------------------------------------------------


_CATALOGUE_SQL = """
SELECT k.kind_id::text, k.state, k.origin, k.dedupe_key, k.kind_embedding,
       l.field, l.value, l.state AS label_state, l.dedupe_key AS label_dedupe_key,
       (SELECT array_agg(DISTINCT i.classification)
        FROM opencg.graph_provenance_input i
        WHERE i.provenance_id = l.provenance_id AND i.entity_id IS NOT NULL) AS input_classes
FROM opencg.concept_kind k
LEFT JOIN opencg.kind_label l ON l.kind_id = k.kind_id
WHERE k.tenant = $1 AND k.state <> 'tombstoned'
ORDER BY k.created_at, l.created_at
"""

# Current text contributions of non-code concepts, with their chunk's parent;
# code files and imported Ossie models are not text for a chat model.
_CONTRIBUTIONS_SQL = """
SELECT cs.concept_id::text, cs.entity_id::text, cs.name, cs.description, cs.aliases,
       e.classification, e.parent_entity_id::text, e.title,
       c.name AS concept_name, c.kind_id::text, c.created_at
FROM opencg.concept_source cs
JOIN opencg.entity e ON e.entity_id = cs.entity_id
JOIN opencg.concept c ON c.concept_id = cs.concept_id
WHERE cs.tenant = $1
  AND cs.entity_content_hash = e.content_hash
  AND cs.entity_classification = e.classification
  AND cs.symbol_id IS NULL AND c.symbol_id IS NULL
  AND NOT EXISTS (
    SELECT 1 FROM opencg.entity_graph_state g
    WHERE g.entity_id = cs.entity_id AND g.writer IN ('code', 'ossie')
  )
  AND c.state <> 'tombstoned'
  AND ($2::text IS NULL OR e.source_uri LIKE $2 || '%')
  AND ($3::timestamptz IS NULL OR c.created_at >= $3)
  AND (NOT $4::boolean OR c.kind_id IS NULL)
ORDER BY c.created_at, cs.concept_id, cs.entity_id
"""


class KindTx:
    """Writes on one connection, inside the caller's transaction."""

    def __init__(self, conn: Any, tenant: str) -> None:
        self.conn = conn
        self.tenant = tenant

    async def provenance(self, **kwargs: Any) -> int:
        return await write_provenance(self.conn, tenant=self.tenant, **kwargs)

    async def create_kind(
        self,
        *,
        kind_id: str,
        name: str,
        definition: str | None,
        origin: str,
        state: str,
        embedding: Sequence[float] | None,
        provenance_id: int | None,
        parent_kind_id: str | None = None,
    ) -> str:
        """Insert a kind with its name (and definition) labels; returns the stored id.

        A concurrent writer may have created a live kind with the same name; that
        kind is returned instead and no labels are written.
        """
        key = normalise_name(name)
        stored = await self.conn.fetchval(
            """
            INSERT INTO opencg.concept_kind (
              kind_id, tenant, dedupe_key, parent_kind_id, origin, state, kind_embedding
            ) VALUES ($1, $2, $3, $4, $5, $6, $7)
            ON CONFLICT (tenant, dedupe_key) WHERE state <> 'tombstoned' DO NOTHING
            RETURNING kind_id::text
            """,
            kind_id,
            self.tenant,
            key,
            parent_kind_id,
            origin,
            state,
            list(embedding) if embedding else None,
        )
        if stored is None:
            return str(
                await self.conn.fetchval(
                    """
                    SELECT kind_id::text FROM opencg.concept_kind
                    WHERE tenant = $1 AND dedupe_key = $2 AND state <> 'tombstoned'
                    """,
                    self.tenant,
                    key,
                )
            )
        label_state = "confirmed" if state == "confirmed" else "candidate"
        await self.add_label(
            kind_id=kind_id,
            field="name",
            value=name,
            state=label_state,
            origin=origin,
            provenance_id=provenance_id,
        )
        if definition:
            await self.add_label(
                kind_id=kind_id,
                field="definition",
                value=definition,
                state=label_state,
                origin=origin,
                provenance_id=provenance_id,
            )
        return kind_id

    async def add_label(
        self,
        *,
        kind_id: str,
        field: str,
        value: str,
        state: str,
        origin: str,
        provenance_id: int | None,
    ) -> str:
        label_id = str(uuid.uuid4())
        await self.conn.execute(
            """
            INSERT INTO opencg.kind_label (
              label_id, tenant, kind_id, field, value, dedupe_key, state, origin, provenance_id
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
            """,
            label_id,
            self.tenant,
            kind_id,
            field,
            value,
            normalise_name(value) if field != "definition" else None,
            state,
            origin,
            provenance_id,
        )
        return label_id

    async def set_parent(self, kind_id: str, parent_kind_id: str) -> None:
        await self.conn.execute(
            """
            UPDATE opencg.concept_kind SET parent_kind_id = $2, updated_at = now()
            WHERE kind_id = $1 AND parent_kind_id IS NULL AND kind_id <> $2
            """,
            kind_id,
            parent_kind_id,
        )

    async def assign(self, *, concept_id: str, kind_id: str, provenance_id: int) -> bool:
        """Kind an unkinded concept; an existing assignment is never overwritten."""
        done = await self.conn.fetchval(
            """
            UPDATE opencg.concept SET kind_id = $2, kind_provenance_id = $3
            WHERE concept_id = $1 AND kind_id IS NULL
            RETURNING true
            """,
            concept_id,
            kind_id,
            provenance_id,
        )
        return bool(done)


class KindStore:
    """Reads and transactions for induction and classification."""

    def __init__(self, pool: Any, tenant: str) -> None:
        self._pool = pool
        self.tenant = tenant

    async def catalogue(self) -> KindCatalogue:
        async with self._pool.acquire() as conn:
            return await load_catalogue(conn, self.tenant)

    async def contributions(
        self,
        *,
        source_prefix: str | None,
        since: Any = None,
        unkinded_only: bool = False,
    ) -> list[dict[str, Any]]:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                _CONTRIBUTIONS_SQL,
                self.tenant,
                _like_prefix(source_prefix),
                since,
                unkinded_only,
            )
        return [dict(r) for r in rows]

    def transaction(self) -> _StoreTx:
        return _StoreTx(self._pool, self.tenant)


class _StoreTx:
    def __init__(self, pool: Any, tenant: str) -> None:
        self._pool = pool
        self._tenant = tenant
        self._acquire: Any = None
        self._tx: Any = None

    async def __aenter__(self) -> KindTx:
        self._acquire = self._pool.acquire()
        conn = await self._acquire.__aenter__()
        self._tx = conn.transaction()
        await self._tx.__aenter__()
        return KindTx(conn, self._tenant)

    async def __aexit__(self, *exc: Any) -> None:
        try:
            await self._tx.__aexit__(*exc)
        finally:
            await self._acquire.__aexit__(*exc)


async def load_catalogue(conn: Any, tenant: str) -> KindCatalogue:
    rows = await conn.fetch(_CATALOGUE_SQL, tenant)
    return KindCatalogue.from_rows(dict(r) for r in rows)


def _like_prefix(prefix: str | None) -> str | None:
    if not prefix:
        return None
    return prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def code_kind_ids(conn: Any, tenant: str) -> dict[str, str]:
    """`{"module"|"class"|"function"|"method": kind_id}`, creating them for a new tenant (D2)."""
    rows = await conn.fetch(
        """
        SELECT dedupe_key, kind_id::text FROM opencg.concept_kind
        WHERE tenant = $1 AND origin = 'code' AND state <> 'tombstoned'
        """,
        tenant,
    )
    found = {r["dedupe_key"]: r["kind_id"] for r in rows}
    wanted = ["code", *(n.lower() for n in CODE_KIND_NAMES)]
    if all(k in found for k in wanted):
        return {k: found[k] for k in wanted if k != "code"}
    tx = KindTx(conn, tenant)
    for name in ["Code", *CODE_KIND_NAMES]:
        key = name.lower()
        if key in found:
            continue
        found[key] = await tx.create_kind(
            kind_id=str(uuid.uuid5(_CODE_NS, f"{tenant}:{key}")),
            name=name,
            definition=None,
            origin="code",
            state="confirmed",
            embedding=None,
            provenance_id=None,
            parent_kind_id=found.get("code") if key != "code" else None,
        )
    return {k: found[k] for k in wanted if k != "code"}


# --- Consolidation (D4) --------------------------------------------------------


@dataclass
class Consolidated:
    kind_id: str
    created: bool
    alias_added: bool = False


def is_generic(name: str) -> bool:
    key = normalise_name(name)
    return not key or key in GENERIC_KIND_NAMES or key in RESERVED_KIND_NAMES or len(key) < 3


def kind_text(name: str, definition: str | None) -> str:
    return f"{name}: {definition}" if definition else name


async def embed_kind(
    embedder: Embedder | None,
    cfg: openCGConfig,
    text: str,
    *,
    stage: str,
) -> list[float] | None:
    """Embed a kind's `name: definition` (token-accounted); None without an embedder."""
    if embedder is None:
        return None
    prefix = cfg.embeddings.profile.query_prefix if cfg.retrieval.basics.query_prefix else ""
    try:
        result = await embedder.embed(prefix + text)
    except Exception as exc:
        log.warning("kind embedding failed: %s", exc)
        return None
    record_stage_tokens(
        stage=stage,
        tenant=cfg.tenant,
        tokens_in=result.tokens_in,
        tokens_out=0,
        model=result.model,
        provider=result.provider,
    )
    return list(result.vector)


async def consolidate(
    tx: KindTx,
    catalogue: KindCatalogue,
    *,
    name: str,
    definition: str | None,
    embedding: Sequence[float] | None,
    similarity: float,
    provenance_id: int,
    origin: str = "induced",
) -> Consolidated | None:
    """Reuse a matching kind or create a candidate one; None for a generic name."""
    if is_generic(name) or catalogue.held_by_writer(name):
        return None
    key = normalise_name(name)
    match = catalogue.match(name)
    if match is not None:
        return Consolidated(match.kind_id, created=False)
    nearest, score = catalogue.nearest(embedding)
    if nearest is not None and score >= similarity:
        added = False
        known = {nearest.name_key, *nearest.alias_keys, *nearest.pending_alias_keys}
        if key not in known and key not in nearest.rejected_alias_keys:
            await tx.add_label(
                kind_id=nearest.kind_id,
                field="alias",
                value=name,
                state="candidate",
                origin=origin,
                provenance_id=provenance_id,
            )
            nearest.pending_alias_keys.add(key)
            added = True
        return Consolidated(nearest.kind_id, created=False, alias_added=added)
    new_id = str(uuid.uuid4())
    kind_id = await tx.create_kind(
        kind_id=new_id,
        name=name,
        definition=definition,
        origin=origin,
        state="candidate",
        embedding=embedding,
        provenance_id=provenance_id,
    )
    if kind_id != new_id and await _held_by_a_writer(tx, catalogue, kind_id):
        return None
    entry = catalogue.get(kind_id)
    if entry is None:
        entry = KindEntry(
            kind_id=kind_id,
            state="candidate",
            origin=origin,
            name=name,
            name_key=key,
            definition=definition,
            embedding=list(embedding) if embedding else None,
        )
        catalogue.add(entry)
    return Consolidated(kind_id, created=True)


# --- Model calls ---------------------------------------------------------------

_INDUCTION_SCHEMA = {
    "type": "object",
    "properties": {
        "kinds": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "definition": {"type": "string"},
                    "parent": {"type": "string"},
                    "examples": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["name", "definition"],
            },
        }
    },
    "required": ["kinds"],
}

_CLASSIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "assignments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"index": {"type": "integer"}, "kind": {"type": ["string", "null"]}},
                "required": ["index"],
            },
        }
    },
    "required": ["assignments"],
}


@dataclass
class ProposedKind:
    name: str
    definition: str | None
    parent: str | None
    examples: list[str]


def build_induction_prompt(
    sample: Sequence[tuple[str, Sequence[tuple[str, str | None]]]],
    existing: Sequence[KindEntry],
    max_kinds: int,
) -> tuple[str, str]:
    """(system, user). `sample` is [(document title, [(concept name, description)])]."""
    banned = ", ".join(sorted(GENERIC_KIND_NAMES))
    system = (
        "You design a small domain ontology. From the concepts below, which were "
        "extracted from one organisation's documents, propose the KINDS of thing they "
        "are: specific, reusable categories such as 'Payment rail', 'Regulatory control' "
        "or 'Internal system'. Produce ONLY a JSON object:\n"
        '  {"kinds": [{"name", "definition", "parent"?, "examples": [...]}]}\n'
        f"- At most {max_kinds} kinds. Names are 1-4 word singular noun phrases in title case.\n"
        "- definition: one sentence.\n"
        "- parent: optional; the name of an existing or proposed kind this one specialises.\n"
        "- examples: up to three concept names copied exactly from the input.\n"
        "- Reuse an existing kind's exact name when it fits instead of inventing a synonym.\n"
        f"- Never use generic names such as: {banned}.\n"
        "Output JSON only, no commentary."
    )
    lines: list[str] = []
    if existing:
        lines.append("Existing kinds:")
        lines.extend(e.prompt_line() for e in existing[:_MAX_KINDS_IN_INDUCTION_PROMPT])
        lines.append("")
    lines.append("Concepts:")
    for title, concepts in sample:
        lines.append(f"## {title}")
        for name, description in concepts:
            lines.append(f"- {name}: {description}" if description else f"- {name}")
    return system, "\n".join(lines)


def parse_json_object(raw: str) -> dict[str, Any] | None:
    s = raw.strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s)
        s = re.sub(r"\s*```\s*$", "", s)
    first, last = s.find("{"), s.rfind("}")
    if first == -1 or last <= first:
        return None
    try:
        data = json.loads(s[first : last + 1])
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def parse_induction(raw: str, max_kinds: int) -> list[ProposedKind] | None:
    """The proposed kinds, generic names dropped and capped; None when not valid JSON."""
    data = parse_json_object(raw)
    if data is None or not isinstance(data.get("kinds"), list):
        return None
    out: list[ProposedKind] = []
    seen: set[str] = set()
    for item in data["kinds"]:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            continue
        name = " ".join(item["name"].split())
        key = normalise_name(name)
        if is_generic(name) or key in seen:
            continue
        seen.add(key)
        definition = item.get("definition") if isinstance(item.get("definition"), str) else None
        parent = item.get("parent") if isinstance(item.get("parent"), str) else None
        examples = [e for e in item.get("examples") or [] if isinstance(e, str)][:3]
        out.append(
            ProposedKind(
                name=name,
                definition=(definition or "").strip() or None,
                parent=(parent or "").strip() or None,
                examples=examples,
            )
        )
        if len(out) >= max_kinds:
            break
    return out


def build_classify_prompt(
    concepts: Sequence[tuple[str, str | None]], kinds: Sequence[KindEntry]
) -> tuple[str, str]:
    system = (
        "You assign each numbered concept to ONE kind from the list, or null when none "
        "fits. Produce ONLY a JSON object:\n"
        '  {"assignments": [{"index": <number>, "kind": "<kind name>" | null}]}\n'
        "Use kind names exactly as listed. Output JSON only, no commentary."
    )
    lines = ["Kinds:", *(k.prompt_line() for k in kinds), "", "Concepts:"]
    for i, (name, description) in enumerate(concepts):
        lines.append(f"{i}. {name}: {description}" if description else f"{i}. {name}")
    return system, "\n".join(lines)


def parse_classification(raw: str, count: int) -> dict[int, str] | None:
    data = parse_json_object(raw)
    if data is None or not isinstance(data.get("assignments"), list):
        return None
    out: dict[int, str] = {}
    for item in data["assignments"]:
        if not isinstance(item, dict):
            continue
        index, kind = item.get("index"), item.get("kind")
        if isinstance(index, int) and 0 <= index < count and isinstance(kind, str) and kind:
            out[index] = kind
    return out


async def _chat_call(
    chat: Any,
    *,
    stage: str,
    tenant: str,
    system: str,
    user: str,
    schema: dict,
    timeout: float,
    attributes: Mapping[str, Any],
):
    started = time.perf_counter()
    with tracer.start_as_current_span(f"pipeline.{stage}") as span:
        correlation_id = current_correlation_id()
        if correlation_id:
            span.set_attribute("correlation_id", correlation_id)
        span.set_attribute("stage", stage)
        span.set_attribute("tenant", tenant)
        for key, value in attributes.items():
            span.set_attribute(key, value)
        try:
            result = await asyncio.wait_for(
                chat.chat(system=system, user=user, response_schema=schema), timeout=timeout
            )
        except Exception as exc:
            span.set_attribute("error.reason", type(exc).__name__)
            raise
        elapsed = time.perf_counter() - started
        STAGE_LATENCY.labels(stage=stage).observe(elapsed)
        cost = record_stage_tokens(
            stage=stage,
            tenant=tenant,
            tokens_in=result.tokens_in,
            tokens_out=result.tokens_out,
            model=result.model,
            provider=result.provider,
        )
        span.set_attribute("model", result.model)
        span.set_attribute("provider", result.provider)
        span.set_attribute("tokens_in", result.tokens_in)
        span.set_attribute("tokens_out", result.tokens_out)
        span.set_attribute("latency_ms", int(elapsed * 1000))
        span.set_attribute("cost_usd", cost if cost is not None else -1.0)
        span.set_attribute("cost_priced", cost is not None)
        return result


# --- Induction (D3) -------------------------------------------------------------


@dataclass
class OntologySummary:
    kinds_created: int = 0
    kinds_reused: int = 0
    concepts_kinded: int = 0
    passes: int = 0
    skipped: int = 0
    errors: int = 0

    def add(self, other: OntologySummary) -> None:
        for name in ("kinds_created", "kinds_reused", "concepts_kinded", "passes"):
            setattr(self, name, getattr(self, name) + getattr(other, name))
        self.skipped += other.skipped
        self.errors += other.errors


@dataclass
class _Group:
    classification: str
    concepts: set[str] = field(default_factory=set)
    # chunk id -> [(concept id, name, description)]
    chunks: dict[str, list[tuple[str, str, str | None]]] = field(default_factory=dict)
    parents: dict[str, str] = field(default_factory=dict)
    titles: dict[str, str] = field(default_factory=dict)
    kinded: set[str] = field(default_factory=set)


def group_by_classification(rows: Iterable[Mapping[str, Any]]) -> dict[str, _Group]:
    """Each chunk classification's concepts and the text its chunks contributed."""
    groups: dict[str, _Group] = {}
    for row in rows:
        cls = str(row["classification"])
        group = groups.setdefault(cls, _Group(cls))
        concept_id, chunk = str(row["concept_id"]), str(row["entity_id"])
        group.concepts.add(concept_id)
        if row.get("kind_id"):
            group.kinded.add(concept_id)
        group.chunks.setdefault(chunk, []).append(
            (concept_id, row.get("name") or row.get("concept_name") or "", row.get("description"))
        )
        group.parents[chunk] = str(row.get("parent_entity_id") or chunk)
        group.titles[chunk] = row.get("title") or ""
    return groups


def stratified_sample(group: _Group, *, sample_chunks: int, seed: str) -> list[str]:
    """Up to `sample_chunks` chunk ids, round-robin over parent documents."""
    by_parent: dict[str, list[str]] = defaultdict(list)
    for chunk in sorted(group.chunks):
        by_parent[group.parents[chunk]].append(chunk)
    rng = random.Random(seed)
    parents = sorted(by_parent)
    rng.shuffle(parents)
    for chunks in by_parent.values():
        rng.shuffle(chunks)
    picked: list[str] = []
    while len(picked) < sample_chunks and any(by_parent[p] for p in parents):
        for parent in parents:
            if by_parent[parent] and len(picked) < sample_chunks:
                picked.append(by_parent[parent].pop())
    return picked


def budget_sample(
    group: _Group, chunks: Sequence[str], *, sample_tokens: int
) -> tuple[list[str], list[tuple[str, list[tuple[str, str | None]]]], dict[str, set[str]]]:
    """Trim the sample to `sample_tokens` (~4 characters a token).

    Returns (chunks kept, prompt sections, concept id -> chunks that showed it).
    """
    budget = sample_tokens * 4
    used = 0
    kept: list[str] = []
    sections: list[tuple[str, list[tuple[str, str | None]]]] = []
    shown: dict[str, set[str]] = defaultdict(set)
    for chunk in chunks:
        lines: list[tuple[str, str | None]] = []
        for concept_id, name, description in group.chunks[chunk]:
            if not name:
                continue
            desc = (description or "")[:300] or None
            cost = len(name) + len(desc or "") + 4
            if used + cost > budget:
                break
            used += cost
            lines.append((name, desc))
            shown[concept_id].add(chunk)
        if not lines:
            if used >= budget:
                break
            continue
        kept.append(chunk)
        sections.append((group.titles.get(chunk) or "Document", lines))
    return kept, sections, dict(shown)


class OntologyRunner:
    """Induction and classification for one tenant with one chat client."""

    def __init__(
        self,
        *,
        store: KindStore,
        cfg: openCGConfig,
        chat: Any,
        embedder: Embedder | None,
    ) -> None:
        self.store = store
        self.cfg = cfg
        self.onto = cfg.graph.ontology
        self.chat = chat
        self.embedder = embedder
        self.timeout = cfg.providers.extraction.timeout_seconds * 4

    @property
    def strict(self) -> bool:
        return self.onto.grounding == "strict"

    async def induce(
        self, *, source_prefix: str, since: Any = None, classify_rest: bool = True
    ) -> OntologySummary:
        """D3 for one source: one pass per classification group at the threshold."""
        summary = OntologySummary()
        try:
            rows = await self.store.contributions(source_prefix=source_prefix, since=since)
        except Exception as exc:
            log.warning("kind induction could not read %s: %s", source_prefix, exc)
            record_kind_induction("error")
            summary.errors += 1
            return summary
        groups = group_by_classification(rows)
        for classification in sorted(groups):
            group = groups[classification]
            if len(group.concepts) < self.onto.min_new_concepts:
                record_kind_induction("skipped")
                summary.skipped += 1
                continue
            try:
                result = await self._induce_group(group, source_prefix)
            except Exception as exc:
                log.warning(
                    "kind induction failed for %s (%s): %s", source_prefix, classification, exc
                )
                record_kind_induction("error")
                summary.errors += 1
                continue
            record_kind_induction("ok")
            summary.add(result)
            if classify_rest:
                rest = group.concepts - group.kinded
                if rest:
                    summary.add(await self.classify_group(group, only=rest))
        return summary

    async def _induce_group(self, group: _Group, source_prefix: str) -> OntologySummary:
        summary = OntologySummary(passes=1)
        catalogue = await self.store.catalogue()
        chunks = stratified_sample(
            group,
            sample_chunks=self.onto.sample_chunks,
            seed=f"{source_prefix}|{group.classification}",
        )
        kept, sections, shown = budget_sample(group, chunks, sample_tokens=self.onto.sample_tokens)
        if not sections:
            raise ValueError("no concept text to sample")
        existing = catalogue.subset(None, group.classification, _MAX_KINDS_IN_INDUCTION_PROMPT)
        system, user = build_induction_prompt(sections, existing, self.onto.max_kinds_per_run)
        result = await _chat_call(
            self.chat,
            stage=INDUCTION_STAGE,
            tenant=self.cfg.tenant,
            system=system,
            user=user,
            schema=_INDUCTION_SCHEMA,
            timeout=self.timeout,
            attributes={
                "classification": group.classification,
                "sample_chunks": len(kept),
                "source": source_prefix,
            },
        )
        proposed = parse_induction(result.content, self.onto.max_kinds_per_run)
        if proposed is None:
            raise ValueError("kind induction returned invalid JSON")
        agent = model_agent(result.provider, result.model, INDUCTION_PROMPT_VERSION)
        activity_id = str(uuid.uuid4())
        embeddings = [
            await embed_kind(
                self.embedder, self.cfg, kind_text(p.name, p.definition), stage=INDUCTION_STAGE
            )
            for p in proposed
        ]
        # Concepts shown to the model, by dedupe key of the text it saw.
        shown_by_key: dict[str, str] = {}
        for chunk in kept:
            for concept_id, name, _ in group.chunks[chunk]:
                if concept_id in shown:
                    shown_by_key.setdefault(normalise_name(name), concept_id)
        async with self.store.transaction() as tx:
            resolved: dict[str, str] = {}
            created: list[tuple[str, ProposedKind]] = []
            for prop, embedding in zip(proposed, embeddings, strict=True):
                if catalogue.held_by_writer(prop.name):
                    continue
                kind_id = str(uuid.uuid4())
                existing_match = catalogue.match(prop.name)
                target = existing_match.kind_id if existing_match else None
                if target is None:
                    nearest, score = catalogue.nearest(embedding)
                    if nearest is not None and score >= self.onto.kind_similarity:
                        target = nearest.kind_id
                examples = [
                    shown_by_key[k] for k in map(normalise_name, prop.examples) if k in shown_by_key
                ]
                pid = await tx.provenance(
                    target_kind="kind",
                    target_id=target or kind_id,
                    activity="kind_induction",
                    agent=agent,
                    activity_id=activity_id,
                    used_entity_ids=kept,
                    detail={
                        "classification": group.classification,
                        "sample_chunks": len(kept),
                        "source": source_prefix,
                        "example_concept_ids": examples,
                        "refs": [ref("concept", c) for c in examples],
                    },
                )
                outcome = await _consolidate_with_id(
                    tx, catalogue, prop, embedding, self.onto.kind_similarity, pid, kind_id
                )
                if outcome is None:
                    continue
                resolved[normalise_name(prop.name)] = outcome.kind_id
                if outcome.created:
                    summary.kinds_created += 1
                    created.append((outcome.kind_id, prop))
                else:
                    summary.kinds_reused += 1
                entry = catalogue.get(outcome.kind_id)
                assignable = entry is not None and (entry.state == "confirmed" or not self.strict)
                for concept_id in examples:
                    if not assignable:
                        record_kind_assignment(self.onto.grounding, "rejected")
                        continue
                    apid = await tx.provenance(
                        target_kind="concept",
                        target_id=concept_id,
                        activity="kind_induction",
                        agent=agent,
                        activity_id=activity_id,
                        entity_ids=sorted(shown.get(concept_id, ())),
                        detail={"kind_id": outcome.kind_id, "refs": [ref("kind", outcome.kind_id)]},
                    )
                    if await tx.assign(
                        concept_id=concept_id, kind_id=outcome.kind_id, provenance_id=apid
                    ):
                        group.kinded.add(concept_id)
                        summary.concepts_kinded += 1
                        record_kind_assignment(self.onto.grounding, "assigned")
            for kind_id, prop in created:
                if not prop.parent:
                    continue
                parent = resolved.get(normalise_name(prop.parent))
                if parent is None:
                    match = catalogue.match(prop.parent)
                    parent = match.kind_id if match else None
                if parent and parent != kind_id:
                    await tx.set_parent(kind_id, parent)
        return summary

    async def classify_group(self, group: _Group, *, only: set[str]) -> OntologySummary:
        """D6 for one classification group: batches of 25, each its own transaction."""
        summary = OntologySummary()
        catalogue = await self.store.catalogue()
        kinds = catalogue.eligible(group.classification, strict=self.strict)
        if not kinds:
            return summary
        # concept id -> (name, description, chunks whose text is shown)
        texts: dict[str, tuple[str, str | None, set[str]]] = {}
        for chunk in sorted(group.chunks):
            for concept_id, name, description in group.chunks[chunk]:
                if concept_id not in only or not name:
                    continue
                prev = texts.get(concept_id)
                if prev is None:
                    texts[concept_id] = (name, description, {chunk})
                else:
                    prev[2].add(chunk)
                    if not prev[1] and description:
                        texts[concept_id] = (prev[0], description, prev[2])
        ids = sorted(texts)
        for start in range(0, len(ids), CLASSIFY_BATCH):
            batch = ids[start : start + CLASSIFY_BATCH]
            try:
                summary.add(await self._classify_batch(group, batch, texts, catalogue, kinds))
            except Exception as exc:
                log.warning("concept classification batch failed: %s", exc)
                summary.errors += 1
        return summary

    async def _batch_kinds(
        self, batch: Sequence[str], texts: Mapping[str, Any], kinds: list[KindEntry]
    ) -> list[KindEntry]:
        if len(kinds) <= _KINDS_PER_CLASSIFY_BATCH or self.embedder is None:
            ranked = sorted(kinds, key=lambda e: (e.state == "confirmed", e.name), reverse=True)
            return ranked[:_KINDS_PER_CLASSIFY_BATCH]
        picked: dict[str, KindEntry] = {}
        per_concept = max(1, self.onto.kinds_per_chunk)
        for concept_id in batch:
            vector = await embed_kind(
                self.embedder, self.cfg, texts[concept_id][0], stage=CLASSIFY_STAGE
            )
            ranked = sorted(
                kinds,
                key=lambda e, v=vector: (e.state == "confirmed", cosine(v, e.embedding)),
                reverse=True,
            )
            for entry in ranked[:per_concept]:
                picked.setdefault(entry.kind_id, entry)
            if len(picked) >= _KINDS_PER_CLASSIFY_BATCH:
                break
        return list(picked.values())[:_KINDS_PER_CLASSIFY_BATCH]

    async def _classify_batch(
        self,
        group: _Group,
        batch: Sequence[str],
        texts: Mapping[str, tuple[str, str | None, set[str]]],
        catalogue: KindCatalogue,
        kinds: list[KindEntry],
    ) -> OntologySummary:
        summary = OntologySummary()
        offered = await self._batch_kinds(batch, texts, kinds)
        system, user = build_classify_prompt(
            [(texts[c][0], (texts[c][1] or "")[:300] or None) for c in batch], offered
        )
        result = await _chat_call(
            self.chat,
            stage=CLASSIFY_STAGE,
            tenant=self.cfg.tenant,
            system=system,
            user=user,
            schema=_CLASSIFY_SCHEMA,
            timeout=self.timeout,
            attributes={"classification": group.classification, "concepts": len(batch)},
        )
        answers = parse_classification(result.content, len(batch))
        if answers is None:
            raise ValueError("concept classification returned invalid JSON")
        offered_ids = {k.kind_id for k in offered}
        agent = model_agent(result.provider, result.model, CLASSIFY_PROMPT_VERSION)
        activity_id = str(uuid.uuid4())
        async with self.store.transaction() as tx:
            for index, kind_name in sorted(answers.items()):
                entry = catalogue.match(kind_name)
                ok = (
                    entry is not None
                    and entry.kind_id in offered_ids
                    and (entry.state == "confirmed" or not self.strict)
                )
                if not ok or entry is None:
                    record_kind_assignment(self.onto.grounding, "rejected")
                    continue
                concept_id = batch[index]
                pid = await tx.provenance(
                    target_kind="concept",
                    target_id=concept_id,
                    activity="classification",
                    agent=agent,
                    activity_id=activity_id,
                    entity_ids=sorted(texts[concept_id][2]),
                    detail={"kind_id": entry.kind_id, "refs": [ref("kind", entry.kind_id)]},
                )
                if await tx.assign(concept_id=concept_id, kind_id=entry.kind_id, provenance_id=pid):
                    group.kinded.add(concept_id)
                    summary.concepts_kinded += 1
                    record_kind_assignment(self.onto.grounding, "assigned")
        return summary

    async def classify(self, *, source_prefix: str | None, limit: int | None) -> OntologySummary:
        """`classify-concepts`: unkinded concepts, grouped by chunk classification."""
        summary = OntologySummary()
        rows = await self.store.contributions(source_prefix=source_prefix, unkinded_only=True)
        if limit is not None:
            allowed: list[str] = list(dict.fromkeys(str(r["concept_id"]) for r in rows))[:limit]
            keep = set(allowed)
            rows = [r for r in rows if str(r["concept_id"]) in keep]
        groups = group_by_classification(rows)
        done: set[str] = set()
        for classification in sorted(groups):
            group = groups[classification]
            result = await self.classify_group(group, only=group.concepts - done)
            done |= group.kinded
            summary.add(result)
        return summary


# Kinds only their own writer assigns: never reached through a name fallback.
_WRITER_ORIGINS = ("code", "ossie")


async def _held_by_a_writer(tx: KindTx, catalogue: KindCatalogue, kind_id: str) -> bool:
    """Whether `create_kind`'s unique-name fallback answered a code or Ossie kind.

    An owner may rename such a kind (say "Semantic field" to "Measure"), so the
    reserved names alone don't keep extraction and induction away from it.
    """
    if kind_id in (None, "None"):
        # `create_kind` found no live kind to fall back to: refuse rather than guess.
        return True
    entry = catalogue.get(kind_id)
    if entry is not None:
        return entry.origin in _WRITER_ORIGINS
    origin = await tx.conn.fetchval(
        "SELECT origin FROM opencg.concept_kind WHERE kind_id = $1", kind_id
    )
    return origin in _WRITER_ORIGINS


async def _consolidate_with_id(
    tx: KindTx,
    catalogue: KindCatalogue,
    prop: ProposedKind,
    embedding: Sequence[float] | None,
    similarity: float,
    provenance_id: int,
    kind_id: str,
) -> Consolidated | None:
    """`consolidate` with the new kind's id fixed in advance (its lineage row names it)."""
    if catalogue.match(prop.name) is None:
        nearest, score = catalogue.nearest(embedding)
        if nearest is None or score < similarity:
            stored = await tx.create_kind(
                kind_id=kind_id,
                name=prop.name,
                definition=prop.definition,
                origin="induced",
                state="candidate",
                embedding=embedding,
                provenance_id=provenance_id,
            )
            if stored != kind_id and await _held_by_a_writer(tx, catalogue, stored):
                return None
            if catalogue.get(stored) is None:
                catalogue.add(
                    KindEntry(
                        kind_id=stored,
                        state="candidate",
                        origin="induced",
                        name=prop.name,
                        name_key=normalise_name(prop.name),
                        definition=prop.definition,
                        embedding=list(embedding) if embedding else None,
                    )
                )
            return Consolidated(stored, created=stored == kind_id)
    return await consolidate(
        tx,
        catalogue,
        name=prop.name,
        definition=prop.definition,
        embedding=embedding,
        similarity=similarity,
        provenance_id=provenance_id,
    )


# --- Kind-aware extraction (D5) ---------------------------------------------------


class ExtractionKinds:
    """The extractor's per-chunk kind subset, and the assignment of extracted kinds.

    Loaded once per run (or `re-extract`); kinds created along the way join the
    catalogue, so later chunks see them.
    """

    def __init__(
        self,
        *,
        catalogue: KindCatalogue,
        cfg: openCGConfig,
        embedder: Embedder | None,
    ) -> None:
        self.catalogue = catalogue
        self.cfg = cfg
        self.onto = cfg.graph.ontology
        self.embedder = embedder

    @property
    def mode(self) -> str:
        return self.onto.grounding

    def subset(self, vector: Sequence[float] | None, classification: str) -> list[KindEntry]:
        return self.catalogue.subset(
            vector,
            classification,
            self.onto.kinds_per_chunk,
            strict=self.mode == "strict",
        )

    async def assign(
        self,
        conn: Any,
        *,
        tenant: str,
        concept_id: str,
        kind_name: str,
        chunk_id: str,
        agent: str,
        activity_id: str,
    ) -> bool:
        """Resolve `kind_name` under the grounding mode and kind the concept if unkinded."""
        tx = KindTx(conn, tenant)
        entry = self.catalogue.match(kind_name)
        if self.mode == "strict":
            if entry is None or entry.state != "confirmed":
                record_kind_assignment("strict", "rejected")
                return False
            kind_id = entry.kind_id
        elif entry is not None:
            kind_id = entry.kind_id
        else:
            if is_generic(kind_name) or self.catalogue.held_by_writer(kind_name):
                record_kind_assignment("annotate", "rejected")
                return False
            embedding = await embed_kind(
                self.embedder, self.cfg, kind_name, stage="graph_extract_text"
            )
            new_id = str(uuid.uuid4())
            nearest, score = self.catalogue.nearest(embedding)
            target = (
                nearest.kind_id
                if nearest is not None and score >= self.onto.kind_similarity
                else new_id
            )
            pid = await tx.provenance(
                target_kind="kind",
                target_id=target,
                activity="extraction",
                agent=agent,
                activity_id=activity_id,
                entity_ids=[chunk_id],
                detail={},
            )
            outcome = await _consolidate_with_id(
                tx,
                self.catalogue,
                ProposedKind(name=kind_name.strip(), definition=None, parent=None, examples=[]),
                embedding,
                self.onto.kind_similarity,
                pid,
                new_id,
            )
            if outcome is None:
                record_kind_assignment("annotate", "rejected")
                return False
            kind_id = outcome.kind_id
        pid = await tx.provenance(
            target_kind="concept",
            target_id=concept_id,
            activity="extraction",
            agent=agent,
            activity_id=activity_id,
            entity_ids=[chunk_id],
            detail={"kind_id": kind_id, "refs": [ref("kind", kind_id)]},
        )
        assigned = await tx.assign(concept_id=concept_id, kind_id=kind_id, provenance_id=pid)
        if assigned:
            record_kind_assignment(self.mode, "assigned")
        return assigned


async def load_extraction_kinds(
    pool: Any, cfg: openCGConfig, embedder: Embedder | None
) -> ExtractionKinds | None:
    """The run's kind context, or None when the ontology tables can't be read."""
    try:
        async with pool.acquire() as conn:
            catalogue = await load_catalogue(conn, cfg.tenant)
    except Exception as exc:
        log.warning("could not load concept kinds; extracting without them: %s", exc)
        return None
    return ExtractionKinds(catalogue=catalogue, cfg=cfg, embedder=embedder)
