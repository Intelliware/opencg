"""Entity descriptions and front matter (add-entity-descriptions, specs/ingestion)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from opencg_ingestion import describe as d
from opencg_ingestion.connectors.git import document_title
from opencg_ingestion.markdown import parse_front_matter

FIXTURES = Path(__file__).parent / "fixtures"
PROSE_90 = (
    "The wire repair desk fixes rejected payments the same business day and notes every repair."
)


def doc(text: str, path: str = "doc.md") -> d.DocumentFields:
    return d.document_fields(text, path)


# --- Precedence -------------------------------------------------------------


def test_front_matter_summary_wins_over_the_paragraph():
    text = (
        "---\ntitle: Whistleblower\n"
        'summary: "How employees report suspected wrongdoing in confidence."\n'
        'description: "Not this one."\n---\n'
        "# Whistleblower\n\n" + PROSE_90 + "\n"
    )
    fields = doc(text)
    assert fields.description == "How employees report suspected wrongdoing in confidence."
    assert fields.metadata["description_source"] == "front_matter"


def test_description_key_used_when_there_is_no_summary():
    fields = doc('---\ndescription: "Runbook for wire repairs."\n---\n# Wires\n')
    assert fields.description == "Runbook for wire repairs."
    assert fields.source == "front_matter"


def test_json_has_no_description_and_no_source():
    fields = doc('{"a": 1}', "config.json")
    assert fields.description is None
    assert "description_source" not in fields.metadata
    assert fields.metadata["description_derived"] is None


def test_html_has_no_description():
    assert (
        doc("<p>A long enough paragraph of HTML text to describe it.</p>", "a.html").source is None
    )


# --- First prose paragraph --------------------------------------------------


def test_label_block_skipped():
    text = (
        "# Sanctions Screening Tuning\n\n"
        "Owner: Head of Compliance Systems\nVersion: 3.1\n\n"
        "This document records the match-score thresholds of the screening engine.\n"
    )
    fields = doc(text)
    assert fields.description.startswith("This document records the match-score thresholds")
    assert fields.source == "first_paragraph"


def test_bold_label_lines_skipped():
    text = (
        "# Minutes\n\n**Date:** 10 September 2026. **Chair:** Independent director.\n\n" + PROSE_90
    )
    assert doc(text).description == PROSE_90


def test_short_and_structural_paragraphs_skipped():
    text = (
        "# Title\n\nDraft.\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n"
        "```python\nprint('a long line of code that is not prose at all')\n\nmore()\n```\n\n"
        + PROSE_90
        + "\n"
    )
    assert len(PROSE_90) == 90
    assert doc(text).description == PROSE_90


@pytest.mark.parametrize(
    "block",
    [
        "- a list item that is long enough to be a paragraph on its own",
        "1. a numbered item that is long enough to be a paragraph on its own",
        "> a quotation that is long enough to be a paragraph on its own here",
        "<div>an HTML block that is long enough to be a paragraph</div>",
        "    indented code that is long enough to be a paragraph on its own",
        "Setext heading that is long enough to be a paragraph\n=====",
    ],
)
def test_non_prose_blocks_skipped(block):
    assert doc(f"{block}\n\n{PROSE_90}\n").description == PROSE_90


def test_unparseable_front_matter_is_skipped_not_described():
    text = "---\nsummary: [unclosed\ntitle: : :\n---\n" + PROSE_90 + "\n"
    fields = doc(text)
    assert fields.description == PROSE_90
    assert fields.front_matter is None
    assert "front_matter" not in fields.metadata


def test_heading_lines_at_the_top_of_a_paragraph_are_dropped():
    assert doc("# Title\n" + PROSE_90).description == PROSE_90


def test_no_prose_gives_null():
    fields = doc("# Fees\n\n| a | b |\n|---|---|\n")
    assert fields.description is None
    assert "description_source" not in fields.metadata


# --- Code and configuration -------------------------------------------------


def test_python_module_docstring():
    fields = doc('"""Small code fixture for deterministic Graphifyy extraction."""\n', "a.py")
    assert fields.description == "Small code fixture for deterministic Graphifyy extraction."
    assert fields.metadata["description_source"] == "docstring"


def test_python_single_symbol_docstring():
    text = '    def f(x):\n        """Return x doubled."""\n        return 2 * x\n'
    assert d.describe(text, "a.py", front_matter=None) == ("Return x doubled.", "docstring")


def test_python_without_docstring_falls_back_to_the_comment():
    text = "#!/usr/bin/env python\n# Seeds the demo stack.\nimport os\n"
    assert d.describe(text, "a.py", front_matter=None) == ("Seeds the demo stack.", "comment")


def test_licence_header_skipped():
    text = (
        "/* Copyright 2026 Example Ltd.\n * Licensed under the Apache License 2.0\n */\n"
        "// Retries pipeline calls with backoff.\nexport const retry = 1;\n"
    )
    fields = doc(text, "retry.ts")
    assert fields.description == "Retries pipeline calls with backoff."
    assert fields.metadata["description_source"] == "comment"


def test_spdx_line_comment_skipped_with_nothing_after():
    text = "// SPDX-License-Identifier: MIT\nexport const x = 1;\n"
    assert d.describe(text, "x.ts", front_matter=None) == (None, None)


def test_yaml_leading_comment_after_document_marker():
    text = "---\n# Compose overlay for the demo stack.\nservices: {}\n"
    assert d.describe(text, "a.yaml", front_matter=None) == (
        "Compose overlay for the demo stack.",
        "comment",
    )


def test_code_without_comment_is_null():
    assert d.describe("export const x = 1;\n", "x.ts", front_matter=None) == (None, None)


# --- Plain text and the clip ------------------------------------------------


def test_inline_markdown_removed():
    text = "It applies the *AML Programme Summary* to [payment flows](flows.md)."
    assert d.plain(text) == "It applies the AML Programme Summary to payment flows."


def test_plain_keeps_code_spans_and_drops_images():
    text = "Use `__init__` with **care** ![logo](x.png) and ~~old~~ <https://x.org>."
    assert d.plain(text) == "Use __init__ with care and old https://x.org."


def test_clipped_at_a_sentence():
    first = "A" * 149 + "."  # sentence end at character 150
    second = " " + "b" * 128 + "."  # sentence end at character 280
    text = first + second + " " + "c" * 179
    assert len(text) == 460
    clipped = d.clip(text)
    assert clipped == text[:280]
    assert clipped.endswith(".")


def test_clipped_at_a_word_with_ellipsis_when_no_late_sentence_end():
    text = "Short. " + " ".join(["word"] * 100)
    clipped = d.clip(text)
    assert clipped.endswith("…")
    assert len(clipped) <= 300
    assert not clipped[:-1].endswith(" ")


def test_description_is_one_line_and_at_most_300():
    para = "First line of a long paragraph\nwhich continues here. " * 20
    fields = doc(para)
    assert "\n" not in fields.description
    assert len(fields.description) <= 300


# --- Front matter -----------------------------------------------------------


def test_corpus_front_matter():
    text = (
        '---\ndoc_type: policy\nversion: "2.0"\neffective: 2026-04-01\n'
        "related: [a, b]\n---\n# P\n"
    )
    assert doc(text).front_matter == {
        "doc_type": "policy",
        "version": "2.0",
        "effective": "2026-04-01",
        "related": ["a", "b"],
    }


def test_unknown_and_nested_keys_dropped():
    meta = {"audience": "staff", "approvals": {"cfo": "yes"}, "doc_type": "sop"}
    assert d.front_matter_fields(meta) == ({"doc_type": "sop"}, None)


def test_values_over_the_caps_dropped():
    meta = {
        "id": "x" * 201,
        "related": ["a"] * 51,
        "systems": ["a", ["nested"]],
        "policies": ["p" * 200],
    }
    assert d.front_matter_fields(meta)[0] == {"policies": ["p" * 200]}


def test_front_matter_size_cap_drops_keys_from_the_end():
    big = ["x" * 190] * 20  # about 3.9 KB per key
    meta = {"id": "doc-1", "related": big, "committees": big}
    fm, _ = d.front_matter_fields(meta)
    assert "committees" not in fm
    assert fm["id"] == "doc-1"
    assert len(json.dumps(fm, ensure_ascii=False).encode()) <= 4096


def test_classification_and_stored_keys_excluded():
    text = (
        "---\ntitle: T\nsummary: A summary that describes it.\ndescription: D\n"
        "owner: Chief Human Resources Officer\nclassification: confidential:hr\n"
        "doc_type: policy\n---\n# T\n"
    )
    fields = doc(text)
    assert fields.front_matter == {"doc_type": "policy"}
    assert fields.owner == "Chief Human Resources Officer"


def test_owner_rules():
    assert d.front_matter_fields({"owner": "  CFO  "})[1] == "CFO"
    assert d.front_matter_fields({"owner": "x" * 201})[1] is None
    assert d.front_matter_fields({"owner": ["a"]})[1] is None
    assert d.front_matter_fields(None) == (None, None)


def test_front_matter_only_parsed_for_prose_files():
    fields = doc("---\nsummary: not front matter in YAML\n---\nkey: 1\n", "a.yaml")
    assert fields.front_matter is None
    assert fields.source is None


# --- Chunks -----------------------------------------------------------------


def test_chunk_with_prose_describes_itself():
    chunk = "## Escalation\n\n" + PROSE_90
    assert d.chunk_fields(chunk, "runbook.md") == (PROSE_90, "first_paragraph")


def test_chunk_that_is_only_a_table_is_null():
    assert d.chunk_fields("## Fees\n\n| a | b |\n|---|---|\n", "fees.md") == (None, None)


def test_chunk_never_uses_front_matter():
    chunk = "---\nsummary: The document summary, not the chunk's.\n---\n# T\n\n" + PROSE_90
    assert d.chunk_fields(chunk, "a.md") == (PROSE_90, "first_paragraph")


# --- Errors never fail the ingest -------------------------------------------


def test_derivation_error_gives_null_and_a_warning(monkeypatch, caplog):
    def boom(*args, **kwargs):
        raise RuntimeError("bad rule")

    monkeypatch.setattr(d, "describe", boom)
    fields = d.document_fields("---\nowner: X\n---\n" + PROSE_90, "a.md", source_uri="git://r/a.md")
    assert fields.description is None
    assert fields.front_matter is None
    assert "front_matter" not in fields.metadata
    assert "git://r/a.md" in caplog.text
    assert d.chunk_fields("x", "a.md", source_uri="git://r/a.md#chunk=0") == (None, None)


# --- The shared front-matter parse ------------------------------------------


def test_parse_front_matter_and_title_share_one_parse():
    text = "---\r\ntitle: Real title\r\neffective: 2025-02-30\r\n---\r\n# Heading\r\n"
    assert parse_front_matter(text) == {"title": "Real title", "effective": "2025-02-30"}
    assert document_title(text, "fallback.md") == "Real title"
    assert parse_front_matter("no front matter") is None
    assert parse_front_matter("---\n- a list\n---\n") is None


# --- Real shapes ------------------------------------------------------------


def test_fixture_corpus_document():
    fields = doc((FIXTURES / "corpus-audit-committee-minutes.md").read_text(), "minutes.md")
    assert fields.source == "front_matter"
    assert fields.description.startswith("Minutes of the Audit Committee of the Board")
    assert fields.owner == "Independent director"
    assert fields.front_matter["doc_type"] == "minutes"
    assert fields.front_matter["refers_to"] == [
        "internal-audit-report-08",
        "internal-audit-report-07",
    ]
    assert "classification" not in fields.front_matter


def test_fixture_demo_pack_document():
    text = (FIXTURES / "demo-sanctions-screening-tuning.md").read_text()
    fields = doc(text, "sanctions-screening-tuning.md")
    assert fields.source == "first_paragraph"
    assert fields.description.startswith("This document records the match-score thresholds")
    assert not fields.description.startswith("Owner:")
    assert len(fields.description) <= 300
    assert fields.description.endswith(".")
    assert fields.owner is None


def test_fixture_smoke_python_file():
    fields = doc((FIXTURES / "context_tools.py").read_text(), "context_tools.py")
    assert fields.description == "Small code fixture for deterministic Graphifyy extraction."
    assert fields.source == "docstring"
