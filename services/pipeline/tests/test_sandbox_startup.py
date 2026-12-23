"""Building the sandbox's model catalogue at start-up (add-answer-sandbox 3.2, 3.3, 4.1;
add-chat-model-selection 3.1)."""

from __future__ import annotations

import httpx
import pytest
from opencg_pipeline.providers import OllamaChat
from opencg_pipeline.sandbox import models as models_module
from opencg_pipeline.sandbox.models import build_catalogue
from opencg_shared import load_config, openCGConfig
from opencg_shared.config import ChatModelEntry, ProviderEndpoint


def _cfg(**chat) -> openCGConfig:
    cfg = openCGConfig()
    cfg.providers.chat = ProviderEndpoint(**chat) if chat else None
    return cfg


def _caps(monkeypatch, caps):
    async def read(self):
        return caps

    monkeypatch.setattr(OllamaChat, "read_capabilities", read)


@pytest.mark.asyncio
async def test_no_entry_without_a_provider_or_a_cloud_key():
    assert (await build_catalogue(_cfg())).entries == []
    cloud = _cfg(provider="ollama-cloud", base_url="https://ollama.com", model="gemma4:31b")
    assert (await build_catalogue(cloud)).entries == []


@pytest.mark.asyncio
async def test_no_chat_models_builds_the_implicit_default(monkeypatch):
    _caps(monkeypatch, {"tools"})
    cfg = _cfg(provider="ollama", base_url="http://ollama:11434", model="qwen3:14b")
    catalogue = await build_catalogue(cfg)
    (entry,) = catalogue.entries
    assert (entry.id, entry.config.default, entry.label, entry.config.adapter) == (
        "default",
        True,
        "qwen3:14b",
        "ollama",
    )
    assert entry.available
    await catalogue.close()


@pytest.mark.asyncio
async def test_explicit_entries_keep_order_and_an_unconfigured_one_is_listed(monkeypatch):
    _caps(monkeypatch, {"tools"})
    cfg = openCGConfig()
    cfg.providers.chat_models = {
        "local": ChatModelEntry(base_url="http://ollama:11434", model="m", default=True),
        "cloud": ChatModelEntry(provider="ollama-cloud", base_url="https://ollama.com", model="g"),
    }
    catalogue = await build_catalogue(cfg)
    assert [(e.id, e.available, e.unavailable_reason) for e in catalogue.entries] == [
        ("local", True, None),
        ("cloud", False, "not_configured"),
    ]
    await catalogue.close()


@pytest.mark.asyncio
async def test_disabled_sandbox_builds_no_client():
    cfg = _cfg(base_url="http://ollama:11434", model="m")
    cfg.sandbox.enabled = False
    assert (await build_catalogue(cfg)).entries == []


@pytest.mark.asyncio
async def test_non_ollama_adapter_is_listed_unavailable_and_its_client_closed(monkeypatch):
    closed = []

    class Other:
        async def close(self):
            closed.append(True)

    monkeypatch.setattr(models_module, "build_chat", lambda _endpoint: Other())
    cfg = _cfg(adapter="openai-compatible", base_url="http://x:1/v1", model="m")
    (entry,) = (await build_catalogue(cfg)).entries
    assert (entry.available, entry.unavailable_reason, entry.chat) == (
        False,
        "no_tool_calling",
        None,
    )
    assert closed == [True]


@pytest.mark.asyncio
async def test_thinking_follows_the_models_capabilities(monkeypatch):
    for caps, expected in (({"tools", "thinking"}, True), ({"tools"}, False)):
        _caps(monkeypatch, caps)
        catalogue = await build_catalogue(_cfg(base_url="http://ollama:11434", model="m"))
        (entry,) = catalogue.entries
        assert entry.available and entry.think is expected and entry.tools is True
        await catalogue.close()


@pytest.mark.asyncio
async def test_a_read_without_tools_marks_the_model_unavailable(monkeypatch):
    _caps(monkeypatch, {"thinking"})
    (entry,) = (await build_catalogue(_cfg(base_url="http://ollama:11434", model="m"))).entries
    assert (entry.available, entry.unavailable_reason, entry.tools) == (
        False,
        "no_tool_calling",
        False,
    )


@pytest.mark.asyncio
async def test_failed_capability_read_stays_available_without_thinking(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    real_init = OllamaChat.__init__

    def init(self, **kwargs):
        real_init(self, **kwargs)
        self._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(OllamaChat, "__init__", init)
    catalogue = await build_catalogue(_cfg(base_url="http://ollama:11434", model="m"))
    (entry,) = catalogue.entries
    assert entry.available and entry.think is False and entry.tools is None
    await catalogue.close()


def test_sandbox_config_defaults_and_env_overrides(monkeypatch, tmp_path):
    defaults = openCGConfig().sandbox
    assert (
        defaults.enabled,
        defaults.turns_per_hour,
        defaults.max_tool_calls,
        defaults.max_history_turns,
        defaults.max_question_chars,
    ) == (True, 30, 4, 6, 2000)
    monkeypatch.setenv("OPENCG__SANDBOX__TURNS_PER_HOUR", "5")
    monkeypatch.setenv("OPENCG__SANDBOX__ENABLED", "false")
    cfg = load_config(tmp_path / "missing.yaml")
    assert cfg.sandbox.turns_per_hour == 5 and cfg.sandbox.enabled is False
