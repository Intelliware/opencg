from __future__ import annotations

import re

import pytest
from opencg_shared.config import load_config
from pydantic import ValidationError


def test_load_default_when_no_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENCG_CONFIG", raising=False)
    cfg = load_config()
    assert cfg.tenant == "default"
    assert cfg.identity.principal == "local-dev"


def test_yaml_overrides_default(tmp_path, monkeypatch):
    cfg_file = tmp_path / "opencg.yaml"
    cfg_file.write_text("tenant: acme\nidentity:\n  principal: alice\n  roles: [admin]\n")
    cfg = load_config(cfg_file)
    assert cfg.tenant == "acme"
    assert cfg.identity.principal == "alice"
    assert cfg.identity.roles == ["admin"]


def test_env_overrides_yaml(tmp_path, monkeypatch):
    cfg_file = tmp_path / "opencg.yaml"
    cfg_file.write_text("tenant: acme\n")
    monkeypatch.setenv("OPENCG__TENANT", "globex")
    monkeypatch.setenv("OPENCG__IDENTITY__PRINCIPAL", "bob")
    monkeypatch.setenv("OPENCG__IDENTITY__ROLES", "admin,auditor")
    cfg = load_config(cfg_file)
    assert cfg.tenant == "globex"
    assert cfg.identity.principal == "bob"
    assert cfg.identity.roles == ["admin", "auditor"]


def test_legacy_ollama_populates_provider_defaults(tmp_path, monkeypatch):
    cfg_file = tmp_path / "opencg.yaml"
    cfg_file.write_text(
        "ollama:\n"
        "  base_url: http://local-ollama:11434\n"
        "  embedding_model: qwen3-embedding\n"
        "  api_key: legacy-embedding-key\n"
    )
    cfg = load_config(cfg_file)
    assert cfg.providers.embeddings is not None
    assert cfg.providers.embeddings.base_url == "http://local-ollama:11434"
    assert cfg.providers.embeddings.model == "qwen3-embedding"
    assert cfg.providers.embeddings.api_key == "legacy-embedding-key"
    assert cfg.providers.chat is None


def test_missing_chat_block_logs_one_startup_warning(tmp_path, caplog):
    cfg_file = tmp_path / "opencg.yaml"
    cfg_file.write_text("ollama:\n  base_url: http://local-ollama:11434\n")
    cfg = load_config(cfg_file)
    import logging

    with caplog.at_level(logging.WARNING):
        cfg.warn_if_chat_unset(logging.getLogger("test"))
    assert [r.getMessage() for r in caplog.records if "providers.chat" in r.getMessage()]


def test_chat_provider_env_overrides(tmp_path, monkeypatch):
    cfg_file = tmp_path / "opencg.yaml"
    cfg_file.write_text(
        "providers:\n"
        "  chat:\n"
        "    provider: ollama\n"
        "    base_url: https://ollama.com\n"
        "    model: gemma3:4b\n"
    )
    monkeypatch.setenv("OPENCG__PROVIDERS__CHAT__MODEL", "kimi-k2")
    monkeypatch.setenv("OPENCG__PROVIDERS__CHAT__API_KEY", "cloud-key")
    cfg = load_config(cfg_file)
    assert cfg.providers.chat is not None
    assert cfg.providers.chat.model == "kimi-k2"
    assert cfg.providers.chat.api_key == "cloud-key"


def test_retrieval_basics_and_profile_defaults(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENCG_CONFIG", raising=False)
    cfg = load_config()
    basics = cfg.retrieval.basics
    assert all(
        [
            basics.lexical_chunks_only,
            basics.english_fts,
            basics.query_prefix,
            basics.document_profile,
            basics.entitle_backfill,
        ]
    )
    assert cfg.retrieval.entitle_overfetch == 3
    assert cfg.embeddings.profile.name == "nomic-v1"
    assert cfg.embeddings.profile.query_prefix == "search_query: "
    assert cfg.embeddings.profile.document_prefix == "search_document: "


def test_retrieval_switches_and_profile_env_overrides(tmp_path, monkeypatch):
    cfg_file = tmp_path / "opencg.yaml"
    cfg_file.write_text("tenant: acme\n")
    monkeypatch.setenv("OPENCG__RETRIEVAL__BASICS__ENGLISH_FTS", "false")
    monkeypatch.setenv("OPENCG__RETRIEVAL__ENTITLE_OVERFETCH", "5")
    monkeypatch.setenv("OPENCG__EMBEDDINGS__PROFILE__NAME", "plain")
    cfg = load_config(cfg_file)
    assert cfg.retrieval.basics.english_fts is False
    assert cfg.retrieval.basics.lexical_chunks_only is True
    assert cfg.retrieval.entitle_overfetch == 5
    assert cfg.embeddings.profile.name == "plain"


@pytest.mark.parametrize(
    ("template", "message"),
    [
        ("{title}\n{section}\n\n{text}", "unknown fields ['section']"),
        ("{title}\n{}", "unknown fields ['']"),
        ("{title}\n{heading_path}", "must contain {text}"),
        ("{title\n{text}", "not a valid template"),
        ("{title}\n{text:{missing}}", "fields ['text'] have a conversion or format spec"),
        ("{text!x}", "fields ['text'] have a conversion or format spec"),
        ("{text!r}", "fields ['text'] have a conversion or format spec"),
        ("{text:d}", "fields ['text'] have a conversion or format spec"),
        ("{title:.0}\n{text}", "fields ['title'] have a conversion or format spec"),
    ],
)
def test_document_template_fields_are_checked_at_load(tmp_path, monkeypatch, template, message):
    cfg_file = tmp_path / "opencg.yaml"
    cfg_file.write_text("tenant: acme\n")
    monkeypatch.setenv("OPENCG__EMBEDDINGS__PROFILE__DOCUMENT_TEMPLATE", template)
    with pytest.raises(ValidationError, match=re.escape(message)):
        load_config(cfg_file)


def test_document_fingerprint_follows_the_prefix_and_template():
    from opencg_shared.config import EmbeddingProfileCfg

    base = EmbeddingProfileCfg()
    assert base.document_fingerprint == EmbeddingProfileCfg().document_fingerprint
    assert len(base.document_fingerprint) == 12
    assert EmbeddingProfileCfg(document_template="{text}").document_fingerprint != (
        base.document_fingerprint
    )
    assert EmbeddingProfileCfg(document_prefix="doc: ").document_fingerprint != (
        base.document_fingerprint
    )
    # The query prefix and the name don't change what was embedded for documents.
    assert EmbeddingProfileCfg(name="x", query_prefix="q: ").document_fingerprint == (
        base.document_fingerprint
    )


def test_repo_config_matches_the_defaults():
    from pathlib import Path

    from opencg_shared.config import openCGConfig

    repo_cfg = load_config(Path(__file__).resolve().parents[3] / "opencg.yaml")
    assert repo_cfg.retrieval.basics == openCGConfig().retrieval.basics
    assert repo_cfg.retrieval.coverage == openCGConfig().retrieval.coverage
    assert repo_cfg.embeddings == openCGConfig().embeddings


def test_coverage_defaults_off(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENCG_CONFIG", raising=False)
    coverage = load_config().retrieval.coverage
    assert coverage.enabled is False
    assert (coverage.min_term_coverage, coverage.min_dense_score, coverage.max_terms) == (
        0.5,
        0.5,
        32,
    )


def test_coverage_env_overrides(tmp_path, monkeypatch):
    cfg_file = tmp_path / "opencg.yaml"
    cfg_file.write_text("tenant: acme\n")
    monkeypatch.setenv("OPENCG__RETRIEVAL__COVERAGE__ENABLED", "true")
    monkeypatch.setenv("OPENCG__RETRIEVAL__COVERAGE__MIN_TERM_COVERAGE", "0.6")
    monkeypatch.setenv("OPENCG__RETRIEVAL__COVERAGE__MIN_DENSE_SCORE", "0.45")
    monkeypatch.setenv("OPENCG__RETRIEVAL__COVERAGE__MAX_TERMS", "16")
    coverage = load_config(cfg_file).retrieval.coverage
    assert coverage.enabled is True
    assert (coverage.min_term_coverage, coverage.min_dense_score, coverage.max_terms) == (
        0.6,
        0.45,
        16,
    )


@pytest.mark.parametrize("value", ["", "null", "None", " NULL "])
def test_coverage_dense_test_off_from_the_environment(tmp_path, monkeypatch, value):
    cfg_file = tmp_path / "opencg.yaml"
    cfg_file.write_text("tenant: acme\n")
    monkeypatch.setenv("OPENCG__RETRIEVAL__COVERAGE__MIN_DENSE_SCORE", value)
    assert load_config(cfg_file).retrieval.coverage.min_dense_score is None


def test_coverage_dense_test_off_from_yaml(tmp_path):
    cfg_file = tmp_path / "opencg.yaml"
    cfg_file.write_text("retrieval:\n  coverage:\n    min_dense_score: null\n")
    assert load_config(cfg_file).retrieval.coverage.min_dense_score is None


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("MIN_TERM_COVERAGE", "1.5"),
        ("MIN_TERM_COVERAGE", "-0.1"),
        ("MIN_DENSE_SCORE", "1.01"),
        ("MIN_DENSE_SCORE", "-2"),
        ("MIN_DENSE_SCORE", "off"),
        ("MAX_TERMS", "0"),
        ("MAX_TERMS", "65"),
    ],
)
def test_coverage_bounds(tmp_path, monkeypatch, key, value):
    cfg_file = tmp_path / "opencg.yaml"
    cfg_file.write_text("tenant: acme\n")
    monkeypatch.setenv(f"OPENCG__RETRIEVAL__COVERAGE__{key}", value)
    with pytest.raises(ValidationError):
        load_config(cfg_file)
