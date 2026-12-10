#!/usr/bin/env python3
"""Per-ID HTTP calls for the smoke prune (tests/smoke/lib.sh `fixture_prune`).

Standard library only. IDs are read from stdin, one per line; the number of
objects changed is printed on stdout. Exit 0 on success, 1 on any failed call,
2 on bad usage, 143 on SIGTERM.

  prune.py tombstone --base URL --kind entities|graph/concepts|graph/edges \
      [--header-file FILE] [--reason TEXT] [--timeout SECONDS]
      DELETE <base>/<kind>/<id> for each ID (graph kinds send {"reason": ...}).

  prune.py qdrant --base URL --collection NAME [--batch 500] [--timeout SECONDS] \
      [--tag TEXT]
      Delete the points that exist among the IDs, waiting for each delete to
      apply. A missing collection (404) means no points. lib.sh runs this one
      inside the pipeline container, against the pipeline's own Qdrant URL,
      read as qdrant-client reads it (`host:port` is http, the port defaults
      to 6333); --tag only marks that process so it can be found and stopped.

One keep-alive connection per invocation; on RemoteDisconnected,
ConnectionResetError or BrokenPipeError (a server closed an idle socket) it
reconnects and retries that request once. Every call is idempotent.
"""

from __future__ import annotations

import argparse
import http.client
import json
import math
import signal
import sys
import urllib.parse

RETRYABLE = (http.client.RemoteDisconnected, ConnectionResetError, BrokenPipeError)


class CallFailed(Exception):
    """A request returned an unexpected status or could not be made."""


def _on_sigterm(signum, frame):
    # Raising here interrupts a blocking socket read; setting a flag would not,
    # because Python retries interrupted system calls (PEP 475).
    raise SystemExit(143)


class Client:
    def __init__(self, base: str, *, timeout: float, headers: dict[str, str] | None = None):
        try:
            parsed = urllib.parse.urlsplit(base)
            port = parsed.port  # raises ValueError for a bad port
        except ValueError as exc:
            raise CallFailed(f"bad base URL {base!r}: {exc}") from None
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise CallFailed(f"bad base URL {base!r}")
        self._scheme = parsed.scheme
        self._host = parsed.hostname
        self._port = port
        self._prefix = parsed.path.rstrip("/")
        self._timeout = timeout
        self._headers = dict(headers or {})
        self._conn: http.client.HTTPConnection | None = None

    def _connect(self) -> http.client.HTTPConnection:
        cls = http.client.HTTPSConnection if self._scheme == "https" else http.client.HTTPConnection
        return cls(self._host, self._port, timeout=self._timeout)

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def request(self, method: str, path: str, body: object | None = None) -> tuple[int, bytes]:
        data = json.dumps(body).encode() if body is not None else None
        headers = dict(self._headers)
        if data is not None:
            headers["content-type"] = "application/json"
        for attempt in (1, 2):
            if self._conn is None:
                self._conn = self._connect()
            try:
                self._conn.request(method, self._prefix + path, body=data, headers=headers)
                response = self._conn.getresponse()
                return response.status, response.read()
            except RETRYABLE as exc:
                self.close()
                if attempt == 2:
                    raise CallFailed(f"{method} {path}: {exc!r}") from None
            except (OSError, http.client.HTTPException) as exc:
                # timeouts, refused connections, malformed or truncated responses
                self.close()
                raise CallFailed(f"{method} {path}: {exc!r}") from None
        raise AssertionError("unreachable")


QDRANT_DEFAULT_PORT = 6333


def qdrant_base(url: str) -> str:
    """The REST base qdrant-client derives from the pipeline's `url`.

    As `QdrantRemote` does: no scheme means http, no port means 6333 (for https
    too), and a path is ignored. Errors never repeat the URL (it can hold
    credentials).
    """
    text = url.strip()
    if "://" not in text:
        # urlsplit would read `host:port` as scheme `host`, path `port`.
        text = f"//{text}"
    try:
        parsed = urllib.parse.urlsplit(text)
        port = parsed.port
    except ValueError:
        raise CallFailed("the Qdrant URL has a bad port") from None
    scheme = parsed.scheme or "http"
    if scheme not in ("http", "https") or not parsed.hostname:
        raise CallFailed("the Qdrant URL is not an http(s) URL")
    host = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
    return f"{scheme}://{host}:{port or QDRANT_DEFAULT_PORT}"


def read_header_file(path: str | None) -> dict[str, str]:
    headers: dict[str, str] = {}
    if not path:
        return headers
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                name, sep, value = line.strip().partition(":")
                if sep and name:
                    headers[name.strip()] = value.strip()
    except OSError as exc:
        # The message names the file, never its contents (it holds a token).
        raise CallFailed(f"cannot read header file: {exc.strerror}") from None
    return headers


def read_ids(stream) -> list[str]:
    return [line.strip() for line in stream if line.strip()]


def tombstone(args, ids: list[str]) -> int:
    client = Client(args.base, timeout=args.timeout, headers=read_header_file(args.header_file))
    body = {"reason": args.reason} if args.kind.startswith("graph/") else None
    done = 0
    try:
        for entity_id in ids:
            path = f"/{args.kind}/{urllib.parse.quote(entity_id, safe='')}"
            status, payload = client.request("DELETE", path, body)
            if not 200 <= status < 300:
                raise CallFailed(f"DELETE {path}: HTTP {status} {payload[:200]!r}")
            done += 1
    finally:
        client.close()
    return done


def qdrant(args, ids: list[str]) -> int:
    client = Client(qdrant_base(args.base), timeout=args.timeout)
    collection = urllib.parse.quote(args.collection, safe="")
    deleted = 0
    try:
        status, payload = client.request("GET", f"/collections/{collection}")
        if status == 404:
            return 0
        if status != 200:
            raise CallFailed(f"GET collection {args.collection}: HTTP {status} {payload[:200]!r}")
        for start in range(0, len(ids), args.batch):
            batch = ids[start : start + args.batch]
            status, payload = client.request(
                "POST",
                f"/collections/{collection}/points",
                {"ids": batch, "with_payload": False, "with_vector": False},
            )
            if status != 200:
                raise CallFailed(f"points lookup: HTTP {status} {payload[:200]!r}")
            try:
                result = json.loads(payload)["result"]
                if not isinstance(result, list):
                    raise TypeError(f"result is {type(result).__name__}, not a list")
                existing = [point["id"] for point in result]
            except (ValueError, KeyError, TypeError) as exc:
                raise CallFailed(
                    f"points lookup: unexpected response {payload[:200]!r} ({exc!r})"
                ) from None
            if not existing:
                continue
            status, payload = client.request(
                "POST", f"/collections/{collection}/points/delete?wait=true", {"points": existing}
            )
            if status != 200:
                raise CallFailed(f"points delete: HTTP {status} {payload[:200]!r}")
            deleted += len(existing)
    finally:
        client.close()
    return deleted


def positive_int(text: str) -> int:
    value = int(text)
    if value <= 0:
        raise argparse.ArgumentTypeError(f"must be greater than 0, got {text}")
    return value


def positive_float(text: str) -> float:
    value = float(text)
    if not (math.isfinite(value) and value > 0):
        raise argparse.ArgumentTypeError(f"must be a finite number greater than 0, got {text}")
    return value


def main(argv: list[str] | None = None) -> int:
    signal.signal(signal.SIGTERM, _on_sigterm)
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    tomb = sub.add_parser("tombstone")
    tomb.add_argument("--base", required=True)
    tomb.add_argument(
        "--kind", required=True, choices=["entities", "graph/concepts", "graph/edges"]
    )
    tomb.add_argument("--header-file")
    tomb.add_argument("--reason", default="smoke: prune earlier runs")
    tomb.add_argument("--timeout", type=positive_float, default=30)
    qd = sub.add_parser("qdrant")
    qd.add_argument("--base", required=True)
    qd.add_argument("--collection", required=True)
    qd.add_argument("--batch", type=positive_int, default=500)
    qd.add_argument("--timeout", type=positive_float, default=30)
    qd.add_argument("--tag")
    args = parser.parse_args(argv)

    try:
        ids = read_ids(sys.stdin)
        count = tombstone(args, ids) if args.command == "tombstone" else qdrant(args, ids)
    except CallFailed as exc:
        print(f"prune.py {args.command}: {exc}", file=sys.stderr)
        return 1
    print(count)
    return 0


if __name__ == "__main__":
    sys.exit(main())
