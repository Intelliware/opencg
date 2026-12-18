"""OpenAI-compatible embeddings and chat clients, over recorded responses.

The bodies come from `fixtures/providers/`: some captured from a throwaway Ollama
container's OpenAI-compatible routes, some transcribed from OpenAI's API reference
(each file says which). respx refuses any request no route matches, so nothing
here reaches a real server.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import httpx
import pytest
import respx
from httpx import Response
from opencg_pipeline import providers
from opencg_pipeline.graph.extract import extract_for_chunk
from opencg_pipeline.openai_compatible import OpenAICompatibleChat, OpenAICompatibleEmbeddings
from opencg_pipeline.providers import ProviderResponseError
from opencg_shared import metrics, pricing
from opencg_shared.config import PriceEntry
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

FIXTURES = Path(__file__).parent / "fixtures" / "providers"
BASE = "http://vllm:8000/v1"
EMBED_URL = f"{BASE}/embeddings"
CHAT_URL = f"{BASE}/chat/completions"
PROVIDER = "vllm"

_EXPORTER = InMemorySpanExporter()
_TRACER_PROVIDER = TracerProvider()
_TRACER_PROVIDER.add_span_processor(SimpleSpanProcessor(_EXPORTER))


@pytest.fixture(autouse=True)
def _prices(monkeypatch):
    monkeypatch.setattr(providers, "_tracer", _TRACER_PROVIDER.get_tracer("test"))
    pricing.configure(
        [
            PriceEntry(
                provider=PROVIDER,
                model=model,
                input_usd_per_1k=0.001,
                output_usd_per_1k=0.002,
                source="test",
                as_of=date(2026, 12, 10),
            )
            for model in ("embed-model", "chat-model")
        ]
    )
    _EXPORTER.clear()
    yield
    pricing.reset()


def _cassette(name: str) -> Response:
    doc = json.loads((FIXTURES / name).read_text())
    return Response(doc["status"], json=doc["body"])


def _embeddings(**kwargs) -> OpenAICompatibleEmbeddings:
    kwargs.setdefault("base_url", BASE)
    return OpenAICompatibleEmbeddings(model="embed-model", provider=PROVIDER, **kwargs)


def _chat(**kwargs) -> OpenAICompatibleChat:
    kwargs.setdefault("base_url", BASE)
    return OpenAICompatibleChat(model="chat-model", provider=PROVIDER, **kwargs)


async def _embed(client: OpenAICompatibleEmbeddings, text: str = "fee schedule"):
    try:
        return await client.embed(text)
    finally:
        await client.close()


async def _ask(client: OpenAICompatibleChat, **kwargs):
    kwargs.setdefault("system", None)
    kwargs.setdefault("user", "hello")
    try:
        return await client.chat(**kwargs)
    finally:
        await client.close()


def _errors(code: str) -> float:
    return (
        metrics.REGISTRY.get_sample_value(
            "opencg_provider_errors_total", {"provider": PROVIDER, "error_code": code}
        )
        or 0.0
    )


def _spans(name: str):
    return [s for s in _EXPORTER.get_finished_spans() if s.name == name]


# --- requests ------------------------------------------------------------------


@pytest.mark.asyncio
@respx.mock
async def test_embeddings_request_shape():
    route = respx.post(EMBED_URL).mock(return_value=_cassette("ollama_v1_embeddings.json"))
    await _embed(_embeddings())
    request = route.calls[0].request
    assert request.url.path == "/v1/embeddings"
    assert json.loads(request.content) == {"model": "embed-model", "input": "fee schedule"}


@pytest.mark.asyncio
@respx.mock
async def test_chat_request_with_json_mode_and_a_system_prompt():
    route = respx.post(CHAT_URL).mock(return_value=_cassette("ollama_v1_chat_json_mode.json"))
    await _ask(_chat(), system="be careful", user="text", response_schema={"type": "object"})
    assert json.loads(route.calls[0].request.content) == {
        "model": "chat-model",
        "messages": [
            {"role": "system", "content": "be careful"},
            {"role": "user", "content": "text"},
        ],
        "stream": False,
        "response_format": {"type": "json_object"},
    }


@pytest.mark.asyncio
@respx.mock
async def test_chat_request_without_json_mode_or_system_prompt():
    route = respx.post(CHAT_URL).mock(return_value=_cassette("openai_chat_documented.json"))
    await _ask(_chat(), user="text")
    assert json.loads(route.calls[0].request.content) == {
        "model": "chat-model",
        "messages": [{"role": "user", "content": "text"}],
        "stream": False,
    }


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    ("api_key", "header"), [("<API_KEY>", "Bearer <API_KEY>"), (None, None), ("", None)]
)
async def test_bearer_only_with_a_non_empty_key(api_key, header):
    embed_route = respx.post(EMBED_URL).mock(return_value=_cassette("ollama_v1_embeddings.json"))
    chat_route = respx.post(CHAT_URL).mock(return_value=_cassette("openai_chat_documented.json"))
    await _embed(_embeddings(api_key=api_key))
    await _ask(_chat(api_key=api_key))
    for route in (embed_route, chat_route):
        assert route.calls[0].request.headers.get("authorization") == header


@pytest.mark.asyncio
@respx.mock
async def test_trailing_slashes_on_base_url_are_stripped():
    route = respx.post(EMBED_URL).mock(return_value=_cassette("ollama_v1_embeddings.json"))
    await _embed(_embeddings(base_url=f"{BASE}//"))
    assert route.called


# --- recorded responses ----------------------------------------------------------


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    ("fixture", "tokens"),
    [("ollama_v1_embeddings.json", 16), ("openai_embeddings_documented.json", 8)],
)
async def test_recorded_embeddings_parsed(fixture, tokens):
    respx.post(EMBED_URL).mock(return_value=_cassette(fixture))
    expected = json.loads((FIXTURES / fixture).read_text())["body"]["data"][0]["embedding"]
    result = await _embed(_embeddings())
    assert result.vector == expected
    assert (result.tokens_in, result.model, result.provider) == (tokens, "embed-model", PROVIDER)
    assert result.cost_usd == pytest.approx(tokens / 1000 * 0.001)


@pytest.mark.asyncio
@respx.mock
async def test_recorded_chat_from_ollama_parsed():
    respx.post(CHAT_URL).mock(return_value=_cassette("ollama_v1_chat_json_mode.json"))
    body = json.loads((FIXTURES / "ollama_v1_chat_json_mode.json").read_text())["body"]
    result = await _ask(_chat(), response_schema={"type": "object"})
    assert result.content == body["choices"][0]["message"]["content"].strip()
    assert json.loads(result.content)["concepts"]
    assert (result.tokens_in, result.tokens_out) == (49, 55)


@pytest.mark.asyncio
@respx.mock
async def test_recorded_chat_with_openai_extra_fields_parsed():
    respx.post(CHAT_URL).mock(return_value=_cassette("openai_chat_documented.json"))
    result = await _ask(_chat())
    assert result.content == '{"concepts": [], "relations": []}'
    assert (result.tokens_in, result.tokens_out) == (412, 57)
    assert result.cost_usd == pytest.approx(412 / 1000 * 0.001 + 57 / 1000 * 0.002)


@pytest.mark.asyncio
@respx.mock
async def test_index_zero_is_chosen_and_a_boolean_index_is_not_zero():
    respx.post(EMBED_URL).mock(
        return_value=Response(
            200,
            json={
                "data": [
                    {"index": False, "embedding": [9.0]},
                    {"index": 1, "embedding": [1.0]},
                    {"index": 0, "embedding": [0.5, 0.25]},
                ]
            },
        )
    )
    assert (await _embed(_embeddings())).vector == [0.5, 0.25]


@pytest.mark.asyncio
@respx.mock
async def test_null_content_is_the_empty_string():
    respx.post(CHAT_URL).mock(
        return_value=Response(
            200, json={"choices": [{"message": {"role": "assistant", "content": None}}]}
        )
    )
    result = await _ask(_chat(), user="12345678")
    assert result.content == ""
    assert (result.tokens_in, result.tokens_out) == (2, 1)


# --- usage -----------------------------------------------------------------------


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    ("usage", "expected"),
    [
        ({"prompt_tokens": 7, "total_tokens": 9}, 7),
        ({"total_tokens": 16}, 16),
        ({"prompt_tokens": 0, "total_tokens": 16}, 16),
        ({"prompt_tokens": True}, 3),
        ({"prompt_tokens": -1}, 3),
        (None, 3),
    ],
)
async def test_embedding_tokens_from_usage_else_an_estimate(usage, expected):
    body: dict = {"data": [{"index": 0, "embedding": [0.1]}]}
    if usage is not None:
        body["usage"] = usage
    respx.post(EMBED_URL).mock(return_value=Response(200, json=body))
    # "fee schedule" is 12 characters -> 12 // 4 = 3
    assert (await _embed(_embeddings())).tokens_in == expected


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    ("usage", "expected"),
    [
        ({"prompt_tokens": 412, "completion_tokens": 57}, (412, 57)),
        ({"prompt_tokens": 0, "completion_tokens": False}, (2, 1)),
        (None, (2, 1)),
    ],
)
async def test_chat_tokens_from_usage_else_an_estimate(usage, expected):
    body: dict = {"choices": [{"message": {"content": "ok"}}]}
    if usage is not None:
        body["usage"] = usage
    respx.post(CHAT_URL).mock(return_value=Response(200, json=body))
    result = await _ask(_chat(), user="12345678")
    assert (result.tokens_in, result.tokens_out) == expected


# --- errors ----------------------------------------------------------------------


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    "response",
    [
        Response(200, json={"object": "list"}),
        Response(200, json={"data": []}),
        Response(200, json={"data": ["not an object"]}),
        Response(200, json={"data": [{"index": 0}]}),
        Response(200, json={"data": [{"index": 0, "embedding": []}]}),
        Response(200, json={"data": [{"index": 0, "embedding": [0.1, True]}]}),
        Response(200, content=b'{"data": [{"index": 0, "embedding": [NaN]}]}'),
        Response(200, json=[1, 2]),
        Response(200, content=b"<html>gateway</html>"),
    ],
)
async def test_malformed_embeddings_are_invalid_responses(response):
    respx.post(EMBED_URL).mock(return_value=response)
    before = _errors("invalid_response")
    with pytest.raises(ProviderResponseError):
        await _embed(_embeddings())
    assert _errors("invalid_response") == before + 1


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    "body",
    [
        {"choices": []},
        {"choices": ["not an object"]},
        {"choices": [{"index": 0}]},
        {"choices": [{"message": "text"}]},
        {"choices": [{"message": {"content": ["parts"]}}]},
        {"id": "x"},
    ],
)
async def test_malformed_chat_is_an_invalid_response(body):
    respx.post(CHAT_URL).mock(return_value=Response(200, json=body))
    before = _errors("invalid_response")
    with pytest.raises(ProviderResponseError):
        await _ask(_chat())
    assert _errors("invalid_response") == before + 1


@pytest.mark.asyncio
@respx.mock
async def test_non_json_chat_is_an_invalid_response():
    respx.post(CHAT_URL).mock(return_value=Response(200, content=b"upstream timeout"))
    before = _errors("invalid_response")
    with pytest.raises(ProviderResponseError):
        await _ask(_chat())
    assert _errors("invalid_response") == before + 1


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    ("fixture", "code"),
    [
        ("openai_error_401.json", "401"),
        ("openai_error_429.json", "429"),
        ("ollama_v1_error_404.json", "404"),
    ],
)
async def test_http_errors_are_counted_by_status(fixture, code):
    respx.post(CHAT_URL).mock(return_value=_cassette(fixture))
    before = _errors(code)
    with pytest.raises(httpx.HTTPStatusError):
        await _ask(_chat())
    assert _errors(code) == before + 1


@pytest.mark.asyncio
@respx.mock
async def test_transport_failure_is_counted():
    respx.post(CHAT_URL).mock(side_effect=httpx.ConnectError("connection refused"))
    before = _errors("transport")
    with pytest.raises(httpx.TransportError):
        await _ask(_chat())
    assert _errors("transport") == before + 1


@pytest.mark.asyncio
@respx.mock
async def test_timeout_is_counted():
    respx.post(EMBED_URL).mock(side_effect=httpx.ReadTimeout("slow"))
    before = _errors("timeout")
    with pytest.raises(httpx.TimeoutException):
        await _embed(_embeddings())
    assert _errors("timeout") == before + 1


# --- spans -----------------------------------------------------------------------


@pytest.mark.asyncio
@respx.mock
async def test_chat_span_on_success_and_on_failure():
    respx.post(CHAT_URL).mock(
        side_effect=[_cassette("openai_chat_documented.json"), Response(500, json={})]
    )
    await _ask(_chat())
    with pytest.raises(httpx.HTTPStatusError):
        await _ask(_chat())
    ok, failed = _spans("model.chat")
    assert ok.attributes["provider"] == PROVIDER
    assert ok.attributes["model"] == "chat-model"
    assert (ok.attributes["tokens_in"], ok.attributes["tokens_out"]) == (412, 57)
    assert ok.attributes["latency_ms"] >= 0
    assert ok.attributes["cost_priced"] is True
    assert ok.attributes["cost_usd"] == pytest.approx(412 / 1000 * 0.001 + 57 / 1000 * 0.002)
    assert failed.attributes["error_code"] == "500"
    assert not failed.status.is_ok


@pytest.mark.asyncio
@respx.mock
async def test_embed_span_and_unpriced_pair():
    respx.post("https://api.openai.com/v1/embeddings").mock(
        return_value=_cassette("openai_embeddings_documented.json")
    )
    client = OpenAICompatibleEmbeddings(
        base_url="https://api.openai.com/v1", model="gpt-4o-mini", provider="openai"
    )
    result = await _embed(client)
    assert result.cost_usd is None
    (span,) = _spans("model.embed")
    assert (span.attributes["provider"], span.attributes["tokens_in"]) == ("openai", 8)
    assert span.attributes["cost_usd"] == -1.0
    assert span.attributes["cost_priced"] is False


# --- accounting at the call site -----------------------------------------------------


def _tokens(stage: str, direction: str, provider: str, model: str) -> float:
    return (
        metrics.REGISTRY.get_sample_value(
            "opencg_tokens_total",
            {
                "stage": stage,
                "model": model,
                "provider": provider,
                "tenant": "default",
                "direction": direction,
            },
        )
        or 0.0
    )


@pytest.mark.asyncio
@respx.mock
async def test_extraction_over_the_adapter_is_accounted():
    respx.post(CHAT_URL).mock(return_value=_cassette("openai_chat_documented.json"))
    in_before = _tokens("graph_extract_text", "in", PROVIDER, "chat-model")
    out_before = _tokens("graph_extract_text", "out", PROVIDER, "chat-model")
    chat = _chat()
    try:
        result, _ = await extract_for_chunk(
            tenant="default",
            chunk_text="The wire service depends on the gateway.",
            vocabulary=["depends_on"],
            chat=chat,
        )
    finally:
        await chat.close()
    assert result.concepts == [] and result.relations == []
    assert _tokens("graph_extract_text", "in", PROVIDER, "chat-model") == in_before + 412
    assert _tokens("graph_extract_text", "out", PROVIDER, "chat-model") == out_before + 57


@pytest.mark.asyncio
@respx.mock
async def test_unpriced_hosted_model_counted_as_unpriced():
    respx.post("https://api.openai.com/v1/chat/completions").mock(
        return_value=_cassette("openai_chat_documented.json")
    )
    labels = {"provider": "openai", "model": "gpt-4o-mini"}
    before = metrics.REGISTRY.get_sample_value("opencg_cost_unpriced_tokens_total", labels) or 0.0
    chat = OpenAICompatibleChat(
        base_url="https://api.openai.com/v1", model="gpt-4o-mini", provider="openai"
    )
    try:
        await extract_for_chunk(
            tenant="default", chunk_text="text", vocabulary=["depends_on"], chat=chat
        )
    finally:
        await chat.close()
    after = metrics.REGISTRY.get_sample_value("opencg_cost_unpriced_tokens_total", labels)
    assert after == before + 412 + 57
