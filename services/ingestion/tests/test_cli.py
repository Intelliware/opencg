import pytest
from click.testing import CliRunner
from opencg_ingestion.cli import main
from opencg_ingestion.pipeline_runner import IngestionSummary
from opencg_shared import openCGConfig


def test_git_cli_rejects_non_positive_limits():
    runner = CliRunner()

    result = runner.invoke(main, ["git", "https://example.com/repo.git", "--max-chunks", "0"])

    assert result.exit_code == 2
    assert "--max-chunks" in result.output


def test_git_cli_reports_limits_and_truncation(monkeypatch):
    monkeypatch.setattr("opencg_ingestion.cli.load_config", lambda: openCGConfig())
    monkeypatch.setattr("opencg_ingestion.cli._telemetry", lambda cfg: None)
    monkeypatch.setattr(
        "opencg_ingestion.cli.run_sync",
        lambda *args, **kwargs: IngestionSummary(
            parents=1,
            chunks=2,
            document_limit=1,
            chunk_limit=2,
            documents_truncated=True,
            chunks_truncated=True,
        ),
    )
    runner = CliRunner()

    result = runner.invoke(
        main,
        [
            "git",
            "https://example.com/repo.git",
            "--max-documents",
            "1",
            "--max-chunks",
            "2",
        ],
    )

    assert result.exit_code == 0
    assert "limits=max_documents=1,max_chunks=2" in result.output
    assert "truncated=documents,chunks" in result.output
    assert result.output.splitlines()[0].endswith("tombstoned=skipped")


def test_git_cli_reports_the_tombstone_count(monkeypatch):
    monkeypatch.setattr("opencg_ingestion.cli.load_config", lambda: openCGConfig())
    monkeypatch.setattr("opencg_ingestion.cli._telemetry", lambda cfg: None)
    monkeypatch.setattr(
        "opencg_ingestion.cli.run_sync",
        lambda *args, **kwargs: IngestionSummary(parents=3, chunks=6, tombstoned=5),
    )

    result = CliRunner().invoke(main, ["git", "https://example.com/repo.git"])

    assert result.exit_code == 0
    assert result.output.splitlines()[0].endswith("truncated=none tombstoned=5")


def _sources_config(tmp_path, monkeypatch, sources):
    import yaml

    path = tmp_path / "opencg.yaml"
    path.write_text(yaml.safe_dump({"ingestion": {"sources": sources}}))
    monkeypatch.setenv("OPENCG_CONFIG", str(path))


HANDBOOK = {
    "name": "handbook",
    "connector": "git",
    "options": {"repo_url": "https://example.com/handbook.git"},
}


def test_source_cli_runs_a_configured_source(tmp_path, monkeypatch):
    from opencg_ingestion import sync

    _sources_config(tmp_path, monkeypatch, [HANDBOOK])
    seen = {}

    async def run_source(source, cfg, tenant, **kwargs):
        seen.update(kwargs, name=source.name)
        return IngestionSummary(parents=3, chunks=7, tombstoned=2, skipped=1, embed_errors=0)

    monkeypatch.setattr(sync, "run_source", run_source)
    monkeypatch.setattr("opencg_ingestion.cli.setup_otel", lambda *a, **k: None)
    result = CliRunner().invoke(main, ["source", "handbook"])
    assert result.exit_code == 0, result.output
    assert "Ingested 3 files / 7 chunks from source handbook" in result.output
    assert "source=handbook tombstoned=2 skipped=1" in result.output
    assert seen["name"] == "handbook"
    assert seen["use_cursor"] is True
    assert seen["actor"].principal == "opencg-ingest"

    result = CliRunner().invoke(main, ["source", "handbook", "--full"])
    assert seen["use_cursor"] is False


def test_source_cli_reports_an_unchanged_source(tmp_path, monkeypatch):
    from opencg_ingestion import sync

    _sources_config(tmp_path, monkeypatch, [HANDBOOK])

    async def run_source(source, cfg, tenant, **kwargs):
        return IngestionSummary(parents=0, chunks=0, unchanged=True)

    monkeypatch.setattr(sync, "run_source", run_source)
    monkeypatch.setattr("opencg_ingestion.cli.setup_otel", lambda *a, **k: None)
    result = CliRunner().invoke(main, ["source", "handbook"])
    assert result.exit_code == 0
    assert "unchanged source=handbook" in result.output


def test_source_cli_rejects_an_unknown_name(tmp_path, monkeypatch):
    from opencg_ingestion import sync

    _sources_config(tmp_path, monkeypatch, [HANDBOOK])

    async def run_source(*args, **kwargs):
        raise AssertionError("ran")

    monkeypatch.setattr(sync, "run_source", run_source)
    result = CliRunner().invoke(main, ["source", "nope"])
    assert result.exit_code != 0
    assert "unknown source 'nope'" in result.output


def test_source_cli_stops_on_an_invalid_source(tmp_path, monkeypatch):
    _sources_config(tmp_path, monkeypatch, [{"name": "bad", "connector": "gopher"}])
    result = CliRunner().invoke(main, ["source", "bad"])
    assert result.exit_code != 0
    assert "source 'bad': connector: unknown connector 'gopher'" in result.output


def test_git_cli_ignores_the_sources(tmp_path, monkeypatch):
    _sources_config(tmp_path, monkeypatch, [{"name": "bad", "connector": "gopher"}])
    monkeypatch.setattr(
        "opencg_ingestion.cli.run_sync",
        lambda *args, **kwargs: IngestionSummary(parents=1, chunks=1),
    )
    result = CliRunner().invoke(main, ["git", "https://example.com/repo.git"])
    assert result.exit_code == 0
    assert "Ingested 1 files / 1 chunks from https://example.com/repo.git" in result.output


def _two_tenants() -> openCGConfig:
    return openCGConfig.model_validate({"tenancy": {"tenants": ["default", "acme"]}})


@pytest.mark.parametrize("command", [["git", "https://example.com/repo.git"], ["re-extract"]])
def test_an_unlisted_tenant_is_refused(monkeypatch, command):
    monkeypatch.setattr("opencg_ingestion.cli.load_config", _two_tenants)
    called = []
    monkeypatch.setattr("opencg_ingestion.cli.run_sync", lambda *a, **k: called.append(a))
    monkeypatch.setattr("opencg_ingestion.cli.reextract_sync", lambda *a, **k: called.append(a))

    result = CliRunner().invoke(main, [*command, "--tenant", "ghost"])

    assert result.exit_code == 2
    assert "ghost" in result.output
    assert called == []


def test_a_listed_tenant_reaches_the_run(monkeypatch):
    monkeypatch.setattr("opencg_ingestion.cli.load_config", _two_tenants)
    monkeypatch.setattr("opencg_ingestion.cli._telemetry", lambda cfg: None)
    seen = []

    def fake_run(repo_url, cfg, tenant, **kwargs):
        seen.append(tenant)
        return IngestionSummary(parents=1, chunks=1)

    monkeypatch.setattr("opencg_ingestion.cli.run_sync", fake_run)

    result = CliRunner().invoke(main, ["git", "https://example.com/repo.git", "--tenant", "acme"])

    assert result.exit_code == 0
    assert seen == ["acme"]


def test_detect_communities_prints_the_run(monkeypatch):
    from opencg_ingestion.communities import job

    seen = {}

    async def run_on_url(url, cfg, *, trigger, force=False):
        seen.update(trigger=trigger, force=force)
        return job.RunResult("succeeded", run_id="r1", community_count=2)

    monkeypatch.setattr(job, "run_on_url", run_on_url)
    monkeypatch.setattr("opencg_ingestion.cli.setup_otel", lambda *a, **k: None)
    result = CliRunner().invoke(main, ["detect-communities", "--force"])
    assert result.exit_code == 0
    assert "succeeded run=r1 communities=2" in result.output
    assert seen == {"trigger": "cli", "force": True}


def test_detect_communities_refuses_when_disabled(monkeypatch):
    monkeypatch.setenv("OPENCG__GRAPH__COMMUNITIES__ENABLED", "false")
    result = CliRunner().invoke(main, ["detect-communities"])
    assert result.exit_code != 0
    assert "graph.communities.enabled is false" in result.output


def test_detect_communities_fails_the_command_on_a_failed_run(monkeypatch):
    from opencg_ingestion.communities import job

    async def run_on_url(url, cfg, *, trigger, force=False):
        return job.RunResult("failed", run_id="r1", error="boom")

    monkeypatch.setattr(job, "run_on_url", run_on_url)
    monkeypatch.setattr("opencg_ingestion.cli.setup_otel", lambda *a, **k: None)
    result = CliRunner().invoke(main, ["detect-communities"])
    assert result.exit_code != 0 and "error=boom" in result.output
