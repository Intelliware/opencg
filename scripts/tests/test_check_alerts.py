"""Unit tests for scripts/check-alerts.py (run by `make test-scripts`)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent
ROOT = SCRIPTS.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "broken-alerts"


def _load():
    spec = importlib.util.spec_from_file_location("check_alerts", SCRIPTS / "check-alerts.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ca = _load()


@pytest.fixture(scope="module")
def known() -> set[str]:
    return ca.known_metric_names()


def test_clean_fixture_passes(known: set[str]) -> None:
    errors = ca.check_static(
        FIXTURES / "good.rules.yml",
        FIXTURES / "good.rules.test.yml",
        FIXTURES / "operations.md",
        known,
    )
    assert errors == []


def test_unknown_metric_rejected(known: set[str]) -> None:
    errors = ca.check_static(
        FIXTURES / "unknown-metric.rules.yml",
        FIXTURES / "good.rules.test.yml",
        FIXTURES / "operations.md",
        known,
    )
    assert len(errors) == 1
    assert "OpencgGoodAlert" in errors[0]
    assert "opencg_not_a_metric_total" in errors[0]


def test_missing_runbook_anchor_rejected(known: set[str]) -> None:
    errors = ca.check_static(
        FIXTURES / "missing-anchor.rules.yml",
        FIXTURES / "good.rules.test.yml",
        FIXTURES / "operations.md",
        known,
    )
    assert len(errors) == 1
    assert "OpencgGoodAlert" in errors[0]
    assert "does-not-exist" in errors[0]


def test_disallowed_template_label_rejected(known: set[str]) -> None:
    errors = ca.check_static(
        FIXTURES / "disallowed-template-label.rules.yml",
        FIXTURES / "good.rules.test.yml",
        FIXTURES / "operations.md",
        known,
    )
    assert len(errors) == 1
    assert "OpencgGoodAlert" in errors[0]
    assert "tenant" in errors[0]


def test_alert_without_firing_test_rejected(known: set[str]) -> None:
    errors = ca.check_static(
        FIXTURES / "good.rules.yml",
        FIXTURES / "untested.rules.test.yml",
        FIXTURES / "operations.md",
        known,
    )
    assert len(errors) == 1
    assert "OpencgGoodAlert" in errors[0]
    assert "firing test" in errors[0]


def test_disallowed_exp_label_key_rejected(known: set[str]) -> None:
    errors = ca.check_static(
        FIXTURES / "good.rules.yml",
        FIXTURES / "disallowed-exp-label.rules.test.yml",
        FIXTURES / "operations.md",
        known,
    )
    assert len(errors) == 1
    assert "instance" in errors[0]


def test_ci_without_docker_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CI", "true")
    monkeypatch.setattr(ca, "_docker_ready", lambda: None)
    errors = ca.run_tools(
        FIXTURES / "good.rules.yml",
        FIXTURES / "good.rules.test.yml",
        ROOT / "infra" / "alertmanager" / "alertmanager.yml",
    )
    assert len(errors) == 1
    assert "Docker is not available" in errors[0]


def test_local_without_docker_skips(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setattr(ca, "_docker_ready", lambda: None)
    errors = ca.run_tools(
        FIXTURES / "good.rules.yml",
        FIXTURES / "good.rules.test.yml",
        ROOT / "infra" / "alertmanager" / "alertmanager.yml",
    )
    assert errors == []
    assert "skipped" in capsys.readouterr().out


def test_shipped_rules_pass_static_checks(known: set[str]) -> None:
    errors = ca.check_static(
        ca.DEFAULT_RULES_FILE,
        ca.DEFAULT_TESTS_FILE,
        ca.OPERATIONS_DOC,
        known,
    )
    assert errors == []
