"""The unpacked corpus hash: one definition, shared with demo/scripts/corpus.py."""

from __future__ import annotations

from pathlib import Path

from opencg_bench.corpus_tree import tree_problem, tree_sha256


def _tree(root: Path) -> Path:
    (root / "corpus" / "risk").mkdir(parents=True)
    (root / "corpus" / "risk" / "a.md").write_text("one\n")
    (root / "catalogue").mkdir()
    (root / "catalogue" / "documents.yaml").write_text("- id: a\n")
    return root


def test_the_hash_covers_every_file_but_the_markers(tmp_path) -> None:
    root = _tree(tmp_path / "c")
    before = tree_sha256(root)
    (root / ".verified-sha256").write_text("abc\n")
    (root / ".tree-sha256").write_text(before + "\n")
    assert tree_sha256(root) == before
    assert tree_problem(root) is None
    (root / "corpus" / "risk" / "a.md").write_text("two\n")
    assert tree_sha256(root) != before
    assert "changed since it was verified" in tree_problem(root)
    (root / "corpus" / "risk" / "a.md").write_text("one\n")
    (root / "corpus" / "risk" / "b.md").write_text("new\n")  # an added file counts too
    assert tree_problem(root) is not None


def test_a_renamed_file_changes_the_hash(tmp_path) -> None:
    root = _tree(tmp_path / "c")
    before = tree_sha256(root)
    (root / "corpus" / "risk" / "a.md").rename(root / "corpus" / "risk" / "z.md")
    assert tree_sha256(root) != before
