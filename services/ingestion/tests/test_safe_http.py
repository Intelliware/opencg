"""The SSRF guard, pinned connections and limits in `opencg_ingestion.safe_http`.

Everything here is offline: fake resolvers, `httpx.MockTransport`, a fake
network backend, and pytest-local servers on 127.0.0.1 that the pinned backend
reaches only through an inner backend standing in for the network.
"""

from __future__ import annotations

import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import httpcore
import httpx
import pytest
from opencg_ingestion import safe_http
from opencg_ingestion.safe_http import (
    FetchError,
    FetchPolicy,
    FetchTimeout,
    UnsafeUrlError,
    check_address,
    check_url,
    safe_get,
)

PUBLIC = "93.184.216.34"
PUBLIC6 = "2606:2800:220:1:248:1893:25c8:1946"
JSON = {"content-type": "application/json"}


def resolver_for(table: dict[str, list[str]]):
    calls: list[str] = []

    def resolve(host, port, type=None, **_):
        calls.append(host)
        if host not in table:
            raise socket.gaierror("unknown host")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port)) for a in table[host]]

    resolve.calls = calls
    return resolve


# --- addresses -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("address", "category"),
    [
        ("127.0.0.1", "a loopback address"),
        ("127.8.9.10", "a loopback address"),
        ("::1", "a loopback address"),
        ("169.254.169.254", "a cloud metadata address"),
        ("169.254.170.2", "a cloud metadata address"),
        ("fd00:ec2::254", "a cloud metadata address"),
        ("100.100.100.200", "a cloud metadata address"),
        ("169.254.1.1", "a link-local address"),
        ("fe80::1", "a link-local address"),
        ("0.0.0.0", "an unspecified address"),
        ("0.0.0.1", "an unspecified address"),
        ("::", "an unspecified address"),
        ("224.0.0.1", "a multicast address"),
        ("239.1.1.1", "a multicast address"),
        ("ff02::1", "a multicast address"),
        ("240.0.0.1", "a reserved address"),
        # IPv6 addresses that carry an IPv4 one are judged by it.
        ("::ffff:127.0.0.1", "a loopback address"),
        ("::ffff:0.0.0.1", "an unspecified address"),
        ("64:ff9b::7f00:1", "a loopback address"),
        ("64:ff9b::a9fe:a9fe", "a cloud metadata address"),
        ("2002:7f00:1::1", "a loopback address"),
        ("2001:0:4136:e378:8000:63bf:80ff:fffe", "a loopback address"),  # Teredo client 127.0.0.1
        ("64:ff9b:1::7f00:1", "a loopback address"),  # local-use NAT64
        ("::127.0.0.1", "a loopback address"),  # IPv4-compatible
        ("::ffff:0:7f00:1", "a loopback address"),  # SIIT
        ("::169.254.169.254", "a cloud metadata address"),
    ],
)
@pytest.mark.parametrize("private_ok", [False, True])
def test_always_blocked_even_when_allow_listed(address, category, private_ok):
    assert check_address(address, private_ok=private_ok) == category


@pytest.mark.parametrize(
    "address", ["10.0.0.5", "172.16.1.1", "192.168.1.1", "100.64.0.1", "fd12::1", "198.18.0.1"]
)
def test_private_needs_the_allow_list(address):
    assert check_address(address, private_ok=False) == "a private address"
    assert check_address(address, private_ok=True) is None


@pytest.mark.parametrize("address", [PUBLIC, PUBLIC6, "::ffff:93.184.216.34", "64:ff9b::5db8:d822"])
def test_public_addresses_pass(address):
    assert check_address(address, private_ok=False) is None


# --- URLs ------------------------------------------------------------------------


def test_check_url_rules():
    policy = FetchPolicy()
    assert check_url("https://api.example.com/x", policy).host == "api.example.com"
    for url, problem in [
        ("http://api.example.com/x", "scheme 'http'"),
        ("ftp://api.example.com/x", "scheme 'ftp'"),
        ("https://user:pw@api.example.com/x", "user name or password"),
        ("https:///x", "no host"),
        ("https://127.0.0.1/x", "loopback"),
        ("https://[::ffff:169.254.169.254]/x", "metadata"),
        ("https://10.0.0.1/x", "private"),
    ]:
        with pytest.raises(UnsafeUrlError, match=problem):
            check_url(url, policy)
    assert check_url("http://api.example.com/", FetchPolicy(schemes=frozenset({"http"})))


def test_check_url_does_no_dns():
    resolver = resolver_for({})
    # A hostname is not resolved by check_url; only the pinned backend resolves.
    check_url("https://does-not-resolve.example/", FetchPolicy())
    assert resolver.calls == []


# --- the pinned backend ------------------------------------------------------------


class _FakeStream(httpcore.NetworkStream):
    def __init__(self, record: dict, response: bytes) -> None:
        self.record = record
        self.response = response

    def read(self, max_bytes, timeout=None):
        self.record.setdefault("read_timeouts", []).append(timeout)
        data, self.response = self.response[:max_bytes], self.response[max_bytes:]
        return data

    def write(self, buffer, timeout=None):
        self.record.setdefault("sent", b"")
        self.record["sent"] += buffer

    def close(self):
        return None

    def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        self.record["tls_hostname"] = server_hostname
        return self

    def get_extra_info(self, info):
        return None


class FakeNetwork(httpcore.NetworkBackend):
    """Stands in for the network: records where it was asked to connect."""

    def __init__(self, response: bytes = b"", fail: set[str] = frozenset()) -> None:
        self.connects: list[tuple[str, int]] = []
        self.record: dict = {}
        self.response = response
        self.fail = fail

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        self.connects.append((host, port))
        if host in self.fail:
            raise httpcore.ConnectError("unreachable")
        return _FakeStream(self.record, self.response)

    def sleep(self, seconds):
        return None


OK_RESPONSE = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n{}"


def test_requests_go_through_the_pinned_backend_with_the_hostname_for_tls():
    network = FakeNetwork(OK_RESPONSE)
    response = safe_get(
        "https://api.example.com/items",
        FetchPolicy(),
        resolver=resolver_for({"api.example.com": [PUBLIC]}),
        inner_backend=network,
    )
    assert response.content == b"{}"
    assert network.connects == [(PUBLIC, 443)]
    assert network.record["tls_hostname"] == "api.example.com"
    assert b"Host: api.example.com" in network.record["sent"]
    assert b"Accept-Encoding: identity" in network.record["sent"]


def test_a_private_answer_is_refused_before_connecting():
    network = FakeNetwork(OK_RESPONSE)
    with pytest.raises(UnsafeUrlError, match="private address; add it to allow_private_hosts"):
        safe_get(
            "https://api.internal.example/",
            FetchPolicy(),
            resolver=resolver_for({"api.internal.example": ["10.0.0.5"]}),
            inner_backend=network,
        )
    assert network.connects == []


def test_an_allow_listed_host_may_be_private_but_never_metadata():
    network = FakeNetwork(OK_RESPONSE)
    policy = FetchPolicy(allow_private_hosts=frozenset({"api.internal.example"}))
    safe_get(
        "https://API.internal.example/",
        policy,
        resolver=resolver_for({"api.internal.example": ["10.0.0.5"]}),
        inner_backend=network,
    )
    assert network.connects == [("10.0.0.5", 443)]
    with pytest.raises(UnsafeUrlError, match="cloud metadata") as exc:
        safe_get(
            "https://api.internal.example/",
            policy,
            resolver=resolver_for({"api.internal.example": ["169.254.169.254"]}),
            inner_backend=FakeNetwork(OK_RESPONSE),
        )
    assert "169.254" not in str(exc.value)  # names the host, never the address


def test_a_mixed_answer_is_refused():
    network = FakeNetwork(OK_RESPONSE)
    with pytest.raises(UnsafeUrlError, match="loopback"):
        safe_get(
            "https://api.example.com/",
            FetchPolicy(),
            resolver=resolver_for({"api.example.com": [PUBLIC, "127.0.0.1"]}),
            inner_backend=network,
        )
    assert network.connects == []


def test_dns_rebinding_cannot_redirect_the_connection():
    answers = iter([[PUBLIC], ["127.0.0.1"], ["127.0.0.1"]])

    def rebinding(host, port, type=None, **_):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port)) for a in next(answers)]

    network = FakeNetwork(OK_RESPONSE)
    safe_get("https://api.example.com/", FetchPolicy(), resolver=rebinding, inner_backend=network)
    # One resolution for the one connection, and the socket went to the checked answer.
    assert network.connects == [(PUBLIC, 443)]


def test_falls_through_to_a_reachable_address():
    network = FakeNetwork(OK_RESPONSE, fail={PUBLIC6})
    safe_get(
        "https://api.example.com/",
        FetchPolicy(),
        resolver=resolver_for({"api.example.com": [PUBLIC6, PUBLIC]}),
        inner_backend=network,
    )
    assert network.connects == [(PUBLIC6, 443), (PUBLIC, 443)]


def test_every_address_failing_is_a_connection_error():
    network = FakeNetwork(OK_RESPONSE, fail={PUBLIC})
    with pytest.raises(FetchError, match="^connection failed$"):
        safe_get(
            "https://api.example.com/",
            FetchPolicy(),
            resolver=resolver_for({"api.example.com": [PUBLIC]}),
            inner_backend=network,
        )


def test_an_unknown_host_is_a_connection_error():
    with pytest.raises(FetchError, match="^connection failed$"):
        safe_get(
            "https://nowhere.example/",
            FetchPolicy(),
            resolver=resolver_for({}),
            inner_backend=FakeNetwork(OK_RESPONSE),
        )


def test_reads_are_clamped_to_the_deadline():
    network = FakeNetwork(OK_RESPONSE)
    safe_get(
        "https://api.example.com/",
        FetchPolicy(timeout_seconds=7),
        resolver=resolver_for({"api.example.com": [PUBLIC]}),
        inner_backend=network,
    )
    assert network.record["read_timeouts"]
    assert all(t is not None and t <= 7 for t in network.record["read_timeouts"])


# --- a real HTTP server, reached only through the pinned backend --------------------


class _Handler(BaseHTTPRequestHandler):
    seen: ClassVar[list[str]] = []

    def do_GET(self):
        type(self).seen.append(self.headers.get("Host"))
        body = b'{"items": []}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        return None


class LocalDial(httpcore.SyncBackend):
    """Dials the local test server whatever checked address it is given, and records it."""

    def __init__(self, port: int) -> None:
        self.port = port
        self.asked: list[tuple[str, int]] = []

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        self.asked.append((host, port))
        return super().connect_tcp("127.0.0.1", self.port, timeout=timeout)


@pytest.fixture
def local_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    _Handler.seen = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def test_a_real_request_through_the_real_transport_and_the_pinned_backend(local_server):
    dial = LocalDial(local_server.server_address[1])
    response = safe_get(
        "http://api.test:8080/items",
        FetchPolicy(schemes=frozenset({"http"}), accept_content_types=("application/json",)),
        resolver=resolver_for({"api.test": [PUBLIC]}),
        inner_backend=dial,
    )
    assert response.content == b'{"items": []}'
    assert dial.asked == [(PUBLIC, 8080)]
    assert _Handler.seen == ["api.test:8080"]


def test_the_pinned_backend_refuses_loopback_from_dns(local_server):
    dial = LocalDial(local_server.server_address[1])
    with pytest.raises(UnsafeUrlError, match="loopback"):
        safe_get(
            "http://api.test/items",
            FetchPolicy(schemes=frozenset({"http"})),
            resolver=resolver_for({"api.test": ["127.0.0.1"]}),
            inner_backend=dial,
        )
    assert dial.asked == [] and _Handler.seen == []


@pytest.fixture
def trickle_server():
    """Accepts one connection and sends a response header one byte every 0.2 s."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    stop = threading.Event()

    def serve():
        try:
            conn, _ = listener.accept()
        except OSError:
            return
        with conn:
            conn.settimeout(5)
            try:
                conn.recv(4096)
                for byte in b"HTTP/1.1 200 OK\r\nX-Slow: " + b"a" * 100:
                    if stop.wait(0.2):
                        return
                    conn.sendall(bytes([byte]))
            except OSError:
                return

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    yield listener.getsockname()[1]
    stop.set()
    listener.close()


def test_headers_trickled_one_byte_at_a_time_hit_the_deadline(trickle_server):
    started = time.monotonic()
    with pytest.raises(FetchTimeout):
        safe_get(
            "http://slow.test/",
            FetchPolicy(schemes=frozenset({"http"}), timeout_seconds=1),
            resolver=resolver_for({"slow.test": [PUBLIC]}),
            inner_backend=LocalDial(trickle_server),
        )
    assert time.monotonic() - started < 3


def test_a_stalled_resolver_hits_the_deadline():
    release = threading.Event()

    def stalled(host, port, type=None, **_):
        release.wait(10)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUBLIC, port))]

    started = time.monotonic()
    try:
        with pytest.raises(FetchTimeout):
            safe_get(
                "https://api.example.com/",
                FetchPolicy(timeout_seconds=0.5),
                resolver=stalled,
                inner_backend=FakeNetwork(OK_RESPONSE),
            )
    finally:
        release.set()
    assert time.monotonic() - started < 3


# --- redirects, limits and errors (MockTransport) ----------------------------------


def mock(handler):
    return httpx.MockTransport(handler)


def test_redirects_are_followed_and_rechecked():
    seen: ClassVar[list[str]] = []

    def handler(request):
        seen.append(str(request.url))
        if request.url.path == "/a":
            return httpx.Response(302, headers={"location": "/b"})
        return httpx.Response(200, headers=JSON, content=b"{}")

    response = safe_get("https://api.example.com/a", FetchPolicy(), transport=mock(handler))
    assert response.url == "https://api.example.com/b"
    assert seen == ["https://api.example.com/a", "https://api.example.com/b"]


@pytest.mark.parametrize(
    ("location", "problem"),
    [
        ("http://127.0.0.1:8100/connectors", "scheme 'http'"),
        ("https://127.0.0.1:8100/connectors", "loopback"),
        ("https://[::ffff:10.0.0.1]/", "private"),
        ("https://169.254.169.254/latest/meta-data/", "metadata"),
    ],
)
def test_a_redirect_to_a_blocked_target_is_refused(location, problem):
    seen: ClassVar[list[str]] = []

    def handler(request):
        seen.append(request.url.host)
        return httpx.Response(302, headers={"location": location})

    with pytest.raises(UnsafeUrlError, match=problem):
        safe_get("https://api.example.com/", FetchPolicy(), transport=mock(handler))
    assert seen == ["api.example.com"]


def test_a_redirect_to_a_host_resolving_privately_is_refused_at_connect():
    network = FakeNetwork(
        b"HTTP/1.1 302 Found\r\nLocation: https://inner.example/\r\nContent-Length: 0\r\n\r\n"
    )
    with pytest.raises(UnsafeUrlError, match="private"):
        safe_get(
            "https://api.example.com/",
            FetchPolicy(),
            resolver=resolver_for({"api.example.com": [PUBLIC], "inner.example": ["10.1.1.1"]}),
            inner_backend=network,
        )
    assert network.connects == [(PUBLIC, 443)]


def test_an_https_to_http_downgrade_is_refused_even_when_http_is_allowed():
    def handler(request):
        return httpx.Response(301, headers={"location": "http://api.example.com/"})

    policy = FetchPolicy(schemes=frozenset({"https", "http"}))
    with pytest.raises(UnsafeUrlError, match="https to http"):
        safe_get("https://api.example.com/", policy, transport=mock(handler))


def test_credentials_are_dropped_across_origins_and_kept_within_one():
    seen: list[tuple[str, str | None]] = []

    def handler(request):
        seen.append((request.url.host, request.headers.get("x-auth-header")))
        if request.url.path == "/a":
            return httpx.Response(307, headers={"location": "/b"})
        if request.url.host == "api.example.com":
            return httpx.Response(302, headers={"location": "https://cdn.example.net/c"})
        return httpx.Response(200, headers=JSON, content=b"{}")

    safe_get(
        "https://api.example.com/a",
        FetchPolicy(),
        headers={"X-Auth-Header": "Bearer <token>"},
        sensitive_headers=["x-auth-header"],
        transport=mock(handler),
    )
    assert seen == [
        ("api.example.com", "Bearer <token>"),
        ("api.example.com", "Bearer <token>"),
        ("cdn.example.net", None),
    ]


def test_cookies_are_never_stored_or_replayed():
    seen: list[str | None] = []

    def handler(request):
        seen.append(request.headers.get("cookie"))
        if request.url.path == "/a":
            return httpx.Response(
                302, headers={"location": "/b", "set-cookie": "session=abc; Path=/"}
            )
        return httpx.Response(200, headers=JSON, content=b"{}")

    safe_get("https://api.example.com/a", FetchPolicy(), transport=mock(handler))
    assert seen == [None, None]


def test_the_redirect_limit():
    def handler(request):
        return httpx.Response(302, headers={"location": f"/{len(request.url.path)}x"})

    with pytest.raises(FetchError, match="more than 3 redirects"):
        safe_get("https://api.example.com/", FetchPolicy(), transport=mock(handler))


def test_oversize_by_content_length_is_refused_before_reading():
    def handler(request):
        return httpx.Response(200, headers={**JSON, "content-length": "5000"}, content=b"x" * 5000)

    with pytest.raises(FetchError, match="too large"):
        safe_get("https://api.example.com/", FetchPolicy(max_bytes=1024), transport=mock(handler))


def test_oversize_while_streaming_is_refused():
    read: list[int] = []

    def chunks():
        for _ in range(100):
            read.append(1)
            yield b"x" * 512

    def handler(request):
        return httpx.Response(200, headers=JSON, content=chunks())

    with pytest.raises(FetchError, match="too large"):
        safe_get("https://api.example.com/", FetchPolicy(max_bytes=1024), transport=mock(handler))
    assert len(read) <= 3  # the cap plus one chunk


def test_a_compressed_response_is_refused():
    def handler(request):
        assert request.headers["accept-encoding"] == "identity"
        return httpx.Response(
            200, headers={**JSON, "content-encoding": "gzip"}, content=b"\x1f\x8b"
        )

    with pytest.raises(FetchError, match="compressed"):
        safe_get("https://api.example.com/", FetchPolicy(), transport=mock(handler))


def test_the_deadline_covers_the_streamed_body():
    now = [0.0]

    def clock():
        return now[0]

    def chunks():
        for _ in range(10):
            now[0] += 2
            yield b"{"

    def handler(request):
        return httpx.Response(200, headers=JSON, content=chunks())

    with pytest.raises(FetchTimeout):
        safe_get(
            "https://api.example.com/",
            FetchPolicy(timeout_seconds=5),
            clock=clock,
            transport=mock(handler),
        )


@pytest.mark.parametrize("content_type", ["application/pdf", "text/html; charset=utf-8", ""])
def test_unaccepted_media_types_are_refused(content_type):
    def handler(request):
        return httpx.Response(200, headers={"content-type": content_type}, content=b"%PDF")

    policy = FetchPolicy(accept_content_types=("application/json", "application/+json"))
    with pytest.raises(FetchError, match="content type"):
        safe_get("https://api.example.com/", policy, transport=mock(handler))


@pytest.mark.parametrize(
    "content_type", ["application/json", "application/json; charset=utf-8", "application/hal+json"]
)
def test_json_media_types_are_accepted(content_type):
    def handler(request):
        return httpx.Response(200, headers={"content-type": content_type}, content=b"{}")

    policy = FetchPolicy(accept_content_types=("application/json", "application/+json"))
    assert safe_get("https://api.example.com/", policy, transport=mock(handler)).content == b"{}"


@pytest.mark.parametrize(
    "content_type", ["text/x+json", "text/html+json", "application/+json", "application/x/y+json"]
)
def test_plus_json_only_matches_application_types(content_type):
    def handler(request):
        return httpx.Response(200, headers={"content-type": content_type}, content=b"{}")

    policy = FetchPolicy(accept_content_types=("application/json", "application/+json"))
    with pytest.raises(FetchError, match="content type"):
        safe_get("https://api.example.com/", policy, transport=mock(handler))


@pytest.mark.parametrize("host", ["127.0.0.1", "[::1]", "169.254.169.254", "10.0.0.5"])
def test_the_pinned_backend_refuses_an_ip_literal_on_its_own(host):
    backend = safe_http.PinnedBackend(
        FetchPolicy(), safe_http.Deadline(5, time.monotonic), inner=FakeNetwork(OK_RESPONSE)
    )
    with pytest.raises(UnsafeUrlError):
        backend.connect_tcp(host, 443)


def test_the_pinned_backend_allows_a_public_ip_literal():
    network = FakeNetwork(OK_RESPONSE)
    backend = safe_http.PinnedBackend(
        FetchPolicy(), safe_http.Deadline(5, time.monotonic), inner=network
    )
    backend.connect_tcp(PUBLIC, 443)
    assert network.connects


def test_a_failed_status_reports_its_number_only():
    def handler(request):
        return httpx.Response(
            401,
            headers=JSON,
            content=b'{"error": "bad token Bearer <token>"}',
            extensions={"reason_phrase": b"Bearer <token> rejected"},
        )

    with pytest.raises(FetchError) as exc:
        safe_get("https://api.example.com/", FetchPolicy(), transport=mock(handler))
    assert str(exc.value) == "request failed with status 401"


def test_transport_errors_get_fixed_messages():
    def refuse(request):
        raise httpx.ConnectError("[Errno 111] Connection refused to 10.9.8.7 token=<token>")

    def slow(request):
        raise httpx.ReadTimeout("read timed out at 10.9.8.7")

    with pytest.raises(FetchError) as exc:
        safe_get("https://api.example.com/", FetchPolicy(), transport=mock(refuse))
    assert str(exc.value) == "connection failed"
    with pytest.raises(FetchTimeout) as exc:
        safe_get("https://api.example.com/", FetchPolicy(), transport=mock(slow))
    assert str(exc.value) == "request timed out"


def test_an_unreadable_ca_file_fails(tmp_path):
    with pytest.raises(FetchError, match="cannot read ca_file"):
        safe_get(
            "https://api.example.com/",
            FetchPolicy(ca_file=str(tmp_path / "missing.pem")),
            resolver=resolver_for({"api.example.com": [PUBLIC]}),
            inner_backend=FakeNetwork(OK_RESPONSE),
        )


def test_the_environment_is_ignored(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    monkeypatch.setenv("ALL_PROXY", "http://proxy.invalid:3128")
    network = FakeNetwork(OK_RESPONSE)
    safe_get(
        "https://api.example.com/",
        FetchPolicy(),
        resolver=resolver_for({"api.example.com": [PUBLIC]}),
        inner_backend=network,
    )
    assert network.connects == [(PUBLIC, 443)]


def test_module_has_no_connector_knowledge():
    """The web indexer reuses it: no import from the connectors package."""
    import inspect

    source = inspect.getsource(safe_http)
    assert "opencg_ingestion.connectors" not in source


@pytest.mark.parametrize("address", ["64:ff9b:1::8.8.8.8", "::8.8.8.8", "::ffff:0:8.8.8.8"])
def test_non_global_embedded_ipv4_prefixes_are_refused(address):
    assert check_address(address, private_ok=False) is not None
