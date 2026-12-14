#!/usr/bin/env python3
"""Static and tool checks for Prometheus alert rules and Alertmanager config.

Run by `make check-alerts` (part of `make ci-static` and the CI `static` job).
Static checks (no Docker required):
- every `opencg_*` metric in a rule expression (including histogram suffixes) is
  defined by `opencg_shared.metrics` (or MCP server families); any other metric
  must be on the short allowlist (`up`);
- every alert carries `severity` in {critical, warning, info, none} and
  non-empty `summary`, `description` and `runbook` annotations;
- every `runbook` points to an existing heading anchor in `docs/OPERATIONS.md`;
- rule labels, annotation `$labels.*` templates and test `exp_labels` keys stay
  within the notification label allowlist (`alertname`, `severity`, `job`,
  `tool`, `stage`, `provider`, `model`, `error_code`, `action`);
- every alert has at least one firing test case (non-empty `exp_alerts`).

Tool checks (via Docker, using the pinned images from the overlay compose file):
- `promtool check rules` on the rule file;
- `promtool test rules` on the test file;
- `amtool check-config` on `infra/alertmanager/alertmanager.yml`.
Without Docker, tool checks are skipped locally and fail when `CI` is set.

Usage:
    uv run --package opencg-shared python scripts/check-alerts.py [--no-tools]
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from obs_helpers import (  # noqa: E402
    COMPOSE_OBSERVABILITY,
    OPERATIONS_DOC,
    ROOT,
    compose_image,
    known_metric_names,
    markdown_anchors,
)

DEFAULT_RULES_FILE = ROOT / "infra" / "prometheus" / "rules" / "opencg.rules.yml"
DEFAULT_TESTS_FILE = ROOT / "infra" / "prometheus" / "rules" / "opencg.rules.test.yml"
DEFAULT_ALERTMANAGER_FILE = ROOT / "infra" / "alertmanager" / "alertmanager.yml"

ALLOWED_SEVERITIES = frozenset({"critical", "warning", "info", "none"})
REQUIRED_ANNOTATIONS = ("summary", "description", "runbook")
ALLOWED_ALERT_LABELS = frozenset(
    {
        "alertname",
        "severity",
        "job",
        "tool",
        "stage",
        "provider",
        "model",
        "error_code",
        "action",
    }
)
ALLOWED_EXTERNAL_METRICS = frozenset({"up"})

PROMQL_KEYWORDS = frozenset(
    {
        "and",
        "or",
        "unless",
        "by",
        "without",
        "on",
        "ignoring",
        "group_left",
        "group_right",
        "bool",
        "offset",
        "atan2",
        "inf",
        "nan",
    }
)
PROMQL_FUNCTIONS = frozenset(
    {
        "abs",
        "absent",
        "absent_over_time",
        "avg",
        "avg_over_time",
        "bottomk",
        "ceil",
        "changes",
        "clamp",
        "clamp_max",
        "clamp_min",
        "count",
        "count_over_time",
        "count_values",
        "delta",
        "deriv",
        "exp",
        "floor",
        "group",
        "histogram_count",
        "histogram_fraction",
        "histogram_quantile",
        "histogram_sum",
        "idelta",
        "increase",
        "irate",
        "label_join",
        "label_replace",
        "last_over_time",
        "ln",
        "log10",
        "log2",
        "max",
        "max_over_time",
        "min",
        "min_over_time",
        "predict_linear",
        "present_over_time",
        "quantile",
        "quantile_over_time",
        "rate",
        "resets",
        "round",
        "scalar",
        "sgn",
        "sort",
        "sort_desc",
        "sqrt",
        "stddev",
        "stddev_over_time",
        "stdvar",
        "stdvar_over_time",
        "sum",
        "sum_over_time",
        "time",
        "timestamp",
        "topk",
        "vector",
    }
)

_COMMENT_RE = re.compile(r"#[^\n]*")
_STRING_RE = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`[^`]*`')
_BRACES_RE = re.compile(r"\{[^{}]*\}")
_MODIFIER_LIST_RE = re.compile(
    r"\b(?:by|without|on|ignoring|group_left|group_right)\s*\([^()]*\)",
    re.IGNORECASE,
)
_RANGE_RE = re.compile(r"\[[^\]]*\]")
_IDENT_RE = re.compile(r"\b([A-Za-z_:][A-Za-z0-9_:]*)\s*(\()?")
_TEMPLATE_LABEL_DOT_RE = re.compile(r"\$labels\.([A-Za-z_][A-Za-z0-9_]*)")
_TEMPLATE_LABEL_INDEX_RE = re.compile(r'index\s+\$labels\s+["\']([^"\']+)["\']')
_RUNBOOK_RE = re.compile(r"^docs/OPERATIONS\.md#([A-Za-z0-9_-]+)$")


def extract_metric_names(expr: str) -> set[str]:
    """Return metric names referenced by a PromQL expression."""
    cleaned = _COMMENT_RE.sub("", expr)
    cleaned = _STRING_RE.sub('""', cleaned)
    cleaned = _BRACES_RE.sub("", cleaned)
    cleaned = _MODIFIER_LIST_RE.sub("", cleaned)
    cleaned = _RANGE_RE.sub("", cleaned)

    metrics: set[str] = set()
    for match in _IDENT_RE.finditer(cleaned):
        name, lparen = match.group(1), match.group(2)
        lower = name.lower()
        if lower in PROMQL_KEYWORDS:
            continue
        if lparen and lower in PROMQL_FUNCTIONS:
            continue
        metrics.add(name)
    return metrics


def _template_label_refs(text: str) -> set[str]:
    refs = set(_TEMPLATE_LABEL_DOT_RE.findall(text))
    refs.update(_TEMPLATE_LABEL_INDEX_RE.findall(text))
    return refs


def _load_yaml(path: Path) -> tuple[Any | None, str | None]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"{path.name}: cannot read file: {exc}"
    except yaml.YAMLError as exc:
        return None, f"{path.name}: invalid YAML: {exc}"
    return data, None


def check_static(
    rules_path: Path,
    tests_path: Path,
    operations_doc: Path,
    known: set[str],
) -> list[str]:
    """Run all offline static checks against a rule file, test file and runbook."""
    errors: list[str] = []

    rules_data, err = _load_yaml(rules_path)
    if err:
        return [err]
    if not isinstance(rules_data, dict) or not isinstance(rules_data.get("groups"), list):
        return [f"{rules_path.name}: top level must be a mapping with a `groups` list"]

    if not operations_doc.exists():
        return [f"runbook file not found: {operations_doc}"]
    valid_anchors = markdown_anchors(operations_doc)

    defined_alerts: list[str] = []
    for group in rules_data["groups"]:
        if not isinstance(group, dict) or not isinstance(group.get("rules"), list):
            errors.append(f"{rules_path.name}: each group must have a `rules` list")
            continue
        for rule in group["rules"]:
            if not isinstance(rule, dict) or "alert" not in rule:
                continue
            alert = str(rule["alert"])
            defined_alerts.append(alert)

            expr = rule.get("expr")
            if not isinstance(expr, str) or not expr.strip():
                errors.append(f"{alert}: missing or empty `expr`")
            else:
                for metric in sorted(extract_metric_names(expr)):
                    if metric.startswith("opencg_"):
                        if metric not in known:
                            errors.append(
                                f"{alert}: queries {metric}, which opencg_shared.metrics "
                                "does not define"
                            )
                    elif metric not in ALLOWED_EXTERNAL_METRICS:
                        errors.append(
                            f"{alert}: queries non-allowlisted metric {metric!r} "
                            f"(allowed external metrics: {', '.join(sorted(ALLOWED_EXTERNAL_METRICS))})"
                        )

            labels = rule.get("labels")
            if not isinstance(labels, dict):
                errors.append(f"{alert}: missing `labels` mapping")
            else:
                severity = labels.get("severity")
                if severity not in ALLOWED_SEVERITIES:
                    errors.append(
                        f"{alert}: invalid severity {severity!r}; "
                        f"expected one of {', '.join(sorted(ALLOWED_SEVERITIES))}"
                    )
                for key in sorted(labels):
                    if key not in ALLOWED_ALERT_LABELS:
                        errors.append(f"{alert}: disallowed label {key!r} in rule labels")

            annotations = rule.get("annotations")
            if not isinstance(annotations, dict):
                errors.append(f"{alert}: missing `annotations` mapping")
            else:
                for field in REQUIRED_ANNOTATIONS:
                    val = annotations.get(field)
                    if not isinstance(val, str) or not val.strip():
                        errors.append(f"{alert}: missing required annotation `{field}`")
                runbook = annotations.get("runbook")
                if isinstance(runbook, str) and runbook.strip():
                    match = _RUNBOOK_RE.match(runbook.strip())
                    if not match:
                        errors.append(
                            f"{alert}: runbook {runbook!r} must point to docs/OPERATIONS.md#<anchor>"
                        )
                    else:
                        anchor = match.group(1)
                        if anchor not in valid_anchors:
                            errors.append(
                                f"{alert}: runbook anchor #{anchor} not found in docs/OPERATIONS.md"
                            )
                for field, val in annotations.items():
                    if not isinstance(val, str):
                        continue
                    for ref in sorted(_template_label_refs(val)):
                        if ref not in ALLOWED_ALERT_LABELS:
                            errors.append(
                                f"{alert}: annotation `{field}` references disallowed label {ref!r}"
                            )

    tests_data, err = _load_yaml(tests_path)
    if err:
        errors.append(err)
        return errors
    if not isinstance(tests_data, dict) or not isinstance(tests_data.get("tests"), list):
        errors.append(f"{tests_path.name}: top level must be a mapping with a `tests` list")
        return errors

    tested_firing: set[str] = set()
    for test_case in tests_data["tests"]:
        if not isinstance(test_case, dict):
            continue
        case_name = str(test_case.get("name") or "<unnamed>")
        for art in test_case.get("alert_rule_test") or []:
            if not isinstance(art, dict):
                continue
            alertname = str(art.get("alertname") or "")
            exp_alerts = art.get("exp_alerts") or []
            if exp_alerts and alertname:
                tested_firing.add(alertname)
            for exp in exp_alerts:
                if not isinstance(exp, dict):
                    continue
                exp_labels = exp.get("exp_labels") or {}
                if isinstance(exp_labels, dict):
                    for key in sorted(exp_labels):
                        if key not in ALLOWED_ALERT_LABELS:
                            errors.append(
                                f"{case_name} ({alertname}): exp_labels contains disallowed "
                                f"key {key!r}"
                            )

    for alert in defined_alerts:
        if alert not in tested_firing:
            errors.append(f"{alert}: has no firing test case in {tests_path.name}")

    return errors


def _ci_active() -> bool:
    val = os.environ.get("CI", "").strip().lower()
    return val not in ("", "0", "false")


def _docker_ready() -> str | None:
    docker = shutil.which("docker")
    if docker is None:
        return None
    if subprocess.run([docker, "info"], capture_output=True, check=False).returncode != 0:
        return None
    return docker


def run_tools(
    rules_path: Path,
    tests_path: Path,
    alertmanager_path: Path,
    compose_path: Path = COMPOSE_OBSERVABILITY,
) -> list[str]:
    """Run promtool check/test rules and amtool check-config via pinned Docker images."""
    prom_image = compose_image("prom/prometheus", compose_path)
    am_image = compose_image("prom/alertmanager", compose_path)
    if prom_image is None:
        return ["cannot find the prom/prometheus image in docker-compose.observability.yml"]
    if am_image is None:
        return ["cannot find the prom/alertmanager image in docker-compose.observability.yml"]

    docker = _docker_ready()
    if docker is None:
        if _ci_active():
            return [
                "CI is set but Docker is not available; promtool and amtool checks could not run"
            ]
        print("promtool/amtool: skipped (Docker not available)")
        return []

    errors: list[str] = []
    rules_dir = rules_path.resolve().parent
    commands = [
        (
            "promtool check rules",
            [
                docker, "run", "--rm", "--entrypoint", "promtool",
                "-v", f"{rules_dir}:/r:ro",
                prom_image, "check", "rules", f"/r/{rules_path.name}",
            ],
        ),
        (
            "promtool test rules",
            [
                docker, "run", "--rm", "--entrypoint", "promtool",
                "-v", f"{rules_dir}:/r:ro",
                prom_image, "test", "rules", f"/r/{tests_path.name}",
            ],
        ),
        (
            "amtool check-config",
            [
                docker, "run", "--rm", "--entrypoint", "amtool",
                "-v", f"{alertmanager_path.resolve().parent}:/a:ro",
                am_image, "check-config", f"/a/{alertmanager_path.name}",
            ],
        ),
    ]  # fmt: skip
    for label, cmd in commands:
        result = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if result.returncode != 0:
            errors.append(f"{label} failed:\n{result.stdout}{result.stderr}")
    if not errors:
        print(
            f"promtool/amtool: rules, tests and Alertmanager config valid ({prom_image}, {am_image})"
        )
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rules", type=Path, default=DEFAULT_RULES_FILE)
    parser.add_argument("--tests", type=Path, default=DEFAULT_TESTS_FILE)
    parser.add_argument("--alertmanager", type=Path, default=DEFAULT_ALERTMANAGER_FILE)
    parser.add_argument("--operations-doc", type=Path, default=OPERATIONS_DOC)
    parser.add_argument("--compose", type=Path, default=COMPOSE_OBSERVABILITY)
    parser.add_argument("--no-tools", action="store_true", help="skip Docker promtool/amtool runs")
    args = parser.parse_args(argv)

    errors = check_static(args.rules, args.tests, args.operations_doc, known_metric_names())
    if not args.no_tools and os.environ.get("CHECK_ALERTS_TOOLS", "1") != "0":
        errors.extend(run_tools(args.rules, args.tests, args.alertmanager, args.compose))

    if errors:
        for error in errors:
            print(f"✗ {error}", file=sys.stderr)
        print(f"{len(errors)} problem(s) in alerting config", file=sys.stderr)
        return 1
    print(f"✓ alerting rules, tests and config pass ({args.rules.name})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
