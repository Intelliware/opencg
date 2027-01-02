"""Unit tests for scripts/check-docs.py (run by `make test-scripts`)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent
REPO = SCRIPTS.parent


def _load():
    spec = importlib.util.spec_from_file_location("check_docs", SCRIPTS / "check-docs.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look the module up while it loads
    spec.loader.exec_module(module)
    return module


cd = _load()


def readme(
    opening: str = "openCG serves your knowledge to AI tools.",
    sections: dict[str, str] | None = None,
) -> str:
    body = {name: "Text." for name in cd.README_SECTIONS}
    body["Documentation"] = "| Topic | Doc |\n|---|---|\n| Guide | [guide](./docs/GUIDE.md) |"
    body.update(sections or {})
    parts = ["# openCG", "", opening, ""]
    for name, text in body.items():
        parts += [f"## {name}", "", text, ""]
    return "\n".join(parts)


GUIDE = "# Guide\n\nWhat this page is for.\n\n## Setup\n\nDo this.\n"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "docs").mkdir()
    (tmp_path / "README.md").write_text(readme())
    (tmp_path / "CONTRIBUTING.md").write_text("# Contributing\n\nHow to help.\n")
    (tmp_path / "docs" / "GUIDE.md").write_text(GUIDE)
    return tmp_path


def problems(repo: Path) -> list[str]:
    return cd.check(repo)


def test_clean_repo_passes(repo: Path) -> None:
    assert problems(repo) == []


def test_real_repository_passes() -> None:
    assert cd.check(REPO) == []


def test_slug_follows_github_rules() -> None:
    assert cd.slug("Connect from claude.ai") == "connect-from-claudeai"
    assert (
        cd.slug("Connecting your own IdP (Entra ID, Okta)")
        == "connecting-your-own-idp-entra-id-okta"
    )
    assert cd.slug("Open mode (`OPENCG__AUTH__MODE=none`)") == "open-mode-opencg__auth__modenone"
    assert cd.slug("[Link](x.md) and **bold**") == "link-and-bold"


def test_untagged_code_block_fails(repo: Path) -> None:
    (repo / "docs" / "GUIDE.md").write_text(GUIDE + "\n```\nmake up-d\n```\n")
    assert any("GUIDE.md:9: code block has no language" in p for p in problems(repo))


def test_tagged_code_block_contents_are_not_parsed(repo: Path) -> None:
    (repo / "docs" / "GUIDE.md").write_text(
        GUIDE + "\n```text\n## Not a heading [x](missing.md)\n```\n"
    )
    assert problems(repo) == []


def test_long_paragraph_fails(repo: Path) -> None:
    (repo / "CONTRIBUTING.md").write_text("# Contributing\n\n" + "word " * 151 + "\n")
    assert any("paragraph is 151 words" in p for p in problems(repo))


def test_list_items_count_separately(repo: Path) -> None:
    items = "\n".join("- " + "word " * 100 for _ in range(3))
    (repo / "CONTRIBUTING.md").write_text("# Contributing\n\nIntro.\n\n" + items + "\n")
    assert problems(repo) == []


def test_missing_alt_text_fails(repo: Path) -> None:
    (repo / "docs" / "GUIDE.md").write_text(
        GUIDE + '\n![](./GUIDE.md)\n\n<img src="./GUIDE.md" />\n'
    )
    found = [p for p in problems(repo) if "no alt text" in p]
    assert len(found) == 2


def test_broken_relative_link_fails(repo: Path) -> None:
    (repo / "docs" / "GUIDE.md").write_text(GUIDE + "\nSee [ops](./OPS.md).\n")
    assert any("link target ./OPS.md does not exist" in p for p in problems(repo))


def test_broken_anchor_fails_and_good_anchor_passes(repo: Path) -> None:
    (repo / "CONTRIBUTING.md").write_text(
        "# Contributing\n\nSee [setup](./docs/GUIDE.md#setup) and [nope](./docs/GUIDE.md#teardown).\n"
    )
    found = problems(repo)
    assert len(found) == 1 and "no heading for #teardown" in found[0]


def test_reference_style_link_is_checked(repo: Path) -> None:
    (repo / "docs" / "GUIDE.md").write_text(
        GUIDE + "\nSee [ops][o] and [setup][s].\n\n[o]: ./OPS.md\n[s]: #setup\n"
    )
    found = problems(repo)
    assert len(found) == 1 and "link target ./OPS.md does not exist" in found[0]


def test_single_quoted_html_attributes(repo: Path) -> None:
    (repo / "docs" / "GUIDE.md").write_text(
        GUIDE + "\n<a href='./OPS.md'>ops</a> <img src='./x.png'>\n"
    )
    found = problems(repo)
    assert any("link target ./OPS.md does not exist" in p for p in found)
    assert any("no alt text" in p for p in found)


def test_same_file_anchor(repo: Path) -> None:
    (repo / "docs" / "GUIDE.md").write_text(
        GUIDE + "\nBack to [setup](#setup), not [this](#nowhere).\n"
    )
    found = problems(repo)
    assert len(found) == 1 and "#nowhere" in found[0]


def test_external_and_inline_code_links_are_ignored(repo: Path) -> None:
    (repo / "docs" / "GUIDE.md").write_text(
        GUIDE + "\n[site](https://x.test/a) and `[x](missing.md)`.\n"
    )
    assert problems(repo) == []


def test_readme_section_order(repo: Path) -> None:
    text = readme().replace("## Quickstart", "## Getting started")
    (repo / "README.md").write_text(text)
    assert any("H2 sections are" in p for p in problems(repo))


def test_readme_opening_paragraph_limit(repo: Path) -> None:
    (repo / "README.md").write_text(readme(opening="word " * 121))
    assert any("opening paragraph is 121 words" in p for p in problems(repo))


def test_readme_word_budget(repo: Path) -> None:
    long = "\n\n".join("word " * 100 for _ in range(26))
    (repo / "README.md").write_text(readme(sections={"How it works": long}))
    assert any("words of prose (max 2500)" in p for p in problems(repo))


def test_readme_large_table_fails(repo: Path) -> None:
    rows = "\n".join(f"| r{i} | x |" for i in range(13))
    (repo / "README.md").write_text(readme(sections={"Admin UI": "| a | b |\n|---|---|\n" + rows}))
    assert any("table has 13 rows" in p for p in problems(repo))


def test_readme_archive_link_fails(repo: Path) -> None:
    (repo / "openspec" / "changes" / "archive").mkdir(parents=True)
    text = readme(sections={"Status and roadmap": "See [old](./openspec/changes/archive/)."})
    (repo / "README.md").write_text(text)
    assert any("links into openspec/changes/archive/" in p for p in problems(repo))


def test_unlisted_doc_fails(repo: Path) -> None:
    (repo / "docs" / "EXTRA.md").write_text("# Extra\n\nWhy.\n")
    assert any(
        "docs/EXTRA.md is not linked from the Documentation section" in p for p in problems(repo)
    )


@pytest.mark.parametrize(
    "text",
    [
        "No title.\n",
        "# Title\n\n## Straight to a heading\n",
        "# Title\n\n| a |\n|---|\n",
        "# Title\n\n- a list\n",
    ],
)
def test_doc_must_open_with_title_and_paragraph(repo: Path, text: str) -> None:
    (repo / "docs" / "GUIDE.md").write_text(text)
    assert any(
        p.startswith("docs/GUIDE.md") and ("H1" in p or "paragraph" in p) for p in problems(repo)
    )


def test_readme_needs_see_it_in_action_after_demo() -> None:
    names = list(cd.README_SECTIONS)
    assert names.index("See it in action") == names.index("Try the demo") + 1


def test_oversized_png_fails_naming_file(repo: Path) -> None:
    images = repo / "docs" / "images" / "admin-ui"
    images.mkdir(parents=True)
    (images / "small.png").write_bytes(b"x" * 1024)
    (images / "big.png").write_bytes(b"x" * (600 * 1024 + 1))
    found = problems(repo)
    assert len(found) == 1 and "docs/images/admin-ui/big.png" in found[0]
