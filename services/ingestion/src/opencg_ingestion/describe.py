"""Entity descriptions and parsed front matter (add-entity-descriptions).

A description is one line of plain text, at most 300 characters, taken from the
entity's own text by a fixed rule with no model call (design D1-D6):

1. the front-matter `summary`, else its `description` (documents only);
2. for Markdown, `.txt` and `.rst`: the first prose paragraph;
3. for code and configuration files: the docstring or the leading comment;
4. else none.

`front_matter_fields` turns parsed front matter into the whitelisted, capped
`metadata.front_matter` object and the owner (design D7, D8). The front-matter
`classification` is never kept: the run's classification is the only one.
"""

from __future__ import annotations

import ast
import json
import logging
import re
import textwrap
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from opencg_ingestion.chunking import is_code_path
from opencg_ingestion.markdown import FenceTracker, front_matter, parse_front_matter

log = logging.getLogger(__name__)

MAX_DESCRIPTION_CHARS = 300
MIN_SENTENCE_CUT_CHARS = 120
MIN_PARAGRAPH_CHARS = 40

PROSE_EXTS = {".md", ".markdown", ".txt", ".rst"}
CONFIG_EXTS = {".yaml", ".yml", ".toml", ".ini", ".css", ".scss", ".sass"}

FRONT_MATTER_KEYS = (
    "id",
    "doc_type",
    "division",
    "version",
    "effective",
    "review",
    "related",
    "refers_to",
    "supersedes",
    "superseded_by",
    "policies",
    "systems",
    "products",
    "committees",
)
MAX_VALUE_CHARS = 200
MAX_LIST_ITEMS = 50
MAX_FRONT_MATTER_BYTES = 4096

# Metadata keys the description rule owns. Chunks get their own, never the parent's.
DOCUMENT_ONLY_KEYS = ("front_matter", "description_source", "description_derived")


# --- Plain text and the clip (D5) ------------------------------------------

_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_REF_LINK = re.compile(r"\[([^\]]+)\]\[[^\]]*\]")
_AUTOLINK = re.compile(r"<((?:https?|mailto):[^>\s]+)>")
_CODE = re.compile(r"(`+)(.+?)\1")
_STRONG = re.compile(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1")
_EM_STAR = re.compile(r"(?<![\w*])\*(?=\S)(.+?)(?<=\S)\*(?![\w*])")
_EM_UNDERSCORE = re.compile(r"(?<![\w_])_(?=\S)(.+?)(?<=\S)_(?![\w_])")
_STRIKE = re.compile(r"~~(?=\S)(.+?)(?<=\S)~~")
_WS = re.compile(r"\s+")
_SENTENCE_END = re.compile(r"[.?!](?= )")


def plain(text: str) -> str:
    """Inline Markdown removed and whitespace collapsed to single spaces."""
    text = _IMAGE.sub("", text)
    text = _LINK.sub(r"\1", text)
    text = _REF_LINK.sub(r"\1", text)
    text = _AUTOLINK.sub(r"\1", text)
    # Code spans keep their text as written: emphasis markers inside them are literal.
    spans: list[str] = []

    def hold(m: re.Match[str]) -> str:
        spans.append(m.group(2).strip())
        return f"\x00{len(spans) - 1}\x00"

    text = _CODE.sub(hold, text)
    text = _STRONG.sub(r"\2", text)
    text = _EM_STAR.sub(r"\1", text)
    text = _EM_UNDERSCORE.sub(r"\1", text)
    text = _STRIKE.sub(r"\1", text)
    text = re.sub("\x00(\\d+)\x00", lambda m: spans[int(m.group(1))], text)
    return _WS.sub(" ", text).strip()


def clip(text: str) -> str:
    """At most 300 characters: whole, else at a late sentence end, else at a word with `…`."""
    if len(text) <= MAX_DESCRIPTION_CHARS:
        return text
    cut = 0
    for m in _SENTENCE_END.finditer(text, 0, MAX_DESCRIPTION_CHARS):
        cut = m.end()
    if cut >= MIN_SENTENCE_CUT_CHARS:
        return text[:cut]
    head = text[: MAX_DESCRIPTION_CHARS - 1]
    space = head.rfind(" ")
    if space > 0:
        head = head[:space]
    return head.rstrip() + "…"


# --- The prose-paragraph rule (D3) -----------------------------------------

_ATX_HEADING = re.compile(r"^ {0,3}#{1,6}(?:[ \t]|$)")
_SETEXT = re.compile(r"^ {0,3}(?:=+|-+)[ \t]*$")
_LIST_ITEM = re.compile(r"^ {0,3}(?:[-*+]|\d{1,9}[.)])(?:[ \t]|$)")
_LABEL_LINE = re.compile(
    r"^\s*(?:"
    r"\*\*[^*\n]{1,60}?:\*\*"  # **Label:** value
    r"|\*\*[^*\n]{1,60}?\*\*:"  # **Label**: value
    r"|[A-Z][\w'()&/.-]*(?: [\w'()&/.-]+){0,3}:"  # Label: value (at most four words)
    r")(?:\s|$)"
)


def _paragraphs(text: str) -> list[list[str]]:
    """Blank-line-separated paragraphs; fenced code is dropped and splits paragraphs."""
    fences = FenceTracker()
    paragraphs: list[list[str]] = []
    current: list[str] = []
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if fences.feed(line):
            if current:
                paragraphs.append(current)
                current = []
            continue
        if not line.strip():
            if current:
                paragraphs.append(current)
                current = []
            continue
        current.append(line)
    if current:
        paragraphs.append(current)
    return paragraphs


def _without_headings(lines: list[str]) -> list[str]:
    """Drop the ATX and setext headings a paragraph opens with."""
    while lines:
        if _ATX_HEADING.match(lines[0]):
            lines = lines[1:]
        elif len(lines) > 1 and _SETEXT.match(lines[1]) and lines[0].strip():
            lines = lines[2:]
        else:
            break
    return lines


def _is_prose(lines: list[str]) -> bool:
    first = lines[0]
    if first.startswith(("    ", "\t")):
        return False  # indented code
    head = first.lstrip()
    if head.startswith(("|", ">", "<")) or _LIST_ITEM.match(first):
        return False  # table, blockquote, HTML or list
    return not all(_LABEL_LINE.match(line) for line in lines)


def first_paragraph(text: str) -> str | None:
    """The first prose paragraph after any front matter, made plain; None when there is none."""
    _, start = front_matter(text)
    for paragraph in _paragraphs(text[start:]):
        lines = _without_headings(paragraph)
        if not lines or not _is_prose(lines):
            continue
        candidate = plain(" ".join(line.strip() for line in lines))
        if len(candidate) >= MIN_PARAGRAPH_CHARS:
            return candidate
    return None


# --- Code and configuration (D4) -------------------------------------------

_LICENCE = re.compile(r"Copyright|SPDX-License-Identifier|Licensed under", re.IGNORECASE)
_LINE_COMMENT = re.compile(r"^\s*(//+|#+|--)(?!!)")
_DECORATION = re.compile(r"^[\s\W_]*$")


def _python_docstring(text: str) -> str | None:
    try:
        tree = ast.parse(textwrap.dedent(text))
    except (SyntaxError, ValueError):
        return None
    doc = ast.get_docstring(tree)
    if doc:
        return doc
    symbols = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
    ]
    if len(tree.body) == 1 and len(symbols) == 1:
        return ast.get_docstring(symbols[0])
    return None


def _comment_blocks(lines: list[str]):
    """Yield (block text, index of the next line) for the comment blocks at the top.

    Blocks may be separated by blank lines; anything else ends the scan.
    """
    i = 0
    if lines and lines[0].startswith("#!"):
        i = 1
    while i < len(lines):
        while i < len(lines) and not lines[i].strip():
            i += 1
        if i >= len(lines):
            return
        stripped = lines[i].strip()
        if stripped.startswith("/*"):
            body: list[str] = []
            rest = stripped[2:]
            while True:
                end = rest.find("*/")
                if end >= 0:
                    body.append(rest[:end])
                    i += 1
                    break
                body.append(rest)
                i += 1
                if i >= len(lines):
                    break
                rest = lines[i].strip()
            cleaned = [re.sub(r"^\*+\s?", "", b.strip()) for b in body]
            yield cleaned, i
            continue
        if _LINE_COMMENT.match(lines[i]):
            body = []
            while i < len(lines) and _LINE_COMMENT.match(lines[i]):
                body.append(_LINE_COMMENT.sub("", lines[i], count=1).strip())
                i += 1
            yield body, i
            continue
        return


def leading_comment(text: str) -> str | None:
    """The first comment block at the top that isn't a licence header, made plain."""
    for body, _ in _comment_blocks(text.splitlines()):
        lines = [b for b in body if b and not _DECORATION.match(b) and not b.startswith("@")]
        joined = " ".join(lines)
        if not joined or _LICENCE.search(joined):
            continue
        return plain(joined) or None
    return None


# --- Precedence (D2) -------------------------------------------------------


def _ext(path: str) -> str:
    return PurePosixPath(path).suffix.lower()


def _is_code_like(path: str) -> bool:
    ext = _ext(path)
    if ext in CONFIG_EXTS:
        return True
    try:
        return is_code_path(PurePosixPath(path))  # type: ignore[arg-type]
    except Exception:
        return False


def describe(
    text: str, path: str, *, front_matter: dict[str, Any] | None
) -> tuple[str | None, str | None]:
    """(description, source) for one entity's text; (None, None) when there is none.

    `front_matter` is the parsed front matter for a document, None for a chunk:
    chunk descriptions never come from front matter (design D6).
    """
    if front_matter:
        for key in ("summary", "description"):
            value = front_matter.get(key)
            if isinstance(value, str):
                text_value = plain(value)
                if text_value:
                    return clip(text_value), "front_matter"
    ext = _ext(path)
    if ext in PROSE_EXTS:
        para = first_paragraph(text)
        return (clip(para), "first_paragraph") if para else (None, None)
    if _is_code_like(path):
        if ext == ".py":
            doc = _python_docstring(text)
            if doc:
                doc_text = plain(doc)
                if doc_text:
                    return clip(doc_text), "docstring"
        comment = leading_comment(text)
        return (clip(comment), "comment") if comment else (None, None)
    return None, None


# --- Front matter (D7, D8) -------------------------------------------------


def _keep_value(value: Any) -> Any | None:
    if isinstance(value, str):
        return value if len(value) <= MAX_VALUE_CHARS else None
    if isinstance(value, list):
        if len(value) > MAX_LIST_ITEMS:
            return None
        if all(isinstance(v, str) and len(v) <= MAX_VALUE_CHARS for v in value):
            return list(value)
    return None


def front_matter_fields(meta: dict[str, Any] | None) -> tuple[dict[str, Any] | None, str | None]:
    """(metadata.front_matter, owner) from parsed front matter.

    Only whitelisted keys with a short string or a flat list of short strings
    are kept; keys are dropped from the end of the whitelist until the object
    fits in 4 KB. `title`, `summary`, `description`, `owner` and
    `classification` are never in it. None when nothing is kept.
    """
    if not meta:
        return None, None
    kept: dict[str, Any] = {}
    for key in FRONT_MATTER_KEYS:
        if key in meta:
            value = _keep_value(meta[key])
            if value is not None:
                kept[key] = value
    while kept and len(json.dumps(kept, ensure_ascii=False).encode()) > MAX_FRONT_MATTER_BYTES:
        kept.pop(next(reversed(kept)))
    owner_raw = meta.get("owner")
    owner = None
    if isinstance(owner_raw, str):
        owner_value = owner_raw.strip()
        if owner_value and len(owner_value) <= MAX_VALUE_CHARS:
            owner = owner_value
    return (kept or None), owner


# --- Per-entity wrappers (D15) ---------------------------------------------


@dataclass
class DocumentFields:
    description: str | None = None
    source: str | None = None
    front_matter: dict[str, Any] | None = None
    owner: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


def description_metadata(
    description: str | None, source: str | None, front_matter: dict[str, Any] | None = None
) -> dict[str, Any]:
    """The metadata keys the rule writes: `description_derived` always, the others when set."""
    meta: dict[str, Any] = {"description_derived": description}
    if source is not None:
        meta["description_source"] = source
    if front_matter:
        meta["front_matter"] = front_matter
    return meta


def document_fields(text: str, path: str, *, source_uri: str = "") -> DocumentFields:
    """Description, front matter and owner for a whole document. Never raises (D15)."""
    try:
        parsed = parse_front_matter(text) if _ext(path) in PROSE_EXTS else None
        fm, owner = front_matter_fields(parsed)
        description, source = describe(text, path, front_matter=parsed)
    except Exception as exc:
        log.warning("description skipped for %s: %s", source_uri or path, exc)
        return DocumentFields(metadata=description_metadata(None, None))
    return DocumentFields(
        description=description,
        source=source,
        front_matter=fm,
        owner=owner,
        metadata=description_metadata(description, source, fm),
    )


def chunk_fields(text: str, path: str, *, source_uri: str = "") -> tuple[str | None, str | None]:
    """A chunk's own (description, source). Never raises (D15)."""
    try:
        return describe(text, path, front_matter=None)
    except Exception as exc:
        log.warning("description skipped for %s: %s", source_uri or path, exc)
        return None, None
