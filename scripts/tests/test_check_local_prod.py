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
    services["keycloak"] = _service(
        {"OPENCG__ENVIRONMENT": "production", "KC_HOSTNAME": "http://localhost:8580"}, [_port(8080)]
    )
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


# --- Review round 1: exact values, not just truthiness ---


@pytest.mark.parametrize("service", clp.EMPTY_ON)
@pytest.mark.parametrize("key", ["OPENCG__AUTH__API_KEYS_FILE", "OPENCG__MCP__HTTP_TOKEN"])
def test_unforced_empty_refused(service, key):
    cfg = good()
    del cfg["services"][service]["environment"][key]
    assert clp.check(cfg) == [f"{service}: {key} must be forced empty"]


@pytest.mark.parametrize(
    "key,value",
    [
        ("OPENCG__AUTH__OIDC__ISSUER", "http://localhost:8380/realms/opencg"),
        ("OPENCG__AUTH__OIDC__ISSUER", "http://hostile.invalid/realms/opencg"),
        ("OPENCG__AUTH__OIDC__INTERNAL_URL", "http://hostile.invalid/realms/opencg"),
    ],
)
def test_oidc_urls_must_match_bundled_keycloak(key, value):
    cfg = good()
    cfg["services"]["pipeline"]["environment"][key] = value
    assert clp.check(cfg) == [f"pipeline: {key} must point at the bundled Keycloak"]


def test_keycloak_hostname_required():
    cfg = good()
    del cfg["services"]["keycloak"]["environment"]["KC_HOSTNAME"]
    out = clp.check(cfg)
    assert "keycloak: KC_HOSTNAME must be set" in out


def test_hostile_shell_overrides_every_forced_setting():
    assert set(clp.HOSTILE) == {
        "OPENCG__ENVIRONMENT",
        "OPENCG__AUTH__MODE",
        "OPENCG__AUTH__API_KEYS_FILE",
        "OPENCG__MCP__HTTP_TOKEN",
        "OPENCG__AUTH__OIDC__ISSUER",
        "OPENCG__AUTH__OIDC__INTERNAL_URL",
    }


@pytest.mark.skipif(shutil.which("docker") is None, reason="needs the docker CLI")
def test_render_ignores_callers_opencg_vars(monkeypatch):
    monkeypatch.setenv("OPENCG__KEYCLOAK__PUBLIC_URL", "http://caller.invalid")
    cfg = clp.render()
    assert cfg["services"]["keycloak"]["environment"]["KC_HOSTNAME"] == "http://localhost:8580"
    assert clp.check(cfg) == []


def test_issuer_default_port_matches_keycloak_hostname_default():
    import re

    pat = re.compile(r"OPENCG__KEYCLOAK__HOST_PORT:-(\d+)")
    overlay = (clp.ROOT / clp.COMPOSE_FILES[1]).read_text()
    base = (clp.ROOT / clp.COMPOSE_FILES[0]).read_text()
    issuer = next(ln for ln in overlay.splitlines() if "OPENCG__AUTH__OIDC__ISSUER:" in ln)
    hostname = next(ln for ln in base.splitlines() if "KC_HOSTNAME:" in ln)
    assert pat.findall(issuer) == pat.findall(hostname)
