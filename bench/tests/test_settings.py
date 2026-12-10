from __future__ import annotations

from pathlib import Path

import pytest
from opencg_bench import settings


def test_read_env_prefers_environment_then_dotenv(tmp_path: Path, monkeypatch) -> None:
    env = tmp_path / ".env"
    env.write_text(
        "# comment\nOPENCG__MCP__HOST_PORT=9191\nOPENCG__QDRANT__HOST_PORT='7333'\n"
        "OPENCG__MCP__HOST_PORT=9292\nUNRELATED_SECRET=do-not-read\n"
    )
    monkeypatch.setenv("OPENCG__QDRANT__HOST_PORT", "6400")
    got = settings.read_env(["OPENCG__MCP__HOST_PORT", "OPENCG__QDRANT__HOST_PORT"], env)
    assert got == {"OPENCG__MCP__HOST_PORT": "9292", "OPENCG__QDRANT__HOST_PORT": "6400"}
    assert "UNRELATED_SECRET" not in got


def test_endpoints_defaults_and_moved_ports(tmp_path: Path, monkeypatch) -> None:
    for key in settings.ENDPOINT_KEYS:
        monkeypatch.delenv(key, raising=False)
    empty = tmp_path / "none.env"
    ep = settings.endpoints(empty)
    assert ep.mcp_url == "http://localhost:8181/mcp"
    assert ep.qdrant_url == "http://localhost:6333"
    assert ep.ollama_url == "http://localhost:11435"
    assert ep.token_url == "http://localhost:8380/realms/opencg/protocol/openid-connect/token"
    moved = tmp_path / ".env"
    moved.write_text("OPENCG__MCP__HOST_PORT=9181\nOPENCG__OLLAMA__HOST_PORT=11500\n")
    ep = settings.endpoints(moved)
    assert ep.mcp_url == "http://localhost:9181/mcp"
    assert ep.ollama_url == "http://localhost:11500"


def test_config_reads_opencg_retrieval_defaults() -> None:
    cfg = settings.load_config()
    r = cfg["retrieval"]
    assert r["default_top_k"] == 20
    assert r["default_token_budget"] == 4000
    assert r["tokens_per_char"] == pytest.approx(0.25)
    assert r["embedding_model"] == "nomic-embed-text"
    assert cfg["call_limit"] == 6


def test_config_follows_opencgs_env_overrides(tmp_path: Path, monkeypatch) -> None:
    for name, _ in settings.RETRIEVAL_ENV.values():
        monkeypatch.delenv(name, raising=False)
    env = tmp_path / ".env"
    env.write_text("OPENCG__RETRIEVAL__DEFAULT_TOP_K=8\nOPENCG__OLLAMA__EMBEDDING_MODEL=other\n")
    monkeypatch.setenv("OPENCG__RETRIEVAL__DEFAULT_TOKEN_BUDGET", "2500")
    r = settings.load_config(dotenv=env)["retrieval"]
    assert r["default_top_k"] == 8 and r["default_token_budget"] == 2500
    assert r["embedding_model"] == "other"
    assert r["tokens_per_char"] == pytest.approx(0.25)  # opencg.yaml's, not overridden
    env.write_text("OPENCG__RETRIEVAL__DEFAULT_TOP_K=lots\n")
    with pytest.raises(ValueError, match="OPENCG__RETRIEVAL__DEFAULT_TOP_K"):
        settings.load_config(dotenv=env)


def test_read_env_accepts_export_lines(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("OPENCG__MCP__HOST_PORT", raising=False)
    env = tmp_path / ".env"
    env.write_text('export OPENCG__MCP__HOST_PORT="9393"\n')
    assert settings.read_env(["OPENCG__MCP__HOST_PORT"], env) == {"OPENCG__MCP__HOST_PORT": "9393"}
