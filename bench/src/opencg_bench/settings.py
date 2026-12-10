"""Paths, endpoints and run configuration (design D1, D2 check 5).

Endpoints come from the `OPENCG__*__HOST_PORT` settings, read from the process
environment first and then from the repository's `.env`. Only the keys asked for
are read from `.env`; nothing else in it is loaded, logged or stored.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

BENCH = Path(__file__).resolve().parents[2]
ROOT = BENCH.parent
DEMO = ROOT / "demo"
# Pinned corpus releases, downloaded and verified by `make demo-seed CORPUS=...`.
CORPUS_CACHE = DEMO / ".corpus"


def read_env(keys: list[str], dotenv: Path | None = None) -> dict[str, str]:
    """Values for `keys`: the environment first, then the last `KEY=` line in `.env`.

    Surrounding quotes are stripped, as `demo/scripts/common.sh`'s `cfg` does.
    Keys not found are absent from the result.
    """
    out: dict[str, str] = {}
    for key in keys:
        if os.environ.get(key):
            out[key] = os.environ[key]
    missing = [k for k in keys if k not in out]
    path = dotenv if dotenv is not None else ROOT / ".env"
    if not missing or not path.is_file():
        return out
    wanted = set(missing)
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        key, _, value = line.partition("=")
        key = key.strip()
        if key not in wanted:
            continue
        value = value.strip().rstrip("\r")
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if value:
            out[key] = value
    return out


@dataclass(frozen=True)
class Endpoints:
    mcp_url: str
    qdrant_url: str
    ollama_url: str
    keycloak_issuer: str
    postgres_dsn: str

    @property
    def token_url(self) -> str:
        return f"{self.keycloak_issuer}/protocol/openid-connect/token"


ENDPOINT_KEYS = [
    "OPENCG__MCP__HOST_PORT",
    "OPENCG__QDRANT__HOST_PORT",
    "OPENCG__OLLAMA__HOST_PORT",
    "OPENCG__POSTGRES__HOST_PORT",
    "OPENCG__POSTGRES__USER",
    "OPENCG__POSTGRES__PASSWORD",
    "OPENCG__POSTGRES__DB",
    "OPENCG__KEYCLOAK__HOST_PORT",
    "OPENCG__KEYCLOAK__PUBLIC_URL",
]


def endpoints(dotenv: Path | None = None) -> Endpoints:
    """Host URLs with the compose defaults (MCP 8181, Qdrant 6333, Ollama 11435, Postgres 5432)."""
    env = read_env(ENDPOINT_KEYS, dotenv)
    kc = env.get(
        "OPENCG__KEYCLOAK__PUBLIC_URL",
        f"http://localhost:{env.get('OPENCG__KEYCLOAK__HOST_PORT', '8380')}",
    ).rstrip("/")
    user = env.get("OPENCG__POSTGRES__USER", "opencg")
    password = env.get("OPENCG__POSTGRES__PASSWORD", "opencg")
    db = env.get("OPENCG__POSTGRES__DB", "opencg")
    pg_port = env.get("OPENCG__POSTGRES__HOST_PORT", "5432")
    return Endpoints(
        mcp_url=f"http://localhost:{env.get('OPENCG__MCP__HOST_PORT', '8181')}/mcp",
        qdrant_url=f"http://localhost:{env.get('OPENCG__QDRANT__HOST_PORT', '6333')}",
        ollama_url=f"http://localhost:{env.get('OPENCG__OLLAMA__HOST_PORT', '11435')}",
        keycloak_issuer=f"{kc}/realms/opencg",
        postgres_dsn=f"postgresql://{user}:{password}@localhost:{pg_port}/{db}",
    )


def load_yaml(path: Path) -> Any:
    return yaml.safe_load(path.read_text())


def plan_models(cfg: dict) -> list[str]:
    """The pre-registered plan's model keys, also the default model set. A configuration
    without `plan_models` (a run folder from before the setting) plans every model."""
    models = cfg.get("models") or {}
    plan = list(cfg.get("plan_models") or models)
    unknown = [m for m in plan if m not in models]
    if not plan or unknown:
        raise ValueError(
            f"plan_models must name models in bench/config.yaml's models: {plan or '[]'}"
        )
    return plan


# openCG's own overrides of the retrieval settings, as its services read them (the
# environment, then `.env`, over `opencg.yaml`), so A2 and A2b match the live A3.
RETRIEVAL_ENV = {
    "default_top_k": ("OPENCG__RETRIEVAL__DEFAULT_TOP_K", int),
    "default_token_budget": ("OPENCG__RETRIEVAL__DEFAULT_TOKEN_BUDGET", int),
    "tokens_per_char": ("OPENCG__RETRIEVAL__TOKENS_PER_CHAR", float),
    "collection_prefix": ("OPENCG__QDRANT__COLLECTION_PREFIX", str),
    "embedding_model": ("OPENCG__OLLAMA__EMBEDDING_MODEL", str),
}


def load_config(path: Path | None = None, dotenv: Path | None = None) -> dict:
    """`bench/config.yaml`, with openCG's retrieval defaults: an explicit value in
    `bench/config.yaml`, else openCG's `OPENCG__*` override, else `opencg.yaml`."""
    cfg = load_yaml(path or BENCH / "config.yaml")
    opencg = load_yaml(ROOT / "opencg.yaml")
    retrieval = opencg.get("retrieval", {})
    env = read_env([name for name, _ in RETRIEVAL_ENV.values()], dotenv)
    cfg.setdefault("retrieval", {})
    for key, (name, cast) in RETRIEVAL_ENV.items():
        if name in env:
            try:
                cfg["retrieval"].setdefault(key, cast(env[name]))
            except ValueError as exc:
                raise ValueError(f"{name}={env[name]!r} is not a valid {cast.__name__}") from exc
    cfg["retrieval"].setdefault("default_top_k", retrieval.get("default_top_k", 20))
    cfg["retrieval"].setdefault("default_token_budget", retrieval.get("default_token_budget", 4000))
    cfg["retrieval"].setdefault("tokens_per_char", retrieval.get("tokens_per_char", 0.25))
    cfg["retrieval"].setdefault(
        "collection_prefix", opencg.get("qdrant", {}).get("collection_prefix", "default__")
    )
    cfg["retrieval"].setdefault(
        "embedding_model",
        opencg.get("providers", {}).get("embeddings", {}).get("model")
        or opencg.get("ollama", {}).get("embedding_model", "nomic-embed-text"),
    )
    return cfg
