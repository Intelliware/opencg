"""Run provenance: git state, the clean-tree check and the configuration hash (D2, D15).

The configuration hash names a stack independently of its commit:
- the git tree hashes of services/, packages/, infra/ and opencg.yaml;
- the stack's effective environment from `docker compose config` (with every
  overlay the demo stack uses), secrets redacted before hashing;
- the local embedding model's digest from the stack's Ollama;
- the OPA policy revision;
- each base arm's answer channel (`answer_channels`: the `submit_answer` tool or
  structured output).
None of the inputs is printed or stored; only the hash is.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from collections.abc import Callable
from pathlib import Path

from opencg_bench.settings import ROOT

# Paths that must be clean for a publishable run (D2 check 6).
CLEAN_PATHS = [
    "services",
    "packages",
    "infra",
    "bench",
    "opencg.yaml",
    "demo/scripts/leakterms.py",
    "demo/personas.json",
]
TREE_PATHS = ["services", "packages", "infra", "opencg.yaml"]

COMPOSE_FILES = [
    "infra/compose/docker-compose.yml",
    "infra/compose/docker-compose.oidc.yml",
    "infra/compose/docker-compose.demo.yml",
]

_SECRET_KEY = re.compile(r"(SECRET|PASSWORD|PASSWD|TOKEN|API_KEY|APIKEY|PRIVATE|CREDENTIAL)", re.I)


def git(*args: str, cwd: Path = ROOT) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def head_sha(cwd: Path = ROOT) -> str:
    return git("rev-parse", "HEAD", cwd=cwd)


def dirty_paths(cwd: Path = ROOT, paths: list[str] | None = None) -> list[str]:
    """Uncommitted changes (staged, unstaged or untracked) under the clean paths."""
    out = subprocess.run(
        ["git", "status", "--porcelain", "--", *(paths or CLEAN_PATHS)],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout  # not stripped: the two status columns may start with a space
    return [line[3:] for line in out.splitlines() if line.strip()]


def tree_hashes(cwd: Path = ROOT) -> dict[str, str]:
    return {p: git("rev-parse", f"HEAD:{p}", cwd=cwd) for p in TREE_PATHS}


def redact_compose(config_text: str) -> str:
    """`docker compose config` output with every secret-looking value replaced."""
    lines = []
    for raw in config_text.splitlines():
        m = re.match(r"^(\s*-?\s*)([A-Za-z0-9_.\-]+)(\s*[:=]\s*)(.*)$", raw)
        if m and _SECRET_KEY.search(m.group(2)) and m.group(4).strip():
            lines.append(f"{m.group(1)}{m.group(2)}{m.group(3)}<redacted>")
        else:
            lines.append(raw)
    return "\n".join(lines)


def compose_config_command(cwd: Path = ROOT) -> list[str]:
    """`docker compose config` with the env files the demo stack starts with, so the
    rendered values (the retrieval switches among them) are the running stack's.
    Each env file is passed only when it exists: Compose exits on a missing one."""
    cmd = ["docker", "compose"]
    for f in COMPOSE_FILES:
        cmd += ["-f", f]
    for env_file in (".env", ".env.keycloak"):
        if (cwd / env_file).is_file():
            cmd += ["--env-file", env_file]
    return [*cmd, "--profile", "dev", "--profile", "idp", "config"]


def compose_config(cwd: Path = ROOT) -> str:
    """The demo stack's effective compose configuration. Read-only: starts nothing."""
    out = subprocess.run(
        compose_config_command(cwd), cwd=cwd, check=True, capture_output=True, text=True
    )
    return redact_compose(out.stdout)


def opa_revision(cwd: Path = ROOT) -> str:
    data = json.loads((cwd / "infra" / "opa" / "data" / "opencg.json").read_text())
    return str(data.get("meta", {}).get("revision", ""))


def configuration_hash(
    *,
    trees: dict[str, str],
    compose_redacted: str,
    embedding_digest: str,
    opa_rev: str,
    answer_channels: dict[str, str],
) -> str:
    h = hashlib.sha256()
    for part in (
        json.dumps(trees, sort_keys=True),
        compose_redacted,
        embedding_digest,
        opa_rev,
        json.dumps(answer_channels, sort_keys=True),
    ):
        h.update(part.encode())
        h.update(b"\0")
    return h.hexdigest()


def stack_configuration_hash(
    embedding_digest: str,
    answer_channels: dict[str, str],
    cwd: Path = ROOT,
    compose: Callable[[Path], str] = compose_config,
) -> str:
    """The stack's configuration and each arm's answer channel (D4, D15)."""
    return configuration_hash(
        trees=tree_hashes(cwd),
        compose_redacted=compose(cwd),
        embedding_digest=embedding_digest,
        opa_rev=opa_revision(cwd),
        answer_channels=answer_channels,
    )
