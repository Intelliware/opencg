"""Structured logs from the ingestion service: CLI streams, run IDs, content-free failures."""

from __future__ import annotations

import io
import json
import logging
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner
from opencg_ingestion import cli, pipeline_runner, sync
from opencg_ingestion.connectors.base import stable_entity_id
from opencg_ingestion.connectors.git import GitDocument
from opencg_ingestion.pipeline_runner import IngestionSummary
from opencg_shared import openCGConfig
from opencg_shared.logs import configure_logging
from opentelemetry.sdk.trace import TracerProvider


@pytest.fixture
def lines():
    """configure_logging into a buffer; restore the root logger afterwards."""
    root = logging.getLogger()
    saved = list(root.handlers), root.level
    buf = io.StringIO()
    configure_logging("opencg-ingestion", stream=buf)

    def read() -> list[dict[str, Any]]:
        return [json.loads(line) for line in buf.getvalue().splitlines() if line.strip()]

    yield read
    root.handlers[:] = saved[0]
    root.setLevel(saved[1])
    logging.getLogger("uvicorn.access").disabled = False


@pytest.fixture
def restore_root():
    root = logging.getLogger()
    saved = list(root.handlers), root.level
    yield
    root.handlers[:] = saved[0]
    root.setLevel(saved[1])
    logging.getLogger("uvicorn.access").disabled = False


def test_cli_keeps_stdout_for_the_summary(monkeypatch, restore_root):
    def fake_run(*args, **kwargs):
        logging.getLogger("opencg_ingestion.pipeline_runner").info("ingesting 1 documents")
        return IngestionSummary(parents=1, chunks=2)

    monkeypatch.setattr(cli, "load_config", lambda: openCGConfig())
    monkeypatch.setattr(cli, "_telemetry", lambda cfg: None)
    monkeypatch.setattr(cli, "run_sync", fake_run)
    result = CliRunner().invoke(cli.main, ["git", "https://example.com/repo.git"])
    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        "Ingested 1 files / 2 chunks from https://example.com/repo.git truncated=none"
        " tombstoned=skipped",
        "Understandings: generated=0 skipped=0 failed=0",
    ]
    (line,) = [json.loads(x) for x in result.stderr.splitlines() if x.startswith("{")]
    assert line["service"] == "opencg-ingestion"
    assert line["message"] == "ingesting 1 documents"


def _doc(path: str = "README.md", body: str = "hello") -> GitDocument:
    return GitDocument(
        entity_id=stable_entity_id("default", f"git://repo/{path}"),
        title=path,
        body=body,
        source="git",
        source_uri=f"git://repo/{path}",
        source_revision="abc",
        content_hash="hash",
        metadata={"path": path},
    )


def _cfg():
    from opencg_shared import openCGConfig

    return openCGConfig()


@pytest.fixture(autouse=True)
def _no_database_clock(monkeypatch):
    from datetime import UTC, datetime

    async def now(cfg):
        return datetime(2026, 12, 10, tzinfo=UTC)

    monkeypatch.setattr(sync, "_database_now", now)


@pytest.mark.asyncio
async def test_run_lines_carry_the_run_id_from_clone_to_finish(monkeypatch, lines):
    import opencg_ingestion.connectors.git as git

    def fake_repo(repo_url, tenant, **_):
        logging.getLogger("opencg_ingestion.connectors.git").info("cloned %s @ abc1234", repo_url)
        yield _doc()

    async def fake_ingest(docs, **kwargs):
        assert kwargs["run_id"] == "ingest-r1"
        logging.getLogger("opencg_ingestion.pipeline_runner").warning("embed failed")
        return IngestionSummary(parents=1, chunks=3)

    monkeypatch.setattr(git, "ingest_repo", fake_repo)
    monkeypatch.setattr(sync, "ingest_documents", fake_ingest)
    await pipeline_runner.run(
        "https://user:fake-pw@git.example.com/org/repo.git", _cfg(), "default", run_id="ingest-r1"
    )
    got = [line for line in lines() if line["logger"] != "opencg_shared.config"]
    assert [line["message"].split(" ")[0] for line in got] == [
        "cloned",
        "ingesting",
        "embed",
        "ingestion",
    ]
    assert all(line["correlation_id"] == "ingest-r1" for line in got)
    assert "fake-pw" not in json.dumps(got)
    assert "https://[REDACTED]@git.example.com/org/repo.git" in got[0]["message"]
    last = got[-1]
    assert last["message"] == "ingestion run finished"
    assert last["level"] == "info"
    assert last["status"] == "succeeded"
    assert last["documents"] == 1 and last["chunks"] == 3
    assert isinstance(last["duration_ms"], int)


@pytest.mark.asyncio
async def test_failed_run_logs_a_failed_finish_line(monkeypatch, lines):
    import opencg_ingestion.connectors.git as git

    def broken_repo(repo_url, tenant, **_):
        raise RuntimeError("clone failed: secret-plan.md line 3")

    monkeypatch.setattr(git, "ingest_repo", broken_repo)
    with pytest.raises(RuntimeError):
        await pipeline_runner.run("https://git.example.com/org/repo.git", _cfg(), "default")
    (last,) = [line for line in lines() if line["logger"] != "opencg_shared.config"]
    assert last["message"] == "ingestion run finished"
    assert last["level"] == "error"
    assert last["status"] == "failed"
    assert last["error_type"] == "RuntimeError"
    assert last["correlation_id"].startswith("ingest-")
    assert "secret-plan" not in json.dumps(last)


@pytest.mark.asyncio
async def test_graphifyy_failure_logs_type_and_source_not_the_quote(monkeypatch, lines):
    import graphify.extract as gex

    def quoting_extract(paths, **_):
        raise ValueError("unexpected token at line 3: 'ACQUIRE NORTHWIND QUIETLY'")

    monkeypatch.setattr(gex, "extract", quoting_extract)
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    spans = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(spans))
    tracer = provider.get_tracer("test")
    chunks, graph = await pipeline_runner._extract_code(
        tracer, _doc("src/plan.py", "x = 1\n"), Path("src/plan.py")
    )
    assert graph is None and chunks
    (line,) = [x for x in lines() if x["message"].startswith("graphifyy failed")]
    assert "ValueError" in line["message"]
    assert "git://repo/src/plan.py" in line["message"]
    assert "NORTHWIND" not in json.dumps(lines())
    # The span carries the type only: span events reach the collector's log and Tempo.
    (span,) = spans.get_finished_spans()
    assert span.attributes["error.type"] == "ValueError"
    assert not span.events
    assert "NORTHWIND" not in json.dumps(dict(span.attributes))
