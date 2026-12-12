"""Git connector — clones a repo into a temp dir, walks files via graphifyy,
emits documents.

The discovery loop delegates to `graphify.collect_files`, which knows the
file extensions of every language graphifyy parses and honours a
`.graphifyignore` file in the cloned repo. Our responsibility is the clone,
the stable-id derivation, and the GitDocument shape — those are unchanged.

See openspec/changes/adopt-graphifyy/specs/ingestion/spec.md for the contract.
"""

from __future__ import annotations

import hashlib
import logging
import re
import subprocess
import tempfile
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from graphify import collect_files

from opencg_ingestion.describe import document_fields
from opencg_ingestion.markdown import (
    MARKDOWN_EXTS,
    FenceTracker,
    front_matter,
    parse_front_matter,
)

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


@dataclass
class GitDocument:
    entity_id: str
    title: str
    body: str
    source: str
    source_uri: str
    source_revision: str
    content_hash: str
    metadata: dict
    # add-entity-descriptions: derived from the text, never from a model.
    description: str | None = None
    owner: str | None = None


class DiscoveryError(RuntimeError):
    """Listing the repository's files failed, so the run has no complete tree."""


def repo_prefix(repo_url: str) -> str:
    """`git://<repo-name>/`: the source URI prefix every file of this repository gets."""
    repo_name = repo_url.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git")
    return f"git://{repo_name}/"


def _stable_id(tenant: str, source_uri: str) -> str:
    """Deterministic UUID for (tenant, source_uri). Re-ingest keeps the same id."""
    ns = uuid.UUID("6e3a4d1e-0000-0000-0000-000000000001")
    return str(uuid.uuid5(ns, f"{tenant}:{source_uri}"))


def _content_hash(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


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
    like an empty tree. `content_titles` off (the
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
        markdown = content_titles and path.suffix.lower() in MARKDOWN_EXTS
        # Descriptions don't depend on the `document_profile` switch: they never
        # reach the embedded text (add-entity-descriptions, design D14).
        fields = document_fields(text, rel, source_uri=source_uri)
        yield GitDocument(
            entity_id=_stable_id(tenant, source_uri),
            title=document_title(text, rel) if markdown else rel,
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
