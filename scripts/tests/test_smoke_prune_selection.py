"""Tests for `fixture_prune` in tests/smoke/lib.sh (run by `make test-scripts`).

No Docker: COMPOSE is replaced by a fake `docker` (below) that answers the
prune's `exec` calls from a JSON state file, and a local HTTP stub plays the
pipeline API, Qdrant and the Keycloak token endpoint. Every call lands in one
event log, so the tests check which copies are pruned, how, and in what order.

The fake evaluates the prune's SQL predicates for real: `tenant = '…'`,
`starts_with(source_uri, '…')` and the stub-concept `name IN (…)` lists, so a
broken filter in lib.sh shows up as a wrong selection.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parent.parent.parent / "tests" / "smoke" / "lib.sh"
TOKEN = "tok-secret-123"

FAKE_DOCKER = r"""
import json, os, re, sys, time

args = sys.argv[1:]
state = json.load(open(os.environ["FAKE_STATE"]))

def log(event):
    with open(os.environ["FAKE_LOG"], "a") as f:
        f.write(json.dumps([time.time_ns(), event]) + "\n")

def copy_id(uri):
    m = re.match(r"^git://opencg-smoke-([A-Za-z0-9_-]+)/", uri)
    return m.group(1) if m else None

assert args[:2] == ["exec", "-T"], args
service = args[2]
if service == "pipeline":
    if state.get("pipeline_fail"):
        sys.exit(1)
    print(state["tenant"]); print(state["collection_prefix"]); print(state["auth_mode"])
elif service == "ingestion":
    if args[3:5] == ["rm", "-rf"]:
        if state.get("rm_fails"):
            sys.exit(1)
        log(["rm", args[5].removeprefix("/tmp/opencg-smoke-")])
    elif state.get("ingestion_down"):
        sys.exit(1)
    else:
        for d in state["dirs"]:
            print(d)
elif service == "postgres":
    sql = args[-1]
    tenants = set(re.findall(r"tenant = '([^']*)'", sql))
    assert len(tenants) == 1, f"every prune query is tenant-scoped: {sql}"
    tenant = tenants.pop()
    copies = [c for c in state["copies"] if c["tenant"] == tenant]
    starts = re.findall(r"starts_with\(source_uri, '([^']*)'\)", sql)
    names = set(re.findall(r"'((?:Smoke catalogue|Context windows) [A-Za-z0-9_-]+)'", sql))
    if "WITH copies AS" in sql:
        assert starts == ["git://opencg-smoke-"], sql
        # A copy has work only through the clauses the query actually has:
        # a live entity, a live stub concept, or a live edge at one.
        live_clause = "copies.live" in sql
        concept_clause = bool(re.search(
            r"FROM opencg\.concept c\s+WHERE c\.tenant = '[^']*' AND c\.state <> 'tombstoned'", sql))
        edge_clause = "FROM opencg.relationship_edge e" in sql and "e.state <> 'tombstoned'" in sql
        if state.get("bad_row"):
            print("bad id; drop|12")
        for c in copies:
            cid = copy_id(c["uri"])
            work = ((live_clause and c["entities"]) or (concept_clause and c["concepts"])
                    or (edge_clause and c["edges"]))
            if c["uri"].startswith(starts[0]) and cid and work:
                print(f"{cid}|{c['age']}")
    elif "edge_id" in sql:
        for c in copies:
            if names & {f"Smoke catalogue {copy_id(c['uri'])}", f"Context windows {copy_id(c['uri'])}"}:
                print("\n".join(c["edges"]))
    elif "FROM opencg.concept" in sql:
        for c in copies:
            if names & {f"Smoke catalogue {copy_id(c['uri'])}", f"Context windows {copy_id(c['uri'])}"}:
                print("\n".join(c["concepts"]))
    elif "parent_entity_id IS NOT NULL" in sql:
        for c in copies:
            if any(c["uri"].startswith(s) for s in starts):
                print("\n".join(c["chunks"]))
    elif "tombstoned_at IS NULL" in sql:
        for c in copies:
            if any(c["uri"].startswith(s) for s in starts):
                print("\n".join(c["entities"]))
    else:
        sys.exit(f"unexpected SQL: {sql}")
else:
    sys.exit(f"unexpected service {service}")
"""


class Stub:
    """Pipeline API, Qdrant and the token endpoint on one port."""

    def __init__(self, log: Path, existing_points: set[str], fail_path: str | None):
        stub = self
        self.calls: list[dict] = []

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
                raw = self.rfile.read(n) if n else b""
                try:
                    return json.loads(raw) if raw else None
                except ValueError:
                    return raw.decode()

            def _record(self, body):
                call = {
                    "method": self.command,
                    "path": self.path,
                    "body": body,
                    "auth": self.headers.get("authorization"),
                    "conn": self.client_address[1],
                }
                stub.calls.append(call)
                with log.open("a") as f:
                    f.write(json.dumps([time.time_ns(), ["http", call]]) + "\n")

            def do_DELETE(self):
                body = self._body()
                self._record(body)
                if fail_path and fail_path in self.path:
                    self._reply(500, {"detail": "boom"})
                else:
                    self._reply(200, {})

            def do_GET(self):
                self._record(None)
                self._reply(200, {"result": {}})

            def do_POST(self):
                body = self._body()
                self._record(body)
                if self.path.endswith("/protocol/openid-connect/token"):
                    self._reply(200, {"access_token": TOKEN})
                elif self.path.endswith("/points"):
                    self._reply(
                        200, {"result": [{"id": i} for i in body["ids"] if i in existing_points]}
                    )
                else:
                    for point in body["points"]:
                        existing_points.discard(point)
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


def copy(
    cid: str,
    age: int,
    *,
    tenant: str = "default",
    uri: str | None = None,
    entities: int = 2,
    concepts: bool = True,
    edges: bool = True,
) -> dict:
    """A fixture copy; `age` is seconds since its newest entity changed (Postgres computes it).

    `entities`, `concepts` and `edges` are what is still live (not tombstoned).
    """
    return {
        "tenant": tenant,
        "uri": uri or f"git://opencg-smoke-{cid}/README.md",
        "age": age,
        "edges": [f"edge-{cid}"] if edges else [],
        "concepts": [f"concept-{cid}-a", f"concept-{cid}-b"] if concepts else [],
        "chunks": [f"chunk-{cid}"],
        "entities": [f"entity-{cid}-{n}" for n in range(entities)],
    }


def state(copies: list[dict], dirs: list[str], **extra) -> dict:
    return {
        "tenant": "default",
        "collection_prefix": "acme__",  # not the default, to prove it is read from the pipeline
        "auth_mode": "none",
        "copies": copies,
        "dirs": dirs,
        **extra,
    }


@pytest.fixture
def env(tmp_path):
    fake = tmp_path / "fake_docker.py"
    fake.write_text(FAKE_DOCKER)
    log = tmp_path / "events.log"
    stubs: list[Stub] = []

    def run(st: dict, *keep: str, max_age: str = "7200", fail_path: str | None = None):
        log.write_text("")
        state_file = tmp_path / "state.json"
        state_file.write_text(json.dumps(st))
        points = {c for v in st["copies"] for c in v["chunks"]}
        stub = Stub(log, points, fail_path)
        stubs.append(stub)
        root = tmp_path / "root"  # no .env here, so lib.sh never reads the repository's
        root.mkdir(exist_ok=True)
        script = (
            f'source "{LIB}"; COMPOSE=("{sys.executable}" "{fake}"); '
            'auth_init; trap auth_cleanup EXIT; fixture_prune "$@"'
        )
        result = subprocess.run(
            ["bash", "-c", script, "bash", *keep],
            env={
                "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
                "OPENCG_ROOT": str(root),
                "PIPELINE_URL": stub.base,
                "QDRANT_URL": stub.base,
                "KEYCLOAK_URL": stub.base,
                "OPENCG__SMOKE__CLIENT_SECRET": "client-secret",
                "FAKE_STATE": str(state_file),
                "FAKE_LOG": str(log),
                "SMOKE_PRUNE_MAX_AGE_SECONDS": max_age,
            },
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        events = [e for _, e in sorted(json.loads(line) for line in log.read_text().splitlines())]
        return result, events, stub

    yield run
    for stub in stubs:
        stub.close()


def deletes(stub: Stub, kind: str) -> list[str]:
    return [
        c["path"].rsplit("/", 1)[1]
        for c in stub.calls
        if c["method"] == "DELETE" and c["path"].startswith(f"/{kind}/")
    ]


def pruned_copies(stub: Stub) -> set[str]:
    """Copies with any entity tombstoned (entity IDs are entity-<copy>-<n>)."""
    return {re.fullmatch(r"entity-(.+)-\d+", e).group(1) for e in deletes(stub, "entities")}


# --- selection -----------------------------------------------------------------


def test_selects_finished_copies_only(env):
    copies = [
        copy("gone", 60),  # directory missing: pruned
        copy("running", 60),  # directory present, young: left
        copy("stale", 10_000),  # directory present, past max age: pruned
        copy("keep-gone", 60),  # kept, directory missing: left
        copy("keep-stale", 10_000),  # kept, directory past max age: left
    ]
    result, events, stub = env(
        state(copies, ["running", "stale", "keep-stale"]), "keep-gone", "keep-stale"
    )
    assert result.returncode == 0, result.stderr
    assert pruned_copies(stub) == {"gone", "stale"}
    assert sorted(deletes(stub, "graph/edges")) == ["edge-gone", "edge-stale"]
    assert sorted(deletes(stub, "graph/concepts")) == [
        "concept-gone-a",
        "concept-gone-b",
        "concept-stale-a",
        "concept-stale-b",
    ]
    assert [e for e in events if e[0] == "rm"] == [["rm", "stale"]]
    assert "pruned 2 earlier fixture copies (1 past the 7200s age limit)" in result.stdout
    assert "4 entities, 4 concepts, 2 edges, 2 Qdrant points" in result.stdout


def test_leaves_other_tenants_and_non_fixture_sources(env):
    copies = [
        copy("gone", 60),
        copy("other", 60, tenant="other-tenant"),
        copy("demo", 60, uri="git://opencg-demo-wealth-public/policy.md"),
        copy("corpus", 60, uri="git://opencg-corpus-hr-internal/doc.md"),
    ]
    result, _, stub = env(state(copies, []))
    assert result.returncode == 0, result.stderr
    assert pruned_copies(stub) == {"gone"}
    assert deletes(stub, "graph/edges") == ["edge-gone"]
    assert sorted(deletes(stub, "graph/concepts")) == ["concept-gone-a", "concept-gone-b"]


@pytest.mark.parametrize(
    ("keep", "dirs", "expected"),
    [
        (["abc"], [], {"abc-legal"}),  # base kept, its -legal copy pruned
        (["abc-legal"], [], {"abc"}),  # the reverse
        ([], ["abc"], {"abc-legal"}),  # base running, -legal finished
        ([], ["abc-legal"], {"abc"}),
    ],
)
def test_prefix_colliding_ids_are_kept_apart(env, keep, dirs, expected):
    copies = [copy("abc", 60), copy("abc-legal", 60)]
    result, _, stub = env(state(copies, dirs), *keep)
    assert result.returncode == 0, result.stderr
    assert pruned_copies(stub) == expected
    (only,) = expected
    assert deletes(stub, "graph/edges") == [f"edge-{only}"]


def test_no_work_no_calls(env):
    result, events, stub = env(state([], []))
    assert result.returncode == 0, result.stderr
    assert stub.calls == []
    assert events == []
    assert "pruned 0 earlier fixture copies" in result.stdout


# --- order, payloads, paths ------------------------------------------------------


def test_steps_run_in_order_with_payloads_and_paths(env):
    result, events, _ = env(state([copy("old", 10_000)], ["old"]))
    assert result.returncode == 0, result.stderr
    steps = []
    for event in events:
        if event[0] == "rm":
            steps.append(("rm", event[1]))
            continue
        call = event[1]
        steps.append((call["method"], call["path"], call["body"]))
    assert steps == [
        ("DELETE", "/graph/edges/edge-old", {"reason": "smoke: prune earlier runs"}),
        ("DELETE", "/graph/concepts/concept-old-a", {"reason": "smoke: prune earlier runs"}),
        ("DELETE", "/graph/concepts/concept-old-b", {"reason": "smoke: prune earlier runs"}),
        ("GET", "/collections/acme__git", None),
        (
            "POST",
            "/collections/acme__git/points",
            {"ids": ["chunk-old"], "with_payload": False, "with_vector": False},
        ),
        ("POST", "/collections/acme__git/points/delete?wait=true", {"points": ["chunk-old"]}),
        ("rm", "old"),
        ("DELETE", "/entities/entity-old-0", None),
        ("DELETE", "/entities/entity-old-1", None),
    ]


def test_round_and_batch_boundaries(env):
    # 30 copies of 10 entities: a round of 25 (250 entity calls, so batches of
    # 200 and 50) and a round of 5 (50 calls).
    copies = [copy(f"c{n:02d}", 60 - n, entities=10) for n in range(30)]
    result, _, stub = env(state(copies, []))
    assert result.returncode == 0, result.stderr
    assert "pruned 30 earlier fixture copies" in result.stdout
    assert "300 entities, 60 concepts, 30 edges, 30 Qdrant points" in result.stdout
    entity_calls = [c for c in stub.calls if c["path"].startswith("/entities/")]
    batches: list[int] = []
    previous = None
    for call in entity_calls:  # one prune.py run per batch, one connection each
        if call["conn"] != previous:
            batches.append(0)
        batches[-1] += 1
        previous = call["conn"]
    assert batches == [200, 50, 50]
    # Every copy of round one has its graph and points done before any entity
    # of round one, and round two starts after round one's entities.
    order = [c["path"] for c in stub.calls]
    first_entity = order.index("/entities/entity-c00-0")
    assert order.index("/graph/edges/edge-c24") < first_entity
    assert order.index("/graph/edges/edge-c25") > order.index("/entities/entity-c24-9")


# --- failures ---------------------------------------------------------------------


def test_failed_directory_listing_changes_nothing(env):
    result, events, stub = env(state([copy("gone", 0)], [], ingestion_down=True))
    assert result.returncode != 0
    assert "could not list fixture directories" in result.stderr
    assert stub.calls == [] and events == []


def test_server_error_partway_stops_before_entities(env):
    copies = [copy("a", 60), copy("b", 60)]
    result, _, stub = env(state(copies, []), fail_path="/graph/concepts/concept-b-a")
    assert result.returncode != 0
    assert "HTTP 500" in result.stderr
    assert deletes(stub, "entities") == []
    assert not any("/points" in c["path"] for c in stub.calls)


def test_failed_directory_removal_stops_before_entities(env):
    result, _, stub = env(state([copy("stale", 10_000)], ["stale"], rm_fails=True))
    assert result.returncode != 0
    assert "could not remove /tmp/opencg-smoke-stale" in result.stderr
    assert deletes(stub, "entities") == []


def test_unexpected_row_changes_nothing(env):
    result, events, stub = env(state([copy("gone", 0)], [], bad_row=True))
    assert result.returncode == 1
    assert "unexpected row" in result.stderr
    assert stub.calls == [] and events == []


@pytest.mark.parametrize("max_age", ["2h", "-5", "1.5", " 60"])
def test_bad_max_age_is_refused(env, max_age):
    result, events, stub = env(state([copy("gone", 0)], []), max_age=max_age)
    assert result.returncode == 2
    assert "SMOKE_PRUNE_MAX_AGE_SECONDS must be a whole number" in result.stderr
    assert stub.calls == [] and events == []


def test_bad_keep_id_is_refused(env):
    result, events, stub = env(state([], []), "bad id; drop")
    assert result.returncode == 2
    assert stub.calls == [] and events == []


# --- auth --------------------------------------------------------------------------


def test_open_mode_sends_no_token(env):
    result, _, stub = env(state([copy("gone", 0)], []))
    assert result.returncode == 0, result.stderr
    assert not any("/protocol/openid-connect/token" in c["path"] for c in stub.calls)
    assert all(c["auth"] is None for c in stub.calls)


def test_oidc_mode_sends_the_token_and_never_prints_it(env):
    result, _, stub = env(state([copy("gone", 0)], [], auth_mode="oidc"))
    assert result.returncode == 0, result.stderr
    token_calls = [c for c in stub.calls if c["path"].endswith("/protocol/openid-connect/token")]
    assert token_calls and token_calls[0]["path"] == "/realms/opencg/protocol/openid-connect/token"
    api_calls = [c for c in stub.calls if c["method"] == "DELETE"]
    assert api_calls and all(c["auth"] == f"Bearer {TOKEN}" for c in api_calls)
    # Qdrant needs no token, and the token never reaches the output.
    assert all(c["auth"] is None for c in stub.calls if c["path"].startswith("/collections/"))
    assert TOKEN not in result.stdout and TOKEN not in result.stderr


# --- the work predicate ------------------------------------------------------------


def test_work_comes_from_live_entities_concepts_or_edges(env):
    copies = [
        copy("entity-only", 60, concepts=False, edges=False),
        copy("concept-only", 60, entities=0, edges=False),
        copy("edge-only", 60, entities=0, concepts=False),
        copy("done", 60, entities=0, concepts=False, edges=False),  # fully pruned
    ]
    result, _, stub = env(state(copies, []))
    assert result.returncode == 0, result.stderr
    assert "pruned 3 earlier fixture copies" in result.stdout
    assert pruned_copies(stub) == {"entity-only"}
    assert sorted(deletes(stub, "graph/concepts")) == [
        "concept-concept-only-a",
        "concept-concept-only-b",
    ]
    assert deletes(stub, "graph/edges") == ["edge-edge-only"]
    lookups = [c["body"]["ids"] for c in stub.calls if c["path"].endswith("/points")]
    looked_up = {i for ids in lookups for i in ids}
    assert looked_up == {"chunk-entity-only", "chunk-concept-only", "chunk-edge-only"}


# --- settings from the running pipeline ----------------------------------------------


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"pipeline_fail": True}, "could not read the pipeline's settings"),
        ({"tenant": "bad'tenant"}, "unexpected tenant"),
        ({"tenant": ""}, "unexpected tenant"),
        ({"collection_prefix": "acme git "}, "unexpected collection"),
        ({"auth_mode": "kerberos"}, "unexpected auth mode"),
    ],
    ids=["exec-fails", "quote-in-tenant", "empty-tenant", "bad-prefix", "bad-auth-mode"],
)
def test_bad_pipeline_settings_change_nothing(env, override, message):
    result, events, stub = env(state([copy("gone", 60)], [], **override))
    assert result.returncode == 1
    assert message in result.stderr
    assert stub.calls == [] and events == []
