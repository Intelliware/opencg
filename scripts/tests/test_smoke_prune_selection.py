"""Tests for `fixture_prune` in tests/smoke/lib.sh (run by `make test-scripts`).

No Docker: COMPOSE is replaced by a fake `docker` (below) that answers the
prune's `exec` calls from a JSON state file, and a local HTTP stub plays the
pipeline API, Qdrant and the Keycloak token endpoint. Every call lands in one
event log, so the tests check which copies are pruned, how, and in what order.

The fake applies the prune's SQL predicates it can see: the `tenant = '…'`
scope, the prefix filter, a round's `fixture_id IN (…)` list and each
ownership clause (registered commit, concept first seen in an owned entity,
edge evidence only from owned entities). A copy's foreign rows are returned
only when the clause that excludes them is missing, so dropping a clause from
lib.sh shows up as a wrong selection. test_smoke_prune_ownership.py runs the
same SQL against a real Postgres.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parent.parent.parent / "tests" / "smoke" / "lib.sh"
TOKEN = "tok-secret-123"
PRUNE_TOKEN = "tok-prune-456"
# QDRANT_URL (the host-published port) must never be used by the prune.
UNUSED_URL = "http://127.0.0.1:9"

FAKE_DOCKER = r"""
import json, os, re, subprocess, sys, time

args = sys.argv[1:]
if "exec" in args:  # `docker compose -f … exec …`, when run through PATH
    args = args[args.index("exec"):]
state_file = os.environ["FAKE_STATE"]
state = json.load(open(state_file))

def log(event):
    with open(os.environ["FAKE_LOG"], "a") as f:
        f.write(json.dumps([time.time_ns(), event]) + "\n")

def copy_id(uri):
    m = re.match(r"^git://opencg-smoke-([A-Za-z0-9_-]+)/", uri)
    return m.group(1) if m else None

assert args[:2] == ["exec", "-T"], args
service, rest = args[2], args[3:]
if service == "pipeline" and rest[:2] == ["python3", "-c"]:
    # prune.py, run inside the pipeline container: run the shipped code here.
    log(["qdrant-helper", rest[3:]])
    sys.exit(subprocess.run([sys.executable, "-c", rest[2], *rest[3:]]).returncode)
elif service == "pipeline" and rest[:5] == ["uv", "run", "--no-sync", "--package", "opencg-pipeline"]:
    # prune.py graph-direct needs opencg_pipeline: record what it would tombstone.
    assert rest[5:7] == ["python", "-c"] and rest[8] == "graph-direct", rest
    ids = [line.strip() for line in sys.stdin if line.strip()]
    if state.get("graph_direct_fails"):
        sys.exit(1)
    log(["graph-direct", rest[9:], ids])
    with open(os.environ["FAKE_TOMBSTONED"], "a") as f:
        f.writelines(i + "\n" for i in ids)
    print(len(ids))
elif service == "pipeline" and rest[:2] == ["sh", "-c"]:
    log(["kill-helpers", rest[3:]])
elif service == "pipeline":
    if state.get("pipeline_fail"):
        sys.exit(1)
    print(state["tenant"]); print(state["collection_prefix"])
    print(state["qdrant_url"]); print(state["auth_mode"])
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
    flat = " ".join(sql.split())
    kind = re.match(r"\s*-- prune: (\w+)", sql)
    assert kind, f"every prune query names its kind: {sql}"
    kind = kind.group(1)
    if kind == "registry":
        print("f" if state.get("no_registry") else "t")
        sys.exit(0)
    if kind == "ddl":
        log(["sql", kind])
        sys.exit(0)
    if kind in ("chunks", "edges", "concepts", "entities", "adoptable"):
        log(["sql", kind])
    tenants = set(re.findall(r"tenant = '([^']*)'", sql))
    assert len(tenants) == 1, f"every prune query is tenant-scoped: {sql}"
    tenant = tenants.pop()
    assert "starts_with(e.source_uri, 'git://opencg-smoke-')" in flat, sql
    by_commit = "AND r.revision = e.source_revision" in flat
    by_source = "JOIN opencg.concept c ON c.source_entity_id = o.entity_id" in flat
    by_evidence = (
        "AND NOT EXISTS (SELECT 1 FROM owned o WHERE o.id = k.id AND o.entity_id = v.entity_id)"
        in flat
    )
    by_links = "JOIN opencg.relationship_evidence v ON v.edge_id = e.edge_id" in flat
    only = re.search(r"AND r\.fixture_id IN \(([^)]*)\)", flat)
    only = set(re.findall(r"'([^']*)'", only.group(1))) if only else None
    limit = re.search(r"LIMIT (\d+)", flat)
    limit = int(limit.group(1)) if limit else None
    # What the pipeline stub has tombstoned so far.
    gone = set(open(os.environ["FAKE_TOMBSTONED"]).read().split())
    owned = [
        c for c in state["copies"]
        if c["tenant"] == tenant and copy_id(c["uri"])
        and (c["registered"] or not by_commit)
        and (only is None or copy_id(c["uri"]) in only)
    ]
    concepts = lambda c: [
        k for k in c["concepts"] + ([] if by_source else c["foreign_concepts"])
        + ([] if by_links else c["linked_concepts"]) if k not in gone
    ]
    edges = lambda c: [
        e for e in c["edges"] + ([] if by_evidence else c["foreign_edges"]) if e not in gone
    ]
    entities = lambda c: [e for e in c["entities"] if e not in gone]

    def rows(values):
        values = sorted(values) if "ORDER BY" in flat else list(values)
        print("\n".join(values[:limit] if limit else values))

    if kind == "select":
        # A run that makes its directory while the query runs.
        if state.get("dirs_appear"):
            state["dirs"] += state.pop("dirs_appear")
            json.dump(state, open(state_file, "w"))
        # A copy has work only through the clauses the query actually has:
        # a live entity, a live stub concept, or a live edge at one.
        live_clause = "WHERE c.live" in flat
        concept_clause = "k.state <> 'tombstoned'" in flat
        edge_clause = "s.state <> 'tombstoned'" in flat
        if state.get("bad_row"):
            print("bad id; drop|12")
        for c in owned:
            work = ((live_clause and entities(c)) or (concept_clause and concepts(c))
                    or (edge_clause and edges(c)))
            if work:
                print(f"{copy_id(c['uri'])}|{c['age']}")
    elif kind == "chunks":
        assert "json_build_object('id', entity_id::text, 'text', body)" in flat, sql
        for c in owned:
            for chunk in c["chunks"]:
                print(json.dumps({"id": chunk, "text": f"text of {chunk}"}))
    elif kind == "edges":
        rows(e for c in owned for e in edges(c))
    elif kind == "concepts":
        rows(k for c in owned for k in concepts(c))
    elif kind == "entities":
        # A run that makes its directory once the first round's entities are done.
        if state.get("dirs_appear_after_entities"):
            state["dirs"] += state.pop("dirs_appear_after_entities")
            json.dump(state, open(state_file, "w"))
        assert "(extract(epoch FROM updated_at) * 1000000)::bigint" in flat, sql
        rows(f"{e}|{os.environ['FAKE_MICROS']}" for c in owned for e in entities(c))
    elif kind == "adoptable":
        for row in state.get("adoptable", []):
            print(row)
    elif kind == "adopt":
        pairs = re.findall(r"\('([^']*)', '([^']*)'\)", flat)
        log(["adopt", pairs])
        print(len(pairs))
    else:
        sys.exit(f"unexpected SQL: {sql}")
else:
    sys.exit(f"unexpected service {service}")
"""


MICROS = 1_765_389_600_123_456
UPDATED_AT = "2025-12-10T18:00:00.123456Z"  # MICROS, as the entity delete route returns it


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
    """Pipeline API, Qdrant and the token endpoint on one port.

    Each successful tombstone is appended to `tombstoned` (the fake `docker`
    leaves those rows out of later queries, as Postgres would). `rewritten`
    entities reply with a newer updated_at: an ingest wrote them again after
    the prune's check. `hidden` graph IDs answer 404 unless the request carries
    the opencg-smoke-prune token (graph entitlement hides them from opencg-smoke).
    """

    def __init__(
        self,
        log: Path,
        existing_points: set[str],
        fail_path: str | None,
        slow_path: str | None = None,
        tombstoned: Path | None = None,
        rewritten: frozenset[str] = frozenset(),
        hidden: frozenset[str] = frozenset(),
    ):
        stub = self
        self.calls: list[dict] = []
        self.points = {i: {"text": f"text of {i}", "tenant": "default"} for i in existing_points}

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
                if slow_path and slow_path in self.path:
                    time.sleep(20)
                if fail_path and fail_path in self.path:
                    self._reply(500, {"detail": "boom"})
                    return
                row_id = self.path.rsplit("/", 1)[1]
                if (
                    row_id in hidden
                    and self.headers.get("authorization") != f"Bearer {PRUNE_TOKEN}"
                ):
                    self._reply(404, {"detail": "not found"})
                    return
                if tombstoned is not None:
                    with tombstoned.open("a") as f:
                        f.write(row_id + "\n")
                updated = "2025-12-10T18:05:00Z" if row_id in rewritten else UPDATED_AT
                self._reply(200, {"updated_at": updated, "source_uri": f"git://x/{row_id}"})

            def do_GET(self):
                self._record(None)
                self._reply(200, {"result": {}})

            def do_POST(self):
                body = self._body()
                self._record(body)
                if self.path.endswith("/protocol/openid-connect/token"):
                    prune = "client_id=opencg-smoke-prune" in str(body)
                    self._reply(200, {"access_token": PRUNE_TOKEN if prune else TOKEN})
                elif fail_path and fail_path in self.path:
                    self._reply(500, {"status": "boom"})
                elif self.path.endswith("/points"):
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


def copy(
    cid: str,
    age: int,
    *,
    tenant: str = "default",
    uri: str | None = None,
    entities: int = 2,
    concepts: bool = True,
    edges: bool = True,
    registered: bool = True,
    foreign: bool = False,
    linked: bool = False,
) -> dict:
    """A fixture copy; `age` is seconds since its newest entity changed (Postgres computes it).

    `entities`, `concepts` and `edges` are what is still live (not tombstoned).
    `registered` False: its entities are at no registered fixture commit (a real
    repository with a fixture-shaped name). `foreign`: a live concept with a
    stub name but first seen elsewhere, and a live edge at one of its stub
    concepts with evidence from elsewhere, neither of which it owns.
    """
    return {
        "tenant": tenant,
        "uri": uri or f"git://opencg-smoke-{cid}/README.md",
        "age": age,
        "registered": registered,
        "edges": [f"edge-{cid}"] if edges else [],
        "concepts": [f"concept-{cid}-a", f"concept-{cid}-b"] if concepts else [],
        "foreign_edges": [f"foreign-edge-{cid}"] if foreign else [],
        "foreign_concepts": [f"foreign-concept-{cid}"] if foreign else [],
        "linked_concepts": [f"linked-concept-{cid}"] if linked else [],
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
    tombstoned = tmp_path / "tombstoned"
    stubs: list[Stub] = []

    def run(
        st: dict,
        *keep: str,
        max_age: str = "7200",
        fail_path: str | None = None,
        qdrant_scheme: bool = True,
        rewritten: frozenset[str] = frozenset(),
        hidden: frozenset[str] = frozenset(),
        prune_secret: bool = False,
    ):
        log.write_text("")
        tombstoned.write_text("")
        points = {c for v in st["copies"] for c in v["chunks"]}
        stub = Stub(
            log, points, fail_path, tombstoned=tombstoned, rewritten=rewritten, hidden=hidden
        )
        stubs.append(stub)
        qdrant_url = stub.base if qdrant_scheme else stub.base.removeprefix("http://")
        st = {"qdrant_url": qdrant_url, **st}
        state_file = tmp_path / "state.json"
        state_file.write_text(json.dumps(st))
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
                "QDRANT_URL": UNUSED_URL,
                "KEYCLOAK_URL": stub.base,
                "OPENCG__SMOKE__CLIENT_SECRET": "client-secret",
                "FAKE_STATE": str(state_file),
                "FAKE_LOG": str(log),
                "FAKE_TOMBSTONED": str(tombstoned),
                "FAKE_MICROS": str(MICROS),
                "SMOKE_PRUNE_MAX_AGE_SECONDS": max_age,
                **({"OPENCG__SMOKE_PRUNE__CLIENT_SECRET": "prune-secret"} if prune_secret else {}),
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
        if event[0] == "sql":
            continue
        if event[0] in ("rm", "qdrant-helper"):
            steps.append((event[0], event[1] if event[0] == "rm" else event[1][0]))
            continue
        call = event[1]
        steps.append((call["method"], call["path"], call["body"]))
    assert steps == [
        ("qdrant-helper", "qdrant"),
        ("GET", "/collections/acme__git", None),
        (
            "POST",
            "/collections/acme__git/points",
            {"ids": ["chunk-old"], "with_payload": ["text", "tenant"], "with_vector": False},
        ),
        (
            "POST",
            "/collections/acme__git/points/delete?wait=true",
            {
                "filter": {
                    "should": [
                        {
                            "must": [
                                {"has_id": ["chunk-old"]},
                                {"key": "text", "match": {"value": "text of chunk-old"}},
                                {"key": "tenant", "match": {"value": "default"}},
                            ]
                        }
                    ]
                }
            },
        ),
        ("DELETE", "/graph/edges/edge-old", {"reason": "smoke: prune earlier runs"}),
        ("DELETE", "/graph/concepts/concept-old-a", {"reason": "smoke: prune earlier runs"}),
        ("DELETE", "/graph/concepts/concept-old-b", {"reason": "smoke: prune earlier runs"}),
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


def test_failed_qdrant_delete_tombstones_nothing(env):
    # A copy whose entities are already tombstoned: only its graph objects keep
    # it selectable. Were they tombstoned before a failed Qdrant delete, no later
    # prune would select it, and its points would stay in the index for good.
    graph_only = copy("graph-only", 60, entities=0)
    result, _, stub = env(state([graph_only], []), fail_path="/points/delete")
    assert result.returncode != 0
    assert "points delete: HTTP 500" in result.stderr
    assert [c for c in stub.calls if c["method"] == "DELETE"] == []

    result, _, stub = env(state([graph_only], []))
    assert result.returncode == 0, result.stderr
    assert "0 entities, 2 concepts, 1 edges, 1 Qdrant points" in result.stdout


# --- ownership (design D7) ---------------------------------------------------------


def test_only_copies_at_a_registered_commit_are_pruned(env):
    copies = [
        copy("gone", 60),
        # A real repository named opencg-smoke-tests, ingested by a user.
        copy("tests", 60, registered=False),
    ]
    result, _, stub = env(state(copies, []))
    assert result.returncode == 0, result.stderr
    assert "pruned 1 earlier fixture copies" in result.stdout
    touched = " ".join(c["path"] + json.dumps(c["body"]) for c in stub.calls)
    assert "tests" not in touched, touched


def test_fixture_shaped_concepts_and_edges_it_does_not_own_survive(env):
    result, _, stub = env(state([copy("gone", 60, foreign=True)], []))
    assert result.returncode == 0, result.stderr
    assert sorted(deletes(stub, "graph/concepts")) == ["concept-gone-a", "concept-gone-b"]
    assert deletes(stub, "graph/edges") == ["edge-gone"]


def test_a_stub_concept_linked_to_other_evidence_survives(env):
    # First seen in the copy, but an edge (tombstoned or not) has evidence from
    # a user's document: the concept is that document's too.
    result, _, stub = env(state([copy("gone", 60, linked=True)], []))
    assert result.returncode == 0, result.stderr
    assert sorted(deletes(stub, "graph/concepts")) == ["concept-gone-a", "concept-gone-b"]
    assert "linked-concept-gone" not in json.dumps(stub.calls)


def test_a_linked_concept_alone_is_no_work(env):
    leftover = copy("gone", 60, entities=0, concepts=False, edges=False, linked=True)
    result, _, stub = env(state([leftover], []))
    assert result.returncode == 0, result.stderr
    assert "pruned 0 earlier fixture copies" in result.stdout
    assert stub.calls == []


def test_foreign_rows_alone_are_no_work(env):
    # Only a foreign concept and edge left live: nothing the copy owns.
    leftover = copy("gone", 60, entities=0, concepts=False, edges=False, foreign=True)
    result, _, stub = env(state([leftover], []))
    assert result.returncode == 0, result.stderr
    assert "pruned 0 earlier fixture copies" in result.stdout
    assert stub.calls == []


def test_no_registry_prunes_nothing(env):
    result, events, stub = env(state([copy("gone", 60)], [], no_registry=True))
    assert result.returncode == 0, result.stderr
    assert "no fixture has been registered on this stack yet" in result.stdout
    assert stub.calls == [] and events == []


# --- Qdrant through the pipeline (the index the pipeline reads) --------------------


def test_qdrant_runs_in_the_pipeline_container_at_its_url(env):
    # QDRANT_URL (the host port) is a dead address here, so only the pipeline's
    # own Qdrant URL can work.
    result, events, stub = env(state([copy("gone", 60)], []))
    assert result.returncode == 0, result.stderr
    (helper,) = [e[1] for e in events if e[0] == "qdrant-helper"]
    assert helper[:2] == ["qdrant", "--tag"]
    assert re.fullmatch(r"opencg-smoke-prune-\d+-\d+", helper[2]), helper[2]
    assert helper[3:7] == ["--base", stub.base, "--collection", "acme__git"]
    assert "1 Qdrant points" in result.stdout


def test_each_prune_tags_its_own_helper(env):
    tags = []
    for _ in range(2):
        result, events, _ = env(state([copy("gone", 60)], []))
        assert result.returncode == 0, result.stderr
        (helper,) = [e[1] for e in events if e[0] == "qdrant-helper"]
        tags.append(helper[2])
    assert tags[0] != tags[1]


def test_a_qdrant_url_without_a_scheme_reaches_qdrant(env):
    # qdrant-client reads `host:port` as http; so does the prune.
    result, events, stub = env(state([copy("gone", 60)], []), qdrant_scheme=False)
    assert result.returncode == 0, result.stderr
    assert "1 Qdrant points" in result.stdout
    assert any(c["path"].endswith("/points/delete?wait=true") for c in stub.calls)


@pytest.mark.parametrize("url", ["ftp://qdrant:6333", "grpc://qdrant", "/qdrant", "qdrant 6333"])
def test_a_non_http_qdrant_url_changes_nothing(env, url):
    st = state([copy("gone", 60)], [], qdrant_url=url)
    result, events, stub = env(st)
    assert result.returncode == 1
    assert "Qdrant URL is not an http(s) URL" in result.stderr
    assert url not in result.stderr
    assert stub.calls == [] and events == []


# --- fixture.sh prune, stopped -------------------------------------------------------


FIXTURE_SH = LIB.parent / "fixture.sh"


def test_fixture_sh_prune_stops_at_once_on_term(tmp_path):
    # TERM to fixture.sh's own PID (not its group) while prune.py waits on a
    # slow tombstone: bash would run the trap only after that request returned.
    fake = tmp_path / "fake_docker.py"
    fake.write_text(FAKE_DOCKER)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "docker").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n')
    (bin_dir / "docker").chmod(0o755)
    log = tmp_path / "events.log"
    log.write_text("")
    tombstoned = tmp_path / "tombstoned"
    tombstoned.write_text("")
    stub = Stub(log, {"chunk-gone"}, None, slow_path="/entities/", tombstoned=tombstoned)
    try:
        st = state([copy("gone", 60)], [], qdrant_url=stub.base)
        (tmp_path / "state.json").write_text(json.dumps(st))
        (tmp_path / "root").mkdir()
        process = subprocess.Popen(
            ["bash", str(FIXTURE_SH), "prune"],
            env={
                "PATH": f"{bin_dir}:/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
                "OPENCG_ROOT": str(tmp_path / "root"),
                "PIPELINE_URL": stub.base,
                "QDRANT_URL": UNUSED_URL,
                "FAKE_STATE": str(tmp_path / "state.json"),
                "FAKE_LOG": str(log),
                "FAKE_TOMBSTONED": str(tombstoned),
                "FAKE_MICROS": str(MICROS),
            },
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        deadline = time.monotonic() + 30
        while not any(c["path"].startswith("/entities/") for c in stub.calls):
            assert time.monotonic() < deadline, "the prune never reached the entities"
            time.sleep(0.05)
        calls = len(stub.calls)
        process.send_signal(signal.SIGTERM)
        signalled = time.monotonic()
        assert process.wait(timeout=10) == 143
        assert time.monotonic() - signalled < 4
        helpers = subprocess.run(
            ["pgrep", "-f", f"prune.py tombstone --base {stub.base}"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert helpers.stdout.strip() == "", f"prune.py still running: {helpers.stdout}"
        time.sleep(0.5)
        assert len(stub.calls) == calls, "a request after the prune was stopped"
        events = [json.loads(line)[1] for line in log.read_text().splitlines()]
        # It stops its own helper: the tag it started that helper with.
        (helper,) = [e[1] for e in events if e[0] == "qdrant-helper"]
        assert ["kill-helpers", ["sh", helper[2]]] in events
    finally:
        stub.close()


# --- a run that starts during the prune --------------------------------------------


def test_a_directory_made_during_an_earlier_round_keeps_the_copy(env):
    # 26 copies: rounds of 25 and 1. The youngest copy's run recreates its
    # directory while round one runs; round two selects again and leaves it.
    copies = [copy(f"c{n:02d}", 100 - n) for n in range(26)]
    result, _, stub = env(state(copies, [], dirs_appear_after_entities=["c25"]))
    assert result.returncode == 0, result.stderr
    assert pruned_copies(stub) == {f"c{n:02d}" for n in range(25)}
    assert "edge-c25" not in json.dumps(stub.calls)
    assert "pruned 25 earlier fixture copies" in result.stdout


def test_each_tombstone_batch_is_selected_right_before_it_is_sent(env):
    result, events, _ = env(state([copy("old", 60)], []))
    assert result.returncode == 0, result.stderr
    steps = [
        e[1] if e[0] == "sql" else e[1]["path"].rsplit("/", 1)[0]
        for e in events
        if e[0] == "sql" or (e[0] == "http" and e[1]["method"] == "DELETE")
    ]
    # Every batch comes from a query run just before it, and each step queries
    # again until nothing is left.
    assert steps == [
        "chunks",
        "edges", "/graph/edges", "edges",
        "concepts", "/graph/concepts", "/graph/concepts", "concepts",
        "entities", "/entities", "/entities", "entities",
    ]  # fmt: skip


def test_an_entity_written_after_the_check_stops_the_prune(env):
    # A real repository with the copy's name and path was ingested between the
    # entity query and the tombstone: the tombstone's updated_at shows it.
    result, _, stub = env(state([copy("gone", 60, entities=3)], []), rewritten={"entity-gone-1"})
    assert result.returncode == 1
    assert "(entity-gone-1) was written again after the prune checked it" in result.stderr
    assert deletes(stub, "entities") == ["entity-gone-0", "entity-gone-1"]


def test_a_directory_made_during_the_query_keeps_the_copy(env):
    # The run makes its directory and its first entity after a listing taken
    # before the query, but before the query ends: with the listing after the
    # query, the copy is seen as running.
    copies = [copy("gone", 60), copy("starting", 0)]
    result, _, stub = env(state(copies, [], dirs_appear=["starting"]))
    assert result.returncode == 0, result.stderr
    assert pruned_copies(stub) == {"gone"}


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


def test_oidc_mode_prunes_as_the_prune_account_when_it_has_a_secret(env):
    hidden = frozenset({"edge-legal", "concept-legal-a"})
    result, events, stub = env(
        state([copy("legal", 0)], [], auth_mode="oidc"), hidden=hidden, prune_secret=True
    )
    assert result.returncode == 0, result.stderr
    api_calls = [c for c in stub.calls if c["method"] == "DELETE"]
    assert api_calls and all(c["auth"] == f"Bearer {PRUNE_TOKEN}" for c in api_calls)
    assert {"edge-legal", "concept-legal-a"} <= set(
        deletes(stub, "graph/edges") + deletes(stub, "graph/concepts")
    )
    assert not [e for e in events if e[0] == "graph-direct"]
    assert "using opencg-smoke" not in result.stderr
    assert PRUNE_TOKEN not in result.stdout and PRUNE_TOKEN not in result.stderr


def test_without_the_prune_account_hidden_graph_items_are_tombstoned_directly(env):
    hidden = frozenset({"edge-legal", "concept-legal-a"})
    result, events, stub = env(state([copy("legal", 0)], [], auth_mode="oidc"), hidden=hidden)
    assert result.returncode == 0, result.stderr
    assert result.stderr.count("using opencg-smoke") == 1
    api_calls = [c for c in stub.calls if c["method"] == "DELETE"]
    assert api_calls and all(c["auth"] == f"Bearer {TOKEN}" for c in api_calls)
    direct = [e for e in events if e[0] == "graph-direct"]
    assert [(e[1][e[1].index("--kind") + 1], e[2]) for e in direct] == [
        ("graph/edges", ["edge-legal"]),
        ("graph/concepts", ["concept-legal-a"]),
    ]
    for _, args, _ in direct:
        assert args[args.index("--tenant") + 1] == "default"
        assert args[args.index("--actor") + 1] == "opencg-smoke-prune (direct)"
    # Counted with the API's tombstones; the copy's entities still go through the API.
    assert "2 concepts, 1 edges" in result.stdout
    assert pruned_copies(stub) == {"legal"}
    # Only IDs the API refused are tombstoned directly.
    assert "concept-legal-b" in deletes(stub, "graph/concepts")


def test_a_failed_direct_tombstone_stops_before_entities(env):
    result, _, stub = env(
        state([copy("legal", 0)], [], auth_mode="oidc", graph_direct_fails=True),
        hidden=frozenset({"edge-legal"}),
    )
    assert result.returncode == 1
    assert pruned_copies(stub) == set()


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


# --- adopting copies made before the registry -------------------------------------

REV_A = "a" * 40
REV_B = "b" * 40


def run_adopt(tmp_path: Path, adoptable: list[str], *args: str, answer: str | None = None):
    """fixture_adopt against the fake `docker`; `answer` is typed at a terminal."""
    fake = tmp_path / "fake_docker.py"
    fake.write_text(FAKE_DOCKER)
    log = tmp_path / "events.log"
    log.write_text("")
    tombstoned = tmp_path / "tombstoned"
    tombstoned.write_text("")
    st = state([], [], qdrant_url=UNUSED_URL, adoptable=adoptable)
    (tmp_path / "state.json").write_text(json.dumps(st))
    (tmp_path / "root").mkdir(exist_ok=True)
    command = [
        "bash",
        "-c",
        f'source "{LIB}"; COMPOSE=("{sys.executable}" "{fake}"); fixture_adopt "$@"',
        "bash",
        *args,
    ]
    env = {
        "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
        "OPENCG_ROOT": str(tmp_path / "root"),
        "FAKE_STATE": str(tmp_path / "state.json"),
        "FAKE_LOG": str(log),
        "FAKE_TOMBSTONED": str(tombstoned),
        "FAKE_MICROS": str(MICROS),
    }
    if answer is None:
        result = subprocess.run(
            command,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    else:
        import pty

        primary, terminal = pty.openpty()
        process = subprocess.Popen(
            command,
            env=env,
            stdin=terminal,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        os.close(terminal)
        os.write(primary, (answer + "\n").encode())
        stdout, stderr = process.communicate(timeout=60)
        os.close(primary)
        result = subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
    events = [json.loads(line)[1] for line in log.read_text().splitlines()]
    return result, [e[1] for e in events if e[0] == "adopt"]


LEGACY = [f"20261101090000-17|{REV_A}|4|90000", f"20261101090000-17-legal|{REV_B}|3|89000"]


def test_adopt_lists_and_registers_with_yes(tmp_path):
    result, adopted = run_adopt(tmp_path, LEGACY, "--yes")
    assert result.returncode == 0, result.stderr
    assert (
        "20261101090000-17  commit aaaaaaaaaaaa  4 entities, last changed 1d ago" in result.stdout
    )
    assert adopted == [[["20261101090000-17", REV_A], ["20261101090000-17-legal", REV_B]]]
    assert "adopted 2 fixture copies; run tests/smoke/fixture.sh prune" in result.stdout


def test_adopt_without_a_terminal_or_yes_registers_nothing(tmp_path):
    result, adopted = run_adopt(tmp_path, LEGACY)
    assert result.returncode == 1
    assert "nothing registered; answer at a terminal, or run again with --yes" in result.stderr
    assert "20261101090000-17-legal" in result.stdout  # the list is still shown
    assert adopted == []


@pytest.mark.parametrize(
    ("answer", "registered"), [("y", True), ("yes", True), ("n", False), ("", False)]
)
def test_adopt_asks_at_a_terminal(tmp_path, answer, registered):
    result, adopted = run_adopt(tmp_path, LEGACY, answer=answer)
    assert result.returncode == 0, result.stderr
    assert "Register these 2 copies, so that the prune can remove them? [y/N]" in result.stdout
    assert bool(adopted) == registered
    if not registered:
        assert "adopted 0 fixture copies: not confirmed" in result.stdout


def test_adopt_with_nothing_to_adopt(tmp_path):
    result, adopted = run_adopt(tmp_path, [], "--yes")
    assert result.returncode == 0, result.stderr
    assert "adopted 0 fixture copies: none was made before the registry" in result.stdout
    assert adopted == []


@pytest.mark.parametrize(
    ("rows", "args", "code"),
    [
        (LEGACY, ["--force"], 2),
        (LEGACY, ["--yes", "extra"], 2),
        ([f"bad id'|{REV_A}|1|1"], ["--yes"], 1),
        (["ok|HEAD|1|1"], ["--yes"], 1),
    ],
    ids=["unknown-option", "extra-argument", "bad-id", "bad-commit"],
)
def test_adopt_refuses_bad_input(tmp_path, rows, args, code):
    result, adopted = run_adopt(tmp_path, rows, *args)
    assert result.returncode == code
    assert adopted == []
