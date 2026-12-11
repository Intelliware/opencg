"""Page text, links and robots directives for the web connector (add-web-indexer, D5, D8).

Web pages are written by strangers, so this module only reads them: one pass
of the standard library's `html.parser`, no scripts run, nothing rendered,
nothing fetched, no external tool. Scripts, styles and embedded objects are
dropped with their content. Headings become Markdown heading lines, each
ending with a single line break so it stays in one paragraph with the block
after it, and blocks are separated by a blank line, which is where the
paragraph chunker splits.
"""

from __future__ import annotations

import codecs
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

MAX_TEXT_BYTES = 1_000_000  # git's MAX_FILE_BYTES
MAX_TITLE_CHARS = 500
ROBOTS_TOKEN = "opencg-web-indexer"

# Dropped with everything inside them.
_DROP = frozenset(
    {
        "script",
        "style",
        "noscript",
        "template",
        "svg",
        "math",
        "iframe",
        "object",
        "canvas",
    }
)
_BLOCKS = frozenset(
    {
        "p",
        "div",
        "section",
        "article",
        "li",
        "tr",
        "blockquote",
        "pre",
        "ul",
        "ol",
        "table",
        "header",
        "footer",
        "main",
        "nav",
        "aside",
        "dl",
        "dt",
        "dd",
        "figure",
        "figcaption",
        "form",
        "hr",
        "address",
        "details",
        "summary",
        "body",
    }
)
_HEADINGS = {f"h{n}": n for n in range(1, 7)}
_CELLS = frozenset({"td", "th"})
# Directives that carry a colon of their own, so a colon doesn't name a crawler.
_COLON_DIRECTIVES = frozenset(
    {"unavailable_after", "max-snippet", "max-image-preview", "max-video-preview"}
)
_SPACES = re.compile("[ \t\r\f\v\u00a0]+")
_META_CHARSET = re.compile(rb"""<meta[^>]+charset\s*=\s*["']?\s*([A-Za-z0-9_.:-]+)""", re.I)
_HEADER_CHARSET = re.compile(r"""charset\s*=\s*["']?([A-Za-z0-9_.:-]+)""", re.I)
_ENCODED_DOT = re.compile(r"%2[eE]")
_PATH_SEP = re.compile(r"[/\\]|%2[fF]|%5[cC]")


class Unsupported(ValueError):
    """The page can't be ingested as text (binary, empty or too large)."""


@dataclass
class ParsedPage:
    title: str
    text: str
    headings: bool
    links: list[str] = field(default_factory=list)  # resolved, normalised, nofollow links dropped
    canonical: str | None = None  # resolved and normalised
    directives: set[str] = field(default_factory=set)  # from <meta name="robots">


# --- URLs --------------------------------------------------------------------


def _remove_dot_segments(path: str) -> str:
    out: list[str] = []
    for segment in path.split("/"):
        if segment == "..":
            if len(out) > 1:
                out.pop()
        elif segment != ".":
            out.append(segment)
    result = "/".join(out)
    if path.endswith(("/.", "/..")):
        result += "/"
    return result


def normalise_url(url: str, base: str | None = None) -> str | None:
    """The URL in its one canonical spelling, or `None` if it isn't usable http(s).

    Lowercase scheme and host (IDNA for a non-ASCII host), no default port, no
    dot segments, `/` for an empty path, no fragment and no empty query. Unsafe
    characters are percent-encoded; existing escapes, the query and a trailing
    slash are kept as given. A URL with credentials is refused.
    """
    try:
        joined = urljoin(base, url.strip()) if base else url.strip()
        parts = urlsplit(joined)
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        return None
    if parts.username is not None or parts.password is not None:
        return None
    host = parts.hostname
    if not host:
        return None
    if not host.isascii():
        try:
            host = host.encode("idna").decode("ascii")
        except UnicodeError:
            return None
    netloc = f"[{host}]" if ":" in host else host
    if port is not None and not (
        (scheme == "https" and port == 443) or (scheme == "http" and port == 80)
    ):
        netloc += f":{port}"
    raw_path = _ENCODED_DOT.sub(".", parts.path)
    lower_path = raw_path.lower()
    if "\\" in raw_path or "%2f" in lower_path or "%5c" in lower_path:
        if any(seg in (".", "..") for seg in _PATH_SEP.split(raw_path)):
            raw_path = _PATH_SEP.sub("/", raw_path)
    path = quote(_remove_dot_segments(raw_path), safe="/%:@!$&'()*+,;=-._~") or "/"
    query = quote(parts.query, safe="/%:@!$&'()*+,;=-._~?")
    return urlunsplit((scheme, netloc, path, query, ""))


# --- robots directives -------------------------------------------------------


def robots_directives(values: list[str]) -> set[str]:
    """The directives that apply to openCG from `X-Robots-Tag` values.

    A value may name a crawler (`otherbot: noindex`); only untargeted values and
    those for `opencg-web-indexer` count. `none` expands to noindex and nofollow.
    """
    found: set[str] = set()
    for value in values:
        text = value.strip()
        match = re.match(r"^([A-Za-z0-9_.-]+)\s*:\s*(.*)$", text)
        if match and match.group(1).lower() not in _COLON_DIRECTIVES:
            if match.group(1).lower() != ROBOTS_TOKEN:
                continue
            text = match.group(2)
        found |= _directive_set(text)
    return found


def _directive_set(text: str) -> set[str]:
    out = {part.strip().lower() for part in text.split(",") if part.strip()}
    if "none" in out:
        out |= {"noindex", "nofollow"}
    return out


# --- decoding ----------------------------------------------------------------


def _codec(name: str | None) -> str | None:
    if not name:
        return None
    try:
        return codecs.lookup(name.strip()).name
    except LookupError:
        return None


def header_charset(content_type: str) -> str | None:
    match = _HEADER_CHARSET.search(content_type or "")
    return match.group(1) if match else None


def decode(content: bytes, charset: str | None, *, sniff_meta: bool) -> str:
    """Header charset, else a byte-order mark, else a `<meta>` declaration, else UTF-8."""
    for bom, name in (
        (codecs.BOM_UTF8, "utf-8-sig"),
        (codecs.BOM_UTF16_LE, "utf-16"),
        (codecs.BOM_UTF16_BE, "utf-16"),
    ):
        if content.startswith(bom) and _codec(charset) is None:
            return content.decode(name, errors="replace")
    codec = _codec(charset)
    if codec is None and sniff_meta:
        match = _META_CHARSET.search(content[:2048])
        codec = _codec(match.group(1).decode("ascii", "replace")) if match else None
    return content.decode(codec or "utf-8", errors="replace")


# --- the HTML pass -------------------------------------------------------------


class _Extractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[tuple[str, str]] = []  # ("heading" | "block", text)
        self._inline: list[str] = []
        self._drop = 0
        self._pre = 0
        self._in_head = False
        self._title_parts: list[str] | None = None
        self.title = ""
        self._heading: tuple[int, list[str]] | None = None
        self.first_h1 = ""
        self.base: str | None = None
        self.canonical: str | None = None
        self.meta_robots: list[str] = []
        self.links: list[tuple[str, set[str]]] = []
        self._cell_open = False

    # -- helpers
    def _flush(self) -> None:
        raw = "".join(self._inline)
        self._inline = []
        if self._pre:
            text = raw.strip("\n")
            text = text if text.strip() else ""
        else:
            lines = [_SPACES.sub(" ", line).strip() for line in raw.split("\n")]
            text = "\n".join(line for line in lines if line)
        if text:
            # A line that starts with "#" would read as a heading to the chunker.
            text = re.sub(r"(?m)^#", r"\\#", text)
            self.blocks.append(("block", text))

    def _out(self, text: str) -> None:
        if self._heading is not None:
            self._heading[1].append(text)
        else:
            self._inline.append(text)

    # -- parser callbacks
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = {k.lower(): (v or "") for k, v in attrs}
        if tag in _DROP:
            self._drop += 1
            return
        if self._drop:
            return
        if tag == "head":
            self._in_head = True
        elif tag == "body":
            self._in_head = False
        if tag == "title" and self._title_parts is None and not self.title:
            self._title_parts = []
            return
        if tag == "base" and self.base is None and attr.get("href"):
            self.base = attr["href"]
            return
        if tag == "link":
            rel = set(attr.get("rel", "").lower().split())
            if "canonical" in rel and self.canonical is None and attr.get("href"):
                self.canonical = attr["href"]
            return
        if tag == "meta":
            name = attr.get("name", "").strip().lower()
            if name in ("robots", ROBOTS_TOKEN):
                self.meta_robots.append(attr.get("content", ""))
            return
        if self._in_head:
            return
        if tag == "a" and attr.get("href"):
            self.links.append((attr["href"], set(attr.get("rel", "").lower().split())))
        if tag in _HEADINGS:
            self._flush()
            self._heading = (_HEADINGS[tag], [])
        elif tag in _BLOCKS:
            self._flush()
            self._cell_open = False
            if tag == "pre":
                self._pre += 1
            elif tag == "li":
                self._inline.append("- ")
        elif tag in _CELLS:
            if self._cell_open:
                self._out(" | ")
            self._cell_open = True
        elif tag == "br":
            self._out("\n")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _DROP:
            return  # `<svg/>`: nothing inside to drop
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag in _DROP:
            if self._drop:
                self._drop -= 1
            return
        if self._drop:
            return
        if tag == "head":
            self._in_head = False
        if tag == "title" and self._title_parts is not None:
            self.title = _SPACES.sub(" ", "".join(self._title_parts)).strip()
            self._title_parts = None
            return
        if tag in _HEADINGS and self._heading is not None:
            level, parts = self._heading
            self._heading = None
            text = _SPACES.sub(" ", " ".join("".join(parts).split())).strip()
            if text:
                if level == 1 and not self.first_h1:
                    self.first_h1 = text
                self.blocks.append(("heading", f"{'#' * level} {text}"))
        elif tag in _BLOCKS:
            self._flush()
            self._cell_open = False
            if tag == "pre" and self._pre:
                self._pre -= 1

    def handle_data(self, data: str) -> None:
        if self._drop:
            return
        if self._title_parts is not None:
            self._title_parts.append(data)
            return
        if self._in_head:
            return
        self._out(data if self._pre else re.sub(r"\s+", " ", data))

    def close(self) -> None:
        super().close()
        if self._heading is not None:
            self.handle_endtag(f"h{self._heading[0]}")
        self._flush()

    def text(self) -> str:
        out: list[str] = []
        previous = None
        for kind, text in self.blocks:
            if out:
                out.append("\n" if previous == "heading" else "\n\n")
            out.append(text)
            previous = kind
        return "".join(out)


def _path_title(url: str) -> str:
    path = urlsplit(url).path
    return (path if path not in ("", "/") else url)[:MAX_TITLE_CHARS]


def check_page_text(text: str) -> None:
    if "\x00" in text:
        raise Unsupported("binary content")
    if not text.strip():
        raise Unsupported("no text")
    if len(text.encode("utf-8")) > MAX_TEXT_BYTES:
        raise Unsupported("text larger than 1,000,000 bytes")


def parse_page(
    content: bytes,
    *,
    url: str,
    media_type: str,
    charset: str | None,
    check_text: bool = True,
) -> ParsedPage:
    """Read one fetched page. Raises `Unsupported` for a page that can't be ingested."""
    if media_type == "text/plain":
        text = decode(content, charset, sniff_meta=False).replace("\r\n", "\n")
        if "\x00" in text:
            raise Unsupported("binary content")
        if check_text:
            check_page_text(text)
        return ParsedPage(title=_path_title(url), text=text.strip(), headings=False)

    html = decode(content, charset, sniff_meta=True)
    if "\x00" in html:
        raise Unsupported("binary content")
    parser = _Extractor()
    parser.feed(html)
    parser.close()
    text = parser.text()
    if check_text:
        check_page_text(text)

    base = normalise_url(parser.base, url) if parser.base else None
    base = base or url
    links: list[str] = []
    seen_links: set[str] = set()
    for href, rel in parser.links:
        if "nofollow" in rel:
            continue
        resolved = normalise_url(href, base)
        if resolved is not None and resolved not in seen_links:
            seen_links.add(resolved)
            links.append(resolved)
    directives: set[str] = set()
    for value in parser.meta_robots:
        directives |= _directive_set(value)
    title = (parser.title or parser.first_h1 or _path_title(url))[:MAX_TITLE_CHARS]
    return ParsedPage(
        title=title,
        text=text,
        headings=True,
        links=links,
        canonical=normalise_url(parser.canonical, base) if parser.canonical else None,
        directives=directives,
    )
