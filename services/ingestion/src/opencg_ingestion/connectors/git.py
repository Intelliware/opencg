"""Git connector — clones a repo into a temp dir, walks files via graphifyy,
emits documents.

The discovery loop delegates to `graphify.collect_files`, which knows the
file extensions of every language graphifyy parses and honours a
`.graphifyignore` file in the cloned repo. Our responsibility is the clone,
the stable-id derivation, and the GitDocument shape — those are unchanged.

See openspec/changes/adopt-graphifyy/specs/ingestion/spec.md for the contract.
"""

from __future__ import annotations

import logging
import re
import subprocess
import tempfile
import unicodedata
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlsplit

from graphify import collect_files
from pydantic import BaseModel, ConfigDict, Field

from opencg_ingestion.connectors.base import (
    ChangeSet,
    Connector,
    Document,
    ItemRef,
    Source,
    content_hash,
    stable_entity_id,
)
from opencg_ingestion.describe import document_fields
from opencg_ingestion.markdown import (
    MARKDOWN_EXTS,
    FenceTracker,
    front_matter,
    parse_front_matter,
)
from opencg_ingestion.repo_url import SCP_LIKE, RepoUrlError, validate_repo_url

log = logging.getLogger(__name__)

# Non-code text extensions we ingest with the paragraph chunker. Code
# extensions are detected by graphifyy's dispatch table at pipeline-runner
# time; this set is the fallback / additional surface for prose-y files
# graphifyy doesn't (and shouldn't) parse.
TEXT_EXTS = {
    ".md",
    ".markdown",
    ".rst",
    ".txt",
    ".yaml",
    ".yml",
    ".toml",
    ".json",
    ".ini",
    ".html",
    ".css",
    ".scss",
    ".sass",
}

MAX_FILE_BYTES = 1_000_000  # 1 MB cap per file


GitDocument = Document
_stable_id = stable_entity_id
_content_hash = content_hash


def repo_prefix(repo_url: str) -> str:
    """`git://<repo-name>/`: the source URI prefix every file of this repository gets."""
    repo_name = repo_url.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git")
    return f"git://{repo_name}/"


class DiscoveryError(RuntimeError):
    """Listing the repository's files failed, so the run has no complete tree."""


def clone(repo_url: str, dest: Path) -> str:
    """Clone repo, return the commit SHA."""
    subprocess.run(
        # `--` ends option parsing so a URL can never be read as a git option.
        ["git", "clone", "--depth", "1", "--", repo_url, str(dest)],
        check=True,
        capture_output=True,
    )
    sha = subprocess.run(
        ["git", "-C", str(dest), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return sha


def _discover_files(repo_path: Path) -> list[Path]:
    """File discovery via graphifyy + our text-ext fallback.

    `collect_files` covers code (Python, TS, Go, Rust, Kotlin, Swift, Elixir,
    Lua, Zig, Verilog, ...) including many extensions we don't enumerate. The
    `TEXT_EXTS` fallback catches Markdown, plain text, YAML, JSON, etc. that
    graphifyy doesn't parse but we still want to embed.
    """
    code_files = collect_files(repo_path)
    text_files = [p for p in repo_path.rglob("*") if p.is_file() and p.suffix.lower() in TEXT_EXTS]
    # Dedupe — `collect_files` may include some files (e.g. .json) that also
    # appear in TEXT_EXTS. Code path wins; the runner dispatches by extension.
    seen = {p.resolve() for p in code_files}
    merged = list(code_files)
    for p in text_files:
        if p.resolve() not in seen:
            merged.append(p)
    return merged


_H1 = re.compile(r"^#[ \t]+(.+?)[ \t]*#*[ \t]*$")


def document_title(text: str, fallback: str) -> str:
    """A Markdown document's title (improve-retrieval-basics, design D4).

    The YAML front-matter `title`, else the first level-1 heading outside fenced
    code, else `fallback` (the relative path). Source URIs never use it.
    """
    meta = parse_front_matter(text)
    if meta is not None:
        title = meta.get("title")
        if isinstance(title, str) and title.strip():
            return title.strip()
    _, body_start = front_matter(text)
    fences = FenceTracker()
    for line in text[body_start:].splitlines():
        if fences.feed(line):
            continue
        h1 = _H1.match(line)
        if h1:
            return h1.group(1)
    return fallback


_MAX_REFERENCE = 200
# BaseLoader reads a YAML null as a plain string.
_YAML_NULLS = frozenset({"null", "Null", "NULL", "~"})


def reference_string(value: object) -> str | None:
    """A front-matter `id` or `id` reference, stripped; None when it isn't one.

    A string of 1 to 200 characters after stripping, with no control character
    (PostgreSQL rejects NUL in JSONB and text), that isn't a YAML null spelling.
    The rules of add-supersession-aware-retrieval's `doc_id`, plus the control
    character one (add-document-links, design D10).
    """
    if not isinstance(value, str):
        return None
    value = value.strip()
    if (
        not value
        or len(value) > _MAX_REFERENCE
        or value in _YAML_NULLS
        or any(unicodedata.category(ch) == "Cc" for ch in value)
    ):
        return None
    return value


def document_id(text: str) -> str | None:
    """A Markdown document's front-matter `id`, recorded as `metadata.doc_id`."""
    meta = parse_front_matter(text)
    return reference_string(meta.get("id")) if meta is not None else None


_MAX_VERSION_LINKS = 50


def _version_links(value: object) -> list[str] | None:
    """A string or a list of strings, every one valid; anything else is left out."""
    items = [value] if isinstance(value, str) else value
    if not isinstance(items, list) or not items or len(items) > _MAX_VERSION_LINKS:
        return None
    links = [reference_string(v) for v in items]
    return links if all(links) else None  # type: ignore[return-value]


def version_metadata(text: str) -> dict:
    """The version links a Markdown document declares in its front matter
    (add-supersession-aware-retrieval, design D2): `id` (as `doc_id`), `supersedes`,
    `superseded_by`, `version` and `effective`. Invalid values are left out."""
    meta = parse_front_matter(text)
    if meta is None:
        return {}
    out: dict = {}
    for key, name in (("id", "doc_id"), ("version", "version"), ("effective", "effective")):
        value = reference_string(meta.get(key))
        if value is not None:
            out[name] = value
    for key in ("supersedes", "superseded_by"):
        links = _version_links(meta.get(key))
        if links is not None:
            out[key] = links
    return out


def walk_repo(
    *,
    tenant: str,
    repo_url: str,
    repo_path: Path,
    revision: str,
    content_titles: bool = True,
    unreadable: set[str] | None = None,
) -> Iterator[GitDocument]:
    """Walk the cloned repo via graphifyy + text fallback, yield GitDocuments.

    Per-file errors (unreadable, non-utf8, oversize) skip the offending file
    with a structured log and continue the iteration — the ingest must not
    fail on a single bad file. The entity ID of a file that could not be read
    is added to `unreadable`, so the removal sweep keeps its rows. A failure to
    list the files at all raises `DiscoveryError`: an empty stream would look
    like an empty tree, and a configured source would save that commit as done.
    `content_titles` off (the
    `retrieval.basics.document_profile` switch) titles every file by its path.
    """
    prefix = repo_prefix(repo_url)
    try:
        paths = _discover_files(repo_path)
    except Exception as exc:
        log.error("file discovery failed for %s: %s", repo_path, type(exc).__name__)
        raise DiscoveryError(f"file discovery failed for {repo_url}: {exc}") from exc

    for path in paths:
        try:
            if not path.is_file():
                continue
            data = path.read_bytes()
        except OSError as exc:
            log.warning("skip %s: %s", path, type(exc).__name__)
            if unreadable is not None:
                rel = path.relative_to(repo_path).as_posix()
                unreadable.add(_stable_id(tenant, f"{prefix}{rel}"))
            continue
        if len(data) > MAX_FILE_BYTES:
            log.info("skip large file %s (%d bytes)", path, len(data))
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            log.info("skip non-utf8 %s", path)
            continue
        rel = path.relative_to(repo_path).as_posix()
        source_uri = f"{prefix}{rel}"
        is_markdown = path.suffix.lower() in MARKDOWN_EXTS
        # Descriptions don't depend on the `document_profile` switch: they never
        # reach the embedded text (add-entity-descriptions, design D14).
        fields = document_fields(text, rel, source_uri=source_uri)
        yield GitDocument(
            entity_id=_stable_id(tenant, source_uri),
            title=document_title(text, rel) if content_titles and is_markdown else rel,
            body=text,
            source="git",
            source_uri=source_uri,
            source_revision=revision,
            content_hash=_content_hash(data),
            metadata={
                "path": rel,
                "ext": path.suffix.lower(),
                "size": len(data),
                **fields.metadata,
                **(version_metadata(text) if is_markdown else {}),
            },
            description=fields.description,
            owner=fields.owner,
        )


def ingest_repo(
    repo_url: str,
    tenant: str,
    *,
    content_titles: bool = True,
    unreadable: set[str] | None = None,
) -> Iterator[GitDocument]:
    """High-level: clone into a temp dir and walk it."""
    with tempfile.TemporaryDirectory(prefix="opencg-git-") as tmp:
        dest = Path(tmp)
        sha = clone(repo_url, dest)
        log.info("cloned %s @ %s", repo_url, sha[:7])
        yield from walk_repo(
            tenant=tenant,
            repo_url=repo_url,
            repo_path=dest,
            revision=sha,
            content_titles=content_titles,
            unreadable=unreadable,
        )


def _repo_name(repo_url: str) -> str:
    return repo_url.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git")


def _repo_hosts(repo_url: str) -> set[str]:
    """The URL's host as written, and lowercased as the URL guard's errors print it."""
    if "://" in repo_url:
        host = urlsplit(repo_url).netloc.rsplit("@", 1)[-1].split(":", 1)[0]
    else:
        match = SCP_LIKE.match(repo_url)
        host = match.group("host") if match else ""
    return {host, host.lower()} - {""}


def remote_head(repo_url: str) -> str:
    """The SHA `HEAD` points at on the remote, without cloning."""
    out = subprocess.run(
        ["git", "ls-remote", "--", repo_url, "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()
    if not out:
        raise RuntimeError("git ls-remote returned no HEAD")
    return out[0]


class GitOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repo_url: str = Field(min_length=1)


class GitConnector(Connector):
    """A git repository on the connector framework (add-connector-framework, D11).

    One-off runs clone and walk exactly as `ingest_repo` always has. A configured
    source first passes its URL through the HTTP route's guard, then compares the
    remote `HEAD` with its cursor and skips the clone when nothing moved.
    """

    name = "git"
    options_model = GitOptions
    sweeps_removed = True

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._docs: dict[str, Document] | None = None
        self._head: str | None = None
        self._unreadable: set[str] = set()

    @classmethod
    def uri_prefix_for(cls, source: Source) -> str:
        return f"git://{_repo_name(str(source.options.get('repo_url', '')))}/"

    @classmethod
    def validate_source(cls, source: Source) -> None:
        repo_url = GitOptions.model_validate(source.options).repo_url
        if "://" in repo_url and urlsplit(repo_url).password:
            raise ValueError("options.repo_url: contains a password; put credentials in secrets")
        if not _repo_name(repo_url):
            raise ValueError("options.repo_url: gives an empty repository name")

    @classmethod
    def sensitive_strings(cls, source: Source) -> dict[str, str]:
        strings = super().sensitive_strings(source)
        repo_url = str(source.options.get("repo_url", ""))
        # The URL guard's errors name only the host.
        for host in _repo_hosts(repo_url):
            if len(host) >= 4:
                strings.setdefault(host, "<options.repo_url host>")
        name = _repo_name(repo_url)
        if len(name) >= 4:
            strings.setdefault(name, "<repo>")
        return strings

    def _guard(self) -> None:
        if self.transient:
            return
        git_cfg = self.cfg.ingestion.git
        try:
            validate_repo_url(
                self.options.repo_url,
                allowed_hosts=git_cfg.allowed_hosts,
                local_roots=git_cfg.local_roots,
            )
        except RepoUrlError as exc:
            # This error is stored and shown on /connectors: drop the resolved address.
            raise RepoUrlError(re.sub(r"\s*\([^)]*\)", "", str(exc))) from None

    def _walk(self) -> dict[str, Document]:
        if self._docs is None:
            self._guard()
            docs = ingest_repo(
                self.options.repo_url,
                self.tenant,
                content_titles=self.cfg.retrieval.basics.document_profile,
                unreadable=self._unreadable,
            )
            self._docs = {doc.source_uri: doc for doc in docs}
        return self._docs

    def list_changes(self, cursor: str | None) -> ChangeSet:
        if not self.transient:
            self._guard()
            self._head = remote_head(self.options.repo_url)
            if cursor is not None and self._head == cursor:
                return ChangeSet(changed=[], cursor=cursor, complete=False)
        docs = self._walk()
        revision = next(iter(docs.values())).source_revision if docs else self._head
        refs = [ItemRef(uri=uri, revision=doc.source_revision) for uri, doc in docs.items()]
        return ChangeSet(
            changed=refs,
            cursor=revision,
            complete=True,
            unreadable=frozenset(self._unreadable),
        )

    def discover(self) -> list[ItemRef]:
        return [ItemRef(uri=uri, revision=d.source_revision) for uri, d in self._walk().items()]

    def fetch(self, ref: ItemRef) -> Document | None:
        return self._walk().get(ref.uri)

    def close(self) -> None:
        self._docs = None
