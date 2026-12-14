"""The optional reranker service and the pipeline's switches in docker-compose.yml."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

COMPOSE = Path(__file__).resolve().parents[3] / "infra" / "compose" / "docker-compose.yml"


def _services() -> dict:
    return yaml.safe_load(COMPOSE.read_text())["services"]


def test_reranker_is_only_in_the_rerank_profile_with_no_ports():
    reranker = _services()["reranker"]
    assert reranker["profiles"] == ["rerank"]
    assert "ports" not in reranker
    assert "dev" not in reranker["profiles"]


def test_reranker_pins_its_image_and_model_revision():
    reranker = _services()["reranker"]
    assert re.fullmatch(r"ghcr\.io/ggml-org/llama\.cpp:server-b\d+", reranker["image"])
    command = reranker["command"]
    url = command[command.index("--model-url") + 1]
    assert re.search(r"/resolve/[0-9a-f]{40}/", url), url
    assert "--rerank" in command
    assert "top_n" not in " ".join(command)
    alias = command[command.index("--alias") + 1]
    shipped = yaml.safe_load((COMPOSE.parents[2] / "opencg.yaml").read_text())
    assert alias == shipped["providers"]["rerank"]["model"]


def test_no_dev_service_depends_on_the_reranker():
    for name, service in _services().items():
        assert "reranker" not in (service.get("depends_on") or {}), name


def test_pipeline_names_both_switches_without_a_default():
    environment = _services()["pipeline"]["environment"]
    for key in ("OPENCG__RETRIEVAL__RERANK__ENABLED", "OPENCG__RETRIEVAL__COMPRESSION__ENABLED"):
        assert key in environment
        # A value here, even a ${...:-false} default, would override opencg.yaml.
        assert environment[key] is None
