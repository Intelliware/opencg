"""Embeddings and chat clients for OpenAI-compatible servers.

`base_url` is the API root including its version path, as the OpenAI SDKs
expect: `https://api.openai.com/v1`, `http://vllm:8000/v1`, or
`http://ollama:11434/v1` for Ollama's own OpenAI-compatible routes.

Both clients take the `provider` label from configuration, so their tokens,
cost, errors and spans are counted under whatever the operator calls the
endpoint, and priced from the `(provider, model)` row of the price table.
"""

from __future__ import annotations

import time

import httpx
from opentelemetry import trace

from opencg_pipeline.providers import (
    ChatResult,
    EmbeddingResult,
    ProviderResponseError,
    _fail_model_span,
    _finish_model_span,
    _is_finite_number,
    _is_int,
    _start_model_span,
)


def _positive_int(value: object) -> int | None:
    return value if _is_int(value) and value > 0 else None


def _json_object(resp: httpx.Response) -> dict:
    try:
        body = resp.json()
    except ValueError as exc:
        raise ProviderResponseError("response is not JSON") from exc
    if not isinstance(body, dict):
        raise ProviderResponseError("response is not a JSON object")
    return body


def _usage(body: dict) -> dict:
    usage = body.get("usage")
    return usage if isinstance(usage, dict) else {}


def parse_embeddings_response(body: dict) -> tuple[list[float], int | None]:
    """(the vector for input 0, usage tokens or None). Raises `ProviderResponseError`."""
    data = body.get("data")
    if not isinstance(data, list) or not data:
        raise ProviderResponseError("embeddings response has no `data` list")
    if not all(isinstance(item, dict) for item in data):
        raise ProviderResponseError("embeddings response has a `data` item that is not an object")
    item = next((i for i in data if _is_int(i.get("index")) and i["index"] == 0), data[0])
    vector = item.get("embedding")
    if not isinstance(vector, list) or not vector:
        raise ProviderResponseError("embeddings response has no `embedding` list")
    if not all(_is_finite_number(v) for v in vector):
        raise ProviderResponseError("embedding contains a value that is not a finite number")
    usage = _usage(body)
    tokens = _positive_int(usage.get("prompt_tokens")) or _positive_int(usage.get("total_tokens"))
    return [float(v) for v in vector], tokens


def parse_chat_response(body: dict) -> tuple[str, int | None, int | None]:
    """(content, prompt tokens or None, completion tokens or None)."""
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ProviderResponseError("chat response has no `choices`")
    first = choices[0]
    message = first.get("message") if isinstance(first, dict) else None
    if not isinstance(message, dict):
        raise ProviderResponseError("chat response's first choice has no `message` object")
    content = message.get("content")
    if content is not None and not isinstance(content, str):
        raise ProviderResponseError("chat response's content is not a string")
    usage = _usage(body)
    return (
        (content or "").strip(),
        _positive_int(usage.get("prompt_tokens")),
        _positive_int(usage.get("completion_tokens")),
    )


class _OpenAICompatibleClient:
    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        provider: str,
        api_key: str | None,
        timeout: float,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._model = model
        self._provider = provider
        headers: dict[str, str] = {}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        self._client = httpx.AsyncClient(timeout=timeout, headers=headers)

    @property
    def model(self) -> str:
        return self._model

    @property
    def provider(self) -> str:
        return self._provider

    async def _post(self, path: str, payload: dict) -> dict:
        resp = await self._client.post(f"{self._base}{path}", json=payload)
        resp.raise_for_status()
        return _json_object(resp)

    async def close(self) -> None:
        await self._client.aclose()


class OpenAICompatibleEmbeddings(_OpenAICompatibleClient):
    """An `EmbeddingProvider` for `POST {base_url}/embeddings`."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        provider: str,
        api_key: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        super().__init__(
            base_url=base_url, model=model, provider=provider, api_key=api_key, timeout=timeout
        )

    async def embed(self, text: str) -> EmbeddingResult:
        span = _start_model_span("embed", self._provider, self._model)
        t0 = time.perf_counter()
        try:
            with trace.use_span(span, end_on_exit=False):
                body = await self._post("/embeddings", {"model": self._model, "input": text})
            vector, usage_tokens = parse_embeddings_response(body)
            tokens_in = usage_tokens or max(1, len(text) // 4)
            cost = _finish_model_span(
                span,
                provider=self._provider,
                model=self._model,
                tokens_in=tokens_in,
                tokens_out=0,
                t0=t0,
            )
        except BaseException as exc:
            _fail_model_span(span, self._provider, exc)
            raise
        finally:
            span.end()
        return EmbeddingResult(
            vector=vector,
            tokens_in=tokens_in,
            model=self._model,
            provider=self._provider,
            cost_usd=cost,
        )


class OpenAICompatibleChat(_OpenAICompatibleClient):
    """A `ChatProvider` for `POST {base_url}/chat/completions`.

    A `response_schema` turns on JSON mode (`response_format: json_object`), the
    form most compatible servers accept; the caller still parses the reply.
    """

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        provider: str,
        api_key: str | None = None,
        timeout: float = 60.0,
    ) -> None:
        super().__init__(
            base_url=base_url, model=model, provider=provider, api_key=api_key, timeout=timeout
        )

    async def chat(
        self,
        *,
        system: str | None,
        user: str,
        response_schema: dict | None = None,
    ) -> ChatResult:
        messages: list[dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": user})
        payload: dict = {"model": self._model, "messages": messages, "stream": False}
        if response_schema is not None:
            payload["response_format"] = {"type": "json_object"}
        span = _start_model_span("chat", self._provider, self._model)
        t0 = time.perf_counter()
        try:
            with trace.use_span(span, end_on_exit=False):
                body = await self._post("/chat/completions", payload)
            content, prompt_tokens, completion_tokens = parse_chat_response(body)
            tokens_in = prompt_tokens or max(
                1, len(user) // 4 + (len(system) // 4 if system else 0)
            )
            tokens_out = completion_tokens or max(1, len(content) // 4)
            cost = _finish_model_span(
                span,
                provider=self._provider,
                model=self._model,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                t0=t0,
            )
        except BaseException as exc:
            _fail_model_span(span, self._provider, exc)
            raise
        finally:
            span.end()
        return ChatResult(
            content=content,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            model=self._model,
            provider=self._provider,
            cost_usd=cost,
        )
