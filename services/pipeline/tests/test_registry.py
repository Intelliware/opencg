"""The provider registry, the protocols, and the pipeline's readiness report."""

from __future__ import annotations

import contextlib
import inspect
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest
from opencg_pipeline import app as app_module
from opencg_pipeline import registry
from opencg_pipeline.openai_compatible import OpenAICompatibleChat, OpenAICompatibleEmbeddings
from opencg_pipeline.providers import (
    ChatProvider,
    EmbeddingProvider,
    OllamaChat,
    OllamaEmbeddings,
    ProviderResponseError,
    RerankApiClient,
    Reranker,
    RerankResponseError,
    provider_error_code,
)
from opencg_pipeline.storage import schema
from opencg_shared.config import ADAPTER_CAPABILITIES, load_config

SHIPPED = Path(__file__).resolve().parents[3] / "opencg.yaml"
KEY = "<API_KEY>"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    import os

    for key in list(os.environ):
        if key.startswith(("OPENCG__PROVIDERS__", "OPENCG__OLLAMA__", "OPENCG__RETRIEVAL__")):
            monkeypatch.delenv(key)
    registry.reset()
    yield
    registry.reset()


async def _closed(client):
    await client.close()
    return client


# --- protocols -------------------------------------------------------------------


def _members(protocol) -> dict[str, inspect.Signature | None]:
    out = {}
    for name, value in vars(protocol).items():
        if name in ("model", "provider"):
            out[name] = None
        elif inspect.iscoroutinefunction(value):
            out[name] = inspect.signature(value)
    return out


@pytest.mark.parametrize(
    ("protocol", "classes"),
    [
        (EmbeddingProvider, [OllamaEmbeddings, OpenAICompatibleEmbeddings]),
        (ChatProvider, [OllamaChat, OpenAICompatibleChat]),
        (Reranker, [RerankApiClient]),
    ],
)
def test_clients_implement_their_protocol(protocol, classes):
    members = _members(protocol)
    assert {"model", "provider", "close"} <= set(members)
    for cls in classes:
        for name, signature in members.items():
            impl = getattr(cls, name)
            if signature is None:
                assert isinstance(impl, property), (cls, name)
            else:
                assert inspect.iscoroutinefunction(impl), (cls, name)
                assert inspect.signature(impl) == signature, (cls, name)


def test_every_invalid_response_counts_the_same():
    assert provider_error_code(ProviderResponseError("x")) == "invalid_response"
    assert provider_error_code(RerankResponseError("x")) == "invalid_response"
    assert issubclass(RerankResponseError, ProviderResponseError)


# --- the table -------------------------------------------------------------------


def test_registry_and_config_list_the_same_adapters():
    from_config = {(a, cap) for a, caps in ADAPTER_CAPABILITIES.items() for cap in caps}
    assert set(registry.CLIENTS) == from_config


# --- building --------------------------------------------------------------------


@pytest.mark.asyncio
async def test_default_config_builds_todays_clients(monkeypatch):
    monkeypatch.setenv("OPENCG__RETRIEVAL__RERANK__ENABLED", "true")
    cfg = load_config(SHIPPED)
    embeddings = await _closed(registry.build_embeddings(cfg))
    chat = await _closed(registry.build_chat(cfg.endpoint_for("chat")))
    reranker = await _closed(
        registry.build_reranker(cfg.endpoint_for("rerank"), cfg.retrieval.rerank)
    )
    assert type(embeddings) is OllamaEmbeddings
    assert (embeddings.provider, embeddings.model) == ("ollama", cfg.ollama.embedding_model)
    assert embeddings._base == cfg.ollama.base_url.rstrip("/")
    assert embeddings._client.timeout.read == 30.0
    assert type(chat) is OllamaChat
    assert (chat.provider, chat.model, chat._base) == (
        "ollama-cloud",
        "gemma4:31b",
        "https://ollama.com",
    )
    assert chat._client.timeout.read == 60.0
    assert type(reranker) is RerankApiClient
    assert (reranker.provider, reranker.model) == ("llama-cpp", "bge-reranker-v2-m3")
    assert reranker._client.timeout.read == cfg.retrieval.rerank.timeout_seconds


def test_no_reranker_while_rerank_is_off():
    cfg = load_config(SHIPPED)
    assert registry.build_reranker(cfg.endpoint_for("rerank"), cfg.retrieval.rerank) is None


@pytest.mark.asyncio
async def test_chat_moved_to_an_openai_compatible_server_by_configuration(monkeypatch):
    monkeypatch.setenv("OPENCG__PROVIDERS__CHAT__ADAPTER", "openai-compatible")
    monkeypatch.setenv("OPENCG__PROVIDERS__CHAT__PROVIDER", "vllm")
    monkeypatch.setenv("OPENCG__PROVIDERS__CHAT__BASE_URL", "http://vllm:8000/v1")
    monkeypatch.setenv("OPENCG__PROVIDERS__CHAT__MODEL", "qwen3-8b")
    monkeypatch.setenv("OPENCG__PROVIDERS__CHAT__API_KEY", KEY)
    chat = await _closed(registry.build_chat(load_config(SHIPPED).endpoint_for("chat")))
    assert type(chat) is OpenAICompatibleChat
    assert (chat.provider, chat.model, chat._base) == ("vllm", "qwen3-8b", "http://vllm:8000/v1")
    assert chat._client.headers["authorization"] == f"Bearer {KEY}"


@pytest.mark.asyncio
async def test_self_contained_embeddings_endpoint(monkeypatch):
    monkeypatch.setenv("OPENCG__PROVIDERS__EMBEDDINGS__ADAPTER", "openai-compatible")
    monkeypatch.setenv("OPENCG__PROVIDERS__EMBEDDINGS__BASE_URL", "http://ollama:11434/v1")
    embeddings = await _closed(registry.build_embeddings(load_config(SHIPPED)))
    assert type(embeddings) is OpenAICompatibleEmbeddings
    assert (embeddings.provider, embeddings.model, embeddings._base) == (
        "ollama",
        "nomic-embed-text",
        "http://ollama:11434/v1",
    )


# --- the intent client ------------------------------------------------------------


@pytest.mark.asyncio
async def test_intent_client_is_a_local_ollama_chat(monkeypatch):
    monkeypatch.setenv("OPENCG__RETRIEVAL__INTENT__ENABLED", "true")
    monkeypatch.setenv("OPENCG__PROVIDERS__INTENT__BASE_URL", "http://ollama:11434")
    monkeypatch.setenv("OPENCG__PROVIDERS__INTENT__MODEL", "gemma3:4b")
    client = await _closed(app_module.build_intent_for(load_config(SHIPPED)))
    assert type(client) is OllamaChat
    assert (client.provider, client.model, client._base) == (
        "ollama",
        "gemma3:4b",
        "http://ollama:11434",
    )


@pytest.mark.asyncio
async def test_intent_client_on_an_openai_compatible_server(monkeypatch):
    monkeypatch.setenv("OPENCG__RETRIEVAL__INTENT__ENABLED", "true")
    monkeypatch.setenv("OPENCG__PROVIDERS__INTENT__ADAPTER", "openai-compatible")
    monkeypatch.setenv("OPENCG__PROVIDERS__INTENT__PROVIDER", "vllm")
    monkeypatch.setenv("OPENCG__PROVIDERS__INTENT__BASE_URL", "http://vllm:8000/v1")
    monkeypatch.setenv("OPENCG__PROVIDERS__INTENT__MODEL", "qwen3-8b")
    client = await _closed(app_module.build_intent_for(load_config(SHIPPED)))
    assert type(client) is OpenAICompatibleChat
    assert (client.provider, client.model, client._base) == (
        "vllm",
        "qwen3-8b",
        "http://vllm:8000/v1",
    )


def test_classifier_on_without_an_endpoint_refuses_to_start_even_with_chat_set(monkeypatch):
    monkeypatch.setenv("OPENCG__RETRIEVAL__INTENT__ENABLED", "true")
    cfg = load_config(SHIPPED)
    assert cfg.endpoint_for("chat") is not None  # the chat endpoint must not stand in
    with pytest.raises(RuntimeError, match="providers.intent"):
        app_module.build_intent_for(cfg)


def test_no_intent_client_while_the_classifier_is_off(monkeypatch):
    monkeypatch.setenv("OPENCG__PROVIDERS__INTENT__BASE_URL", "http://ollama:11434")
    monkeypatch.setenv("OPENCG__PROVIDERS__INTENT__MODEL", "gemma3:4b")
    assert app_module.build_intent_for(load_config(SHIPPED)) is None


@pytest.mark.asyncio
async def test_intent_logs_its_own_line_even_with_the_chat_model(monkeypatch, caplog):
    monkeypatch.setenv("OPENCG__RETRIEVAL__INTENT__ENABLED", "true")
    monkeypatch.setenv("OPENCG__PROVIDERS__INTENT__PROVIDER", "ollama-cloud")
    monkeypatch.setenv("OPENCG__PROVIDERS__INTENT__BASE_URL", "https://ollama.com")
    monkeypatch.setenv("OPENCG__PROVIDERS__INTENT__MODEL", "gemma4:31b")
    monkeypatch.setenv("OPENCG__PROVIDERS__INTENT__API_KEY", KEY)
    cfg = load_config(SHIPPED)
    with caplog.at_level(logging.INFO, logger="opencg_pipeline.registry"):
        await _closed(registry.build_chat(cfg.endpoint_for("chat")))
        await _closed(app_module.build_intent_for(cfg))
    lines = [r.getMessage() for r in caplog.records if r.name == "opencg_pipeline.registry"]
    assert lines == [
        "chat: ollama-cloud:gemma4:31b (adapter ollama)",
        "intent: ollama-cloud:gemma4:31b (adapter ollama)",
    ]
    assert all(KEY not in line for line in lines)


# --- the log line ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_log_line_names_the_pair_once_and_never_the_secret(monkeypatch, caplog):
    monkeypatch.setenv("OPENCG__PROVIDERS__CHAT__API_KEY", KEY)
    cfg = load_config(SHIPPED)
    with caplog.at_level(logging.INFO, logger="opencg_pipeline.registry"):
        await _closed(registry.build_chat(cfg.endpoint_for("chat")))
        await _closed(registry.build_chat(cfg.endpoint_for("chat")))
    lines = [r.getMessage() for r in caplog.records if r.name == "opencg_pipeline.registry"]
    assert lines == ["chat: ollama-cloud:gemma4:31b (adapter ollama)"]
    assert KEY not in lines[0] and "https://" not in lines[0]


@pytest.mark.asyncio
async def test_a_different_model_logs_again(monkeypatch, caplog):
    with caplog.at_level(logging.INFO, logger="opencg_pipeline.registry"):
        await _closed(registry.build_chat(load_config(SHIPPED).endpoint_for("chat")))
        monkeypatch.setenv("OPENCG__PROVIDERS__CHAT__MODEL", "kimi-k2")
        await _closed(registry.build_chat(load_config(SHIPPED).endpoint_for("chat")))
    lines = [r.getMessage() for r in caplog.records if r.name == "opencg_pipeline.registry"]
    assert len(lines) == 2 and "ollama-cloud:kimi-k2" in lines[1]


# --- pipeline /readyz --------------------------------------------------------------


class _Conn:
    async def execute(self, sql: str):
        return None


class _Pool:
    def acquire(self):
        @contextlib.asynccontextmanager
        async def _cm():
            yield _Conn()

        return _cm()


async def _ready(monkeypatch, cfg) -> dict:
    async def no_missing(conn):
        return {}

    async def opa_ready():
        return True

    async def collections():
        return []

    monkeypatch.setattr(schema, "missing_schema", no_missing)
    embeddings = registry.build_embeddings(cfg)
    monkeypatch.setattr(
        app_module.app,
        "state",
        SimpleNamespace(
            cfg=cfg,
            catalog=SimpleNamespace(_require_pool=lambda: _Pool()),
            opa=SimpleNamespace(ready=opa_ready),
            vector=SimpleNamespace(_client=SimpleNamespace(get_collections=collections)),
            embeddings=embeddings,
        ),
    )
    try:
        return await app_module.readyz()
    finally:
        await embeddings.close()


@pytest.mark.asyncio
async def test_readyz_reports_the_default_embeddings_client(monkeypatch):
    body = await _ready(monkeypatch, load_config(SHIPPED))
    assert (body["embedding_model"], body["embedding_provider"], body["embedding_adapter"]) == (
        "nomic-embed-text",
        "ollama",
        "ollama",
    )


@pytest.mark.asyncio
async def test_readyz_reports_a_self_contained_embeddings_client(monkeypatch):
    monkeypatch.setenv("OPENCG__OLLAMA__EMBEDDING_MODEL", "some-other-model")
    monkeypatch.setenv("OPENCG__PROVIDERS__EMBEDDINGS__ADAPTER", "openai-compatible")
    monkeypatch.setenv("OPENCG__PROVIDERS__EMBEDDINGS__BASE_URL", "http://ollama:11434/v1")
    monkeypatch.setenv("OPENCG__PROVIDERS__EMBEDDINGS__API_KEY", KEY)
    body = await _ready(monkeypatch, load_config(SHIPPED))
    assert (body["embedding_model"], body["embedding_provider"], body["embedding_adapter"]) == (
        "nomic-embed-text",
        "ollama",
        "openai-compatible",
    )
    text = repr(body)
    assert "http://" not in text and KEY not in text


@pytest.mark.asyncio
async def test_intent_client_timeout_outlasts_the_classifier_timeout(monkeypatch):
    monkeypatch.setenv("OPENCG__RETRIEVAL__INTENT__ENABLED", "true")
    monkeypatch.setenv("OPENCG__RETRIEVAL__INTENT__TIMEOUT_SECONDS", "90")
    monkeypatch.setenv("OPENCG__PROVIDERS__INTENT__BASE_URL", "http://ollama:11434")
    monkeypatch.setenv("OPENCG__PROVIDERS__INTENT__MODEL", "gemma3:4b")
    client = await _closed(app_module.build_intent_for(load_config(SHIPPED)))
    assert client._client.timeout.read >= 90
