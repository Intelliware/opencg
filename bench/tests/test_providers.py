from __future__ import annotations

import json

import httpx
import pytest
import respx
from fakes import FakeSdk, anthropic_message, ollama_body
from opencg_bench.agent import SHARED_INSTRUCTION, run_conversation
from opencg_bench.providers import (
    ANSWER_SCHEMA,
    SUBMIT_ANSWER,
    AnthropicClient,
    ModelError,
    OllamaClient,
    ToolSpec,
    build_anthropic_request,
    build_ollama_request,
)

SEARCH = ToolSpec("search_knowledge", "Search.", {"type": "object", "properties": {}})


def _no_fallback_anywhere(obj) -> None:
    text = repr(obj).lower()
    assert "fallback" not in text, obj
    assert "betas" not in text and "anthropic-beta" not in text, obj


@pytest.mark.parametrize("tools,structured", [([], True), ([SEARCH, SUBMIT_ANSWER], False)])
def test_opus_request_carries_no_fallback_configuration(tools, structured) -> None:
    req = build_anthropic_request(
        model="claude-opus-5-5",
        effort="medium",
        max_tokens=16000,
        system_blocks=[SHARED_INSTRUCTION, "docs"],
        messages=[],
        tools=tools,
        structured=structured,
    )
    assert "fallbacks" not in req and "betas" not in req and "extra_headers" not in req
    _no_fallback_anywhere(req)
    assert req["thinking"] == {"type": "adaptive"}
    assert req["output_config"]["effort"] == "medium"
    assert not {"temperature", "top_p", "top_k"} & set(req)
    for block in req["system"]:
        assert block["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
    if structured:
        assert req["output_config"]["format"] == {"type": "json_schema", "schema": ANSWER_SCHEMA}
    else:
        assert [t["name"] for t in req["tools"]] == ["search_knowledge", "submit_answer"]
        assert req["tools"][1]["strict"] is True


async def test_every_request_the_client_sends_has_no_fallback() -> None:
    sdk = FakeSdk([anthropic_message("anthropic_tool_use"), anthropic_message("anthropic_submit")])
    client = AnthropicClient(sdk, "claude-opus-5-5", "medium", 16000)

    async def call(name, args):
        from opencg_bench.agent import ToolOutcome

        return ToolOutcome('{"fragments": []}')

    from opencg_bench.agent import Tools

    tools = Tools([ToolSpec("opencg__retrieve_for_context", "r", {"type": "object"})], call)
    res = await run_conversation(
        client, system_blocks=[SHARED_INSTRUCTION], question="q", tools=tools, call_limit=6
    )
    assert res.answer is not None and res.answer.citations == ["mortgage-params"]
    assert len(sdk.calls) == 2
    for kwargs in sdk.calls:  # FakeSdk.beta raises if touched: only messages.create is used
        assert "fallbacks" not in kwargs
        _no_fallback_anywhere({k: v for k, v in kwargs.items() if k != "messages"})
    # thinking blocks are passed back unchanged in the next request
    assistant = sdk.calls[1]["messages"][1]
    assert assistant["role"] == "assistant" and assistant["content"][0].type == "thinking"


async def test_refusal_is_missing_and_no_other_model_is_called() -> None:
    sdk = FakeSdk([anthropic_message("anthropic_refusal")])
    client = AnthropicClient(sdk, "claude-opus-5-5", "medium", 16000)
    res = await run_conversation(
        client, system_blocks=[SHARED_INSTRUCTION], question="q", tools=None, call_limit=6
    )
    assert res.answer is None and res.missing_reason == "refusal"
    assert len(sdk.calls) == 1
    assert res.model_ids == ["claude-opus-5-5"]
    assert client.settings()["refusal_fallbacks"] == "none"


async def test_usage_counts_cache_reads_and_one_hour_writes() -> None:
    sdk = FakeSdk([anthropic_message("anthropic_submit")])
    client = AnthropicClient(sdk, "claude-opus-5-5", "medium", 16000)
    turn = await client.turn([SHARED_INSTRUCTION], [], [SUBMIT_ANSWER], False)
    assert turn.usage.cache_write_1h == 900 and turn.usage.input == 2400
    assert turn.tool_calls[0].name == "submit_answer"


class _RateLimit(Exception):
    pass


_RateLimit.__name__ = "RateLimitError"


class _ServerError(Exception):
    status_code = 503


async def test_sdk_errors_map_to_missing_reasons() -> None:
    for exc, reason in [
        (_RateLimit(), "rate_limit"),
        (_ServerError(), "server_error"),
        (ValueError("bad request"), "api_error"),
    ]:
        client = AnthropicClient(FakeSdk([exc]), "claude-opus-5-5", "medium", 16000)
        with pytest.raises(ModelError) as err:
            await client.turn([], [], [], True)
        assert err.value.reason == reason


async def test_structured_answer_parses_from_text() -> None:
    sdk = FakeSdk([anthropic_message("anthropic_structured")])
    client = AnthropicClient(sdk, "claude-opus-5-5", "medium", 16000)
    res = await run_conversation(
        client,
        system_blocks=["i", "docs"],
        question="q",
        tools=None,
        call_limit=6,
        final_mode="structured",
    )
    assert res.answer is not None and res.answer.abstain is True
    assert sdk.calls[0]["output_config"]["format"]["type"] == "json_schema"
    assert "tools" not in sdk.calls[0]


def test_ollama_request_sets_num_ctx_tools_and_format() -> None:
    req = build_ollama_request(
        model="gemma4:31b",
        num_ctx=131072,
        system_blocks=["i"],
        messages=[{"role": "user", "content": "q"}],
        tools=[SEARCH],
        structured=True,
    )
    assert req["options"] == {"num_ctx": 131072}
    assert req["messages"][0] == {"role": "system", "content": "i"}
    assert req["tools"][0]["function"]["name"] == "search_knowledge"
    assert req["format"] == ANSWER_SCHEMA and req["stream"] is False


@respx.mock
async def test_ollama_turns_tool_calls_and_retries_rate_limits() -> None:
    route = respx.post("https://ollama.test/api/chat")
    route.side_effect = [
        httpx.Response(429),
        httpx.Response(200, json=ollama_body("ollama_tool_call")),
    ]
    async with httpx.AsyncClient() as http:
        client = OllamaClient(
            http, "https://ollama.test", "k", "gemma4:31b", 131072, backoff_seconds=0
        )
        t = await client.turn(["i"], [client.user_message("q")], [SEARCH], False)
    assert t.tool_calls[0].name == "search_knowledge" and t.tool_calls[0].input["top_k"] == 10
    assert t.usage.input == 900 and t.stop_reason == "tool_use"
    assert route.calls[1].request.headers["authorization"] == "Bearer k"


@respx.mock
async def test_ollama_errors_after_retries() -> None:
    respx.post("https://ollama.test/api/chat").respond(503)
    async with httpx.AsyncClient() as http:
        client = OllamaClient(
            http, "https://ollama.test", None, "gemma4:31b", None, backoff_seconds=0
        )
        with pytest.raises(ModelError) as err:
            await client.turn([], [], [], True)
    assert err.value.reason == "server_error"
    respx.post("https://ollama.test/api/chat").respond(400)
    async with httpx.AsyncClient() as http:
        client = OllamaClient(http, "https://ollama.test", None, "gemma4:31b", None)
        with pytest.raises(ModelError) as err:
            await client.turn([], [], [], True)
    assert err.value.reason == "api_error"


@respx.mock
async def test_ollama_structured_answer() -> None:
    route = respx.post("https://ollama.test/api/chat").respond(
        200, json=ollama_body("ollama_answer")
    )
    async with httpx.AsyncClient() as http:
        client = OllamaClient(http, "https://ollama.test", None, "gemma4:31b", 8192)
        res = await run_conversation(
            client,
            system_blocks=["i"],
            question="q",
            tools=None,
            call_limit=6,
            final_mode="structured",
        )
    assert res.answer is not None and res.answer.answer == "4.54%"
    body = json.loads(route.calls[0].request.content)
    assert "format" in body and not body.get("tools")  # structured output, no tool
