"""Declared document links: parsing and the ingest-time writer (add-document-links).

A Markdown document declares links in two ways (design D2):

- front-matter keys from `graph.document_links.front_matter_keys` (default
  `refers_to` -> `refers_to`, `related` -> `related_to`), naming targets by their
  front-matter `id`;
- relative inline Markdown links outside front matter and fenced code, as
  `links_to` links to the target file's `git://<repo>/<path>` URI.

`write_document_links` replaces a document's stored links with the declared set
in one audited transaction (design D4). Links store the reference; reads resolve
it (design D5, `opencg_pipeline.storage.document_links`).
"""

from __future__ import annotations

import json
import logging
import posixpath
import re
import unicodedata
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote

from opencg_shared.metrics import record_audit_write, record_document_link_write

from opencg_ingestion.connectors.git import reference_string
from opencg_ingestion.markdown import FenceTracker, front_matter, parse_front_matter

log = logging.getLogger(__name__)

MAX_PER_KEY = 100
MAX_MARKDOWN_LINKS = 500
MAX_URI = 2000
LINK_TYPES = ("refers_to", "related_to", "links_to")

_LINK_NS = uuid.UUID("6e3a4d1e-0000-0000-0000-000000000020")

# An inline link: `[text](target)`, `[text](<target>)`, with an optional title
# after the target. The text may hold one level of nested brackets. An image
# (`![alt](src)`) is matched too, and skipped by the caller.
_INLINE_LINK = re.compile(
    r"(?P<bang>!?)\[(?:[^\[\]\n]|\[[^\[\]\n]*\])*\]"
    r"\(\s*(?:<(?P<angle>[^<>\n]*)>|(?P<bare>[^\s()<>]+(?:\([^\s()]*\)[^\s()<>]*)*))"
    r"(?:\s+(?:\"[^\"\n]*\"|'[^'\n]*'|\([^()\n]*\)))?\s*\)"
)
_CODE_SPAN = re.compile(r"(`+)(?:(?!\1).)+?\1")
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:")


@dataclass(frozen=True)
class DeclaredLink:
    link_type: str
    target_kind: str  # "doc_id" or "uri"
    target_ref: str
    declared_in: str  # "front_matter:<key>" or "markdown"

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.link_type, self.target_kind, self.target_ref)


def link_id(tenant: str, source_entity_id: str, link: DeclaredLink) -> str:
    """The stable ID of one declaration (design D3)."""
    name = "\x1f".join([tenant, str(source_entity_id), *link.key])
    return str(uuid.uuid5(_LINK_NS, name))


def _has_control(value: str) -> bool:
    return any(unicodedata.category(ch) == "Cc" for ch in value)


def _front_matter_links(meta: Mapping[str, Any], keys: Mapping[str, str]) -> Iterable[DeclaredLink]:
    for key, link_type in keys.items():
        value = meta.get(key)
        items = [value] if isinstance(value, str) else value
        if not isinstance(items, list):
            continue
        kept = 0
        for item in items:
            ref = reference_string(item)
            if ref is None:
                continue
            yield DeclaredLink(link_type, "doc_id", ref, f"front_matter:{key}")
            kept += 1
            if kept >= MAX_PER_KEY:
                break


def resolve_markdown_target(target: str, source_uri: str) -> str | None:
    """The `git://<repo>/<path>` a relative link target names, or None to skip it."""
    if not source_uri.startswith("git://"):
        return None
    repo, sep, rel = source_uri[len("git://") :].partition("/")
    if not repo or not sep:
        return None
    target = target.strip()
    if not target or target.startswith(("//", "/", "#")) or _SCHEME.match(target):
        return None
    cut = min((i for i in (target.find("#"), target.find("?")) if i >= 0), default=len(target))
    path = unquote(target[:cut])
    if not path or path.startswith("/") or _has_control(path):
        return None
    resolved = posixpath.normpath(posixpath.join(posixpath.dirname(rel), path))
    if resolved in (".", "..") or resolved.startswith("../"):
        return None
    uri = f"git://{repo}/{resolved}"
    return uri if len(uri) <= MAX_URI else None


def _markdown_links(text: str, body_start: int, source_uri: str) -> Iterable[DeclaredLink]:
    fences = FenceTracker()
    kept = 0
    for line in text[body_start:].splitlines():
        if fences.feed(line):
            continue
        for match in _INLINE_LINK.finditer(_CODE_SPAN.sub("", line)):
            if match.group("bang"):
                continue
            target = match.group("angle")
            if target is None:
                target = match.group("bare")
            uri = resolve_markdown_target(target or "", source_uri)
            if uri is None:
                continue
            yield DeclaredLink("links_to", "uri", uri, "markdown")
            kept += 1
            if kept >= MAX_MARKDOWN_LINKS:
                return


def declared_links(
    text: str,
    *,
    source_uri: str,
    front_matter_keys: Mapping[str, str],
    markdown_links: bool = True,
) -> list[DeclaredLink]:
    """Every link a Markdown document declares, deduplicated, without self-links."""
    # `body_start` is past a closed front-matter block even when its YAML is invalid.
    meta = parse_front_matter(text)
    _, body_start = front_matter(text)
    own_id = reference_string(meta.get("id")) if meta is not None else None
    found: list[DeclaredLink] = []
    if meta is not None:
        found.extend(_front_matter_links(meta, front_matter_keys))
    if markdown_links:
        found.extend(_markdown_links(text, body_start, source_uri))
    out: dict[tuple[str, str, str], DeclaredLink] = {}
    for link in found:
        if link.target_kind == "doc_id" and own_id is not None and link.target_ref == own_id:
            continue
        if link.target_kind == "uri" and link.target_ref == source_uri:
            continue
        out.setdefault(link.key, link)
    return list(out.values())


# --- The writer (design D4) ---------------------------------------------------


async def write_document_links(
    *,
    catalog: Any,
    tenant: str,
    document_entity_id: str,
    content_hash: str,
    source_revision: str | None,
    links: Iterable[DeclaredLink],
    correlation_id: str | None = None,
    actor: str = "ingestion",
) -> tuple[str, int, int]:
    """Replace a document's stored links with `links`. Returns (outcome, added, removed).

    One transaction: lock the document row, write nothing if its `content_hash`
    is no longer `content_hash` (a newer run has upserted it; outcome "stale"),
    else insert new links, delete withdrawn ones, rebind kept ones to
    `content_hash`, and write one `graph_audit_log` row per insertion and
    deletion. Unchanged stored links at the same hash write nothing.
    """
    declared = {link.key: link for link in links}
    pool = catalog._require_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            current = await conn.fetchval(
                "SELECT content_hash FROM opencg.entity "
                "WHERE entity_id = $1 AND tenant = $2 FOR UPDATE",
                document_entity_id,
                tenant,
            )
            if current != content_hash:
                return "stale", 0, 0
            rows = await conn.fetch(
                """
                SELECT link_id::text, link_type, target_kind, target_ref, declared_in,
                       source_revision, source_content_hash
                FROM opencg.document_link
                WHERE source_entity_id = $1
                """,
                document_entity_id,
            )
            stored = {(r["link_type"], r["target_kind"], r["target_ref"]): dict(r) for r in rows}
            added = [link for key, link in declared.items() if key not in stored]
            removed = [row for key, row in stored.items() if key not in declared]
            rebind = [
                row["link_id"]
                for key, row in stored.items()
                if key in declared and row["source_content_hash"] != content_hash
            ]
            audits = 0
            for link in added:
                lid = link_id(tenant, document_entity_id, link)
                await conn.execute(
                    """
                    INSERT INTO opencg.document_link (
                      link_id, tenant, source_entity_id, link_type, target_kind,
                      target_ref, declared_in, source_revision, source_content_hash
                    ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
                    ON CONFLICT DO NOTHING
                    """,
                    lid,
                    tenant,
                    document_entity_id,
                    link.link_type,
                    link.target_kind,
                    link.target_ref,
                    link.declared_in,
                    source_revision,
                    content_hash,
                )
                fields = {
                    "source_entity_id": str(document_entity_id),
                    "link_type": link.link_type,
                    "target_kind": link.target_kind,
                    "target_ref": link.target_ref,
                    "declared_in": link.declared_in,
                    "source_revision": source_revision,
                    "correlation_id": correlation_id,
                }
                await _audit_counted(
                    conn, actor, tenant, lid, None, "confirmed", "declared", None, fields
                )
                audits += 1
            for row in removed:
                await conn.execute(
                    "DELETE FROM opencg.document_link WHERE link_id = $1", row["link_id"]
                )
                fields = {
                    "source_entity_id": str(document_entity_id),
                    "link_type": row["link_type"],
                    "target_kind": row["target_kind"],
                    "target_ref": row["target_ref"],
                    "declared_in": row["declared_in"],
                    "source_revision": row["source_revision"],
                    "correlation_id": correlation_id,
                }
                await _audit_counted(
                    conn,
                    actor,
                    tenant,
                    row["link_id"],
                    "confirmed",
                    "withdrawn",
                    "no longer declared",
                    fields,
                    None,
                )
                audits += 1
            if rebind:
                await conn.execute(
                    "UPDATE opencg.document_link SET source_content_hash = $1 "
                    "WHERE link_id = ANY($2::uuid[])",
                    content_hash,
                    rebind,
                )
    if audits:
        record_audit_write("graph", "ok", audits)
    return "ok", len(added), len(removed)


async def _audit_counted(conn: Any, *args: Any) -> None:
    """`_audit`, counting a failed audit write (the ok count follows the commit)."""
    try:
        await _audit(conn, *args)
    except Exception:
        record_audit_write("graph", "error")
        raise


async def _audit(
    conn: Any,
    actor: str,
    tenant: str,
    target_id: str,
    from_state: str | None,
    to_state: str,
    reason: str,
    before: dict | None,
    after: dict | None,
) -> None:
    await conn.execute(
        """
        INSERT INTO opencg.graph_audit_log (
          actor, tenant, target_kind, target_id, from_state, to_state, reason, before, after
        ) VALUES ($1, $2, 'document_link', $3, $4, $5, $6, $7::jsonb, $8::jsonb)
        """,
        actor,
        tenant,
        str(target_id),
        from_state,
        to_state,
        reason,
        json.dumps(before) if before is not None else None,
        json.dumps(after) if after is not None else None,
    )


async def import_document_links(
    *,
    catalog: Any,
    tenant: str,
    document_entity_id: str,
    source_uri: str,
    text: str,
    content_hash: str,
    source_revision: str | None,
    front_matter_keys: Mapping[str, str],
    markdown_links: bool,
    correlation_id: str | None = None,
) -> str:
    """Parse and write one document's links; best effort (design D4). Returns the outcome."""
    try:
        links = declared_links(
            text,
            source_uri=source_uri,
            front_matter_keys=front_matter_keys,
            markdown_links=markdown_links,
        )
        outcome, added, removed = await write_document_links(
            catalog=catalog,
            tenant=tenant,
            document_entity_id=document_entity_id,
            content_hash=content_hash,
            source_revision=source_revision,
            links=links,
            correlation_id=correlation_id,
        )
    except Exception as exc:
        log.warning(
            "document link import failed for %s: %s",
            source_uri,
            exc,
            extra={"source_uri": source_uri, "document_entity_id": str(document_entity_id)},
        )
        record_document_link_write("error")
        return "error"
    record_document_link_write(outcome, added=added, removed=removed)
    return outcome
