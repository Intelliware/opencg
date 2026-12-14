"""Declared document link parsing (add-document-links, design D2)."""

from __future__ import annotations

import pytest
from opencg_ingestion.document_links import (
    MAX_MARKDOWN_LINKS,
    MAX_PER_KEY,
    DeclaredLink,
    declared_links,
    link_id,
    resolve_markdown_target,
)

KEYS = {"refers_to": "refers_to", "related": "related_to"}
URI = "git://handbook/docs/guides/a.md"


def parse(text: str, *, source_uri: str = URI, keys=KEYS, markdown: bool = True):
    return [
        (link.link_type, link.target_kind, link.target_ref, link.declared_in)
        for link in declared_links(
            text, source_uri=source_uri, front_matter_keys=keys, markdown_links=markdown
        )
    ]


def test_front_matter_keys():
    text = (
        "---\nrefers_to: heloc-parameters\n"
        'related: [heloc-faq, "", ~, heloc-parameters, null, [x]]\n---\n# T\n'
    )
    assert parse(text) == [
        ("refers_to", "doc_id", "heloc-parameters", "front_matter:refers_to"),
        ("related_to", "doc_id", "heloc-faq", "front_matter:related"),
        ("related_to", "doc_id", "heloc-parameters", "front_matter:related"),
    ]


def test_front_matter_items_with_control_characters_or_too_long_are_skipped():
    text = f'---\nrefers_to: ["a\\0b", "{"x" * 201}", "  ok  "]\n---\n'
    assert parse(text) == [("refers_to", "doc_id", "ok", "front_matter:refers_to")]


def test_front_matter_keeps_the_first_hundred_valid_items():
    refs = ", ".join(f"d{i}" for i in range(MAX_PER_KEY + 20))
    links = parse(f"---\nrelated: ['', {refs}]\n---\n")
    assert len(links) == MAX_PER_KEY
    assert links[0][2] == "d0" and links[-1][2] == f"d{MAX_PER_KEY - 1}"


def test_configured_keys_only():
    text = "---\nrefers_to: a\npolicies: [p1]\nsupersedes: [old]\n---\n"
    assert parse(text) == [("refers_to", "doc_id", "a", "front_matter:refers_to")]
    extra = {**KEYS, "policies": "refers_to"}
    assert ("refers_to", "doc_id", "p1", "front_matter:policies") in parse(text, keys=extra)


def test_self_and_duplicate_declarations():
    text = "---\nid: a\nrelated: [a, b, b]\n---\n"
    assert parse(text) == [("related_to", "doc_id", "b", "front_matter:related")]


def test_same_target_from_two_keys_keeps_the_first_declared_in():
    keys = {"refers_to": "refers_to", "policies": "refers_to"}
    text = "---\nrefers_to: p\npolicies: [p]\n---\n"
    assert parse(text, keys=keys) == [("refers_to", "doc_id", "p", "front_matter:refers_to")]


def test_markdown_links_that_are_skipped():
    text = "\n".join(
        [
            "![chart](img.png)",
            "[site](https://example.com/x.md)",
            "[mail](mailto:a@b.c)",
            "[proto](//cdn.example.com/x.md)",
            "[top](#purpose)",
            "[root](/b.md)",
            "[escape](../../../c.md)",
            "[empty]()",
            "[query](?x=1)",
            "`[code span](d.md)`",
            "```",
            "[code](d.md)",
            "```",
        ]
    )
    assert parse(text) == []


def test_markdown_link_resolution():
    text = 'See [b](../b%20file.md?x=1#part) and [c](<./c d.md>) and [t](t.md "The T page").'
    assert parse(text) == [
        ("links_to", "uri", "git://handbook/docs/b file.md", "markdown"),
        ("links_to", "uri", "git://handbook/docs/guides/c d.md", "markdown"),
        ("links_to", "uri", "git://handbook/docs/guides/t.md", "markdown"),
    ]


def test_markdown_link_title_and_encoded_nul():
    links = parse('[b](b.md "The B page") and [c](c%00.md)', source_uri="git://handbook/docs/a.md")
    assert links == [("links_to", "uri", "git://handbook/docs/b.md", "markdown")]


def test_markdown_links_ignore_front_matter_and_self():
    text = "---\ntitle: '[x](x.md)'\n---\n[self](a.md) [other](other.md)\n"
    assert parse(text) == [("links_to", "uri", "git://handbook/docs/guides/other.md", "markdown")]


def test_markdown_links_after_invalid_front_matter_skip_the_block():
    text = "---\nbad: [unclosed\nsee: [x](x.md)\n---\n[y](y.md)\n"
    assert parse(text) == [("links_to", "uri", "git://handbook/docs/guides/y.md", "markdown")]


def test_markdown_links_switch_off():
    assert parse("[b](b.md)", markdown=False) == []


def test_markdown_link_cap():
    text = " ".join(f"[l](l{i}.md)" for i in range(MAX_MARKDOWN_LINKS + 5))
    assert len(parse(text)) == MAX_MARKDOWN_LINKS


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("b.md", "git://handbook/docs/guides/b.md"),
        ("../../c.md", "git://handbook/c.md"),
        ("../../../c.md", None),
        ("../../..", None),
        ("../..", None),
        ("x" * 2000 + ".md", None),
        ("a\tb.md", None),
        ("a%09b.md", None),
        ("a%20b.md", "git://handbook/docs/guides/a b.md"),
        ("%2Fb.md", None),
    ],
)
def test_resolve_markdown_target(target, expected):
    assert resolve_markdown_target(target, URI) == expected


def test_non_git_sources_have_no_markdown_links():
    assert resolve_markdown_target("b.md", "file:///tmp/a.md") is None


def test_link_id_is_stable_per_declaration():
    a = DeclaredLink("refers_to", "doc_id", "x", "front_matter:refers_to")
    b = DeclaredLink("refers_to", "doc_id", "x", "front_matter:policies")
    assert link_id("t", "e1", a) == link_id("t", "e1", b)
    assert link_id("t", "e1", a) != link_id("t", "e2", a)
    assert link_id("t", "e1", a) != link_id("u", "e1", a)
