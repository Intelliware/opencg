"""Fixture for GHSA-pcc4-rvhr-2pr8: a repository whose Fortran sources try to
`#include` a host file (upgrade-graphifyy, design D11).

Everything lives under a directory the caller provides: a canary file holding
a random token, outside a fixture repository whose two `.F90` files include it
by absolute path and by `../` traversal. The run goes through the git
connector's walk, the code extractor, the chunker and the graph writer, with a
connection that records every SQL argument. Nothing outside that directory is
read.

`cpp` is replaced on `PATH` by one of two scripts this module writes:

- a stand-in that resolves quoted includes the way GNU cpp does and logs every
  file it opens (Apple's cpp fails on `.F90`, so graphifyy would fall back to
  raw bytes and a regression would go unseen);
- a wrapper around the real GNU cpp that records its arguments, its stdin and
  the contents of every regular file it is given, then runs the real cpp.

No pytest import: `python services/ingestion/tests/advisory_fixture.py` runs the
real-cpp check, which is how it runs inside the ingestion image.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from opencg_ingestion import pipeline_runner
from opencg_ingestion.chunking import is_code_path
from opencg_ingestion.connectors.git import walk_repo
from opencg_ingestion.graph_writer import write_code_graph
from opencg_pipeline.storage.catalog import CatalogStore

EXPECTED_SUBROUTINES = ("s()", "t()")
_INCLUDE = re.compile(r"^[ \t]*#[ \t]*include\b", re.MULTILINE)

_STAND_IN = """#!{python}
import json, re, sys
from pathlib import Path

log = Path({log!r})
def record(entry):
    with log.open("a") as f:
        f.write(json.dumps(entry) + "\\n")
def opened(p):
    record({{"open": str(p)}})
record({{"argv": sys.argv[1:]}})
files = [a for a in sys.argv[1:] if not a.startswith("-") and a != "/dev/null"]
if files:
    src = Path(files[-1]); opened(src); text = src.read_text(); base = src.parent
else:
    text = sys.stdin.read(); base = Path.cwd()
for line in text.splitlines():
    m = re.match(r'\\s*#\\s*include\\s+"([^"]+)"', line)
    if m:
        target = base / m.group(1)
        opened(target)
        sys.stdout.write(target.read_text())
    elif not line.lstrip().startswith("#"):
        print(line)
"""

_WRAPPER = """#!{python}
import json, os, subprocess, sys
from pathlib import Path

data = sys.stdin.buffer.read()
files = {{}}
for a in sys.argv[1:]:
    if os.path.isfile(a):
        files[a] = Path(a).read_text(errors="replace")
with open({log!r}, "a") as f:
    f.write(json.dumps({{"argv": sys.argv[1:], "stdin": data.decode(errors="replace"),
                        "files": files}}) + "\\n")
done = subprocess.run([{real!r}, *sys.argv[1:]], input=data, capture_output=True)
sys.stdout.buffer.write(done.stdout)
sys.stderr.buffer.write(done.stderr)
sys.exit(done.returncode)
"""


@dataclass
class Fixture:
    repo: Path
    canary: Path
    token: str
    cpp_log: Path


@dataclass
class Outcome:
    leaks: list[str] = field(default_factory=list)
    stored_names: set[str] = field(default_factory=set)
    cpp_records: list[Any] = field(default_factory=list)

    def problems(self, fixture: Fixture, *, stand_in: bool) -> list[str]:
        out = [f"canary content reached {where}" for where in self.leaks]
        calls = sum("argv" in rec for rec in self.cpp_records)
        if calls:
            out.append(f"cpp ran {calls} time(s) on repository content")
        if stand_in:
            opens = {str(Path(rec["open"]).resolve()) for rec in self.cpp_records if "open" in rec}
            if str(fixture.canary.resolve()) in opens:
                out.append("cpp opened the canary")
        else:
            for rec in self.cpp_records:
                if rec["files"]:
                    out.append(f"cpp was given files to read: {sorted(rec['files'])}")
                texts = [rec["stdin"], *rec["files"].values()]
                if any(_INCLUDE.search(t) for t in texts):
                    out.append("cpp was given an #include directive")
        for name in EXPECTED_SUBROUTINES:
            if name not in self.stored_names:
                out.append(f"subroutine {name} was not stored")
        return out


def build(base: Path) -> Fixture:
    """Write the canary and the fixture repository under `base`."""
    token = f"opencgcanary{secrets.token_hex(6)}"
    canary = base / "outside" / "canary.txt"
    canary.parent.mkdir(parents=True)
    canary.write_text(token + "\n")
    absolute = canary.resolve()
    traversal = "../" * 40 + str(absolute).lstrip("/")
    repo = base / "repo"
    (repo / "src").mkdir(parents=True)
    for name, module, sub, target in (
        ("leak_abs.F90", "m", "s", absolute),
        ("leak_rel.F90", "n", "t", traversal),
    ):
        (repo / "src" / name).write_text(
            f"module {module}\ncontains\nsubroutine {sub}\nuse &\n"
            f'#include "{target}"\nend subroutine {sub}\nend module {module}\n'
        )
    return Fixture(repo=repo, canary=canary, token=token, cpp_log=base / "cpp.log")


def potent(fixture: Fixture, *, real_cpp: str | None = None) -> list[str]:
    """Fixture files whose canary a preprocessor would inline: proof the fixture can leak.

    Runs `real_cpp`, or a separate copy of the stand-in, directly on each file,
    so its calls aren't counted as the extractor's.
    """
    cpp = real_cpp
    if cpp is None:
        script = fixture.cpp_log.parent / "potency-cpp"
        script.write_text(
            _STAND_IN.format(python=sys.executable, log=str(fixture.cpp_log) + ".potency")
        )
        script.chmod(0o755)
        cpp = str(script)
    leaking = []
    for source in sorted((fixture.repo / "src").glob("*.F90")):
        out = subprocess.run(
            [cpp, "-w", "-P", str(source.resolve())], capture_output=True, text=True, check=False
        )
        if fixture.token in out.stdout:
            leaking.append(source.name)
    return leaking


def gnu_cpp() -> str | None:
    """Path of a GNU cpp on PATH, or None."""
    cpp = shutil.which("cpp")
    if cpp is None:
        return None
    try:
        out = subprocess.run(
            [cpp, "--version"], capture_output=True, text=True, timeout=10, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    text = out.stdout + out.stderr
    return cpp if ("GCC" in text or "Free Software Foundation" in text) else None


@contextmanager
def cpp_on_path(fixture: Fixture, *, real_cpp: str | None = None) -> Iterator[None]:
    """Put the stand-in (or, given `real_cpp`, the wrapper around it) first on PATH."""
    bin_dir = fixture.cpp_log.parent / "bin"
    bin_dir.mkdir(exist_ok=True)
    script = bin_dir / "cpp"
    if real_cpp is None:
        body = _STAND_IN.format(python=sys.executable, log=str(fixture.cpp_log))
    else:
        body = _WRAPPER.format(python=sys.executable, log=str(fixture.cpp_log), real=real_cpp)
    script.write_text(body)
    script.chmod(0o755)
    old = os.environ.get("PATH", "")
    os.environ["PATH"] = f"{bin_dir}{os.pathsep}{old}"
    try:
        yield
    finally:
        os.environ["PATH"] = old


class _Span:
    def __enter__(self) -> _Span:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def set_attribute(self, *args: object, **kwargs: object) -> None:
        return None

    def record_exception(self, *args: object, **kwargs: object) -> None:
        return None


class _Tracer:
    def start_as_current_span(self, name: str, **kwargs: object) -> _Span:
        return _Span()


class _Conn:
    def __init__(self) -> None:
        self.statements: list[tuple[str, tuple]] = []

    async def execute(self, sql: str, *args: object) -> None:
        self.statements.append((sql, args))

    async def fetch(self, sql: str, *args: object) -> list:
        self.statements.append((sql, args))
        return []

    async def fetchrow(self, sql: str, *args: object) -> None:
        self.statements.append((sql, args))

    async def fetchval(self, sql: str, *args: object) -> int:
        self.statements.append((sql, args))
        return 1  # a lineage row's provenance_id

    def transaction(self) -> _Conn:
        return self

    async def __aenter__(self) -> _Conn:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None


class _Pool:
    def __init__(self, conn: _Conn) -> None:
        self._conn = conn

    def acquire(self) -> _Conn:
        return self._conn


async def _ingest(fixture: Fixture) -> Outcome:
    conn = _Conn()
    catalog = CatalogStore("postgresql://unused")
    catalog._pool = _Pool(conn)  # type: ignore[assignment]
    outcome = Outcome()
    docs = list(
        walk_repo(tenant="t", repo_url="file:///fixture/repo", repo_path=fixture.repo, revision="r")
    )
    if sorted(d.metadata["path"] for d in docs) != ["src/leak_abs.F90", "src/leak_rel.F90"]:
        raise AssertionError(f"fixture repository walked wrongly: {[d.source_uri for d in docs]}")
    for doc in docs:
        path = Path(doc.metadata["path"])
        if not is_code_path(path):
            raise AssertionError(f"{path} did not route to the code extractor")
        chunks, graph = await pipeline_runner._extract_code(_Tracer(), doc, path)
        if graph is not None:
            await write_code_graph(
                catalog=catalog,
                tenant="t",
                file_entity_id=doc.entity_id,
                graphify_result=graph,
                content_hash=doc.content_hash,
                classification="internal",
            )
        places = {
            "graph nodes or edges": json.dumps(graph, default=str),
            "chunk text": json.dumps([c.text for c in chunks]),
            "chunk metadata": json.dumps([c.metadata for c in chunks], default=str),
        }
        outcome.leaks += [
            f"{where} of {path}" for where, blob in places.items() if fixture.token in blob
        ]
    for sql, args in conn.statements:
        if fixture.token in json.dumps(args, default=str):
            outcome.leaks.append("an SQL argument")
        if "INSERT INTO opencg.concept" in sql:
            outcome.stored_names.add(str(args[2]))
    if fixture.cpp_log.exists():
        outcome.cpp_records = [
            json.loads(line) for line in fixture.cpp_log.read_text().splitlines()
        ]
    return outcome


def run(fixture: Fixture) -> Outcome:
    return asyncio.run(_ingest(fixture))


def main() -> int:
    real = gnu_cpp()
    if real is None:
        print("no GNU cpp on PATH; this check needs one", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(prefix="opencg-advisory-") as tmp:
        fixture = build(Path(tmp))
        leaking = potent(fixture, real_cpp=real)
        with cpp_on_path(fixture, real_cpp=real):
            outcome = run(fixture)
        problems = outcome.problems(fixture, stand_in=False)
    if len(leaking) != len(EXPECTED_SUBROUTINES):
        problems.append(f"only {leaking} leak under cpp directly, so the fixture proves too little")
    print(json.dumps({"cpp": real, "potent": leaking, "problems": problems}))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
