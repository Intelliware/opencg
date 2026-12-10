from __future__ import annotations

import httpx
import pytest
import respx
from fakes import ollama_body
from opencg_bench.models import ModelSetupError, check_keys, ollama_key, setup_models
from opencg_bench.providers import OllamaClient
from opencg_bench.settings import load_config

CFG = load_config()
KEYS = {"ANTHROPIC_API_KEY": "a-key", "OPENCG__PROVIDERS__CHAT__API_KEY": "o-key"}


class FakeModels:
    def __init__(self, max_input_tokens):
        self.max_input_tokens = max_input_tokens
        self.asked: list[str] = []

    async def retrieve(self, model_id):
        self.asked.append(model_id)

        class Info:
            pass

        info = Info()
        info.max_input_tokens = self.max_input_tokens
        return info


class FakeSdk:
    def __init__(self, window):
        self.models = FakeModels(window)
        self.messages = None


OLLAMA = "https://ollama.com"
SHOW = f"{OLLAMA}/api/show"


def show_body(ctx=131072, digest="sha256:abc"):
    info = {"gemma4.context_length": ctx} if ctx else {}
    return {"model_info": info, "digest": digest, "details": {}}


@respx.mock
async def test_windows_from_the_models_api_and_api_show() -> None:
    respx.post(SHOW).respond(200, json=show_body())
    sdk = FakeSdk(1_000_000)
    async with httpx.AsyncClient() as http:
        setup = await setup_models(CFG, ["opus", "gemma"], KEYS, http, lambda k: sdk)
    assert setup.windows == {"opus": 1_000_000, "gemma": 131072}
    assert setup.window_sources == {"opus": "Models API", "gemma": "/api/show"}
    assert sdk.models.asked == ["claude-opus-5-5"]
    assert setup.digests["gemma"] == "sha256:abc"
    assert setup.clients["gemma"].num_ctx == 131072  # always an integer num_ctx


@respx.mock
async def test_config_override_is_recorded() -> None:
    respx.post(SHOW).respond(200, json=show_body())
    cfg = {
        **CFG,
        "models": {**CFG["models"], "opus": {**CFG["models"]["opus"], "context_window": 500_000}},
    }
    async with httpx.AsyncClient() as http:
        setup = await setup_models(cfg, ["opus"], KEYS, http, lambda k: FakeSdk(1_000_000))
    assert setup.windows["opus"] == 500_000
    assert setup.window_sources["opus"].startswith("config override (Models API reports 1000000")


@respx.mock
async def test_no_context_length_and_no_num_ctx_refuses_to_start() -> None:
    respx.post(SHOW).respond(200, json=show_body(ctx=None))
    async with httpx.AsyncClient() as http:
        with pytest.raises(ModelSetupError, match="set num_ctx"):
            await setup_models(CFG, ["gemma"], KEYS, http, lambda k: None)


@respx.mock
async def test_refused_ollama_key_is_a_clear_error() -> None:
    respx.post(SHOW).respond(401, json={"error": "unauthorized"})
    async with httpx.AsyncClient() as http:
        with pytest.raises(ModelSetupError, match="HTTP 401"):
            await setup_models(CFG, ["gemma"], KEYS, http, lambda k: None)


def test_missing_keys_fail_early() -> None:
    with pytest.raises(ModelSetupError, match="ANTHROPIC_API_KEY"):
        check_keys(CFG, ["opus"], {})
    with pytest.raises(ModelSetupError, match="Ollama Cloud key"):
        check_keys(CFG, ["gemma"], {"ANTHROPIC_API_KEY": "x"})


def test_the_chat_key_goes_only_to_the_chat_endpoint() -> None:
    chat = "OPENCG__PROVIDERS__CHAT__API_KEY"
    cloud = "OPENCG__OLLAMA__API_KEY"
    base = "OPENCG__PROVIDERS__CHAT__BASE_URL"
    # opencg.yaml's chat endpoint is Ollama Cloud, bench/config.yaml's too
    assert ollama_key({chat: "c"}, "https://ollama.com") == "c"
    assert ollama_key({chat: "c", base: "https://ollama.com/"}, "https://ollama.com:443") == "c"
    # the chat key belongs to another endpoint: never sent to ollama.com
    assert ollama_key({chat: "c", base: "https://chat.example"}, "https://ollama.com") is None
    assert ollama_key({chat: "c", base: "https://chat.example", cloud: "o"}, OLLAMA) == "o"
    # neither key goes to a host that is neither its own nor over HTTPS
    assert ollama_key({chat: "c", cloud: "o"}, "https://elsewhere.example") is None
    assert ollama_key({chat: "c", base: "http://ollama.com"}, "http://ollama.com") is None
    with pytest.raises(ModelSetupError, match="goes only to"):
        check_keys(CFG, ["gemma"], {chat: "c", base: "https://chat.example"})


@respx.mock
async def test_a_mismatched_chat_key_is_never_sent() -> None:
    route = respx.post(SHOW).respond(200, json=show_body())
    keys = {
        "OPENCG__PROVIDERS__CHAT__API_KEY": "c",
        "OPENCG__PROVIDERS__CHAT__BASE_URL": "https://x",
    }
    async with httpx.AsyncClient() as http:
        with pytest.raises(ModelSetupError):
            await setup_models(CFG, ["gemma"], keys, http, lambda k: None)
    assert not route.called


@respx.mock
async def test_every_gemma_turn_carries_the_digest() -> None:
    respx.post("https://ollama.test/api/chat").respond(200, json=ollama_body("ollama_answer"))
    async with httpx.AsyncClient() as http:
        client = OllamaClient(
            http, "https://ollama.test", "k", "gemma4:31b", 8192, digest="sha256:abc"
        )
        turn = await client.turn(["i"], [client.user_message("q")], [], True)
    assert turn.digest == "sha256:abc"
    assert client.settings()["digest"] == "sha256:abc"
