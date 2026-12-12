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
    assert repo_cfg.embeddings == openCGConfig().embeddings


# --- configured sources (add-connector-framework, design D2 and D3) ----------


def _sources(tmp_path, monkeypatch, sources):
    import yaml

    path = tmp_path / "opencg.yaml"
    path.write_text(yaml.safe_dump({"ingestion": {"sources": sources}}))
    monkeypatch.setenv("OPENCG_CONFIG", str(path))
    return load_config()


def _git(**overrides):
    return {
        "name": "handbook",
        "connector": "git",
        "options": {"repo_url": "https://example.com/handbook.git"},
        **overrides,
    }


def test_source_defaults(tmp_path, monkeypatch):
    cfg = _sources(tmp_path, monkeypatch, [_git(schedule={"every_minutes": 60})])
    (source,) = cfg.ingestion.sources
    assert source.classification == "internal"
    assert source.classification_map == {}
    assert source.force_text is False
    assert source.schedule.every_minutes == 60
    assert (source.retry.max_attempts, source.retry.initial_backoff_seconds) == (3, 60)
    assert source.retry.max_backoff_seconds == 3600
    assert cfg.ingestion.scheduler.enabled is True


def test_no_sources_by_default():
    from opencg_shared.config import openCGConfig

    assert openCGConfig().ingestion.sources == []


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"name": "Hand Book"}, "source 'Hand Book': name"),
        ({"classification": "Top Secret"}, "source 'handbook': classification"),
        ({"classification_map": {"hr": "secret"}}, "source 'handbook': classification_map.hr"),
        ({"schedule": {"every_minutes": 1}}, "source 'handbook': schedule.every_minutes"),
        ({"retry": {"max_attempts": 0}}, "source 'handbook': retry.max_attempts"),
        ({"retry": {"max_attempts": 11}}, "source 'handbook': retry.max_attempts"),
        ({"retry": {"initial_backoff_seconds": 0}}, "retry.initial_backoff_seconds"),
        (
            {"retry": {"initial_backoff_seconds": 600, "max_backoff_seconds": 60}},
            "source 'handbook': retry.max_backoff_seconds",
        ),
        ({"secrets": {"api_key": "<API_KEY>"}}, "source 'handbook': secrets.api_key"),
        ({"secrets": {"api_key": {"env": "A", "file": "/b"}}}, "exactly one of `env` or `file`"),
        ({"secrets": {"api_key": {}}}, "exactly one of `env` or `file`"),
    ],
)
def test_source_settings_are_checked_at_load(tmp_path, monkeypatch, overrides, message):
    with pytest.raises(ValidationError, match=re.escape(message)):
        _sources(tmp_path, monkeypatch, [_git(**overrides)])


def test_duplicate_source_names_are_rejected(tmp_path, monkeypatch):
    with pytest.raises(ValidationError, match="source 'handbook': name: used by more than one"):
        _sources(tmp_path, monkeypatch, [_git(), _git()])


def test_secret_references_load(tmp_path, monkeypatch):
    cfg = _sources(
        tmp_path,
        monkeypatch,
        [_git(secrets={"token": {"env": "OPENCG_SOURCE_TEST_KEY"}, "key": {"file": "/run/k"}})],
    )
    secrets = cfg.ingestion.sources[0].secrets
    assert secrets["token"].env == "OPENCG_SOURCE_TEST_KEY"
    assert secrets["key"].file == "/run/k"


def test_scheduler_can_be_disabled_from_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENCG_CONFIG", str(tmp_path / "missing.yaml"))
    monkeypatch.setenv("OPENCG__INGESTION__SCHEDULER__ENABLED", "false")
    assert load_config().ingestion.scheduler.enabled is False


def test_repo_config_has_no_sources():
    from pathlib import Path

    repo_cfg = load_config(Path(__file__).resolve().parents[3] / "opencg.yaml")
    assert repo_cfg.ingestion.sources == []
    assert repo_cfg.ingestion.scheduler.enabled is True


def test_secret_refs_can_be_built_in_code_and_blank_ones_fail():
    from opencg_shared.config import IngestionSourceCfg, SecretRef

    source = IngestionSourceCfg(
        name="f", connector="fixture", secrets={"api_key": SecretRef(env="OPENCG_SOURCE_TEST_KEY")}
    )
    assert source.secrets["api_key"].env == "OPENCG_SOURCE_TEST_KEY"
    with pytest.raises(ValidationError):
        IngestionSourceCfg(name="f", connector="fixture", secrets={"api_key": {"env": ""}})


def test_a_source_name_with_a_trailing_newline_is_rejected():
    from opencg_shared.config import IngestionSourceCfg

    with pytest.raises(ValidationError, match="name"):
        IngestionSourceCfg(name="handbook\n", connector="git")
