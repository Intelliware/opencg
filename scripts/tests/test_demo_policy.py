"""The demo's confidential domains live only in the demo overlay (run by `make test-scripts`).

The Rego tests (`make opa-test`) check the decisions; these check the files and
compose wiring that decide which data each stack loads.
"""

from __future__ import annotations

import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent.parent
COMPOSE = ROOT / "infra" / "compose"


def _json(rel: str) -> dict:
    return json.loads((ROOT / rel).read_text())


def _opa(compose_file: str) -> dict:
    return yaml.safe_load((COMPOSE / compose_file).read_text())["services"].get("opa", {})


def _demo_domains() -> set[str]:
    return set(_json("infra/opa/demo/opencg-demo.json")["demo"]["confidential_domains"])


def test_base_data_names_no_demo_domain():
    base = set(_json("infra/opa/data/opencg.json")["confidential_domains"])
    assert base == {"legal"}
    assert not base & _demo_domains()


def test_every_demo_role_is_a_demo_overlay_domain():
    roles = {r["name"] for r in _json("demo/personas.json")["roles"]}
    assert roles == _demo_domains()


def test_every_corpus_division_is_a_demo_overlay_domain():
    for name, entry in _json("demo/corpora.json").items():
        for version, pinned in entry["versions"].items():
            assert set(pinned["divisions"]) <= _demo_domains(), (name, version)


def test_only_the_demo_overlay_loads_the_demo_data():
    base, demo = _opa("docker-compose.yml"), _opa("docker-compose.demo.yml")
    assert "/policy/demo" not in base["command"]
    assert demo["command"] == base["command"] + ["/policy/demo"]
    assert demo["volumes"] == ["../opa/demo:/policy/demo:ro"]
    for other in sorted(COMPOSE.glob("docker-compose*.yml")):
        if other.name in ("docker-compose.yml", "docker-compose.demo.yml"):
            continue
        assert "opa/demo" not in other.read_text(), other.name


def test_demo_admin_holds_every_domain_role():
    # demo-reset tombstones confidential entities; entity.tombstone is entitlement-checked
    # and hides a denied entity as 404, so the account needs every domain role.
    accounts = {a["client_id"]: a for a in _json("demo/personas.json")["service_accounts"]}
    assert _demo_domains() <= set(accounts["opencg-demo-admin"]["roles"])
