"""The connector interface every source implements (add-connector-framework, D1).

A connector is built per run with its source, the loaded configuration and the
run's resolved secrets, and used as a context manager. Its five methods are
synchronous; the framework calls them in a worker thread (`sync.run_source`),
so a slow clone or API page never blocks the ingestion service's event loop.

- `discover()` lists every current item.
- `list_changes(cursor)` lists what changed since `cursor`, what was deleted,
  the next cursor, and whether the listing covers the whole source. With
  `cursor=None` it must be a complete listing.
- `fetch(ref)` returns the item as a `Document`, or `None` to skip it.
- `chunk(document)` picks one of the two chunkers; it never chunks itself.
- `metadata(document)` gives catalogue attributes and a classification key.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar, Literal, Self

from opencg_shared.config import IngestionSourceCfg, openCGConfig
from pydantic import BaseModel

from opencg_ingestion.chunking import is_code_path
from opencg_ingestion.markdown import MARKDOWN_EXTS

Source = IngestionSourceCfg

# The git connector's namespace since the thin MVP: changing it re-IDs every entity.
_ENTITY_NS = uuid.UUID("6e3a4d1e-0000-0000-0000-000000000001")


def stable_entity_id(tenant: str, source_uri: str) -> str:
    """Deterministic UUID for (tenant, source_uri). Re-ingest keeps the same id."""
    return str(uuid.uuid5(_ENTITY_NS, f"{tenant}:{source_uri}"))


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class Document:
    entity_id: str
    title: str
    body: str
    source: str
    source_uri: str
    source_revision: str
    content_hash: str
    metadata: dict
    # Set by the framework from the source's classification settings.
    classification: str | None = None
    # add-entity-descriptions: derived from the text, never from a model.
    description: str | None = None
    owner: str | None = None


@dataclass(frozen=True)
class ItemRef:
    uri: str
    revision: str | None = None
    hint: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ChangeSet:
    changed: list[ItemRef]
    deleted: list[str] = field(default_factory=list)
    cursor: str | None = None
    # The connector enumerated the whole source. Items it can't ingest may
    # still be missing from `changed`, so this never means "the rest is gone".
    complete: bool = False
    # Entity IDs of items listed but not readable; a removal sweep keeps them.
    unreadable: frozenset[str] = frozenset()


@dataclass(frozen=True)
class ChunkPlan:
    kind: Literal["code", "text"]
    headings: bool = False


@dataclass(frozen=True)
class DocumentMetadata:
    attributes: dict[str, Any]
    classification_key: str | None = None


def valid_prefix(connector: str, prefix: str) -> bool:
    """`<connector>://`, at least one character other than `/`, ending in `/`."""
    return bool(re.match(rf"^{re.escape(connector)}://[^/]", prefix)) and prefix.endswith("/")


def default_chunk_plan(
    document: Document,
    *,
    force_text: bool = False,
    is_code: Callable[[Path], bool] = is_code_path,
) -> ChunkPlan:
    """Code files go to the symbol chunker, everything else to the paragraph chunker."""
    path = Path(document.metadata.get("path", document.title))
    if not force_text and is_code(path):
        return ChunkPlan("code")
    return ChunkPlan("text", headings=path.suffix.lower() in MARKDOWN_EXTS)


class Secrets:
    """A run's resolved secret values. Its text form names the secrets, never the values."""

    def __init__(self, values: Mapping[str, str] | None = None) -> None:
        self._values = dict(values or {})

    def __getitem__(self, name: str) -> str:
        return self._values[name]

    def get(self, name: str, default: str | None = None) -> str | None:
        return self._values.get(name, default)

    def __contains__(self, name: object) -> bool:
        return name in self._values

    def __bool__(self) -> bool:
        return bool(self._values)

    def names(self) -> list[str]:
        return sorted(self._values)

    def values(self) -> list[str]:
        return list(self._values.values())

    def __repr__(self) -> str:
        return f"Secrets({', '.join(self.names())})"

    __str__ = __repr__


class Connector(ABC):
    name: ClassVar[str]
    options_model: ClassVar[type[BaseModel]]
    secret_names: ClassVar[frozenset[str]] = frozenset()
    # After a complete listing, tombstone what the run didn't write (D13).
    sweeps_removed: ClassVar[bool] = False

    def __init__(
        self,
        source: Source,
        *,
        cfg: openCGConfig,
        secrets: Secrets,
        transient: bool = False,
    ) -> None:
        """`transient` marks a one-off run, which keeps no state (no cursor)."""
        self.source = source
        self.cfg = cfg
        self.secrets = secrets
        self.transient = transient
        self.options = self.options_model.model_validate(source.options)

    @property
    def tenant(self) -> str:
        return self.cfg.tenant

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        return None

    @classmethod
    @abstractmethod
    def uri_prefix_for(cls, source: Source) -> str:
        """The prefix of every URI the source owns, from its settings alone (no I/O)."""

    @classmethod
    def validate_source(cls, source: Source) -> None:
        """Startup checks beyond `options_model`; raise `ValueError` naming the field."""
        return None

    @classmethod
    def sensitive_strings(cls, source: Source) -> dict[str, str]:
        """Values to replace in a configured source's errors, with their placeholders."""
        return {
            value: f"<options.{key}>"
            for key, value in source.options.items()
            if isinstance(value, str) and len(value) >= 4
        }

    @property
    def uri_prefix(self) -> str:
        return self.uri_prefix_for(self.source)

    @abstractmethod
    def discover(self) -> Iterable[ItemRef]: ...

    def list_changes(self, cursor: str | None) -> ChangeSet:
        return ChangeSet(changed=list(self.discover()), complete=True)

    @abstractmethod
    def fetch(self, ref: ItemRef) -> Document | None: ...

    def chunk(self, document: Document) -> ChunkPlan:
        return default_chunk_plan(document, force_text=self.source.force_text)

    def metadata(self, document: Document) -> DocumentMetadata:
        return DocumentMetadata(attributes=dict(document.metadata))
