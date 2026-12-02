"""Tests for `fixture_prune` in tests/smoke/lib.sh (run by `make test-scripts`).

No Docker: COMPOSE is replaced by a fake `docker` (below) that answers the
prune's `exec` calls from a JSON state file, and a local HTTP stub plays both
the pipeline API and Qdrant. Every call lands in one event log, so the tests
check which copies are pruned and in what order.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parent.parent.parent / "tests" / "smoke" / "lib.sh"

FAKE_DOCKER = r"""
import json, os, re, sys, time

args = sys.argv[1:]
state = json.load(open(os.environ["FAKE_STATE"]))

def log(event):
    with open(os.environ["FAKE_LOG"], "a") as f:
        f.write(json.dumps([time.time_ns(), event]) + "\n")

assert args[:2] == ["exec", "-T"], args
service = args[2]
if service == "pipeline":
    print(state["tenant"]); print(state["collection_prefix"]); print(state["auth_mode"])
elif service == "ingestion":
    if args[3:5] == ["rm", "-rf"]:
        log(["rm", args[5].removeprefix("/tmp/opencg-smoke-")])
    elif state.get("ingestion_down"):
        sys.exit(1)
    else:
        for d in state["dirs"]:
            print(d)
elif service == "postgres":
    sql = args[-1]
    log(["sql", sql.split()[0:3]])
    copies = state["copies"]
    named = set(re.findall(r"'(?:Smoke catalogue|Context windows) ([A-Za-z0-9_-]+)'", sql))
    uris = set(re.findall(r"git://opencg-smoke-([A-Za-z0-9_-]+)/", sql))
    if "WITH copies AS" in sql:
        for cid, c in copies.items():
            if c.get("work", True):
                print(f"{cid}|{c['newest']}")
    elif "edge_id" in sql:
        for cid in named:
            for e in copies[cid]["edges"]:
                print(e)
    elif "FROM opencg.concept" in sql:
        for cid in named:
            for c in copies[cid]["concepts"]:
                print(c)
    elif "parent_entity_id IS NOT NULL" in sql:
        for cid in uris:
            for e in copies[cid]["chunks"]:
                print(e)
    elif "tombstoned_at IS NULL" in sql:
        for cid in uris:
            for e in copies[cid]["entities"]:
                print(e)
    else:
        sys.exit(f"unexpected SQL: {sql}")
else:
    sys.exit(f"unexpected service {service}")
"""


class Stub:
    """The pipeline API and Qdrant on one port; appends to the shared event log."""

    def __init__(self, log: Path, existing_points: set[str]):
        stub = self
        self.headers: list[dict[str, str]] = []

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _reply(self, status, payload):
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _event(self, event):
                with log.open("a") as f:
                    f.write(json.dumps([time.time_ns(), event]) + "\n")

            def _body(self):
                n = int(self.headers.get("content-length") or 0)
                return json.loads(self.rfile.read(n)) if n else None

            def do_DELETE(self):
                self._body()
                stub.headers.append(dict(self.headers))
                kind, _, obj = self.path.lstrip("/").rpartition("/")
                self._event(["delete", kind, obj])
                self._reply(200, {})

            def do_GET(self):
                self._reply(200, {"result": {}})

            def do_POST(self):
                body = self._body()
                if self.path.endswith("/points"):
                    self._reply(
                        200, {"result": [{"id": i} for i in body["ids"] if i in existing_points]}
                    )
                else:
                    for point in body["points"]:
                        existing_points.discard(point)
                        self._event(["point", point])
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


def copy(cid: str, newest: int) -> dict:
    return {
        "newest": newest,
        "edges": [f"edge-{cid}"],
        "concepts": [f"concept-{cid}-1", f"concept-{cid}-2"],
        "chunks": [f"chunk-{cid}"],
        "entities": [f"file-{cid}", f"chunk-{cid}"],
    }


@pytest.fixture
def env(tmp_path):
    fake = tmp_path / "fake_docker.py"
    fake.write_text(FAKE_DOCKER)
    log = tmp_path / "events.log"
    log.touch()
    stubs: list[Stub] = []

    def run(state: dict, *keep: str, max_age: int = 7200):
        state_file = tmp_path / "state.json"
        state_file.write_text(json.dumps(state))
        points = {c for v in state["copies"].values() for c in v["chunks"]}
        stub = Stub(log, points)
        stubs.append(stub)
        root = tmp_path / "root"  # no .env here, so lib.sh never reads the repository's
        root.mkdir(exist_ok=True)
        script = (
            f'source "{LIB}"; COMPOSE=("{sys.executable}" "{fake}"); auth_init; fixture_prune "$@"'
        )
        result = subprocess.run(
            ["bash", "-c", script, "bash", *keep],
            env={
                "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
                "OPENCG_ROOT": str(root),
                "PIPELINE_URL": stub.base,
                "QDRANT_URL": stub.base,
                "FAKE_STATE": str(state_file),
                "FAKE_LOG": str(log),
                "SMOKE_PRUNE_MAX_AGE_SECONDS": str(max_age),
            },
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        events = [e for _, e in sorted(json.loads(line) for line in log.read_text().splitlines())]
        return result, [e for e in events if e[0] != "sql"], stub

    yield run
    for stub in stubs:
        stub.close()


def state(copies: dict, dirs: list[str], **extra) -> dict:
    return {
        "tenant": "default",
        "collection_prefix": "default__",
        "auth_mode": "none",
        "copies": copies,
        "dirs": dirs,
        **extra,
    }


def test_selects_finished_copies_only(env):
    now = int(time.time())
    copies = {
        "gone": copy("gone", now - 60),  # directory missing: pruned
        "running": copy("running", now - 60),  # directory present, young: kept
        "stale": copy("stale", now - 10_000),  # directory present, too old: pruned
        "kept": copy("kept", now - 60),  # passed as KEEP_ID: kept
    }
    result, events, _ = env(state(copies, ["running", "stale", "kept"]), "kept")
    assert result.returncode == 0, result.stderr
    touched = {e[-1].rsplit("-", 1)[-1] if e[0] != "rm" else e[1] for e in events}
    touched = {t for t in touched if t in copies}
    assert touched == {"gone", "stale"}
    assert ["rm", "stale"] in events
    assert ["rm", "gone"] not in events
    assert "pruned 2 earlier fixture copies (1 past the 7200s age limit)" in result.stdout
    assert "4 entities, 4 concepts, 2 edges, 2 Qdrant points" in result.stdout


def test_steps_run_in_order_per_copy(env):
    now = int(time.time())
    result, events, _ = env(state({"old": copy("old", now - 10_000)}, ["old"]))
    assert result.returncode == 0, result.stderr
    kinds = [e[1] if e[0] == "delete" else e[0] for e in events]
    assert kinds == [
        "graph/edges",
        "graph/concepts",
        "graph/concepts",
        "point",
        "rm",
        "entities",
        "entities",
    ]


def test_no_work_no_calls(env):
    result, events, _ = env(state({}, []))
    assert result.returncode == 0, result.stderr
    assert events == []
    assert "pruned 0 earlier fixture copies" in result.stdout


def test_failed_directory_listing_changes_nothing(env):
    now = int(time.time())
    result, events, _ = env(state({"gone": copy("gone", now)}, [], ingestion_down=True))
    assert result.returncode != 0
    assert "could not list fixture directories" in result.stderr
    assert events == []


def test_open_mode_sends_no_token(env):
    now = int(time.time())
    result, _, stub = env(state({"gone": copy("gone", now)}, []))
    assert result.returncode == 0, result.stderr
    assert stub.headers and all("authorization" not in h for h in stub.headers)


def test_bad_keep_id_is_refused(env):
    result, events, _ = env(state({}, []), "bad id; drop")
    assert result.returncode == 2
    assert events == []
