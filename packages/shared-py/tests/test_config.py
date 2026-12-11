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
    assert cfg.providers.chat is not None
    assert cfg.providers.chat.base_url == "http://local-ollama:11434"
    assert cfg.providers.chat.model == "gemma3:4b"
    assert cfg.providers.chat.api_key is None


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


# --- graph.document_links (add-document-links, design D11) ---------------------


def test_document_links_defaults(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENCG_CONFIG", raising=False)
    links = load_config().graph.document_links
    assert links.enabled is True
    assert links.markdown_links is True
    assert links.front_matter_keys == {"refers_to": "refers_to", "related": "related_to"}


def test_document_links_env_overrides(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCG__GRAPH__DOCUMENT_LINKS__ENABLED", "false")
    monkeypatch.setenv("OPENCG__GRAPH__DOCUMENT_LINKS__MARKDOWN_LINKS", "false")
    links = load_config(tmp_path / "absent.yaml").graph.document_links
    assert links.enabled is False
    assert links.markdown_links is False


def test_document_links_extra_key_from_yaml(tmp_path):
    cfg_file = tmp_path / "opencg.yaml"
    cfg_file.write_text(
        "graph:\n  document_links:\n    front_matter_keys:\n"
        "      refers_to: refers_to\n      policies: refers_to\n"
    )
    keys = load_config(cfg_file).graph.document_links.front_matter_keys
    assert keys == {"refers_to": "refers_to", "policies": "refers_to"}


@pytest.mark.parametrize("key", ["id", "title", "supersedes", "superseded_by"])
def test_document_links_reserved_keys_refused(tmp_path, key):
    cfg_file = tmp_path / "opencg.yaml"
    cfg_file.write_text(
        f"graph:\n  document_links:\n    front_matter_keys:\n      {key}: refers_to\n"
    )
    with pytest.raises(ValidationError, match=re.escape(repr(key))):
        load_config(cfg_file)


@pytest.mark.parametrize("link_type", ["links_to", "supersedes", "depends_on"])
def test_document_links_bad_type_refused(tmp_path, link_type):
    cfg_file = tmp_path / "opencg.yaml"
    cfg_file.write_text(
        f"graph:\n  document_links:\n    front_matter_keys:\n      see_also: {link_type}\n"
    )
    with pytest.raises(ValidationError, match="see_also"):
        load_config(cfg_file)


def test_checked_in_config_declares_document_links():
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    links = load_config(root / "opencg.yaml").graph.document_links
    assert links.front_matter_keys == {"refers_to": "refers_to", "related": "related_to"}
