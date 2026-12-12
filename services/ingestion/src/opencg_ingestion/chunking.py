"""Chunkers — text + code.

Text chunker stays the deterministic paragraph splitter from the thin MVP.
Code chunker (`chunk_code_by_symbols`) turns graphifyy's extraction of a file
into one chunk per AST symbol (class / function / method). Chunk metadata
carries the symbol id so downstream graph writers can link evidence back
without re-parsing.
"""

from __future__ import annotations

import bisect
import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from opencg_ingestion.graphifyy_adapter import extract_code_graph, extractor_version, has_extractor
from opencg_ingestion.markdown import FenceTracker, front_matter, is_front_matter_delimiter

log = logging.getLogger(__name__)

DEFAULT_TARGET_CHARS = 2000
DEFAULT_OVERLAP_CHARS = 200
DEFAULT_MIN_SYMBOL_CHARS = 50
DEFAULT_MAX_SYMBOL_CHARS = 8000


@dataclass
class Chunk:
    index: int
    text: str
    metadata: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Text chunker — unchanged behaviour from the thin MVP. Kept here so callers
# import a single module.
# ---------------------------------------------------------------------------


_HEADING = re.compile(r"^(#{1,4})[ \t]+(.+?)[ \t]*#*[ \t]*$")


class _HeadingTracker:
    """Markdown ATX headings (levels 1-4) in force, ignoring fenced code and front matter."""

    def __init__(self, *, front_matter: bool) -> None:
        self._stack: list[tuple[int, str]] = []
        self._fences = FenceTracker()
        self._delimiters_left = 2 if front_matter else 0
        self._path = ""

    def path(self) -> str:
        return self._path

    def feed(self, line: str) -> bool:
        """Update with one line; True when the line was a heading."""
        line = line.rstrip("\r")
        if self._delimiters_left:
            if is_front_matter_delimiter(line):
                self._delimiters_left -= 1
            return False
        if self._fences.feed(line):
            return False
        m = _HEADING.match(line)
        if not m:
            return False
        level = len(m.group(1))
        self._stack = [(lv, t) for lv, t in self._stack if lv < level]
        self._stack.append((level, m.group(2)))
        self._path = " > ".join(title for _, title in self._stack)
        return True

    def paragraph(
        self, text: str, starts: Sequence[int] = (0,), width: int | None = None
    ) -> list[str]:
        """Feed a paragraph; return the path in force at each offset in `starts`.

        An offset is under the headings of the lines before it and of the line it
        falls in. When that line is a heading, the headings right after it count
        too, so a chunk that opens with `# Policy` then `## Services` is under
        `Policy > Services`; with `width`, only those starting within the
        `width` characters from the offset.
        """
        lines = text.split("\n")
        line_starts: list[int] = []
        after: list[str] = []  # the path once each line is fed
        is_heading: list[bool] = []
        offset = 0
        for line in lines:
            line_starts.append(offset)
            is_heading.append(self.feed(line))
            after.append(self.path())
            offset += len(line) + 1
        paths: list[str] = []
        for start in starts:
            i = bisect.bisect_right(line_starts, start) - 1
            if start >= line_starts[i] + len(lines[i]) and i + 1 < len(lines):
                i += 1  # the offset is on a newline: the slice opens with the next line
            end = len(text) if width is None else start + width
            while (
                is_heading[i]
                and i + 1 < len(lines)
                and is_heading[i + 1]
                and line_starts[i + 1] < end
            ):
                i += 1
            paths.append(after[i])
        return paths


def chunk_text(
    text: str,
    *,
    target_chars: int = DEFAULT_TARGET_CHARS,
    overlap_chars: int = DEFAULT_OVERLAP_CHARS,
    headings: bool = True,
) -> list[Chunk]:
    """Split text into ~target_chars windows with `overlap_chars` overlap.

    Splits on paragraph boundaries (blank lines) when possible to avoid
    breaking sentences mid-thought; falls back to hard slicing. With `headings`
    (Markdown only), each chunk's metadata carries `heading_path`, the Markdown
    headings in force at its start (improve-retrieval-basics, design D4), when
    there are any.
    """
    text = text.strip()
    if not text:
        return []
    tracker = _HeadingTracker(front_matter=front_matter(text)[0] is not None)

    def meta(path: str) -> dict[str, Any]:
        return {"heading_path": path} if headings and path else {}

    if len(text) <= target_chars:
        first = tracker.paragraph(text.split("\n\n", 1)[0])[0]
        return [Chunk(index=0, text=text, metadata=meta(first))]

    step = max(1, target_chars - overlap_chars)

    chunks: list[tuple[str, str]] = []  # (text, heading path at its start)
    buf = ""
    buf_path = ""
    for raw in text.split("\n\n"):
        p = raw.strip()
        if not p:
            continue
        # The tracker sees the unstripped lines: indentation decides whether a line is a fence.
        lead = len(raw) - len(raw.lstrip())
        if len(p) > target_chars:
            if buf:
                chunks.append((buf, buf_path))
                buf = ""
            starts = range(0, len(p), step)
            paths = tracker.paragraph(raw, [lead + s for s in starts], width=target_chars)
            chunks.extend(
                (p[s : s + target_chars], path) for s, path in zip(starts, paths, strict=True)
            )
            continue
        path = tracker.paragraph(raw, (lead,))[0]
        if not buf:
            buf, buf_path = p, path
        elif len(buf) + 2 + len(p) <= target_chars:
            buf = f"{buf}\n\n{p}"
        else:
            chunks.append((buf, buf_path))
            buf, buf_path = p, path
    if buf:
        chunks.append((buf, buf_path))

    return [Chunk(index=i, text=c, metadata=meta(path)) for i, (c, path) in enumerate(chunks)]


# ---------------------------------------------------------------------------
# Code symbol chunker — Phase 4 of `adopt-graphifyy`.
# ---------------------------------------------------------------------------


# graphify's dispatch covers code AND a handful of prose-ish formats
# (markdown, yaml, json) where its "extraction" surfaces things like heading
# structure and link graphs. Symbol chunking is the wrong shape for those —
# they should flow through the paragraph chunker so embeddings see meaningful
# text spans. Exclude them explicitly.
_NON_CODE_EXTS_IN_DISPATCH = {
    ".md",
    ".markdown",
    ".rst",
    ".txt",
    ".yaml",
    ".yml",
    ".toml",
    ".json",
    ".ini",
    ".html",
    ".htm",
    ".css",
    ".scss",
    ".sass",
}


def is_code_path(path: Path) -> bool:
    """Whether to route this file through the symbol chunker.

    True iff graphifyy's tree-sitter dispatch knows the extension AND the
    extension represents source code (i.e., NOT markdown / YAML / JSON / HTML /
    stylesheets, where symbol chunking would be the wrong shape). The
    exclusion ignores case, like the git connector's text extensions; the
    dispatch lookup doesn't, because graphifyy treats `.F90` and `.f90` apart.
    """
    if path.suffix.lower() in _NON_CODE_EXTS_IN_DISPATCH:
        return False
    return has_extractor(path)


def _parse_line(loc: str | None) -> int | None:
    """Parse a graphifyy `source_location` like "L42" into 42."""
    if not loc or not loc.startswith("L"):
        return None
    try:
        return int(loc[1:])
    except ValueError:
        return None


def _symbol_kind(label: str) -> str:
    """Coarse classifier from graphifyy's `label` field.

    graphifyy emits labels like "Greeter", ".__init__()", ".greet()",
    "greet_template()". A method-style label starts with "." and ends with
    "()"; a free function ends with "()" but does not start with "."; a
    class is bare. This is a heuristic — good enough for chunk metadata
    until we wire in graphifyy's own kind hints.
    """
    if not label:
        return "module"
    if label.endswith("()"):
        return "method" if label.startswith(".") else "function"
    return "class"


def _split_paragraph(text: str, target: int, overlap: int) -> list[str]:
    """Reuse the text chunker's slicing for over-sized symbol bodies."""
    chunks = chunk_text(text, target_chars=target, overlap_chars=overlap)
    return [c.text for c in chunks]


def chunk_code_by_symbols(
    path: Path,
    source_text: str,
    *,
    target_chars: int = DEFAULT_TARGET_CHARS,
    overlap_chars: int = DEFAULT_OVERLAP_CHARS,
    min_symbol_chars: int = DEFAULT_MIN_SYMBOL_CHARS,
    max_symbol_chars: int = DEFAULT_MAX_SYMBOL_CHARS,
    graph: dict[str, Any] | None = None,
) -> list[Chunk]:
    """Yield one chunk per AST symbol in `path`.

    `graph` is graphifyy's extraction of `path` when the caller already has
    it; otherwise the file is extracted here.

    - Symbols smaller than `min_symbol_chars` are merged with adjacent
      symbols in the same parent scope.
    - Symbols larger than `max_symbol_chars` are paragraph-split, each
      sub-chunk tagged with the parent symbol's id.
    - Files that produce zero AST symbols with a line number (e.g. a
      config-heavy script, or one that only references names defined
      elsewhere) fall back to `chunk_text(source_text)` on the whole body.

    Errors from graphifyy on a single file fall back to text chunking
    rather than failing the caller.
    """

    def fallback() -> list[Chunk]:
        return chunk_text(
            source_text, target_chars=target_chars, overlap_chars=overlap_chars, headings=False
        )

    if graph is None:
        try:
            graph = extract_code_graph(path)
        except Exception as exc:
            log.warning(
                "graphifyy.extract failed on %s: %s; falling back to text",
                path,
                type(exc).__name__,
            )
            return fallback()

    raw_nodes = [
        n
        for n in graph.get("nodes", [])
        if n.get("_origin") == "ast" and n.get("file_type") == "code"
    ]
    # Drop the top-level module node — its body is the whole file, which
    # would duplicate every symbol chunk inside it.
    symbol_nodes = [
        n for n in raw_nodes if (n.get("label") or "") not in ("", path.stem + path.suffix)
    ]
    # graphifyy labels the module-level node as the bare filename or the
    # module stem. Filter both shapes.
    symbol_nodes = [
        n
        for n in symbol_nodes
        if n.get("source_location") != "L1" or _symbol_kind(n.get("label", "")) != "module"
    ]

    # Sort by start line; compute body span as [start_line, next_start_line - 1]
    # within the same parent. Without true end-line info we use the start of
    # the next sibling as the end. For the last symbol it's end-of-file.
    enriched: list[dict[str, Any]] = []
    for n in symbol_nodes:
        start = _parse_line(n.get("source_location"))
        if start is None or start < 1:
            continue
        enriched.append({**n, "_start_line": start})
    enriched.sort(key=lambda n: n["_start_line"])
    if not enriched:
        return fallback()

    lines = source_text.splitlines(keepends=True)
    n_lines = len(lines)

    # End-line approximation: for each node, end = (next node's start - 1)
    # or n_lines if last.
    for i, n in enumerate(enriched):
        if i + 1 < len(enriched):
            n["_end_line"] = enriched[i + 1]["_start_line"] - 1
        else:
            n["_end_line"] = n_lines

    chunks: list[Chunk] = []
    out_index = 0

    def _body_for(node: dict[str, Any]) -> str:
        start = node["_start_line"]
        end = node["_end_line"]
        s = max(1, start) - 1
        e = min(n_lines, end)
        return "".join(lines[s:e])

    # First pass: merge tiny adjacent symbols within the same parent. We
    # detect "parent" by graphifyy id shape (parent prefix); a sibling
    # shares the prefix up to the last underscore segment.
    def _parent_of(node_id: str) -> str | None:
        if "_" not in node_id:
            return None
        return node_id.rsplit("_", 1)[0]

    pending: list[dict[str, Any]] = []
    pending_text = ""
    pending_parent: str | None = None
    pending_ids: list[str] = []

    def _flush_pending() -> None:
        nonlocal out_index, pending, pending_text, pending_parent, pending_ids
        if not pending_text:
            return
        meta = {
            "symbol_ids": pending_ids,
            "symbol_id": pending_ids[0],
            "symbol_kind": "merged"
            if len(pending_ids) > 1
            else _symbol_kind(pending[0].get("label", "")),
            "start_line": pending[0]["_start_line"],
            "end_line": pending[-1]["_end_line"],
            "extractor_version": extractor_version(),
        }
        if pending_parent:
            meta["parent_symbol_id"] = pending_parent
        chunks.append(Chunk(index=out_index, text=pending_text.rstrip("\n"), metadata=meta))
        out_index += 1
        pending = []
        pending_text = ""
        pending_parent = None
        pending_ids = []

    for node in enriched:
        body = _body_for(node)
        if not body.strip():
            continue
        parent = _parent_of(node["id"])
        # Big symbol: flush pending, then paragraph-split.
        if len(body) > max_symbol_chars:
            _flush_pending()
            parts = _split_paragraph(body, target_chars, overlap_chars)
            for part in parts:
                chunks.append(
                    Chunk(
                        index=out_index,
                        text=part,
                        metadata={
                            "symbol_id": node["id"],
                            "symbol_kind": _symbol_kind(node.get("label", "")),
                            "start_line": node["_start_line"],
                            "end_line": node["_end_line"],
                            "extractor_version": extractor_version(),
                            "split": True,
                        },
                    )
                )
                out_index += 1
            continue
        # Tiny symbol: accumulate into pending under the same parent.
        if len(body) < min_symbol_chars:
            if pending_parent is not None and pending_parent != parent:
                _flush_pending()
            if pending_text and len(pending_text) + len(body) > target_chars:
                _flush_pending()
            pending.append(node)
            pending_ids.append(node["id"])
            pending_text += body
            pending_parent = parent
            continue
        # Normal symbol: flush pending and emit on its own.
        _flush_pending()
        chunks.append(
            Chunk(
                index=out_index,
                text=body.rstrip("\n"),
                metadata={
                    "symbol_id": node["id"],
                    "symbol_kind": _symbol_kind(node.get("label", "")),
                    "start_line": node["_start_line"],
                    "end_line": node["_end_line"],
                    "extractor_version": extractor_version(),
                },
            )
        )
        out_index += 1

    _flush_pending()
    return chunks or fallback()
