from __future__ import annotations

import re
from pathlib import Path

import pytest
from opencg_shared.config import load_config, openCGConfig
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


def test_supersession_switch_default_and_env_override(tmp_path, monkeypatch):
    cfg_file = tmp_path / "opencg.yaml"
    cfg_file.write_text("tenant: acme\n")
    assert load_config(cfg_file).retrieval.supersession.enabled is True
    monkeypatch.setenv("OPENCG__RETRIEVAL__SUPERSESSION__ENABLED", "false")
    assert load_config(cfg_file).retrieval.supersession.enabled is False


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
    assert repo_cfg.retrieval.supersession == openCGConfig().retrieval.supersession
    assert repo_cfg.retrieval.coverage == openCGConfig().retrieval.coverage
    assert repo_cfg.routing == openCGConfig().routing
    assert repo_cfg.embeddings == openCGConfig().embeddings
    assert repo_cfg.retrieval.rerank == openCGConfig().retrieval.rerank
    assert repo_cfg.retrieval.compression == openCGConfig().retrieval.compression
    assert repo_cfg.ingestion.understanding == openCGConfig().ingestion.understanding


def test_ontology_defaults(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENCG_CONFIG", raising=False)
    onto = load_config().graph.ontology
    assert onto.induction_enabled is True
    assert (onto.min_new_concepts, onto.sample_chunks, onto.sample_tokens) == (20, 40, 8000)
    assert (onto.max_kinds_per_run, onto.kinds_per_chunk) == (15, 8)
    assert onto.kind_similarity == 0.85
    assert onto.grounding == "annotate"


def test_ontology_env_overrides(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENCG_CONFIG", raising=False)
    monkeypatch.setenv("OPENCG__GRAPH__ONTOLOGY__GROUNDING", "strict")
    monkeypatch.setenv("OPENCG__GRAPH__ONTOLOGY__MIN_NEW_CONCEPTS", "5")
    monkeypatch.setenv("OPENCG__GRAPH__ONTOLOGY__KIND_SIMILARITY", "0.9")
    monkeypatch.setenv("OPENCG__GRAPH__ONTOLOGY__INDUCTION_ENABLED", "false")
    onto = load_config().graph.ontology
    assert onto.grounding == "strict"
    assert onto.min_new_concepts == 5
    assert onto.kind_similarity == 0.9
    assert onto.induction_enabled is False


def test_ontology_rejects_unknown_grounding(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENCG_CONFIG", raising=False)
    monkeypatch.setenv("OPENCG__GRAPH__ONTOLOGY__GROUNDING", "loose")
    with pytest.raises(ValidationError):
        load_config()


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


def test_understanding_defaults(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENCG_CONFIG", raising=False)
    u = load_config().ingestion.understanding
    assert (u.enabled, u.max_input_tokens, u.timeout_seconds, u.max_words) == (
        True,
        6000,
        60.0,
        100,
    )


def test_understanding_env_overrides(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENCG__INGESTION__UNDERSTANDING__ENABLED", "false")
    monkeypatch.setenv("OPENCG__INGESTION__UNDERSTANDING__MAX_WORDS", "80")
    u = load_config().ingestion.understanding
    assert u.enabled is False
    assert u.max_words == 80


def test_understanding_max_words_is_capped_at_100(tmp_path):
    cfg_file = tmp_path / "opencg.yaml"
    cfg_file.write_text("ingestion:\n  understanding:\n    max_words: 150\n")
    with pytest.raises(ValidationError, match="max_words"):
        load_config(cfg_file)


def _clear_rerank_env(monkeypatch):
    import os

    for key in list(os.environ):
        if key.startswith(("OPENCG__RETRIEVAL__", "OPENCG__PROVIDERS__RERANK__")):
            monkeypatch.delenv(key)


def test_rerank_and_compression_default_off(tmp_path, monkeypatch):
    _clear_rerank_env(monkeypatch)
    cfg = load_config(tmp_path / "missing.yaml")
    assert cfg.retrieval.rerank.enabled is False
    assert cfg.retrieval.compression.enabled is False
    assert (
        cfg.retrieval.rerank.candidates,
        cfg.retrieval.rerank.max_chars,
        cfg.retrieval.rerank.timeout_seconds,
    ) == (20, 2000, 30.0)
    assert cfg.providers.rerank is None


def test_shipped_rerank_endpoint_and_price(monkeypatch):
    from pathlib import Path

    _clear_rerank_env(monkeypatch)
    cfg = load_config(Path(__file__).resolve().parents[3] / "opencg.yaml")
    rerank = cfg.providers.rerank
    assert rerank is not None
    assert (rerank.provider, rerank.base_url, rerank.model, rerank.api_key) == (
        "llama-cpp",
        "http://reranker:8080",
        "bge-reranker-v2-m3",
        None,
    )
    price = next(
        p
        for p in cfg.observability.pricing
        if (p.provider, p.model) == ("llama-cpp", "bge-reranker-v2-m3")
    )
    assert (price.input_usd_per_1k, price.output_usd_per_1k) == (0, 0)
    assert price.source and price.as_of


def test_rerank_env_overrides(monkeypatch):
    from pathlib import Path

    _clear_rerank_env(monkeypatch)
    monkeypatch.setenv("OPENCG__RETRIEVAL__RERANK__ENABLED", "true")
    monkeypatch.setenv("OPENCG__RETRIEVAL__RERANK__CANDIDATES", "30")
    monkeypatch.setenv("OPENCG__RETRIEVAL__COMPRESSION__ENABLED", "true")
    monkeypatch.setenv("OPENCG__PROVIDERS__RERANK__BASE_URL", "http://rerank.internal:8080")
    cfg = load_config(Path(__file__).resolve().parents[3] / "opencg.yaml")
    assert cfg.retrieval.rerank.enabled is True
    assert cfg.retrieval.rerank.candidates == 30
    assert cfg.retrieval.rerank.max_chars == 2000
    assert cfg.retrieval.rerank.timeout_seconds == 30.0
    assert cfg.retrieval.compression.enabled is True
    assert cfg.providers.rerank is not None
    assert cfg.providers.rerank.base_url == "http://rerank.internal:8080"


def test_rerank_enabled_without_an_endpoint_is_refused(tmp_path, monkeypatch):
    _clear_rerank_env(monkeypatch)
    monkeypatch.setenv("OPENCG__RETRIEVAL__RERANK__ENABLED", "true")
    with pytest.raises(ValidationError, match=re.escape("providers.rerank")):
        load_config(tmp_path / "missing.yaml")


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
        ("CANDIDATES", "0"),
        ("CANDIDATES", "201"),
        ("MAX_CHARS", "0"),
        ("TIMEOUT_SECONDS", "0"),
        ("TIMEOUT_SECONDS", "-1"),
    ],
)
def test_rerank_settings_out_of_range_are_refused(tmp_path, monkeypatch, key, value):
    _clear_rerank_env(monkeypatch)
    monkeypatch.setenv(f"OPENCG__RETRIEVAL__RERANK__{key}", value)
    with pytest.raises(ValidationError, match=key.lower()):
        load_config(tmp_path / "missing.yaml")


# --- provider adapters (add-provider-adapters) ----------------------------------

_SHIPPED = Path(__file__).resolve().parents[3] / "opencg.yaml"


def _clear_provider_env(monkeypatch):
    import os

    for key in list(os.environ):
        if key.startswith(("OPENCG__PROVIDERS__", "OPENCG__OLLAMA__")):
            monkeypatch.delenv(key)


def test_shipped_config_sets_no_adapter_and_resolves_as_before(monkeypatch):
    _clear_provider_env(monkeypatch)
    cfg = load_config(_SHIPPED)
    assert all(
        getattr(cfg.providers, cap).adapter is None for cap in ("embeddings", "chat", "rerank")
    )
    emb = cfg.endpoint_for("embeddings")
    assert (emb.adapter, emb.provider, emb.model) == ("ollama", "ollama", "nomic-embed-text")
    assert emb.base_url == cfg.ollama.base_url
    chat = cfg.endpoint_for("chat")
    assert (chat.adapter, chat.provider, chat.base_url, chat.model) == (
        "ollama",
        "ollama-cloud",
        "https://ollama.com",
        "gemma4:31b",
    )
    rerank = cfg.endpoint_for("rerank")
    assert (rerank.adapter, rerank.provider) == ("rerank-api", "llama-cpp")


def test_chat_adapter_env_override(tmp_path, monkeypatch):
    _clear_provider_env(monkeypatch)
    monkeypatch.setenv("OPENCG__PROVIDERS__CHAT__ADAPTER", "openai-compatible")
    monkeypatch.setenv("OPENCG__PROVIDERS__CHAT__PROVIDER", "vllm")
    monkeypatch.setenv("OPENCG__PROVIDERS__CHAT__BASE_URL", "http://vllm:8000/v1")
    monkeypatch.setenv("OPENCG__PROVIDERS__CHAT__MODEL", "qwen3-8b")
    chat = load_config(tmp_path / "missing.yaml").endpoint_for("chat")
    assert (chat.adapter, chat.provider, chat.base_url, chat.model) == (
        "openai-compatible",
        "vllm",
        "http://vllm:8000/v1",
        "qwen3-8b",
    )


@pytest.mark.parametrize("value", ["", "   "])
def test_blank_adapter_means_unset(monkeypatch, value):
    _clear_provider_env(monkeypatch)
    monkeypatch.setenv("OPENCG__PROVIDERS__CHAT__ADAPTER", value)
    cfg = load_config(_SHIPPED)
    assert cfg.providers.chat.adapter is None
    assert cfg.endpoint_for("chat").adapter == "ollama"


def test_adapter_that_cannot_serve_the_capability_is_refused(tmp_path, monkeypatch):
    _clear_provider_env(monkeypatch)
    f = tmp_path / "opencg.yaml"
    f.write_text(
        "providers:\n  rerank:\n    adapter: ollama\n    base_url: http://reranker:8080\n"
        "    model: m\n"
    )
    with pytest.raises(ValidationError) as err:
        load_config(f)
    message = str(err.value)
    assert "providers.rerank.adapter 'ollama'" in message
    assert "use one of: rerank-api" in message


def test_unknown_adapter_is_refused(monkeypatch):
    _clear_provider_env(monkeypatch)
    monkeypatch.setenv("OPENCG__PROVIDERS__CHAT__ADAPTER", "bedrock")
    with pytest.raises(ValidationError) as err:
        load_config(_SHIPPED)
    message = str(err.value)
    assert "providers.chat.adapter 'bedrock'" in message
    assert "use one of: ollama, openai-compatible" in message


def test_embeddings_without_adapter_keep_the_ollama_block(tmp_path, monkeypatch):
    _clear_provider_env(monkeypatch)
    monkeypatch.setenv("OPENCG__OLLAMA__BASE_URL", "http://ollama:11434")
    f = tmp_path / "opencg.yaml"
    f.write_text(
        "providers:\n  embeddings:\n    provider: ollama\n    base_url: http://other:11434\n"
        "    model: other-model\n"
    )
    emb = load_config(f).endpoint_for("embeddings")
    assert emb.base_url == "http://ollama:11434"
    assert emb.model == "nomic-embed-text"
    assert emb.adapter == "ollama"


def test_embeddings_with_adapter_are_self_contained(tmp_path, monkeypatch):
    _clear_provider_env(monkeypatch)
    monkeypatch.setenv("OPENCG__OLLAMA__API_KEY", "legacy-key")
    f = tmp_path / "opencg.yaml"
    f.write_text(
        "ollama:\n  base_url: http://ollama:11434\n  embedding_model: nomic-embed-text\n"
        "providers:\n  embeddings:\n    adapter: openai-compatible\n    provider: vllm\n"
        "    base_url: http://vllm:8000/v1\n    model: BAAI/bge-m3\n"
    )
    emb = load_config(f).embeddings_endpoint()
    assert (emb.adapter, emb.provider, emb.base_url, emb.model, emb.api_key) == (
        "openai-compatible",
        "vllm",
        "http://vllm:8000/v1",
        "BAAI/bge-m3",
        None,
    )


def test_cloud_label_rule_applies_with_an_adapter(tmp_path, monkeypatch):
    _clear_provider_env(monkeypatch)
    f = tmp_path / "opencg.yaml"
    f.write_text(
        "providers:\n  chat:\n    adapter: openai-compatible\n    provider: ollama\n"
        "    base_url: https://ollama.com/v1\n    model: gemma4:31b\n"
    )
    chat = load_config(f).endpoint_for("chat")
    assert (chat.provider, chat.adapter) == ("ollama-cloud", "openai-compatible")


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


# --- structured-data routing (add-structured-data-routing, design D2) ----------------

_HINT = {
    "retrieval": {"coverage": {"enabled": True}},
    "routing": {"structured": {"enabled": True, "name": "auto-ontology", "tool": "ask"}},
}


def _routing(**structured):
    from opencg_shared.config import openCGConfig

    data = {
        "retrieval": {"coverage": {"enabled": True}},
        "routing": {"structured": {**_HINT["routing"]["structured"], **structured}},
    }
    return openCGConfig.model_validate(data)


def test_routing_defaults_off(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENCG_CONFIG", raising=False)
    s = load_config().routing.structured
    assert s.enabled is False
    assert (s.mode, s.argument, s.levels) == ("hint", "question", ["none", "weak"])
    assert (s.timeout_seconds, s.max_result_chars) == (20.0, 8000)
    assert "how many" in s.cues and "mean" not in s.cues
    assert s.terms == []


def test_routing_env_overrides_and_lists(tmp_path, monkeypatch):
    cfg_file = tmp_path / "opencg.yaml"
    cfg_file.write_text("retrieval:\n  coverage:\n    enabled: true\n")
    for key, value in {
        "ENABLED": "true",
        "MODE": "forward",
        "NAME": "auto-ontology",
        "TOOL": "ask",
        "URL": "https://warehouse.example/mcp",
        "AUDIENCE": "auto-ontology",
        "TERMS": "deposit, branch",
        "LEVELS": "none,weak,partial",
        "CUES": "how many, total",
        "TIMEOUT_SECONDS": "5",
    }.items():
        monkeypatch.setenv(f"OPENCG__ROUTING__STRUCTURED__{key}", value)
    s = load_config(cfg_file).routing.structured
    assert (s.enabled, s.mode, s.url, s.audience) == (
        True,
        "forward",
        "https://warehouse.example/mcp",
        "auto-ontology",
    )
    assert s.terms == ["deposit", "branch"]
    assert s.levels == ["none", "weak", "partial"]
    assert s.cues == ["how many", "total"]
    assert s.timeout_seconds == 5.0


@pytest.mark.parametrize("value", ["inf", "Infinity", "nan"])
def test_routing_timeout_from_the_environment_must_be_finite(tmp_path, monkeypatch, value):
    cfg_file = tmp_path / "opencg.yaml"
    cfg_file.write_text("routing:\n  structured:\n    timeout_seconds: 5\n")
    monkeypatch.setenv("OPENCG__ROUTING__STRUCTURED__TIMEOUT_SECONDS", value)
    with pytest.raises(ValidationError):
        load_config(cfg_file)


def test_routing_strings_are_stripped():
    s = _routing(
        mode="forward", name=" auto-ontology ", url=" https://x/mcp ", audience="ao\n"
    ).routing.structured
    assert (s.name, s.url, s.audience) == ("auto-ontology", "https://x/mcp", "ao")


def test_routing_hint_mode_needs_no_url():
    s = _routing().routing.structured
    assert (s.enabled, s.mode, s.url) == (True, "hint", "")


@pytest.mark.parametrize(
    ("data", "named"),
    [
        ({"retrieval": {"coverage": {"enabled": False}}}, "retrieval.coverage.enabled"),
        ({"routing": {"structured": {"name": " "}}}, "routing.structured.name"),
        ({"routing": {"structured": {"tool": ""}}}, "routing.structured.tool"),
        ({"routing": {"structured": {"argument": ""}}}, "routing.structured.argument"),
        ({"routing": {"structured": {"levels": []}}}, "routing.structured.levels"),
        ({"routing": {"structured": {"levels": ["strong"]}}}, "routing.structured.levels"),
        (
            {"routing": {"structured": {"mode": "forward", "audience": "ao"}}},
            "routing.structured.url",
        ),
        (
            {
                "routing": {
                    "structured": {"mode": "forward", "url": "https:///mcp", "audience": "a"}
                }
            },
            "routing.structured.url",
        ),
        (
            {"routing": {"structured": {"mode": "forward", "url": "ftp://x/mcp", "audience": "a"}}},
            "routing.structured.url",
        ),
        (
            {
                "routing": {
                    "structured": {"mode": "forward", "url": "https://x:99999/mcp", "audience": "a"}
                }
            },
            "routing.structured.url",
        ),
        (
            {"routing": {"structured": {"mode": "forward", "url": "https://x/mcp"}}},
            "routing.structured.audience",
        ),
        # User information would replace the caller's token with Basic auth.
        (
            {
                "routing": {
                    "structured": {
                        "mode": "forward",
                        "url": "https://svc:<PASSWORD>@x/mcp",
                        "audience": "a",
                    }
                }
            },
            "routing.structured.url",
        ),
        (
            {
                "routing": {
                    "structured": {"mode": "forward", "url": "https://svc@x/mcp", "audience": "a"}
                }
            },
            "routing.structured.url",
        ),
    ],
)
def test_routing_refused_when_unsafe(data, named):
    from opencg_shared.config import openCGConfig

    merged = {
        "retrieval": {
            "coverage": {"enabled": True, **data.get("retrieval", {}).get("coverage", {})}
        },
        "routing": {
            "structured": {
                **_HINT["routing"]["structured"],
                **data.get("routing", {}).get("structured", {}),
            }
        },
    }
    with pytest.raises(ValidationError, match=re.escape(named)):
        openCGConfig.model_validate(merged)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("timeout_seconds", 0),
        ("timeout_seconds", -1),
        ("timeout_seconds", float("inf")),
        ("timeout_seconds", "inf"),  # as an environment override spells it
        ("timeout_seconds", "nan"),
        ("max_result_chars", 0),
    ],
)
def test_routing_bounds_hold_even_when_off(key, value):
    from opencg_shared.config import openCGConfig

    with pytest.raises(ValidationError):
        openCGConfig.model_validate({"routing": {"structured": {key: value}}})


def test_routing_off_ignores_incomplete_settings():
    from opencg_shared.config import openCGConfig

    cfg = openCGConfig.model_validate({"routing": {"structured": {"mode": "forward"}}})
    assert cfg.routing.structured.enabled is False


@pytest.mark.parametrize(
    "bad_url",
    [
        "https://warehouse.example/mcp\nfoo",
        "https://warehouse.example/mcp with spaces",
        "https://warehouse.example/mcp\x00",
    ],
)
def test_routing_rejects_control_chars_and_whitespace_in_url(bad_url):
    from opencg_shared.config import openCGConfig

    with pytest.raises(ValidationError):
        openCGConfig.model_validate(
            {
                **_HINT,
                "routing": {
                    "structured": {
                        **_HINT["routing"]["structured"],
                        "mode": "forward",
                        "url": bad_url,
                        "audience": "warehouse",
                    }
                },
            }
        )


# --- tenancy.tenants -------------------------------------------------------


def test_tenants_default_to_the_deployment_tenant():
    cfg = openCGConfig.model_validate({"tenant": "acme"})
    assert cfg.tenancy.tenants == ["acme"]


def test_tenants_accept_a_list_a_comma_string_and_a_single_value():
    base = {"tenant": "default"}
    listed = openCGConfig.model_validate({**base, "tenancy": {"tenants": ["default", "acme"]}})
    assert listed.tenancy.tenants == ["default", "acme"]
    comma = openCGConfig.model_validate({**base, "tenancy": {"tenants": "default, acme"}})
    assert comma.tenancy.tenants == ["default", "acme"]
    single = openCGConfig.model_validate({**base, "tenancy": {"tenants": "default"}})
    assert single.tenancy.tenants == ["default"]


def test_tenants_from_env_single_and_comma(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENCG__TENANCY__TENANTS", "default")
    assert load_config(tmp_path / "none.yaml").tenancy.tenants == ["default"]
    monkeypatch.setenv("OPENCG__TENANCY__TENANTS", "default,acme")
    assert load_config(tmp_path / "none.yaml").tenancy.tenants == ["default", "acme"]


@pytest.mark.parametrize("bad", ["Acme", "-acme", "a b", "a" * 64, "acme/x"])
def test_tenant_names_are_validated(bad):
    with pytest.raises(ValidationError):
        openCGConfig.model_validate({"tenancy": {"tenants": ["default", bad]}})


def test_deployment_tenant_must_be_listed():
    with pytest.raises(ValidationError, match="deployment tenant"):
        openCGConfig.model_validate({"tenant": "default", "tenancy": {"tenants": ["acme"]}})


def test_duplicate_tenants_refused():
    with pytest.raises(ValidationError):
        openCGConfig.model_validate({"tenancy": {"tenants": ["default", "default"]}})


def test_agent_sandbox_defaults_env_overrides_and_bounds(tmp_path, monkeypatch):
    cfg_file = tmp_path / "opencg.yaml"
    cfg_file.write_text("tenant: acme\n")
    sandbox = load_config(cfg_file).sandbox
    assert (sandbox.agent_runs_per_hour, sandbox.agent_max_tool_calls) == (10, 12)
    assert sandbox.max_agents == 20
    assert (sandbox.agent_max_seconds, sandbox.max_goal_chars, sandbox.max_input_chars) == (
        180,
        1000,
        20000,
    )
    monkeypatch.setenv("OPENCG__SANDBOX__AGENT_RUNS_PER_HOUR", "3")
    monkeypatch.setenv("OPENCG__SANDBOX__AGENT_MAX_TOOL_CALLS", "24")
    monkeypatch.setenv("OPENCG__SANDBOX__AGENT_MAX_SECONDS", "60")
    monkeypatch.setenv("OPENCG__SANDBOX__MAX_GOAL_CHARS", "200")
    monkeypatch.setenv("OPENCG__SANDBOX__MAX_INPUT_CHARS", "500")
    monkeypatch.setenv("OPENCG__SANDBOX__MAX_AGENTS", "5")
    sandbox = load_config(cfg_file).sandbox
    assert sandbox.max_agents == 5
    assert (sandbox.agent_runs_per_hour, sandbox.agent_max_tool_calls) == (3, 24)
    assert (sandbox.agent_max_seconds, sandbox.max_goal_chars, sandbox.max_input_chars) == (
        60,
        200,
        500,
    )
    monkeypatch.setenv("OPENCG__SANDBOX__AGENT_MAX_TOOL_CALLS", "25")
    with pytest.raises(ValidationError):
        load_config(cfg_file)


def test_run_retention_defaults_to_ninety_days(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENCG_CONFIG", str(tmp_path / "missing.yaml"))
    assert load_config().ingestion.runs.retention_days == 90


@pytest.mark.parametrize("days", ["0", "3651"])
def test_run_retention_out_of_range_names_the_field(monkeypatch, tmp_path, days):
    monkeypatch.setenv("OPENCG_CONFIG", str(tmp_path / "missing.yaml"))
    monkeypatch.setenv("OPENCG__INGESTION__RUNS__RETENTION_DAYS", days)
    with pytest.raises(ValidationError, match="retention_days"):
        load_config()


def _intent_cfg(tmp_path, body: str):
    cfg_file = tmp_path / "opencg.yaml"
    cfg_file.write_text(body)
    return load_config(cfg_file)


def test_intent_defaults_off_with_the_shipped_plan_table(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cfg = load_config()
    intent = cfg.retrieval.intent
    assert intent.enabled is False
    assert intent.timeout_seconds == 5 and intent.max_query_chars == 2000
    assert intent.rules == [] and intent.sources == {} and intent.source_boost == 1.5
    assert set(intent.plans) == {"lookup", "conceptual", "code", "relational", "general"}
    assert (intent.plans["lookup"].dense, intent.plans["lookup"].keyword) == (0.7, 1.3)
    assert intent.plans["relational"].graph_depth == 1
    assert cfg.providers.intent is None


def test_repo_config_intent_block_matches_the_defaults():
    repo_cfg = load_config(Path(__file__).resolve().parents[3] / "opencg.yaml")
    from opencg_shared.config import openCGConfig

    assert repo_cfg.retrieval.intent == openCGConfig().retrieval.intent


def test_intent_env_switch(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCG__RETRIEVAL__INTENT__ENABLED", "true")
    monkeypatch.setenv("OPENCG__RETRIEVAL__INTENT__TIMEOUT_SECONDS", "2")
    cfg = _intent_cfg(tmp_path, "tenant: acme\n")
    assert cfg.retrieval.intent.enabled is True
    assert cfg.retrieval.intent.timeout_seconds == 2


@pytest.mark.parametrize(
    "plans, needle",
    [
        ("  plans:\n    lookup: {dense: 1, keyword: 1}\n", "missing"),
        (
            "  plans:\n    lookup: {dense: 5, keyword: 1}\n    conceptual: {}\n    code: {}\n"
            "    relational: {}\n    general: {}\n",
            "dense",
        ),
        (
            "  plans:\n    lookup: {}\n    conceptual: {}\n    code: {dense: 0, keyword: 0}\n"
            "    relational: {}\n    general: {}\n",
            "can't both be 0",
        ),
        (
            "  plans:\n    lookup: {}\n    conceptual: {}\n    code: {}\n"
            "    relational: {graph_depth: 3}\n    general: {}\n",
            "graph_depth",
        ),
    ],
)
def test_invalid_plan_table_is_refused(tmp_path, plans, needle):
    with pytest.raises(ValidationError) as err:
        _intent_cfg(
            tmp_path,
            "retrieval:\n  intent:\n" + "".join("  " + ln + "\n" for ln in plans.splitlines()),
        )
    assert needle in str(err.value)
    if needle == "can't both be 0":
        assert "plans.code" in str(err.value)


def test_intent_rules_validate_at_load(tmp_path):
    cfg = _intent_cfg(
        tmp_path,
        "retrieval:\n  intent:\n    rules:\n      - {pattern: '::', intent: code}\n",
    )
    assert cfg.retrieval.intent.rules[0].intent == "code"
    with pytest.raises(ValidationError, match="invalid pattern"):
        _intent_cfg(
            tmp_path, "retrieval:\n  intent:\n    rules:\n      - {pattern: '([', intent: code}\n"
        )
    with pytest.raises(ValidationError, match="unknown intent"):
        _intent_cfg(
            tmp_path, "retrieval:\n  intent:\n    rules:\n      - {pattern: x, intent: data}\n"
        )


def test_intent_endpoint_defaults_to_ollama_and_validates(tmp_path):
    cfg = _intent_cfg(
        tmp_path,
        "providers:\n  intent: {provider: ollama, base_url: 'http://ollama:11434', model: 'gemma3:4b'}\n",
    )
    endpoint = cfg.endpoint_for("intent")
    assert endpoint.adapter == "ollama" and endpoint.model == "gemma3:4b"
    other = _intent_cfg(
        tmp_path,
        "providers:\n  intent: {provider: vllm, adapter: openai-compatible,"
        " base_url: 'http://vllm:8000/v1', model: qwen3-8b}\n",
    )
    assert other.endpoint_for("intent").adapter == "openai-compatible"
    assert _intent_cfg(tmp_path, "tenant: x\n").endpoint_for("intent") is None
    with pytest.raises(ValidationError) as err:
        _intent_cfg(
            tmp_path,
            "providers:\n  intent: {adapter: rerank-api, base_url: 'http://r', model: m}\n",
        )
    assert "intent" in str(err.value) and "ollama, openai-compatible" in str(err.value)


def test_usage_defaults_and_shipped_yaml(tmp_path, monkeypatch):
    from pathlib import Path

    for key in list(__import__("os").environ):
        if key.startswith(("OPENCG__USAGE__", "OPENCG__RETRIEVAL__")):
            monkeypatch.delenv(key)
    cfg = load_config(tmp_path / "missing.yaml")
    assert cfg.retrieval.usage_boost.enabled is False
    assert cfg.retrieval.usage_boost.weight == 0.2
    assert (cfg.usage.feedback.max_age_hours, cfg.usage.score.interval_minutes) == (168, 15)
    assert (cfg.usage.score.window_days, cfg.usage.score.min_raters) == (90, 3)
    shipped = load_config(Path(__file__).resolve().parents[3] / "opencg.yaml")
    assert shipped.usage == cfg.usage
    assert shipped.retrieval.usage_boost == cfg.retrieval.usage_boost


def test_usage_boost_weight_is_bounded(tmp_path):
    cfg_file = tmp_path / "opencg.yaml"
    cfg_file.write_text("retrieval:\n  usage_boost:\n    weight: 1.5\n")
    with pytest.raises(ValidationError, match="weight"):
        load_config(cfg_file)


# --- graph.communities (add-graph-communities, design D9) -----------------------


def test_graph_communities_defaults(monkeypatch):
    for key in list(__import__("os").environ):
        if key.startswith("OPENCG__GRAPH__COMMUNITIES"):
            monkeypatch.delenv(key)
    c = load_config().graph.communities
    assert (c.enabled, c.every_minutes, c.resolution, c.seed) == (True, 360, 1.0, 42)
    assert (c.min_size, c.max_members) == (3, 500)
    assert (c.traverse_community_cap, c.list_scan_communities) == (4, 20)
    assert c.summaries.enabled is False
    assert (c.summaries.max_per_run, c.summaries.max_members_in_prompt) == (50, 30)


def test_graph_communities_env_overrides(monkeypatch):
    monkeypatch.setenv("OPENCG__GRAPH__COMMUNITIES__EVERY_MINUTES", "0")
    monkeypatch.setenv("OPENCG__GRAPH__COMMUNITIES__SUMMARIES__ENABLED", "true")
    c = load_config().graph.communities
    assert c.every_minutes == 0
    assert c.summaries.enabled is True


# --- providers.chat_models (add-chat-model-selection) ---


_CATALOGUE = (
    "providers:\n"
    "  chat:\n"
    "    provider: ollama-cloud\n"
    "    base_url: https://ollama.com\n"
    "    model: gemma4:31b\n"
    "  chat_models:\n"
    "    gemma_cloud:\n"
    "      label: Gemma 4 31B (Ollama Cloud)\n"
    "      provider: ollama-cloud\n"
    "      base_url: https://ollama.com\n"
    "      model: gemma4:31b\n"
    "      default: true\n"
    "    qwen_local:\n"
    "      provider: ollama\n"
    "      base_url: http://ollama:11434\n"
    "      model: qwen3:14b\n"
    "      tenants: [default]\n"
)


def _catalogue(tmp_path, extra: str = "", body: str = _CATALOGUE):
    cfg_file = tmp_path / "opencg.yaml"
    cfg_file.write_text(body + extra)
    return load_config(cfg_file)


def test_chat_models_default_to_empty(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENCG_CONFIG", raising=False)
    assert load_config(tmp_path / "missing.yaml").providers.chat_models == {}


def test_chat_models_keep_configuration_order_and_label_resolution(tmp_path):
    entries = _catalogue(tmp_path).providers.chat_models
    assert list(entries) == ["gemma_cloud", "qwen_local"]
    assert entries["gemma_cloud"].display_label() == "Gemma 4 31B (Ollama Cloud)"
    assert entries["qwen_local"].display_label() == "qwen3:14b"
    assert entries["qwen_local"].offered_to("default")
    assert not entries["qwen_local"].offered_to("acme")
    assert entries["gemma_cloud"].offered_to("acme")


def test_chat_models_ollama_label_at_ollama_com_resolves_to_cloud(tmp_path):
    body = _CATALOGUE.replace(
        "provider: ollama-cloud\n      base_url", "provider: ollama\n      base_url"
    )
    assert _catalogue(tmp_path, body=body).providers.chat_models["gemma_cloud"].provider == (
        "ollama-cloud"
    )


def test_chat_model_key_from_the_environment_per_entry(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCG__PROVIDERS__CHAT_MODELS__GEMMA_CLOUD__API_KEY", "key-for-gemma")
    entries = _catalogue(tmp_path).providers.chat_models
    assert entries["gemma_cloud"].api_key == "key-for-gemma"
    assert entries["qwen_local"].api_key is None


@pytest.mark.parametrize("bad_id", ["Gemma", "gemma-cloud", "gemma.cloud", "gemma cloud"])
def test_chat_model_id_must_be_lowercase_digits_underscores(tmp_path, bad_id):
    body = _CATALOGUE.replace("    qwen_local:", f'    "{bad_id}":')
    with pytest.raises(ValidationError, match="lowercase letters, digits and underscores"):
        _catalogue(tmp_path, body=body)


def test_conflicting_defaults_for_one_tenant_are_refused_naming_both(tmp_path):
    body = _CATALOGUE.replace(
        "      tenants: [default]\n", "      tenants: [default]\n      default: true\n"
    )
    with pytest.raises(ValidationError, match="'gemma_cloud' and 'qwen_local'"):
        _catalogue(tmp_path, body=body)


def test_defaults_for_disjoint_tenants_are_allowed(tmp_path):
    body = _CATALOGUE.replace(
        "      default: true\n    qwen_local:",
        "      default: true\n      tenants: [acme]\n    qwen_local:",
    ).replace("      tenants: [default]\n", "      tenants: [default]\n      default: true\n")
    assert set(_catalogue(tmp_path, body=body).providers.chat_models) == {
        "gemma_cloud",
        "qwen_local",
    }


def test_chat_model_accepts_adapter_and_configured_capabilities(tmp_path):
    body = _CATALOGUE + (
        "    hosted:\n"
        "      provider: openai\n"
        "      base_url: https://api.example.invalid\n"
        "      model: some-model\n"
        "      adapter: openai-compatible\n"
        "      capabilities: [tools]\n"
    )
    hosted = _catalogue(tmp_path, body=body).providers.chat_models["hosted"]
    assert (hosted.adapter, hosted.capabilities) == ("openai-compatible", ["tools"])


def test_chat_model_adapter_must_serve_chat(tmp_path):
    body = _CATALOGUE + (
        "    reranky:\n      base_url: http://x\n      model: m\n      adapter: rerank-api\n"
    )
    with pytest.raises(ValidationError, match="can't serve chat"):
        _catalogue(tmp_path, body=body)


def _env_entry(monkeypatch, model_id: str, **fields):
    for key, value in {
        "provider": "ollama",
        "base_url": "http://x:11434",
        "model": model_id,
        **fields,
    }.items():
        monkeypatch.setenv(
            f"OPENCG__PROVIDERS__CHAT_MODELS__{model_id.upper()}__{key.upper()}", value
        )


def test_env_only_chat_models_are_sorted_by_id(tmp_path, monkeypatch):
    for model_id in ("zeta", "alpha", "mid"):
        _env_entry(monkeypatch, model_id)
    entries = load_config(tmp_path / "missing.yaml").providers.chat_models
    assert list(entries) == ["alpha", "mid", "zeta"]


def test_env_chat_models_follow_the_files_and_keep_a_touched_entrys_place(tmp_path, monkeypatch):
    _env_entry(monkeypatch, "aaa_env")
    monkeypatch.setenv("OPENCG__PROVIDERS__CHAT_MODELS__QWEN_LOCAL__LABEL", "Touched")
    entries = _catalogue(tmp_path).providers.chat_models
    assert list(entries) == ["gemma_cloud", "qwen_local", "aaa_env"]
    assert entries["qwen_local"].label == "Touched"
