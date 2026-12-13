"""The web connector, crawling a fake site served by `httpx.MockTransport`.

Nothing here touches the network: every request goes through `safe_get` to the
mock transport, and the crawl's clock and sleep are fakes, so pacing is
asserted on the fake clock without waiting.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import pairwise

import httpx
import pytest
from opencg_ingestion import sync
from opencg_ingestion.connectors.base import ChunkPlan, Secrets, stable_entity_id
from opencg_ingestion.connectors.testing import check_connector_contract
from opencg_ingestion.connectors.web import (
    USER_AGENT,
    WebConnector,
    WebCrawlError,
    WebFetchError,
    decode_cursor,
    encode_cursor,
)
from opencg_ingestion.sources import SourceError, resolve_sources
from opencg_shared import metrics, openCGConfig
from opencg_shared.config import IngestionSourceCfg

HOST = "https://docs.example.com"
START = f"{HOST}/handbook/"
PREFIX = "web://handbook/"


# --- the fake site ----------------------------------------------------------------


@dataclass
class Route:
    status: int = 200
    body: bytes = b""
    headers: dict[str, str] = field(default_factory=dict)
    error: type[Exception] | None = None


@dataclass
class Site:
    routes: dict[str, Route | Callable[[], Route]] = field(default_factory=dict)
    requests: list[tuple[str, str, float]] = field(default_factory=list)  # url, UA, time
    now: float = 0.0

    def page(self, url: str, html: str, *, status: int = 200, **headers: str) -> None:
        headers.setdefault("Content-Type", "text/html; charset=utf-8")
        self.routes[url] = Route(status, html.encode(), dict(headers))

    def redirect(self, url: str, location: str, status: int = 301) -> None:
        self.routes[url] = Route(status, b"", {"Location": location})

    def status(self, url: str, status: int) -> None:
        self.routes[url] = Route(status, b"error", {"Content-Type": "text/html"})

    def robots(self, text: str, host: str = HOST, status: int = 200) -> None:
        self.routes[f"{host}/robots.txt"] = Route(
            status, text.encode(), {"Content-Type": "text/plain"}
        )

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.requests.append((url, request.headers.get("user-agent", ""), self.now))
        route = self.routes.get(url)
        if callable(route):
            route = route()
        if route is None:
            return httpx.Response(404, headers={"Content-Type": "text/html"}, content=iter([b"no"]))
        if route.error is not None:
            raise route.error("simulated", request=request)
        return httpx.Response(route.status, headers=route.headers, content=iter([route.body]))

    def page_requests(self) -> list[str]:
        return [u for u, _, _ in self.requests if not u.endswith("/robots.txt")]

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def site(monkeypatch) -> Site:
    site = Site()
    monkeypatch.setattr(WebConnector, "_transport", httpx.MockTransport(site.handler))
    monkeypatch.setattr(WebConnector, "_clock", staticmethod(site.clock))
    monkeypatch.setattr(WebConnector, "_sleep", staticmethod(site.sleep))
    return site


def _source(name: str = "handbook", **options) -> IngestionSourceCfg:
    options.setdefault("start_urls", [START])
    return IngestionSourceCfg.model_validate({"name": name, "connector": "web", "options": options})


def _connector(cfg=None, **options) -> WebConnector:
    return WebConnector(_source(**options), cfg=cfg or openCGConfig(), secrets=Secrets())


def _html(*links: str, title: str = "", body: str = "text", head: str = "") -> str:
    anchors = "".join(f'<a href="{href}">link</a>' for href in links)
    return (
        f"<html><head><title>{title}</title>{head}</head><body><p>{body}</p>{anchors}</body></html>"
    )


def _uris(change_set) -> list[str]:
    return [ref.uri for ref in change_set.changed]


def _docs(connector, change_set) -> dict[str, object]:
    out = {}
    for ref in change_set.changed:
        try:
            doc = connector.fetch(ref)
        except WebFetchError:
            continue
        if doc is not None:
            out[ref.uri] = doc
    return out


# --- the connector -------------------------------------------------------------------


def test_the_web_connector_passes_the_contract(site):
    site.page(START, _html("a", "b"))
    site.page(f"{START}a", _html(body="page a"))
    site.page(f"{START}b", _html(body="page b"))
    with _connector() as connector:
        check_connector_contract(connector, tenant="default")


def test_a_page_becomes_a_document(site):
    site.page(START, _html("leave", title="Handbook"))
    site.page(f"{START}leave", _html(title="Leave", body="Annual leave is 20 days."))
    with _connector() as connector:
        changes = connector.list_changes(None)
        doc = connector.fetch(next(r for r in changes.changed if r.uri.endswith("leave")))
    uri = f"{PREFIX}{START}leave"
    assert doc.source_uri == uri
    assert doc.source == "web"
    assert doc.entity_id == stable_entity_id("default", uri)
    assert doc.title == "Leave"
    assert doc.metadata == {"url": f"{START}leave", "content_type": "text/html"}
    assert changes.complete is True


def test_a_code_looking_url_is_chunked_as_text(site):
    site.page(START, _html("setup.py"))
    site.page(f"{START}setup.py", _html(body="def x(): pass"))
    with _connector() as connector:
        docs = _docs(connector, connector.list_changes(None))
        doc = docs[f"{PREFIX}{START}setup.py"]
        assert connector.chunk(doc) == ChunkPlan("text", headings=True)


def test_plain_text_pages_have_no_headings(site):
    site.routes[START] = Route(200, b"# plain", {"Content-Type": "text/plain"})
    with _connector() as connector:
        (doc,) = _docs(connector, connector.list_changes(None)).values()
        assert connector.chunk(doc) == ChunkPlan("text", headings=False)


# --- options -------------------------------------------------------------------------


def _startup(**options):
    cfg = openCGConfig.model_validate(
        {"ingestion": {"sources": [{"name": "handbook", "connector": "web", "options": options}]}}
    )
    return resolve_sources(cfg)


@pytest.mark.parametrize(
    ("options", "field"),
    [
        ({"start_urls": ["https://user:<PASSWORD>@docs.example.com/"]}, "options.start_urls"),
        (
            {"start_urls": [f"{HOST}/a/"], "allowed_prefixes": [f"{HOST}/b/"]},
            "options.start_urls",
        ),
        ({"start_urls": [START], "allowed_prefixes": [f"{HOST}/docs"]}, "options.allowed_prefixes"),
        (
            {"start_urls": [START], "allowed_prefixes": [f"{HOST}/docs/?a=1"]},
            "options.allowed_prefixes",
        ),
        ({"start_urls": ["http://docs.example.com/"]}, "options.start_urls"),
        ({"start_urls": [f"{START}#top"]}, "options.start_urls"),
        ({"start_urls": []}, "options.start_urls"),
        ({"start_urls": [START], "max_pages": 0}, "options.max_pages"),
        ({"start_urls": [START], "delay_seconds": 0.1}, "options.delay_seconds"),
        ({"start_urls": [START], "max_depth": 11}, "options.max_depth"),
        ({"start_urls": [START], "cookies": "x"}, "options.cookies"),
    ],
)
def test_invalid_options_stop_startup(options, field):
    with pytest.raises(SourceError) as excinfo:
        _startup(**options)
    assert "'handbook'" in str(excinfo.value)
    assert field in str(excinfo.value)


def test_plain_http_allowed_when_opted_in():
    resolved = _startup(start_urls=["http://docs.example.com/"], allow_http=True)
    assert resolved["handbook"].prefix == PREFIX


def test_the_default_scope_is_the_start_urls_directory(site):
    site.page(f"{START}index.html", _html("leave", "/blog/post"))
    site.page(f"{START}leave", _html())
    with _connector(start_urls=[f"{START}index.html"]) as connector:
        connector.list_changes(None)
    assert f"{START}leave" in site.page_requests()
    assert f"{HOST}/blog/post" not in site.page_requests()


# --- scope ------------------------------------------------------------------------------


def test_a_link_outside_the_prefix_is_not_requested(site):
    site.page(
        START, _html(f"{HOST}/handbook-secret/x", "https://docs.example.com.evil.example/handbook/")
    )
    with _connector() as connector:
        connector.list_changes(None)
    assert site.page_requests() == [START]


def test_a_redirect_out_of_scope_is_not_followed(site):
    site.page(START, _html("old"))
    site.redirect(f"{START}old", "https://other.example.com/")
    with _connector() as connector:
        changes = connector.list_changes(None)
    assert "https://other.example.com/" not in site.page_requests()
    assert _uris(changes) == [f"{PREFIX}{START}"]


def test_a_downgrade_redirect_is_not_followed(site):
    site.page(START, _html("page"))
    site.redirect(f"{START}page", "http://docs.example.com/handbook/page")
    with _connector(
        allow_http=True, allowed_prefixes=[START, "http://docs.example.com/handbook/"]
    ) as c:
        c.list_changes(None)
    assert "http://docs.example.com/handbook/page" not in site.page_requests()


def test_a_redirect_inside_the_scope_is_followed(site):
    site.page(START, _html("old"))
    site.redirect(f"{START}old", f"{START}new", status=302)
    site.page(f"{START}new", _html(body="moved here"))
    with _connector() as connector:
        changes = connector.list_changes(None)
    assert f"{PREFIX}{START}new" in _uris(changes)
    assert f"{PREFIX}{START}old" not in _uris(changes)


# --- robots.txt and politeness ---------------------------------------------------------


def test_a_disallowed_page_is_not_requested(site):
    site.robots("User-agent: *\nDisallow: /handbook/private/\n")
    site.page(START, _html("private/x", "public"))
    site.page(f"{START}public", _html())
    with _connector() as connector:
        connector.list_changes(None)
    assert f"{START}private/x" not in site.page_requests()
    assert f"{START}public" in site.page_requests()


def test_longest_match_wins(site):
    site.robots("User-agent: *\nAllow: /\nDisallow: /handbook/private/\n")
    site.page(START, _html("private/x", "public"))
    site.page(f"{START}public", _html())
    with _connector() as connector:
        connector.list_changes(None)
    assert f"{START}private/x" not in site.page_requests()
    assert f"{START}public" in site.page_requests()


def test_robots_rules_for_another_crawler_dont_apply(site):
    site.robots("User-agent: otherbot\nDisallow: /\n")
    site.page(START, _html())
    with _connector() as connector:
        assert _uris(connector.list_changes(None)) == [f"{PREFIX}{START}"]


def test_missing_robots_txt_allows_everything(site):
    site.page(START, _html("a"))
    site.page(f"{START}a", _html())
    with _connector() as connector:
        connector.list_changes(None)
    assert site.page_requests() == [START, f"{START}a"]


def test_unavailable_robots_txt_stops_one_site(site):
    other = "https://kb.example.com"
    site.robots("", host=other, status=503)
    site.page(START, _html(f"{other}/kb/a"))
    with _connector(
        start_urls=[START, f"{other}/kb/"], allowed_prefixes=[START, f"{other}/kb/"]
    ) as c:
        changes = c.list_changes(None)
    assert not [u for u in site.page_requests() if u.startswith(other)]
    failed = [r for r in changes.changed if "error" in r.hint]
    assert {r.uri for r in failed} == {f"{PREFIX}{other}/kb/", f"{PREFIX}{other}/kb/a"}
    assert changes.complete is False


def test_unavailable_robots_txt_for_every_start_url_fails_the_run(site):
    site.robots("", status=503)
    site.page(START, _html())
    with _connector() as connector, pytest.raises(WebCrawlError, match="robots.txt"):
        connector.list_changes(None)
    assert site.page_requests() == []


def test_requests_carry_the_user_agent(site):
    site.robots("User-agent: *\nAllow: /\n")
    site.page(START, _html())
    with _connector() as connector:
        connector.list_changes(None)
    assert {ua for _, ua, _ in site.requests} == {USER_AGENT}
    assert USER_AGENT == "opencg-web-indexer/1.0 (+https://github.com/Intelliware/opencg)"


def test_crawl_delay_is_honoured(site):
    site.robots("User-agent: *\nCrawl-delay: 5\n")
    site.page(START, _html("a", "b"))
    site.page(f"{START}a", _html())
    site.page(f"{START}b", _html())
    with _connector(delay_seconds=1) as connector:
        connector.list_changes(None)
    times = [t for u, _, t in site.requests if not u.endswith("robots.txt")]
    assert len(times) == 3
    assert all(b - a >= 5 for a, b in pairwise(times))


def test_the_source_delay_applies_without_crawl_delay(site):
    site.page(START, _html("a"))
    site.page(f"{START}a", _html())
    with _connector(delay_seconds=2) as connector:
        connector.list_changes(None)
    times = [t for u, _, t in site.requests if not u.endswith("robots.txt")]
    assert times[1] - times[0] >= 2


# --- nofollow and noindex -----------------------------------------------------------------


def test_meta_nofollow_stops_link_following(site):
    site.page(START, _html("only", head='<meta name="robots" content="nofollow">'))
    with _connector() as connector:
        changes = connector.list_changes(None)
    assert site.page_requests() == [START]
    assert _uris(changes) == [f"{PREFIX}{START}"]


def test_a_nofollow_link_is_not_followed(site):
    site.page(START, '<p>x</p><a href="only" rel="nofollow">only</a>')
    with _connector() as connector:
        connector.list_changes(None)
    assert site.page_requests() == [START]


def test_noindex_keeps_a_page_out_but_its_links_are_followed(site):
    site.page(START, _html("a"), **{"X-Robots-Tag": "noindex"})
    site.page(f"{START}a", _html())
    with _connector() as connector:
        changes = connector.list_changes(None)
    assert _uris(changes) == [f"{PREFIX}{START}a"]


def test_none_means_noindex_and_nofollow(site):
    site.page(START, _html("a", head='<meta name="robots" content="none">'))
    with _connector() as connector:
        changes = connector.list_changes(None)
    assert changes.changed == []
    assert site.page_requests() == [START]


def test_a_directive_for_another_crawler_is_ignored(site):
    site.page(START, _html(), **{"X-Robots-Tag": "otherbot: noindex"})
    with _connector() as connector:
        assert _uris(connector.list_changes(None)) == [f"{PREFIX}{START}"]


# --- canonical URLs and normalisation ----------------------------------------------------


def test_two_urls_one_page(site):
    canonical = f'<link rel="canonical" href="{START}leave">'
    site.page(START, _html("leave?ref=nav", "leave"))
    site.page(f"{START}leave?ref=nav", _html(head=canonical, body="leave"))
    site.page(f"{START}leave", _html(head=canonical, body="leave"))
    with _connector() as connector:
        changes = connector.list_changes(None)
    assert sorted(_uris(changes)) == [f"{PREFIX}{START}", f"{PREFIX}{START}leave"]
    assert site.page_requests().count(f"{START}leave") == 1


def test_an_alias_does_not_mask_its_canonical_page(site):
    site.page(START, _html("leave?ref=nav"))
    site.page(f"{START}leave?ref=nav", _html(head=f'<link rel="canonical" href="{START}leave">'))
    site.page(f"{START}leave", _html(head='<meta name="robots" content="noindex">'))
    with _connector() as connector:
        changes = connector.list_changes(None)
    assert f"{START}leave" in site.page_requests()
    assert _uris(changes) == [f"{PREFIX}{START}"]


def test_a_canonical_loop_ends_after_one_hop(site):
    site.page(START, _html("a", "b"))
    site.page(f"{START}a", _html(head=f'<link rel="canonical" href="{START}b">'))
    site.page(f"{START}b", _html(head=f'<link rel="canonical" href="{START}a">'))
    with _connector() as connector:
        changes = connector.list_changes(None)
    assert f"{PREFIX}{START}b" in _uris(changes)


def test_a_canonical_url_outside_the_scope_is_ignored(site):
    site.page(START, _html(head='<link rel="canonical" href="https://other.example.com/x">'))
    with _connector() as connector:
        assert _uris(connector.list_changes(None)) == [f"{PREFIX}{START}"]
    assert "https://other.example.com/x" not in site.page_requests()


def test_equivalent_spellings_are_requested_once(site):
    site.page(START, _html("HTTPS://Docs.Example.com:443/handbook/./a#top", f"{START}a"))
    site.page(f"{START}a", _html())
    with _connector() as connector:
        connector.list_changes(None)
    assert site.page_requests().count(f"{START}a") == 1


# --- binaries and content ----------------------------------------------------------------


def test_a_pdf_link_is_not_requested(site):
    site.page(START, _html("report.pdf", "logo.PNG"))
    with _connector() as connector:
        connector.list_changes(None)
    assert site.page_requests() == [START]


def test_a_binary_content_type_is_refused(site):
    site.page(START, _html("download"))
    site.routes[f"{START}download"] = Route(200, b"\x89PNG", {"Content-Type": "image/png"})
    with _connector() as connector:
        changes = connector.list_changes(None)
        ref = next(r for r in changes.changed if r.uri.endswith("download"))
        assert connector.fetch(ref) is None


def test_images_and_stylesheets_are_not_requested(site):
    site.page(
        START,
        '<link rel="stylesheet" href="/handbook/site.css"><p>x</p><img src="/handbook/logo.png">'
        '<script src="/handbook/app"></script>',
    )
    with _connector() as connector:
        connector.list_changes(None)
    assert site.page_requests() == [START]


def test_scripts_are_dropped(site):
    site.page(START, "<script>alert('x')</script><p>Annual leave is 20 days.</p>")
    with _connector() as connector:
        (doc,) = _docs(connector, connector.list_changes(None)).values()
    assert "Annual leave is 20 days." in doc.body
    assert "alert" not in doc.body


# --- bounds ------------------------------------------------------------------------------


def test_depth_limit(site):
    site.page(START, _html("a"))
    site.page(f"{START}a", _html("b"))
    site.page(f"{START}b", _html())
    with _connector(max_depth=1) as connector:
        connector.list_changes(None)
    assert site.page_requests() == [START, f"{START}a"]


def test_page_budget(site):
    site.page(START, _html(*[f"p{i}" for i in range(10)]))
    for i in range(10):
        site.page(f"{START}p{i}", _html())
    with _connector(max_pages=3) as connector:
        changes = connector.list_changes(None)
    assert len(site.page_requests()) == 3
    assert changes.complete is False


def test_no_new_robots_txt_after_the_budget(site):
    other = "https://kb.example.com"
    site.page(START, _html(f"{other}/kb/a"))
    with _connector(max_pages=1, allowed_prefixes=[START, f"{other}/kb/"]) as connector:
        connector.list_changes(None)
    assert f"{other}/robots.txt" not in [u for u, _, _ in site.requests]


def test_a_huge_crawl_delay_does_not_hold_the_run(site):
    site.robots("User-agent: *\nCrawl-delay: 86400\n")
    site.page(START, _html("a"))
    site.page(f"{START}a", _html())
    with _connector(max_run_minutes=5) as connector:
        changes = connector.list_changes(None)
    assert site.page_requests() == [START]
    assert site.now == 0  # never slept
    assert changes.complete is False


def test_run_time_limit(site):
    site.page(START, _html(*[f"p{i}" for i in range(200)]))
    for i in range(200):
        site.page(f"{START}p{i}", _html())
    with _connector(max_run_minutes=1, delay_seconds=1) as connector:
        connector.list_changes(None)
    assert len(site.page_requests()) <= 61
    assert site.now <= 60


def test_a_start_url_redirecting_out_of_scope_fails_the_run(site):
    site.redirect(START, "https://other.example.com/")
    with _connector() as connector, pytest.raises(WebCrawlError, match="redirects outside"):
        connector.list_changes(None)


def test_an_unreachable_start_url_fails_the_run(site):
    site.routes[START] = Route(error=httpx.ReadTimeout)
    with _connector() as connector, pytest.raises(WebCrawlError, match="timed out"):
        connector.list_changes(None)


def test_a_gone_start_url_fails_the_run(site):
    with _connector() as connector, pytest.raises(WebCrawlError, match="gone"):
        connector.list_changes(None)


def test_an_oversized_page_is_a_failure(site):
    site.page(START, _html("big"))
    site.page(f"{START}big", "<p>" + "x" * 5000 + "</p>")
    with _connector(max_page_bytes=2048) as connector:
        changes = connector.list_changes(None)
        ref = next(r for r in changes.changed if r.uri.endswith("big"))
        with pytest.raises(WebFetchError, match="too large"):
            connector.fetch(ref)


# --- the cursor ---------------------------------------------------------------------------


def test_cursor_round_trip_and_corruption():
    cursor = encode_cursor("d", [f"{PREFIX}{START}"])
    assert decode_cursor(cursor).pages == [f"{PREFIX}{START}"]
    for bad in (None, "", "web1:!!!", "web1:" + "A" * 10, "other:x", "c1"):
        assert decode_cursor(bad) is None


def test_an_unchanged_site_reports_no_changes(site):
    site.page(START, _html("a"))
    site.page(f"{START}a", _html())
    with _connector() as connector:
        first = connector.list_changes(None)
        again = connector.list_changes(first.cursor)
    assert again.changed == [] and again.deleted == []
    assert again.cursor == first.cursor


def test_a_changed_page_re_ingests(site):
    site.page(START, _html("a"))
    site.page(f"{START}a", _html(body="old"))
    with _connector() as connector:
        first = connector.list_changes(None)
        site.page(f"{START}a", _html(body="new"))
        again = connector.list_changes(first.cursor)
    assert sorted(_uris(again)) == [f"{PREFIX}{START}", f"{PREFIX}{START}a"]
    assert again.cursor != first.cursor


def test_a_corrupt_cursor_means_a_full_run(site):
    site.page(START, _html())
    with _connector() as connector:
        changes = connector.list_changes("web1:not-a-cursor")
    assert _uris(changes) == [f"{PREFIX}{START}"]
    assert changes.deleted == []


# --- deletions ----------------------------------------------------------------------------


def _two_runs(site, mutate, **options):
    with _connector(**options) as connector:
        first = connector.list_changes(None)
        mutate()
        site.requests.clear()
        return first, connector.list_changes(first.cursor)


def test_a_removed_page_is_reported_deleted(site):
    site.page(START, _html("a"))
    site.page(f"{START}a", _html())
    _, second = _two_runs(site, lambda: site.routes.pop(f"{START}a"))
    assert second.deleted == [f"{PREFIX}{START}a"]


def test_a_failing_page_is_kept(site):
    site.page(START, _html("a"))
    site.page(f"{START}a", _html())
    _, second = _two_runs(site, lambda: site.status(f"{START}a", 500))
    assert second.deleted == []
    (failed,) = [r for r in second.changed if "error" in r.hint]
    assert failed.uri == f"{PREFIX}{START}a"
    assert "500" in failed.hint["error"]


def test_an_unlinked_page_is_kept(site):
    site.page(START, _html("a"))
    site.page(f"{START}a", _html())
    _, second = _two_runs(site, lambda: site.page(START, _html(body="no links now")))
    assert second.deleted == []
    assert f"{PREFIX}{START}a" in _uris(second)
    assert f"{START}a" in site.page_requests()


def test_a_page_past_the_budget_is_kept(site):
    site.page(START, _html("a", "b"))
    site.page(f"{START}a", _html())
    site.page(f"{START}b", _html())

    def shrink():
        site.page(START, _html("c", body="new links"))
        site.page(f"{START}c", _html())

    with _connector(max_pages=3) as connector:
        first = connector.list_changes(None)
        shrink()
        second = connector.list_changes(first.cursor)
    assert second.deleted == []
    pages = decode_cursor(second.cursor).pages
    assert f"{PREFIX}{START}b" in pages  # not checked this run, carried forward


def test_a_page_newly_disallowed_is_withdrawn(site):
    site.page(START, _html("a"))
    site.page(f"{START}a", _html())
    _, second = _two_runs(site, lambda: site.robots("User-agent: *\nDisallow: /handbook/a\n"))
    assert second.deleted == [f"{PREFIX}{START}a"]
    assert f"{START}a" not in site.page_requests()


@pytest.mark.parametrize(
    "mutate",
    [
        lambda s: s.page(f"{START}a", _html(), **{"X-Robots-Tag": "noindex"}),
        lambda s: s.redirect(f"{START}a", f"{START}b", status=308),
        lambda s: s.status(f"{START}a", 410),
        lambda s: s.page(f"{START}a", _html(head=f'<link rel="canonical" href="{START}">')),
        lambda s: s.routes.__setitem__(
            f"{START}a", Route(200, b"PK", {"Content-Type": "application/zip"})
        ),
    ],
)
def test_definite_answers_withdraw_a_remembered_page(site, mutate):
    site.page(START, _html("a"))
    site.page(f"{START}a", _html())
    site.page(f"{START}b", _html())
    _, second = _two_runs(site, lambda: mutate(site))
    assert second.deleted == [f"{PREFIX}{START}a"]


def test_a_temporary_redirect_is_kept(site):
    site.page(START, _html("a"))
    site.page(f"{START}a", _html())
    site.page(f"{START}b", _html())
    _, second = _two_runs(site, lambda: site.redirect(f"{START}a", f"{START}b", status=302))
    assert second.deleted == []
    assert f"{PREFIX}{START}a" in decode_cursor(second.cursor).pages


# --- through the framework ----------------------------------------------------------------


def _cfg_source(**options):
    options.setdefault("start_urls", [START])
    extra = options.pop("_source", {})
    return IngestionSourceCfg.model_validate(
        {"name": "handbook", "connector": "web", "options": options, **extra}
    )


@pytest.mark.asyncio
async def test_a_deletion_is_tombstoned_with_audit_rows(site, world, quiet_cfg):
    site.page(START, _html("a"))
    site.page(f"{START}a", _html(body="a page"))
    source = _cfg_source()
    await sync.run_source(source, quiet_cfg, "default", actor=sync.SCHEDULER_ACTOR)
    parent = stable_entity_id("default", f"{PREFIX}{START}a")
    assert world.entities[parent]["tombstoned"] is False

    site.routes.pop(f"{START}a")
    summary = await sync.run_source(source, quiet_cfg, "default", actor=sync.SCHEDULER_ACTOR)
    assert summary.tombstoned >= 2  # the page and its chunk
    assert world.entities[parent]["tombstoned"] is True
    rows = [r for r in world.audit if r["action"] == "entity.tombstone"]
    assert rows and {r["reason"] for r in rows} == {"source_deleted"}
    assert {r["principal"] for r in rows} == {"opencg-scheduler"}


@pytest.mark.asyncio
async def test_a_failing_page_holds_the_cursor(site, world, quiet_cfg):
    site.page(START, _html("a"))
    site.page(f"{START}a", _html())
    source = _cfg_source()
    await sync.run_source(source, quiet_cfg, "default", actor=sync.SCHEDULER_ACTOR)
    cursor = world.states[("default", "handbook")].cursor
    site.status(f"{START}a", 503)
    site.page(START, _html("a", body="changed"))
    before = _sample(
        "opencg_ingestion_skipped_total", {"connector": "web", "reason": "fetch_error"}
    )
    await sync.run_source(source, quiet_cfg, "default", actor=sync.SCHEDULER_ACTOR)
    assert world.states[("default", "handbook")].cursor == cursor
    after = _sample("opencg_ingestion_skipped_total", {"connector": "web", "reason": "fetch_error"})
    assert after == before + 1
    assert world.entities[stable_entity_id("default", f"{PREFIX}{START}a")]["tombstoned"] is False


@pytest.mark.asyncio
async def test_an_unchanged_site_ingests_nothing(site, world, quiet_cfg):
    site.page(START, _html())
    source = _cfg_source()
    await sync.run_source(source, quiet_cfg, "default", actor=sync.SCHEDULER_ACTOR)
    opens = world.vector_opens
    summary = await sync.run_source(source, quiet_cfg, "default", actor=sync.SCHEDULER_ACTOR)
    assert summary.unchanged is True
    assert world.vector_opens == opens


@pytest.mark.asyncio
async def test_a_binary_is_counted_as_unsupported(site, world, quiet_cfg):
    site.page(START, _html("download"))
    site.routes[f"{START}download"] = Route(200, b"\x89PNG", {"Content-Type": "image/png"})
    labels = {"connector": "web", "reason": "unsupported"}
    before = _sample("opencg_ingestion_skipped_total", labels)
    await sync.run_source(_cfg_source(), quiet_cfg, "default", actor=sync.SCHEDULER_ACTOR)
    assert _sample("opencg_ingestion_skipped_total", labels) == before + 1


@pytest.mark.asyncio
async def test_a_host_maps_to_a_classification(site, world, quiet_cfg):
    other = "https://hr.intranet.example.com"
    site.page(START, _html(f"{other}/hr/"))
    site.page(f"{other}/hr/", _html(body="hr page"))
    source = _cfg_source(
        allowed_prefixes=[START, f"{other}/hr/"],
        _source={"classification_map": {"hr.intranet.example.com": "confidential:hr"}},
    )
    labels = {"connector": "web", "reason": "unmapped_classification"}
    before = _sample("opencg_ingestion_skipped_total", labels)
    await sync.run_source(source, quiet_cfg, "default", actor=sync.SCHEDULER_ACTOR)
    hr = world.entities[stable_entity_id("default", f"{PREFIX}{other}/hr/")]
    assert hr["classification"] == "confidential:hr"
    chunks = [e for e in world.entities.values() if e.get("parent_entity_id") == hr["entity_id"]]
    assert chunks and {c["classification"] for c in chunks} == {"confidential:hr"}
    assert stable_entity_id("default", f"{PREFIX}{START}") not in world.entities
    assert _sample("opencg_ingestion_skipped_total", labels) == before + 1


@pytest.mark.asyncio
async def test_a_failed_runs_error_hides_the_host(site, world, quiet_cfg):
    start = "https://Intranet.Example.com/handbook/"
    site.routes["https://intranet.example.com/handbook/"] = Route(error=httpx.ConnectTimeout)
    source = _cfg_source(start_urls=[start])
    with pytest.raises(sync.SourceRunError) as excinfo:
        await sync.run_source(source, quiet_cfg, "default", actor=sync.SCHEDULER_ACTOR)
    state = world.states[("default", "handbook")]
    assert state.last_status == "failed"
    for text in (state.last_error, str(excinfo.value)):
        assert "intranet.example.com" not in text.lower()
        assert "<options.start_urls>" in text


def test_redaction_covers_hosts_as_written_and_normalised():
    strings = WebConnector.sensitive_strings(
        _source(
            start_urls=["https://Intranet.Example.com/handbook/"],
            allow_private_hosts=["Wiki.Corp.Example"],
        )
    )
    for value in (
        "https://Intranet.Example.com/handbook/",
        "https://intranet.example.com/handbook/",
        "Intranet.Example.com",
        "intranet.example.com",
        "Wiki.Corp.Example",
        "wiki.corp.example",
    ):
        assert value in strings


def _sample(name: str, labels: dict[str, str]) -> float:
    return metrics.REGISTRY.get_sample_value(name, labels) or 0.0


def test_alias_is_not_ingested_when_noindex_or_gone_canonical_was_visited_first(site):
    site.page(
        "https://docs.example.com/guide/",
        '<a href="/guide/real">real</a><a href="/guide/gone">gone</a>'
        '<a href="/guide/alias-noindex">a1</a><a href="/guide/alias-gone">a2</a>'
        "<p>Index page</p>",
    )
    site.page(
        "https://docs.example.com/guide/real",
        '<meta name="robots" content="noindex"><p>Secret real page</p>',
    )
    site.status("https://docs.example.com/guide/gone", 404)
    site.page(
        "https://docs.example.com/guide/alias-noindex",
        '<link rel="canonical" href="/guide/real"><p>Alias of noindex</p>',
    )
    site.page(
        "https://docs.example.com/guide/alias-gone",
        '<link rel="canonical" href="/guide/gone"><p>Alias of gone</p>',
    )
    connector = _connector(start_urls=["https://docs.example.com/guide/"])
    change = connector.list_changes(None)
    assert _uris(change) == ["web://handbook/https://docs.example.com/guide/"]


def test_uncrawlable_binary_canonical_falls_back_to_page_url(site):
    site.page(
        "https://docs.example.com/guide/page",
        '<link rel="canonical" href="/guide/manual.pdf"><p>HTML summary</p>',
    )
    connector = _connector(start_urls=["https://docs.example.com/guide/page"])
    change = connector.list_changes(None)
    assert _uris(change) == ["web://handbook/https://docs.example.com/guide/page"]


def test_empty_noindex_page_still_follows_links(site):
    site.page(
        "https://docs.example.com/guide/",
        '<a href="/guide/child"><img src="/icon.png"></a>',
        **{"X-Robots-Tag": "noindex"},
    )
    site.page("https://docs.example.com/guide/child", "<p>Child doc</p>")
    connector = _connector(start_urls=["https://docs.example.com/guide/"])
    change = connector.list_changes(None)
    assert _uris(change) == ["web://handbook/https://docs.example.com/guide/child"]


def test_allow_private_hosts_normalises_ipv6_literals_and_rejects_bad_ones():
    from opencg_ingestion.connectors.web import WebOptions
    from pydantic import ValidationError

    opts = WebOptions(
        start_urls=["https://docs.example.com/"],
        allow_private_hosts=["[FD00::0001]"],
    )
    assert opts.allow_private_hosts == ["fd00::1"]
    for bad in ("[::1]:8080", "[not-an-ip]", "[127.0.0.1]", "[::1"):
        with pytest.raises(ValidationError):
            WebOptions(start_urls=["https://docs.example.com/"], allow_private_hosts=[bad])


def test_encoded_dot_segments_cannot_escape_allowed_prefix(site):
    site.page(
        START,
        '<a href="/handbook/%2e%2e/admin">a</a>'
        '<a href="/handbook/..%2fadmin">b</a>'
        '<a href="/handbook/..%5cadmin">c</a>'
        "<p>Handbook index</p>",
    )
    site.page(f"{HOST}/admin", "<p>Secret admin</p>")
    with _connector() as connector:
        changes = connector.list_changes(None)
    assert _uris(changes) == [f"web://handbook/{START}"]
    assert all("admin" not in u for u, _, _ in site.requests)


def test_robots_txt_redirect_outside_scope_marks_origin_unavailable(site):
    site.redirect(f"{HOST}/robots.txt", f"{HOST}/admin/secret", status=302)
    site.page(f"{HOST}/admin/secret", "User-agent: *\nAllow: /\n")
    site.page(START, "<p>Handbook</p>")
    with _connector() as connector, pytest.raises(WebCrawlError, match="robots.txt"):
        connector.list_changes(None)
    assert f"{HOST}/admin/secret" not in [u for u, _, _ in site.requests]


def test_robots_txt_redirect_to_another_host_marks_origin_unavailable(site):
    other = "https://evil.example.com"
    site.redirect(f"{HOST}/robots.txt", f"{other}/robots.txt", status=302)
    site.robots("User-agent: *\nAllow: /\n", host=other)
    site.page(START, "<p>Handbook</p>")
    with _connector() as connector, pytest.raises(WebCrawlError, match="robots.txt"):
        connector.list_changes(None)
    assert f"{other}/robots.txt" not in [u for u, _, _ in site.requests]


def test_robots_txt_redirect_within_allowed_prefix_is_followed(site):
    site.redirect(f"{HOST}/robots.txt", f"{START}robots.txt", status=302)
    site.routes[f"{START}robots.txt"] = Route(
        200,
        b"User-agent: *\nDisallow: /handbook/private/\n",
        {"Content-Type": "text/plain"},
    )
    site.page(START, _html("private/a", "public"))
    site.page(f"{START}private/a", "<p>Private</p>")
    site.page(f"{START}public", "<p>Public</p>")
    with _connector() as connector:
        changes = connector.list_changes(None)
    assert _uris(changes) == [f"web://handbook/{START}", f"web://handbook/{START}public"]


def test_canonical_after_page_budget_does_not_fetch_other_origin_robots_txt(site):
    other = "https://kb.example.com"
    site.page(START, _html(head=f'<link rel="canonical" href="{other}/kb/a">', body="index"))
    with _connector(max_pages=1, allowed_prefixes=[START, f"{other}/kb/"]) as connector:
        changes = connector.list_changes(None)
    assert f"{other}/robots.txt" not in [u for u, _, _ in site.requests]
    assert changes.changed == []
    assert changes.complete is False


def test_canonical_after_page_budget_with_cached_disallowing_robots_keeps_page(site):
    site.robots("User-agent: *\nDisallow: /handbook/blocked\n")
    site.page(
        START,
        _html(head=f'<link rel="canonical" href="{START}blocked">', body="index"),
    )
    with _connector(max_pages=1) as connector:
        changes = connector.list_changes(None)
    assert _uris(changes) == [f"web://handbook/{START}"]
    assert changes.complete is True


def test_self_redirect_start_url_fails_crawl(site):
    site.redirect(START, START, status=301)
    with _connector() as connector, pytest.raises(WebCrawlError, match="no start URL"):
        connector.list_changes(None)


def test_robots_txt_redirect_chain_shares_one_timeout_deadline(site):
    def slow_redirect() -> Route:
        site.now += 11.0
        return Route(302, b"", {"Location": f"{START}robots1.txt"})

    site.routes[f"{HOST}/robots.txt"] = slow_redirect
    site.routes[f"{START}robots1.txt"] = Route(
        200, b"User-agent: *\nAllow: /\n", {"Content-Type": "text/plain"}
    )
    site.page(START, "<p>Handbook</p>")
    with (
        _connector(timeout_seconds=10.0) as connector,
        pytest.raises(WebCrawlError, match="robots.txt"),
    ):
        connector.list_changes(None)
    assert f"{START}robots1.txt" not in [u for u, _, _ in site.requests]


def test_canonical_after_page_budget_with_cached_allowing_robots_does_not_tombstone_remembered(
    site,
):
    site.robots("User-agent: *\nAllow: /\n")
    site.page(START, "<p>Initial handbook page</p>")
    with _connector(max_pages=2) as connector:
        first = connector.list_changes(None)
    assert _uris(first) == [f"web://handbook/{START}"]
    assert first.complete is True
    assert first.cursor is not None

    site.page(
        START,
        _html(head=f'<link rel="canonical" href="{START}target">', body="index"),
    )
    site.page(f"{START}target", "<p>Canonical target</p>")
    with _connector(max_pages=1) as connector:
        second = connector.list_changes(first.cursor)
    assert second.complete is False
    assert second.changed == []
    assert second.deleted == []
    assert f"{PREFIX}{START}" in decode_cursor(second.cursor).pages
    assert f"{START}target" not in [u for u, _, _ in site.requests]


def test_allow_private_hosts_bracketed_ipv6_matches_uncompressed_host_and_redacts_errors(site):
    from opencg_ingestion.sources import redact

    v6_host = "https://[FD00::0001]"
    v6_start = f"{v6_host}/handbook/"
    site.robots("User-agent: *\nAllow: /\n", host="https://[fd00::0001]")
    site.page("https://[fd00::0001]/handbook/", "<p>Private IPv6 handbook</p>")

    with _connector(
        start_urls=[v6_start],
        allowed_prefixes=[v6_start],
        allow_private_hosts=["[FD00::0001]"],
    ) as connector:
        changes = connector.list_changes(None)
    assert _uris(changes) == ["web://handbook/https://[fd00::0001]/handbook/"]

    src = _source(allow_private_hosts=["[FD00::0001]"])
    strings = WebConnector.sensitive_strings(src)
    assert "fd00::1" in strings
    assert "fd00::0001" in strings
    redacted = redact("host fd00::0001 resolves to a private address", strings)
    assert "fd00::0001" not in redacted
