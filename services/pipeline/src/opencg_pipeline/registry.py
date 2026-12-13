"""The provider registry: builds each model client from its resolved endpoint.

An endpoint's `adapter` (or the capability's default) picks the client class;
its `provider:model` pair is what metrics, prices and spans are keyed on.
Config loading has already refused an adapter that can't serve the capability
(`opencg_shared.config.ADAPTER_CAPABILITIES`), and a test keeps that table and
`CLIENTS` in step. Adding an adapter is one client module, one row here and
one entry there.
"""

from __future__ import annotations

import logging
import threading

from opencg_shared import openCGConfig
from opencg_shared.config import ProviderEndpoint, RetrievalRerankCfg

from opencg_pipeline.openai_compatible import OpenAICompatibleChat, OpenAICompatibleEmbeddings
from opencg_pipeline.providers import (
    ChatProvider,
    EmbeddingProvider,
    OllamaChat,
    OllamaEmbeddings,
    RerankApiClient,
    Reranker,
)

log = logging.getLogger(__name__)

CLIENTS: dict[tuple[str, str], type] = {
    ("ollama", "embeddings"): OllamaEmbeddings,
    ("ollama", "chat"): OllamaChat,
    ("openai-compatible", "embeddings"): OpenAICompatibleEmbeddings,
    ("openai-compatible", "chat"): OpenAICompatibleChat,
    ("ollama", "intent"): OllamaChat,
    ("openai-compatible", "intent"): OpenAICompatibleChat,
    ("rerank-api", "rerank"): RerankApiClient,
}

# The timeouts each call site used before the registry, in seconds.
_TIMEOUTS = {"embeddings": 30.0, "chat": 60.0, "intent": 60.0}

_lock = threading.Lock()
_logged: set[tuple[str, str, str, str]] = set()


def reset() -> None:
    """Forget which clients were logged (tests)."""
    with _lock:
        _logged.clear()


def _build(capability: str, endpoint: ProviderEndpoint, timeout: float):
    adapter = endpoint.adapter
    assert adapter is not None  # resolved by openCGConfig.endpoint_for
    client_class = CLIENTS[(adapter, capability)]
    key = (capability, adapter, endpoint.provider, endpoint.model)
    with _lock:
        first = key not in _logged
        _logged.add(key)
    if first:
        log.info("%s: %s:%s (adapter %s)", capability, endpoint.provider, endpoint.model, adapter)
    return client_class(
        base_url=endpoint.base_url,
        model=endpoint.model,
        api_key=endpoint.api_key,
        provider=endpoint.provider,
        timeout=timeout,
    )


def build_embeddings(cfg: openCGConfig) -> EmbeddingProvider:
    return _build("embeddings", cfg.embeddings_endpoint(), _TIMEOUTS["embeddings"])


# The caller resolves the chat and rerank endpoints, so check-service-env counts
# their settings (and keys) against that caller's service, not every importer.
def build_chat(endpoint: ProviderEndpoint | None) -> ChatProvider | None:
    """The chat client for its resolved endpoint, or None when `providers.chat` is unset."""
    if endpoint is None:
        return None
    return _build("chat", endpoint, _TIMEOUTS["chat"])


def build_intent(
    endpoint: ProviderEndpoint | None, timeout_seconds: float = 0.0
) -> ChatProvider | None:
    """The intent classifier's chat client, or None when `providers.intent` is unset.

    Built under its own capability so its start-up log line appears even when it
    names the same model as `providers.chat`. It never falls back to the chat endpoint.
    The HTTP timeout stays above the classifier's own `timeout_seconds`, so the stage's
    `asyncio.wait_for` is what ends a slow call.
    """
    if endpoint is None:
        return None
    return _build("intent", endpoint, max(_TIMEOUTS["intent"], timeout_seconds + 1.0))


def build_reranker(
    endpoint: ProviderEndpoint | None, rerank: RetrievalRerankCfg
) -> Reranker | None:
    """The reranker for its resolved endpoint, or None unless rerank is enabled and set."""
    if not rerank.enabled or endpoint is None:
        return None
    return _build("rerank", endpoint, rerank.timeout_seconds)
