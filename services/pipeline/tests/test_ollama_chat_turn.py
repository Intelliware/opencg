"""`OllamaChat.turn()` and `capabilities()` (add-answer-sandbox, model-providers spec)."""

from __future__ import annotations

import json
import logging

import httpx
import pytest
from opencg_pipeline.providers import OllamaChat

BASE = "http://chat.test"


def _client(handler) -> OllamaChat:
    chat = OllamaChat(base_url=BASE, model="gemma4:31b", provider="ollama")
    chat._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return chat


def _reply(message: dict, **extra) -> httpx.Response:
    return httpx.Response(
        200,
        json={"message": {"role": "assistant", **message}, "prompt_eval_count": 40, **extra},
    )


@pytest.mark.asyncio
async def test_turn_parses_a_tool_call_and_sends_tools():
    sent: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return _reply(
            {
                "content": "",
                "tool_calls": [
                    {
                        "function": {
                            "name": "retrieve_for_context",
                            "arguments": {"query": "loan limits"},
                        }
                    }
                ],
            },
            eval_count=9,
            done_reason="stop",
        )

    chat = _client(handler)
    tools = [{"type": "function", "function": {"name": "retrieve_for_context"}}]
    result = await chat.turn([{"role": "user", "content": "q"}], tools)
    assert [(c.name, c.arguments) for c in result.tool_calls] == [
        ("retrieve_for_context", {"query": "loan limits"})
    ]
    assert result.tokens_in == 40 and result.tokens_out == 9
    assert result.stop_reason == "stop"
    assert sent[0]["tools"] == tools
    assert "think" not in sent[0]
    await chat.close()


@pytest.mark.asyncio
async def test_turn_returns_malformed_arguments_marked_not_raised():
    def handler(request: httpx.Request) -> httpx.Response:
        return _reply(
            {"content": "", "tool_calls": [{"function": {"name": "x", "arguments": "{oops"}}]}
        )

    result = await _client(handler).turn([{"role": "user", "content": "q"}], [])
    (call,) = result.tool_calls
    assert call.arguments is None
    assert call.raw_arguments == "{oops"
    assert call.error == "arguments are not valid JSON"


@pytest.mark.asyncio
async def test_turn_accepts_json_string_arguments():
    def handler(request: httpx.Request) -> httpx.Response:
        return _reply(
            {"content": "", "tool_calls": [{"function": {"name": "x", "arguments": '{"a": 1}'}}]}
        )

    result = await _client(handler).turn([{"role": "user", "content": "q"}])
    assert result.tool_calls[0].arguments == {"a": 1}


@pytest.mark.asyncio
async def test_turn_returns_reasoning_and_sends_think_when_asked():
    sent: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return _reply({"content": "Answer [F1]", "thinking": "I should cite F1."}, eval_count=5)

    result = await _client(handler).turn([{"role": "user", "content": "q"}], think=True)
    assert sent[0]["think"] is True
    assert result.reasoning == "I should cite F1."
    assert result.text == "Answer [F1]"
    assert result.tool_calls == []


@pytest.mark.asyncio
async def test_turn_raises_on_timeout():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(httpx.TimeoutException):
        await _client(handler).turn([{"role": "user", "content": "q"}])


@pytest.mark.asyncio
async def test_capabilities_read_from_api_show():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/show"
        assert json.loads(request.content) == {"model": "gemma4:31b"}
        return httpx.Response(200, json={"capabilities": ["completion", "tools", "thinking"]})

    assert "thinking" in await _client(handler).capabilities()


@pytest.mark.asyncio
async def test_capabilities_failure_logs_and_means_no_thinking(caplog):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "boom"})

    with caplog.at_level(logging.WARNING):
        caps = await _client(handler).capabilities()
    assert caps == set()
    assert "assuming no thinking" in caplog.text
