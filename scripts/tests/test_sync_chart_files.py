"""Tests for scripts/sync-chart-files.py (add-helm-chart, design D12)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("sync_chart_files", SCRIPTS / "sync-chart-files.py")
assert spec and spec.loader
scf = importlib.util.module_from_spec(spec)
sys.modules["sync_chart_files"] = scf
spec.loader.exec_module(scf)


def test_committed_chart_files_are_current(capsys):
    assert scf.main(["--check"]) == 0, capsys.readouterr().out


def test_allow_list_covers_the_four_services_and_is_sorted():
    import yaml

    allow = yaml.safe_load(scf.env_allow())
    assert set(allow) == {"pipeline", "ingestion", "mcpServer", "adminUi"}
    for names in allow.values():
        assert names == sorted(names) and "OPENCG__ENVIRONMENT" in names


def test_policy_tests_are_not_copied():
    names = {p.name for p in scf.expected()}
    assert "admin.rego" in names and not any(n.endswith("_test.rego") for n in names)


def test_stale_file_is_reported(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(scf, "FILES", tmp_path)
    assert scf.main(["--check"]) == 1
    assert "make chart-sync" in capsys.readouterr().out
