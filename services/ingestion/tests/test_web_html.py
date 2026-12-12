"""Page text, links, canonical URLs and robots directives (`opencg_ingestion.web_html`)."""

from __future__ import annotations

import pytest
from opencg_ingestion.chunking import chunk_text
from opencg_ingestion.web_html import (
    Unsupported,
    decode,
    header_charset,
    normalise_url,
    parse_page,
    robots_directives,
)

URL = "https://docs.example.com/handbook/leave"


def page(html: str, url: str = URL, charset: str | None = "utf-8"):
    return parse_page(html.encode("utf-8"), url=url, media_type="text/html", charset=charset)


# --- URLs ------------------------------------------------------------------------


def test_equivalent_spellings_normalise_to_one_url():
    assert normalise_url("HTTPS://Docs.Example.com:443/handbook/./a#top") == (
        "https://docs.example.com/handbook/a"
    )
    assert (
        normalise_url("https://docs.example.com/handbook/a")
        == "https://docs.example.com/handbook/a"
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("http://docs.example.com:80", "http://docs.example.com/"),
        ("https://docs.example.com:8443/a", "https://docs.example.com:8443/a"),
        ("https://docs.example.com/a/b/../c/", "https://docs.example.com/a/c/"),
        ("https://docs.example.com/a?", "https://docs.example.com/a"),
        ("https://docs.example.com/a?b=1&a=2", "https://docs.example.com/a?b=1&a=2"),
        ("https://docs.example.com/a%2Fb", "https://docs.example.com/a%2Fb"),
        ("https://docs.example.com/a b", "https://docs.example.com/a%20b"),
        ("https://bücher.example/", "https://xn--bcher-kva.example/"),
        ("https://[2001:db8::1]:443/x", "https://[2001:db8::1]/x"),
    ],
)
def test_normalisation_rules(raw, expected):
    assert normalise_url(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "mailto:hr@example.com",
        "javascript:alert(1)",
        "ftp://docs.example.com/",
        "https://user:<PASSWORD>@docs.example.com/",
        "https:///nohost",
        "https://docs.example.com:99999/",
    ],
)
def test_unusable_urls(raw):
    assert normalise_url(raw) is None


def test_relative_resolution():
    assert normalise_url("../policies/", URL) == "https://docs.example.com/policies/"
    assert normalise_url("#section", URL) == URL


# --- robots directives --------------------------------------------------------


def test_x_robots_tag_targeting():
    assert robots_directives(["noindex"]) == {"noindex"}
    assert robots_directives(["otherbot: noindex"]) == set()
    assert robots_directives(["opencg-web-indexer: nofollow"]) == {"nofollow"}
    assert robots_directives(["NoIndex", "nofollow"]) == {"noindex", "nofollow"}
    assert robots_directives(["none"]) >= {"noindex", "nofollow"}
    assert robots_directives(["unavailable_after: 25 Jun 2030 15:00:00 PST"]) == {
        "unavailable_after: 25 jun 2030 15:00:00 pst"
    }


def test_meta_robots_directives():
    parsed = page(
        '<head><meta name="robots" content="noindex"><meta name="googlebot" content="nofollow">'
        '<meta name="opencg-web-indexer" content="nofollow"></head><body><p>x</p></body>'
    )
    assert parsed.directives == {"noindex", "nofollow"}
    assert page('<meta name="ROBOTS" content="None"><p>x</p>').directives >= {"noindex", "nofollow"}


# --- text and title -----------------------------------------------------------


def test_scripts_are_dropped():
    parsed = page(
        "<html><head><style>p{color:red}</style></head><body>"
        "<script>alert('x')</script><noscript>enable js</noscript>"
        "<p>Annual leave is 20 days.</p><svg><text>chart</text></svg>"
        "<iframe src='/x'>frame</iframe></body></html>"
    )
    assert "Annual leave is 20 days." in parsed.text
    for gone in ("alert", "color:red", "enable js", "chart", "frame"):
        assert gone not in parsed.text


def test_headings_become_heading_paths():
    parsed = page("<h1>Leave</h1><h2>Annual</h2><p>20 days</p>")
    assert parsed.text == "# Leave\n## Annual\n20 days"
    chunks = chunk_text(parsed.text, headings=True)
    holding = next(c for c in chunks if "20 days" in c.text)
    assert holding.metadata["heading_path"] == "Leave > Annual"


def test_heading_paths_on_a_long_page():
    filler = "<p>" + "word " * 398 + "</p>"
    parsed = page(f"<h1>Leave</h1>{filler}{filler}<h2>Sick</h2><p>10 days sick leave</p>{filler}")
    chunks = chunk_text(parsed.text, headings=True)
    holding = next(c for c in chunks if c.text.startswith("## Sick"))
    assert holding.metadata["heading_path"] == "Leave > Sick"


def test_blocks_lists_and_tables():
    parsed = page(
        "<p>One\n  two</p><ul><li>first</li><li>second</li></ul>"
        "<table><tr><th>Type</th><th>Days</th></tr><tr><td>Annual</td><td>20</td></tr></table>"
        "<p>line<br>break</p><pre>  keep\n    this</pre>"
    )
    assert parsed.text.split("\n\n") == [
        "One two",
        "- first",
        "- second",
        "Type | Days",
        "Annual | 20",
        "line\nbreak",
        "  keep\n    this",
    ]


def test_a_hash_at_line_start_is_not_a_heading():
    assert page("<p># of staff: 12</p>").text == "\\# of staff: 12"


def test_character_references_are_decoded():
    assert page("<p>Fish &amp; chips &eacute;</p>").text == "Fish & chips é"


def test_title_fallbacks():
    assert page("<title> Leave  policy </title><h1>Other</h1><p>x</p>").title == "Leave policy"
    assert page("<h1>Leave policy</h1><p>x</p>").title == "Leave policy"
    assert page("<p>x</p>").title == "/handbook/leave"
    assert len(page(f"<title>{'t' * 900}</title><p>x</p>").title) == 500


# --- links, base and canonical --------------------------------------------------


def test_links_resolved_nofollow_dropped_and_resources_ignored():
    parsed = page(
        '<a href="annual">a</a><a href="/handbook/sick#x">s</a>'
        '<a href="/handbook/secret" rel="nofollow noopener">n</a>'
        '<a href="mailto:x@example.com">m</a><img src="/handbook/logo.png">'
        '<link rel="stylesheet" href="/handbook/site.css"><a href="annual">dup</a>'
    )
    assert parsed.links == [
        "https://docs.example.com/handbook/annual",
        "https://docs.example.com/handbook/sick",
    ]


def test_base_href_applies_to_links_and_canonical():
    parsed = page(
        '<head><base href="/other/"><link rel="canonical" href="leave"></head>'
        '<body><a href="a">a</a><p>x</p></body>'
    )
    assert parsed.links == ["https://docs.example.com/other/a"]
    assert parsed.canonical == "https://docs.example.com/other/leave"


def test_first_canonical_wins():
    parsed = page(
        '<link rel="canonical" href="https://docs.example.com/handbook/leave">'
        '<link rel="canonical" href="https://docs.example.com/x"><p>x</p>'
    )
    assert parsed.canonical == "https://docs.example.com/handbook/leave"


# --- rejection and decoding ----------------------------------------------------


def test_empty_text_is_unsupported():
    with pytest.raises(Unsupported):
        page("<script>only()</script>")


def test_nul_is_unsupported():
    with pytest.raises(Unsupported):
        parse_page(b"<p>a\x00b</p>", url=URL, media_type="text/html", charset="utf-8")


def test_oversized_text_is_unsupported():
    with pytest.raises(Unsupported):
        page("<p>" + "x" * 1_000_001 + "</p>")


def test_plain_text_pages():
    parsed = parse_page(
        b"# not a heading\r\nline two", url=URL, media_type="text/plain", charset=None
    )
    assert parsed.headings is False
    assert parsed.text == "# not a heading\nline two"
    assert parsed.links == []


def test_charsets():
    assert header_charset("text/html; charset=ISO-8859-1") == "ISO-8859-1"
    assert header_charset("text/html") is None
    latin = "<p>café</p>".encode("latin-1")
    assert decode(latin, "iso-8859-1", sniff_meta=True) == "<p>café</p>"
    sniffed = b'<meta charset="windows-1252"><p>caf\xe9</p>'
    assert "café" in decode(sniffed, None, sniff_meta=True)
    assert decode("café".encode(), "no-such-codec", sniff_meta=True) == "café"
    assert decode(b"\xef\xbb\xbfhi", None, sniff_meta=True) == "hi"
    assert decode(b"\xff\xfeh\x00i\x00", None, sniff_meta=True) == "hi"


def test_embed_void_element_does_not_drop_following_content():
    parsed = page('<p>Before</p><embed src="chart.swf"><p>After <a href="/next">next</a></p>')
    assert "Before" in parsed.text
    assert "After next" in parsed.text
    assert parsed.links == ["https://docs.example.com/next"]


def test_self_closing_xhtml_tags_do_not_corrupt_state():
    parsed = parse_page(
        b"<html xmlns='http://www.w3.org/1999/xhtml'><head><title/></head>"
        b"<body><h1/><pre/><p>Hello world</p></body></html>",
        url=URL,
        media_type="application/xhtml+xml",
        charset="utf-8",
    )
    assert parsed.text == "Hello world"
    assert not parsed.text.startswith("#")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://docs.example.com/handbook/%2e%2e/admin", "https://docs.example.com/admin"),
        ("https://docs.example.com/handbook/%2E%2E/admin", "https://docs.example.com/admin"),
        ("https://docs.example.com/handbook/..%2fadmin", "https://docs.example.com/admin"),
        ("https://docs.example.com/handbook/%2e%2e%2fadmin", "https://docs.example.com/admin"),
        ("https://docs.example.com/handbook/..%5cadmin", "https://docs.example.com/admin"),
        ("https://docs.example.com/handbook/..\\admin", "https://docs.example.com/admin"),
        (
            "https://docs.example.com/handbook/sub%2f..%2f..%2fadmin",
            "https://docs.example.com/admin",
        ),
        ("https://docs.example.com/handbook/%2e/leave", "https://docs.example.com/handbook/leave"),
    ],
)
def test_encoded_dot_segments_collapse_before_scope_checks(raw, expected):
    assert normalise_url(raw) == expected
