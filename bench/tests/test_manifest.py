from __future__ import annotations

import subprocess
from pathlib import Path

from opencg_bench import manifest


def test_redact_compose_hides_secret_values() -> None:
    text = (
        "services:\n  pipeline:\n    environment:\n"
        "      OPENCG__OLLAMA__API_KEY: sk-live-123\n"
        "      OPENCG__POSTGRES__PASSWORD: hunter2\n"
        "      OPENCG__MCP__HOST_PORT: '8181'\n"
        "      - KC_BOOTSTRAP_ADMIN_PASSWORD=pw\n"
    )
    out = manifest.redact_compose(text)
    assert "sk-live-123" not in out and "hunter2" not in out and "=pw" not in out
    assert "OPENCG__MCP__HOST_PORT: '8181'" in out


def test_configuration_hash_changes_with_each_input() -> None:
    base = dict(
        trees={"services": "a"},
        compose_redacted="c",
        embedding_digest="d",
        opa_rev="o",
        answer_channels={"A0": "submit_answer", "A3": "submit_answer"},
    )
    h = manifest.configuration_hash(**base)
    for key, value in [
        ("trees", {"services": "b"}),
        ("compose_redacted", "x"),
        ("embedding_digest", "y"),
        ("opa_rev", "z"),
        ("answer_channels", {"A0": "structured output", "A3": "submit_answer"}),
    ]:
        assert manifest.configuration_hash(**{**base, key: value}) != h


def test_compose_config_passes_the_env_files_that_exist(tmp_path: Path) -> None:
    def env_files(cmd: list[str]) -> list[str]:
        return [cmd[i + 1] for i, arg in enumerate(cmd) if arg == "--env-file"]

    cmd = manifest.compose_config_command(tmp_path)
    assert env_files(cmd) == []
    assert cmd[-5:] == ["--profile", "dev", "--profile", "idp", "config"]

    (tmp_path / ".env.keycloak").write_text("")
    assert env_files(manifest.compose_config_command(tmp_path)) == [".env.keycloak"]

    (tmp_path / ".env").write_text("")
    cmd = manifest.compose_config_command(tmp_path)
    assert env_files(cmd) == [".env", ".env.keycloak"]
    # The env files come after every -f, as in the Makefile's demo command.
    assert cmd.index("--env-file") > max(i for i, a in enumerate(cmd) if a == "-f")


def _repo(tmp_path: Path) -> Path:
    run = lambda *a: subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)  # noqa: E731
    run("init", "-q")
    run("config", "user.email", "t@example.com")
    run("config", "user.name", "t")
    (tmp_path / "services").mkdir()
    (tmp_path / "services" / "a.py").write_text("x = 1\n")
    run("add", ".")
    run("commit", "-qm", "init")
    return tmp_path


def test_dirty_paths_detects_changes_under_clean_paths(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    assert manifest.dirty_paths(repo) == []
    (repo / "services" / "a.py").write_text("x = 2\n")
    (repo / "notes.txt").write_text("outside the clean paths\n")
    assert manifest.dirty_paths(repo) == ["services/a.py"]
