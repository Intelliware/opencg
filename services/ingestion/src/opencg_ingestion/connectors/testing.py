"""Fixtures and the contract check every connector's tests reuse (design D14).

from opencg_ingestion.connectors.testing import check_connector_contract

def test_my_connector_meets_the_contract(...):
    with MyConnector(source, cfg=cfg, secrets=Secrets()) as connector:
        check_connector_contract(connector, tenant=cfg.tenant)
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from opencg_ingestion.connectors.base import (
    ChangeSet,
    ChunkPlan,
    Connector,
    Document,
    DocumentMetadata,
    ItemRef,
    Source,
    content_hash,
    stable_entity_id,
    valid_prefix,
)

_HEX64 = re.compile(r"[0-9a-f]{64}")


class ContractError(AssertionError):
    """A connector broke the interface."""


def check_connector_contract(connector: Connector, *, tenant: str) -> None:
    """Fail with `ContractError` naming the first broken rule."""
    name = connector.name
    prefix = connector.uri_prefix
    if not valid_prefix(name, prefix):
        raise ContractError(f"uri_prefix {prefix!r} must be '{name}://<something>/'")

    discovered = [ref.uri for ref in connector.discover()]
    duplicates = sorted({uri for uri in discovered if discovered.count(uri) > 1})
    if duplicates:
        raise ContractError(f"discover() returned duplicate URIs: {duplicates}")
    outside = [uri for uri in discovered if not uri.startswith(prefix)]
    if outside:
        raise ContractError(f"discover() returned URIs outside {prefix!r}: {outside}")

    full = connector.list_changes(None)
    if not full.complete:
        raise ContractError("list_changes(None) must be a complete listing")
    listed = {ref.uri for ref in full.changed}
    missing = sorted(set(discovered) - listed)
    if missing:
        raise ContractError(f"list_changes(None) misses discovered URIs: {missing}")
    if full.cursor is not None:
        again = connector.list_changes(full.cursor)
        if again.changed:
            raise ContractError(
                f"list_changes({full.cursor!r}) reports changes for an unchanged source: "
                f"{[ref.uri for ref in again.changed]}"
            )

    for ref in full.changed:
        document = connector.fetch(ref)
        if document is None:
            continue
        if document.source_uri != ref.uri:
            raise ContractError(f"fetch({ref.uri!r}) returned source_uri {document.source_uri!r}")
        if document.entity_id != stable_entity_id(tenant, ref.uri):
            raise ContractError(f"fetch({ref.uri!r}) returned an entity_id that isn't stable")
        if document.source != name:
            raise ContractError(f"fetch({ref.uri!r}) returned source {document.source!r}")
        if not _HEX64.fullmatch(document.content_hash):
            raise ContractError(f"fetch({ref.uri!r}) content_hash is not a SHA-256 hex digest")
        second = connector.fetch(ref)
        if second is None or second.content_hash != document.content_hash:
            raise ContractError(f"fetch({ref.uri!r}) content_hash changes between fetches")
        if not isinstance(connector.chunk(document), ChunkPlan):
            raise ContractError(f"chunk() for {ref.uri!r} did not return a ChunkPlan")
        meta = connector.metadata(document)
        try:
            json.dumps(meta.attributes)
        except TypeError as exc:
            raise ContractError(f"metadata() for {ref.uri!r} is not JSON-serialisable") from exc


# --- an in-memory connector for framework tests -------------------------------


class FixtureOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    root: str = "docs"


@dataclass
class FixtureItem:
    body: str
    path: str
    classification_key: str | None = None
    unsupported: bool = False
    error: str | None = None


@dataclass
class FixturePlan:
    """What the fixture source holds and reports. Tests mutate it between runs."""

    items: dict[str, FixtureItem] = field(default_factory=dict)
    # cursor -> (changed paths, deleted URIs, next cursor); `None` is the full listing.
    deltas: dict[str | None, tuple[list[str], list[str], str | None]] = field(default_factory=dict)
    list_error: str | None = None
    prefix_override: str | None = None
    extra_changed_uris: list[str] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)
    seen_secrets: list[str] = field(default_factory=list)


class FixtureConnector(Connector):
    """In-memory connector, registered as `fixture` by tests that need one.

    The fixture data lives on the class (`FixtureConnector.plan`) because the
    framework constructs the connector itself.
    """

    name = "fixture"
    options_model = FixtureOptions
    plan: FixturePlan = FixturePlan()
    wrong_uri: bool = False

    @classmethod
    def uri_prefix_for(cls, source: Source) -> str:
        if cls.plan.prefix_override is not None:
            return cls.plan.prefix_override
        return f"fixture://{FixtureOptions.model_validate(source.options).root}/"

    def _uri(self, path: str) -> str:
        return f"{self.uri_prefix}{path}"

    def discover(self) -> list[ItemRef]:
        self.plan.calls.append("discover")
        return [ItemRef(uri=self._uri(path)) for path in self.plan.items]

    def list_changes(self, cursor: str | None) -> ChangeSet:
        self.plan.calls.append(f"list_changes:{cursor}")
        self.plan.seen_secrets.extend(self.secrets.values())
        if self.plan.list_error:
            raise RuntimeError(self.plan.list_error)
        if cursor in self.plan.deltas:
            changed, deleted, next_cursor = self.plan.deltas[cursor]
            refs = [ItemRef(uri=self._uri(path)) for path in changed]
            refs += [ItemRef(uri=uri) for uri in self.plan.extra_changed_uris]
            return ChangeSet(
                changed=refs, deleted=list(deleted), cursor=next_cursor, complete=cursor is None
            )
        refs = self.discover() + [ItemRef(uri=uri) for uri in self.plan.extra_changed_uris]
        return ChangeSet(changed=refs, complete=True)

    def fetch(self, ref: ItemRef) -> Document | None:
        path = ref.uri.removeprefix(self.uri_prefix)
        item = self.plan.items.get(path)
        if item is None or item.unsupported:
            return None
        if item.error:
            raise RuntimeError(item.error)
        uri = ref.uri + ("-moved" if self.wrong_uri else "")
        return Document(
            entity_id=stable_entity_id(self.tenant, uri),
            title=item.path,
            body=item.body,
            source=self.name,
            source_uri=uri,
            source_revision="r1",
            content_hash=content_hash(item.body.encode()),
            metadata={"path": item.path},
        )

    def metadata(self, document: Document) -> DocumentMetadata:
        item = self.plan.items[document.metadata["path"]]
        return DocumentMetadata(
            attributes={"fixture": True}, classification_key=item.classification_key
        )


def fixture_connector(plan: FixturePlan | None = None, **attrs) -> type[FixtureConnector]:
    """A fresh `FixtureConnector` subclass holding `plan`, so tests never share data."""
    return type(
        "FixtureConnectorForTest", (FixtureConnector,), {"plan": plan or FixturePlan(), **attrs}
    )


# --- fixture git repositories ------------------------------------------------

_GIT_ENV = {
    "GIT_AUTHOR_NAME": "fixture",
    "GIT_AUTHOR_EMAIL": "fixture@example.com",
    "GIT_COMMITTER_NAME": "fixture",
    "GIT_COMMITTER_EMAIL": "fixture@example.com",
    "GIT_CONFIG_NOSYSTEM": "1",
}


def _git(repo: Path, *args: str) -> str:
    env = {**os.environ, **_GIT_ENV, "HOME": str(repo.parent)}
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env=env
    ).stdout.strip()


def commit(repo: Path, files: Mapping[str, str], message: str = "update") -> str:
    """Write `files` (path -> text) into `repo`, commit them, and return the SHA."""
    for rel, text in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--allow-empty", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def make_git_repo(repo: Path, files: Mapping[str, str]) -> str:
    """Create a git repository at `repo` holding `files`; return its first commit's SHA."""
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-q", "-b", "main")
    return commit(repo, files, "init")
