#!/usr/bin/env python3
"""Check the rendered `local-prod` compose config (add-local-prod-profile, design D8).

Run by `make check-local-prod` (part of `make ci-static` and the CI `static`
job). Renders the base file plus the local-prod overlay with
`docker compose config --format json`, the committed env templates as the env
files, and a hostile shell (`HOSTILE`: every forced setting overridden),
then prints one line per problem and exits 1 if any. Needs the docker CLI, not a
running daemon, and never reads `.env*` files other than the two templates.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPOSE_FILES = ("infra/compose/docker-compose.yml", "infra/compose/docker-compose.local-prod.yml")
APP_TEMPLATE = ".env.local-prod.example"
KEYCLOAK_TEMPLATE = ".env.local-prod.keycloak.example"

# service -> container port it may publish
PUBLISHED = {"admin-ui": 3000, "mcp-server": 8080, "keycloak": 8080}
UNPUBLISHED = (
    "postgres",
    "qdrant",
    "valkey",
    "ollama",
    "otel-collector",
    "opa",
    "pipeline",
    "ingestion",
)
OPENCG_SERVICES = ("pipeline", "ingestion", "mcp-server", "admin-ui")
EMPTY_ON = ("pipeline", "ingestion", "mcp-server")  # the services that read these names
NEEDS_KEYCLOAK = OPENCG_SERVICES
OBSERVABILITY = ("prometheus", "tempo", "grafana", "loki", "promtail")
SOURCE_DIRS = ("services", "packages")
LOOPBACK = "127.0.0.1"
INTERNAL_URL = "http://keycloak:8080/realms/opencg"
# A hostile shell: every forced setting must survive it (render()).
HOSTILE = {
    "OPENCG__ENVIRONMENT": "dev",
    "OPENCG__AUTH__MODE": "none",
    "OPENCG__AUTH__API_KEYS_FILE": "/hostile/api-keys.json",
    "OPENCG__MCP__HTTP_TOKEN": "hostile-token",
    "OPENCG__AUTH__OIDC__ISSUER": "http://hostile.invalid/realms/opencg",
    "OPENCG__AUTH__OIDC__INTERNAL_URL": "http://hostile.invalid/realms/opencg",
}


def check(cfg: dict) -> list[str]:
    """One line per problem in a rendered compose config."""
    out: list[str] = []
    services = cfg.get("services") or {}
    for name in sorted(services):
        if any(o in name for o in OBSERVABILITY):
            out.append(f"{name}: observability service in local-prod")
    for name, svc in sorted(services.items()):
        if svc.get("env_file"):
            out.append(f"{name}: has env_file")
        for v in svc.get("volumes") or []:
            if v.get("type") != "bind":
                continue
            src = Path(str(v.get("source", "")))
            try:
                rel = src.resolve().relative_to(ROOT)
            except ValueError:
                continue
            if rel.parts and rel.parts[0] in SOURCE_DIRS:
                out.append(f"{name}: mounts source {rel}")
        ports = svc.get("ports") or []
        if name in PUBLISHED:
            if not ports:
                out.append(f"{name}: must publish its port")
            for p in ports:
                if int(p.get("target", 0)) != PUBLISHED[name]:
                    out.append(f"{name}: publishes unexpected container port {p.get('target')}")
                if p.get("host_ip") != LOOPBACK:
                    out.append(f"{name}: port {p.get('published')} is not bound to {LOOPBACK}")
        else:
            for p in ports:
                out.append(f"{name}: publishes host port {p.get('published')}")
    for name in UNPUBLISHED + tuple(PUBLISHED):
        if name not in services:
            out.append(f"{name}: service is missing")
    kc_hostname = ((services.get("keycloak") or {}).get("environment") or {}).get("KC_HOSTNAME")
    if not kc_hostname:
        out.append("keycloak: KC_HOSTNAME must be set")
    want_oidc = {
        "OPENCG__AUTH__OIDC__ISSUER": f"{kc_hostname}/realms/opencg",
        "OPENCG__AUTH__OIDC__INTERNAL_URL": INTERNAL_URL,
    }
    for name in (*OPENCG_SERVICES, "keycloak"):
        env = (services.get(name) or {}).get("environment") or {}
        if env.get("OPENCG__ENVIRONMENT") != "production":
            out.append(f"{name}: OPENCG__ENVIRONMENT must be production")
        if name in OPENCG_SERVICES and env.get("OPENCG__AUTH__MODE") != "oidc":
            out.append(f"{name}: OPENCG__AUTH__MODE must be oidc")
        if name in OPENCG_SERVICES:
            for key, want in want_oidc.items():
                if env.get(key) != want:
                    out.append(f"{name}: {key} must point at the bundled Keycloak")
    for name in EMPTY_ON:
        env = (services.get(name) or {}).get("environment") or {}
        for key in ("OPENCG__AUTH__API_KEYS_FILE", "OPENCG__MCP__HTTP_TOKEN"):
            if env.get(key) != "":
                out.append(f"{name}: {key} must be forced empty")
    for name in NEEDS_KEYCLOAK:
        dep = ((services.get(name) or {}).get("depends_on") or {}).get("keycloak") or {}
        if dep.get("condition") != "service_healthy":
            out.append(f"{name}: must wait for keycloak to be healthy")
    for name, svc in sorted(services.items()):
        if svc.get("restart") != "unless-stopped":
            out.append(f"{name}: must restart unless stopped")
    return out


def render() -> dict:
    docker = shutil.which("docker")
    if not docker:
        raise SystemExit("check-local-prod: the docker CLI is required")
    with tempfile.TemporaryDirectory() as tmp:
        app, kc = Path(tmp) / "app.env", Path(tmp) / "keycloak.env"
        shutil.copy(ROOT / APP_TEMPLATE, app)
        shutil.copy(ROOT / KEYCLOAK_TEMPLATE, kc)
        cmd = [docker, "compose", "-p", "opencg-local-prod"]
        for f in COMPOSE_FILES:
            cmd += ["-f", str(ROOT / f)]
        cmd += ["--env-file", str(app), "--env-file", str(kc)]
        cmd += ["--profile", "dev", "--profile", "idp", "config", "--format", "json"]
        # The caller's own OPENCG__* variables are dropped so only HOSTILE is in play.
        env = {k: v for k, v in os.environ.items() if not k.startswith("OPENCG__")}
        env.update(HOSTILE)
        r = subprocess.run(cmd, capture_output=True, text=True, env=env, check=False)
    if r.returncode != 0:
        raise SystemExit(f"check-local-prod: docker compose config failed:\n{r.stderr.strip()}")
    return json.loads(r.stdout)


def main() -> int:
    problems = check(render())
    for p in problems:
        print(p)
    if problems:
        return 1
    print("✓ local-prod renders with forced guards, restricted ports and no source mounts")
    return 0


if __name__ == "__main__":
    sys.exit(main())
