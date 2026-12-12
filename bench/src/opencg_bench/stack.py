"""Live readers for the dev stack: Ollama embeddings, Qdrant, Postgres and MCP (D2, D3, D8).

Everything here only reads: no container is started, stopped or changed, and
Postgres is queried read-only. Used by the runner; tests use fakes instead.
"""

from __future__ import annotations

import contextlib
import json
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable

import httpx
import httpx2  # the MCP SDK's HTTP client

from opencg_bench.arms import Hit, parse_retrieval_result
from opencg_bench.preflight import ProbeResult

TENANT = "default"


class OllamaEmbed:
    """Query embeddings from the stack's local Ollama, as the pipeline gets them."""

    def __init__(self, http: httpx.AsyncClient, base_url: str, model: str) -> None:
        self._http, self._base, self.model = http, base_url.rstrip("/"), model

    async def __call__(self, text: str) -> tuple[list[float], int]:
        resp = await self._http.post(
            f"{self._base}/api/embed", json={"model": self.model, "input": text}, timeout=60
        )
        if resp.status_code == 404:
            resp = await self._http.post(
                f"{self._base}/api/embeddings",
                json={"model": self.model, "prompt": text},
                timeout=60,
            )
        resp.raise_for_status()
        body = resp.json()
        vector = body.get("embedding") or (body.get("embeddings") or [None])[0]
        if not vector:
            raise RuntimeError("Ollama returned no embedding")
        return vector, int(body.get("prompt_eval_count") or 0)

    async def digest(self) -> str:
        resp = await self._http.get(f"{self._base}/api/tags", timeout=30)
        resp.raise_for_status()
        for m in resp.json().get("models", []):
            if m.get("name", "").split(":")[0] == self.model.split(":")[0]:
                return str(m.get("digest", ""))
        return ""


class QdrantSearch:
    """Dense search over the collections `VectorIndex.search(sources=None)` reaches: every
    name mapped through the collection prefix (`name` if it has the prefix, else
    `prefix + name`), skipping any that doesn't exist, then merged by score."""

    def __init__(self, http: httpx.AsyncClient, base_url: str, prefix: str = "default__") -> None:
        self._http, self._base, self._prefix = http, base_url.rstrip("/"), prefix

    async def __call__(
        self,
        vector: list[float],
        limit: int,
        allowed_classes: list[str] | None,
        filters: dict[str, list[str]] | None = None,
    ) -> list[Hit]:
        resp = await self._http.get(f"{self._base}/collections", timeout=30)
        resp.raise_for_status()
        existing = [c["name"] for c in resp.json()["result"]["collections"]]
        names = []
        for name in existing:
            coll = name if name.startswith(self._prefix) else f"{self._prefix}{name}"
            if coll in existing and coll not in names:
                names.append(coll)
        body: dict = {"query": vector, "limit": limit, "with_payload": True}
        must = []
        if allowed_classes is not None:
            must.append({"key": "classification", "match": {"any": allowed_classes}})
        # a closed-schema build's `filters`, as its vector store applies them: payload match
        for key, values in sorted((filters or {}).items()):
            must.append({"key": key, "match": {"any": list(values)}})
        if must:
            body["filter"] = {"must": must}
        hits: list[Hit] = []
        for name in names:
            r = await self._http.post(
                f"{self._base}/collections/{name}/points/query", json=body, timeout=60
            )
            r.raise_for_status()
            for p in r.json()["result"]["points"]:
                hits.append(Hit(str(p["id"]), float(p["score"]), dict(p.get("payload") or {})))
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:limit]


class Catalogue:
    """Read-only Postgres queries: liveness, the live document set, audit candidates."""

    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    async def _fetch(self, sql: str, params: tuple) -> list[tuple]:
        import psycopg

        async with await psycopg.AsyncConnection.connect(self._dsn) as conn:
            await conn.set_read_only(True)
            async with conn.cursor() as cur:
                await cur.execute(sql, params)
                return await cur.fetchall()

    async def live(self, entity_ids: list[str]) -> set[str]:
        if not entity_ids:
            return set()
        rows = await self._fetch(
            "SELECT entity_id::text FROM opencg.entity WHERE tenant = %s "
            "AND entity_id = ANY(%s::uuid[]) AND tombstoned_at IS NULL",
            (TENANT, entity_ids),
        )
        return {r[0] for r in rows}

    async def universe(self) -> set[tuple[str, str, str]]:
        rows = await self._fetch(
            "SELECT source_uri, classification, content_hash FROM opencg.entity "
            "WHERE tenant = %s AND parent_entity_id IS NULL AND tombstoned_at IS NULL",
            (TENANT,),
        )
        return {(r[0], r[1], r[2]) for r in rows}

    async def candidate_uris(self, correlation_id: str) -> list[str]:
        """The audit row's candidates, in order, as source URIs (D8)."""
        rows = await self._fetch(
            "SELECT e.source_uri FROM opencg.audit_log a "
            "CROSS JOIN LATERAL unnest(a.candidate_ids) WITH ORDINALITY AS c(id, ord) "
            "JOIN opencg.entity e ON e.entity_id = c.id "
            "WHERE a.correlation_id = %s ORDER BY a.id DESC, c.ord LIMIT 500",
            (correlation_id,),
        )
        return [r[0] for r in rows]


def _field(obj, snake: str):
    """An MCP model field: the SDK's snake_case attribute (mcp 2.x), else the wire's
    camelCase one (older SDKs and plain objects)."""
    if hasattr(obj, snake):
        return getattr(obj, snake)
    head, *rest = snake.split("_")
    return getattr(obj, head + "".join(w.title() for w in rest), None)


class McpSession:
    """One MCP session for one conversation, with the identity's bearer token."""

    def __init__(self, session) -> None:  # mcp.ClientSession
        self._session = session

    async def list_tools(self) -> list[dict]:
        result = await self._session.list_tools()
        return [
            {"name": t.name, "description": t.description, "inputSchema": _field(t, "input_schema")}
            for t in result.tools
        ]

    async def call_tool(self, name: str, args: dict) -> tuple[str, bool, dict]:
        """The text the model sees, the error flag, and the result's `_meta`."""
        result = await self._session.call_tool(name, args)
        texts = [getattr(c, "text", "") for c in getattr(result, "content", []) or []]
        meta = getattr(result, "meta", None)
        return (
            "".join(texts),
            bool(_field(result, "is_error")),
            meta if isinstance(meta, dict) else {},
        )


class BearerAuth(httpx2.Auth):
    """A fresh bearer token on every MCP request: the server checks the token on each one,
    and a long conversation can outlive the token it started with."""

    def __init__(self, token: Callable[[], Awaitable[str]]) -> None:
        self._token = token

    async def async_auth_flow(
        self, request: httpx2.Request
    ) -> AsyncGenerator[httpx2.Request, httpx2.Response]:
        request.headers["Authorization"] = f"Bearer {await self._token()}"
        yield request


@contextlib.asynccontextmanager
async def mcp_session(
    url: str, headers: dict[str, str] | None = None, auth: httpx2.Auth | None = None
) -> AsyncIterator[McpSession]:
    from mcp import ClientSession
    from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

    async with (
        create_mcp_http_client(headers=headers, auth=auth) as http,
        streamable_http_client(url, http_client=http) as streams,
        ClientSession(streams[0], streams[1]) as session,
    ):
        await session.initialize()
        yield McpSession(session)


async def probe_oidc(http: httpx.AsyncClient, mcp_url: str) -> tuple[int, str]:
    """An unauthenticated MCP request: its status and its WWW-Authenticate challenge."""
    resp = await http.post(
        mcp_url,
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        headers={"Accept": "application/json, text/event-stream"},
        timeout=30,
    )
    return resp.status_code, resp.headers.get("www-authenticate", "")


async def probe_access_control(
    http: httpx.AsyncClient,
    mcp_url: str,
    entitled_headers: dict[str, str],
    reader_headers: dict[str, str],
    question: str,
) -> ProbeResult:
    """Check 4: an unauthenticated request, then one question as each identity."""
    status, challenge = await probe_oidc(http, mcp_url)

    async def classes(headers: dict[str, str]) -> tuple[list[str], str | None]:
        """The fragments' classifications, or why the call showed nothing: an error or an
        unreadable result is never an empty, filtered answer."""
        async with mcp_session(mcp_url, headers) as s:
            text, is_error, *_ = await s.call_tool(
                "opencg/retrieve_for_context", {"query": question}
            )
        if is_error:
            return [], f"the tool returned an error: {text[:200]}"
        try:
            body = json.loads(text)
        except json.JSONDecodeError:
            body = None
        if not isinstance(body, dict) or not isinstance(body.get("fragments"), list):
            return [], f"the tool's result has no fragments list: {text[:200]}"
        return [f["classification"] for f in parse_retrieval_result(text)["fragments"]], None

    entitled, entitled_error = await classes(entitled_headers)
    reader, reader_error = await classes(reader_headers)
    return ProbeResult(
        unauthenticated_status=status,
        www_authenticate=challenge,
        entitled_classifications=entitled,
        reader_classifications=reader,
        entitled_error=entitled_error,
        reader_error=reader_error,
    )
