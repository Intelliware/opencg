"""graphifyy 0.9 behind the adapter (upgrade-graphifyy, design D3, D4, D5, D8, D10).

These run the real extractor; graphifyy is a hard dependency of ingestion.
"""

from __future__ import annotations

import importlib.metadata
import os
import tempfile
import warnings
from pathlib import Path

import pytest
from graphify.ids import make_id
from opencg_ingestion import graphifyy_adapter
from opencg_ingestion.graphifyy_adapter import extract_code_graph, extractor_version

_GREETER = """import os
import re


class Greeter:
    def __init__(self, name):
        self.name = name

    def greet(self):
        return title_of(self.name)


def parse_registry(text):
    return re.findall(r"\\w+", text)


def title_of(path):
    return os.path.basename(path)
"""

# A dynamic import inside a test callback: graphifyy 0.9 resolves it against the
# absolute path of the copy, because `server.js` itself wasn't copied.
_SERVER_TEST = """import { describe, it } from "vitest";

describe("toolResult", () => {
  it("returns a result", async () => {
    const { toolResult } = await import("./server.js");
    toolResult();
  });
});
"""


def _copy(base: Path, rel: str, body: str) -> tuple[Path, Path]:
    """Write `body` at `rel` inside a fresh `opencg-code-*` copy under `base`."""
    root = Path(tempfile.mkdtemp(prefix="opencg-code-", dir=base))
    path = root / rel
    path.parent.mkdir(parents=True)
    path.write_text(body, encoding="utf-8")
    return root, path


def _located_ids(graph: dict) -> list[str]:
    return [
        n["id"]
        for n in graph["nodes"]
        if n.get("_origin") == "ast" and n.get("file_type") == "code" and n.get("source_location")
    ]


def _edges(graph: dict) -> list[tuple[str, str, str]]:
    return sorted((e["source"], e["relation"], e["target"]) for e in graph["edges"])


def test_ids_are_the_ones_graphifyy_08_produced(tmp_path):
    root, path = _copy(tmp_path, "evals/checks.py", _GREETER)
    graph = extract_code_graph(path, repo_root=root)
    assert _located_ids(graph) == [
        "checks",
        "checks_greeter",
        "checks_greeter_init",
        "checks_greeter_greet",
        "checks_parse_registry",
        "checks_title_of",
    ]


def test_ids_do_not_depend_on_the_checkout_location(tmp_path):
    first_root, first = _copy(tmp_path, "evals/checks.py", _GREETER)
    second_root, second = _copy(tmp_path, "evals/checks.py", _GREETER)
    a = extract_code_graph(first, repo_root=first_root)
    b = extract_code_graph(second, repo_root=second_root)
    assert [n["id"] for n in a["nodes"]] == [n["id"] for n in b["nodes"]]
    assert _edges(a) == _edges(b)


def test_extraction_writes_nothing_outside_its_temporary_cache(tmp_path, monkeypatch):
    if os.geteuid() == 0:
        pytest.skip("root ignores directory permissions")
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    _, path = _copy(tmp_path, "evals/checks.py", _GREETER)
    workdir = tmp_path / "readonly"
    workdir.mkdir()
    workdir.chmod(0o555)
    monkeypatch.chdir(workdir)
    try:
        first = extract_code_graph(path)
        second = extract_code_graph(path)
    finally:
        workdir.chmod(0o755)
    assert _located_ids(first) == _located_ids(second) != []
    assert list(workdir.iterdir()) == []
    assert list(scratch.iterdir()) == []


def test_import_of_a_file_that_was_not_copied_is_repository_relative(tmp_path):
    root, path = _copy(tmp_path, "services/mcp-server/src/server.test.ts", _SERVER_TEST)
    graph = extract_code_graph(path, repo_root=root)
    targets = {e["target"] for e in graph["edges"]}
    assert "services_mcp_server_src_server_js" in targets
    slug = make_id(root.name)
    values = [n["id"] for n in graph["nodes"]] + [
        v for e in graph["edges"] for v in (e["source"], e["target"])
    ]
    assert not [v for v in values if slug in v]


def test_endpoint_naming_the_copy_root_is_dropped(tmp_path):
    root = tmp_path / "opencg-code-abc123"
    prefix = make_id(str(root))
    graph = {
        "nodes": [{"id": "mod"}, {"id": prefix}, {"id": f"{prefix}_lib_util"}],
        "edges": [
            {"source": "mod", "relation": "imports", "target": prefix},
            {"source": "mod", "relation": "imports", "target": f"{prefix}_lib_util"},
        ],
    }
    graphifyy_adapter._strip_root(graph, root)
    assert [n["id"] for n in graph["nodes"]] == ["mod", "lib_util"]
    assert _edges(graph) == [("mod", "imports", "lib_util")]


def test_extractor_version_names_the_installed_release(monkeypatch):
    installed = importlib.metadata.version("graphifyy")
    assert extractor_version() == f"graphifyy/{installed}"
    release = tuple(int(part) for part in installed.split(".")[:3])
    assert (0, 9, 70) <= release < (0, 10, 0)

    def missing(name: str) -> str:
        raise importlib.metadata.PackageNotFoundError(name)

    extractor_version.cache_clear()
    monkeypatch.setattr(graphifyy_adapter, "version", missing)
    try:
        assert extractor_version() == "graphifyy/unknown"
    finally:
        extractor_version.cache_clear()


def test_extraction_is_quiet(tmp_path, capsys):
    root, path = _copy(tmp_path, "evals/checks.py", _GREETER)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        extract_code_graph(path, repo_root=root)
        extract_code_graph(path, repo_root=root)
    assert capsys.readouterr().out == ""
    assert [w for w in caught if issubclass(w.category, RuntimeWarning)] == []
