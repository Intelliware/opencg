from __future__ import annotations

from datetime import datetime

import pytest
from click.testing import CliRunner
from opencg_ingestion import cli
from opencg_ingestion.reextract import (
    ReextractSummary,
    current_extractor_version,
    version_is_current_or_newer,
)


def test_version_filter_skips_current_and_newer():
    current = current_extractor_version("gemma3:4b")
    assert version_is_current_or_newer(current, current)
    assert version_is_current_or_newer("text-extractor/v2/other-model", current)
    assert not version_is_current_or_newer("text-extractor/v0/old", current)
    assert not version_is_current_or_newer(None, current)


def test_reextract_cli_passes_filters_and_prints_summary(monkeypatch):
    captured = {}

    def fake_run(cfg, *, source, since):
        captured["source"] = source
        captured["since"] = since
        return ReextractSummary(succeeded=4, failed=1, skipped=2)

    monkeypatch.setattr(cli, "reextract_sync", fake_run)
    result = CliRunner().invoke(
        cli.main,
        ["re-extract", "--source", "git", "--since", "2026-06-01"],
    )

    assert result.exit_code == 0
    assert captured == {
        "source": "git",
        "since": datetime(2026, 6, 1),
    }
    assert "succeeded=4 failed=1 skipped=2" in result.output


class _ReextractCatalog:
    def __init__(self, dsn: str) -> None:
        return None

    async def connect(self) -> None:
        return None

    async def close(self) -> None:
        return None


@pytest.mark.asyncio
async def test_reextract_builds_chat_through_the_registry(monkeypatch):
    """With chat on an OpenAI-compatible endpoint, re-extraction uses that client,
    versions the evidence with its model, and closes it."""
    import os
    from pathlib import Path

    from opencg_ingestion import reextract
    from opencg_pipeline.openai_compatible import OpenAICompatibleChat
    from opencg_shared.config import load_config

    for key in list(os.environ):
        if key.startswith("OPENCG__PROVIDERS__"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("OPENCG__PROVIDERS__CHAT__ADAPTER", "openai-compatible")
    monkeypatch.setenv("OPENCG__PROVIDERS__CHAT__PROVIDER", "vllm")
    monkeypatch.setenv("OPENCG__PROVIDERS__CHAT__BASE_URL", "http://vllm:8000/v1")
    monkeypatch.setenv("OPENCG__PROVIDERS__CHAT__MODEL", "qwen3-8b")
    cfg = load_config(Path(__file__).resolve().parents[3] / "opencg.yaml")

    seen: dict = {}

    async def chunks(catalog, **kwargs):
        return [{"entity_id": "c1", "body": "text", "extractor_version": None}]

    async def vocab(catalog, tenant):
        return ["depends_on"]

    async def extract(**kwargs):
        seen["chat"] = kwargs["chat"]
        return object(), None

    async def write(**kwargs):
        seen["version"] = kwargs["extractor_version"]

    monkeypatch.setattr(reextract, "CatalogStore", _ReextractCatalog)
    monkeypatch.setattr(reextract, "_list_chunks", chunks)
    monkeypatch.setattr(reextract, "load_vocabulary", vocab)
    monkeypatch.setattr(reextract, "extract_for_chunk", extract)
    monkeypatch.setattr(reextract, "write_text_graph", write)

    summary = await reextract.reextract_chunks(cfg)

    assert summary == ReextractSummary(succeeded=1)
    chat = seen["chat"]
    assert type(chat) is OpenAICompatibleChat
    assert (chat.provider, chat.model) == ("vllm", "qwen3-8b")
    assert seen["version"] == current_extractor_version("qwen3-8b")
    assert chat._client.is_closed


@pytest.mark.asyncio
async def test_reextract_does_nothing_with_extraction_off(monkeypatch):
    from opencg_ingestion import reextract
    from opencg_shared import openCGConfig

    def refuse(cfg):
        raise AssertionError("no chat client should be built")

    monkeypatch.setattr(reextract, "build_chat", refuse)
    cfg = openCGConfig()
    cfg.providers.extraction.enabled = False
    assert await reextract.reextract_chunks(cfg) == ReextractSummary()
