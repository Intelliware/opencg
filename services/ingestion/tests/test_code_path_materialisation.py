"""Code files must reach graphifyy under their real repo-relative path, not a
random temp name — otherwise node labels and symbol ids leak the tempfile stem
(e.g. ``tmpnfv6rtq0.py``) and re-ingest is non-deterministic.

These tests exercise the real graphifyy extractor (a hard dependency of the
ingestion service) on a small Python sample.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import pytest
from opencg_ingestion import pipeline_runner
from opencg_ingestion.connectors.git import GitDocument

# A random-tempfile stem looks like ``tmp`` + base32-ish run of chars.
_TMP_STEM = re.compile(r"tmp[a-z0-9]{6,}")

_SAMPLE = """import os
import re


def parse_registry(text):
    return re.findall(r"\\w+", text)


def title_of(path):
    return os.path.basename(path)
"""


def _doc(rel: str) -> GitDocument:
    return GitDocument(
        entity_id="parent",
        title=rel,
        body=_SAMPLE,
        source="git",
        source_uri=f"git://repo/{rel}",
        source_revision="abc",
        content_hash="hash",
        metadata={"path": rel, "ext": ".py"},
    )


@dataclass
class _Span:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None

    def set_attribute(self, *args, **kwargs):
        return None

    def record_exception(self, *args, **kwargs):
        return None


class _Tracer:
    def start_as_current_span(self, name: str, **_kwargs) -> _Span:
        return _Span()


# --- helper: materialisation + cleanup ------------------------------------


def test_materialised_path_uses_real_basename_and_cleans_up():
    doc = _doc("evals/checks.py")
    captured: Path | None = None
    with pipeline_runner._materialised_code_path(doc, Path("evals/checks.py")) as p:
        captured = p
        assert p.exists()
        assert p.name == "checks.py"  # real basename, not a tmp stem
        assert not _TMP_STEM.search(p.stem)
    # temp tree removed after the context exits
    assert captured is not None and not captured.exists()


def test_materialised_path_cleans_up_on_exception():
    doc = _doc("evals/checks.py")
    captured: Path | None = None
    with pytest.raises(ValueError):
        with pipeline_runner._materialised_code_path(doc, Path("evals/checks.py")) as p:
            captured = p
            assert p.exists()
            raise ValueError("boom")
    assert captured is not None and not captured.exists()


def test_materialised_path_passes_through_existing_absolute_file(tmp_path):
    real = tmp_path / "real.py"
    real.write_text(_SAMPLE, encoding="utf-8")
    doc = _doc("real.py")
    with pipeline_runner._materialised_code_path(doc, real) as p:
        assert p == real  # no copy when a genuine on-disk path exists
    assert real.exists()  # MUST NOT delete a real source file


def test_materialised_path_sanitises_traversal():
    doc = _doc("../../etc/passwd")
    with pipeline_runner._materialised_code_path(doc, Path("../../etc/passwd")) as p:
        assert p.exists()
        # the write stays inside a temp dir, never the real /etc/passwd
        assert p.resolve() != Path("/etc/passwd")
        assert "opencg-code-" in p.as_posix()


# --- _extract_code: real graphifyy naming + determinism --------------------


@pytest.mark.asyncio
async def test_extract_code_names_reflect_real_path():
    doc = _doc("evals/checks.py")
    chunks, graph = await pipeline_runner._extract_code(_Tracer(), doc, Path("evals/checks.py"))
    assert graph is not None

    labels = [str(n.get("label", "")) for n in graph.get("nodes", [])]
    ids = [str(n.get("id", "")) for n in graph.get("nodes", [])]
    symbol_ids = [c.metadata.get("symbol_id", "") for c in chunks]

    # nothing carries a random tempfile stem
    for value in [*labels, *ids, *symbol_ids]:
        assert not _TMP_STEM.search(value), f"temp stem leaked into {value!r}"

    # the real filename / symbol names survive
    assert any("checks" in v for v in [*ids, *symbol_ids])
    assert any(s for s in symbol_ids), "expected at least one symbol chunk"


@pytest.mark.asyncio
async def test_extract_code_extracts_once_and_chunks_from_that_graph(monkeypatch):
    import graphify.extract as gex

    calls: list[list[Path]] = []
    real = gex.extract

    def counting(paths, *args, **kwargs):
        calls.append(list(paths))
        return real(paths, *args, **kwargs)

    monkeypatch.setattr(gex, "extract", counting)
    chunks, graph = await pipeline_runner._extract_code(
        _Tracer(), _doc("evals/checks.py"), Path("evals/checks.py")
    )
    assert len(calls) == 1
    node_ids = {n["id"] for n in graph["nodes"]}
    symbol_ids = [c.metadata["symbol_id"] for c in chunks if c.metadata.get("symbol_id")]
    assert symbol_ids and set(symbol_ids) <= node_ids


_SERVER_TEST = """import { describe, it } from "vitest";

describe("toolResult", () => {
  it("returns a result", async () => {
    const { toolResult } = await import("./server.js");
    toolResult();
  });
});
"""


@pytest.mark.asyncio
async def test_extract_code_strips_the_copy_root_from_imports():
    rel = "services/mcp-server/src/server.test.ts"
    doc = GitDocument(
        entity_id="parent",
        title=rel,
        body=_SERVER_TEST,
        source="git",
        source_uri=f"git://repo/{rel}",
        source_revision="abc",
        content_hash="hash",
        metadata={"path": rel, "ext": ".ts"},
    )
    _, graph = await pipeline_runner._extract_code(_Tracer(), doc, Path(rel))
    targets = {e["target"] for e in graph["edges"]}
    assert "services_mcp_server_src_server_js" in targets
    values = [n["id"] for n in graph["nodes"]] + [
        v for e in graph["edges"] for v in (e["source"], e["target"])
    ]
    assert not [v for v in values if "opencg_code" in v]


@pytest.mark.asyncio
async def test_extract_code_leaves_a_real_file_unstripped(tmp_path, monkeypatch):
    real = tmp_path / "real.py"
    real.write_text(_SAMPLE, encoding="utf-8")
    seen: list[Path | None] = []
    extract = pipeline_runner.extract_code_graph

    def spy(path, *, repo_root=None):
        seen.append(repo_root)
        return extract(path, repo_root=repo_root)

    monkeypatch.setattr(pipeline_runner, "extract_code_graph", spy)
    chunks, graph = await pipeline_runner._extract_code(_Tracer(), _doc("real.py"), real)
    assert seen == [None]
    assert graph is not None and chunks


@pytest.mark.asyncio
async def test_smoke_fixture_yields_a_code_graph():
    """Offline form of the smoke's "code graph populated" check."""
    from opencg_ingestion.graph_writer import write_code_graph
    from opencg_pipeline.storage.catalog import CatalogStore
    from test_graph_writer import _Conn, _Pool

    fixture = Path(__file__).parents[3] / "tests/smoke/fixtures/knowledge-repo/context_tools.py"
    doc = GitDocument(
        entity_id="parent",
        title="context_tools.py",
        body=fixture.read_text(encoding="utf-8"),
        source="git",
        source_uri="git://knowledge-repo/context_tools.py",
        source_revision="abc",
        content_hash="hash",
        metadata={"path": "context_tools.py", "ext": ".py"},
    )
    chunks, graph = await pipeline_runner._extract_code(_Tracer(), doc, Path("context_tools.py"))
    conn = _Conn()
    catalog = CatalogStore("postgresql://unused")
    catalog._pool = _Pool(conn)  # type: ignore[assignment]
    concepts, edges = await write_code_graph(
        catalog=catalog,
        tenant="t",
        file_entity_id="parent",
        graphify_result=graph,
        content_hash="h",
        classification="internal",
    )
    assert concepts >= 2
    assert edges >= 1
    assert any(c.metadata.get("symbol_id") for c in chunks)


@pytest.mark.asyncio
async def test_extract_code_symbol_ids_are_stable():
    doc = _doc("evals/checks.py")
    chunks_a, _ = await pipeline_runner._extract_code(_Tracer(), doc, Path("evals/checks.py"))
    chunks_b, _ = await pipeline_runner._extract_code(_Tracer(), doc, Path("evals/checks.py"))

    ids_a = [c.metadata.get("symbol_id") for c in chunks_a]
    ids_b = [c.metadata.get("symbol_id") for c in chunks_b]
    assert ids_a == ids_b
    assert all(i is not None for i in ids_a)
