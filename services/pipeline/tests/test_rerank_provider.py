"""RerankApiClient: the rerank-API adapter behind the `Reranker` protocol."""

from __future__ import annotations

import json
from datetime import date

import httpx
import pytest
import respx
from httpx import Response
from opencg_pipeline import providers
from opencg_pipeline.providers import RerankApiClient, RerankResponseError
from opencg_shared import metrics, pricing
from opencg_shared.config import PriceEntry
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

URL = "http://reranker:8080/v1/rerank"

# A local provider, patched into the module: the global one is set once per process
# by test_retrieve_observability.
_EXPORTER = InMemorySpanExporter()
_PROVIDER = TracerProvider()
_PROVIDER.add_span_processor(SimpleSpanProcessor(_EXPORTER))


@pytest.fixture(autouse=True)
def _prices(monkeypatch):
    monkeypatch.setattr(providers, "_tracer", _PROVIDER.get_tracer("test"))
    pricing.configure(
        [
            PriceEntry(
                provider="llama-cpp",
                model="bge-reranker-v2-m3",
                input_usd_per_1k=0,
                output_usd_per_1k=0,
                source="test",
                as_of=date(2026, 12, 10),
            )
        ]
    )
    _EXPORTER.clear()
    yield
    pricing.reset()


def _client(**kwargs) -> RerankApiClient:
    return RerankApiClient(
        base_url="http://reranker:8080", model="bge-reranker-v2-m3", provider="llama-cpp", **kwargs
    )


def _errors(code: str) -> float:
    return (
        metrics.REGISTRY.get_sample_value(
            "opencg_provider_errors_total", {"provider": "llama-cpp", "error_code": code}
        )
        or 0.0
    )


def _ok(results, usage=None) -> Response:
    body: dict = {"model": "bge-reranker-v2-m3", "results": results}
    if usage is not None:
        body["usage"] = usage
    return Response(200, json=body)


async def _rerank(client: RerankApiClient, query: str, docs: list[str]):
    try:
        return await client.rerank(query, docs)
    finally:
        await client.close()


@pytest.mark.asyncio
@respx.mock
async def test_request_shape_has_no_top_n_and_no_auth_without_a_key():
    route = respx.post(URL).mock(
        return_value=_ok(
            [{"index": 1, "relevance_score": 2.1}, {"index": 0, "relevance_score": 0.3}],
            {"prompt_tokens": 86, "total_tokens": 86},
        )
    )
    result = await _rerank(_client(), "fee", ["a", "b"])
    request = route.calls[0].request
    assert request.url.path == "/v1/rerank"
    assert json.loads(request.content) == {
        "model": "bge-reranker-v2-m3",
        "query": "fee",
        "documents": ["a", "b"],
    }
    assert "authorization" not in request.headers
    assert result.scores == [0.3, 2.1]
    assert result.tokens_in == 86
    assert (result.model, result.provider, result.cost_usd) == (
        "bge-reranker-v2-m3",
        "llama-cpp",
        0.0,
    )


@pytest.mark.asyncio
@respx.mock
async def test_key_set_adds_the_authorization_header():
    route = respx.post(URL).mock(return_value=_ok([{"index": 0, "relevance_score": 1.0}]))
    await _rerank(_client(api_key="<API_KEY>"), "q", ["a"])
    assert route.calls[0].request.headers["authorization"] == "Bearer <API_KEY>"


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    ("usage", "expected"),
    [
        ({"prompt_tokens": 87, "total_tokens": 90}, 87),
        ({"total_tokens": 90}, 90),
        ({"prompt_tokens": 0, "total_tokens": 90}, 90),
        ({"prompt_tokens": True}, 3),
        ({"prompt_tokens": -5}, 3),
        ({"prompt_tokens": 12.5}, 3),
        (None, 3),
    ],
)
async def test_tokens_from_usage_else_an_estimate(usage, expected):
    respx.post(URL).mock(
        return_value=_ok(
            [{"index": 0, "relevance_score": 1.0}, {"index": 1, "relevance_score": 0.0}], usage
        )
    )
    # 2 + 5 + 5 = 12 characters sent -> 12 // 4 = 3
    result = await _rerank(_client(), "qq", ["aaaaa", "bbbbb"])
    assert result.tokens_in == expected


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    "body",
    [
        {"results": [{"index": 0, "relevance_score": 1.0}]},  # index 1 missing
        {
            "results": [
                {"index": 0, "relevance_score": 1.0},
                {"index": 0, "relevance_score": 2.0},
            ]
        },  # duplicate
        {
            "results": [
                {"index": 0, "relevance_score": 1.0},
                {"index": 2, "relevance_score": 2.0},
            ]
        },  # out of range
        {
            "results": [
                {"index": 0, "relevance_score": 1.0},
                {"index": 1.0, "relevance_score": 2.0},
            ]
        },  # non-integer index
        {
            "results": [
                {"index": 0, "relevance_score": 1.0},
                {"index": True, "relevance_score": 2.0},
            ]
        },  # boolean index
        {
            "results": [
                {"index": 0, "relevance_score": 1.0},
                {"index": 1, "relevance_score": "high"},
            ]
        },  # non-numeric score
        {
            "results": [
                {"index": 0, "relevance_score": 1.0},
                {"index": 1, "relevance_score": True},
            ]
        },  # boolean score
        {"results": [{"index": 0, "relevance_score": 1.0}, "x"]},  # not an object
        {"model": "m"},  # no results
        [{"index": 0, "relevance_score": 1.0}],  # not an object
    ],
)
async def test_invalid_responses_raise_and_count(body):
    respx.post(URL).mock(return_value=Response(200, json=body))
    before = _errors("invalid_response")
    with pytest.raises(RerankResponseError):
        await _rerank(_client(), "q", ["a", "b"])
    assert _errors("invalid_response") == before + 1


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize("raw", ["NaN", "Infinity", "-Infinity"])
async def test_non_finite_scores_are_invalid(raw):
    content = '{"results": [{"index": 0, "relevance_score": ' + raw + "}]}"
    respx.post(URL).mock(return_value=Response(200, content=content))
    before = _errors("invalid_response")
    with pytest.raises(RerankResponseError):
        await _rerank(_client(), "q", ["a"])
    assert _errors("invalid_response") == before + 1


@pytest.mark.asyncio
@respx.mock
async def test_non_json_body_is_invalid():
    respx.post(URL).mock(return_value=Response(200, content=b"<html>busy</html>"))
    before = _errors("invalid_response")
    with pytest.raises(RerankResponseError):
        await _rerank(_client(), "q", ["a"])
    assert _errors("invalid_response") == before + 1


@pytest.mark.asyncio
@respx.mock
async def test_http_error_timeout_and_transport_error_are_counted():
    respx.post(URL).mock(return_value=Response(500, json={"error": "boom"}))
    before = _errors("500")
    with pytest.raises(httpx.HTTPStatusError):
        await _rerank(_client(), "q", ["a"])
    assert _errors("500") == before + 1

    respx.post(URL).mock(side_effect=httpx.ReadTimeout("slow"))
    before = _errors("timeout")
    with pytest.raises(httpx.ReadTimeout):
        await _rerank(_client(), "q", ["a"])
    assert _errors("timeout") == before + 1

    respx.post(URL).mock(side_effect=httpx.ConnectError("refused"))
    before = _errors("transport")
    with pytest.raises(httpx.ConnectError):
        await _rerank(_client(), "q", ["a"])
    assert _errors("transport") == before + 1


@pytest.mark.asyncio
@respx.mock
async def test_model_rerank_span_on_success_and_failure():
    respx.post(URL).mock(
        side_effect=[
            _ok([{"index": 0, "relevance_score": 1.0}], {"prompt_tokens": 40}),
            Response(500),
        ]
    )
    client = _client()
    try:
        await client.rerank("q", ["a"])
        with pytest.raises(httpx.HTTPStatusError):
            await client.rerank("q", ["a"])
    finally:
        await client.close()
    ok, failed = [s for s in _EXPORTER.get_finished_spans() if s.name == "model.rerank"]
    for key in ("provider", "model", "tokens_in", "tokens_out", "latency_ms", "cost_usd"):
        assert key in ok.attributes
    assert ok.attributes["tokens_in"] == 40
    assert ok.attributes["cost_priced"] is True
    assert failed.attributes["error_code"] == "500"
    assert failed.status.status_code == trace.StatusCode.ERROR


@pytest.mark.asyncio
async def test_no_documents_makes_no_call():
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(URL)
        result = await _rerank(_client(), "q", [])
    assert not route.called
    assert result.scores == []
