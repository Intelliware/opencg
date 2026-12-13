from __future__ import annotations

import importlib.metadata

from opencg_ingestion.chunking import (
    chunk_code_by_symbols,
    chunk_text,
    is_code_path,
)

# --- text chunker (unchanged behaviour from thin MVP) ----------------------


def test_empty_returns_empty():
    assert chunk_text("") == []
    assert chunk_text("   ") == []


def test_short_returns_single_chunk():
    chunks = chunk_text("hello world", target_chars=2000)
    assert len(chunks) == 1
    assert chunks[0].text == "hello world"
    assert chunks[0].index == 0


def test_long_text_splits_on_paragraphs():
    para = "x" * 1500
    text = "\n\n".join([para] * 4)
    chunks = chunk_text(text, target_chars=2000, overlap_chars=100)
    assert len(chunks) > 1
    assert [c.index for c in chunks] == list(range(len(chunks)))


def test_oversized_paragraph_hard_sliced():
    p = "y" * 5000
    chunks = chunk_text(p, target_chars=2000, overlap_chars=200)
    assert len(chunks) >= 3
    assert all(len(c.text) <= 2000 for c in chunks)


# --- code symbol chunker ---------------------------------------------------


PYTHON_THREE_FUNCS = """\
\"\"\"Module doc.\"\"\"


def alpha():
    a = 1
    b = 2
    return a + b


def beta(x, y):
    result = x * y
    if result > 0:
        return result
    return -result


def gamma(items):
    total = 0
    for it in items:
        total += it
    return total
"""


def test_is_code_path_recognises_python_and_ts(tmp_path):
    assert is_code_path(tmp_path / "x.py") is True
    assert is_code_path(tmp_path / "x.ts") is True
    assert is_code_path(tmp_path / "x.go") is True
    assert is_code_path(tmp_path / "README.md") is False
    assert is_code_path(tmp_path / "config.yaml") is False


def test_three_top_level_functions_yield_three_chunks(tmp_path):
    p = tmp_path / "trio.py"
    p.write_text(PYTHON_THREE_FUNCS)
    chunks = chunk_code_by_symbols(p, PYTHON_THREE_FUNCS)
    # Exactly three function symbols → three chunks (modulo merging).
    assert len(chunks) >= 3
    labels = []
    for c in chunks:
        ids = c.metadata.get("symbol_ids") or [c.metadata.get("symbol_id")]
        labels.extend(ids)
    assert any("alpha" in (i or "") for i in labels)
    assert any("beta" in (i or "") for i in labels)
    assert any("gamma" in (i or "") for i in labels)


def test_zero_symbol_python_file_falls_back_to_text(tmp_path):
    body = "CONFIG = {\n    'k': 'v',\n}\nVERSION = '0.1'\n"
    p = tmp_path / "config.py"
    p.write_text(body)
    chunks = chunk_code_by_symbols(p, body)
    assert len(chunks) >= 1
    # No symbol metadata: this is a paragraph-chunked file.
    assert all(c.metadata.get("symbol_id") is None for c in chunks)


def test_oversized_function_is_paragraph_split(tmp_path):
    """One function whose body is huge gets split into multiple chunks
    each tagged with the parent symbol id."""
    body_lines = [
        "    x = " + ("'x' * 50") + "  # filler line " + str(i) + "\n" for i in range(800)
    ]
    src = "def huge():\n" + "".join(body_lines) + "    return 0\n"
    p = tmp_path / "huge.py"
    p.write_text(src)
    chunks = chunk_code_by_symbols(p, src, max_symbol_chars=2000, target_chars=1000)
    assert len(chunks) > 1
    # Every chunk references the parent symbol (which contains "huge").
    for c in chunks:
        sid = c.metadata.get("symbol_id", "")
        assert "huge" in sid, c.metadata


def test_chunk_indices_are_sequential(tmp_path):
    p = tmp_path / "trio.py"
    p.write_text(PYTHON_THREE_FUNCS)
    chunks = chunk_code_by_symbols(p, PYTHON_THREE_FUNCS)
    assert [c.index for c in chunks] == list(range(len(chunks)))


def test_extractor_version_recorded_on_chunks(tmp_path):
    p = tmp_path / "trio.py"
    p.write_text(PYTHON_THREE_FUNCS)
    chunks = chunk_code_by_symbols(p, PYTHON_THREE_FUNCS)
    versions = {c.metadata.get("extractor_version") for c in chunks if c.metadata.get("symbol_id")}
    assert versions == {f"graphifyy/{importlib.metadata.version('graphifyy')}"}


# --- heading paths (improve-retrieval-basics, design D4) ---------------------


def _paths(text: str, **kwargs) -> list[str]:
    return [c.metadata.get("heading_path", "") for c in chunk_text(text, **kwargs)]


def _filler(ch: str) -> str:
    return " ".join([ch] * 150)  # ~300 chars


def test_nested_headings_give_the_path():
    text = f"# Policy\n\n## Limits\n\n### Wire transfers\n\n{_filler('a')}\n\n{_filler('b')}"
    assert _paths(text, target_chars=320, overlap_chars=0)[-1] == "Policy > Limits > Wire transfers"


def test_a_heading_resets_deeper_levels():
    text = (
        f"# Policy\n\n## Limits\n\n### Wire transfers\n\n{_filler('a')}\n\n"
        f"## Exceptions\n\n{_filler('b')}"
    )
    assert _paths(text, target_chars=320, overlap_chars=0)[-1] == "Policy > Exceptions"


def test_chunk_starting_with_a_heading_is_under_it():
    text = f"# Policy\n\n{_filler('a')}\n\n## Services\n{_filler('b')}"
    assert _paths(text, target_chars=320, overlap_chars=0)[-1] == "Policy > Services"


def test_heading_like_lines_in_code_fences_and_front_matter_are_ignored():
    text = (
        "---\ntitle: X\n# yaml comment\n---\n\n# Policy\n\n"
        f"```\n# shell comment\n```\n\n{_filler('a')}\n\n{_filler('b')}"
    )
    assert _paths(text, target_chars=320, overlap_chars=0)[-1] == "Policy"


def test_crlf_front_matter_is_not_a_heading_source():
    text = f"---\r\ntitle: X\r\n# yaml comment\r\n---\r\n\r\n{_filler('a')}\n\n{_filler('b')}"
    assert _paths(text, target_chars=320, overlap_chars=0) == ["", "", ""]


def test_a_longer_fence_holds_a_shorter_one():
    text = (
        "# Policy\n\n````md\n```\n# inside\n```\n## still inside\n````\n\n"
        f"{_filler('a')}\n\n{_filler('b')}"
    )
    assert _paths(text, target_chars=320, overlap_chars=0)[-1] == "Policy"


def test_hard_slices_take_the_heading_in_force_at_their_own_start():
    # One paragraph (no blank lines) longer than the target, with a heading inside.
    first = "# Policy\n" + "a " * 200
    second = "## Exceptions\n" + "b " * 200
    paths = _paths(first + "\n" + second, target_chars=300, overlap_chars=0)
    assert paths[0] == "Policy"
    assert paths[-1] == "Policy > Exceptions"
    # A slice before the heading line stays under the earlier path.
    assert paths[1] == "Policy"


def test_hard_slice_opening_on_a_heading_line_is_under_it():
    text = "# A\n" + "x" * 296 + "\n## B\n" + "y" * 400
    # The second slice starts on the newline before "## B".
    paths = _paths(text, target_chars=300, overlap_chars=0)
    assert paths[:2] == ["A", "A > B"]


def test_slice_lookahead_stops_at_the_slice_end():
    text = "# A\n" + "x" * 296 + "\n## " + "b" * 400 + "\n### C\n" + "y" * 400
    # The second slice (300-600) opens on the long "## b..." line; "### C" starts past its end.
    paths = _paths(text, target_chars=300, overlap_chars=0)
    assert paths[1] == "A > " + "b" * 400


def test_an_indented_fence_after_a_blank_line_stays_inside_the_code_block():
    # Indented four spaces, the inner ``` is code, not a closing fence (CommonMark).
    text = (
        "# Policy\n\n```\ncode\n\n    ```\n## still inside\n```\n\n"
        f"{_filler('a')}\n\n{_filler('b')}"
    )
    assert _paths(text, target_chars=320, overlap_chars=0)[-1] == "Policy"


def test_heading_tracking_does_not_copy_the_path_per_line():
    import tracemalloc

    headings = "".join(f"{'#' * n} {'Title ' * 20}\n" for n in range(1, 5))
    text = headings + "\n".join("word " * 3 for _ in range(3000))  # ~48 KB, one paragraph
    tracemalloc.start()
    try:
        chunk_text(text)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    # A ~500-char path joined per line peaks above 2 MB here.
    assert peak < 1_000_000


def test_headings_off_gives_no_heading_path():
    text = f"# Policy\n\n{_filler('a')}\n\n{_filler('b')}"
    assert all(
        c.metadata == {}
        for c in chunk_text(text, target_chars=320, overlap_chars=0, headings=False)
    )


def test_text_extensions_stay_on_the_paragraph_chunker(tmp_path):
    for name in ("globals.css", "Site.CSS", "theme.scss", "layout.sass", "README.MD"):
        assert is_code_path(tmp_path / name) is False, name
    assert is_code_path(tmp_path / "solver.F90") is True


def test_a_passed_graph_is_not_extracted_again(tmp_path, monkeypatch):
    import graphify.extract as gex

    def refuse(*args, **kwargs):
        raise AssertionError("graphifyy extract called with a graph already passed")

    from opencg_ingestion.graphifyy_adapter import extract_code_graph

    p = tmp_path / "trio.py"
    p.write_text(PYTHON_THREE_FUNCS)
    graph = extract_code_graph(p)
    monkeypatch.setattr(gex, "extract", refuse)
    chunks = chunk_code_by_symbols(p, PYTHON_THREE_FUNCS, graph=graph)
    node_ids = {n["id"] for n in graph["nodes"]}
    assert {c.metadata["symbol_id"] for c in chunks} <= node_ids


def test_graph_with_only_stub_nodes_falls_back_to_text(tmp_path):
    p = tmp_path / "consts.py"
    source = "from pathlib import Path\n\nROOT: Path = Path('/srv')\n"
    p.write_text(source)
    graph = {
        "nodes": [
            {
                "id": "consts",
                "label": "consts.py",
                "file_type": "code",
                "_origin": "ast",
                "source_file": "consts.py",
                "source_location": "L1",
            },
            {
                "id": "path",
                "label": "Path",
                "file_type": "code",
                "_origin": "ast",
                "source_file": "",
                "source_location": "",
            },
        ],
        "edges": [],
    }
    chunks = chunk_code_by_symbols(p, source, graph=graph)
    assert [c.text for c in chunks] == [source.strip()]
    assert all(c.metadata.get("symbol_id") is None for c in chunks)


def test_symbols_that_yield_no_text_fall_back_to_text(tmp_path):
    p = tmp_path / "short.py"
    source = "X = 1\nY = 2\n"
    p.write_text(source)
    graph = {
        "nodes": [
            {
                "id": "short_gone",
                "label": "gone()",
                "file_type": "code",
                "_origin": "ast",
                "source_file": "short.py",
                "source_location": "L99",
            },
        ],
        "edges": [],
    }
    chunks = chunk_code_by_symbols(p, source, graph=graph)
    assert [c.text for c in chunks] == [source.strip()]


def test_code_fallback_chunks_get_no_heading_path(tmp_path):
    p = tmp_path / "script.py"
    source = "# Configure the thing\nX = 1\n"
    p.write_text(source)
    assert [c.metadata for c in chunk_code_by_symbols(p, source, graph={"nodes": []})] == [{}]


def test_no_headings_means_no_heading_path():
    assert chunk_text("plain words only")[0].metadata == {}
    assert all(p == "" for p in _paths(f"{_filler('a')}\n\n{_filler('b')}", target_chars=320))


def test_chunk_text_is_unchanged_by_heading_tracking():
    text = f"# T\n\n{_filler('a')}\n\n{_filler('b')}"
    assert [c.text for c in chunk_text(text, target_chars=320, overlap_chars=0)] == [
        f"# T\n\n{_filler('a')}",
        _filler("b"),
    ]
