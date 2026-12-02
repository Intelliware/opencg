"""Answering-model setup: clients, context windows and provenance (design D3, D4).

- Opus: the context window comes from the Models API (a metadata call, not a
  generation); `context_window` in bench/config.yaml overrides it, and the run
  records which was used.
- gemma4:31b: `/api/show` is always called. `num_ctx` is the configured value or
  the reported context length, and is always sent as an integer; with neither, the
  run refuses to start. The reported digest goes on every turn and in the manifest.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from opencg_bench.providers import AnthropicClient, ModelClient, OllamaClient, ShowInfo, ollama_show


class ModelSetupError(RuntimeError):
    pass


@dataclass
class ModelSetup:
    clients: dict[str, ModelClient] = field(default_factory=dict)
    model_ids: dict[str, str] = field(default_factory=dict)  # for pricing
    windows: dict[str, int] = field(default_factory=dict)
    window_sources: dict[str, str] = field(default_factory=dict)
    digests: dict[str, str | None] = field(default_factory=dict)


def check_keys(cfg: dict, model_keys: list[str], keys: dict[str, str]) -> None:
    """Fail early, with a clear message, when a selected model has no API key."""
    for key in model_keys:
        provider = cfg["models"][key]["provider"]
        if provider == "anthropic" and not keys.get("ANTHROPIC_API_KEY"):
            raise ModelSetupError("ANTHROPIC_API_KEY is not set")
        if provider == "ollama-cloud" and not ollama_key(keys):
            raise ModelSetupError("no Ollama Cloud key: set OPENCG__PROVIDERS__CHAT__API_KEY")


def ollama_key(keys: dict[str, str]) -> str | None:
    return keys.get("OPENCG__PROVIDERS__CHAT__API_KEY") or keys.get("OPENCG__OLLAMA__API_KEY")


async def setup_models(
    cfg: dict,
    model_keys: list[str],
    keys: dict[str, str],
    http: httpx.AsyncClient,
    anthropic_factory: Callable[[str], Any],
    show: Callable[..., Awaitable[ShowInfo]] = ollama_show,
) -> ModelSetup:
    check_keys(cfg, model_keys, keys)
    out = ModelSetup()
    for key in model_keys:
        m = cfg["models"][key]
        out.model_ids[key] = m["model"]
        if m["provider"] == "anthropic":
            sdk = anthropic_factory(keys["ANTHROPIC_API_KEY"])
            info = await sdk.models.retrieve(m["model"])
            reported = getattr(info, "max_input_tokens", None)
            if m.get("context_window"):
                out.windows[key] = int(m["context_window"])
                out.window_sources[key] = f"config override (Models API reports {reported})"
            elif reported:
                out.windows[key] = int(reported)
                out.window_sources[key] = "Models API"
            else:
                raise ModelSetupError(
                    f"the Models API gives no context window for {m['model']}; "
                    "set context_window in bench/config.yaml"
                )
            out.clients[key] = AnthropicClient(sdk, m["model"], m["effort"], int(m["max_tokens"]))
            out.digests[key] = None
        else:
            api_key = ollama_key(keys)
            try:
                info = await show(http, m["base_url"], api_key, m["model"])
            except httpx.HTTPStatusError as exc:
                raise ModelSetupError(
                    f"Ollama Cloud refused /api/show for {m['model']} "
                    f"(HTTP {exc.response.status_code}); check the key"
                ) from exc
            num_ctx = m.get("num_ctx") or info.context_window
            if not num_ctx:
                raise ModelSetupError(
                    f"/api/show gives no context length for {m['model']}; "
                    "set num_ctx in bench/config.yaml"
                )
            out.windows[key] = int(num_ctx)
            out.window_sources[key] = "config num_ctx" if m.get("num_ctx") else "/api/show"
            out.digests[key] = info.digest
            out.clients[key] = OllamaClient(
                http, m["base_url"], api_key, m["model"], int(num_ctx), digest=info.digest
            )
    return out
