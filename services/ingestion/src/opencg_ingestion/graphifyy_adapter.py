"""The one place ingestion calls graphifyy's extractor (upgrade-graphifyy).

graphifyy 0.9 caches extraction results, by default under the working
directory, and rebuilds node IDs from the file's absolute path on a cache hit.
Each call here therefore gets an empty, throwaway cache, and anchors IDs at
the file's own directory, which gives the IDs graphifyy 0.8 produced
(`checks_greeter_greet` for `Greeter.greet` in `evals/checks.py`).

graphifyy runs capital-F Fortran sources (`.F90`, ...) through `cpp`. Text
filtering can't neutralise every way the C preprocessor can be made to read
another file, so this module never lets it run on repository content: those
sources are parsed as graphifyy parses them on a host without `cpp`, with
their `#include` lines blanked and no macro expansion (design D12).
"""

from __future__ import annotations

import contextlib
import functools
import io
import logging
import tempfile
import warnings
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

import graphify.extract as gex
import graphify.extractors.fortran as gfortran
from graphify.ids import make_id

log = logging.getLogger(__name__)


def _without_cpp(path: Path) -> bytes:
    return gfortran._strip_include_directives(Path(path).read_bytes())


if not callable(getattr(gfortran, "_cpp_preprocess", None)) or not callable(
    getattr(gfortran, "_strip_include_directives", None)
):
    raise ImportError(
        "graphifyy no longer exposes the Fortran preprocessing hook; refusing to let it run "
        "cpp on repository content (upgrade-graphifyy, design D12)"
    )
gfortran._cpp_preprocess = _without_cpp


@functools.cache
def extractor_version() -> str:
    try:
        return f"graphifyy/{version('graphifyy')}"
    except PackageNotFoundError:
        return "graphifyy/unknown"


def has_extractor(path: Path) -> bool:
    """Whether graphifyy has a code extractor for this file's extension."""
    return path.suffix in gex._DISPATCH


def extract_code_graph(path: Path, *, repo_root: Path | None = None) -> dict[str, Any]:
    """graphifyy's `{nodes, edges}` for one file.

    `repo_root` is the root of a temporary copy of the repository that `path`
    lives in. IDs graphifyy builds from the copy's absolute path (an import of a
    file that wasn't copied) lose that prefix; an ID naming the root itself is
    dropped with its edges.
    """
    out = io.StringIO()
    with (
        tempfile.TemporaryDirectory(prefix="opencg-graphify-cache-") as cache_dir,
        contextlib.redirect_stdout(out),
        warnings.catch_warnings(),
    ):
        # Raised on every call after the first, because each call names a new cache root.
        warnings.filterwarnings("ignore", message="stat index switched", category=RuntimeWarning)
        result = gex.extract([path], cache_root=Path(cache_dir), root=path.parent, parallel=False)
    if text := out.getvalue().strip():
        log.debug("graphifyy: %s", text)
    if repo_root is not None:
        _strip_root(result, repo_root)
    return result


def _strip_root(result: dict[str, Any], repo_root: Path) -> None:
    slugs = {make_id(str(repo_root)), make_id(str(repo_root.resolve()))} - {""}
    prefixes = sorted(slugs, key=len, reverse=True)

    def strip(value: Any) -> Any:
        if not isinstance(value, str):
            return value
        for prefix in prefixes:
            if value == prefix:
                return None
            if value.startswith(prefix + "_"):
                return value[len(prefix) + 1 :]
        return value

    nodes = []
    for node in result.get("nodes", []):
        node_id = strip(node.get("id"))
        if node_id is None:
            continue
        nodes.append({**node, "id": node_id})
    edges = []
    for edge in result.get("edges", []):
        source, target = strip(edge.get("source")), strip(edge.get("target"))
        if source is None or target is None:
            continue
        edges.append({**edge, "source": source, "target": target})
    result["nodes"] = nodes
    result["edges"] = edges
