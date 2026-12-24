"""Unit tests for scripts/check-ui-guide.py (run by `make test-scripts`)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent


def _load():
    spec = importlib.util.spec_from_file_location("check_ui_guide", SCRIPTS / "check-ui-guide.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


cu = _load()

PAGE = "services/admin-ui/src/app/entities/page.tsx"


class Repo:
    def __init__(self, path: Path):
        self.path = path
        self.g("init", "-q", "-b", "development")
        self.g("config", "user.email", "t@example.com")
        self.g("config", "user.name", "t")
        self.g("config", "commit.gpgsign", "false")
        self.commit("base", {"README.md": "x\n"})
        self.g("checkout", "-q", "-b", "feature")

    def g(self, *args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(self.path), *args], capture_output=True, text=True, check=True
        ).stdout

    def commit(self, message: str, files: dict[str, str]) -> None:
        for name, text in files.items():
            f = self.path / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text)
            self.g("add", name)
        self.g("commit", "-q", "-m", message)

    def run(self, capsys) -> tuple[int, str]:
        rc = cu.main(["x", "--base", "development", "--repo", str(self.path)])
        return rc, capsys.readouterr().out


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    return Repo(tmp_path)


def test_ui_change_without_guide_fails(repo, capsys):
    repo.commit("page", {PAGE: "a\n"})
    rc, out = repo.run(capsys)
    assert rc == 1 and PAGE in out and "make screenshots" in out


def test_ui_change_with_guide_passes(repo, capsys):
    repo.commit("page", {PAGE: "a\n", "docs/ADMIN_UI.md": "g\n"})
    assert repo.run(capsys)[0] == 0


def test_ui_change_with_image_passes(repo, capsys):
    repo.commit("page", {PAGE: "a\n", "docs/images/admin-ui/overview.png": "png"})
    assert repo.run(capsys)[0] == 0


def test_tests_and_stories_only_pass(repo, capsys):
    repo.commit(
        "tests",
        {
            "services/admin-ui/src/components/Foo.test.tsx": "a\n",
            "services/admin-ui/src/components/Foo.stories.tsx": "a\n",
            "services/admin-ui/src/app/__tests__/x.ts": "a\n",
        },
    )
    assert repo.run(capsys)[0] == 0


def test_api_route_only_passes(repo, capsys):
    repo.commit("api", {"services/admin-ui/src/app/api/proxy/x/route.ts": "a\n"})
    assert repo.run(capsys)[0] == 0


def test_waiver_with_reason_passes_and_prints_reason(repo, capsys):
    repo.commit("rename\n\nUI-guide: unchanged (rename only)", {PAGE: "a\n"})
    rc, out = repo.run(capsys)
    assert rc == 0 and "rename only" in out


def test_waiver_without_reason_fails(repo, capsys):
    repo.commit("rename\n\nUI-guide: unchanged ()", {PAGE: "a\n"})
    assert repo.run(capsys)[0] == 1
    repo.commit("again\n\nUI-guide: unchanged", {PAGE: "b\n"})
    assert repo.run(capsys)[0] == 1


def test_edit_after_waiver_fails_naming_file(repo, capsys):
    repo.commit("rename\n\nUI-guide: unchanged (rename only)", {PAGE: "a\n"})
    other = "services/admin-ui/src/components/Nav.tsx"
    repo.commit("restyle", {other: "a\n"})
    rc, out = repo.run(capsys)
    assert rc == 1 and other in out and PAGE not in out


def test_merged_in_base_changes_do_not_count(repo, capsys):
    repo.g("checkout", "-q", "development")
    repo.commit("base ui change", {PAGE: "a\n"})
    repo.g("checkout", "-q", "feature")
    repo.commit("own work", {"notes.txt": "n\n"})
    repo.g("merge", "-q", "--no-ff", "-m", "Merge development", "development")
    assert repo.run(capsys)[0] == 0
