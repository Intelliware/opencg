"""Markdown structure shared by the git connector's titles and the text chunker's
heading paths (improve-retrieval-basics, design D4): front matter and fenced code.
The parsed front matter also feeds entity descriptions (add-entity-descriptions).
"""

from __future__ import annotations

import re
from typing import Any

import yaml

MARKDOWN_EXTS = {".md", ".markdown"}

_FENCE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})")


def is_front_matter_delimiter(line: str) -> bool:
    return line.rstrip() == "---"


def front_matter(text: str) -> tuple[str | None, int]:
    """The YAML front matter's text and the offset where the rest of the document starts.

    Front matter opens with a `---` first line and closes at the next `---` line,
    with LF or CRLF line endings. Without a closing line there is none: `(None, 0)`.
    """
    lines = text.splitlines(keepends=True)
    if not lines or not is_front_matter_delimiter(lines[0]):
        return None, 0
    offset = len(lines[0])
    for line in lines[1:]:
        if is_front_matter_delimiter(line):
            return text[len(lines[0]) : offset], offset + len(line)
        offset += len(line)
    return None, 0


def parse_front_matter(text: str) -> dict[str, Any] | None:
    """The front matter as a mapping, or None when there is none or it doesn't parse.

    `yaml.BaseLoader` keeps every scalar a string: `safe_load` builds dates and
    raises ValueError on one that can't exist, such as 2025-02-30. An
    out-of-range escape such as "\\U00110000" still raises ValueError.
    """
    meta_text, _ = front_matter(text)
    if meta_text is None:
        return None
    try:
        meta = yaml.load(meta_text, Loader=yaml.BaseLoader)
    except (yaml.YAMLError, ValueError):
        return None
    return meta if isinstance(meta, dict) else None


class FenceTracker:
    """Whether lines are inside fenced code.

    As in CommonMark, a fence closes only on the same character, at least as long
    as the opening fence, with nothing else on the line, so a ```` fence holds a
    ``` one.
    """

    def __init__(self) -> None:
        self._open: str | None = None

    def feed(self, line: str) -> bool:
        """Update with one line; True when the line is a fence or inside fenced code."""
        m = _FENCE.match(line)
        if self._open is None:
            if m:
                self._open = m.group(1)
                return True
            return False
        if m:
            marker = m.group(1)
            if (
                marker[0] == self._open[0]
                and len(marker) >= len(self._open)
                and not line[m.end() :].strip()
            ):
                self._open = None
        return True
