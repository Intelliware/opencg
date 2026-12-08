"""`fixture_prune` (tests/smoke/lib.sh) against a real Postgres: it prunes only
what a fixture copy provably owns (isolate-smoke-fixtures, design D7).

The SQL runs in a throwaway container of the project's Postgres image
(`opencg/postgres-age:local`, or SMOKE_PRUNE_PG_IMAGE), initialised from this
checkout's infra/postgres/init, with no published port. A fake `docker`
forwards the prune's Postgres calls to it; a local HTTP stub plays the pipeline
API (tombstoning rows the way its delete routes do) and Qdrant. The test is
skipped where Docker or the image is missing.

The stack holds one registered fixture copy, next to rows that only look like
one: a real repository named `opencg-smoke-tests`, a fixture ID reused by a
real repository at another commit, a stub-named concept first seen in a user's
document, an edge with evidence from both, and a registered copy in another
tenant. After the prune, exactly the copy's rows have changed.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
LIB = REPO / "tests" / "smoke" / "lib.sh"
IMAGE = os.environ.get("SMOKE_PRUNE_PG_IMAGE", "opencg/postgres-age:local")


def _image_available() -> bool:
    if not shutil.which("docker"):
        return False
    inspect = subprocess.run(
        ["docker", "image", "inspect", IMAGE], capture_output=True, check=False
    )
    return inspect.returncode == 0


pytestmark = pytest.mark.skipif(
    not _image_available(), reason=f"needs Docker and the {IMAGE} image (make up-d builds it)"
)

PSQL = 'exec psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tA -F "|" -c "$1"'

FAKE_DOCKER = r"""
import json, os, subprocess, sys

args = sys.argv[1:]
state = json.load(open(os.environ["FAKE_STATE"]))
assert args[:2] == ["exec", "-T"], args
service, rest = args[2], args[3:]
if service == "postgres":
    run = ["docker", "exec", "-i", state["container"], *rest]
    sys.exit(subprocess.run(run, stdin=subprocess.DEVNULL).returncode)
elif service == "pipeline" and rest[:2] == ["python3", "-c"]:
    sys.exit(subprocess.run([sys.executable, "-c", rest[2], *rest[3:]]).returncode)
elif service == "pipeline" and rest[:2] == ["sh", "-c"]:
    pass  # kill_prune_helpers
elif service == "pipeline":
    print("default"); print("default__"); print(state["qdrant_url"]); print("none")
elif service == "ingestion":
    if rest[:2] != ["rm", "-rf"]:
        print("\n".join(state["dirs"]))
else:
    sys.exit(f"unexpected service {service}")
"""


def psql(container: str, sql: str) -> str:
    result = subprocess.run(
        ["docker", "exec", "-i", container, "sh", "-c", PSQL, "sh", sql],
        capture_output=True,
        text=True,
        check=False,
        stdin=subprocess.DEVNULL,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


@pytest.fixture(scope="module")
def container():
    name = f"opencg-prune-test-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    subprocess.run(
        [
            "docker", "run", "-d", "--rm", "--name", name,
            "--label", "opencg.test=smoke-prune-ownership",
            "-e", "POSTGRES_USER=opencg", "-e", "POSTGRES_DB=opencg",
            # No port is published, so nothing outside the container can connect.
            "-e", "POSTGRES_HOST_AUTH_METHOD=trust",
            "-v", f"{REPO / 'infra' / 'postgres' / 'init'}:/docker-entrypoint-initdb.d:ro",
            IMAGE,
        ],
        check=True,
        capture_output=True,
    )  # fmt: skip
    try:
        deadline = time.monotonic() + 120
        while True:
            logs = subprocess.run(
                ["docker", "logs", name], capture_output=True, text=True, check=False
            ).stdout
            ready = subprocess.run(
                ["docker", "exec", name, "pg_isready", "-U", "opencg", "-d", "opencg"],
                capture_output=True,
                check=False,
            )
            if "init process complete" in logs and ready.returncode == 0:
                break
            assert time.monotonic() < deadline, f"Postgres not ready:\n{logs[-2000:]}"
            time.sleep(0.5)
        yield name
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)


class Stub:
    """The pipeline's three delete routes (tombstones in the container) and Qdrant."""

    def __init__(self, container: str, points: set[str]):
        stub = self
        self.calls: list[tuple[str, str]] = []
        self.points = points
        tables = {
            "entities": ("opencg.entity", "entity_id", "tombstoned_at = now(), updated_at = now()"),
            "graph/concepts": (
                "opencg.concept",
                "concept_id",
                "state = 'tombstoned', tombstoned_at = now(), updated_at = now()",
            ),
            "graph/edges": (
                "opencg.relationship_edge",
                "edge_id",
                "state = 'tombstoned', tombstoned_at = now(), updated_at = now()",
            ),
        }

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _reply(self, status, payload):
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _body(self):
                n = int(self.headers.get("content-length") or 0)
                return json.loads(self.rfile.read(n)) if n else None

            def do_DELETE(self):
                self._body()
                stub.calls.append(("DELETE", self.path))
                kind, _, row_id = self.path.lstrip("/").rpartition("/")
                table, key, change = tables[kind]
                uuid.UUID(row_id)  # never interpolate anything else
                psql(container, f"UPDATE {table} SET {change} WHERE {key} = '{row_id}'")
                self._reply(200, {})

            def do_GET(self):
                stub.calls.append(("GET", self.path))
                self._reply(200, {"result": {}})

            def do_POST(self):
                body = self._body()
                stub.calls.append(("POST", self.path))
                if self.path.endswith("/points"):
                    found = [{"id": i} for i in body["ids"] if i in stub.points]
                    self._reply(200, {"result": found})
                else:
                    stub.points.difference_update(body["points"])
                    self._reply(200, {"result": {"status": "completed"}})

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def uid(name: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"prune-test:{name}"))


def sha(name: str) -> str:
    return hashlib.sha1(name.encode()).hexdigest()


# (name, tenant, source_uri, revision, parent name)
ENTITIES = [
    # The registered fixture copy `own`: everything it owns is pruned.
    ("own", "default", "git://opencg-smoke-own/README.md", sha("own"), None),
    ("own#0", "default", "git://opencg-smoke-own/README.md#chunk=0", sha("own"), "own"),
    ("own#1", "default", "git://opencg-smoke-own/README.md#chunk=1", sha("own"), "own"),
    # A real repository named opencg-smoke-tests: no registered commit.
    ("tests", "default", "git://opencg-smoke-tests/README.md", sha("real-tests"), None),
    (
        "tests#0",
        "default",
        "git://opencg-smoke-tests/README.md#chunk=0",
        sha("real-tests"),
        "tests",
    ),
    # A fixture ID once registered, now a real repository at another commit.
    ("reused", "default", "git://opencg-smoke-reused/README.md", sha("real-reused"), None),
    (
        "reused#0",
        "default",
        "git://opencg-smoke-reused/README.md#chunk=0",
        sha("real-reused"),
        "reused",
    ),
    # A user's own document.
    ("user", "default", "git://acme-payments/doc.md", sha("acme"), None),
    ("user#0", "default", "git://acme-payments/doc.md#chunk=0", sha("acme"), "user"),
    # A registered copy in another tenant.
    ("other", "other", "git://opencg-smoke-other/README.md", sha("other"), None),
    ("other#0", "other", "git://opencg-smoke-other/README.md#chunk=0", sha("other"), "other"),
]
REGISTERED = [("own", sha("own")), ("reused", sha("fixture-reused")), ("other", sha("other"))]

# (name, tenant, concept name, first seen in)
CONCEPTS = [
    ("own-a", "default", "Smoke catalogue own", "own#0"),
    # The copy's other stub name, but a user's document wrote it first.
    ("own-b", "default", "Context windows own", "user#0"),
    # A stub-shaped name for an ID that was never registered.
    ("unregistered", "default", "Smoke catalogue own-legal", "user#0"),
    ("tests-a", "default", "Smoke catalogue tests", "tests#0"),
    ("tests-b", "default", "Context windows tests", "tests#0"),
    ("reused-a", "default", "Smoke catalogue reused", "reused#0"),
    ("payments", "default", "Payments", "user#0"),
    ("other-a", "other", "Smoke catalogue other", "other#0"),
    ("other-b", "other", "Context windows other", "other#0"),
]

# (name, tenant, type, from, to, evidence entities)
EDGES = [
    # At the copy's concept, evidence only from the copy: the fixture wrote them.
    ("own-ab", "default", "related_to", "own-a", "own-b", ["own#0"]),
    ("own-to-payments", "default", "mentions", "own-a", "payments", ["own#1"]),
    # At the copy's concept, but a user's document supports it too.
    ("mixed", "default", "derived_from", "own-a", "payments", ["own#0", "user#0"]),
    # At the fixture-shaped concept the copy doesn't own.
    ("foreign-pay", "default", "related_to", "own-b", "payments", ["user#0"]),
    ("unregistered-pay", "default", "related_to", "unregistered", "payments", ["user#0"]),
    ("tests-ab", "default", "related_to", "tests-a", "tests-b", ["tests#0"]),
    ("reused-pay", "default", "related_to", "reused-a", "payments", ["reused#0"]),
    ("other-ab", "other", "related_to", "other-a", "other-b", ["other#0"]),
]

PRUNED_ENTITIES = {"own", "own#0", "own#1"}
PRUNED_CONCEPTS = {"own-a"}
PRUNED_EDGES = {"own-ab", "own-to-payments"}


def seed(container: str) -> None:
    psql(
        container,
        "TRUNCATE opencg.relationship_evidence, opencg.relationship_edge, opencg.concept,"
        " opencg.entity CASCADE; DROP SCHEMA IF EXISTS opencg_smoke CASCADE;",
    )
    rows = []
    for name, tenant, source_uri, revision, parent in ENTITIES:
        parent_sql = f"'{uid(parent)}'" if parent else "NULL"
        rows.append(
            f"('{uid(name)}', '{tenant}', 'git', '{source_uri}', '{revision}', {parent_sql},"
            f" 'body of {name}', '{sha(name)}', now() - interval '1 hour')"
        )
    psql(
        container,
        "INSERT INTO opencg.entity (entity_id, tenant, source, source_uri, source_revision,"
        " parent_entity_id, body, content_hash, updated_at) VALUES " + ", ".join(rows),
    )
    psql(
        container,
        "INSERT INTO opencg.concept (concept_id, tenant, name, dedupe_key, source_entity_id) VALUES "
        + ", ".join(
            f"('{uid(n)}', '{t}', '{c}', '{c.lower()}', '{uid(src)}')" for n, t, c, src in CONCEPTS
        ),
    )
    psql(
        container,
        "INSERT INTO opencg.relationship_edge (edge_id, tenant, type, from_concept_id,"
        " to_concept_id, confidence) VALUES "
        + ", ".join(
            f"('{uid(n)}', '{t}', '{kind}', '{uid(a)}', '{uid(b)}', 0.9)"
            for n, t, kind, a, b, _ in EDGES
        ),
    )
    psql(
        container,
        "INSERT INTO opencg.relationship_evidence (edge_id, entity_id) VALUES "
        + ", ".join(f"('{uid(n)}', '{uid(e)}')" for n, *_, evidence in EDGES for e in evidence),
    )


def snapshot(container: str) -> dict[str, str]:
    """Every row's state and last change, by test name."""
    names = {uid(n): n for n, *_ in ENTITIES + CONCEPTS + EDGES}
    out = {}
    for table, key, columns in [
        ("opencg.entity", "entity_id", "coalesce(tombstoned_at::text, 'live'), updated_at"),
        ("opencg.concept", "concept_id", "state, updated_at"),
        ("opencg.relationship_edge", "edge_id", "state, updated_at"),
    ]:
        for line in psql(container, f"SELECT {key}, {columns} FROM {table}").splitlines():
            row_id, rest = line.split("|", 1)
            out[f"{table}:{names[row_id]}"] = rest
    return out


def run(tmp_path: Path, container: str, stub: Stub, script: str) -> subprocess.CompletedProcess:
    fake = tmp_path / "fake_docker.py"
    fake.write_text(FAKE_DOCKER)
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"container": container, "qdrant_url": stub.base, "dirs": []}))
    root = tmp_path / "root"
    root.mkdir(exist_ok=True)
    return subprocess.run(
        ["bash", "-c", f'source "{LIB}"; COMPOSE=("{sys.executable}" "{fake}"); {script}'],
        env={
            "PATH": os.environ["PATH"],
            "OPENCG_ROOT": str(root),
            "PIPELINE_URL": stub.base,
            "QDRANT_URL": "http://127.0.0.1:9",
            "FAKE_STATE": str(state),
        },
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )


def test_prune_touches_only_what_the_fixture_owns(tmp_path, container):
    seed(container)
    chunks = {n for n, *_, parent in ENTITIES if parent}
    stub = Stub(container, {uid(n) for n in chunks})
    try:
        register = " && ".join(f"fixture_register {i} {rev}" for i, rev in REGISTERED)
        result = run(tmp_path, container, stub, register)
        assert result.returncode == 0, result.stderr
        before = snapshot(container)

        result = run(tmp_path, container, stub, "fixture_prune")
        assert result.returncode == 0, result.stderr
        assert "pruned 1 earlier fixture copies" in result.stdout, result.stdout
        after = snapshot(container)

        changed = {key for key in before if before[key] != after[key]}
        assert changed == (
            {f"opencg.entity:{n}" for n in PRUNED_ENTITIES}
            | {f"opencg.concept:{n}" for n in PRUNED_CONCEPTS}
            | {f"opencg.relationship_edge:{n}" for n in PRUNED_EDGES}
        )
        assert all(not after[f"opencg.entity:{n}"].startswith("live") for n in PRUNED_ENTITIES)
        assert all(after[f"opencg.concept:{n}"].startswith("tombstoned") for n in PRUNED_CONCEPTS)
        # Only the copy's chunk points are gone from Qdrant.
        assert stub.points == {uid(n) for n in chunks - {"own#0", "own#1"}}

        # Nothing left to do: a second prune changes nothing and calls nothing.
        stub.calls.clear()
        again = run(tmp_path, container, stub, "fixture_prune")
        assert again.returncode == 0, again.stderr
        assert "pruned 0 earlier fixture copies" in again.stdout
        assert stub.calls == []
        assert snapshot(container) == after
    finally:
        stub.close()


def test_registering_is_idempotent_and_checks_the_commit(tmp_path, container):
    seed(container)
    stub = Stub(container, set())
    try:
        ok = run(tmp_path, container, stub, f"fixture_register own {sha('own')}")
        again = run(tmp_path, container, stub, f"fixture_register own {sha('own')}")
        bad = run(tmp_path, container, stub, "fixture_register own HEAD")
        assert ok.returncode == 0 and again.returncode == 0, ok.stderr + again.stderr
        assert bad.returncode == 1 and "is not a Git commit ID" in bad.stderr
        rows = psql(container, "SELECT fixture_id, revision FROM opencg_smoke.fixture_copy")
        assert rows == f"own|{sha('own')}"
    finally:
        stub.close()
