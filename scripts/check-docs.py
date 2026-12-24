#!/usr/bin/env python3
"""Check README.md, CONTRIBUTING.md and docs/*.md against docs/STYLE.md.

Run by `make check-docs` (part of `make ci-static` and the CI `static` job).
Prints one line per problem as `file:line: problem`, and exits 1 if any.

Rules (see docs/STYLE.md, "What `make check-docs` enforces"):
- README: H2 sections match README_SECTIONS in order; at most README_MAX_WORDS
  words of prose; opening paragraph at most OPENING_MAX_WORDS; no table over
  README_MAX_TABLE_ROWS rows; no links into openspec/changes/archive/; every
  docs/*.md linked from the Documentation section;
- all files: no paragraph over PARAGRAPH_MAX_WORDS; every fenced code block
  names its language; every image has alt text; every relative link and
  #anchor resolves;
- docs/*.md: opens with an H1 and then a paragraph;
- no PNG under docs/images/ is over IMAGE_MAX_BYTES (600 KB).

Usage: python scripts/check-docs.py [ROOT]
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

README_SECTIONS = (
    "Quickstart",
    "How it works",
    "Use it from your AI tools",
    "Try the demo",
    "See it in action",
    "Admin UI",
    "Status and roadmap",
    "Documentation",
    "Contributing",
    "License",
)
README_MAX_WORDS = 2500
OPENING_MAX_WORDS = 120
README_MAX_TABLE_ROWS = 12
PARAGRAPH_MAX_WORDS = 150
IMAGE_MAX_BYTES = 600 * 1024
ARCHIVE = "openspec/changes/archive/"

FENCE_RE = re.compile(r"^\s*(```+|~~~+)\s*([^\s`]*)")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
LIST_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
MD_LINK_RE = re.compile(r"(!?)\[([^\]]*)\]\(\s*<?([^)\s>]*)>?(?:\s+\"[^\"]*\")?\s*\)")
HTML_ATTR_RE = re.compile(r"<(a|img)\b[^>]*>", re.IGNORECASE)
# A reference-style link definition: `[label]: target` (up to three spaces in).
REF_DEF_RE = re.compile(r"^ {0,3}\[([^\]]+)\]:\s*<?([^\s>]+)>?")
INLINE_CODE_RE = re.compile(r"`+[^`]*`+")
WORD_RE = re.compile(r"[\w'\u2019-]+")


@dataclass
class Block:
    """A run of prose lines: a paragraph or one list item."""

    line: int
    text: str


@dataclass
class Doc:
    path: Path
    rel: str
    lines: list[str]
    headings: list[tuple[int, int, str]] = field(default_factory=list)  # (line, level, text)
    code_lines: set[int] = field(default_factory=set)
    fences: list[tuple[int, str]] = field(
        default_factory=list
    )  # (line, language) of opening fences
    blocks: list[Block] = field(default_factory=list)
    tables: list[tuple[int, int]] = field(default_factory=list)  # (line, body rows)


def strip_inline(text: str) -> str:
    """Rendered text of a heading or paragraph: links become their text, markup goes."""
    text = MD_LINK_RE.sub(lambda m: m.group(2), text)
    # Emphasis markers go, but code spans keep their content verbatim (e.g. OPENCG__AUTH__MODE).
    parts = re.split(r"(`+[^`]*`+)", text)
    return "".join(
        p.strip("`") if p.startswith("`") else re.sub(r"(\*\*|__|\*)", "", p) for p in parts
    )


def slug(text: str) -> str:
    """GitHub's heading anchor."""
    text = strip_inline(text).strip().lower()
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def anchors(doc: Doc) -> set[str]:
    seen: dict[str, int] = {}
    out: set[str] = set()
    for _, _, text in doc.headings:
        base = slug(text)
        n = seen.get(base, 0)
        seen[base] = n + 1
        out.add(base if n == 0 else f"{base}-{n}")
    return out


def words(text: str) -> int:
    return len(WORD_RE.findall(strip_inline(text)))


def is_html(line: str) -> bool:
    return line.lstrip().startswith("<")


def parse(path: Path, root: Path) -> Doc:
    lines = path.read_text(encoding="utf-8").splitlines()
    doc = Doc(path=path, rel=path.relative_to(root).as_posix(), lines=lines)
    fence: str | None = None
    current: Block | None = None
    table_start: int | None = None
    table_rows = 0

    def close_table() -> None:
        nonlocal table_start, table_rows
        if table_start is not None:
            doc.tables.append((table_start, max(table_rows - 2, 0)))  # minus header and separator
        table_start, table_rows = None, 0

    for n, raw in enumerate(lines, start=1):
        if fence is not None:
            doc.code_lines.add(n)
            if raw.strip().startswith(fence):
                fence = None
            continue
        m = FENCE_RE.match(raw)
        if m:
            fence = m.group(1)
            doc.code_lines.add(n)
            doc.fences.append((n, m.group(2)))
            current = None
            close_table()
            continue
        line = raw.strip()
        if line.startswith("|"):
            if table_start is None:
                table_start = n
            table_rows += 1
            current = None
            continue
        close_table()
        h = HEADING_RE.match(line)
        if h:
            doc.headings.append((n, len(h.group(1)), h.group(2)))
            current = None
        elif not line or is_html(line) or re.fullmatch(r"[-*_]{3,}", line):
            current = None
        else:
            text = re.sub(r"^>\s?", "", line)
            if LIST_RE.match(text) or current is None:
                current = Block(line=n, text=LIST_RE.sub("", text))
                doc.blocks.append(current)
            else:
                current.text += " " + text
    close_table()
    return doc


def _attr(tag: str, name: str) -> str | None:
    """An HTML attribute's value, in double or single quotes."""
    m = re.search(rf"""\b{name}\s*=\s*(?:"([^"]*)"|'([^']*)')""", tag)
    return None if m is None else (m.group(1) if m.group(1) is not None else m.group(2))


def links(doc: Doc) -> list[tuple[int, bool, str, str]]:
    """(line, is_image, text_or_alt, target) for every Markdown and HTML link or image."""
    out = []
    for n, raw in enumerate(doc.lines, start=1):
        if n in doc.code_lines:
            continue
        line = INLINE_CODE_RE.sub("", raw)
        for m in MD_LINK_RE.finditer(line):
            out.append((n, m.group(1) == "!", m.group(2), m.group(3)))
        ref = REF_DEF_RE.match(line)
        if ref:
            out.append((n, False, ref.group(1), ref.group(2)))
        for m in HTML_ATTR_RE.finditer(line):
            tag = m.group(0)
            attr = "src" if m.group(1).lower() == "img" else "href"
            target = _attr(tag, attr)
            alt = _attr(tag, "alt")
            out.append((n, m.group(1).lower() == "img", alt or "", target or ""))
    return out


def check_common(doc: Doc, root: Path, cache: dict[Path, Doc]) -> list[str]:
    problems = []
    for n, lang in doc.fences:
        if not lang:
            problems.append(
                f"{doc.rel}:{n}: code block has no language; add one, such as ```bash or ```text"
            )
    for b in doc.blocks:
        w = words(b.text)
        if w > PARAGRAPH_MAX_WORDS:
            problems.append(
                f"{doc.rel}:{b.line}: paragraph is {w} words (max {PARAGRAPH_MAX_WORDS}); split it or use a list"
            )
    for n, is_image, text, target in links(doc):
        if is_image and not text.strip():
            problems.append(f"{doc.rel}:{n}: image has no alt text")
        if not target or re.match(r"^[a-z][a-z0-9+.-]*:", target, re.IGNORECASE):
            continue  # external (https:, mailto:) or empty
        path_part, _, anchor = target.partition("#")
        dest = doc.path if not path_part else (doc.path.parent / path_part).resolve()
        if not dest.exists():
            problems.append(f"{doc.rel}:{n}: link target {path_part} does not exist")
            continue
        if anchor and dest.is_file() and dest.suffix == ".md":
            if dest not in cache:
                cache[dest] = parse(dest, root) if dest.is_relative_to(root) else None  # type: ignore[assignment]
            target_doc = cache[dest]
            if target_doc is not None and anchor.lower() not in anchors(target_doc):
                problems.append(
                    f"{doc.rel}:{n}: no heading for #{anchor} in {path_part or doc.rel}"
                )
    return problems


def check_readme(doc: Doc, root: Path) -> list[str]:
    problems = []
    h2 = [(n, t) for n, level, t in doc.headings if level == 2]
    titles = [strip_inline(t) for _, t in h2]
    if titles != list(README_SECTIONS):
        problems.append(
            f"{doc.rel}: H2 sections are {titles}; they must be, in order: {list(README_SECTIONS)} (docs/STYLE.md)"
        )
    first_h2 = h2[0][0] if h2 else len(doc.lines) + 1
    opening = next((b for b in doc.blocks if b.line < first_h2), None)
    if opening is None:
        problems.append(
            f"{doc.rel}: no opening paragraph before the first H2; say what openCG is and why"
        )
    elif (w := words(opening.text)) > OPENING_MAX_WORDS:
        problems.append(
            f"{doc.rel}:{opening.line}: opening paragraph is {w} words (max {OPENING_MAX_WORDS})"
        )
    total = sum(words(b.text) for b in doc.blocks) + sum(words(t) for _, _, t in doc.headings)
    if total > README_MAX_WORDS:
        problems.append(
            f"{doc.rel}: {total} words of prose (max {README_MAX_WORDS}); move reference material to docs/"
        )
    for n, rows in doc.tables:
        if rows > README_MAX_TABLE_ROWS:
            problems.append(
                f"{doc.rel}:{n}: table has {rows} rows (max {README_MAX_TABLE_ROWS}); move it to docs/ and link it"
            )
    all_links = links(doc)
    for n, _, _, target in all_links:
        if ARCHIVE in target:
            problems.append(
                f"{doc.rel}:{n}: links into {ARCHIVE}; project history belongs in CHANGELOG.md"
            )
    doc_n = next((n for n, t in h2 if strip_inline(t) == "Documentation"), None)
    if doc_n is not None:
        end = next((n for n, _ in h2 if n > doc_n), len(doc.lines) + 1)
        linked = {
            (doc.path.parent / t.partition("#")[0]).resolve()
            for n, _, _, t in all_links
            if doc_n < n < end and t
        }
        for md in sorted((root / "docs").glob("*.md")):
            if md.resolve() not in linked:
                problems.append(
                    f"{doc.rel}: docs/{md.name} is not linked from the Documentation section; add a row for it"
                )
    return problems


def check_doc_opening(doc: Doc) -> list[str]:
    content = [(n, line.strip()) for n, line in enumerate(doc.lines, start=1) if line.strip()]
    if not content or not content[0][1].startswith("# "):
        return [f"{doc.rel}:1: must open with an H1 title"]
    if len(content) < 2:
        return [f"{doc.rel}: needs an opening paragraph after the title"]
    n, second = content[1]
    if n in doc.code_lines or second.startswith(("#", "|", "<")) or LIST_RE.match(second):
        return [
            f"{doc.rel}:{n}: the title must be followed by a paragraph saying what the page is for"
        ]
    return []


def check_images(root: Path) -> list[str]:
    images = root / "docs" / "images"
    if not images.is_dir():
        return []
    return [
        f"{png.relative_to(root).as_posix()}: image is {png.stat().st_size // 1024} KB, "
        f"over the {IMAGE_MAX_BYTES // 1024} KB limit; shrink or re-export it"
        for png in sorted(images.rglob("*.png"))
        if png.stat().st_size > IMAGE_MAX_BYTES
    ]


def check(root: Path) -> list[str]:
    root = root.resolve()
    files = [root / "README.md", root / "CONTRIBUTING.md", *sorted((root / "docs").glob("*.md"))]
    cache: dict[Path, Doc] = {}
    problems: list[str] = []
    for path in files:
        if not path.exists():
            problems.append(f"{path.relative_to(root)}: missing")
            continue
        doc = cache.setdefault(path.resolve(), parse(path, root))
        problems += check_common(doc, root, cache)
        if path.name == "README.md" and path.parent == root:
            problems += check_readme(doc, root)
        if path.parent == root / "docs":
            problems += check_doc_opening(doc)
    problems += check_images(root)
    return problems


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parent.parent
    problems = check(root)
    for p in problems:
        print(f"✗ {p}")
    if problems:
        print(
            f"{len(problems)} documentation problem(s); the rules are in docs/STYLE.md",
            file=sys.stderr,
        )
        return 1
    print("✓ README.md, CONTRIBUTING.md and docs/*.md follow docs/STYLE.md")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
