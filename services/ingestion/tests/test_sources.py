"""Source resolution, secrets, redaction, fingerprint and classification."""

from __future__ import annotations

import pytest
from opencg_ingestion import sources
from opencg_ingestion.connectors import registry
from opencg_ingestion.connectors.base import Secrets
from opencg_ingestion.connectors.git import GitConnector
from opencg_ingestion.connectors.testing import fixture_connector
from opencg_shared import openCGConfig
from opencg_shared.config import IngestionSourceCfg


def _cfg(*sources_: dict) -> openCGConfig:
    return openCGConfig.model_validate({"ingestion": {"sources": list(sources_)}})


def _git(name: str = "handbook", url: str = "https://example.com/org/handbook.git", **kw):
    return {"name": name, "connector": "git", "options": {"repo_url": url}, **kw}


def test_valid_source_resolves():
    resolved = sources.resolve_sources(_cfg(_git()))
    assert resolved["handbook"].connector is GitConnector
    assert resolved["handbook"].prefix == "git://handbook/"


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ({"name": "x", "connector": "gopher"}, "source 'x': connector: unknown connector 'gopher'"),
        ({"name": "x", "connector": "git", "options": {}}, "source 'x': options.repo_url"),
        (
            {"name": "x", "connector": "git", "options": {"repo_url": "u", "branch": "b"}},
            "source 'x': options.branch",
        ),
        (
            _git("x", "https://user:hunter22@example.com/repo.git"),
            "source 'x': options.repo_url: contains a password",
        ),
        (
            _git("x", "https://example.com/.git"),
            "source 'x': options.repo_url: gives an empty repository name",
        ),
    ],
)
def test_bad_sources_stop_startup(source, message):
    with pytest.raises(sources.SourceError, match=message.replace("(", r"\(").replace(")", r"\)")):
        sources.resolve_sources(_cfg(source))


def test_overlapping_prefixes_are_rejected():
    cfg = _cfg(_git("a", "https://host/a/docs"), _git("b", "https://host/b/docs.git"))
    with pytest.raises(sources.SourceError, match="sources 'a' and 'b': their URIs overlap"):
        sources.resolve_sources(cfg)


def test_a_required_secret_must_be_referenced(monkeypatch):
    needy = fixture_connector(secret_names=frozenset({"api_key"}))
    monkeypatch.setitem(registry.CONNECTORS, "fixture", needy)
    with pytest.raises(sources.SourceError, match="source 'f': secrets.api_key"):
        sources.resolve_sources(_cfg({"name": "f", "connector": "fixture"}))
    ok = _cfg({"name": "f", "connector": "fixture", "secrets": {"api_key": {"env": "X"}}})
    assert sources.resolve_sources(ok)["f"].prefix == "fixture://docs/"


def _with_secrets(**refs) -> IngestionSourceCfg:
    return IngestionSourceCfg.model_validate({"name": "f", "connector": "fixture", "secrets": refs})


def test_secret_from_the_environment(monkeypatch):
    monkeypatch.setenv("OPENCG_SOURCE_TEST_KEY", "env-value-1")
    secrets = sources.resolve_secrets(_with_secrets(api_key={"env": "OPENCG_SOURCE_TEST_KEY"}))
    assert secrets["api_key"] == "env-value-1"


def test_secret_from_a_file_loses_its_newline(tmp_path):
    path = tmp_path / "key"
    path.write_text("file-value-1\n")
    secrets = sources.resolve_secrets(_with_secrets(api_key={"file": str(path)}))
    assert secrets["api_key"] == "file-value-1"


def test_missing_secret_names_the_variable_not_a_value(monkeypatch):
    monkeypatch.delenv("OPENCG_SOURCE_TEST_KEY", raising=False)
    with pytest.raises(sources.SecretError) as info:
        sources.resolve_secrets(_with_secrets(api_key={"env": "OPENCG_SOURCE_TEST_KEY"}))
    assert (
        str(info.value)
        == "secret 'api_key': environment variable OPENCG_SOURCE_TEST_KEY is not set"
    )


def test_unreadable_secret_file(tmp_path):
    with pytest.raises(sources.SecretError, match="secret 'api_key': cannot read file"):
        sources.resolve_secrets(_with_secrets(api_key={"file": str(tmp_path / "missing")}))


def test_redact_replaces_secrets_and_options():
    source = IngestionSourceCfg.model_validate(_git(url="https://git.internal.example/handbook"))
    replacements = sources.redactions(
        Secrets({"token": "tok-12345", "pin": "123"}), GitConnector, source
    )
    text = "clone https://git.internal.example/handbook failed with tok-12345 and 123"
    out = sources.redact(text, replacements)
    assert "tok-12345" not in out and "git.internal.example" not in out
    assert "<options.repo_url>" in out and "***" in out
    assert out.endswith("123")  # values shorter than four characters are left alone


def test_fingerprint_follows_settings_but_not_schedule_or_secrets():
    cfg = openCGConfig()
    base = IngestionSourceCfg.model_validate(_git())
    same = IngestionSourceCfg.model_validate(
        _git(schedule={"every_minutes": 30}, retry={"max_attempts": 5}, secrets={"k": {"env": "K"}})
    )
    relabelled = IngestionSourceCfg.model_validate(_git(classification="confidential:legal"))
    assert sources.settings_fingerprint(base, cfg) == sources.settings_fingerprint(same, cfg)
    assert sources.settings_fingerprint(base, cfg) != sources.settings_fingerprint(relabelled, cfg)
    other_profile = openCGConfig()
    other_profile.retrieval.basics.document_profile = False
    assert sources.settings_fingerprint(base, cfg) != sources.settings_fingerprint(
        base, other_profile
    )


@pytest.mark.parametrize(
    ("mapping", "key", "expected"),
    [
        ({}, None, "internal"),
        ({}, "finance", "internal"),
        ({"finance": "confidential:finance"}, "finance", "confidential:finance"),
        ({"finance": "confidential:finance"}, "hr", None),
        ({"finance": "confidential:finance"}, None, None),
    ],
)
def test_classification_resolution(mapping, key, expected):
    source = IngestionSourceCfg.model_validate(_git(classification_map=mapping))
    assert sources.resolve_classification(source, key) == expected


def test_redactions_cover_the_git_host_in_both_url_forms():
    https = IngestionSourceCfg.model_validate(_git(url="https://git.internal.example/a/handbook"))
    scp = IngestionSourceCfg.model_validate(_git(url="git@git.internal.example:a/handbook.git"))
    for source in (https, scp):
        out = sources.redact(
            "host 'git.internal.example' is private", sources.redactions(None, GitConnector, source)
        )
        assert "git.internal.example" not in out


def test_redact_never_rescans_a_placeholder():
    replacements = {"https://host/org/repo": "<options.repo_url>", "repo": "<repo>"}
    assert sources.redact("cloning https://host/org/repo", replacements) == (
        "cloning <options.repo_url>"
    )


def test_mixed_case_scp_host_is_redacted_as_the_guard_prints_it():
    source = IngestionSourceCfg.model_validate(_git(url="git@Git.Internal.Example:org/docs.git"))
    out = sources.redact(
        "repository host 'git.internal.example' is private",
        sources.redactions(None, GitConnector, source),
    )
    assert "git.internal.example" not in out


def test_a_mixed_case_host_is_redacted_as_written_too():
    source = IngestionSourceCfg.model_validate(
        _git(url="https://Git.Internal.Example/org/docs.git")
    )
    out = sources.redact(
        "ssh: Could not resolve hostname Git.Internal.Example",
        sources.redactions(None, GitConnector, source),
    )
    assert "Internal.Example" not in out


def test_a_secret_file_that_is_not_text(tmp_path):
    path = tmp_path / "key"
    path.write_bytes(b"\xff\xfe\x00")
    with pytest.raises(sources.SecretError, match="is not UTF-8 text"):
        sources.resolve_secrets(_with_secrets(api_key={"file": str(path)}))
