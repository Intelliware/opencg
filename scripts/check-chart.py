#!/usr/bin/env python3
"""Check the Helm chart offline (add-helm-chart, design D11). Run by `make check-chart`.

    uv run --package opencg-shared python scripts/check-chart.py          # everything
    uv run --package opencg-shared python scripts/check-chart.py --manifests FILE [--minimal]

Everything needs only Docker (no cluster): it runs the pinned Helm and
kubeconform images, then the checks below on what the chart renders. With
`--manifests` it runs only the checks on an already rendered file (used by the
unit tests and for debugging). Prints one line per problem, never a value.

Checks on the rendered chart (`check_manifests`):
- no Secret object; the five workloads and nothing else;
- every app container has the forced environment, and no container has an API
  keys file, the legacy MCP token or another forbidden name;
- env names match what compose gives the same service (files/env-allow.yaml,
  kept current by `make chart-sync`); the schema Job gets only
  OPENCG__POSTGRES__URL; OPA gets no OPENCG__ name;
- with `--minimal`, every OPENCG__ name the templates set is in the managed list;
- secret-looking names come from a secretKeyRef, never a literal;
- hardening fields on every pod, resource requests and limits on every container,
  probes and an emptyDir /tmp on every Deployment; Services are ClusterIP; an Ingress has TLS;
- the local-prod preflight passes on each app service (`--target kubernetes`).
"""

from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CHART = ROOT / "deploy" / "helm" / "opencg"
FIXTURES = ROOT / "scripts" / "tests" / "chart-fixtures"
HELM_IMAGE = "alpine/helm:3.17.3"
KUBECONFORM_IMAGE = "ghcr.io/yannh/kubeconform:v0.6.7"
KUBE_VERSIONS = ("1.29.0", "1.33.0")

WORKLOADS = {"pipeline", "ingestion", "mcp-server", "admin-ui", "opa"}
SERVICE_KEY = {
    "pipeline": "pipeline",
    "ingestion": "ingestion",
    "mcp-server": "mcpServer",
    "admin-ui": "adminUi",
}
FORCED = {
    "OPENCG__ENVIRONMENT": "production",
    "OPENCG__AUTH__MODE": "oidc",
    "OPENCG__BIND_ADDRESS": "0.0.0.0",
}
FORBIDDEN = (
    "OPENCG__AUTH__API_KEYS_FILE",
    "OPENCG__MCP__HTTP_TOKEN",
    "OPENCG__MCP__OAUTH_PASSWORD",
    "OPENCG__MCP__STDIO_TOKEN",
    "OPENCG__ADMIN_UI__PASSWORD",
    "OPENCG__ADMIN_UI__TEST_ROUTES",
)
FORBIDDEN_RE = re.compile(r"^(OPENCG__IDENTITY__|KC_|KEYCLOAK_)|KEYCLOAK")
# Runtime variables (not openCG settings) the chart sets for read-only root filesystems.
RUNTIME_ENV = {"HOME", "UV_CACHE_DIR"}
SECRET_RE = re.compile(
    r"(^|_)(PASSWORD|SECRET|TOKEN|API_KEY)$|^OPENCG__(POSTGRES|QDRANT|VALKEY)__URL$"
)


def _load(file: str, name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / file)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


rce = _load("render-chart-env.py", "render_chart_env")


def managed_names() -> set[str]:
    text = (CHART / "templates" / "_managed.tpl").read_text()
    body = text.split('define "opencg.managed" -}}', 1)[1].split("{{- end", 1)[0]
    return {m.group(1) for m in re.finditer(r"^(\S+):", body, re.M)}


def env_allow() -> dict[str, list[str]]:
    return yaml.safe_load((CHART / "files" / "env-allow.yaml").read_text())


def _component(doc: dict) -> str:
    meta = doc.get("spec", {}).get("template", {}).get("metadata", {})
    return (meta.get("labels") or {}).get("app.kubernetes.io/component", "")


def _pod_spec(doc: dict) -> dict:
    spec = doc.get("spec", {})
    return spec if doc.get("kind") == "Pod" else spec.get("template", {}).get("spec", {})


def check_manifests(
    docs: list[dict],
    *,
    allow: dict[str, list[str]],
    managed: set[str],
    minimal: bool = False,
) -> list[str]:
    problems: list[str] = []
    kinds = [d.get("kind") for d in docs]
    if "Secret" in kinds:
        problems.append(
            "the chart renders a Secret object; secrets must come from existing Secrets"
        )
    deployments = {_component(d): d for d in docs if d.get("kind") == "Deployment"}
    if set(deployments) != WORKLOADS:
        problems.append(
            f"workloads are {sorted(deployments)}; expected exactly {sorted(WORKLOADS)}"
        )
    for d in docs:
        if d.get("kind") == "Service" and d.get("spec", {}).get("type", "ClusterIP") != "ClusterIP":
            problems.append(f"Service {d['metadata']['name']} is not ClusterIP")
        if d.get("kind") == "Ingress" and not d.get("spec", {}).get("tls"):
            problems.append(f"Ingress {d['metadata']['name']} has no TLS")

    pods = [d for d in docs if d.get("kind") in ("Deployment", "Job", "Pod")]
    for d in pods:
        problems += _hardening(d)
        for c in rce.pod_containers(d):
            for name, _ in rce.env_entries(c):
                if name in FORBIDDEN or FORBIDDEN_RE.search(name):
                    problems.append(f"{_label(d)}: forbidden setting {name}")
            for e in c.get("env") or []:
                if SECRET_RE.search(e["name"]) and "value" in e:
                    problems.append(f"{_label(d)}: {e['name']} is a literal; use a secretKeyRef")

    for svc, key in SERVICE_KEY.items():
        d = deployments.get(svc)
        if not d:
            continue
        env = dict(rce.env_entries(rce.pod_containers(d)[0]))
        for name, want in FORCED.items():
            if env.get(name) != want:
                problems.append(f"{svc}: {name} must be the literal {want}")
        for name in sorted(env):
            if name not in allow[key] and name not in RUNTIME_ENV:
                problems.append(f"{svc}: {name} is not in compose's environment for this service")
            if minimal and name.startswith("OPENCG__") and name not in FORCED:
                if name not in managed:
                    problems.append(
                        f"{svc}: {name} is set by a template but not in the managed list"
                    )
        if svc == "admin-ui" and "OTEL_EXPORTER_OTLP_ENDPOINT" in env:
            problems.append("admin-ui: must not get OTEL_EXPORTER_OTLP_ENDPOINT")
        if svc != "admin-ui" and "OTEL_EXPORTER_OTLP_ENDPOINT" not in env:
            problems.append(f"{svc}: OTEL_EXPORTER_OTLP_ENDPOINT is missing")
    opa = deployments.get("opa")
    if opa:
        for name, _ in rce.env_entries(rce.pod_containers(opa)[0]):
            if name.startswith("OPENCG__"):
                problems.append(f"opa: must not get {name}")
        probes = rce.pod_containers(opa)[0]
        for p in ("livenessProbe", "readinessProbe"):
            if probes.get(p, {}).get("httpGet", {}).get("path") != "/health":
                problems.append(f"opa: {p} must be GET /health")
    for d in docs:
        if d.get("kind") == "Job":
            names = {n for c in rce.pod_containers(d) for n, _ in rce.env_entries(c)}
            if names != {"OPENCG__POSTGRES__URL"}:
                problems.append(f"{_label(d)}: env must be exactly OPENCG__POSTGRES__URL")
    problems += _preflight(docs)
    return problems


def _label(doc: dict) -> str:
    return f"{doc.get('kind')} {doc.get('metadata', {}).get('name', '?')}"


def _hardening(doc: dict) -> list[str]:
    out = []
    spec = _pod_spec(doc)
    label = _label(doc)
    if spec.get("automountServiceAccountToken") is not False:
        out.append(f"{label}: automountServiceAccountToken must be false")
    psc = spec.get("securityContext") or {}
    if psc.get("runAsNonRoot") is not True:
        out.append(f"{label}: pod runAsNonRoot must be true")
    if (psc.get("seccompProfile") or {}).get("type") != "RuntimeDefault":
        out.append(f"{label}: pod seccompProfile must be RuntimeDefault")
    volumes = {v["name"]: v for v in spec.get("volumes") or []}
    for c in spec.get("containers") or []:
        res = c.get("resources") or {}
        if not (res.get("requests") and res.get("limits")):
            out.append(f"{label}: container {c['name']} must set resources requests and limits")
        if doc.get("kind") == "Deployment":
            for probe in ("livenessProbe", "readinessProbe"):
                if not c.get(probe):
                    out.append(f"{label}: container {c['name']} must set {probe}")
            tmp = volumes.get("tmp") or {}
            mounted = any(m.get("name") == "tmp" for m in c.get("volumeMounts") or [])
            if "emptyDir" not in tmp or not mounted:
                out.append(f"{label}: container {c['name']} must mount an emptyDir at /tmp")
        sc = c.get("securityContext") or {}
        for field, want in (("allowPrivilegeEscalation", False), ("readOnlyRootFilesystem", True)):
            if sc.get(field) is not want:
                out.append(f"{label}: container {c['name']} {field} must be {str(want).lower()}")
        if "ALL" not in (sc.get("capabilities") or {}).get("drop", []):
            out.append(f"{label}: container {c['name']} must drop ALL capabilities")
    return out


def _preflight(docs: list[dict]) -> list[str]:
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        for d in docs:
            svc = rce.workload_service(d)
            if not svc:
                continue
            f = Path(tmp) / f"{svc}.env"
            f.write_text(rce.env_text(rce.pod_containers(d)[0]))
            r = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts" / "check-production-env.py"),
                    "--target",
                    "kubernetes",
                    "--service",
                    svc,
                    str(f),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            out += [f"preflight {svc}: {line}" for line in r.stdout.splitlines()]
            if r.returncode == 2:
                out.append(f"preflight {svc}: could not run")
    return out


# --- orchestration (Docker only) ----------------------------------------------------------


def _docker(image: str, args: list[str], *, stdin: str | None = None, mounts=()) -> tuple[int, str]:
    cmd = ["docker", "run", "--rm", "-i"]
    for host, ctr in mounts:
        cmd += ["-v", f"{host}:{ctr}:ro"]
    r = subprocess.run(
        [*cmd, image, *args], input=stdin, capture_output=True, text=True, check=False
    )
    return r.returncode, (r.stdout + r.stderr).strip()


MOUNTS = ((str(CHART), "/chart"), (str(FIXTURES), "/fx"))


def helm(*args: str) -> tuple[int, str]:
    return _docker(HELM_IMAGE, list(args), mounts=MOUNTS)


def run_all() -> list[str]:
    problems: list[str] = []
    r = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "sync-chart-files.py"), "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    problems += r.stdout.splitlines()
    allow, managed = env_allow(), managed_names()
    for values in ("minimal", "full"):
        f = ["-f", f"/chart/ci/{values}-values.yaml"]
        code, out = helm("lint", "--strict", "/chart", *f)
        if code:
            problems.append(f"helm lint ({values}): {out.splitlines()[-1] if out else code}")
        code, rendered = helm("template", "opencg", "/chart", *f)
        if code:
            problems.append(f"helm template ({values}): {rendered.splitlines()[-1]}")
            continue
        for version in KUBE_VERSIONS:
            code, out = _docker(
                KUBECONFORM_IMAGE,
                ["-strict", "-summary", "-kubernetes-version", version, "-"],
                stdin=rendered,
            )
            if code:
                problems.append(f"kubeconform {version} ({values}): {out.splitlines()[-1]}")
        problems += [
            f"{values}: {p}"
            for p in check_manifests(
                rce.load_docs(rendered), allow=allow, managed=managed, minimal=values == "minimal"
            )
        ]
    for fixture in sorted(FIXTURES.glob("bad-*.yaml")):
        m = re.match(r"# expect: (.+)", fixture.read_text())
        want = m.group(1).strip() if m else ""
        code, out = helm(
            "template",
            "opencg",
            "/chart",
            "-f",
            "/chart/ci/minimal-values.yaml",
            "-f",
            f"/fx/{fixture.name}",
        )
        if code == 0:
            problems.append(f"{fixture.name}: rendered, but should fail")
        elif want.lower() not in out.lower():
            problems.append(f"{fixture.name}: failed without the message {want!r}")
    return problems


def main(argv: list[str]) -> int:
    if argv and argv[0] == "--manifests":
        docs = rce.load_docs(Path(argv[1]).read_text())
        problems = check_manifests(
            docs, allow=env_allow(), managed=managed_names(), minimal="--minimal" in argv
        )
    else:
        problems = run_all()
    for p in problems:
        print(p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
