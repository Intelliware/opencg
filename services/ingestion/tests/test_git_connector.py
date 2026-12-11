from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from opencg_ingestion.connectors.git import (
    GitDocument,
    _stable_id,
    walk_repo,
)


@pytest.fixture
def fake_repo(tmp_path: Path) -> Path:
    """Set up a tiny git repo on disk with a couple of text files and skip dirs."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "README.md").write_text("# hi\n\nworld\n")
    (repo / "src").mkdir()
    (repo / "src" / "main.py").write_text("def main():\n    return 42\n")
    # Skip-listed dir with junk we expect not to ingest.
    (repo / "node_modules").mkdir()
    (repo / "node_modules" / "junk.js").write_text("// noise")
    # Binary-ish file (skip by extension).
    (repo / "image.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\0" * 100)
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "t"], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "commit", "-q", "-m", "init"],
        check=True,
        env={
            "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z",
            "HOME": str(tmp_path),
            "PATH": "/usr/bin:/usr/local/bin:/opt/homebrew/bin",
        },
    )
    return repo


def test_walk_repo_yields_text_files_only(fake_repo: Path):
    docs = list(
        walk_repo(
            tenant="t", repo_url="https://example.com/x.git", repo_path=fake_repo, revision="abc"
        )
    )
    paths = sorted(d.metadata["path"] for d in docs)
    assert "README.md" in paths
    assert "src/main.py" in paths
    # node_modules excluded, image.png excluded
    assert all("node_modules" not in p for p in paths)
    assert "image.png" not in paths


def test_stable_id_is_deterministic():
    a = _stable_id("t", "git://x/file.md")
    b = _stable_id("t", "git://x/file.md")
    assert a == b
    c = _stable_id("t", "git://x/other.md")
    assert a != c


def test_stable_id_tenant_isolation():
    assert _stable_id("t1", "git://x/file.md") != _stable_id("t2", "git://x/file.md")


def test_walk_repo_document_shape(fake_repo: Path):
    docs = list(
        walk_repo(
            tenant="t", repo_url="https://example.com/x.git", repo_path=fake_repo, revision="abc"
        )
    )
    readme = next(d for d in docs if d.metadata["path"] == "README.md")
    assert isinstance(readme, GitDocument)
    assert readme.source == "git"
    assert readme.source_revision == "abc"
    assert readme.source_uri.startswith("git://x/")
    assert readme.title == "hi"  # the first level-1 heading (improve-retrieval-basics D4)
    assert readme.content_hash  # populated
    assert "world" in readme.body


def test_walk_repo_yields_languages_beyond_old_allowlist(tmp_path: Path):
    """Our hand-rolled TEXT_EXTS didn't list .kt or .swift; graphifyy does."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "App.kt").write_text("class App { fun main() {} }\n")
    (repo / "View.swift").write_text("struct View {}\n")
    (repo / "README.md").write_text("# hi\n")

    docs = list(
        walk_repo(
            tenant="t",
            repo_url="https://example.com/x.git",
            repo_path=repo,
            revision="abc",
        )
    )
    paths = sorted(d.metadata["path"] for d in docs)
    assert "App.kt" in paths
    assert "View.swift" in paths
    assert "README.md" in paths


def test_walk_repo_honours_graphifyignore(tmp_path: Path):
    """Files matched by .graphifyignore must not be yielded."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "vendor").mkdir()
    (repo / "vendor" / "lib.py").write_text("def vendored(): pass\n")
    (repo / "src").mkdir()
    (repo / "src" / "app.py").write_text("def app(): pass\n")
    (repo / ".graphifyignore").write_text("vendor/\n")

    docs = list(
        walk_repo(
            tenant="t",
            repo_url="https://example.com/x.git",
            repo_path=repo,
            revision="abc",
        )
    )
    paths = [d.metadata["path"] for d in docs]
    assert "src/app.py" in paths
    assert all("vendor" not in p for p in paths)


# --- document title (improve-retrieval-basics, design D4) ---------------------

from opencg_ingestion.connectors.git import document_title  # noqa: E402


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('---\ntitle: "NSF Fee Procedure"\nid: nsf\n---\n\n# Other\n', "NSF Fee Procedure"),
        ("---\nid: nsf\n---\n\n# From the heading\n", "From the heading"),
        ("```\n# not a title\n```\n\n# Real title\n", "Real title"),
        ("## Only a level-2 heading\n", "procedures/nsf.md"),
        ("no headings at all", "procedures/nsf.md"),
        ("---\ntitle: [unclosed\n---\n# Heading after bad YAML\n", "Heading after bad YAML"),
        # An impossible date made safe_load raise ValueError and abort the walk.
        ("---\nupdated: 2025-02-30\ntitle: Dated\n---\n", "Dated"),
        ("---\nupdated: 2025-02-30\n---\n# After the date\n", "After the date"),
        ("---\ntitle: 2024\n---\n", "2024"),
        ('---\ntitle: "\\U00110000"\n---\n# After the bad escape\n', "After the bad escape"),
        ('---\r\ntitle: "CRLF Title"\r\n---\r\n\r\n# Other\r\n', "CRLF Title"),
        ("---\r\nid: x\r\n---\r\n# CRLF heading\r\n", "CRLF heading"),
        ("````\n```\n# inside the outer fence\n```\n````\n# After\n", "After"),
        ("```\n# a\n``` not a close\n# still inside\n```\n# Outside\n", "Outside"),
        ("---\ntitle: Unclosed front matter\n# Heading\n", "Heading"),
    ],
)
def test_document_title(text, expected):
    assert document_title(text, "procedures/nsf.md") == expected


def test_a_bad_front_matter_date_does_not_stop_the_walk(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.md").write_text("---\nupdated: 2025-02-30\n---\n# A\n")
    (repo / "b.md").write_text("# B\n")
    docs = list(
        walk_repo(tenant="t", repo_url="https://example.com/x.git", repo_path=repo, revision="r")
    )
    assert sorted(d.title for d in docs) == ["A", "B"]


def test_content_titles_off_keeps_the_path(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "guide.md").write_text("---\ntitle: The Guide\n---\n# Heading\n")
    [doc] = walk_repo(
        tenant="t",
        repo_url="https://example.com/x.git",
        repo_path=repo,
        revision="abc",
        content_titles=False,
    )
    assert doc.title == "guide.md"


def test_non_markdown_keeps_the_path_as_title(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "notes.txt").write_text("# looks like a heading\n")
    (repo / "guide.md").write_text("---\ntitle: The Guide\n---\nbody\n")
    docs = {
        d.metadata["path"]: d
        for d in walk_repo(
            tenant="t", repo_url="https://example.com/x.git", repo_path=repo, revision="abc"
        )
    }
    assert docs["notes.txt"].title == "notes.txt"
    assert docs["guide.md"].title == "The Guide"
    assert docs["guide.md"].source_uri == "git://x/guide.md"


# --- Declared versions (add-supersession-aware-retrieval, design D2) ----------------

from opencg_ingestion.connectors.git import version_metadata  # noqa: E402

_OLD = """---
title: "Fee Schedule (superseded)"
id: fee-schedule-v1
version: "1.3"
effective: 2025-11-03
superseded_by: fee-schedule
---
# Fee Schedule (superseded)
"""

_NEW = """---
id: fee-schedule
supersedes: [fee-schedule-v1, fee-schedule-v0]
---
# Fee Schedule
"""


def test_version_metadata_of_a_superseded_version():
    assert version_metadata(_OLD) == {
        "doc_id": "fee-schedule-v1",
        "version": "1.3",
        "effective": "2025-11-03",
        "superseded_by": ["fee-schedule"],
    }


def test_version_metadata_of_a_current_version():
    assert version_metadata(_NEW) == {
        "doc_id": "fee-schedule",
        "supersedes": ["fee-schedule-v1", "fee-schedule-v0"],
    }


@pytest.mark.parametrize(
    "front",
    [
        "supersedes: {a: b}",
        "supersedes: []",
        "supersedes: [ok, {a: b}]",
        "supersedes: [ok, '']",
        f"supersedes: [{', '.join(f'd{i}' for i in range(51))}]",
        f"supersedes: {'x' * 201}",
        f"id: {'x' * 201}",
        "id: ''",
        "version: [1, 2]",
        "effective: {year: 2026}",
        "superseded_by: null",
        "superseded_by: ~",
        "superseded_by:",
        "supersedes: [ok, NULL]",
        "id: Null",
    ],
)
def test_invalid_version_declarations_are_left_out(front):
    assert version_metadata(f"---\n{front}\n---\n# T\n") == {}


def test_version_strings_are_stripped():
    meta = version_metadata('---\nid: "  fee  "\nsuperseded_by: ["  fee-v2 "]\n---\n')
    assert meta == {"doc_id": "fee", "superseded_by": ["fee-v2"]}


def test_version_metadata_limits_are_inclusive():
    links = [f"d{i}" for i in range(50)]
    meta = version_metadata(f"---\nid: {'x' * 200}\nsupersedes: [{', '.join(links)}]\n---\n")
    assert meta == {"doc_id": "x" * 200, "supersedes": links}


@pytest.mark.parametrize(
    "text",
    [
        "# No front matter\n\nid: looks-like-one\n",
        "---\nid: [unclosed\n---\n# T\n",
        "---\nid: x\n# never closed\n",
        '---\nid: "\\U00110000"\n---\n',
    ],
)
def test_no_or_invalid_front_matter_gives_no_version_metadata(text):
    assert version_metadata(text) == {}


def test_walk_repo_records_versions_for_markdown_only(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "fee-schedule-v1.md").write_text(_OLD)
    (repo / "fee-schedule.markdown").write_text(_NEW)
    (repo / "notes.yaml").write_text("---\nid: notes\nsupersedes: [old]\n---\n")
    (repo / "plain.md").write_text("# Plain\n")
    (repo / "broken.md").write_text("---\nid: [unclosed\n---\n# Broken\n")
    for content_titles in (True, False):
        docs = {
            d.metadata["path"]: d
            for d in walk_repo(
                tenant="t",
                repo_url="https://example.com/x.git",
                repo_path=repo,
                revision="abc",
                content_titles=content_titles,
            )
        }
        assert docs["fee-schedule-v1.md"].metadata["superseded_by"] == ["fee-schedule"]
        assert docs["fee-schedule-v1.md"].metadata["doc_id"] == "fee-schedule-v1"
        assert docs["fee-schedule.markdown"].metadata["supersedes"] == [
            "fee-schedule-v1",
            "fee-schedule-v0",
        ]
        for path in ("notes.yaml", "plain.md", "broken.md"):
            assert set(docs[path].metadata) == {"path", "ext", "size"}, path
