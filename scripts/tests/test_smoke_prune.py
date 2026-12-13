"""Unit tests for tests/smoke/prune.py (run by `make test-scripts`).

prune.py runs as a subprocess against a local ThreadingHTTPServer stub that
records every request, so the tests see exactly what it sends.
"""

from __future__ import annotations

import argparse
import http.client
import importlib.util
import json
import signal
import subprocess
import sys
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

PRUNE = Path(__file__).resolve().parent.parent.parent / "tests" / "smoke" / "prune.py"


def _load():
    spec = importlib.util.spec_from_file_location("smoke_prune", PRUNE)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["smoke_prune"] = module
    spec.loader.exec_module(module)
    return module


prune = _load()


class Stub:
    """A recording HTTP server; `respond(method, path, body)` returns (status, json)."""

    def __init__(self, respond, *, delay: float = 0.0, close_after_response: bool = False):
        self.requests: list[tuple[str, str, object, dict[str, str]]] = []
        stub = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _handle(self):
                length = int(self.headers.get("content-length") or 0)
                raw = self.rfile.read(length) if length else b""
                body = json.loads(raw) if raw else None
                stub.requests.append((self.command, self.path, body, dict(self.headers)))
                if delay:
                    time.sleep(delay)
                status, payload = respond(self.command, self.path, body)
                # bytes go out as-is (to send a body that isn't JSON)
                data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                # Keep-alive headers, then close: what an idle-timeout looks like.
                self.close_connection = close_after_response

            do_GET = do_POST = do_DELETE = _handle

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def make_stub():
    stubs: list[Stub] = []

    def factory(respond, **kwargs) -> Stub:
        stub = Stub(respond, **kwargs)
        stubs.append(stub)
        return stub

    yield factory
    for stub in stubs:
        stub.close()


def run_prune(*args: str, ids: list[str], timeout: float = 30) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(PRUNE), *args],
        input="\n".join(ids) + "\n",
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def ok(method, path, body):
    return 200, {"ok": True}


# --- tombstone ---------------------------------------------------------------


def test_tombstone_entities_sends_one_delete_per_id(make_stub, tmp_path):
    stub = make_stub(ok)
    header = tmp_path / "h"
    header.write_text("authorization: Bearer test-token\n")
    result = run_prune(
        "tombstone",
        "--base",
        stub.base,
        "--kind",
        "entities",
        "--header-file",
        str(header),
        ids=["a", "b"],
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "2"
    assert [(m, p, b) for m, p, b, _ in stub.requests] == [
        ("DELETE", "/entities/a", None),
        ("DELETE", "/entities/b", None),
    ]
    assert all(h.get("authorization") == "Bearer test-token" for *_, h in stub.requests)


def test_tombstone_graph_sends_reason(make_stub):
    stub = make_stub(ok)
    result = run_prune("tombstone", "--base", stub.base, "--kind", "graph/edges", ids=["e1"])
    assert result.returncode == 0, result.stderr
    assert stub.requests[0][:3] == (
        "DELETE",
        "/graph/edges/e1",
        {"reason": "smoke: prune earlier runs"},
    )
    assert "authorization" not in stub.requests[0][3]


MICROS = 1_765_389_600_123_456  # 2025-12-10T18:00:00.123456Z


@pytest.mark.parametrize(
    ("text", "micros"),
    [
        ("2025-12-10T18:00:00.123456Z", MICROS),
        ("2025-12-10T18:00:00.123456+00:00", MICROS),
        ("2025-12-10 13:00:00.123456-05", MICROS),
        ("2025-12-10T18:00:00.12Z", MICROS - 3456),
        ("2025-12-10T18:00:00Z", MICROS - 123456),
        ("2025-12-10T23:30:00.123456+05:30", MICROS),
    ],
)
def test_timestamp_micros(text, micros):
    assert prune.timestamp_micros(text) == micros


@pytest.mark.parametrize("text", ["2025-12-10T18:00:00", "yesterday", ""])
def test_timestamp_micros_needs_a_zone(text):
    with pytest.raises(ValueError):
        prune.timestamp_micros(text)


def entity_reply(updated_at: dict[str, str]):
    """The entity delete route: the row as the UPDATE returned it."""

    def respond(method, path, body):
        entity_id = path.rsplit("/", 1)[1]
        return 200, {
            "entity_id": entity_id,
            "source_uri": f"git://opencg-smoke-x/{entity_id}.md",
            "updated_at": updated_at.get(entity_id, "2025-12-10T18:00:00.123456Z"),
        }

    return respond


def test_expected_updated_at_matches(make_stub):
    stub = make_stub(entity_reply({}))
    result = run_prune(
        "tombstone", "--base", stub.base, "--kind", "entities", "--expect-updated-at",
        ids=[f"a|{MICROS}", f"b|{MICROS}"],
    )  # fmt: skip
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "2"
    assert [p for _, p, _, _ in stub.requests] == ["/entities/a", "/entities/b"]


def test_a_row_written_after_the_check_stops_the_prune(make_stub):
    # An ingest rewrote `b` (same ID: same tenant and source URI) between the
    # prune's check and its tombstone; the tombstone's own result shows it.
    stub = make_stub(entity_reply({"b": "2025-12-10T18:05:00.000001Z"}))
    result = run_prune(
        "tombstone", "--base", stub.base, "--kind", "entities", "--expect-updated-at",
        ids=[f"a|{MICROS}", f"b|{MICROS}", f"c|{MICROS}"],
    )  # fmt: skip
    assert result.returncode == 1
    assert "git://opencg-smoke-x/b.md (b) was written again after the prune checked it" in (
        result.stderr
    )
    assert "ingest that repository again" in result.stderr
    assert [p for _, p, _, _ in stub.requests] == ["/entities/a", "/entities/b"]


@pytest.mark.parametrize("line", ["a", "a|", "a|soon", "|123"])
def test_expected_updated_at_refuses_malformed_lines(make_stub, line):
    stub = make_stub(entity_reply({}))
    result = run_prune(
        "tombstone", "--base", stub.base, "--kind", "entities", "--expect-updated-at", ids=[line]
    )
    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    assert stub.requests == []


def test_expected_updated_at_needs_it_in_the_reply(make_stub):
    stub = make_stub(ok)
    result = run_prune(
        "tombstone", "--base", stub.base, "--kind", "entities", "--expect-updated-at",
        ids=[f"a|{MICROS}"],
    )  # fmt: skip
    assert result.returncode == 1
    assert "unexpected response" in result.stderr
    assert "Traceback" not in result.stderr


def test_non_2xx_fails(make_stub):
    stub = make_stub(
        lambda m, p, b: (404, {"detail": "entity not found"}) if p.endswith("/b") else (200, {})
    )
    result = run_prune("tombstone", "--base", stub.base, "--kind", "entities", ids=["a", "b", "c"])
    assert result.returncode == 1
    assert "HTTP 404" in result.stderr
    assert [p for _, p, _, _ in stub.requests] == ["/entities/a", "/entities/b"]


@pytest.mark.parametrize("kind", ["graph/concepts", "graph/edges"])
def test_graph_not_found_goes_to_the_not_found_file(make_stub, tmp_path, kind):
    stub = make_stub(
        lambda m, p, b: (404, {"detail": "not found"}) if p.endswith("/b") else ok(m, p, b)
    )
    hidden = tmp_path / "hidden"
    result = run_prune(
        "tombstone",
        "--base",
        stub.base,
        "--kind",
        kind,
        "--not-found-file",
        str(hidden),
        ids=["a", "b", "c"],
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "2"
    assert hidden.read_text() == "b\n"
    assert [p for _, p, _, _ in stub.requests] == [f"/{kind}/a", f"/{kind}/b", f"/{kind}/c"]


def test_entity_not_found_fails_even_with_a_not_found_file(make_stub, tmp_path):
    stub = make_stub(lambda m, p, b: (404, {"detail": "entity not found"}))
    hidden = tmp_path / "hidden"
    result = run_prune(
        "tombstone",
        "--base",
        stub.base,
        "--kind",
        "entities",
        "--not-found-file",
        str(hidden),
        ids=["a"],
    )
    assert result.returncode == 1
    assert "HTTP 404" in result.stderr
    assert not hidden.exists()


def test_graph_errors_other_than_404_still_fail(make_stub, tmp_path):
    stub = make_stub(lambda m, p, b: (403, {"detail": "forbidden"}))
    result = run_prune(
        "tombstone",
        "--base",
        stub.base,
        "--kind",
        "graph/edges",
        "--not-found-file",
        str(tmp_path / "hidden"),
        ids=["a"],
    )
    assert result.returncode == 1
    assert "HTTP 403" in result.stderr


def test_request_timeout_fails(make_stub):
    stub = make_stub(ok, delay=2)
    started = time.monotonic()
    result = run_prune(
        "tombstone", "--base", stub.base, "--kind", "entities", "--timeout", "0.3", ids=["a"]
    )
    assert result.returncode == 1
    assert "timed out" in result.stderr
    assert time.monotonic() - started < 2


def test_unreachable_base_fails():
    result = run_prune(
        "tombstone",
        "--base",
        "http://127.0.0.1:9",
        "--kind",
        "entities",
        "--timeout",
        "2",
        ids=["a"],
    )
    assert result.returncode == 1


def test_reconnects_after_server_closes_idle_socket(make_stub):
    stub = make_stub(ok, close_after_response=True)
    result = run_prune("tombstone", "--base", stub.base, "--kind", "entities", ids=["a", "b", "c"])
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "3"
    assert [p for _, p, _, _ in stub.requests] == ["/entities/a", "/entities/b", "/entities/c"]


class _FlakyConnection:
    """Raises `error` on its first request, then answers 200."""

    def __init__(self, error: BaseException | None):
        self.error = error

    def request(self, *args, **kwargs):
        if self.error is not None:
            error, self.error = self.error, None
            raise error

    def getresponse(self):
        class Response:
            status = 200

            def read(self):
                return b"{}"

        return Response()

    def close(self):
        pass


@pytest.mark.parametrize(
    "error",
    [
        http.client.RemoteDisconnected("closed"),
        ConnectionResetError("reset"),
        BrokenPipeError("pipe"),
    ],
)
def test_retries_once_on_closed_socket(error):
    connections = [_FlakyConnection(error), _FlakyConnection(None)]
    client = prune.Client("http://example.invalid", timeout=1)
    client._connect = lambda: connections.pop(0)
    assert client.request("DELETE", "/entities/a") == (200, b"{}")
    assert connections == []


def test_second_failure_is_not_retried():
    connections = [_FlakyConnection(BrokenPipeError()), _FlakyConnection(ConnectionResetError())]
    client = prune.Client("http://example.invalid", timeout=1)
    client._connect = lambda: connections.pop(0)
    with pytest.raises(prune.CallFailed):
        client.request("DELETE", "/entities/a")


def test_sigterm_exits_143_and_sends_nothing_more(make_stub):
    stub = make_stub(ok, delay=5)
    process = subprocess.Popen(
        [sys.executable, str(PRUNE), "tombstone", "--base", stub.base, "--kind", "entities"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    process.stdin.write("a\nb\nc\n")
    process.stdin.close()
    deadline = time.monotonic() + 5
    while not stub.requests and time.monotonic() < deadline:
        time.sleep(0.05)
    assert stub.requests, "prune.py sent no request"
    started = time.monotonic()
    process.send_signal(signal.SIGTERM)
    assert process.wait(timeout=3) == 143
    assert time.monotonic() - started < 2, "SIGTERM waited for the slow request"
    time.sleep(0.3)
    assert len(stub.requests) == 1


# --- qdrant ------------------------------------------------------------------


def text(point_id: str) -> str:
    return f'chunk text of {point_id}\nsmk token "quoted" | piped'


def chunks(ids: list[str]) -> list[str]:
    """prune.py qdrant's input: one JSON chunk per line, with its catalogue text."""
    return [json.dumps({"id": i, "text": text(i)}) for i in ids]


def matches(point_id: str, payload: dict, condition: dict) -> bool:
    """Evaluate the subset of Qdrant's filter language prune.py uses."""
    if "must" in condition:
        return all(matches(point_id, payload, c) for c in condition["must"])
    if "should" in condition:
        return any(matches(point_id, payload, c) for c in condition["should"])
    if "has_id" in condition:
        return point_id in condition["has_id"]
    return payload.get(condition["key"]) == condition["match"]["value"]


def qdrant_stub(existing, *, collection_status: int = 200, tenant: str = "default"):
    """Qdrant with `existing` points: a set of IDs (payload text(id) in `tenant`)
    or a dict of ID -> payload."""
    if isinstance(existing, dict):
        points = existing
    else:
        points = {i: {"text": text(i), "tenant": tenant} for i in existing}

    def respond(method, path, body):
        if method == "GET":
            return collection_status, {"result": {}}
        if path.endswith("/points"):
            return 200, {
                "result": [{"id": i, "payload": points[i]} for i in body["ids"] if i in points]
            }
        if "/points/delete" in path:
            for i in [i for i in points if matches(i, points[i], body["filter"])]:
                del points[i]
            return 200, {"result": {"status": "completed"}}
        return 500, {}

    respond.points = points
    return respond


def run_qdrant(base: str, ids: list[str], *extra: str, collection: str = "c"):
    return run_prune(
        "qdrant", "--base", base, "--collection", collection, "--tenant", "default", *extra,
        ids=chunks(ids),
    )  # fmt: skip


def test_qdrant_missing_collection_is_zero(make_stub):
    stub = make_stub(qdrant_stub(set(), collection_status=404))
    result = run_qdrant(stub.base, ["a", "b"], collection="default__git")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "0"
    assert [m for m, *_ in stub.requests] == ["GET"]


def test_qdrant_deletes_only_existing_points_in_batches(make_stub):
    ids = [f"id-{n:04d}" for n in range(1200)]
    existing = {i for n, i in enumerate(ids) if n % 3 == 0 and n < 1000}
    expected = len(existing)
    respond = qdrant_stub(existing)
    stub = make_stub(respond)
    result = run_qdrant(stub.base, ids, collection="default__git")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == str(expected)
    assert respond.points == {}
    lookups = [b for m, p, b, _ in stub.requests if p == "/collections/default__git/points"]
    assert [len(b["ids"]) for b in lookups] == [500, 500, 200]
    assert all(b["with_payload"] == ["text", "tenant"] for b in lookups)
    assert all(b["with_vector"] is False for b in lookups)
    deletes = [(p, b) for m, p, b, _ in stub.requests if "/points/delete" in p]
    # The last lookup batch (ids 1000-1199) has no existing point, so no delete.
    assert len(deletes) == 2
    assert all(p.endswith("?wait=true") for p, _ in deletes)
    # Each point is deleted by a filter on its ID, its text and the tenant.
    conditions = [c for _, b in deletes for c in b["filter"]["should"]]
    assert len(conditions) == expected
    assert all(
        c["must"][1:]
        == [
            {"key": "text", "match": {"value": text(c["must"][0]["has_id"][0])}},
            {"key": "tenant", "match": {"value": "default"}},
        ]
        for c in conditions
    )


def test_qdrant_second_run_deletes_nothing(make_stub):
    stub = make_stub(qdrant_stub({"a", "b"}))
    first = run_qdrant(stub.base, ["a", "b", "x"])
    second = run_qdrant(stub.base, ["a", "b", "x"])
    assert (first.stdout.strip(), second.stdout.strip()) == ("2", "0")


def test_qdrant_leaves_points_an_ingest_rewrote(make_stub):
    # `rewritten` was ingested again (by a real repository with the same name
    # and path) after the prune read the chunk's text; `elsewhere` is another
    # tenant's point with the same ID.
    points = {
        "owned": {"text": text("owned"), "tenant": "default"},
        "rewritten": {"text": "a real repository's text", "tenant": "default"},
        "elsewhere": {"text": text("elsewhere"), "tenant": "other"},
    }
    respond = qdrant_stub(points)
    stub = make_stub(respond)
    result = run_qdrant(stub.base, ["owned", "rewritten", "elsewhere"])
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "1"
    assert set(respond.points) == {"rewritten", "elsewhere"}
    assert "left 2 points whose text or tenant no longer match" in result.stderr


def test_qdrant_filter_holds_even_if_the_point_changes_after_the_lookup(make_stub):
    # The point is rewritten between the lookup and the delete: the delete's
    # own filter, not the lookup, decides.
    points = {"a": {"text": text("a"), "tenant": "default"}}
    inner = qdrant_stub(points)

    def respond(method, path, body):
        if path.endswith("/points"):
            reply = inner(method, path, body)
            points["a"] = {"text": "rewritten", "tenant": "default"}
            return reply
        return inner(method, path, body)

    stub = make_stub(respond)
    result = run_qdrant(stub.base, ["a"])
    assert result.returncode == 0, result.stderr
    assert points == {"a": {"text": "rewritten", "tenant": "default"}}


@pytest.mark.parametrize("line", ["a", '{"id": "a"}', '{"id": 1, "text": "t"}', "[1]"])
def test_qdrant_refuses_malformed_chunks(make_stub, line):
    stub = make_stub(qdrant_stub({"a"}))
    result = run_prune(
        "qdrant", "--base", stub.base, "--collection", "c", "--tenant", "default", ids=[line]
    )
    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    assert stub.requests == []


@pytest.mark.parametrize(
    ("url", "base"),
    [
        ("http://qdrant:6333", "http://qdrant:6333"),
        ("qdrant:6333", "http://qdrant:6333"),
        ("localhost:7000", "http://localhost:7000"),
        ("http://qdrant", "http://qdrant:6333"),
        ("https://qdrant.example.com", "https://qdrant.example.com:6333"),
        ("qdrant", "http://qdrant:6333"),
        ("http://qdrant:6333/ignored/path", "http://qdrant:6333"),
        ("http://[::1]:7000", "http://[::1]:7000"),
    ],
)
def test_qdrant_base_reads_the_url_as_qdrant_client_does(url, base):
    assert prune.qdrant_base(url) == base


@pytest.mark.parametrize("url", ["ftp://qdrant:6333", "grpc://qdrant", "http://", "qdrant:port"])
def test_qdrant_base_refuses_other_urls_without_repeating_them(url):
    with pytest.raises(prune.CallFailed) as error:
        prune.qdrant_base(url)
    assert url not in str(error.value)


def test_qdrant_accepts_host_port_without_a_scheme(make_stub):
    stub = make_stub(qdrant_stub({"a"}))
    schemeless = stub.base.removeprefix("http://")
    result = run_qdrant(schemeless, ["a", "b"])
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "1"


def test_qdrant_error_fails(make_stub):
    stub = make_stub(lambda m, p, b: (200, {}) if m == "GET" else (500, {"status": "error"}))
    result = run_qdrant(stub.base, ["a"])
    assert result.returncode == 1
    assert "HTTP 500" in result.stderr


# --- errors become clean failures (no tracebacks) -----------------------------


@pytest.fixture
def garbage_server():
    """A server that answers every connection with a line that isn't HTTP.

    Yields (base URL, connections served); stopped and joined afterwards.
    """
    import socket

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    listener.settimeout(0.1)
    stop = threading.Event()
    served: list[int] = []

    def serve():
        while not stop.is_set():
            try:
                conn, _ = listener.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            with conn:
                conn.recv(65536)
                conn.sendall(b"NOT-HTTP garbage\r\n\r\n")
            served.append(1)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{listener.getsockname()[1]}", served
    finally:
        stop.set()
        thread.join(timeout=5)
        listener.close()
        assert not thread.is_alive(), "the garbage server's thread did not stop"


def test_malformed_http_response_fails_cleanly(garbage_server):
    base, served = garbage_server
    result = run_prune(
        "tombstone", "--base", base, "--kind", "entities", "--timeout", "5", ids=["a"]
    )
    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    assert "prune.py tombstone:" in result.stderr
    # A malformed status line is not a closed idle socket: no retry.
    assert len(served) == 1


def test_bad_port_fails_cleanly():
    result = run_prune(
        "tombstone", "--base", "http://127.0.0.1:notaport", "--kind", "entities", ids=["a"]
    )
    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    assert "bad base URL" in result.stderr


def test_missing_header_file_fails_cleanly(make_stub, tmp_path):
    stub = make_stub(ok)
    missing = tmp_path / "no-such-header"
    result = run_prune(
        "tombstone",
        "--base",
        stub.base,
        "--kind",
        "entities",
        "--header-file",
        str(missing),
        ids=["a"],
    )
    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    assert "cannot read header file" in result.stderr
    assert stub.requests == []


@pytest.mark.parametrize(
    "lookup_payload",
    [
        None,
        {"status": "ok"},
        {"result": [{"no_id": 1}]},
        {"result": "not a list"},
        # An empty object used to read as "no points exist" and pass silently.
        {"result": {}},
        {"result": {"a": {"id": "a"}}},
    ],
    ids=["not-json", "no-result", "no-id", "string", "empty-object", "object"],
)
def test_unexpected_qdrant_lookup_fails_cleanly(make_stub, lookup_payload):
    def respond(method, path, body):
        if method == "GET":
            return 200, {"result": {}}
        return 200, lookup_payload if lookup_payload is not None else b"not json {"

    stub = make_stub(respond)
    result = run_qdrant(stub.base, ["a"])
    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    assert "points lookup" in result.stderr
    assert not any("/points/delete" in p for _, p, _, _ in stub.requests)


@pytest.mark.parametrize(
    "args",
    [
        ["qdrant", "--base", "http://x", "--collection", "c", "--tenant", "t", "--batch", "0"],
        ["qdrant", "--base", "http://x", "--collection", "c", "--tenant", "t", "--batch", "-5"],
        ["qdrant", "--base", "http://x", "--collection", "c", "--tenant", "t", "--timeout", "0"],
        ["tombstone", "--base", "http://x", "--kind", "entities", "--timeout", "-1"],
        ["tombstone", "--base", "http://x", "--kind", "entities", "--timeout", "inf"],
        ["qdrant", "--base", "http://x", "--collection", "c", "--tenant", "t", "--timeout", "nan"],
    ],
)
def test_non_positive_batch_or_timeout_is_refused(args):
    result = run_prune(*args, ids=["a"])
    assert result.returncode == 2
    assert "greater than 0" in result.stderr


# --- graph-direct --------------------------------------------------------------


@pytest.fixture
def fake_graph_store(monkeypatch):
    """A stand-in opencg_pipeline.storage.graph that records transitions."""
    calls: list[tuple] = []

    class GraphStore:
        def __init__(self, dsn):
            calls.append(("init", dsn))

        async def connect(self):
            calls.append(("connect",))

        async def close(self):
            calls.append(("close",))

        async def transition_concept(self, **kw):
            calls.append(("concept", kw))
            return None if kw["concept_id"] == "gone" else {"id": kw["concept_id"]}

        async def transition_edge(self, **kw):
            calls.append(("edge", kw))
            return {"id": kw["edge_id"]}

    module = types.ModuleType("opencg_pipeline.storage.graph")
    module.GraphStore = GraphStore
    for name in ("opencg_pipeline", "opencg_pipeline.storage"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setitem(sys.modules, "opencg_pipeline.storage.graph", module)
    monkeypatch.setenv("OPENCG__POSTGRES__URL", "postgresql://db/opencg")
    return calls


def _direct(kind: str):
    return argparse.Namespace(
        kind=kind,
        tenant="default",
        actor="opencg-smoke-prune (direct)",
        reason="smoke: prune earlier runs",
        tag=None,
    )


def test_graph_direct_tombstones_concepts_with_an_audited_actor(fake_graph_store):
    assert prune.graph_direct(_direct("graph/concepts"), ["c1", "gone"]) == 1
    concepts = [kw for name, *rest in fake_graph_store if name == "concept" for kw in rest]
    assert concepts == [
        {
            "tenant": "default",
            "concept_id": cid,
            "state": "tombstoned",
            "actor": "opencg-smoke-prune (direct)",
            "reason": "smoke: prune earlier runs",
        }
        for cid in ("c1", "gone")
    ]
    assert fake_graph_store[0] == ("init", "postgresql://db/opencg")
    assert fake_graph_store[-1] == ("close",)


def test_graph_direct_tombstones_edges(fake_graph_store):
    assert prune.graph_direct(_direct("graph/edges"), ["e1"]) == 1
    edges = [kw for name, *rest in fake_graph_store if name == "edge" for kw in rest]
    assert [kw["edge_id"] for kw in edges] == ["e1"]
    assert edges[0]["state"] == "tombstoned"


def test_graph_direct_needs_the_postgres_url(fake_graph_store, monkeypatch):
    monkeypatch.delenv("OPENCG__POSTGRES__URL")
    with pytest.raises(prune.CallFailed, match="OPENCG__POSTGRES__URL"):
        prune.graph_direct(_direct("graph/edges"), ["e1"])
    assert fake_graph_store == []


def test_graph_direct_refuses_entities():
    result = run_prune(
        "graph-direct", "--kind", "entities", "--tenant", "t", "--actor", "a", ids=["x"]
    )
    assert result.returncode == 2
