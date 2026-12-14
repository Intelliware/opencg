"""Building the sandbox's chat client at start-up (add-answer-sandbox tasks 3.2, 3.3, 4.1)."""

from __future__ import annotations

import httpx
import pytest
from opencg_pipeline import app as app_module
from opencg_pipeline.providers import OllamaChat
from opencg_shared import load_config, openCGConfig
from opencg_shared.config import ProviderEndpoint


def _cfg(**chat) -> openCGConfig:
    cfg = openCGConfig()
    cfg.providers.chat = ProviderEndpoint(**chat) if chat else None
    return cfg


@pytest.mark.asyncio
async def test_no_chat_client_without_a_provider_or_a_cloud_key():
    assert await app_module.build_sandbox_chat(_cfg()) == (None, False)
    cloud = _cfg(provider="ollama-cloud", base_url="https://ollama.com", model="gemma4:31b")
    assert await app_module.build_sandbox_chat(cloud) == (None, False)


@pytest.mark.asyncio
async def test_disabled_sandbox_builds_no_client():
    cfg = _cfg(base_url="http://ollama:11434", model="m")
    cfg.sandbox.enabled = False
    assert await app_module.build_sandbox_chat(cfg) == (None, False)


@pytest.mark.asyncio
async def test_non_ollama_adapter_builds_no_client_and_closes_it(monkeypatch):
    closed = []

    class Other:
        async def close(self):
            closed.append(True)

    monkeypatch.setattr(app_module, "build_chat", lambda _endpoint: Other())
    cfg = _cfg(adapter="openai-compatible", base_url="http://x:1/v1", model="m")
    assert await app_module.build_sandbox_chat(cfg) == (None, False)
    assert closed == [True]


@pytest.mark.asyncio
async def test_thinking_follows_the_models_capabilities(monkeypatch):
    for caps, expected in (({"tools", "thinking"}, True), (set(), False)):

        async def fake_caps(self, _caps=caps):
            return _caps

        monkeypatch.setattr(OllamaChat, "capabilities", fake_caps)
        chat, think = await app_module.build_sandbox_chat(
            _cfg(base_url="http://ollama:11434", model="m")
        )
        assert isinstance(chat, OllamaChat) and think is expected
        await chat.close()


@pytest.mark.asyncio
async def test_failed_capability_read_starts_without_thinking(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    real_init = OllamaChat.__init__

    def init(self, **kwargs):
        real_init(self, **kwargs)
        self._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(OllamaChat, "__init__", init)
    chat, think = await app_module.build_sandbox_chat(
        _cfg(base_url="http://ollama:11434", model="m")
    )
    assert chat is not None and think is False
    await chat.close()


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
