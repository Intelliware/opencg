"""The sandbox's chat-model catalogue (add-chat-model-selection D1, D2, D4, D5, D7, D10).

Built once at start-up from `providers.chat_models` (or the implicit `default` entry
from `providers.chat`). `resolve_model` is the one check both `POST /sandbox/chat` and
`POST /sandbox/agent` call, so the tenant filter and the availability check cannot drift.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException
from opencg_shared import IdentityContext, pricing
from opencg_shared.config import (
    DEFAULT_ADAPTERS,
    IMPLICIT_CHAT_MODEL_ID,
    ChatModelEntry,
    ProviderEndpoint,
    openCGConfig,
)
from opencg_shared.types import SandboxModel

from opencg_pipeline.providers import OllamaChat
from opencg_pipeline.registry import build_chat

log = logging.getLogger(__name__)

__all__ = [
    "Catalogue",
    "CatalogueEntry",
    "build_catalogue",
    "chat_configured",
    "resolve_model",
    "serialise",
]

NOT_CONFIGURED = "not_configured"
NO_TOOL_CALLING = "no_tool_calling"


def chat_configured(endpoint: ProviderEndpoint | None) -> bool:
    """A chat endpoint with a model; an Ollama Cloud endpoint also needs its API key."""
    if endpoint is None or not endpoint.model or not endpoint.base_url:
        return False
    return endpoint.provider != "ollama-cloud" or bool(endpoint.api_key)


@dataclass
class CatalogueEntry:
    id: str
    config: ChatModelEntry
    chat: OllamaChat | None = None
    unavailable_reason: str | None = None
    # None when the capability read failed (unknown).
    tools: bool | None = None
    think: bool = False

    @property
    def available(self) -> bool:
        return self.unavailable_reason is None and self.chat is not None

    @property
    def label(self) -> str:
        return self.config.display_label()


@dataclass
class Catalogue:
    entries: list[CatalogueEntry]

    @classmethod
    def single(cls, chat: Any, *, think: bool = False, model_id: str = IMPLICIT_CHAT_MODEL_ID):
        """A one-entry catalogue around an existing client (for tests and fakes)."""
        config = ChatModelEntry(
            provider=chat.provider, base_url="http://fake", model=chat.model, default=True
        )
        return cls([CatalogueEntry(model_id, config, chat=chat, tools=True, think=think)])

    def for_tenant(self, tenant: str) -> list[CatalogueEntry]:
        """The entries the tenant may use: its default first, then the rest in order (D2)."""
        offered = [e for e in self.entries if e.config.offered_to(tenant)]
        default = self.default_for(tenant)
        return [default, *(e for e in offered if e is not default)] if default else []

    def default_for(self, tenant: str) -> CatalogueEntry | None:
        """The entry marked default that the tenant may use, else the first it may use (D2).

        "First" is catalogue order, which the loader makes deterministic: file order, then
        entries that exist only as environment variables, sorted by ID.
        """
        offered = [e for e in self.entries if e.config.offered_to(tenant)]
        return next((e for e in offered if e.config.default), offered[0] if offered else None)

    async def close(self) -> None:
        for entry in self.entries:
            if entry.chat is not None:
                await entry.chat.close()


async def _read(entry: CatalogueEntry) -> None:
    config = entry.config
    chat = build_chat(config)
    if config.capabilities is not None:
        caps: set[str] | None = {str(c) for c in config.capabilities}
    elif isinstance(chat, OllamaChat):
        caps = await chat.read_capabilities()
    else:
        caps = set()
    if not isinstance(chat, OllamaChat):
        # The tool loop is built on Ollama's /api/chat; other adapters can't serve it yet (D6).
        if chat is not None:
            await chat.close()
        entry.unavailable_reason = NO_TOOL_CALLING
        entry.tools = "tools" in (caps or set())
        entry.think = "thinking" in (caps or set())
        return
    entry.chat = chat
    if caps is None:
        # A failed read leaves the model available, tools unknown, no reasoning text (D5).
        return
    entry.tools = "tools" in caps
    entry.think = "thinking" in caps
    if not entry.tools:
        entry.unavailable_reason = NO_TOOL_CALLING


def _configured(cfg: openCGConfig) -> dict[str, ChatModelEntry]:
    """The catalogue's entries in configuration order (file order, then env-only by ID), adapters filled in.

    With `providers.chat_models` empty, one `default` entry built from `providers.chat`
    (none when that is unset); whether each is usable is checked by the caller (D1).
    """
    configured = cfg.providers.chat_models
    if not configured:
        chat = cfg.endpoint_for("chat")
        if chat is None:
            return {}
        return {IMPLICIT_CHAT_MODEL_ID: ChatModelEntry(**chat.model_dump(), default=True)}
    return {
        model_id: entry.model_copy(update={"adapter": entry.adapter or DEFAULT_ADAPTERS["chat"]})
        for model_id, entry in configured.items()
    }


async def build_catalogue(cfg: openCGConfig) -> Catalogue:
    """One client per entry, capabilities read concurrently; empty when the sandbox is off."""
    if not cfg.sandbox.enabled:
        log.info("answer sandbox unavailable: disabled")
        return Catalogue([])
    implicit = not cfg.providers.chat_models
    entries: list[CatalogueEntry] = []
    for model_id, config in _configured(cfg).items():
        if not chat_configured(config):
            if implicit:
                log.info("answer sandbox unavailable: no chat provider configured")
                continue
            log.info("chat model %s listed as unavailable: not configured", model_id)
            entries.append(CatalogueEntry(model_id, config, unavailable_reason=NOT_CONFIGURED))
            continue
        entries.append(CatalogueEntry(model_id, config))
    await asyncio.gather(*(_read(e) for e in entries if e.unavailable_reason is None))
    for e in entries:
        log.info(
            "chat model %s: %s:%s available=%s tenants=%s",
            e.id,
            e.config.provider,
            e.config.model,
            e.available,
            e.config.tenants if e.config.tenants is not None else "all",
        )
    return Catalogue(entries)


def serialise(entry: CatalogueEntry, default_id: str | None) -> SandboxModel:
    """The list route's item: never `base_url` or `api_key` (D7)."""
    config = entry.config
    return SandboxModel(
        id=entry.id,
        label=entry.label,
        provider=config.provider,
        model=config.model,
        default=entry.id == default_id,
        available=entry.available,
        unavailable_reason=entry.unavailable_reason,  # type: ignore[arg-type]
        tools=entry.tools,
        thinking=entry.think,
        priced=pricing.price_for(config.provider, config.model) is not None,
    )


def _refuse(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def resolve_model(state: Any, identity: IdentityContext, model_id: str | None) -> CatalogueEntry:
    """The entry that runs this request, or an HTTPException (D4, D10).

    No model offered to the tenant: 503 `sandbox_unavailable`. An unknown ID, one the
    tenant may not use, or an unavailable one: 422 `sandbox_model_unavailable`, with the
    same body for the first two so the refusal never reveals another tenant's models.
    Without an ID, the tenant default, which must itself be available.
    """
    catalogue: Catalogue | None = getattr(state, "sandbox_models", None)
    offered = catalogue.for_tenant(identity.tenant) if catalogue is not None else []
    if not state.cfg.sandbox.enabled or not offered:
        raise _refuse(
            503,
            "sandbox_unavailable",
            "The sandbox needs a chat provider: set providers.chat (and its API key for "
            "Ollama Cloud) and sandbox.enabled.",
        )
    assert catalogue is not None
    if model_id is None:
        chosen = catalogue.default_for(identity.tenant)
    else:
        chosen = next((e for e in offered if e.id == model_id), None)
    if chosen is None or not chosen.available:
        raise _refuse(
            422,
            "sandbox_model_unavailable",
            f"The model {model_id!r} is not available to you."
            if model_id is not None
            else "The default model is not available.",
        )
    return chosen
