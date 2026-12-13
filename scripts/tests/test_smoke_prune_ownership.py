"""`fixture_prune` (tests/smoke/lib.sh) against a real Postgres: it prunes only
what a fixture copy provably owns (isolate-smoke-fixtures, design D7).

The SQL runs in a throwaway container of the project's Postgres image
(`opencg/postgres-age:local`, or SMOKE_PRUNE_PG_IMAGE), initialised from this
checkout's infra/postgres/init, with no published port. A fake `docker`
forwards the prune's Postgres calls to it; a local HTTP stub plays the pipeline
API (tombstoning rows the way its delete routes do) and Qdrant. The test is
skipped where Docker or the image is missing.

The stack holds two registered fixture copies, next to rows that only look like
one: a real repository named `opencg-smoke-tests`, a fixture ID reused by a
real repository at another commit, a stub-named concept first seen in a user's
document, a copy's stub concept linked to a user's document (by a live or a
tombstoned edge), an edge with evidence from both, and a registered copy in
another tenant. After the prune, exactly the copies' rows have changed.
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


def qdrant_matches(point_id: str, payload: dict, condition: dict) -> bool:
    """Evaluate the subset of Qdrant's filter language prune.py uses."""
    if "must" in condition:
        return all(qdrant_matches(point_id, payload, c) for c in condition["must"])
    if "should" in condition:
        return any(qdrant_matches(point_id, payload, c) for c in condition["should"])
    if "has_id" in condition:
        return point_id in condition["has_id"]
    return payload.get(condition["key"]) == condition["match"]["value"]


class Stub:
    """The pipeline's three delete routes (tombstones in the container) and Qdrant.

    `points` maps point ID to payload ({"text", "tenant"}), as ingestion writes it.
    """

    def __init__(self, container: str, points: dict[str, dict], reingest: set[str] = frozenset()):
        stub = self
        self.calls: list[tuple[str, str]] = []
        self.points = points
        tables = {
            # As catalog.tombstone does: updated_at is left alone and returned.
            "entities": (
                "opencg.entity",
                "entity_id",
                "tombstoned_at = COALESCE(tombstoned_at, now())",
            ),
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
                if row_id in reingest:
                    # A real repository with the copy's name and path is
                    # ingested just before this tombstone (as catalog.insert_entity
                    # upserts it: same ID, new commit, new updated_at).
                    psql(
                        container,
                        f"UPDATE opencg.entity SET source_revision = '{sha('real')}',"
                        f" body = 'real body', updated_at = now(), tombstoned_at = NULL"
                        f" WHERE entity_id = '{row_id}'",
                    )
                # The fields of the route's reply the prune reads.
                fields = "'updated_at', updated_at"
                if kind == "entities":
                    fields += ", 'source_uri', source_uri"
                row = psql(
                    container,
                    f"UPDATE {table} SET {change} WHERE {key} = '{row_id}'"
                    f" RETURNING json_build_object({fields})",
                )
                self._reply(200, json.loads(row.splitlines()[0]))

            def do_GET(self):
                stub.calls.append(("GET", self.path))
                self._reply(200, {"result": {}})

            def do_POST(self):
                body = self._body()
                stub.calls.append(("POST", self.path))
                if self.path.endswith("/points"):
                    found = [
                        {"id": i, "payload": stub.points[i]}
                        for i in body["ids"]
                        if i in stub.points
                    ]
                    self._reply(200, {"result": found})
                else:
                    for point_id in [
                        i for i, pl in stub.points.items() if qdrant_matches(i, pl, body["filter"])
                    ]:
                        del stub.points[point_id]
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
    # A second registered copy.
    ("own2", "default", "git://opencg-smoke-own2/README.md", sha("own2"), None),
    ("own2#0", "default", "git://opencg-smoke-own2/README.md#chunk=0", sha("own2"), "own2"),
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
REGISTERED = [
    ("own", sha("own")),
    ("own2", sha("own2")),
    ("reused", sha("fixture-reused")),
    ("other", sha("other")),
]

# (name, tenant, concept name, first seen in)
CONCEPTS = [
    # First seen in the copy, but the `mixed` edge links it to a user's document.
    ("own-a", "default", "Smoke catalogue own", "own#0"),
    # The copy's other stub name, but a user's document wrote it first.
    ("own-b", "default", "Context windows own", "user#0"),
    # A stub-shaped name for an ID that was never registered.
    ("unregistered", "default", "Smoke catalogue own-legal", "user#0"),
    # The second copy's: the first is its alone; the second is linked to a
    # user's document by an edge that is already tombstoned.
    ("own2-a", "default", "Smoke catalogue own2", "own2#0"),
    ("own2-b", "default", "Context windows own2", "own2#0"),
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
    ("own2-ab", "default", "related_to", "own2-a", "own2-b", ["own2#0"]),
    ("own2-b-user", "default", "mentions", "own2-b", "payments", ["user#0"]),
    ("tests-ab", "default", "related_to", "tests-a", "tests-b", ["tests#0"]),
    ("reused-pay", "default", "related_to", "reused-a", "payments", ["reused#0"]),
    ("other-ab", "other", "related_to", "other-a", "other-b", ["other#0"]),
]

TOMBSTONED_EDGES = {"own2-b-user"}

PRUNED_ENTITIES = {"own", "own#0", "own#1", "own2", "own2#0"}
PRUNED_CONCEPTS = {"own2-a"}
PRUNED_EDGES = {"own-ab", "own-to-payments", "own2-ab"}


def seed(container: str) -> None:
    psql(
        container,
        # The cascade reaches the append-only understanding_rating, whose
        # TRUNCATE trigger the replica role skips for this session only.
        "SET session_replication_role = replica;"
        " TRUNCATE opencg.relationship_evidence, opencg.relationship_edge, opencg.concept,"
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
        "INSERT INTO opencg.relationship_evidence (edge_id, entity_id, tenant) VALUES "
        + ", ".join(
            f"('{uid(n)}', '{uid(e)}', '{t}')" for n, t, *_, evidence in EDGES for e in evidence
        ),
    )
    psql(
        container,
        "UPDATE opencg.relationship_edge SET state = 'tombstoned', tombstoned_at = now()"
        " WHERE edge_id IN (" + ", ".join(f"'{uid(n)}'" for n in TOMBSTONED_EDGES) + ")",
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
    tenant_of = {n: t for n, t, *_ in ENTITIES}
    stub = Stub(
        container, {uid(n): {"text": f"body of {n}", "tenant": tenant_of[n]} for n in chunks}
    )
    try:
        register = " && ".join(f"fixture_register {i} {rev}" for i, rev in REGISTERED)
        result = run(tmp_path, container, stub, register)
        assert result.returncode == 0, result.stderr
        before = snapshot(container)

        result = run(tmp_path, container, stub, "fixture_prune")
        assert result.returncode == 0, result.stderr
        assert "pruned 2 earlier fixture copies" in result.stdout, result.stdout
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
        assert set(stub.points) == {uid(n) for n in chunks - {"own#0", "own#1", "own2#0"}}

        # Nothing left to do: a second prune changes nothing and calls nothing.
        stub.calls.clear()
        again = run(tmp_path, container, stub, "fixture_prune")
        assert again.returncode == 0, again.stderr
        assert "pruned 0 earlier fixture copies" in again.stdout
        assert stub.calls == []
        assert snapshot(container) == after
    finally:
        stub.close()


def test_an_entity_ingested_again_during_the_prune_stops_it(tmp_path, container):
    seed(container)
    stub = Stub(container, {}, reingest={uid("own2")})
    try:
        register = " && ".join(f"fixture_register {i} {rev}" for i, rev in REGISTERED)
        assert run(tmp_path, container, stub, register).returncode == 0
        result = run(tmp_path, container, stub, "fixture_prune")
        assert result.returncode == 1
        assert f"git://opencg-smoke-own2/README.md ({uid('own2')}) was written again" in (
            result.stderr
        )
        # Nothing after it was tombstoned.
        rows = psql(
            container,
            "SELECT source_uri FROM opencg.entity WHERE tombstoned_at IS NOT NULL ORDER BY 1",
        ).splitlines()
        assert "git://opencg-smoke-own2/README.md" in rows
        after = sorted(uid(n) for n in PRUNED_ENTITIES)
        last = after.index(uid("own2"))
        tombstoned = set(
            psql(
                container, "SELECT entity_id FROM opencg.entity WHERE tombstoned_at IS NOT NULL"
            ).splitlines()
        )
        assert tombstoned == set(after[: last + 1])
    finally:
        stub.close()


def test_registering_is_idempotent_and_checks_the_commit(tmp_path, container):
    seed(container)
    stub = Stub(container, {})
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


def readme(stamp: str | None, *, amber: bool = True) -> str:
    """A README body like the fixture's, as an old or a current version stamped it."""
    lines = ["# openCG smoke knowledge", ""]
    if stamp:
        lines += [f"Smoke run: {stamp}", ""]
    if amber:
        lines += ["The amber-context protocol improves context windows by selecting concise"]
    lines += ["private knowledge before an AI tool answers."]
    return "\n".join(lines) + "\n"


# (copy, tenant, files: {path: README body or None}). Only `legacy` and
# `legacy-tok` look exactly like a fixture copy.
LEGACY = [
    ("legacy", "default", {"README.md": readme("legacy"), "context_tools.py": None}),
    ("legacy-tok", "default", {"README.md": readme("legacy-tok (token smklegacytok0a1b2c3d4e)")}),
    ("extra", "default", {"README.md": readme("extra"), "src/app.py": None}),
    ("nostamp", "default", {"README.md": readme(None)}),
    ("otherid", "default", {"README.md": readme("someone-else")}),
    ("noamber", "default", {"README.md": readme("noamber", amber=False)}),
    ("elsewhere", "other", {"README.md": readme("elsewhere")}),
    ("known", "default", {"README.md": readme("known")}),
]


def seed_legacy(container: str) -> None:
    psql(
        container,
        # The cascade reaches the append-only understanding_rating, whose
        # TRUNCATE trigger the replica role skips for this session only.
        "SET session_replication_role = replica;"
        " TRUNCATE opencg.relationship_evidence, opencg.relationship_edge, opencg.concept,"
        " opencg.entity CASCADE; DROP SCHEMA IF EXISTS opencg_smoke CASCADE;",
    )
    rows = []
    for copy_id, tenant, files in LEGACY:
        prefix = f"git://opencg-smoke-{copy_id}/"
        for path, readme_body in files.items():
            name = f"{copy_id}/{path}"
            body = readme_body or f"body of {name}"
            for suffix, parent in (("", "NULL"), ("#chunk=0", f"'{uid(name)}'")):
                rows.append(
                    f"('{uid(name + suffix)}', '{tenant}', 'git', '{prefix}{path}{suffix}',"
                    f" '{sha(copy_id)}', {parent}, $b${body}$b$, '{sha(name)}',"
                    " now() - interval '3 hours')"
                )
    psql(
        container,
        "INSERT INTO opencg.entity (entity_id, tenant, source, source_uri, source_revision,"
        " parent_entity_id, body, content_hash, updated_at) VALUES " + ", ".join(rows),
    )


def test_adopt_registers_only_copies_that_look_exactly_like_the_fixture(tmp_path, container):
    seed_legacy(container)
    stub = Stub(container, {})
    try:
        known = run(tmp_path, container, stub, f"fixture_register known {sha('known')}")
        assert known.returncode == 0, known.stderr

        result = run(tmp_path, container, stub, "fixture_adopt --yes")
        assert result.returncode == 0, result.stderr
        assert "adopted 2 fixture copies" in result.stdout, result.stdout
        rows = psql(
            container, "SELECT fixture_id, revision FROM opencg_smoke.fixture_copy ORDER BY 1"
        ).splitlines()
        assert rows == [f"{i}|{sha(i)}" for i in ("known", "legacy", "legacy-tok")]

        again = run(tmp_path, container, stub, "fixture_adopt --yes")
        assert "adopted 0 fixture copies: none was made before the registry" in again.stdout

        pruned = run(tmp_path, container, stub, "fixture_prune")
        assert pruned.returncode == 0, pruned.stderr
        assert "pruned 3 earlier fixture copies" in pruned.stdout, pruned.stdout
        live = psql(
            container,
            "SELECT DISTINCT substring(source_uri FROM '^git://opencg-smoke-([^/]+)/')"
            " FROM opencg.entity WHERE tombstoned_at IS NULL ORDER BY 1",
        ).splitlines()
        assert live == ["elsewhere", "extra", "noamber", "nostamp", "otherid"]
    finally:
        stub.close()
