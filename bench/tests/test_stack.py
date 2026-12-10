"""The live stack readers, against faked HTTP (respx) and a faked database and MCP session."""

from __future__ import annotations

import contextlib
import json
from types import SimpleNamespace

import httpx
import pytest
import respx
from opencg_bench import stack
from opencg_bench.stack import Catalogue, McpSession, OllamaEmbed


@respx.mock
async def test_ollama_embed_and_its_legacy_fallback() -> None:
    respx.post("http://o.test/api/embed").respond(
        200, json={"embeddings": [[0.1, 0.2]], "prompt_eval_count": 7}
    )
    async with httpx.AsyncClient() as http:
        vec, tokens = await OllamaEmbed(http, "http://o.test", "nomic-embed-text")("q")
    assert vec == [0.1, 0.2] and tokens == 7
    sent = json.loads(respx.calls[0].request.content)
    assert sent == {"model": "nomic-embed-text", "input": "q"}


@respx.mock
async def test_ollama_embed_falls_back_to_the_legacy_route() -> None:
    respx.post("http://o.test/api/embed").respond(404)
    respx.post("http://o.test/api/embeddings").respond(200, json={"embedding": [0.3]})
    async with httpx.AsyncClient() as http:
        vec, tokens = await OllamaEmbed(http, "http://o.test", "nomic-embed-text")("q")
    assert vec == [0.3] and tokens == 0


@respx.mock
async def test_embedding_digest_from_tags() -> None:
    respx.get("http://o.test/api/tags").respond(
        200,
        json={
            "models": [
                {"name": "other:latest", "digest": "x"},
                {"name": "nomic-embed-text:latest", "digest": "sha256:emb"},
            ]
        },
    )
    async with httpx.AsyncClient() as http:
        assert await OllamaEmbed(http, "http://o.test", "nomic-embed-text").digest() == "sha256:emb"


class Recording(Catalogue):
    def __init__(self, rows):
        super().__init__("postgresql://unused")
        self.rows, self.sql = rows, []

    async def _fetch(self, sql, params):
        self.sql.append((sql, params))
        return self.rows


async def test_catalogue_queries_are_read_only_and_tenant_scoped() -> None:
    cat = Recording([("e1",)])
    assert await cat.live([]) == set()  # no query for nothing
    assert await cat.live(["e1", "e2"]) == {"e1"}
    sql, params = cat.sql[-1]
    assert "tombstoned_at IS NULL" in sql and params == ("default", ["e1", "e2"])
    cat.rows = [("git://opencg-corpus-x/a.md", "internal", "h")]
    assert await cat.universe() == {("git://opencg-corpus-x/a.md", "internal", "h")}
    assert "parent_entity_id IS NULL" in cat.sql[-1][0]
    cat.rows = [("git://c/a.md#chunk=0",), ("git://c/b.md#chunk=1",)]
    assert await cat.candidate_uris("cid") == ["git://c/a.md#chunk=0", "git://c/b.md#chunk=1"]
    sql = cat.sql[-1][0]
    assert "unnest(a.candidate_ids) WITH ORDINALITY" in sql and cat.sql[-1][1] == ("cid",)
    assert all(s.lstrip().upper().startswith("SELECT") for s, _ in cat.sql)


class FakeSession:
    def __init__(self, result):
        self.result = result

    async def list_tools(self):
        class T:
            name, description, inputSchema = "opencg/x", "d", {"type": "object"}

        return SimpleNamespace(tools=[T()])

    async def call_tool(self, name, args):
        return self.result


async def test_mcp_session_wrapper() -> None:
    class Text:
        text = '{"fragments": []}'

    s = McpSession(FakeSession(SimpleNamespace(content=[Text()], isError=False)))
    assert await s.list_tools() == [
        {"name": "opencg/x", "description": "d", "inputSchema": {"type": "object"}}
    ]
    assert await s.call_tool("opencg/x", {}) == ('{"fragments": []}', False, {})


async def test_mcp_session_returns_the_results_meta() -> None:
    class Text:
        text = '{"correlation_id": "c", "fragments": []}'

    usage = {"total_tokens_in": 10, "total_tokens_out": 5}
    result = SimpleNamespace(content=[Text()], isError=False, meta={"opencg/usage": usage})
    text, is_error, meta = await McpSession(FakeSession(result)).call_tool("opencg/x", {})
    assert meta == {"opencg/usage": usage} and not is_error


@respx.mock
async def test_access_control_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    respx.post("http://m.test/mcp").respond(
        401, headers={"www-authenticate": 'Bearer resource_metadata="http://m.test/.well-known"'}
    )
    seen = []

    @contextlib.asynccontextmanager
    async def fake_session(url, headers):
        seen.append(headers["Authorization"])

        class S:
            async def call_tool(self, name, args):
                cls = "confidential:retail" if headers["Authorization"] == "Bearer e" else "public"
                return json.dumps(
                    {"fragments": [{"source_uri": "u", "classification": cls}]}
                ), False

        yield S()

    monkeypatch.setattr(stack, "mcp_session", fake_session)
    async with httpx.AsyncClient() as http:
        probe = await stack.probe_access_control(
            http,
            "http://m.test/mcp",
            {"Authorization": "Bearer e"},
            {"Authorization": "Bearer r"},
            "q",
        )
    assert probe.unauthenticated_status == 401 and "resource_metadata" in probe.www_authenticate
    assert probe.entitled_classifications == ["confidential:retail"]
    assert probe.reader_classifications == ["public"]
    assert probe.entitled_error is None and probe.reader_error is None
    assert seen == ["Bearer e", "Bearer r"]


@respx.mock
@pytest.mark.parametrize(
    ("reply", "why"),
    [
        ((json.dumps({"code": "policy_unavailable", "message": "pipeline 503"}), True), "error"),
        (("not json", False), "no fragments list"),
    ],
)
async def test_a_failed_reader_probe_is_an_error_not_an_empty_list(
    monkeypatch: pytest.MonkeyPatch, reply, why
) -> None:
    respx.post("http://m.test/mcp").respond(401, headers={"www-authenticate": "Bearer x"})

    @contextlib.asynccontextmanager
    async def fake_session(url, headers):
        class S:
            async def call_tool(self, name, args):
                if headers["Authorization"] == "Bearer e":
                    frag = {"source_uri": "u", "classification": "confidential:retail"}
                    return json.dumps({"fragments": [frag]}), False
                return reply

        yield S()

    monkeypatch.setattr(stack, "mcp_session", fake_session)
    async with httpx.AsyncClient() as http:
        probe = await stack.probe_access_control(
            http,
            "http://m.test/mcp",
            {"Authorization": "Bearer e"},
            {"Authorization": "Bearer r"},
            "q",
        )
    assert probe.reader_classifications == [] and why in (probe.reader_error or "")
    assert probe.entitled_error is None


@respx.mock
async def test_mcp_requests_refresh_the_bearer_token() -> None:
    import httpx2
    from opencg_bench.identities import TokenCache

    tokens = iter(["t1", "t2"])
    respx.post("https://kc.test/token").mock(
        side_effect=lambda req: httpx.Response(
            200, json={"access_token": next(tokens), "expires_in": 60}
        )
    )
    now = [0.0]
    seen = []

    def mcp(request: httpx2.Request) -> httpx2.Response:
        seen.append(request.headers["Authorization"])
        return httpx2.Response(200, json={})

    async with httpx.AsyncClient() as http:
        cache = TokenCache("https://kc.test/token", {"acct": "s"}, http, clock=lambda: now[0])
        auth = stack.BearerAuth(lambda: cache.token("acct"))
        async with httpx2.AsyncClient(auth=auth, transport=httpx2.MockTransport(mcp)) as client:
            await client.post("http://m.test/mcp")
            await client.post("http://m.test/mcp")  # still fresh: the same token
            now[0] = 45.0  # under 30 seconds left: the next request gets a new one
            await client.post("http://m.test/mcp")
    assert seen == ["Bearer t1", "Bearer t1", "Bearer t2"]


async def test_mcp_session_reads_the_sdks_own_models() -> None:
    # mcp 2.x names the fields input_schema and is_error; the wire says inputSchema, isError
    from mcp.types import CallToolResult, ListToolsResult

    tools = ListToolsResult.model_validate(
        {
            "tools": [
                {
                    "name": "opencg/retrieve_for_context",
                    "description": "r",
                    "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}},
                }
            ]
        }
    )
    failed = CallToolResult.model_validate(
        {"content": [{"type": "text", "text": "bad"}], "isError": True, "_meta": {"k": 1}}
    )

    class Sdk:
        async def list_tools(self):
            return tools

        async def call_tool(self, name, args):
            return failed

    s = McpSession(Sdk())
    (listed,) = await s.list_tools()
    assert listed["inputSchema"]["properties"]["query"] == {"type": "string"}
    assert await s.call_tool("opencg/retrieve_for_context", {}) == ("bad", True, {"k": 1})
