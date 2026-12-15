"""Tests for scripts/check-chart.py and scripts/render-chart-env.py on canned manifests.

No Helm, Docker or cluster: the manifests are built here in the shape the chart renders.
"""

from __future__ import annotations

import copy
import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent


def _load(file: str, name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / file)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


cc = _load("check-chart.py", "check_chart")
rce = cc.rce

PUBLIC = {"OPENCG__AUTH__OIDC__ISSUER": "https://idp.example.com/realms/opencg"}
MCP_URL = {"OPENCG__MCP__PUBLIC_URL": "https://mcp.example.com"}


def secret(name):
    return {"valueFrom": {"secretKeyRef": {"name": name, "key": "url", "optional": False}}}


SERVICE_ENV = {
    "pipeline": {
        **PUBLIC,
        "OPENCG__OPA__URL": "http://opa:8181",
        "OPENCG__INGESTION__URL": "http://ingestion:8100",
        "OPENCG__OLLAMA__BASE_URL": "https://ollama.example.com",
        "OPENCG__POSTGRES__URL": secret("pg"),
        "OPENCG__QDRANT__URL": secret("qd"),
        "OTEL_EXPORTER_OTLP_ENDPOINT": "none",
        "HOME": "/tmp",
    },
    "ingestion": {
        **PUBLIC,
        "OPENCG__OPA__URL": "http://opa:8181",
        "OPENCG__POSTGRES__URL": secret("pg"),
        "OPENCG__QDRANT__URL": secret("qd"),
        "OTEL_EXPORTER_OTLP_ENDPOINT": "none",
        "PROMETHEUS_MULTIPROC_DIR": "/run/opencg-metrics",
    },
    "mcp-server": {
        **PUBLIC,
        **MCP_URL,
        "OPENCG__PIPELINE__URL": "http://p:8000",
        "OTEL_EXPORTER_OTLP_ENDPOINT": "none",
    },
    "admin-ui": {
        **PUBLIC,
        **MCP_URL,
        "OPENCG__ADMIN_UI__PUBLIC_URL": "https://admin.example.com",
        "OPENCG__ADMIN_UI__OIDC__CLIENT_ID": "opencg-admin",
        "OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET": secret("oidc"),
        "OPENCG__VALKEY__URL": secret("vk"),
    },
}


def container(name, env, *, extra=None):
    items = []
    for k, v in env.items():
        items.append({"name": k, **(v if isinstance(v, dict) else {"value": v})})
    c = {
        "name": name,
        "env": items,
        "securityContext": {
            "allowPrivilegeEscalation": False,
            "readOnlyRootFilesystem": True,
            "capabilities": {"drop": ["ALL"]},
        },
        "resources": {"requests": {"cpu": "10m"}, "limits": {"memory": "64Mi"}},
        "volumeMounts": [{"name": "tmp", "mountPath": "/tmp"}],
    }
    c.update(extra or {})
    return c


PROBE = {"httpGet": {"path": "/health", "port": "http"}}


def pod(containers):
    return {
        "automountServiceAccountToken": False,
        "securityContext": {"runAsNonRoot": True, "seccompProfile": {"type": "RuntimeDefault"}},
        "containers": containers,
        "volumes": [{"name": "tmp", "emptyDir": {}}],
    }


def deployment(component, env, **extra):
    extra = {"livenessProbe": PROBE, "readinessProbe": PROBE, **extra}
    return {
        "kind": "Deployment",
        "metadata": {"name": f"r-{component}"},
        "spec": {
            "template": {
                "metadata": {"labels": {"app.kubernetes.io/component": component}},
                "spec": pod([container(component, env, extra=extra)]),
            }
        },
    }


def good_docs():
    forced = {
        "OPENCG__ENVIRONMENT": "production",
        "OPENCG__AUTH__MODE": "oidc",
        "OPENCG__BIND_ADDRESS": "0.0.0.0",
    }
    docs = [deployment(c, {**forced, **env}) for c, env in SERVICE_ENV.items()]
    probe = {"httpGet": {"path": "/health", "port": "http"}}
    docs.append(deployment("opa", {}, livenessProbe=probe, readinessProbe=probe))
    docs.append(
        {
            "kind": "Job",
            "metadata": {"name": "r-schema"},
            "spec": {
                "template": {
                    "spec": pod([container("schema", {"OPENCG__POSTGRES__URL": secret("pg")})])
                }
            },
        }
    )
    docs.append(
        {"kind": "Service", "metadata": {"name": "r-pipeline"}, "spec": {"type": "ClusterIP"}}
    )
    return docs


def run(docs, minimal=True):
    return cc.check_manifests(
        docs, allow=cc.env_allow(), managed=cc.managed_names(), minimal=minimal
    )


def env_of(docs, component):
    d = next(d for d in docs if d["kind"] == "Deployment" and cc._component(d) == component)
    return d["spec"]["template"]["spec"]["containers"][0]["env"]


def test_good_manifests_pass():
    assert run(good_docs()) == []


def test_secret_object_refused():
    docs = [*good_docs(), {"kind": "Secret", "metadata": {"name": "s"}}]
    assert any("Secret object" in p for p in run(docs))


def test_extra_workload_refused():
    docs = [*good_docs(), deployment("redis", {})]
    assert any("workloads are" in p for p in run(docs))


@pytest.mark.parametrize("name", ["OPENCG__ENVIRONMENT", "OPENCG__AUTH__MODE"])
def test_forced_setting_changed(name):
    docs = good_docs()
    next(e for e in env_of(docs, "admin-ui") if e["name"] == name)["value"] = "dev"
    assert any(f"admin-ui: {name} must be" in p for p in run(docs))


@pytest.mark.parametrize("name", ["OPENCG__AUTH__API_KEYS_FILE", "OPENCG__MCP__HTTP_TOKEN"])
def test_forbidden_name_in_admin_ui_refused(name):
    docs = good_docs()
    env_of(docs, "admin-ui").append({"name": name, "value": "x"})
    assert any(f"forbidden setting {name}" in p for p in run(docs))


def test_name_not_in_compose_refused():
    docs = good_docs()
    env_of(docs, "mcp-server").append({"name": "OPENCG__QDRANT__URL", **secret("qd")})
    assert any("mcp-server: OPENCG__QDRANT__URL is not in compose" in p for p in run(docs))


def test_literal_secret_refused_without_printing_it():
    docs = good_docs()
    next(e for e in env_of(docs, "pipeline") if e["name"] == "OPENCG__POSTGRES__URL").update(
        {"value": "postgres://u:hunter2@h/db"}
    )
    out = "\n".join(run(docs))
    assert "OPENCG__POSTGRES__URL is a literal" in out and "hunter2" not in out


def test_schema_job_gets_only_postgres_url():
    docs = good_docs()
    job = next(d for d in docs if d["kind"] == "Job")
    job["spec"]["template"]["spec"]["containers"][0]["env"].append(
        {"name": "OPENCG__QDRANT__URL", **secret("q")}
    )
    assert any("env must be exactly OPENCG__POSTGRES__URL" in p for p in run(docs))


def test_opa_gets_no_opencg_names_and_is_probed_on_health():
    docs = good_docs()
    opa = next(d for d in docs if cc._component(d) == "opa")
    c = opa["spec"]["template"]["spec"]["containers"][0]
    c["env"].append({"name": "OPENCG__TENANT", "value": "t"})
    c["livenessProbe"]["httpGet"]["path"] = "/healthz"
    out = run(docs)
    assert any("opa: must not get OPENCG__TENANT" in p for p in out)
    assert any("opa: livenessProbe must be GET /health" in p for p in out)


def test_unmanaged_name_fails_only_for_the_minimal_render():
    docs = good_docs()
    env_of(docs, "pipeline").append({"name": "OPENCG__TENANT", "value": "t"})
    assert any("not in the managed list" in p for p in run(docs, minimal=True))
    assert run(docs, minimal=False) == []


def test_hardening_fields_required():
    docs = good_docs()
    c = docs[0]["spec"]["template"]["spec"]["containers"][0]
    c["securityContext"]["readOnlyRootFilesystem"] = False
    docs[1]["spec"]["template"]["spec"]["automountServiceAccountToken"] = True
    out = "\n".join(run(docs))
    assert "readOnlyRootFilesystem must be true" in out and "automountServiceAccountToken" in out


def _first(docs, kind="Deployment"):
    return next(d for d in docs if d["kind"] == kind)["spec"]["template"]["spec"]


def test_resources_required_on_deployments_and_job():
    docs = good_docs()
    del _first(docs)["containers"][0]["resources"]["limits"]
    del _first(docs, "Job")["containers"][0]["resources"]
    out = [p for p in run(docs) if "requests and limits" in p]
    assert len(out) == 2


def test_probes_required_on_deployments_not_on_job():
    docs = good_docs()
    del _first(docs)["containers"][0]["readinessProbe"]
    out = "\n".join(run(docs))
    assert "must set readinessProbe" in out and out.count("Probe") == 1


def test_tmp_emptydir_required_on_deployments():
    docs = good_docs()
    _first(docs)["volumes"] = []
    assert any("emptyDir at /tmp" in p for p in run(docs))


def test_test_pod_resources_checked():
    docs = good_docs()
    docs.append(
        {
            "kind": "Pod",
            "metadata": {"name": "t"},
            "spec": pod([container("test", {})]),
        }
    )
    assert run(docs) == []
    docs[-1]["spec"]["containers"][0].pop("resources")
    assert any("Pod t: container test must set resources" in p for p in run(docs))


@pytest.mark.parametrize(
    "name,secret_like",
    [
        ("OPENCG__RETRIEVAL__DEFAULT_TOKEN_BUDGET", False),
        ("OPENCG__MCP__HTTP_TOKEN", True),
        ("OPENCG__PROVIDERS__CHAT__API_KEY", True),
        ("OPENCG__ADMIN_UI__OIDC__CLIENT_SECRET", True),
    ],
)
def test_secret_name_matches_final_segment_only(name, secret_like):
    assert bool(cc.SECRET_RE.search(name)) is secret_like


def test_service_type_and_ingress_tls():
    docs = good_docs()
    docs.append({"kind": "Service", "metadata": {"name": "lb"}, "spec": {"type": "LoadBalancer"}})
    docs.append({"kind": "Ingress", "metadata": {"name": "i"}, "spec": {}})
    out = "\n".join(run(docs))
    assert "lb is not ClusterIP" in out and "Ingress i has no TLS" in out


def test_preflight_runs_per_service():
    docs = copy.deepcopy(good_docs())
    next(e for e in env_of(docs, "mcp-server") if e["name"] == "OPENCG__MCP__PUBLIC_URL")[
        "value"
    ] = "http://mcp"
    assert any("preflight mcp-server" in p and "must be an https URL" in p for p in run(docs))


def test_render_env_writes_markers_not_values(tmp_path):
    import yaml

    manifest = tmp_path / "m.yaml"
    manifest.write_text(yaml.safe_dump_all(good_docs()))
    assert rce.main([str(tmp_path / "out"), str(manifest)]) == 0
    text = (tmp_path / "out" / "pipeline.env").read_text()
    assert "OPENCG__POSTGRES__URL=<secret:pg/url>" in text
    assert "OPENCG__ENVIRONMENT=production" in text


def test_bad_fixtures_each_name_their_message():
    fixtures = sorted(cc.FIXTURES.glob("bad-*.yaml"))
    assert len(fixtures) >= 12
    for f in fixtures:
        first = f.read_text().splitlines()[0]
        assert first.startswith("# expect: ") and len(first) > 12, f.name
