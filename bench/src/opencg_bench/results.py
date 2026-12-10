"""Run folders: conversation records, the manifest and copied inputs (design D10, D11, D14).

A run folder holds everything a re-score needs, so `bench-report` never reads
the stack or the working tree:

    bench/results/<run-id>/
      manifest.json         git SHA, run start, configuration hash, corpus, models...
      conversations.jsonl   one record per conversation attempt, appended
      inputs/               copies of hypotheses.yaml, prices.yaml, config.yaml,
                            leakterms.py and personas.json, hashed in the manifest
"""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from opencg_bench.settings import BENCH, DEMO

RESULTS = BENCH / "results"

# Missing reasons that a retry may rerun once (D10). Everything else is model
# behaviour (refusal, unparseable, call_limit) and is never retried.
TRANSIENT_REASONS = frozenset({"rate_limit", "timeout", "server_error", "connection_error"})

# Files every run copies, by their name in the run folder (D11).
INPUT_FILES = {
    "hypotheses.yaml": BENCH / "hypotheses.yaml",
    "prices.yaml": BENCH / "prices.yaml",
    "config.yaml": BENCH / "config.yaml",
    "leakterms.py": DEMO / "scripts" / "leakterms.py",
    "personas.json": DEMO / "personas.json",
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class Key:
    question: str
    identity: str
    arm: str
    model: str
    run: int

    def as_tuple(self) -> tuple:
        return (self.question, self.identity, self.arm, self.model, self.run)

    @classmethod
    def of(cls, record: dict) -> Key:
        return cls(
            record["question"], record["identity"], record["arm"], record["model"], record["run"]
        )


class RunStore:
    def __init__(self, run_id: str, root: Path | None = None) -> None:
        self.run_id = run_id
        self.dir = (root or RESULTS) / run_id
        self.conversations = self.dir / "conversations.jsonl"
        self.manifest_path = self.dir / "manifest.json"
        self.inputs = self.dir / "inputs"

    def create(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        self.inputs.mkdir(exist_ok=True)

    def claim(self) -> None:
        """Create a new run's folder, failing if it exists: two runs never share one."""
        self.dir.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.dir.mkdir()
        except FileExistsError:
            raise FileExistsError(f"the run folder {self.dir} already exists") from None
        self.inputs.mkdir()

    # --- records -------------------------------------------------------------------

    def append(self, record: dict) -> None:
        with open(self.conversations, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, sort_keys=True, ensure_ascii=False) + "\n")

    def records(self) -> Iterator[dict]:
        if not self.conversations.is_file():
            return
        with open(self.conversations, encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    yield json.loads(line)

    def latest(self) -> dict[Key, dict]:
        """The last attempt per conversation key (a retry follows its first attempt)."""
        out: dict[Key, dict] = {}
        for rec in self.records():
            out[Key.of(rec)] = rec
        return out

    def attempts(self) -> dict[Key, list[dict]]:
        """Every attempt per conversation key, in the order they ran."""
        out: dict[Key, list[dict]] = {}
        for rec in self.records():
            out.setdefault(Key.of(rec), []).append(rec)
        return out

    def todo(self, planned: list[Key], retry_missing: bool = False) -> list[Key]:
        """Keys to run: those with no stored result, plus, with `retry_missing`,
        those missing for a transient reason that haven't been retried yet (D10)."""
        done = self.latest()
        out: list[Key] = []
        for key in planned:
            rec = done.get(key)
            if rec is None:
                out.append(key)
            elif (
                retry_missing
                and rec.get("outcome") == "missing"
                and rec.get("missing_reason") in TRANSIENT_REASONS
                and int(rec.get("attempt", 1)) < 2
            ):
                out.append(key)
        return out

    # --- manifest and inputs -------------------------------------------------------

    def write_manifest(self, manifest: dict) -> None:
        self.manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")

    def manifest(self) -> dict:
        return json.loads(self.manifest_path.read_text())

    def copy_inputs(self, files: dict[str, Path] | None = None) -> dict[str, str]:
        """Copy the run's input files; return {name: sha256}. Missing files are skipped."""
        self.create()
        hashes: dict[str, str] = {}
        for name, src in (files or INPUT_FILES).items():
            if src.is_file():
                shutil.copyfile(src, self.inputs / name)
                hashes[name] = sha256_file(self.inputs / name)
        return hashes
