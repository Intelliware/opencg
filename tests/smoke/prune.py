#!/usr/bin/env python3
"""Per-ID HTTP calls for the smoke prune (tests/smoke/lib.sh `fixture_prune`).

Standard library only. Input is read from stdin, one item per line; the number
of objects changed is printed on stdout. Exit 0 on success, 1 on any failed
call, 2 on bad usage, 143 on SIGTERM.

  prune.py tombstone --base URL --kind entities|graph/concepts|graph/edges \
      [--header-file FILE] [--reason TEXT] [--timeout SECONDS] [--expect-updated-at]
      [--not-found-file FILE]
      DELETE <base>/<kind>/<id> for each ID (graph kinds send {"reason": ...}).
      With --not-found-file (graph kinds only), an ID that answers 404, a graph
      item the caller may not see, is appended to FILE instead of failing the
      run; lib.sh then tombstones it with `graph-direct`.
      With --expect-updated-at (entities), each line is `<id>|<updated_at in
      microseconds since the epoch>` as the prune selected it. The tombstone
      returns the row's updated_at from the same UPDATE, so a row an ingest
      rewrote after the prune checked it is caught there: the run stops and
      names it.

  prune.py qdrant --base URL --collection NAME --tenant NAME [--batch 500] \
      [--timeout SECONDS] [--tag TEXT]
      Each line is a JSON object {"id": ..., "text": ...}: a chunk and its
      text as the catalogue holds it. Delete each point whose payload still
      has that text and tenant, with a filter on both, so a point an ingest
      has rewritten since is never deleted; wait for each delete to apply. A
      missing collection (404) means no points. lib.sh runs this one inside
      the pipeline container, against the pipeline's own Qdrant URL, read as
      qdrant-client reads it (`host:port` is http, the port defaults to 6333);
      --tag only marks that process so it can be found and stopped.

  prune.py graph-direct --kind graph/concepts|graph/edges --tenant NAME \
      --actor TEXT [--reason TEXT] [--tag TEXT]
      Tombstone each ID through the pipeline's GraphStore, the code the API
      calls after its entitlement check: the same state change, audit row and
      graph mirror update (fix-legal-fixture-prune, design D4). Runs only in the
      pipeline container, where opencg_pipeline and OPENCG__POSTGRES__URL are.

One keep-alive connection per invocation; on RemoteDisconnected,
ConnectionResetError or BrokenPipeError (a server closed an idle socket) it
reconnects and retries that request once. Every call is idempotent.
"""

from __future__ import annotations

import argparse
import calendar
import http.client
import json
import math
import re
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


_TIMESTAMP = re.compile(
    r"(\d{4})-(\d\d)-(\d\d)[T ](\d\d):(\d\d):(\d\d)(?:\.(\d{1,9}))?(Z|[+-]\d\d(?::?\d\d)?)$"
)


def timestamp_micros(text: str) -> int:
    """Microseconds since the epoch of an ISO 8601 timestamp with a zone.

    Parsed by hand: lib.sh runs this file on the host's python3, which can be
    older than the one that reads `Z` and short fractions.
    """
    match = _TIMESTAMP.fullmatch(text.strip())
    if not match:
        raise ValueError(f"not a timestamp with a zone: {text!r}")
    year, month, day, hour, minute, second = (int(g) for g in match.groups()[:6])
    fraction = int((match.group(7) or "").ljust(6, "0")[:6])
    zone = match.group(8)
    offset = 0
    if zone != "Z":
        digits = zone[1:].replace(":", "")
        offset = int(digits[:2]) * 3600 + int(digits[2:4] or 0) * 60
        offset = -offset if zone[0] == "-" else offset
    seconds = calendar.timegm((year, month, day, hour, minute, second, 0, 0, 0)) - offset
    return seconds * 1_000_000 + fraction


def read_expected(lines: list[str]) -> list[tuple[str, int]]:
    expected = []
    for line in lines:
        entity_id, sep, micros = line.partition("|")
        if not (sep and entity_id and micros.isdigit()):
            raise CallFailed(f"expected `<id>|<microseconds>`, got {line[:200]!r}")
        expected.append((entity_id, int(micros)))
    return expected


def tombstone(args, lines: list[str]) -> int:
    if args.expect_updated_at:
        items = read_expected(lines)
    else:
        items = [(line, None) for line in lines]
    client = Client(args.base, timeout=args.timeout, headers=read_header_file(args.header_file))
    body = {"reason": args.reason} if args.kind.startswith("graph/") else None
    done = 0
    try:
        for entity_id, expected in items:
            path = f"/{args.kind}/{urllib.parse.quote(entity_id, safe='')}"
            status, payload = client.request("DELETE", path, body)
            if status == 404 and args.not_found_file and args.kind.startswith("graph/"):
                with open(args.not_found_file, "a", encoding="utf-8") as hidden:
                    hidden.write(entity_id + "\n")
                continue
            if not 200 <= status < 300:
                raise CallFailed(f"DELETE {path}: HTTP {status} {payload[:200]!r}")
            done += 1
            if expected is None:
                continue
            try:
                row = json.loads(payload)
                actual = timestamp_micros(row["updated_at"])
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                raise CallFailed(
                    f"DELETE {path}: unexpected response {payload[:200]!r} ({exc!r})"
                ) from None
            if actual != expected:
                raise CallFailed(
                    f"{row.get('source_uri', entity_id)} ({entity_id}) was written again after"
                    " the prune checked it, so it may no longer be a fixture copy's; it is now"
                    " tombstoned. If it belongs to a real repository, ingest that repository"
                    " again to restore it"
                )
    finally:
        client.close()
    return done


def read_chunks(lines: list[str]) -> list[tuple[str, str]]:
    chunks = []
    for line in lines:
        try:
            item = json.loads(line)
            chunk = (item["id"], item["text"])
        except (ValueError, KeyError, TypeError) as exc:
            raise CallFailed(f"expected a JSON chunk, got {line[:200]!r} ({exc!r})") from None
        if not (isinstance(chunk[0], str) and isinstance(chunk[1], str)):
            raise CallFailed(f"expected string id and text, got {line[:200]!r}")
        chunks.append(chunk)
    return chunks


def _owned_point(point_id: str, text: str, tenant: str) -> dict:
    return {
        "must": [
            {"has_id": [point_id]},
            {"key": "text", "match": {"value": text}},
            {"key": "tenant", "match": {"value": tenant}},
        ]
    }


def qdrant(args, lines: list[str]) -> int:
    chunks = read_chunks(lines)
    client = Client(qdrant_base(args.base), timeout=args.timeout)
    collection = urllib.parse.quote(args.collection, safe="")
    deleted = changed = 0
    try:
        status, payload = client.request("GET", f"/collections/{collection}")
        if status == 404:
            return 0
        if status != 200:
            raise CallFailed(f"GET collection {args.collection}: HTTP {status} {payload[:200]!r}")
        for start in range(0, len(chunks), args.batch):
            text_of = dict(chunks[start : start + args.batch])
            status, payload = client.request(
                "POST",
                f"/collections/{collection}/points",
                {"ids": list(text_of), "with_payload": ["text", "tenant"], "with_vector": False},
            )
            if status != 200:
                raise CallFailed(f"points lookup: HTTP {status} {payload[:200]!r}")
            try:
                result = json.loads(payload)["result"]
                if not isinstance(result, list):
                    raise TypeError(f"result is {type(result).__name__}, not a list")
                found = [(point["id"], point.get("payload") or {}) for point in result]
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                raise CallFailed(
                    f"points lookup: unexpected response {payload[:200]!r} ({exc!r})"
                ) from None
            owned = [
                point_id
                for point_id, point in found
                if point.get("text") == text_of.get(point_id) and point.get("tenant") == args.tenant
            ]
            changed += len(found) - len(owned)
            if not owned:
                continue
            status, payload = client.request(
                "POST",
                f"/collections/{collection}/points/delete?wait=true",
                {"filter": {"should": [_owned_point(i, text_of[i], args.tenant) for i in owned]}},
            )
            if status != 200:
                raise CallFailed(f"points delete: HTTP {status} {payload[:200]!r}")
            deleted += len(owned)
    finally:
        client.close()
    if changed:
        print(
            f"prune.py qdrant: left {changed} points whose text or tenant no longer match the"
            " fixture copy's chunk",
            file=sys.stderr,
        )
    return deleted


def graph_direct(args, lines: list[str]) -> int:
    import asyncio
    import os

    from opencg_pipeline.storage.graph import GraphStore

    dsn = os.environ.get("OPENCG__POSTGRES__URL")
    if not dsn:
        raise CallFailed(
            "OPENCG__POSTGRES__URL is not set; run graph-direct in the pipeline container"
        )

    async def run() -> int:
        store = GraphStore(dsn)
        await store.connect()
        done = 0
        try:
            for item_id in lines:
                common = {"tenant": args.tenant, "state": "tombstoned", "actor": args.actor}
                if args.kind == "graph/edges":
                    row = await store.transition_edge(edge_id=item_id, reason=args.reason, **common)
                else:
                    row = await store.transition_concept(
                        concept_id=item_id, reason=args.reason, **common
                    )
                done += row is not None
        finally:
            await store.close()
        return done

    return asyncio.run(run())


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
    tomb.add_argument("--expect-updated-at", action="store_true")
    tomb.add_argument("--not-found-file")
    direct = sub.add_parser("graph-direct")
    direct.add_argument("--kind", required=True, choices=["graph/concepts", "graph/edges"])
    direct.add_argument("--tenant", required=True)
    direct.add_argument("--actor", required=True)
    direct.add_argument("--reason", default="smoke: prune earlier runs")
    direct.add_argument("--tag")
    qd = sub.add_parser("qdrant")
    qd.add_argument("--base", required=True)
    qd.add_argument("--collection", required=True)
    qd.add_argument("--tenant", required=True)
    qd.add_argument("--batch", type=positive_int, default=500)
    qd.add_argument("--timeout", type=positive_float, default=30)
    qd.add_argument("--tag")
    args = parser.parse_args(argv)

    try:
        lines = read_ids(sys.stdin)
        commands = {"tombstone": tombstone, "qdrant": qdrant, "graph-direct": graph_direct}
        count = commands[args.command](args, lines)
    except CallFailed as exc:
        print(f"prune.py {args.command}: {exc}", file=sys.stderr)
        return 1
    print(count)
    return 0


if __name__ == "__main__":
    sys.exit(main())
