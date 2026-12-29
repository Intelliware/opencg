"""Model provider protocols (`EmbeddingProvider`, `ChatProvider`, `Reranker`), the
Ollama embeddings and chat clients, and the rerank-API client.

Call sites depend only on the protocols and get their clients from
`opencg_pipeline.registry`; the OpenAI-compatible clients live in
`opencg_pipeline.openai_compatible`."""

from __future__ import annotations

import json
import logging
import math
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx
from opencg_shared import pricing
from opencg_shared.metrics import record_provider_error
from opencg_shared.otel import current_correlation_id
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

_tracer = trace.get_tracer("opencg.providers")
log = logging.getLogger(__name__)
_log = logging.getLogger(__name__)


class ProviderError(Exception):
    """Base class for provider failures the adapters classify themselves."""


class ModelUnavailableError(ProviderError):
    """The provider says the configured model does not exist (HTTP 404/410)."""

    def __init__(self, model: str, provider: str, status: int) -> None:
        self.model = model
        self.provider = provider
        self.status = status
        super().__init__(
            f"chat model {model!r} is unavailable on provider {provider!r} "
            f"(HTTP {status}); set OPENCG__PROVIDERS__CHAT__MODEL to a model it serves"
        )


_model_unavailable: dict[str, str] = {}


def model_unavailable_warning() -> str | None:
    """Last model-unavailable message seen in this process, for `/readyz`."""
    return _model_unavailable.get("message")


def _note_model_unavailable(exc: ModelUnavailableError) -> None:
    """Log the first occurrence per process at ERROR; later ones only count."""
    first = "message" not in _model_unavailable
    _model_unavailable["message"] = str(exc)
    if first:
        _log.error("%s", exc)


class ProviderResponseError(ValueError):
    """The provider answered 200 with a body the client can't use."""


class RerankResponseError(ProviderResponseError):
    """The rerank endpoint answered without exactly one finite score per document."""


def provider_error_code(exc: BaseException) -> str | None:
    """Return the provider error label, or None for other errors."""
    if isinstance(exc, ProviderResponseError | RerankResponseError):
        return "invalid_response"
    if isinstance(exc, ModelUnavailableError):
        return "model_unavailable"
    if isinstance(exc, httpx.TimeoutException):
        return "timeout"
    if isinstance(exc, httpx.HTTPStatusError):
        return str(exc.response.status_code)
    if isinstance(exc, httpx.TransportError):
        return "transport"
    return None


def _start_model_span(operation: str, provider: str, model: str):
    span = _tracer.start_span(f"model.{operation}")
    cid = current_correlation_id()
    if cid:
        span.set_attribute("correlation_id", cid)
    span.set_attribute("provider", provider)
    span.set_attribute("model", model)
    return span


def _finish_model_span(
    span, *, provider: str, model: str, tokens_in: int, tokens_out: int, t0: float
) -> float | None:
    cost = pricing.cost_usd(provider, model, tokens_in, tokens_out)
    span.set_attribute("tokens_in", tokens_in)
    span.set_attribute("tokens_out", tokens_out)
    span.set_attribute("latency_ms", int((time.perf_counter() - t0) * 1000))
    # -1 marks "unpriced" on the span (OTel attributes cannot be null).
    span.set_attribute("cost_usd", cost if cost is not None else -1.0)
    span.set_attribute("cost_priced", cost is not None)
    return cost


def _fail_model_span(span, provider: str, exc: BaseException) -> None:
    code = provider_error_code(exc)
    if code is not None:
        record_provider_error(provider, code)
        span.set_attribute("error_code", code)
    span.set_attribute("error.type", type(exc).__name__)
    span.set_status(Status(StatusCode.ERROR))


@dataclass
class EmbeddingResult:
    vector: list[float]
    tokens_in: int
    model: str
    provider: str = "ollama"
    cost_usd: float | None = None


class EmbeddingProvider(Protocol):
    """Embeds one text. Hybrid retrieval, vector search and ingest depend only on this."""

    @property
    def model(self) -> str: ...

    @property
    def provider(self) -> str: ...

    async def embed(self, text: str) -> EmbeddingResult: ...

    async def close(self) -> None: ...


class _PathNotFound(Exception):
    """Internal sentinel: the server returned 404 for the endpoint we tried."""


class OllamaEmbeddings:
    """Embeddings via the Ollama REST API.

    Works against:
      * a local Ollama daemon (`http://ollama:11434` in compose, or
        `http://host.docker.internal:11434` when bridging to a host install)
      * Ollama Cloud (`https://ollama.com`) — note that the embed endpoint is
        gated on most accounts as of 2026-06; the client supports it but the
        thin-MVP deployment does not rely on Cloud for embeddings.
      * any OpenAI-style drop-in that mirrors the Ollama embed routes.

    Endpoint negotiation: the first request tries `/api/embed` (the newer route
    using `{"input":"…"}` → `{"embeddings":[[...]]}`); on a 404 the client
    falls back to `/api/embeddings` (legacy, `{"prompt":"…"}` →
    `{"embedding":[...]}`). The successful path is cached for the lifetime of
    the client to avoid double round-trips.

    When `api_key` is set the request adds `Authorization: Bearer <key>`. Local
    daemons ignore the header.
    """

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str | None = None,
        timeout: float = 30.0,
        provider: str = "ollama",
    ) -> None:
        self._base = base_url.rstrip("/")
        self._model = model
        self._provider = provider
        self._api_key = api_key or None
        headers: dict[str, str] = {}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        self._client = httpx.AsyncClient(timeout=timeout, headers=headers)
        self._preferred_path: str | None = None

    @property
    def model(self) -> str:
        return self._model

    @property
    def provider(self) -> str:
        return self._provider

    async def embed(self, text: str) -> EmbeddingResult:
        span = _start_model_span("embed", self._provider, self._model)
        t0 = time.perf_counter()
        try:
            with trace.use_span(
                span, end_on_exit=False, record_exception=False, set_status_on_exception=False
            ):
                vector = await self._embed_vector(text)
            tokens_in = max(1, len(text) // 4)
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
            vector=list(vector),
            tokens_in=tokens_in,
            model=self._model,
            provider=self._provider,
            cost_usd=cost,
        )

    async def _embed_vector(self, text: str) -> list[float]:
        if self._preferred_path is not None:
            vector = await self._call(self._preferred_path, text)
        else:
            try:
                vector = await self._call("/api/embed", text)
                self._preferred_path = "/api/embed"
            except _PathNotFound:
                vector = await self._call("/api/embeddings", text)
                self._preferred_path = "/api/embeddings"
        if vector is None:
            raise RuntimeError("Ollama returned no embedding")
        return vector

    async def _call(self, path: str, text: str) -> list[float] | None:
        if path == "/api/embed":
            payload = {"model": self._model, "input": text}
        else:
            payload = {"model": self._model, "prompt": text}
        resp = await self._client.post(f"{self._base}{path}", json=payload)
        if resp.status_code == 404:
            raise _PathNotFound(path)
        resp.raise_for_status()
        body = resp.json()
        if isinstance(body.get("embedding"), list):
            return body["embedding"]
        embs = body.get("embeddings")
        if embs:
            return embs[0]
        return None

    async def close(self) -> None:
        await self._client.aclose()


# ---------------------------------------------------------------------------
# Chat client
# ---------------------------------------------------------------------------


@dataclass
class ChatResult:
    content: str
    tokens_in: int
    tokens_out: int
    model: str
    provider: str = "ollama"
    cost_usd: float | None = None


@dataclass
class ToolCall:
    """One tool call the model asked for.

    `arguments` is None when the provider's arguments were not a JSON object;
    `raw_arguments` then holds the text and `error` says why (spec: malformed
    arguments are returned, not raised).
    """

    id: str
    name: str
    arguments: dict[str, Any] | None
    raw_arguments: str | None = None
    error: str | None = None


@dataclass
class ChatTurn:
    """One multi-turn `/api/chat` reply (add-answer-sandbox, model-providers spec)."""

    text: str
    tool_calls: list[ToolCall]
    reasoning: str | None
    stop_reason: str | None
    tokens_in: int
    tokens_out: int
    latency_ms: int
    model: str
    provider: str = "ollama"
    cost_usd: float | None = None
    # The assistant message as the provider returned it, to send back next turn.
    message: dict[str, Any] = field(default_factory=dict)


def _parse_tool_call(index: int, raw: Any) -> ToolCall:
    fn = (raw or {}).get("function") or {}
    name = str(fn.get("name") or "")
    call_id = str((raw or {}).get("id") or f"call-{index + 1}")
    args = fn.get("arguments")
    if isinstance(args, dict):
        return ToolCall(id=call_id, name=name, arguments=args)
    if isinstance(args, str):
        try:
            parsed = json.loads(args) if args.strip() else {}
        except ValueError:
            return ToolCall(
                id=call_id,
                name=name,
                arguments=None,
                raw_arguments=args,
                error="arguments are not valid JSON",
            )
        if isinstance(parsed, dict):
            return ToolCall(id=call_id, name=name, arguments=parsed)
        return ToolCall(
            id=call_id,
            name=name,
            arguments=None,
            raw_arguments=args,
            error="arguments are not a JSON object",
        )
    if args is None:
        return ToolCall(id=call_id, name=name, arguments={})
    return ToolCall(
        id=call_id,
        name=name,
        arguments=None,
        raw_arguments=json.dumps(args),
        error="arguments are not a JSON object",
    )


class ChatProvider(Protocol):
    """One system and one user message in, the reply text with usage out.

    `response_schema` asks the provider for a JSON reply; the caller parses it.
    Text extraction and re-extraction depend only on this.
    """

    @property
    def model(self) -> str: ...

    @property
    def provider(self) -> str: ...

    async def chat(
        self, *, system: str | None, user: str, response_schema: dict | None = None
    ) -> ChatResult: ...

    async def close(self) -> None: ...


class OllamaChat:
    """Chat completion via Ollama's `/api/chat`.

    Used by the LLM extractor in `add-knowledge-graph` to produce
    structured JSON from a chunk's text. Works against:

      * a local Ollama daemon (e.g. `http://ollama:11434`)
      * Ollama Cloud (`https://ollama.com`)
      * any OpenAI-compatible Ollama-shaped drop-in

    Behaviour:
    - `Authorization: Bearer <key>` is added when `api_key` is non-empty.
    - When a `response_schema` is passed to `chat()`, the outbound body
      includes `"format": "json"` so the model returns parseable JSON.
    - `tokens_in` / `tokens_out` come from the response's
      `prompt_eval_count` / `eval_count` (the Ollama wire convention).
      When those fields are absent the counts fall back to character-based
      estimates so callers always get a usable integer.
    """

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str | None = None,
        timeout: float = 60.0,
        provider: str = "ollama",
    ) -> None:
        self._base = base_url.rstrip("/")
        self._model = model
        self._provider = provider
        self._api_key = api_key or None
        headers: dict[str, str] = {}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        self._client = httpx.AsyncClient(timeout=timeout, headers=headers)

    @property
    def model(self) -> str:
        return self._model

    @property
    def provider(self) -> str:
        return self._provider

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
        body: dict = {
            "model": self._model,
            "messages": messages,
            "stream": False,
        }
        if response_schema is not None:
            body["format"] = "json"
        span = _start_model_span("chat", self._provider, self._model)
        t0 = time.perf_counter()
        try:
            with trace.use_span(
                span, end_on_exit=False, record_exception=False, set_status_on_exception=False
            ):
                resp = await self._client.post(f"{self._base}/api/chat", json=body)
                if resp.status_code in (404, 410):
                    unavailable = ModelUnavailableError(
                        self._model, self._provider, resp.status_code
                    )
                    _note_model_unavailable(unavailable)
                    raise unavailable
                resp.raise_for_status()
                data = resp.json()
            content = ((data.get("message") or {}).get("content") or "").strip()
            tokens_in = int(
                data.get("prompt_eval_count")
                or max(1, len(user) // 4 + (len(system) // 4 if system else 0))
            )
            tokens_out = int(data.get("eval_count") or max(1, len(content) // 4))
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

    async def turn(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        *,
        think: bool = False,
    ) -> ChatTurn:
        """One multi-turn call with optional tools (Ollama `/api/chat` shapes).

        Returns the text, parsed tool calls, the provider's reasoning text
        (`message.thinking`) when present, the stop reason, tokens and latency.
        Sends `think: true` only when asked; timeouts and HTTP errors raise.
        """
        body: dict[str, Any] = {"model": self._model, "messages": messages, "stream": False}
        if tools:
            body["tools"] = tools
        if think:
            body["think"] = True
        span = _start_model_span("chat", self._provider, self._model)
        t0 = time.perf_counter()
        try:
            with trace.use_span(span, end_on_exit=False):
                resp = await self._client.post(f"{self._base}/api/chat", json=body)
                resp.raise_for_status()
                data = resp.json()
            message = data.get("message") or {}
            text = (message.get("content") or "").strip()
            reasoning = (message.get("thinking") or "").strip() or None
            calls = [_parse_tool_call(i, c) for i, c in enumerate(message.get("tool_calls") or [])]
            sent_chars = sum(len(str(m.get("content") or "")) for m in messages)
            tokens_in = int(data.get("prompt_eval_count") or max(1, sent_chars // 4))
            tokens_out = int(
                data.get("eval_count") or max(1, (len(text) + len(reasoning or "")) // 4)
            )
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
        return ChatTurn(
            text=text,
            tool_calls=calls,
            reasoning=reasoning,
            stop_reason=data.get("done_reason"),
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_ms=int((time.perf_counter() - t0) * 1000),
            model=self._model,
            provider=self._provider,
            cost_usd=cost,
            message=message,
        )

    async def read_capabilities(self) -> set[str] | None:
        """The model's capabilities from `/api/show`; None (and a warning) when the read fails."""
        try:
            resp = await self._client.post(
                f"{self._base}/api/show", json={"model": self._model}, timeout=10.0
            )
            resp.raise_for_status()
            caps = resp.json().get("capabilities") or []
            return {str(c) for c in caps}
        except Exception as exc:
            log.warning(
                "could not read capabilities of chat model %s: %s; assuming no thinking",
                self._model,
                type(exc).__name__,
            )
            return None

    async def capabilities(self) -> set[str]:
        """The model's capabilities; empty when the read fails."""
        return await self.read_capabilities() or set()

    async def close(self) -> None:
        await self._client.aclose()


# ---------------------------------------------------------------------------
# Rerank
# ---------------------------------------------------------------------------


@dataclass
class RerankResult:
    scores: list[float]  # one per document, in the order the documents were sent
    tokens_in: int
    model: str
    provider: str
    cost_usd: float | None = None


class Reranker(Protocol):
    """A cross-encoder: scores each document against the query.

    The rerank stage depends only on this protocol.
    """

    @property
    def model(self) -> str: ...

    @property
    def provider(self) -> str: ...

    async def rerank(self, query: str, documents: list[str]) -> RerankResult: ...

    async def close(self) -> None: ...


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_finite_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def parse_rerank_response(body: object, n_documents: int) -> tuple[list[float], int | None]:
    """(scores in input order, usage tokens or None). Raises `RerankResponseError`."""
    if not isinstance(body, dict):
        raise RerankResponseError("rerank response is not a JSON object")
    results = body.get("results")
    if not isinstance(results, list):
        raise RerankResponseError("rerank response has no `results` list")
    scores: list[float | None] = [None] * n_documents
    for item in results:
        if not isinstance(item, dict):
            raise RerankResponseError("rerank result is not an object")
        index, score = item.get("index"), item.get("relevance_score")
        if not _is_int(index) or not 0 <= index < n_documents:
            raise RerankResponseError(f"rerank result has an invalid index {index!r}")
        if scores[index] is not None:
            raise RerankResponseError(f"rerank results name index {index} twice")
        if not _is_finite_number(score):
            raise RerankResponseError(f"rerank result {index} has an invalid score {score!r}")
        scores[index] = float(score)
    missing = [i for i, s in enumerate(scores) if s is None]
    if missing:
        raise RerankResponseError(f"rerank results omit indexes {missing}")
    usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
    tokens = next(
        (
            v
            for v in (usage.get("prompt_tokens"), usage.get("total_tokens"))
            if _is_int(v) and v > 0
        ),
        None,
    )
    return [s for s in scores if s is not None], tokens


class RerankApiClient:
    """A `Reranker` for the rerank API (`POST /v1/rerank`, the Jina/Cohere shape),
    as served by the llama.cpp server with `--rerank`.

    - Sends `{"model", "query", "documents"}` and never `top_n`: every score is
      needed, and llama.cpp does not validate `top_n` (CVE-2026-52132).
    - Accepts only a JSON object whose `results` name every document index once,
      each with a finite `relevance_score`; anything else is `invalid_response`.
    - `tokens_in` is `usage.prompt_tokens`, else `usage.total_tokens`, else a
      quarter of the characters sent, as the embeddings client estimates.
    """

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str | None = None,
        timeout: float = 30.0,
        provider: str = "llama-cpp",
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

    async def rerank(self, query: str, documents: list[str]) -> RerankResult:
        if not documents:
            return RerankResult([], 0, self._model, self._provider, 0.0)
        span = _start_model_span("rerank", self._provider, self._model)
        t0 = time.perf_counter()
        try:
            with trace.use_span(span, end_on_exit=False):
                resp = await self._client.post(
                    f"{self._base}/v1/rerank",
                    json={"model": self._model, "query": query, "documents": documents},
                )
                resp.raise_for_status()
                try:
                    body = resp.json()
                except ValueError as exc:
                    raise RerankResponseError("rerank response is not JSON") from exc
            scores, usage_tokens = parse_rerank_response(body, len(documents))
            tokens_in = usage_tokens or max(1, (len(query) + sum(map(len, documents))) // 4)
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
        return RerankResult(scores, tokens_in, self._model, self._provider, cost)

    async def close(self) -> None:
        await self._client.aclose()
