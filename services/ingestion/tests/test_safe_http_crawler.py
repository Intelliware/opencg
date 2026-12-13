"""Safe outbound HTTP (`opencg_ingestion.safe_http`): addresses, pinning, redirects, limits.

Offline only: requests go through `httpx.MockTransport`, or through the real
pinned transport with a fake resolver and an in-memory network backend.
"""

from __future__ import annotations

import socket
import time

import httpcore
import httpx
import pytest
from opencg_ingestion import safe_http
from opencg_ingestion.safe_http import (
    FetchError,
    FetchPolicy,
    FetchTimeout,
    HttpStatusError,
    PinnedBackend,
    ResponseTooLarge,
    UnexpectedContentType,
    UnsafeUrlError,
    check_address,
    check_url,
    safe_get,
)

PUBLIC_V4 = "93.184.216.34"
PUBLIC_V6 = "2606:2800:220:1:248:1893:25c8:1946"


def resolver_for(*addresses: str):
    def resolve(host, port, type=socket.SOCK_STREAM):
        out = []
        for address in addresses:
            family = socket.AF_INET6 if ":" in address else socket.AF_INET
            out.append((family, socket.SOCK_STREAM, 6, "", (address, port or 443)))
        return out

    return resolve


# --- addresses -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("address", "category"),
    [
        ("127.0.0.1", "a loopback address"),
        ("::1", "a loopback address"),
        ("169.254.169.254", "a cloud metadata address"),
        ("169.254.170.2", "a cloud metadata address"),
        ("fd00:ec2::254", "a cloud metadata address"),
        ("100.100.100.200", "a cloud metadata address"),
        ("169.254.1.1", "a link-local address"),
        ("fe80::1", "a link-local address"),
        ("0.0.0.0", "an unspecified address"),
        ("0.0.0.1", "an unspecified address"),
        ("0.255.255.255", "an unspecified address"),
        ("224.0.0.1", "a multicast address"),
        ("ff02::1", "a multicast address"),
        ("240.0.0.1", "a reserved address"),
        ("::ffff:127.0.0.1", "a loopback address"),
        ("64:ff9b::a9fe:a9fe", "a cloud metadata address"),
        ("2002:7f00:0001::", "a loopback address"),
        ("64:ff9b:1::7f00:1", "a loopback address"),  # local-use NAT64
        ("::127.0.0.1", "a loopback address"),  # IPv4-compatible
        ("::ffff:0:7f00:1", "a loopback address"),  # SIIT
        ("::169.254.169.254", "a cloud metadata address"),
    ],
)
def test_always_refused_even_when_private_is_allowed(address, category):
    assert check_address(address, private_ok=True) == category
    assert check_address(address, private_ok=False) == category


@pytest.mark.parametrize(
    "address", ["10.0.0.5", "172.16.0.1", "192.168.1.1", "100.64.0.1", "fc00::1", "::ffff:10.0.0.5"]
)
def test_private_needs_the_allow_list(address):
    assert check_address(address, private_ok=False) == "a private address"
    assert check_address(address, private_ok=True) is None


def test_public_addresses_pass():
    assert check_address(PUBLIC_V4, private_ok=False) is None
    assert check_address(PUBLIC_V6, private_ok=False) is None


def test_check_url_scheme_credentials_and_ip_literals():
    policy = FetchPolicy()
    assert str(check_url("https://docs.example.com/a", policy)) == "https://docs.example.com/a"
    with pytest.raises(UnsafeUrlError, match="scheme 'http'"):
        check_url("http://docs.example.com/", policy)
    with pytest.raises(UnsafeUrlError, match="user name or password"):
        check_url("https://user:<PASSWORD>@docs.example.com/", policy)
    with pytest.raises(UnsafeUrlError, match="loopback"):
        check_url("https://127.0.0.1/", policy)
    with pytest.raises(UnsafeUrlError, match="metadata"):
        check_url("https://[::ffff:169.254.169.254]/", policy)


# --- the pinned backend ---------------------------------------------------------


class RecordingBackend(httpcore.NetworkBackend):
    """In-memory network: records the address dialled and the bytes written."""

    def __init__(self, response: list[bytes], fail: set[str] = frozenset()) -> None:
        self.response = response
        self.fail = set(fail)
        self.dialled: list[str] = []
        self.written = bytearray()

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        self.dialled.append(host)
        if host in self.fail:
            raise httpcore.ConnectError("unreachable")
        backend = self

        class Stream(httpcore.MockStream):
            def write(self, buffer, timeout=None):
                backend.written.extend(buffer)

        return Stream(list(self.response))

    def connect_unix_socket(self, *args, **kwargs):
        raise AssertionError("not used")

    def sleep(self, seconds):
        return None


OK_TEXT = [
    b"HTTP/1.1 200 OK\r\n",
    b"Content-Type: text/plain\r\n",
    b"Content-Length: 2\r\n",
    b"\r\n",
    b"ok",
]


def test_requests_go_through_the_pinned_backend():
    inner = RecordingBackend(OK_TEXT)
    response = safe_get(
        "https://docs.example.com/a",
        FetchPolicy(),
        resolver=resolver_for(PUBLIC_V4),
        inner_backend=inner,
    )
    assert response.content == b"ok"
    assert inner.dialled == [PUBLIC_V4]
    assert b"Host: docs.example.com" in bytes(inner.written)


def test_client_pool_uses_pinned_backend():
    client = safe_http.safe_client(FetchPolicy(), safe_http.Deadline(5))
    pool = client._transport._pool  # the private attribute safe_client replaces
    assert isinstance(pool._network_backend, PinnedBackend)
    client.close()


def test_the_next_checked_address_is_tried():
    inner = RecordingBackend(OK_TEXT, fail={PUBLIC_V6})
    safe_get(
        "https://docs.example.com/a",
        FetchPolicy(),
        resolver=resolver_for(PUBLIC_V6, PUBLIC_V4),
        inner_backend=inner,
    )
    assert inner.dialled == [PUBLIC_V6, PUBLIC_V4]


def test_metadata_address_refused_without_naming_it():
    inner = RecordingBackend(OK_TEXT)
    with pytest.raises(UnsafeUrlError) as excinfo:
        safe_get(
            "https://meta.example.com/",
            FetchPolicy(),
            resolver=resolver_for("169.254.169.254"),
            inner_backend=inner,
        )
    assert "meta.example.com" in str(excinfo.value)
    assert "169.254" not in str(excinfo.value)
    assert inner.dialled == []


def test_private_address_needs_the_allow_list():
    with pytest.raises(UnsafeUrlError, match="allow_private_hosts"):
        safe_get(
            "https://wiki.corp.example/",
            FetchPolicy(),
            resolver=resolver_for("10.0.0.5"),
            inner_backend=RecordingBackend(OK_TEXT),
        )
    inner = RecordingBackend(OK_TEXT)
    policy = FetchPolicy(allow_private_hosts=frozenset({"wiki.corp.example"}))
    assert (
        safe_get(
            "https://wiki.corp.example/",
            policy,
            resolver=resolver_for("10.0.0.5"),
            inner_backend=inner,
        ).content
        == b"ok"
    )
    assert inner.dialled == ["10.0.0.5"]


def test_loopback_refused_even_when_allow_listed():
    policy = FetchPolicy(allow_private_hosts=frozenset({"wiki.corp.example"}))
    with pytest.raises(UnsafeUrlError, match="loopback"):
        safe_get(
            "https://wiki.corp.example/",
            policy,
            resolver=resolver_for("127.0.0.1"),
            inner_backend=RecordingBackend(OK_TEXT),
        )


def test_mixed_dns_answer_refused():
    inner = RecordingBackend(OK_TEXT)
    with pytest.raises(UnsafeUrlError, match="private"):
        safe_get(
            "https://docs.example.com/",
            FetchPolicy(),
            resolver=resolver_for(PUBLIC_V4, "10.0.0.5"),
            inner_backend=inner,
        )
    assert inner.dialled == []


@pytest.mark.parametrize("address", ["::ffff:127.0.0.1", "64:ff9b::a9fe:a9fe"])
def test_embedded_ipv4_refused(address):
    with pytest.raises(UnsafeUrlError):
        safe_get(
            "https://docs.example.com/",
            FetchPolicy(),
            resolver=resolver_for(address),
            inner_backend=RecordingBackend(OK_TEXT),
        )


def test_proxy_settings_are_ignored(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example:3128")
    inner = RecordingBackend(OK_TEXT)
    safe_get(
        "https://docs.example.com/",
        FetchPolicy(),
        resolver=resolver_for(PUBLIC_V4),
        inner_backend=inner,
    )
    assert inner.dialled == [PUBLIC_V4]


# --- redirects, limits and statuses (on a mock transport) -----------------------


def mock(handler):
    return httpx.MockTransport(handler)


def stream(data: bytes):
    """A streamed body: `httpx.Response(content=bytes)` is read eagerly, unlike a real one."""
    yield data


def test_redirect_to_a_private_address_refused():
    def handler(request):
        return httpx.Response(302, headers={"Location": "https://10.0.0.5/"})

    with pytest.raises(UnsafeUrlError, match="private"):
        safe_get("https://docs.example.com/", FetchPolicy(), transport=mock(handler))


def test_https_to_http_redirect_refused():
    def handler(request):
        return httpx.Response(301, headers={"Location": "http://docs.example.com/"})

    policy = FetchPolicy(schemes=frozenset({"https", "http"}))
    with pytest.raises(UnsafeUrlError, match="https to http"):
        safe_get("https://docs.example.com/", policy, transport=mock(handler))


def test_redirect_followed_and_sensitive_header_dropped_across_origins():
    seen = []

    def handler(request):
        seen.append((str(request.url), request.headers.get("authorization")))
        if request.url.host == "a.example.com":
            return httpx.Response(302, headers={"Location": "https://b.example.com/x"})
        return httpx.Response(200, headers={"Content-Type": "text/plain"}, content=stream(b"hi"))

    response = safe_get(
        "https://a.example.com/",
        FetchPolicy(),
        headers={"Authorization": "Bearer <TOKEN>"},
        sensitive_headers=["Authorization"],
        transport=mock(handler),
    )
    assert response.url == "https://b.example.com/x"
    assert seen == [("https://a.example.com/", "Bearer <TOKEN>"), ("https://b.example.com/x", None)]


def test_redirect_limit():
    def handler(request):
        return httpx.Response(302, headers={"Location": "/again"})

    with pytest.raises(FetchError, match="more than 3 redirects"):
        safe_get("https://docs.example.com/", FetchPolicy(), transport=mock(handler))


def test_unfollowed_redirect_with_a_zero_limit():
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(301, headers={"Location": "../b?x=1"})

    response = safe_get(
        "https://docs.example.com/a/c", FetchPolicy(max_redirects=0), transport=mock(handler)
    )
    assert response.status_code == 301
    assert response.location == "https://docs.example.com/b?x=1"
    assert response.content == b""
    assert calls == ["https://docs.example.com/a/c"]


def test_redirect_without_location_is_a_status_error():
    def handler(request):
        return httpx.Response(302)

    with pytest.raises(HttpStatusError) as excinfo:
        safe_get("https://docs.example.com/", FetchPolicy(max_redirects=0), transport=mock(handler))
    assert excinfo.value.status_code == 302


def test_error_status_wins_over_the_media_type():
    def handler(request):
        return httpx.Response(
            503, headers={"Content-Type": "application/json"}, content=b'{"secret": "server text"}'
        )

    policy = FetchPolicy(accept_content_types=("text/html",))
    with pytest.raises(HttpStatusError) as excinfo:
        safe_get("https://docs.example.com/", policy, transport=mock(handler))
    assert excinfo.value.status_code == 503
    assert "server text" not in str(excinfo.value)


def test_unaccepted_media_type_refused_before_the_body():
    read = []

    def body():
        read.append(True)
        yield b"%PDF-"

    def handler(request):
        return httpx.Response(200, headers={"Content-Type": "application/pdf"}, content=body())

    policy = FetchPolicy(accept_content_types=("text/html",))
    with pytest.raises(UnexpectedContentType) as excinfo:
        safe_get("https://docs.example.com/", policy, transport=mock(handler))
    assert excinfo.value.media_type == "application/pdf"
    assert read == []


def test_oversized_by_content_length():
    def handler(request):
        return httpx.Response(200, headers={"Content-Type": "text/plain"}, content=b"x" * 2048)

    with pytest.raises(ResponseTooLarge):
        safe_get("https://docs.example.com/", FetchPolicy(max_bytes=1024), transport=mock(handler))


def test_oversized_response_refused_while_streaming():
    sent = []

    def body():
        for _ in range(100):
            sent.append(1)
            yield b"x" * 512

    def handler(request):
        return httpx.Response(200, headers={"Content-Type": "text/plain"}, content=body())

    with pytest.raises(ResponseTooLarge):
        safe_get("https://docs.example.com/", FetchPolicy(max_bytes=1024), transport=mock(handler))
    assert len(sent) < 100


def test_one_deadline_covers_the_whole_call():
    now = [0.0]

    def clock():
        return now[0]

    def handler(request):
        now[0] += 6  # each hop takes six seconds
        if request.url.path == "/":
            return httpx.Response(302, headers={"Location": "/next"})
        return httpx.Response(200, headers={"Content-Type": "text/plain"}, content=stream(b"late"))

    with pytest.raises(FetchTimeout):
        safe_get(
            "https://docs.example.com/",
            FetchPolicy(timeout_seconds=10),
            clock=clock,
            transport=mock(handler),
        )


def test_media_type_property():
    def handler(request):
        return httpx.Response(
            200, headers={"Content-Type": "Text/HTML; charset=utf-8"}, content=stream(b"<p>")
        )

    response = safe_get("https://docs.example.com/", FetchPolicy(), transport=mock(handler))
    assert response.media_type == "text/html"


@pytest.mark.parametrize("host", ["127.0.0.1", "[::1]", "169.254.169.254", "10.0.0.5"])
def test_the_pinned_backend_refuses_an_ip_literal_on_its_own(host):
    backend = PinnedBackend(
        FetchPolicy(), safe_http.Deadline(5, time.monotonic), inner=RecordingBackend(OK_TEXT)
    )
    with pytest.raises(UnsafeUrlError):
        backend.connect_tcp(host, 443)


def test_the_pinned_backend_allows_a_public_ip_literal():
    inner = RecordingBackend(OK_TEXT)
    backend = PinnedBackend(FetchPolicy(), safe_http.Deadline(5, time.monotonic), inner=inner)
    backend.connect_tcp(PUBLIC_V4, 443)
    assert inner.dialled == [PUBLIC_V4]


@pytest.mark.parametrize("content_type", ["text/x+json", "text/html+json", "application/+json"])
def test_plus_suffix_only_matches_its_top_level_type(content_type):
    def handler(request):
        return httpx.Response(200, headers={"Content-Type": content_type}, content=stream(b"{}"))

    policy = FetchPolicy(accept_content_types=("application/json", "application/+json"))
    with pytest.raises(UnexpectedContentType):
        safe_get("https://docs.example.com/", policy, transport=mock(handler))


def test_plus_suffix_matches_valid_application_subtype():
    def handler(request):
        return httpx.Response(
            200, headers={"Content-Type": "application/problem+json"}, content=stream(b"{}")
        )

    policy = FetchPolicy(accept_content_types=("application/json", "application/+json"))
    assert safe_get("https://docs.example.com/", policy, transport=mock(handler)).content == b"{}"


@pytest.mark.parametrize("address", ["64:ff9b:1::8.8.8.8", "::8.8.8.8", "::ffff:0:8.8.8.8"])
def test_non_global_embedded_ipv4_prefixes_are_refused(address):
    assert check_address(address, private_ok=False) is not None


def test_cookies_are_not_replayed_across_redirects():
    seen_cookies: list[str | None] = []

    def handler(request):
        seen_cookies.append(request.headers.get("cookie"))
        if request.url.path == "/a":
            return httpx.Response(
                302,
                headers={"Location": "/b", "Set-Cookie": "sid=secret; Path=/"},
            )
        return httpx.Response(200, headers={"Content-Type": "text/plain"}, content=stream(b"ok"))

    safe_get("https://docs.example.com/a", FetchPolicy(), transport=mock(handler))
    assert seen_cookies == [None, None]


def test_compressed_response_is_refused():
    def handler(request):
        return httpx.Response(
            200,
            headers={"Content-Type": "text/plain", "Content-Encoding": "gzip"},
            content=stream(b"\x1f\x8b"),
        )

    with pytest.raises(FetchError, match="compressed"):
        safe_get("https://docs.example.com/", FetchPolicy(), transport=mock(handler))
