from __future__ import annotations

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).parents[3]
SCRIPT = ROOT / "tests/smoke/run.sh"


def _describe(mode: str) -> str:
    env = {
        **os.environ,
        "SMOKE_DRY_RUN": "1",
        "SMOKE_CHAT_MODE": mode,
    }
    return subprocess.run(
        ["bash", str(SCRIPT)],
        cwd=ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def test_default_smoke_mode_cannot_select_external_chat():
    output = _describe("stub")

    assert "external_chat=false" in output
    assert "max_documents=10" in output
    assert "max_chunks=20" in output


def test_cloud_canary_is_strictly_bounded():
    output = _describe("cloud")

    assert "external_chat=true" in output
    assert "max_documents=1" in output
    assert "max_chunks=2" in output


def test_chat_stub_overrides_pin_the_ollama_adapter():
    """Every stack that points chat at the Ollama-only stub also pins the adapter,
    so an operator's `OPENCG__PROVIDERS__CHAT__ADAPTER` can't reach the stub."""
    import re

    for rel in (
        "tests/smoke/lib.sh",
        "infra/compose/docker-compose.e2e.yml",
        "demo/scripts/seed.sh",
    ):
        text = (ROOT / rel).read_text()
        for name, value in (
            ("ADAPTER", "ollama"),
            ("BASE_URL", "http://smoke-chat:11434"),
            ("PROVIDER", "ollama"),
            ("MODEL", "smoke-chat"),
            ("API_KEY", ""),
        ):
            pattern = rf'OPENCG__PROVIDERS__CHAT__{name}(=|: ){re.escape(value)}(""|)[ \t]*$'
            assert re.search(pattern, text, re.MULTILINE), (rel, name)
