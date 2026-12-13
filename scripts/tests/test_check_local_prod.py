"""Tests for scripts/check-local-prod.py on canned rendered compose JSON."""

from __future__ import annotations

import copy
import importlib.util
import shutil
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("check_local_prod", SCRIPTS / "check-local-prod.py")
assert spec and spec.loader
clp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = clp
spec.loader.exec_module(clp)


def _service(env=None, ports=None, depends=False):
    return {
        "environment": env or {},
        "ports": ports or [],
        "restart": "unless-stopped",
        "volumes": [],
        **({"depends_on": {"keycloak": {"condition": "service_healthy"}}} if depends else {}),
    }


def _port(target):
    return {"target": target, "published": "9999", "host_ip": "127.0.0.1"}


def good() -> dict:
    guards = {
        "OPENCG__ENVIRONMENT": "production",
        "OPENCG__AUTH__MODE": "oidc",
        "OPENCG__AUTH__OIDC__ISSUER": "http://localhost:8580/realms/opencg",
        "OPENCG__AUTH__OIDC__INTERNAL_URL": "http://keycloak:8080/realms/opencg",
    }
    empty = {"OPENCG__AUTH__API_KEYS_FILE": "", "OPENCG__MCP__HTTP_TOKEN": ""}
    services = {n: _service() for n in clp.UNPUBLISHED}
    services["pipeline"] = _service({**guards, **empty}, depends=True)
    services["ingestion"] = _service({**guards, **empty}, depends=True)
    services["mcp-server"] = _service({**guards, **empty}, [_port(8080)], depends=True)
    services["admin-ui"] = _service(dict(guards), [_port(3000)], depends=True)
    services["keycloak"] = _service({"OPENCG__ENVIRONMENT": "production"}, [_port(8080)])
    return {"services": services}


def test_good_config_passes():
    assert clp.check(good()) == []


def test_published_data_store_named():
    cfg = good()
    cfg["services"]["postgres"]["ports"] = [
        {"target": 5432, "published": "5432", "host_ip": "127.0.0.1"}
    ]
    assert clp.check(cfg) == ["postgres: publishes host port 5432"]


def test_env_file_refused():
    cfg = good()
    cfg["services"]["opa"]["env_file"] = [{"path": ".env"}]
    assert clp.check(cfg) == ["opa: has env_file"]


def test_source_mount_refused():
    cfg = good()
    cfg["services"]["pipeline"]["volumes"] = [
        {"type": "bind", "source": str(clp.ROOT / "services/pipeline/src"), "target": "/app"}
    ]
    assert clp.check(cfg) == ["pipeline: mounts source services/pipeline/src"]


def test_config_mount_allowed():
    cfg = good()
    cfg["services"]["opa"]["volumes"] = [
        {"type": "bind", "source": str(clp.ROOT / "infra/opa/policies"), "target": "/policy"}
    ]
    assert clp.check(cfg) == []


def test_observability_service_refused():
    cfg = good()
    cfg["services"]["grafana"] = _service()
    assert any(p.startswith("grafana: observability") for p in clp.check(cfg))


@pytest.mark.parametrize(
    ("service", "key", "value", "expect"),
    [
        (
            "pipeline",
            "OPENCG__ENVIRONMENT",
            "dev",
            "pipeline: OPENCG__ENVIRONMENT must be production",
        ),
        (
            "keycloak",
            "OPENCG__ENVIRONMENT",
            "dev",
            "keycloak: OPENCG__ENVIRONMENT must be production",
        ),
        ("admin-ui", "OPENCG__AUTH__MODE", "none", "admin-ui: OPENCG__AUTH__MODE must be oidc"),
        (
            "mcp-server",
            "OPENCG__MCP__HTTP_TOKEN",
            "tok",
            "mcp-server: OPENCG__MCP__HTTP_TOKEN must be forced empty",
        ),
        (
            "ingestion",
            "OPENCG__AUTH__API_KEYS_FILE",
            "/k",
            "ingestion: OPENCG__AUTH__API_KEYS_FILE must be forced empty",
        ),
    ],
)
def test_wrong_forced_value(service, key, value, expect):
    cfg = good()
    cfg["services"][service]["environment"][key] = value
    assert clp.check(cfg) == [expect]


def test_public_bind_refused():
    cfg = good()
    cfg["services"]["keycloak"]["ports"][0]["host_ip"] = "0.0.0.0"
    assert clp.check(cfg) == ["keycloak: port 9999 is not bound to 127.0.0.1"]


def test_must_wait_for_keycloak():
    cfg = copy.deepcopy(good())
    del cfg["services"]["pipeline"]["depends_on"]
    assert clp.check(cfg) == ["pipeline: must wait for keycloak to be healthy"]


@pytest.mark.skipif(shutil.which("docker") is None, reason="needs the docker CLI")
def test_committed_overlay_passes():
    assert clp.check(clp.render()) == []
