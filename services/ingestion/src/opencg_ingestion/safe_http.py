"""Safe outbound HTTP for connectors that fetch configured URLs.

Shared by `add-custom-api-connector` (its design D3) and `add-web-indexer` (its
design D3); both changes build this module to one interface, and whichever
merges second keeps a single copy.

Fetching a URL from configuration, on a timer, with nobody watching, is a
server-side request forgery surface: the URL, a redirect or a DNS answer can
point the ingestion container at Postgres, OPA or a cloud metadata service.
This module is the one way a connector should make such a request:

- `check_url` allows only the policy's schemes and refuses credentials in the
  URL; an IP-literal host is checked at once. It does no DNS.
- `PinnedBackend` is the only code that resolves a hostname. It resolves once
  per TCP connection, refuses the connection if any address is blocked, and
  connects only to the addresses it checked, so a DNS answer that changes
  between check and connect (DNS rebinding) can't redirect it. TLS is still
  verified against the URL's hostname.
- `safe_get` follows redirects itself (re-checking each target, refusing an
  https-to-http downgrade, dropping credential headers across origins), holds
  one deadline over the whole call, refuses compressed responses, caps the
  size while streaming, checks the media type, and reports failures in its own
  words, never with text the server sent.

It has no connector knowledge. With `max_redirects = 0` a redirect is returned
to the caller unfollowed (with `location` set), so a crawler can apply its own
scope and robots.txt checks to every hop. Status, media-type and size failures
have their own `FetchError` subclasses, so a caller can tell them apart.
"""

from __future__ import annotations

import ipaddress
import queue
import socket
import ssl
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from http.cookiejar import CookieJar, DefaultCookiePolicy
from typing import Any

import httpcore
import httpx

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
Resolver = Callable[..., list]
Clock = Callable[[], float]

# Cloud instance-metadata endpoints. 169.254.0.0/16 is link-local anyway;
# 100.100.100.200 (Alibaba) sits in carrier-grade NAT space and needs its own entry.
METADATA_ADDRESSES = frozenset(
    ipaddress.ip_address(a)
    for a in ("169.254.169.254", "169.254.170.2", "fd00:ec2::254", "100.100.100.200")
)
_THIS_NETWORK = ipaddress.ip_network("0.0.0.0/8")
_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_SPECIAL_V6 = (ipaddress.IPv6Address("::"), ipaddress.IPv6Address("::1"))
# Other prefixes whose low 32 bits are an IPv4 address: local-use NAT64, IPv4-compatible, SIIT.
_EMBEDDED_V4 = (
    ipaddress.ip_network("64:ff9b:1::/48"),
    ipaddress.ip_network("::/96"),
    ipaddress.ip_network("::ffff:0:0:0/96"),
)
REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})


class UnsafeUrlError(ValueError):
    """The URL, or an address its host resolves to, is not allowed."""


class FetchError(RuntimeError):
    """The request failed. The message is ours: never server text or a resolved address."""


class FetchTimeout(FetchError):
    """The request passed its deadline."""


class HttpStatusError(FetchError):
    """The final status was outside 2xx (and not a returned redirect)."""

    def __init__(self, status_code: int) -> None:
        super().__init__(f"request failed with status {status_code}")
        self.status_code = status_code


class UnexpectedContentType(FetchError):
    """The response's media type is not one the caller accepts; its body was not read."""

    def __init__(self, media_type: str) -> None:
        super().__init__("response has an unaccepted content type")
        self.media_type = media_type


class ResponseTooLarge(FetchError):
    """The response is larger than the policy's `max_bytes`."""

    def __init__(self) -> None:
        super().__init__("response too large")


@dataclass(frozen=True)
class FetchPolicy:
    schemes: frozenset[str] = frozenset({"https"})
    allow_private_hosts: frozenset[str] = frozenset()
    timeout_seconds: float = 30
    max_bytes: int = 10_000_000
    max_redirects: int = 3
    # Media types (without parameters) the caller accepts; an "application/+json"
    # entry accepts any `application/<subtype>+json`. Empty accepts anything.
    accept_content_types: tuple[str, ...] = ()
    ca_file: str | None = None


@dataclass
class SafeResponse:
    url: str
    status_code: int
    headers: httpx.Headers
    content: bytes = field(repr=False)
    # Set only for a redirect returned unfollowed (`max_redirects = 0`): the
    # `Location` resolved against `url`, not yet checked.
    location: str | None = None

    @property
    def media_type(self) -> str:
        return self.headers.get("content-type", "").split(";", 1)[0].strip().lower()


class Deadline:
    """One deadline for a whole call, redirects included."""

    def __init__(self, seconds: float, clock: Clock = time.monotonic) -> None:
        self.clock = clock
        self.at = clock() + seconds

    def remaining(self) -> float:
        return self.at - self.clock()


# --- addresses ---------------------------------------------------------------


def _parse_ip(value: str | IPAddress) -> IPAddress | None:
    if isinstance(value, ipaddress.IPv4Address | ipaddress.IPv6Address):
        return value
    try:
        return ipaddress.ip_address(value.strip("[]").split("%", 1)[0])
    except ValueError:
        return None


def _always_blocked(ip: IPAddress) -> str | None:
    if ip in METADATA_ADDRESSES:
        return "a cloud metadata address"
    if ip.is_loopback:
        return "a loopback address"
    if ip.is_link_local:
        return "a link-local address"
    if ip.is_unspecified or (ip.version == 4 and ip in _THIS_NETWORK):
        return "an unspecified address"
    if ip.is_multicast:
        return "a multicast address"
    if ip.is_reserved:
        return "a reserved address"
    return None


def _candidates(ip: IPAddress) -> list[IPAddress]:
    """The addresses to judge: an IPv6 address that only carries an IPv4 one is that IPv4."""
    if ip.version == 4:
        return [ip]
    assert isinstance(ip, ipaddress.IPv6Address)
    if ip.ipv4_mapped is not None:
        return [ip.ipv4_mapped]
    if ip in _NAT64:
        return [ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)]
    if ip not in _SPECIAL_V6 and any(ip in net for net in _EMBEDDED_V4):
        return [ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF), ip]
    embedded: list[IPAddress] = []
    if ip.sixtofour is not None:
        embedded.append(ip.sixtofour)
    if ip.teredo is not None:
        embedded.extend(ip.teredo)
    return [*embedded, ip]


def check_address(address: str | IPAddress, *, private_ok: bool) -> str | None:
    """`None` if the address may be connected to, else the category that blocks it."""
    ip = _parse_ip(address)
    if ip is None:
        return "not an IP address"
    candidates = _candidates(ip)
    for candidate in candidates:
        blocked = _always_blocked(candidate)
        if blocked:
            return blocked
    if not private_ok and any(not c.is_global for c in candidates):
        return "a private address"
    return None


def _parse_allow_ip(value: str) -> IPAddress | None:
    try:
        return ipaddress.ip_address(value.strip("[]"))
    except ValueError:
        return None


def _private_ok(host: str, policy: FetchPolicy) -> bool:
    lower = host.lower()
    if lower in policy.allow_private_hosts:
        return True
    ip = _parse_allow_ip(lower)
    if ip is None:
        return False
    return any(_parse_allow_ip(entry) == ip for entry in policy.allow_private_hosts)


def _refuse(host: str, category: str) -> UnsafeUrlError:
    hint = ""
    if category == "a private address":
        hint = "; add it to allow_private_hosts if intended"
    return UnsafeUrlError(f"host {host} resolves to {category}{hint}")


def check_url(url: str | httpx.URL, policy: FetchPolicy) -> httpx.URL:
    """Scheme, host and no credentials. An IP-literal host is checked here; no DNS."""
    try:
        parsed = url if isinstance(url, httpx.URL) else httpx.URL(url)
    except (httpx.InvalidURL, TypeError, ValueError):
        raise UnsafeUrlError("not a valid URL") from None
    scheme = parsed.scheme.lower()
    if scheme not in policy.schemes:
        allowed = ", ".join(sorted(policy.schemes))
        raise UnsafeUrlError(f"scheme {scheme or '(none)'!r} is not allowed (use {allowed})")
    if parsed.userinfo:
        raise UnsafeUrlError("URL must not contain a user name or password")
    host = parsed.host
    if not host:
        raise UnsafeUrlError("URL has no host")
    if _parse_ip(host) is not None:
        category = check_address(host, private_ok=_private_ok(host, policy))
        if category:
            raise _refuse(host, category)
    return parsed


# --- the pinned network backend ----------------------------------------------


class _DeadlineStream(httpcore.NetworkStream):
    """Gives every read, write and TLS handshake at most the time left."""

    def __init__(self, inner: httpcore.NetworkStream, deadline: Deadline) -> None:
        self._inner = inner
        self._deadline = deadline

    def _clamp(self, timeout: float | None, exc: type[Exception]) -> float:
        left = self._deadline.remaining()
        if left <= 0:
            raise exc("deadline passed")
        return left if timeout is None else min(timeout, left)

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        return self._inner.read(max_bytes, self._clamp(timeout, httpcore.ReadTimeout))

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        self._inner.write(buffer, self._clamp(timeout, httpcore.WriteTimeout))

    def close(self) -> None:
        self._inner.close()

    def start_tls(
        self,
        ssl_context: ssl.SSLContext,
        server_hostname: str | None = None,
        timeout: float | None = None,
    ) -> httpcore.NetworkStream:
        inner = self._inner.start_tls(
            ssl_context, server_hostname, self._clamp(timeout, httpcore.ConnectTimeout)
        )
        return _DeadlineStream(inner, self._deadline)

    def get_extra_info(self, info: str) -> Any:
        return self._inner.get_extra_info(info)


class PinnedBackend(httpcore.NetworkBackend):
    """Resolves once per connection, checks every address, connects only to those."""

    def __init__(
        self,
        policy: FetchPolicy,
        deadline: Deadline,
        *,
        resolver: Resolver = socket.getaddrinfo,
        inner: httpcore.NetworkBackend | None = None,
    ) -> None:
        self.policy = policy
        self.deadline = deadline
        self.resolver = resolver
        self.inner = inner or httpcore.SyncBackend()

    def _resolve(self, host: str, port: int) -> list[str]:
        if _parse_ip(host) is not None:
            address = host.strip("[]")
            category = check_address(address, private_ok=_private_ok(address, self.policy))
            if category:
                raise _refuse(address, category)
            return [address]
        left = self.deadline.remaining()
        if left <= 0:
            raise httpcore.ConnectTimeout("deadline passed")
        # getaddrinfo has no timeout of its own: wait for it in a daemon thread.
        result: queue.Queue = queue.Queue(maxsize=1)

        def lookup() -> None:
            try:
                result.put((True, self.resolver(host, port, type=socket.SOCK_STREAM)))
            except Exception as exc:  # reported below, by kind only
                result.put((False, exc))

        threading.Thread(target=lookup, name="safe-http-resolve", daemon=True).start()
        try:
            ok, value = result.get(timeout=left)
        except queue.Empty:
            raise httpcore.ConnectTimeout("name resolution timed out") from None
        if not ok:
            raise httpcore.ConnectError("name resolution failed")
        addresses = list(dict.fromkeys(info[4][0] for info in value))
        if not addresses:
            raise httpcore.ConnectError("name resolution failed")
        private_ok = _private_ok(host, self.policy)
        for address in addresses:
            category = check_address(address, private_ok=private_ok)
            if category:
                # Any blocked address refuses the host, so a mixed answer can't win a race.
                raise _refuse(host, category)
        return addresses

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.NetworkStream:
        last: Exception = httpcore.ConnectError("connection failed")
        for address in self._resolve(host, port):
            left = self.deadline.remaining()
            if left <= 0:
                raise httpcore.ConnectTimeout("deadline passed")
            try:
                stream = self.inner.connect_tcp(
                    address,
                    port,
                    timeout=left if timeout is None else min(timeout, left),
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout, OSError) as exc:
                last = exc
                continue
            return _DeadlineStream(stream, self.deadline)
        raise last

    def connect_unix_socket(self, *args: Any, **kwargs: Any) -> httpcore.NetworkStream:
        raise httpcore.ConnectError("unix sockets are not allowed")

    def sleep(self, seconds: float) -> None:
        self.inner.sleep(seconds)


# --- the client and the request ----------------------------------------------


def _ssl_context(policy: FetchPolicy) -> ssl.SSLContext:
    context = httpx.create_ssl_context(trust_env=False)
    if policy.ca_file:
        try:
            context.load_verify_locations(cafile=policy.ca_file)
        except (OSError, ssl.SSLError):
            raise FetchError("cannot read ca_file") from None
    return context


def safe_client(
    policy: FetchPolicy,
    deadline: Deadline,
    *,
    resolver: Resolver = socket.getaddrinfo,
    inner_backend: httpcore.NetworkBackend | None = None,
    transport: httpx.BaseTransport | None = None,
) -> httpx.Client:
    """A client that never follows redirects, stores no cookies and reads no environment.

    `transport` replaces the pinned transport, for tests on `httpx.MockTransport` only.
    """
    if transport is None:
        context = _ssl_context(policy)
        http_transport = httpx.HTTPTransport(verify=context, trust_env=False)
        # httpx exposes no network-backend option; the pool is its only connection path.
        # test_safe_http asserts every request goes through PinnedBackend.
        http_transport._pool = httpcore.ConnectionPool(
            ssl_context=context,
            max_connections=4,
            network_backend=PinnedBackend(policy, deadline, resolver=resolver, inner=inner_backend),
        )
        transport = http_transport
    return httpx.Client(
        transport=transport,
        trust_env=False,
        follow_redirects=False,
        # A bare jar (an httpx.Cookies would be copied into a jar without this policy).
        cookies=CookieJar(policy=DefaultCookiePolicy(allowed_domains=[])),
        headers={"Accept-Encoding": "identity"},
    )


def _origin(url: httpx.URL) -> tuple[str, str, int | None]:
    return (url.scheme, url.host, url.port)


def _media_type(content_type: str) -> str:
    return content_type.split(";", 1)[0].strip().lower()


def _media_type_ok(content_type: str, accepted: tuple[str, ...]) -> bool:
    if not accepted:
        return True
    media = _media_type(content_type)
    for entry in accepted:
        if "/+" in entry:  # "application/+json": any application/<subtype>+json
            top, suffix = entry.split("/", 1)
            subtype = media[len(top) + 1 :]
            if (
                media.startswith(top + "/")
                and media.endswith(suffix)
                and len(media) > len(entry)
                and "/" not in subtype
            ):
                return True
        elif media == entry:
            return True
    return False


def _transport_error(exc: httpx.HTTPError) -> FetchError:
    if isinstance(exc, httpx.TimeoutException):
        return FetchTimeout("request timed out")
    if isinstance(exc, httpx.ConnectError):
        if "CERTIFICATE_VERIFY_FAILED" in str(exc) or "certificate" in str(exc).lower():
            return FetchError("TLS verification failed")
        return FetchError("connection failed")
    return FetchError("request failed")


def safe_get(
    url: str,
    policy: FetchPolicy,
    *,
    headers: Mapping[str, str] | None = None,
    sensitive_headers: Iterable[str] = (),
    resolver: Resolver = socket.getaddrinfo,
    clock: Clock = time.monotonic,
    inner_backend: httpcore.NetworkBackend | None = None,
    transport: httpx.BaseTransport | None = None,
) -> SafeResponse:
    """GET `url` under `policy`. Raises `UnsafeUrlError`, `FetchTimeout` or `FetchError`.

    Checks a response in this order: a redirect is followed (or, with
    `max_redirects = 0`, returned with `location`); any other status outside 2xx
    raises `HttpStatusError`; only a 2xx response is checked for its media type
    (`UnexpectedContentType`) and size (`ResponseTooLarge`).
    """
    deadline = Deadline(policy.timeout_seconds, clock)
    current = check_url(url, policy)
    request_headers = dict(headers or {})
    sensitive = {name.lower() for name in sensitive_headers}
    with safe_client(
        policy, deadline, resolver=resolver, inner_backend=inner_backend, transport=transport
    ) as client:
        for _hop in range(policy.max_redirects + 1):
            left = deadline.remaining()
            if left <= 0:
                raise FetchTimeout("request timed out")
            request = client.build_request(
                "GET", current, headers=request_headers, timeout=httpx.Timeout(left)
            )
            try:
                response = client.send(request, stream=True)
            except httpx.HTTPError as exc:
                raise _transport_error(exc) from None
            try:
                status = response.status_code
                location = response.headers.get("location")
                if status in REDIRECT_STATUSES and location:
                    try:
                        target = current.join(location)
                    except (httpx.InvalidURL, ValueError):
                        raise UnsafeUrlError("redirect to an invalid URL") from None
                    if policy.max_redirects == 0:
                        return SafeResponse(
                            url=str(current),
                            status_code=status,
                            headers=response.headers,
                            content=b"",
                            location=str(target),
                        )
                    target = check_url(target, policy)
                    if current.scheme == "https" and target.scheme != "https":
                        raise UnsafeUrlError("redirect from https to http refused")
                    if _origin(target) != _origin(current):
                        request_headers = {
                            k: v for k, v in request_headers.items() if k.lower() not in sensitive
                        }
                    current = target
                    continue
                if not 200 <= status < 300:
                    raise HttpStatusError(status)
                encoding = response.headers.get("content-encoding", "").strip().lower()
                if encoding not in ("", "identity"):
                    raise FetchError("compressed response refused")
                content_type = response.headers.get("content-type", "")
                if not _media_type_ok(content_type, policy.accept_content_types):
                    raise UnexpectedContentType(_media_type(content_type))
                declared = response.headers.get("content-length")
                if declared is not None and declared.strip().isdigit():
                    if int(declared) > policy.max_bytes:
                        raise ResponseTooLarge()
                chunks: list[bytes] = []
                total = 0
                # A test transport may hand back a body it has already read.
                body = [response.content] if response.is_stream_consumed else response.iter_raw()
                try:
                    for chunk in body:
                        total += len(chunk)
                        if total > policy.max_bytes:
                            raise ResponseTooLarge()
                        if deadline.remaining() <= 0:
                            raise FetchTimeout("request timed out")
                        chunks.append(chunk)
                except httpx.HTTPError as exc:
                    raise _transport_error(exc) from None
                return SafeResponse(
                    url=str(current),
                    status_code=status,
                    headers=response.headers,
                    content=b"".join(chunks),
                )
            finally:
                response.close()
    raise FetchError(f"more than {policy.max_redirects} redirects")
