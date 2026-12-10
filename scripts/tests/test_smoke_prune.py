"""Unit tests for tests/smoke/prune.py (run by `make test-scripts`).

prune.py runs as a subprocess against a local ThreadingHTTPServer stub that
records every request, so the tests see exactly what it sends.
"""

from __future__ import annotations

import http.client
import importlib.util
import json
import signal
import subprocess
import sys
import threading
import time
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


def test_non_2xx_fails(make_stub):
    stub = make_stub(
        lambda m, p, b: (404, {"detail": "entity not found"}) if p.endswith("/b") else (200, {})
    )
    result = run_prune("tombstone", "--base", stub.base, "--kind", "entities", ids=["a", "b", "c"])
    assert result.returncode == 1
    assert "HTTP 404" in result.stderr
    assert [p for _, p, _, _ in stub.requests] == ["/entities/a", "/entities/b"]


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


def qdrant_stub(existing: set[str], *, collection_status: int = 200):
    def respond(method, path, body):
        if method == "GET":
            return collection_status, {"result": {}}
        if path.endswith("/points"):
            return 200, {"result": [{"id": i} for i in body["ids"] if i in existing]}
        if "/points/delete" in path:
            for i in body["points"]:
                existing.discard(i)
            return 200, {"result": {"status": "completed"}}
        return 500, {}

    return respond


def test_qdrant_missing_collection_is_zero(make_stub):
    stub = make_stub(qdrant_stub(set(), collection_status=404))
    result = run_prune(
        "qdrant", "--base", stub.base, "--collection", "default__git", ids=["a", "b"]
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "0"
    assert [m for m, *_ in stub.requests] == ["GET"]


def test_qdrant_deletes_only_existing_points_in_batches(make_stub):
    ids = [f"id-{n:04d}" for n in range(1200)]
    existing = {i for n, i in enumerate(ids) if n % 3 == 0 and n < 1000}
    expected = len(existing)
    stub = make_stub(qdrant_stub(existing))
    result = run_prune("qdrant", "--base", stub.base, "--collection", "default__git", ids=ids)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == str(expected)
    lookups = [b for m, p, b, _ in stub.requests if p == "/collections/default__git/points"]
    assert [len(b["ids"]) for b in lookups] == [500, 500, 200]
    assert all(b["with_payload"] is False and b["with_vector"] is False for b in lookups)
    deletes = [(p, b) for m, p, b, _ in stub.requests if "/points/delete" in p]
    # The last lookup batch (ids 1000-1199) has no existing point, so no delete.
    assert len(deletes) == 2
    assert all(p.endswith("?wait=true") for p, _ in deletes)
    assert all(len(b["points"]) <= 500 for _, b in deletes)
    assert sum(len(b["points"]) for _, b in deletes) == expected


def test_qdrant_second_run_deletes_nothing(make_stub):
    existing = {"a", "b"}
    stub = make_stub(qdrant_stub(existing))
    first = run_prune("qdrant", "--base", stub.base, "--collection", "c", ids=["a", "b", "x"])
    second = run_prune("qdrant", "--base", stub.base, "--collection", "c", ids=["a", "b", "x"])
    assert (first.stdout.strip(), second.stdout.strip()) == ("2", "0")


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
    result = run_prune("qdrant", "--base", schemeless, "--collection", "c", ids=["a", "b"])
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "1"


def test_qdrant_error_fails(make_stub):
    stub = make_stub(lambda m, p, b: (200, {}) if m == "GET" else (500, {"status": "error"}))
    result = run_prune("qdrant", "--base", stub.base, "--collection", "c", ids=["a"])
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
    result = run_prune("qdrant", "--base", stub.base, "--collection", "c", ids=["a"])
    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    assert "points lookup" in result.stderr
    assert not any("/points/delete" in p for _, p, _, _ in stub.requests)


@pytest.mark.parametrize(
    "args",
    [
        ["qdrant", "--base", "http://x", "--collection", "c", "--batch", "0"],
        ["qdrant", "--base", "http://x", "--collection", "c", "--batch", "-5"],
        ["qdrant", "--base", "http://x", "--collection", "c", "--timeout", "0"],
        ["tombstone", "--base", "http://x", "--kind", "entities", "--timeout", "-1"],
        ["tombstone", "--base", "http://x", "--kind", "entities", "--timeout", "inf"],
        ["qdrant", "--base", "http://x", "--collection", "c", "--timeout", "nan"],
    ],
)
def test_non_positive_batch_or_timeout_is_refused(args):
    result = run_prune(*args, ids=["a"])
    assert result.returncode == 2
    assert "greater than 0" in result.stderr
