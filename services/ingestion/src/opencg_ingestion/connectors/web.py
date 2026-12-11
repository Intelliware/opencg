"""The web connector: an allow-listed, robots-aware crawler (add-web-indexer).

A source names start URLs; `list_changes` crawls breadth-first inside the
source's allowed prefixes, obeying robots.txt, `nofollow` and `noindex`, one
request at a time at a polite pace, and builds one document per page under its
canonical URL. `fetch` hands back what the crawl built, as git does.

Every request goes through `safe_http` (no loopback, link-local, metadata or,
unless allow-listed, private addresses; pinned connections; size and time
caps). Page content is parsed by `web_html` and never executed.

The framework keeps no per-item state, so the cursor carries the pages the
source holds and a digest of what the last crawl produced. A remembered page
is reported deleted only on a definite answer from the site; a failure holds
the cursor instead (design D7).
"""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import math
import socket
import time
import zlib
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any, ClassVar
from urllib.parse import urlsplit

import httpx
from opentelemetry import trace
from protego import Protego
from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator

from opencg_ingestion.connectors.base import (
    ChangeSet,
    ChunkPlan,
    Connector,
    Document,
    DocumentMetadata,
    ItemRef,
    Source,
    content_hash,
    stable_entity_id,
)
from opencg_ingestion.safe_http import (
    FetchError,
    FetchPolicy,
    HttpStatusError,
    SafeResponse,
    UnexpectedContentType,
    UnsafeUrlError,
    safe_get,
)
from opencg_ingestion.web_html import (
    ROBOTS_TOKEN,
    Unsupported,
    check_page_text,
    header_charset,
    normalise_url,
    parse_page,
    robots_directives,
)

USER_AGENT = f"{ROBOTS_TOKEN}/1.0 (+https://github.com/Intelliware/opencg)"
MAX_URL_CHARS = 2000
ROBOTS_MAX_BYTES = 512 * 1024
ROBOTS_MAX_REDIRECTS = 3
PAGE_TYPES = ("text/html", "application/xhtml+xml", "text/plain")
CURSOR_PREFIX = "web1:"
_MAX_CURSOR_BYTES = 20_000_000

# Links ending in these are never requested: binaries, archives, media, office files.
BINARY_EXTENSIONS = frozenset(
    {
        ".pdf", ".zip", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar", ".tar",
        ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".tif", ".tiff", ".svg",
        ".mp3", ".mp4", ".m4a", ".m4v", ".mov", ".avi", ".wmv", ".webm", ".ogg", ".wav", ".flac",
        ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods", ".odp", ".rtf",
        ".exe", ".msi", ".dmg", ".pkg", ".deb", ".rpm", ".apk", ".bin", ".iso", ".img",
        ".woff", ".woff2", ".ttf", ".otf", ".eot", ".css", ".js", ".mjs", ".map", ".wasm",
        ".jar", ".war", ".class", ".so", ".dll", ".dylib", ".csv", ".json", ".xml",
    }
)  # fmt: skip

# Outcomes that are a definite answer: a remembered page with one is deleted.
WITHDRAWN = frozenset(
    {"gone", "noindex", "disallowed", "redirect_permanent", "alias", "unsupported", "out_of_scope"}
)


class WebCrawlError(RuntimeError):
    """The crawl can't produce anything (every start URL failed)."""


class WebFetchError(RuntimeError):
    """A page failed this run; raised from `fetch` so the framework holds the cursor."""


# --- options -------------------------------------------------------------------


def _option_url(raw: str, schemes: set[str], *, prefix: bool) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("must be an absolute URL")
    if len(raw) > MAX_URL_CHARS:
        raise ValueError(f"must be at most {MAX_URL_CHARS} characters")
    parts = urlsplit(raw.strip())
    scheme = parts.scheme.lower()
    if scheme not in schemes:
        hint = "" if "http" in schemes else " (set allow_http: true for plain http)"
        raise ValueError(f"scheme must be {' or '.join(sorted(schemes))}{hint}")
    if parts.username is not None or parts.password is not None:
        raise ValueError("must not contain a user name or password")
    if "#" in raw:
        raise ValueError("must not have a fragment")
    normalised = normalise_url(raw)
    if normalised is None:
        raise ValueError("is not a valid absolute URL with a host")
    if prefix:
        norm = urlsplit(normalised)
        if norm.query or "?" in raw:
            raise ValueError("an allowed prefix must not have a query")
        if not norm.path.endswith("/"):
            raise ValueError("an allowed prefix's path must end in '/'")
    return normalised


def default_prefix(url: str) -> str:
    """The start URL cut after the last `/` of its path."""
    parts = urlsplit(url)
    path = parts.path[: parts.path.rfind("/") + 1] or "/"
    return f"{parts.scheme}://{parts.netloc}{path}"


class WebOptions(BaseModel):
    """A `web` source's options (design D2). URLs are normalised on load."""

    model_config = ConfigDict(extra="forbid")

    allow_http: bool = False
    start_urls: list[str] = Field(min_length=1, max_length=20)
    allowed_prefixes: list[str] = Field(default_factory=list, max_length=20, validate_default=True)
    max_depth: int = Field(3, ge=0, le=10)
    max_pages: int = Field(500, ge=1, le=5000)
    max_run_minutes: int = Field(60, ge=1, le=720)
    delay_seconds: float = Field(1.0, ge=0.5, le=60)
    allow_private_hosts: list[str] = Field(default_factory=list)
    timeout_seconds: float = Field(20, ge=1, le=120)
    max_page_bytes: int = Field(5_000_000, ge=1024, le=20_000_000)

    @staticmethod
    def _schemes(info: ValidationInfo) -> set[str]:
        return {"https", "http"} if info.data.get("allow_http") else {"https"}

    @field_validator("start_urls")
    @classmethod
    def _starts(cls, value: list[str], info: ValidationInfo) -> list[str]:
        schemes = cls._schemes(info)
        return list(dict.fromkeys(_option_url(u, schemes, prefix=False) for u in value))

    @field_validator("allowed_prefixes")
    @classmethod
    def _prefixes(cls, value: list[str], info: ValidationInfo) -> list[str]:
        schemes = cls._schemes(info)
        prefixes = [_option_url(u, schemes, prefix=True) for u in value]
        if not prefixes:
            prefixes = [default_prefix(u) for u in info.data.get("start_urls", [])]
        return list(dict.fromkeys(prefixes))

    @field_validator("allow_private_hosts")
    @classmethod
    def _hosts(cls, value: list[str]) -> list[str]:
        out: list[str] = []
        for raw in value:
            h = raw.strip().lower()
            if not h or "/" in h:
                raise ValueError("must be host names, without a scheme or path")
            if h.startswith("["):
                if not h.endswith("]"):
                    raise ValueError("must be host names, without a scheme or path")
                try:
                    ip = ipaddress.ip_address(h[1:-1])
                except ValueError:
                    raise ValueError("must be a valid IPv6 literal inside brackets") from None
                if ip.version != 6:
                    raise ValueError("brackets are only for IPv6 literals")
                out.append(str(ip))
            elif ":" in h:
                raise ValueError("must be host names, without a scheme or path")
            else:
                out.append(h)
        return out


# --- the crawl ------------------------------------------------------------------


@dataclass
class _Robots:
    parser: Protego | None  # None: the site is unavailable this run
    error: str = ""

    def allows(self, url: str) -> bool:
        return self.parser is not None and self.parser.can_fetch(url, ROBOTS_TOKEN)

    def crawl_delay(self) -> float | None:
        if self.parser is None:
            return None
        try:
            value = self.parser.crawl_delay(ROBOTS_TOKEN)
        except (TypeError, ValueError):
            return None
        if value is None:
            return None
        value = float(value)
        if math.isnan(value) or value < 0:
            return None
        return value


@dataclass
class _CrawlResult:
    documents: dict[str, Document] = field(default_factory=dict)  # uri -> document
    outcomes: dict[str, str] = field(default_factory=dict)  # url -> outcome
    failed: dict[str, str] = field(default_factory=dict)  # url -> reason
    unsupported: list[str] = field(default_factory=list)  # urls
    requests: int = 0
    truncated: bool = False


class _Crawler:
    def __init__(self, connector: WebConnector) -> None:
        self.c = connector
        self.o: WebOptions = connector.options
        self.prefixes = self.o.allowed_prefixes
        self.result = _CrawlResult()
        self.robots: dict[str, _Robots] = {}
        self.last_request: dict[str, float] = {}
        self.queue: deque[tuple[str, int, bool, bool]] = deque()
        self.queued: set[str] = set()
        self.canonical_targets: set[str] = set()
        self.start_ok: dict[str, str | None] = {}  # start url -> failure reason (None: fine)
        self.redirect_targets: dict[str, str] = {}
        schemes = frozenset({"https", "http"} if self.o.allow_http else {"https"})
        private = frozenset(self.o.allow_private_hosts)
        self.page_policy = FetchPolicy(
            schemes=schemes,
            allow_private_hosts=private,
            timeout_seconds=self.o.timeout_seconds,
            max_bytes=self.o.max_page_bytes,
            max_redirects=0,
            accept_content_types=PAGE_TYPES,
        )
        self.robots_policy = FetchPolicy(
            schemes=schemes,
            allow_private_hosts=private,
            timeout_seconds=self.o.timeout_seconds,
            max_bytes=ROBOTS_MAX_BYTES,
            max_redirects=0,
        )
        self.started = connector._clock()
        self.deadline = self.started + self.o.max_run_minutes * 60

    # -- scope
    def in_scope(self, url: str) -> bool:
        return any(url.startswith(p) for p in self.prefixes)

    def _crawlable(self, url: str | None) -> bool:
        if url is None or len(url) > MAX_URL_CHARS or not self.in_scope(url):
            return False
        path = urlsplit(url).path.lower()
        dot = path.rfind(".")
        if dot > path.rfind("/") and path[dot:] in BINARY_EXTENSIONS:
            return False
        return True

    def enqueue(self, url: str | None, depth: int, *, canonical: bool, follow: bool) -> bool:
        """Queue an in-scope URL once; False when it can't be requested."""
        if not self._crawlable(url):
            return False
        assert url is not None
        if canonical:
            self.canonical_targets.add(url)
        if url not in self.queued:
            self.queued.add(url)
            self.queue.append((url, depth, canonical, follow))
        return True

    # -- politeness
    def _origin(self, url: str) -> str:
        parts = urlsplit(url)
        return f"{parts.scheme}://{parts.netloc}"

    def _pace(self, origin: str) -> bool:
        """Wait for the origin's turn; False (and truncated) if it would pass the deadline."""
        robots = self.robots.get(origin)
        delay = max(self.o.delay_seconds, (robots.crawl_delay() if robots else None) or 0.0)
        now = self.c._clock()
        last = self.last_request.get(origin)
        wait = 0.0 if last is None else max(0.0, last + delay - now)
        if now + wait > self.deadline:
            self.result.truncated = True
            return False
        if wait > 0:
            self.c._sleep(wait)
        self.last_request[origin] = self.c._clock()
        return True

    def _get(self, url: str, policy: FetchPolicy, *, deadline: float | None = None) -> SafeResponse:
        effective = self.deadline if deadline is None else min(self.deadline, deadline)
        remaining = effective - self.c._clock()
        if deadline is not None and remaining <= 0:
            raise FetchError("request timed out")
        clamped = replace(
            policy, timeout_seconds=min(policy.timeout_seconds, max(0.001, remaining))
        )
        return safe_get(
            url,
            clamped,
            headers={"User-Agent": USER_AGENT},
            resolver=self.c._resolver,
            transport=self.c._transport,
        )

    def robots_for(self, url: str) -> _Robots:
        """The origin's rules, read once per crawl just before its first page.

        robots.txt isn't paced: the delay (and `Crawl-delay`, which only it can
        tell) applies between page requests. Redirects are followed manually
        only within allowed prefixes and share one `timeout_seconds` deadline.
        """
        origin = self._origin(url)
        if origin in self.robots:
            return self.robots[origin]
        try:
            target = f"{origin}/robots.txt"
            seen = {target}
            robots_deadline = min(self.deadline, self.c._clock() + self.o.timeout_seconds)
            response: SafeResponse | None = None
            for _ in range(ROBOTS_MAX_REDIRECTS + 1):
                response = self._get(target, self.robots_policy, deadline=robots_deadline)
                if response.location is None:
                    break
                next_url = normalise_url(response.location, target)
                if next_url is None:
                    raise FetchError("robots.txt redirected to an unusable URL")
                if target.startswith("https:") and next_url.startswith("http:"):
                    raise FetchError("robots.txt redirected from https to http")
                if not self.in_scope(next_url):
                    raise FetchError("robots.txt redirected outside the allowed scope")
                if next_url in seen:
                    raise FetchError("robots.txt redirect loop")
                seen.add(next_url)
                target = next_url
            else:
                raise FetchError("robots.txt had too many redirects")
            assert response is not None
            robots = _Robots(Protego.parse(response.content.decode("utf-8", errors="replace")))
        except HttpStatusError as exc:
            if 400 <= exc.status_code < 500:
                robots = _Robots(Protego.parse(""))  # no robots.txt: no restrictions
            else:
                robots = _Robots(None, f"robots.txt {exc}")
        except (FetchError, UnsafeUrlError) as exc:
            robots = _Robots(None, f"robots.txt: {exc}")
        self.robots[origin] = robots
        return robots

    # -- one URL
    def visit(self, url: str, depth: int, canonical_target: bool, follow: bool) -> None:
        r = self.result
        if url in r.outcomes:
            return
        canonical_target = canonical_target or (url in self.canonical_targets)
        if not self.in_scope(url):
            r.outcomes[url] = "out_of_scope"
            return
        if r.requests >= self.o.max_pages or self.c._clock() >= self.deadline:
            # Out of budget: stop before touching a new site's robots.txt.
            r.truncated = True
            return
        robots = self.robots_for(url)
        if robots.parser is None:
            r.outcomes[url] = "unavailable"
            r.failed[url] = robots.error or "robots.txt unavailable"
            return
        if not robots.allows(url):
            r.outcomes[url] = "disallowed"
            return
        if not self._pace(self._origin(url)):
            return
        r.requests += 1
        try:
            response = self._get(url, self.page_policy)
        except UnexpectedContentType:
            self._unsupported(url)
            return
        except HttpStatusError as exc:
            if exc.status_code in (404, 410):
                r.outcomes[url] = "gone"
            else:
                self._fail(url, str(exc))
            return
        except (FetchError, UnsafeUrlError) as exc:
            self._fail(url, str(exc))
            return

        if response.location is not None:
            permanent = response.status_code in (301, 308)
            r.outcomes[url] = "redirect_permanent" if permanent else "redirect_temporary"
            target = normalise_url(response.location)
            downgrade = url.startswith("https:") and (target or "").startswith("http:")
            if (
                not downgrade
                and target != url
                and self.enqueue(target, depth, canonical=canonical_target, follow=follow)
            ):
                self.redirect_targets[url] = target  # type: ignore[assignment]
            return

        directives = robots_directives(response.headers.get_list("x-robots-tag"))
        try:
            page = parse_page(
                response.content,
                url=url,
                media_type=response.media_type,
                charset=header_charset(response.headers.get("content-type", "")),
                check_text=False,
            )
        except Unsupported:
            self._unsupported(url)
            return
        directives |= page.directives
        nofollow = "nofollow" in directives

        canonical = page.canonical
        has_budget = r.requests < self.o.max_pages and self.c._clock() < self.deadline
        if (
            not canonical_target
            and canonical is not None
            and canonical != url
            and self._crawlable(canonical)
            and self.result.outcomes.get(canonical) != "alias"
        ):
            canonical_origin = self._origin(canonical)
            if canonical in r.outcomes or has_budget or canonical_origin in self.robots:
                target_robots = self.robots_for(canonical)
                if target_robots.parser is None:
                    self._fail(url, target_robots.error or "robots.txt unavailable")
                    return
                if target_robots.allows(canonical):
                    if not has_budget and canonical not in r.outcomes:
                        r.truncated = True
                        r.outcomes[url] = "canonical_deferred"
                        return
                    r.outcomes[url] = "alias"
                    self.enqueue(canonical, depth, canonical=True, follow=follow)
                    self._follow(page.links, depth, follow and not nofollow)
                    return
            else:
                r.truncated = True
                r.outcomes[url] = "canonical_deferred"
                return

        if "noindex" in directives:
            r.outcomes[url] = "noindex"
        else:
            try:
                check_page_text(page.text)
            except Unsupported:
                self._unsupported(url)
                return
            r.outcomes[url] = "page"
            self._document(url, page.title, page.text, response.media_type)
        self._follow(page.links, depth, follow and not nofollow)

    def _follow(self, links: list[str], depth: int, follow: bool) -> None:
        if not follow or depth >= self.o.max_depth:
            return
        for link in links:
            self.enqueue(link, depth + 1, canonical=False, follow=True)

    def _fail(self, url: str, reason: str) -> None:
        self.result.outcomes[url] = "failed"
        self.result.failed[url] = reason

    def _unsupported(self, url: str) -> None:
        self.result.outcomes[url] = "unsupported"
        self.result.unsupported.append(url)

    def _document(self, url: str, title: str, text: str, media_type: str) -> None:
        uri = self.c.uri_prefix + url
        digest = content_hash(f"{title}\0{text}".encode())
        self.result.documents[uri] = Document(
            entity_id=stable_entity_id(self.c.tenant, uri),
            title=title,
            body=text,
            source=self.c.name,
            source_uri=uri,
            source_revision=digest,
            content_hash=digest,
            metadata={"url": url, "content_type": media_type},
        )

    # -- the whole crawl
    def _drain(self) -> None:
        while self.queue and not self.result.truncated:
            url, depth, canonical, follow = self.queue.popleft()
            self.visit(url, depth, canonical, follow)

    def run(self, remembered: list[str]) -> _CrawlResult:
        for url in self.o.start_urls:
            self.enqueue(url, 0, canonical=False, follow=True)
        self._drain()
        self._check_start_urls()
        for url in sorted(remembered):
            if url not in self.result.outcomes and url not in self.queued:
                self.queued.add(url)
                self.queue.append((url, self.o.max_depth, False, False))
        self._drain()
        return self.result

    def _check_start_urls(self) -> None:
        reasons: list[str] = []
        for url in self.o.start_urls:
            outcome = self.result.outcomes.get(url)
            if (
                outcome in ("page", "noindex", "alias", "canonical_deferred")
                or url in self.redirect_targets
            ):
                return
            if outcome is None:
                reasons.append(f"{url}: not requested")
            elif outcome in ("failed", "unavailable"):
                reasons.append(f"{url}: {self.result.failed.get(url, outcome)}")
            elif outcome.startswith("redirect"):
                reasons.append(f"{url}: redirects outside the allowed prefixes or to http")
            else:
                reasons.append(f"{url}: {outcome.replace('_', ' ')}")
        raise WebCrawlError(f"no start URL could be crawled ({reasons[0]})")


def _raw_host(url: str) -> str | None:
    """The host as written in the URL (case kept), without user info or port."""
    try:
        netloc = urlsplit(url.strip()).netloc
    except ValueError:
        return None
    host = netloc.rsplit("@", 1)[-1]
    if host.startswith("["):
        return host[1 : host.find("]")] if "]" in host else None
    return host.split(":", 1)[0] or None


# --- the cursor ----------------------------------------------------------------


@dataclass(frozen=True)
class _Cursor:
    digest: str
    pages: list[str]


def encode_cursor(digest: str, pages: list[str]) -> str:
    raw = json.dumps({"digest": digest, "pages": pages}, separators=(",", ":")).encode()
    return CURSOR_PREFIX + base64.urlsafe_b64encode(zlib.compress(raw, 9)).decode("ascii")


def decode_cursor(cursor: str | None) -> _Cursor | None:
    """The cursor's contents, or `None` for no cursor or one that can't be read."""
    if not cursor or not cursor.startswith(CURSOR_PREFIX):
        return None
    try:
        packed = base64.urlsafe_b64decode(cursor[len(CURSOR_PREFIX) :].encode("ascii"))
        inflater = zlib.decompressobj()
        raw = inflater.decompress(packed, _MAX_CURSOR_BYTES)
        if inflater.unconsumed_tail:
            return None
        data = json.loads(raw)
        digest, pages = data["digest"], data["pages"]
    except (ValueError, KeyError, TypeError, zlib.error):
        return None
    if not isinstance(digest, str) or not isinstance(pages, list):
        return None
    if not all(isinstance(p, str) for p in pages):
        return None
    return _Cursor(digest, pages)


# --- the connector -------------------------------------------------------------


class WebConnector(Connector):
    """Crawl an allow-listed part of the web (add-web-indexer)."""

    name = "web"
    options_model = WebOptions

    # Test seams: the clock and sleep the crawl paces with, and the HTTP plumbing.
    _clock: ClassVar[Callable[[], float]] = staticmethod(time.monotonic)
    _sleep: ClassVar[Callable[[float], None]] = staticmethod(time.sleep)
    _resolver: ClassVar[Callable[..., list]] = staticmethod(socket.getaddrinfo)
    _transport: ClassVar[httpx.BaseTransport | None] = None  # tests only

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.options: WebOptions
        self._documents: dict[str, Document] = {}
        self._refs: list[ItemRef] | None = None

    @classmethod
    def uri_prefix_for(cls, source: Source) -> str:
        return f"web://{source.name}/"

    @classmethod
    def validate_source(cls, source: Source) -> None:
        options = WebOptions.model_validate(source.options)
        for url in options.start_urls:
            if not any(url.startswith(p) for p in options.allowed_prefixes):
                raise ValueError(
                    "options.start_urls: every start URL must fall under an allowed prefix"
                )

    @classmethod
    def sensitive_strings(cls, source: Source) -> dict[str, str]:
        """Start URLs, prefixes and their hosts, as written and normalised (design D10)."""
        strings = super().sensitive_strings(source)

        def add(value: str | None, placeholder: str) -> None:
            if value and len(value) >= 4:
                strings.setdefault(value, placeholder)

        opts = source.options
        for key in ("start_urls", "allowed_prefixes"):
            for raw in opts.get(key) or []:
                if not isinstance(raw, str):
                    continue
                normalised = normalise_url(raw)
                for value in (raw, raw.strip(), normalised):
                    add(value, f"<options.{key}>")
                for host in (_raw_host(raw), normalised and urlsplit(normalised).hostname):
                    add(host, "<options host>")
                    add(host and host.lower(), "<options host>")
        for host in opts.get("allow_private_hosts") or []:
            if isinstance(host, str):
                cleaned = host.strip()
                add(cleaned, "<allowed host>")
                add(cleaned.lower(), "<allowed host>")
                bare = (
                    cleaned[1:-1] if cleaned.startswith("[") and cleaned.endswith("]") else cleaned
                )
                add(bare, "<allowed host>")
                add(bare.lower(), "<allowed host>")
                try:
                    add(str(ipaddress.ip_address(bare)), "<allowed host>")
                except ValueError:
                    pass
        return strings

    def _crawl(self, remembered: list[str]) -> _CrawlResult:
        tracer = trace.get_tracer("opencg-ingestion")
        with tracer.start_as_current_span(
            "ingestion.web.crawl", record_exception=False, set_status_on_exception=False
        ) as span:
            result = _Crawler(self).run(remembered)
            span.set_attribute("pages", len(result.documents))
            span.set_attribute("requests", result.requests)
            span.set_attribute("failed", len(result.failed))
            span.set_attribute("gone", sum(1 for o in result.outcomes.values() if o == "gone"))
            span.set_attribute("unsupported", len(result.unsupported))
            span.set_attribute("truncated", result.truncated)
        return result

    def list_changes(self, cursor: str | None) -> ChangeSet:
        prefix = self.uri_prefix
        previous = decode_cursor(cursor)
        remembered = (
            [uri[len(prefix) :] for uri in previous.pages if uri.startswith(prefix)]
            if previous
            else []
        )
        result = self._crawl(remembered)
        self._documents = result.documents

        deleted: list[str] = []
        carried: list[str] = []
        for url in remembered:
            outcome = result.outcomes.get(url)
            if outcome == "page":
                continue
            (deleted if outcome in WITHDRAWN else carried).append(prefix + url)

        changed: list[ItemRef] = [
            ItemRef(uri=uri, revision=doc.source_revision) for uri, doc in result.documents.items()
        ]
        listed = set(result.documents) | set(deleted)
        for url in result.unsupported:
            uri = prefix + url
            if uri not in listed:
                listed.add(uri)
                changed.append(ItemRef(uri=uri, hint={"unsupported": True}))
        for url, reason in result.failed.items():
            uri = prefix + url
            if uri not in listed:
                listed.add(uri)
                changed.append(ItemRef(uri=uri, hint={"error": reason}))
        self._refs = changed

        digest_input = [
            sorted([uri, doc.content_hash] for uri, doc in result.documents.items()),
            sorted(carried),
        ]
        digest = hashlib.sha256(
            json.dumps(digest_input, separators=(",", ":")).encode()
        ).hexdigest()
        if not result.failed and not deleted and previous is not None and previous.digest == digest:
            return ChangeSet(changed=[], cursor=cursor, complete=False)
        pages = sorted(set(result.documents) | set(carried))
        return ChangeSet(
            changed=changed,
            deleted=deleted,
            cursor=encode_cursor(digest, pages),
            complete=not result.truncated and not result.failed,
        )

    def discover(self) -> list[ItemRef]:
        if self._refs is None:
            self.list_changes(None)
        return list(self._refs or [])

    def fetch(self, ref: ItemRef) -> Document | None:
        if "error" in ref.hint:
            raise WebFetchError(str(ref.hint["error"]))
        if ref.hint.get("unsupported"):
            return None
        return self._documents.get(ref.uri)

    def chunk(self, document: Document) -> ChunkPlan:
        # Web content is never source code: no graphifyy parser on untrusted pages.
        return ChunkPlan("text", headings=document.metadata.get("content_type") != "text/plain")

    def metadata(self, document: Document) -> DocumentMetadata:
        url = str(document.metadata.get("url", ""))
        return DocumentMetadata(
            attributes=dict(document.metadata), classification_key=urlsplit(url).hostname
        )

    def close(self) -> None:
        self._documents = {}
        self._refs = None
