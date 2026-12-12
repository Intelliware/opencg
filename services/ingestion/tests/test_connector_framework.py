"""The connector interface, the registry and the reusable contract check."""

from __future__ import annotations

from pathlib import Path

import pytest
from opencg_ingestion.connectors import registry
from opencg_ingestion.connectors.base import (
    ChunkPlan,
    Document,
    Secrets,
    default_chunk_plan,
    stable_entity_id,
    valid_prefix,
)
from opencg_ingestion.connectors.git import GitConnector, GitDocument, _stable_id
from opencg_ingestion.connectors.testing import (
    ContractError,
    FixtureItem,
    FixturePlan,
    check_connector_contract,
    commit,
    fixture_connector,
    make_git_repo,
)
from opencg_shared import openCGConfig
from opencg_shared.config import IngestionSourceCfg


def _source(**overrides) -> IngestionSourceCfg:
    return IngestionSourceCfg.model_validate({"name": "docs", "connector": "fixture", **overrides})


def _doc(path: str) -> Document:
    return Document(
        entity_id="e",
        title=path,
        body="x",
        source="git",
        source_uri=f"git://r/{path}",
        source_revision="r",
        content_hash="h",
        metadata={"path": path},
    )


def test_stable_entity_id_keeps_the_git_namespace():
    # The thin MVP's namespace and key: changing either would re-ID every entity.
    import uuid

    expected = uuid.uuid5(uuid.UUID("6e3a4d1e-0000-0000-0000-000000000001"), "t:git://x/a.md")
    assert stable_entity_id("t", "git://x/a.md") == str(expected)
    assert _stable_id is stable_entity_id
    assert GitDocument is Document


@pytest.mark.parametrize(
    ("path", "force_text", "plan"),
    [
        ("src/main.py", False, ChunkPlan("code")),
        ("src/main.py", True, ChunkPlan("text", headings=False)),
        ("guide.md", False, ChunkPlan("text", headings=True)),
        ("config.yaml", False, ChunkPlan("text", headings=False)),
    ],
)
def test_default_chunk_plan(path, force_text, plan):
    assert default_chunk_plan(_doc(path), force_text=force_text) == plan


@pytest.mark.parametrize(
    ("prefix", "ok"),
    [
        ("fixture://docs/", True),
        ("fixture://a/b/", True),
        ("fixture:///", False),
        ("fixture://docs", False),
        ("other://docs/", False),
        ("", False),
    ],
)
def test_valid_prefix(prefix, ok):
    assert valid_prefix("fixture", prefix) is ok


def test_secrets_never_print_their_values():
    secrets = Secrets({"api_key": "s3cr3t-value"})
    assert "s3cr3t-value" not in repr(secrets)
    assert "s3cr3t-value" not in str(secrets)
    assert "api_key" in repr(secrets)
    assert secrets["api_key"] == "s3cr3t-value"


def test_registry_has_git_custom_api_web_and_the_deferred_connector():
    from opencg_ingestion.connectors.custom_api import CustomApiConnector
    from opencg_ingestion.connectors.web import WebConnector

    assert list(registry.CONNECTORS) == ["git", "custom-api", "web"]
    assert registry.CONNECTORS["git"] is GitConnector
    assert registry.CONNECTORS["custom-api"] is CustomApiConnector
    assert registry.CONNECTORS["web"] is WebConnector
    assert set(registry.DEFERRED) == {"confluence"}
    with pytest.raises(KeyError, match="unknown connector 'gopher'"):
        registry.connector_class("gopher")


# --- contract check ------------------------------------------------------------


def _fixture(plan: FixturePlan | None = None, **attrs):
    plan = plan or FixturePlan(
        items={"a.md": FixtureItem(body="alpha", path="a.md"), "b.md": FixtureItem("beta", "b.md")}
    )
    cls = fixture_connector(plan, **attrs)
    return cls(_source(), cfg=openCGConfig(), secrets=Secrets())


def test_a_correct_fixture_passes():
    plan = FixturePlan(
        items={"a.md": FixtureItem(body="alpha", path="a.md")},
        deltas={None: (["a.md"], [], "c1"), "c1": ([], [], "c1")},
    )
    check_connector_contract(_fixture(plan), tenant="default")


def test_a_connector_with_only_discover_and_fetch_passes():
    # The default list_changes: full listings, no cursor.
    check_connector_contract(_fixture(), tenant="default")


@pytest.mark.parametrize(
    ("plan", "attrs", "message"),
    [
        (FixturePlan(prefix_override="fixture:///"), {}, "uri_prefix"),
        (FixturePlan(prefix_override="other://docs/"), {}, "uri_prefix"),
        (
            FixturePlan(items={"a.md": FixtureItem("a", "a.md")}, extra_changed_uris=["x://y/z"]),
            {},
            None,
        ),
        (
            FixturePlan(
                items={"a.md": FixtureItem("a", "a.md")},
                deltas={None: (["a.md"], [], "c1"), "c1": (["a.md"], [], "c1")},
            ),
            {},
            "reports changes for an unchanged source",
        ),
        (
            FixturePlan(items={"a.md": FixtureItem("a", "a.md")}, deltas={None: ([], [], "c1")}),
            {},
            "misses discovered URIs",
        ),
        (FixturePlan(items={"a.md": FixtureItem("a", "a.md")}), {"wrong_uri": True}, "source_uri"),
    ],
)
def test_broken_connectors_fail_the_contract(plan, attrs, message):
    connector = _fixture(plan, **attrs)
    if message is None:
        # An extra URI in list_changes outside the prefix is the framework's to refuse
        # (skipped as outside_prefix); the contract checks discover's URIs.
        check_connector_contract(connector, tenant="default")
        return
    with pytest.raises(ContractError, match=message):
        check_connector_contract(connector, tenant="default")


def test_contract_rejects_duplicates_and_bad_ids():
    class Duplicates(fixture_connector(FixturePlan(items={"a.md": FixtureItem("a", "a.md")}))):
        def discover(self):
            return super().discover() * 2

    with pytest.raises(ContractError, match="duplicate"):
        check_connector_contract(
            Duplicates(_source(), cfg=openCGConfig(), secrets=Secrets()), tenant="default"
        )

    class BadId(fixture_connector(FixturePlan(items={"a.md": FixtureItem("a", "a.md")}))):
        def fetch(self, ref):
            doc = super().fetch(ref)
            doc.entity_id = "not-stable"
            return doc

    with pytest.raises(ContractError, match="entity_id"):
        check_connector_contract(
            BadId(_source(), cfg=openCGConfig(), secrets=Secrets()), tenant="default"
        )

    class WrongSource(fixture_connector(FixturePlan(items={"a.md": FixtureItem("a", "a.md")}))):
        def fetch(self, ref):
            doc = super().fetch(ref)
            doc.source = "git"
            return doc

    with pytest.raises(ContractError, match="source 'git'"):
        check_connector_contract(
            WrongSource(_source(), cfg=openCGConfig(), secrets=Secrets()), tenant="default"
        )

    class BadHash(fixture_connector(FixturePlan(items={"a.md": FixtureItem("a", "a.md")}))):
        def fetch(self, ref):
            doc = super().fetch(ref)
            doc.content_hash = "nope"
            return doc

    with pytest.raises(ContractError, match="content_hash"):
        check_connector_contract(
            BadHash(_source(), cfg=openCGConfig(), secrets=Secrets()), tenant="default"
        )


# --- git on the contract -----------------------------------------------------------


def _git_source(repo: Path, **overrides) -> IngestionSourceCfg:
    return IngestionSourceCfg.model_validate(
        {"name": "handbook", "connector": "git", "options": {"repo_url": str(repo)}, **overrides}
    )


def _git_cfg(tmp_path: Path) -> openCGConfig:
    return openCGConfig.model_validate({"ingestion": {"git": {"local_roots": [str(tmp_path)]}}})


def test_git_passes_the_contract(tmp_path):
    repo = tmp_path / "handbook"
    make_git_repo(
        repo, {"README.md": "# Handbook\n\nhello\n", "src/app.py": "def f():\n    return 1\n"}
    )
    cfg = _git_cfg(tmp_path)
    with GitConnector(_git_source(repo), cfg=cfg, secrets=Secrets()) as connector:
        assert connector.uri_prefix == "git://handbook/"
        check_connector_contract(connector, tenant=cfg.tenant)


def test_git_unchanged_head_skips_the_clone(tmp_path, monkeypatch):
    from opencg_ingestion.connectors import git as git_module

    repo = tmp_path / "handbook"
    sha = make_git_repo(repo, {"README.md": "hi\n"})
    cfg = _git_cfg(tmp_path)

    def no_clone(*args, **kwargs):
        raise AssertionError("cloned")

    monkeypatch.setattr(git_module, "ingest_repo", no_clone)
    with GitConnector(_git_source(repo), cfg=cfg, secrets=Secrets()) as connector:
        changes = connector.list_changes(sha)
    assert (changes.changed, changes.cursor, changes.complete) == ([], sha, False)


def test_git_new_commit_is_listed_with_its_sha(tmp_path):
    repo = tmp_path / "handbook"
    first = make_git_repo(repo, {"README.md": "hi\n"})
    second = commit(repo, {"guide.md": "# Guide\n"})
    cfg = _git_cfg(tmp_path)
    with GitConnector(_git_source(repo), cfg=cfg, secrets=Secrets()) as connector:
        changes = connector.list_changes(first)
    assert changes.complete is True
    assert changes.cursor == second
    assert {ref.uri for ref in changes.changed} == {
        "git://handbook/README.md",
        "git://handbook/guide.md",
    }


def test_git_empty_tree_takes_the_pre_clone_sha(tmp_path, monkeypatch):
    from opencg_ingestion.connectors import git as git_module

    repo = tmp_path / "handbook"
    sha = make_git_repo(repo, {"image.png": "not text"})
    monkeypatch.setattr(git_module, "ingest_repo", lambda *a, **k: [])
    with GitConnector(_git_source(repo), cfg=_git_cfg(tmp_path), secrets=Secrets()) as connector:
        changes = connector.list_changes(None)
    assert changes.changed == [] and changes.cursor == sha


def test_one_off_git_runs_skip_ls_remote_and_the_guard(monkeypatch):
    from opencg_ingestion.connectors import git as git_module

    def no_network(*args, **kwargs):
        raise AssertionError("ls-remote ran")

    monkeypatch.setattr(git_module, "remote_head", no_network)
    monkeypatch.setattr(git_module, "ingest_repo", lambda *a, **k: [])
    source = _git_source(Path("/nowhere/repo"))
    with GitConnector(source, cfg=openCGConfig(), secrets=Secrets(), transient=True) as connector:
        changes = connector.list_changes(None)
    assert changes.changed == [] and changes.cursor is None


def test_configured_git_runs_are_guarded_before_any_git_command(tmp_path, monkeypatch):
    from opencg_ingestion.connectors import git as git_module
    from opencg_ingestion.repo_url import RepoUrlError

    def no_git(*args, **kwargs):
        raise AssertionError("git ran")

    monkeypatch.setattr(git_module, "remote_head", no_git)
    monkeypatch.setattr(git_module, "ingest_repo", no_git)
    # A local path outside the allowed roots (none configured).
    source = _git_source(tmp_path / "repo")
    with GitConnector(source, cfg=openCGConfig(), secrets=Secrets()) as connector:
        with pytest.raises(RepoUrlError):
            connector.list_changes("abc")  # an unchanged poll is guarded too
        with pytest.raises(RepoUrlError):
            connector.list_changes(None)


def test_git_discover_works_without_list_changes(tmp_path):
    repo = tmp_path / "handbook"
    make_git_repo(repo, {"README.md": "hi\n"})
    with GitConnector(_git_source(repo), cfg=_git_cfg(tmp_path), secrets=Secrets()) as connector:
        assert [ref.uri for ref in connector.discover()] == ["git://handbook/README.md"]


@pytest.mark.parametrize("profile_on", [True, False])
def test_git_titles_follow_the_profile_switch(tmp_path, profile_on):
    repo = tmp_path / "handbook"
    make_git_repo(repo, {"guide.md": "---\ntitle: The Guide\n---\nbody\n"})
    cfg = _git_cfg(tmp_path)
    cfg.retrieval.basics.document_profile = profile_on
    with GitConnector(_git_source(repo), cfg=cfg, secrets=Secrets()) as connector:
        (ref,) = connector.discover()
        title = connector.fetch(ref).title
    assert title == ("The Guide" if profile_on else "guide.md")


def test_contract_rejects_out_of_prefix_discovery_and_incomplete_listings():
    from opencg_ingestion.connectors.base import ChangeSet, ItemRef

    class Outside(fixture_connector(FixturePlan(items={"a.md": FixtureItem("a", "a.md")}))):
        def discover(self):
            return [ItemRef(uri="fixture://elsewhere/a.md")]

    with pytest.raises(ContractError, match="outside"):
        check_connector_contract(
            Outside(_source(), cfg=openCGConfig(), secrets=Secrets()), tenant="default"
        )

    class Incomplete(fixture_connector(FixturePlan(items={"a.md": FixtureItem("a", "a.md")}))):
        def list_changes(self, cursor):
            return ChangeSet(changed=self.discover(), complete=False)

    with pytest.raises(ContractError, match="complete listing"):
        check_connector_contract(
            Incomplete(_source(), cfg=openCGConfig(), secrets=Secrets()), tenant="default"
        )


def test_a_configured_guard_error_drops_the_resolved_address(tmp_path, monkeypatch):
    from opencg_ingestion.connectors import git as git_module
    from opencg_ingestion.repo_url import RepoUrlError

    def reject(url, **kwargs):
        raise RepoUrlError(
            "repository host 'git.internal.example' resolves to a non-public address "
            "(10.1.2.3); allow-list it with OPENCG__INGESTION__GIT__ALLOWED_HOSTS if intended"
        )

    monkeypatch.setattr(git_module, "validate_repo_url", reject)
    source = _git_source(tmp_path / "repo")
    with GitConnector(source, cfg=openCGConfig(), secrets=Secrets()) as connector:
        with pytest.raises(RepoUrlError) as info:
            connector.list_changes(None)
    assert "10.1.2.3" not in str(info.value)
    assert "allow-list it" in str(info.value)
