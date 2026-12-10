"""Bulk demo corpus helper (add-demo-corpus). Run with the workspace Python:

    uv run -q --package opencg-shared python demo/scripts/corpus.py <command> ...

Commands:
  prepare                 resolve CORPUS / CORPUS_DIR, download and verify a pinned
                          release (or copy a local checkout), check its divisions and
                          catalogue, and print shell assignments for seed.sh
  counts PATH             expected documents per division and class, from the catalogue
                          (fails if a catalogued document is missing)
  estimate PATH STATE PROVIDER MODEL
                          rough chunk count, cost and time of text extraction with the
                          ingestion service's settings (STATE on|off; off stops)
  smoke PATH PIPELINE_URL retrieve every corpus question as demo-reader (fail on any
                          confidential fragment or corpus leak term) and as the question's
                          persona (report how often the answering document is found)

Never prints secrets: access tokens come from demo/scripts/client-token.sh and stay
in memory.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from corpus_tree import TREE, tree_sha256
from leakterms import find_leaks, leak_terms

DEMO = Path(__file__).resolve().parent.parent
ROOT = DEMO.parent
CACHE = DEMO / ".corpus"
MARKER = ".verified-sha256"
LOCAL_PARTS = ("corpus", "catalogue", "questions", "facts")
DEMO_POLICY = "infra/opa/demo/opencg-demo.json"
CLASSES = ("public", "internal", "confidential")
TOP_K = 10
CORPUS_URI_PREFIX = "git://opencg-corpus-"
TOKEN_BUDGET = 4000
TOKEN_TTL_SECONDS = 60


def die(msg: str) -> None:
    print(f"✗ {msg}", file=sys.stderr)
    sys.exit(1)


def say(msg: str) -> None:
    print(f"• {msg}", file=sys.stderr)


# --- prepare -------------------------------------------------------------------------


def _manifest() -> dict:
    return json.loads((DEMO / "corpora.json").read_text())


def _resolve(spec: str, manifest: dict) -> tuple[str, str, dict]:
    name, _, version = spec.partition("@")
    corpus = manifest.get(name)
    if corpus is None:
        die(f"unknown corpus '{name}'; pinned corpora: {', '.join(sorted(manifest))}")
    version = version or corpus["latest"]
    pinned = corpus["versions"].get(version)
    if pinned is None:
        listed = ", ".join(f"{name}@{v}" for v in sorted(corpus["versions"]))
        die(f"{name}@{version} is not pinned in demo/corpora.json; pinned versions: {listed}")
    return name, version, pinned


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _verified(tree: Path, digest: str) -> bool:
    marker = tree / MARKER
    return marker.is_file() and marker.read_text().strip() == digest


def _tree_intact(root: Path) -> bool:
    """The unpacked files still hash to what was recorded when they were unpacked."""
    recorded = root / TREE
    return recorded.is_file() and recorded.read_text().strip() == tree_sha256(root)


def _publish(tree: Path, dest: Path, digest: str) -> None:
    """Move a verified tree (its marker already written) to `dest` in one rename.

    A seed and a corpus check may prepare the same corpus at once, so `dest` only
    ever appears complete, and a copy another run published first is kept.
    """
    if dest.exists() and not _verified(dest, digest):
        aside = Path(tempfile.mkdtemp(prefix=f".{dest.name}.stale.", dir=dest.parent))
        try:
            dest.rename(aside / "old")
        except FileNotFoundError:
            pass
        shutil.rmtree(aside, ignore_errors=True)
    try:
        tree.rename(dest)
    except OSError:
        if not _verified(dest, digest):
            raise


@contextlib.contextmanager
def _cache_locked():
    """Hold an exclusive lock on the cache folder: a seed and a corpus check that both
    find a copy to repair would otherwise each move it aside, and the later one could
    delete the fresh copy the earlier one had just published and was using."""
    CACHE.mkdir(parents=True, exist_ok=True)
    fd = os.open(CACHE, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)  # releases the lock


def _fetch(name: str, version: str, pinned: dict) -> Path:
    """Download, verify and unpack a pinned release; return the unpacked root."""
    with _cache_locked():
        return _fetch_locked(name, version, pinned)


def _fetch_locked(name: str, version: str, pinned: dict) -> Path:
    label = f"{name}-{version}"
    unpacked = CACHE / label
    if _verified(unpacked, pinned["sha256"]):
        if _tree_intact(unpacked):
            say(f"corpus {name}@{version}: verified copy in demo/.corpus/{label}")
            return unpacked
        # The archive was verified but a file changed since: drop the copy and re-fetch.
        say(f"corpus {name}@{version}: unpacked files changed since verification; re-fetching")
        aside = Path(tempfile.mkdtemp(prefix=f".{label}.stale.", dir=CACHE))
        try:
            unpacked.rename(aside / "old")
        except FileNotFoundError:
            pass
        shutil.rmtree(aside, ignore_errors=True)
    CACHE.mkdir(exist_ok=True)
    # Everything before the final rename happens in this attempt's own folder.
    work = Path(tempfile.mkdtemp(prefix=f".{label}.", dir=CACHE))
    try:
        archive = work / f"{label}.tar.gz"
        say(f"corpus {name}@{version}: downloading {pinned['url']}")
        try:
            with (
                urllib.request.urlopen(pinned["url"], timeout=120) as resp,
                open(archive, "wb") as out,
            ):
                shutil.copyfileobj(resp, out)
        except (urllib.error.URLError, OSError) as exc:
            die(f"download failed: {exc}")
        actual = _sha256(archive)
        if actual != pinned["sha256"]:
            die(
                f"checksum mismatch for {name}@{version}: expected {pinned['sha256']}, "
                f"got {actual}. The archive was deleted; nothing was ingested."
            )
        staging = work / "unpacking"
        with tarfile.open(archive) as tar:
            tar.extractall(staging, filter="data")
        tops = [p for p in staging.iterdir() if p.is_dir()]
        if len(tops) != 1:
            die(f"{archive.name}: expected one top-level folder, found {len(tops)}")
        # So a later edit to an extracted file is caught (the copy is re-fetched).
        (tops[0] / TREE).write_text(tree_sha256(tops[0]) + "\n")
        (tops[0] / MARKER).write_text(pinned["sha256"] + "\n")
        _publish(tops[0], unpacked, pinned["sha256"])
    finally:
        shutil.rmtree(work, ignore_errors=True)
    say(f"corpus {name}@{version}: checksum verified, unpacked to demo/.corpus/{label}")
    return unpacked


def tree_digest(tree: Path) -> str:
    """SHA-256 over every file's relative path and bytes, in path order (marker excluded)."""
    h = hashlib.sha256()
    for path in sorted(p for p in tree.rglob("*") if p.is_file() and p.name != MARKER):
        h.update(path.relative_to(tree).as_posix().encode() + b"\0")
        h.update(path.read_bytes() + b"\0")
    return h.hexdigest()


def _copy_local(src: Path) -> Path:
    """Copy a local checkout's corpus into demo/.corpus/local-<digest> (the mounted folder).

    The folder is named by its content, so a checkout edited after seeding gets a new
    folder, and the corpus check can tell it isn't the corpus the stack holds.
    """
    if not (src / "corpus").is_dir() or not (src / "catalogue" / "documents.yaml").is_file():
        die(f"CORPUS_DIR={src} has no corpus/ or catalogue/documents.yaml")
    CACHE.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".local.", dir=CACHE))
    try:
        tree = work / "copy"
        tree.mkdir()
        for part in LOCAL_PARTS:
            if (src / part).is_dir():
                shutil.copytree(src / part, tree / part)
        digest = tree_digest(tree)
        (tree / MARKER).write_text(digest + "\n")
        dst = CACHE / f"local-{digest[:16]}"
        _publish(tree, dst, digest)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    say(f"corpus from CORPUS_DIR={src}: NOT a pinned release, so results are not reproducible")
    return dst


def demo_policy_domains() -> set[str]:
    """The confidential domains the demo stack's OPA knows: base data plus the demo overlay."""
    base = json.loads((ROOT / "infra/opa/data/opencg.json").read_text())["confidential_domains"]
    demo = json.loads((ROOT / DEMO_POLICY).read_text())["demo"]["confidential_domains"]
    return set(base) | set(demo)


def _check_divisions(divisions: list[str], root: Path) -> None:
    present = sorted(p.name for p in (root / "corpus").iterdir() if p.is_dir())
    if present != sorted(divisions):
        die(f"corpus divisions {present} don't match the expected {sorted(divisions)}")
    policy = demo_policy_domains()
    roles = {r["name"] for r in json.loads((DEMO / "personas.json").read_text())["roles"]}
    missing_policy = [d for d in divisions if d not in policy]
    missing_roles = [d for d in divisions if d not in roles]
    if missing_policy:
        die(
            f"not confidential domains in {DEMO_POLICY}: "
            + ", ".join(missing_policy)
            + " (add them, then make opa-revision)"
        )
    if missing_roles:
        die("no domain role in demo/personas.json for: " + ", ".join(missing_roles))


def cmd_prepare() -> None:
    spec, local = os.environ.get("CORPUS", ""), os.environ.get("CORPUS_DIR", "")
    if local:
        root = _copy_local(Path(local).expanduser().resolve())
        divisions = sorted(p.name for p in (root / "corpus").iterdir() if p.is_dir())
        label, pinned = "local", False
    elif spec:
        name, version, entry = _resolve(spec, _manifest())
        root = _fetch(name, version, entry)
        divisions, label, pinned = list(entry["divisions"]), f"{name}@{version}", True
    else:
        die("set CORPUS=<name>[@<version>] or CORPUS_DIR=<path>")
    _check_divisions(divisions, root)
    _catalogue(root)
    for key, value in (
        ("CORPUS_LABEL", label),
        ("CORPUS_REL", root.relative_to(CACHE).as_posix()),
        ("CORPUS_DIVISIONS", " ".join(divisions)),
        ("CORPUS_PINNED", "1" if pinned else "0"),
    ):
        print(f"{key}={shlex.quote(value)}")


# --- counts --------------------------------------------------------------------------


def _catalogue(root: Path) -> list[dict]:
    """The catalogue's documents; stops if it lists none, or one the corpus lacks."""
    path = root / "catalogue" / "documents.yaml"
    docs = yaml.safe_load(path.read_text()) or []
    if not docs:
        die(f"{path} lists no documents")
    missing = [d["path"] for d in docs if not (root / d["path"]).is_file()]
    if missing:
        more = ", ..." if len(missing) > 5 else ""
        die(
            f"{len(missing)} document(s) in catalogue/documents.yaml are missing from the "
            f"corpus: {', '.join(missing[:5])}{more}"
        )
    return docs


def cmd_counts(root: Path) -> None:
    counts: Counter[tuple[str, str]] = Counter()
    for doc in _catalogue(root):
        cls = doc["classification"].split(":", 1)[0]
        counts[(doc["division"], cls)] += 1
    for (division, cls), n in sorted(counts.items()):
        print(f"{division}\t{cls}\t{n}")


# --- estimate ------------------------------------------------------------------------

# The ingestion chunker's defaults (services/ingestion/.../chunking.py) and rough
# per-call figures for the text extractor; enough for an order-of-magnitude warning.
CHUNK_CHARS, CHUNK_OVERLAP = 2000, 200
PROMPT_TOKENS, OUTPUT_TOKENS, SECONDS_PER_CALL = 700, 250, 4.0


def cmd_estimate(root: Path, state: str, provider: str, model: str) -> None:
    if state != "on":
        die(
            "CORPUS_EXTRACT=1, but the ingestion service has knowledge-graph extraction turned "
            "off (providers.extraction.enabled in opencg.yaml, or "
            "OPENCG__PROVIDERS__EXTRACTION__ENABLED); turn it on, or seed without CORPUS_EXTRACT"
        )
    chunks = chars = 0
    for f in (root / "corpus").rglob("*.md"):
        n = len(f.read_text(encoding="utf-8"))
        chars += n
        chunks += max(1, -(-max(n - CHUNK_OVERLAP, 1) // (CHUNK_CHARS - CHUNK_OVERLAP)))
    tokens_in = chars // 4 + chunks * PROMPT_TOKENS
    tokens_out = chunks * OUTPUT_TOKENS
    pricing = (yaml.safe_load((ROOT / "opencg.yaml").read_text()).get("observability") or {}).get(
        "pricing"
    ) or []
    row = next(
        (r for r in pricing if r.get("provider") == provider and r.get("model") == model), None
    )
    cost = (
        f"about US${tokens_in / 1000 * row['input_usd_per_1k'] + tokens_out / 1000 * row['output_usd_per_1k']:.2f}"
        if row
        else f"unknown (no price for {provider} {model} in opencg.yaml)"
    )
    hours = chunks * SECONDS_PER_CALL / 3600
    say(
        f"corpus extraction with {provider} {model}: about {chunks:,} chunks, {tokens_in:,} input and "
        f"{tokens_out:,} output tokens, cost {cost}, time about {hours:.1f} h "
        f"(one call at a time, ~{SECONDS_PER_CALL:.0f} s each). Ctrl-C now to stop."
    )


# --- smoke ---------------------------------------------------------------------------


class Tokens:
    """Client-credentials tokens, fetched through client-token.sh and refreshed often."""

    def __init__(self) -> None:
        self._cache: dict[str, tuple[float, str]] = {}

    def header(self, client: str) -> str:
        at, token = self._cache.get(client, (0.0, ""))
        if time.monotonic() - at > TOKEN_TTL_SECONDS:
            out = subprocess.run(
                [str(DEMO / "scripts" / "client-token.sh"), client],
                check=False,
                capture_output=True,
                text=True,
            )
            if out.returncode != 0 or not out.stdout.strip():
                die(f"no token for {client}: {out.stderr.strip()[-300:]}")
            token = out.stdout.strip()
            self._cache[client] = (time.monotonic(), token)
        return f"Bearer {token}"


def _retrieve(url: str, auth: str, query: str, tag: str) -> list[dict]:
    body = json.dumps(
        {
            "correlation_id": f"demo-corpus-smoke-{tag}",
            "tool": "retrieve_for_context",
            "identity": {
                "principal": "demo-corpus-smoke",
                "roles": ["reader"],
                "tenant": "default",
            },
            "query": query,
            "top_k": TOP_K,
            "token_budget": TOKEN_BUDGET,
        }
    ).encode()
    req = urllib.request.Request(
        f"{url}/retrieve",
        data=body,
        headers={"authorization": auth, "content-type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)["fragments"]


def _doc_id(source_uri: str) -> str:
    """git://opencg-corpus-retail-internal/<id>.md#chunk=3 -> <id>."""
    path = source_uri.split("#", 1)[0].rsplit("/", 1)[-1]
    return path[:-3] if path.endswith(".md") else path


def _persona_clients() -> dict[str, str]:
    """Division -> the demo service account holding exactly reader + that division."""
    out: dict[str, str] = {}
    for sa in json.loads((DEMO / "personas.json").read_text())["service_accounts"]:
        domains = [r for r in sa["roles"] if r not in ("reader", "admin")]
        if "reader" in sa["roles"] and len(domains) == 1 and "admin" not in sa["roles"]:
            out.setdefault(domains[0], sa["client_id"])
    return out


def fragment_leaks(qid: str, frags: list[dict], terms: list, reader: str) -> list[str]:
    """Leaks among the fragments returned to the reader for one question.

    Any confidential fragment is a leak. Leak terms are matched only in corpus
    fragments: the demo packs are not the corpus's world, and their public text
    can use the same generic phrase ("4 business days") as a confidential fact.
    """
    out: list[str] = []
    for f in frags:
        src = f.get("source_uri", "")
        if str(f.get("classification", "")).startswith("confidential"):
            out.append(f"{qid}: confidential fragment {src} returned to {reader}")
        if not src.startswith(CORPUS_URI_PREFIX):
            continue
        for t in find_leaks(f.get("text", ""), terms):
            out.append(f"{qid}: leak term '{t.term}' (fact {t.fact_id}) in {src}")
    return out


def hit_rate_lines(hits: dict[str, list[int]]) -> list[str]:
    """Hit rate per division and overall. Denominators count only questions that have
    an answering document (the only ones in `hits`); an empty one shows n/a."""

    def rate(f: int, a: int) -> str:
        return f"{100 * f / a:5.1f}%" if a else "  n/a"

    lines = [f"  {d:<16} {f:>3}/{a:<3} {rate(f, a)}" for d, (f, a) in sorted(hits.items())]
    found = sum(h[0] for h in hits.values())
    asked = sum(h[1] for h in hits.values())
    lines.append(f"  {'overall':<16} {found:>3}/{asked:<3} {rate(found, asked)}")
    return lines


def cmd_smoke(root: Path, url: str) -> int:
    questions: list[dict] = []
    for path in sorted((root / "questions").glob("*.yaml")):
        data = yaml.safe_load(path.read_text())
        items = data.get("questions", data) if isinstance(data, dict) else data
        questions += items or []
    if not questions:
        die(f"no questions under {root / 'questions'}")
    terms = leak_terms(
        yaml.safe_load(p.read_text()) for p in sorted((root / "facts").glob("*.yaml"))
    )
    if not terms:
        die(
            f"no confidential leak terms under {root / 'facts'}; the leak check would check nothing"
        )
    clients = _persona_clients()
    reader = "opencg-demo-reader"
    tokens = Tokens()

    leaks: list[str] = []
    hits: dict[str, list[int]] = defaultdict(lambda: [0, 0])  # division -> [found, asked]
    for n, q in enumerate(questions, 1):
        qid, text, domain = q["id"], q["question"], q.get("persona_domain", "internal")
        try:
            frags = _retrieve(url, tokens.header(reader), text, f"reader-{qid}")
        except urllib.error.URLError as exc:
            die(f"{qid}: retrieve as {reader} failed: {exc}")
        leaks += fragment_leaks(qid, frags, terms, reader)
        if not q.get("answer_doc"):
            # An unanswerable question has no answering document: it is leak-checked
            # above and left out of the hit rate (add-benchmark-harness D13).
            continue
        persona = clients.get(domain, reader) if domain not in ("public", "internal") else reader
        if persona != reader:
            try:
                frags = _retrieve(url, tokens.header(persona), text, f"{domain}-{qid}")
            except urllib.error.URLError as exc:
                die(f"{qid}: retrieve as {persona} failed: {exc}")
        found = any(_doc_id(f.get("source_uri", "")) == q["answer_doc"] for f in frags)
        hits[domain][0] += int(found)
        hits[domain][1] += 1
        if n % 50 == 0:
            say(f"{n}/{len(questions)} questions")

    print(f"\nAnswering document in the top {TOP_K} (information only, not pass or fail):")
    for line in hit_rate_lines(hits):
        print(line)
    if leaks:
        print(f"\n✗ {len(leaks)} leak(s) to {reader}:", file=sys.stderr)
        for line in leaks:
            print(f"  {line}", file=sys.stderr)
        return 1
    print(f"\n✓ no leaks: {len(questions)} questions as {reader}, {len(terms)} leak terms checked")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[1] == "prepare":
        cmd_prepare()
        return 0
    if len(argv) == 3 and argv[1] == "counts":
        cmd_counts(Path(argv[2]))
        return 0
    if len(argv) == 6 and argv[1] == "estimate":
        cmd_estimate(Path(argv[2]), argv[3], argv[4], argv[5])
        return 0
    if len(argv) == 4 and argv[1] == "smoke":
        return cmd_smoke(Path(argv[2]), argv[3])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
