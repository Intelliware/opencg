"""Public benchmark datasets (add-public-benchmarks). Standard library only:

    python3 demo/scripts/public_sets.py prepare <name>[@<version>]
    python3 demo/scripts/public_sets.py count <name>[@<version>]
    python3 demo/scripts/public_sets.py check <name>[@<version>]

`prepare` downloads a set pinned in demo/public-sets.json, refuses any file whose
SHA-256 differs from its pin, converts it into one Markdown file per document and a
questions.json under demo/.corpus/public/<name>-<version>/, records the tree's hash,
and prints shell assignments for seed.sh. A set whose pin says `acknowledge` is
refused unless BENCH_ACCEPT_LICENCE=<name>. Nothing here is vendored: the repository
holds only the pins.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import shlex
import shutil
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from corpus_tree import TREE, VERIFIED, tree_sha256

DEMO = Path(__file__).resolve().parent.parent
PINS = DEMO / "public-sets.json"
CACHE = DEMO / ".corpus"
PUBLIC = CACHE / "public"
# The git connector skips files over 1 MB, which would break the universe check.
MAX_FILE_BYTES = 1_000_000
MULTIHOP_TYPES = {
    "inference_query": "inference",
    "comparison_query": "comparison",
    "temporal_query": "temporal",
    "null_query": "null",
}
_DOC_ID = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9_.-]*\Z")


class PublicSetError(RuntimeError):
    pass


def say(msg: str) -> None:
    print(f"• {msg}", file=sys.stderr)


# --- pins ------------------------------------------------------------------------------


def pins(path: Path | None = None) -> dict:
    return json.loads((path or PINS).read_text(encoding="utf-8"))


def resolve(spec: str, manifest: dict | None = None) -> tuple[str, str, dict, dict]:
    """(name, version, the set's entry, the version's pin) for `<name>[@<version>]`."""
    manifest = manifest if manifest is not None else pins()
    name, _, version = spec.partition("@")
    entry = manifest.get(name)
    if entry is None:
        raise PublicSetError(
            f"unknown public set '{name}'; pinned sets: {', '.join(sorted(manifest))}"
        )
    version = version or entry["latest"]
    pinned = entry["versions"].get(version)
    if pinned is None:
        listed = ", ".join(f"{name}@{v}" for v in sorted(entry["versions"]))
        raise PublicSetError(f"{name}@{version} is not pinned; pinned versions: {listed}")
    return name, version, entry, pinned


def sources_digest(pinned: dict) -> str:
    """One checksum for a version's source files: their names and pinned SHA-256s."""
    lines = sorted(f"{n} {f['sha256']}" for n, f in pinned["files"].items())
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def tree_path(name: str, version: str) -> Path:
    return PUBLIC / f"{name}-{version}"


def licence_terms(name: str, entry: dict) -> str:
    return (
        f"{entry['title']} is distributed under: {entry['licence']}.\n"
        f"  {entry['licence_note']}\n"
        f"  Terms: {entry['licence_url']}\n"
        f"Set BENCH_ACCEPT_LICENCE={name} to confirm that your use meets them."
    )


# --- conversion (deterministic: the same download always gives the same tree) ----------


def _write(path: Path, text: str) -> None:
    data = text.encode("utf-8")
    if len(data) > MAX_FILE_BYTES:
        raise PublicSetError(f"{path.name} is {len(data)} bytes, over the connector's 1 MB cap")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _write_json(path: Path, value: object) -> None:
    path.write_text(
        json.dumps(value, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def _one_line(text: object) -> str:
    return " ".join(str(text or "").split())


def multihop_document(article: dict) -> str:
    """An article as Markdown: its title as the heading, then the metadata that temporal
    and comparison questions depend on ("as reported by The Verge"), then the body."""
    meta = [
        ("Source", article.get("source")),
        ("Author", article.get("author")),
        ("Published", article.get("published_at")),
        ("Category", article.get("category")),
        ("URL", article.get("url")),
    ]
    lines = [f"# {_one_line(article.get('title'))}", ""]
    lines += [f"- {k}: {_one_line(v)}" for k, v in meta if _one_line(v)]
    body = str(article.get("body") or "").strip()
    return "\n".join(lines) + "\n\n" + body + "\n"


def convert_multihop(files: dict[str, Path], out: Path) -> dict:
    corpus = json.loads(files["corpus.json"].read_text(encoding="utf-8"))
    queries = json.loads(files["MultiHopRAG.json"].read_text(encoding="utf-8"))
    by_url: dict[str, str] = {}
    for i, article in enumerate(corpus, 1):
        doc = f"mhr-{i:04d}"
        url = article["url"]
        if url in by_url:
            raise PublicSetError(f"corpus.json lists {url} twice")
        by_url[url] = doc
        _write(out / "docs" / f"{doc}.md", multihop_document(article))
    questions = []
    for i, q in enumerate(queries, 1):
        kind = MULTIHOP_TYPES.get(q.get("question_type"))
        if kind is None:
            raise PublicSetError(f"question {i} has an unknown type {q.get('question_type')!r}")
        evidence: list[str] = []
        for e in q.get("evidence_list") or []:
            doc = by_url.get(e.get("url"))
            if doc is None:
                raise PublicSetError(f"question {i}'s evidence {e.get('url')} isn't in corpus.json")
            if doc not in evidence:
                evidence.append(doc)
        questions.append(
            {
                "id": f"mhr-q{i:04d}",
                "type": kind,
                "question": q["query"],
                "answer": q["answer"],
                "evidence": evidence,
            }
        )
    _write_json(out / "questions.json", {"questions": questions})
    return {"documents": len(corpus), "questions": len(questions)}


def convert_beir(files: dict[str, Path], out: Path, split: str = "test") -> dict:
    """A BEIR archive (`<set>/corpus.jsonl`, `queries.jsonl`, `qrels/<split>.tsv`): one file
    per passage named by its ID, and the split's queries with their judgements. A passage
    with no text is left out: there is nothing to retrieve, and an empty file is the one
    case whose ingestion this harness doesn't rely on."""
    (archive,) = files.values()
    with zipfile.ZipFile(archive) as z:
        names = z.namelist()

        def member(suffix: str) -> str:
            found = [n for n in names if n.endswith(suffix)]
            if len(found) != 1:
                raise PublicSetError(f"{archive.name}: expected one {suffix}, found {len(found)}")
            return found[0]

        corpus = z.read(member("/corpus.jsonl")).decode("utf-8")
        queries = z.read(member("/queries.jsonl")).decode("utf-8")
        qrels_text = z.read(member(f"/qrels/{split}.tsv")).decode("utf-8")
    seen: set[str] = set()
    written = 0
    skipped = 0
    for line in corpus.splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        doc = str(rec["_id"])
        if not _DOC_ID.match(doc) or doc in seen:
            raise PublicSetError(f"passage ID {doc!r} is not a usable, unique file name")
        seen.add(doc)
        text = str(rec.get("text") or "").strip()
        if not text:
            skipped += 1
            continue
        title = _one_line(rec.get("title"))
        _write(out / "docs" / f"{doc}.md", (f"# {title}\n\n" if title else "") + text + "\n")
        written += 1
    qrels: dict[str, dict[str, int]] = {}
    for n, line in enumerate(qrels_text.splitlines()):
        if n == 0 or not line.strip():
            continue  # the header
        qid, did, score = line.split("\t")
        qrels.setdefault(qid, {})[did] = int(score)
    texts = {}
    for line in queries.splitlines():
        if line.strip():
            rec = json.loads(line)
            texts[str(rec["_id"])] = rec["text"]
    missing = sorted(q for q in qrels if q not in texts)
    if missing:
        raise PublicSetError(f"judged queries with no text: {', '.join(missing[:5])}")
    _write_json(
        out / "questions.json",
        {
            "split": split,
            "queries": [{"id": q, "question": texts[q]} for q in sorted(qrels)],
            "qrels": {q: dict(sorted(v.items())) for q, v in sorted(qrels.items())},
            "skipped_empty_passages": skipped,
        },
    )
    return {"documents": written, "queries": len(qrels), "skipped_empty": skipped}


CONVERTERS = {"multihop-rag": convert_multihop, "beir": convert_beir}


# --- prepare ---------------------------------------------------------------------------


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _verified(tree: Path, digest: str) -> bool:
    marker = tree / VERIFIED
    return marker.is_file() and marker.read_text().strip() == digest


def _intact(tree: Path) -> bool:
    recorded = tree / TREE
    return recorded.is_file() and recorded.read_text().strip() == tree_sha256(tree)


def problem(tree: Path, digest: str) -> str | None:
    """Why a prepared tree can't be used, or None."""
    if not tree.is_dir():
        return "it isn't prepared"
    if not _verified(tree, digest):
        return "its download isn't the pinned one"
    if not _intact(tree):
        return "its files changed since they were converted"
    return None


@contextlib.contextmanager
def _cache_locked():
    """The lock corpus.py takes on demo/.corpus/, so a seed and a harness run never
    repair or replace the same tree at once."""
    CACHE.mkdir(parents=True, exist_ok=True)
    fd = os.open(CACHE, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _download(url: str, dest: Path) -> None:
    try:
        with urllib.request.urlopen(url, timeout=300) as resp, open(dest, "wb") as out:
            shutil.copyfileobj(resp, out)
    except (urllib.error.URLError, OSError) as exc:
        raise PublicSetError(f"download of {url} failed: {exc}") from exc


def prepare(spec: str, manifest: dict | None = None) -> Path:
    name, version, entry, pinned = resolve(spec, manifest)
    if entry.get("acknowledge") and os.environ.get("BENCH_ACCEPT_LICENCE") != name:
        print(licence_terms(name, entry), file=sys.stderr)
        raise PublicSetError(f"{name} needs BENCH_ACCEPT_LICENCE={name}")
    with _cache_locked():
        return _prepare_locked(name, version, entry, pinned)


def _prepare_locked(name: str, version: str, entry: dict, pinned: dict) -> Path:
    dest = tree_path(name, version)
    digest = sources_digest(pinned)
    why = problem(dest, digest)
    if why is None:
        say(f"{name}@{version}: verified copy in demo/.corpus/public/{dest.name}")
        return dest
    if dest.exists():
        say(f"{name}@{version}: {why}; downloading and converting again")
    PUBLIC.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=f".{dest.name}.", dir=PUBLIC))
    try:
        files: dict[str, Path] = {}
        for fname, pin in sorted(pinned["files"].items()):
            target = work / "sources" / fname
            target.parent.mkdir(parents=True, exist_ok=True)
            say(f"{name}@{version}: downloading {pin['url']}")
            _download(pin["url"], target)
            actual = _sha256(target)
            if actual != pin["sha256"]:
                raise PublicSetError(
                    f"checksum mismatch for {fname}: expected {pin['sha256']}, got {actual}. "
                    "The download was deleted; nothing was converted."
                )
            files[fname] = target
        tree = work / dest.name
        tree.mkdir()
        counts = CONVERTERS[entry["format"]](files, tree)
        _write_json(tree / "set.json", {"name": name, "version": version, **counts})
        (tree / TREE).write_text(tree_sha256(tree) + "\n")
        (tree / VERIFIED).write_text(digest + "\n")
        if dest.exists():
            aside = Path(tempfile.mkdtemp(prefix=f".{dest.name}.stale.", dir=PUBLIC))
            dest.rename(aside / "old")
            shutil.rmtree(aside, ignore_errors=True)
        tree.rename(dest)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    say(f"{name}@{version}: checksums verified, converted to demo/.corpus/public/{dest.name}")
    return dest


def document_count(tree: Path) -> int:
    return sum(1 for p in (tree / "docs").iterdir() if p.is_file())


def _checked(spec: str) -> tuple[str, str, Path]:
    name, version, _, pinned = resolve(spec)
    tree = tree_path(name, version)
    why = problem(tree, sources_digest(pinned))
    if why:
        raise PublicSetError(
            f"{name}@{version} can't be used: {why}; run `make demo-seed PUBLIC_SET={spec}`"
        )
    return name, version, tree


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[1] not in ("prepare", "count", "check"):
        print(__doc__, file=sys.stderr)
        return 2
    cmd, spec = argv[1], argv[2]
    try:
        if cmd == "prepare":
            name, version, _, _ = resolve(spec)
            tree = prepare(spec)
            assignments = {
                "PUBLIC_NAME": name,
                "PUBLIC_LABEL": f"{name}@{version}",
                "PUBLIC_REL": f"public/{tree.name}",
                "PUBLIC_COUNT": str(document_count(tree)),
            }
            for key, value in assignments.items():
                print(f"{key}={shlex.quote(value)}")
        elif cmd == "count":
            print(document_count(_checked(spec)[2]))
        else:
            _checked(spec)
    except PublicSetError as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
