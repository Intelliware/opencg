#!/usr/bin/env python3
"""Turn rendered chart manifests into one env file per app service (add-helm-chart, design D7).

    helm template ... | python3 scripts/render-chart-env.py OUT_DIR
    python3 scripts/render-chart-env.py OUT_DIR MANIFEST.yaml

Writes OUT_DIR/{pipeline,ingestion,mcp-server,admin-ui}.env. A literal value is
written as it is; a `secretKeyRef` becomes the marker `<secret:NAME/KEY>`, so
`check-production-env.py --target kubernetes` can see a secret is set without
ever seeing it.
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

APP_SERVICES = ("pipeline", "ingestion", "mcp-server", "admin-ui")


def load_docs(text: str) -> list[dict]:
    return [d for d in yaml.safe_load_all(text) if isinstance(d, dict)]


def workload_service(doc: dict) -> str | None:
    """The app service a Deployment runs (by its component label), else None."""
    if doc.get("kind") != "Deployment":
        return None
    labels = doc.get("spec", {}).get("template", {}).get("metadata", {}).get("labels", {})
    comp = labels.get("app.kubernetes.io/component")
    return comp if comp in APP_SERVICES else None


def pod_containers(doc: dict) -> list[dict]:
    spec = doc.get("spec", {})
    if doc.get("kind") == "Job":
        spec = spec.get("template", {}).get("spec", {})
    elif doc.get("kind") == "Pod":
        pass
    else:
        spec = spec.get("template", {}).get("spec", {})
    return list(spec.get("containers") or [])


def env_entries(container: dict) -> list[tuple[str, str]]:
    """(name, value) per env entry; a secretKeyRef value is `<secret:NAME/KEY>`."""
    out = []
    for e in container.get("env") or []:
        ref = (e.get("valueFrom") or {}).get("secretKeyRef")
        value = f"<secret:{ref['name']}/{ref['key']}>" if ref else str(e.get("value", ""))
        out.append((e["name"], value))
    return out


def env_text(container: dict) -> str:
    lines = []
    for name, value in env_entries(container):
        quoted = f'"{value}"' if any(c in value for c in " #'\"") else value
        lines.append(f"{name}={quoted}")
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    if not 1 <= len(argv) <= 2:
        print(__doc__, file=sys.stderr)
        return 2
    out = Path(argv[0])
    text = Path(argv[1]).read_text() if len(argv) == 2 else sys.stdin.read()
    out.mkdir(parents=True, exist_ok=True)
    written = set()
    for doc in load_docs(text):
        svc = workload_service(doc)
        if svc:
            (out / f"{svc}.env").write_text(env_text(pod_containers(doc)[0]))
            written.add(svc)
    missing = set(APP_SERVICES) - written
    for svc in sorted(missing):
        print(f"{svc}: no Deployment in the rendered output", file=sys.stderr)
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
