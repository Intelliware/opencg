"""The smoke fixture, stamped the way `fixture_create` stamps it (tests/smoke/lib.sh),
puts the copy's run token in every chunk the ingestion chunkers produce
(isolate-smoke-fixtures, design D1)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from opencg_ingestion.chunking import chunk_code_by_symbols, chunk_text, is_code_path

SMOKE = Path(__file__).resolve().parents[3] / "tests" / "smoke"
FIXTURE = SMOKE / "fixtures" / "knowledge-repo"


def _stamped_files() -> list[str]:
    """The files fixture_create stamps, from SMOKE_FIXTURE_STAMPED in lib.sh."""
    match = re.search(r'^SMOKE_FIXTURE_STAMPED="([^"]*)"$', (SMOKE / "lib.sh").read_text(), re.M)
    assert match, "SMOKE_FIXTURE_STAMPED not found in tests/smoke/lib.sh"
    return match.group(1).split()


# A main copy and its legal copy: one token is a prefix of the other, so every
# check matches whole words.
MAIN_ID, MAIN_TOKEN = "20261202101500-4242", "smk202612021015004242"
LEGAL_ID, LEGAL_TOKEN = "20261202101500-4242-legal", "smk202612021015004242legal"


def _word(token: str) -> re.Pattern[str]:
    return re.compile(rf"\b{re.escape(token)}\b")


def _stamp(destination: Path, run_id: str, token: str, *, legal: bool) -> Path:
    destination.mkdir()
    for name in _stamped_files():
        source = FIXTURE / name
        text = source.read_text().replace("SMOKE_RUN_ID", run_id).replace("SMOKE_RUN_TOKEN", token)
        if legal and source.name == "README.md":
            # fixture_add_phrase
            text += f"\nPrivileged legal matter {token}: settlement terms are restricted.\n"
        (destination / source.name).write_text(text)
    return destination


def _chunks(copy: Path):
    out = []
    for path in sorted(copy.iterdir()):
        body = path.read_text()
        out.extend(chunk_code_by_symbols(path, body) if is_code_path(path) else chunk_text(body))
    return out


def test_fixture_create_stamps_every_fixture_file():
    # One list in lib.sh: a file added to the fixture must be added there too,
    # or it would reach the index unstamped.
    assert sorted(_stamped_files()) == sorted(p.name for p in FIXTURE.iterdir())


def test_fixture_has_placeholders():
    # Every README paragraph, the heading included, so no chunk depends on
    # being merged with a neighbour to get the token.
    paragraphs = [p for p in (FIXTURE / "README.md").read_text().split("\n\n") if p.strip()]
    assert all("SMOKE_RUN_TOKEN" in p for p in paragraphs), paragraphs
    assert "SMOKE_RUN_TOKEN" in (FIXTURE / "context_tools.py").read_text()


@pytest.mark.parametrize(
    ("run_id", "token", "other", "legal"),
    [(MAIN_ID, MAIN_TOKEN, LEGAL_TOKEN, False), (LEGAL_ID, LEGAL_TOKEN, MAIN_TOKEN, True)],
)
def test_every_chunk_carries_only_its_copy_token(tmp_path, run_id, token, other, legal):
    chunks = _chunks(_stamp(tmp_path / "copy", run_id, token, legal=legal))

    assert 0 < len(chunks) < 20
    assert any(chunk.metadata.get("symbol_id") for chunk in chunks), "no code symbol chunk"
    for chunk in chunks:
        assert _word(token).search(chunk.text), f"chunk without {token}: {chunk.text!r}"
        assert not _word(other).search(chunk.text), f"chunk with {other}: {chunk.text!r}"
