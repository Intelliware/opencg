"""Endpoint smoke tests for the ingestion HTTP server.

We stub the actual ingest function so tests run in isolation and exercise
the routing + background-task orchestration only.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from opencg_ingestion import server as srv
from opencg_ingestion.pipeline_runner import IngestionSummary
from opencg_ingestion.runs import RunStore
from opencg_ingestion.source_state import SourceState
from opencg_ingestion.sources import resolve_sources
from opencg_shared import openCGConfig
from opencg_shared.testing import install


@pytest.fixture
def make_client(monkeypatch):
    """Return a function that builds a TestClient with a stubbed ingest function."""

    def _build(ingest: Callable | None = None):
        app = srv.app

        async def default_ingest(repo_url: str, cfg: openCGConfig, **_kwargs):
            return IngestionSummary(parents=1, chunks=2)

        async def chosen_ingest(repo_url: str, cfg: openCGConfig, **_kwargs):
            if ingest is None:
                return await default_ingest(repo_url, cfg)
            return await ingest(repo_url, cfg)

        monkeypatch.setattr(srv, "ingest_run", chosen_ingest)
        # Pre-populate the state the lifespan would normally set up so we can
        # use a synchronous TestClient without spinning up Postgres.
        # example.com is allow-listed so tests never depend on live DNS.
        app.state.cfg = openCGConfig.model_validate(
            {"ingestion": {"git": {"allowed_hosts": ["example.com"]}}}
        )
        app.state.runs = RunStore(cap=10)
        app.state.sources = {}
        app.state.scheduler = None
        app.state.state_store = None
        install(app)
        return TestClient(app)

    return _build


def test_healthz(make_client):
    client = make_client()
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_connectors_lists_git_supported_others_deferred(make_client):
    client = make_client()
    resp = client.get("/connectors")
    assert resp.status_code == 200
    by_name = {c["name"]: c for c in resp.json()}
    assert by_name["git"]["supported"] is True
    for n in ("confluence", "custom-api", "web"):
        assert by_name[n]["supported"] is False
        assert by_name[n]["reason"].startswith("deferred:")


def test_run_git_then_runs_recent_reflects_success(make_client):
    client = make_client()
    resp = client.post("/run/git", json={"repo_url": "https://example.com/x.git"})
    assert resp.status_code == 200
    run_id = resp.json()["run_id"]
    # FastAPI TestClient runs background tasks before returning. So we should
    # already see the terminal state on the next request.
    listed = client.get("/runs/recent").json()
    assert listed[0]["run_id"] == run_id
    # Wait briefly in case scheduling jitter delays the bg task callback.
    deadline = time.monotonic() + 2.0
    while listed[0]["status"] not in ("succeeded", "failed") and time.monotonic() < deadline:
        listed = client.get("/runs/recent").json()
    assert listed[0]["status"] == "succeeded"
    assert listed[0]["parents"] == 1
    assert listed[0]["chunks"] == 2
    assert listed[0]["finished_at"] is not None


def test_run_git_failure_records_error(make_client):
    async def failing(repo_url: str, cfg: openCGConfig):
        raise RuntimeError("clone refused")

    client = make_client(ingest=failing)
    resp = client.post("/run/git", json={"repo_url": "https://example.com/x.git"})
    assert resp.status_code == 200
    run_id = resp.json()["run_id"]
    deadline = time.monotonic() + 2.0
    listed = client.get("/runs/recent").json()
    while listed[0]["status"] not in ("succeeded", "failed") and time.monotonic() < deadline:
        listed = client.get("/runs/recent").json()
    assert listed[0]["run_id"] == run_id
    assert listed[0]["status"] == "failed"
    assert "clone refused" in (listed[0]["error"] or "")


def test_run_git_validates_repo_url(make_client):
    client = make_client()
    resp = client.post("/run/git", json={"repo_url": "x"})
    assert resp.status_code == 422


@pytest.mark.parametrize(
    "repo_url",
    ["--upload-pack=touch /tmp/x", "file:///etc", "http://example.com/x.git", "/etc/passwd"],
)
def test_run_git_rejects_unsafe_repo_url_without_creating_a_run(make_client, repo_url):
    client = make_client()
    resp = client.post("/run/git", json={"repo_url": repo_url})
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "repo_url_rejected"
    assert client.get("/runs/recent").json() == []


def test_metrics_serves_multiprocess_registry(make_client, monkeypatch, tmp_path):
    """CLI runs write to PROMETHEUS_MULTIPROC_DIR; the server's /metrics sums them."""
    import os
    import subprocess
    import sys

    env = {**os.environ, "PROMETHEUS_MULTIPROC_DIR": str(tmp_path)}
    code = (
        "from opencg_shared.metrics import record_ingestion_run;"
        "record_ingestion_run(connector='git', status='succeeded', documents=4, chunks=9)"
    )
    subprocess.run([sys.executable, "-c", code], env=env, check=True)
    monkeypatch.setenv("PROMETHEUS_MULTIPROC_DIR", str(tmp_path))
    resp = make_client().get("/metrics")
    assert resp.status_code == 200
    assert 'opencg_ingestion_runs_total{connector="git",status="succeeded"} 1.0' in resp.text
    assert 'opencg_ingestion_documents_total{connector="git"} 4.0' in resp.text


def test_invalid_classification_is_400_and_queues_nothing(make_client):
    client = make_client()
    resp = client.post(
        "/run/git",
        json={"repo_url": "https://example.com/repo.git", "classification": "Top Secret"},
    )
    assert resp.status_code == 400
    assert resp.json()["detail"]["code"] == "invalid_classification"
    assert client.get("/runs/recent").json() == []


def test_classified_run_records_classification_and_requester(make_client):
    seen = {}

    async def ingest(repo_url, cfg, **kwargs):
        seen.update(kwargs)
        return IngestionSummary(parents=1, chunks=2)

    client = make_client(ingest=None)
    from opencg_ingestion import server as srv

    srv_ingest = srv.ingest_run
    try:
        srv.ingest_run = ingest
        resp = client.post(
            "/run/git",
            json={
                "repo_url": "https://example.com/repo.git",
                "classification": "confidential:legal",
            },
        )
    finally:
        srv.ingest_run = srv_ingest
    assert resp.status_code == 200
    run = client.get("/runs/recent").json()[0]
    assert run["classification"] == "confidential:legal"
    assert run["requested_by"] == "local-dev"  # the stub principal in none mode
    assert seen["classification"] == "confidential:legal"


def test_reader_cannot_start_a_run_directly(make_client):
    from opencg_shared.testing import FakeOpa

    client = make_client()
    client.app.state.opa = FakeOpa(deny_actions={"ingestion.run"})
    resp = client.post("/run/git", json={"repo_url": "https://example.com/repo.git"})
    assert resp.status_code == 403
    assert client.get("/runs/recent").json() == []
    assert client.app.state.audit_pool.actions() == [("local-dev", "ingestion.run", "deny")]


def test_oidc_mode_requires_a_token(make_client):
    from opencg_shared.testing import authenticator

    client = make_client()
    client.app.state.authenticator = authenticator(
        OPENCG__AUTH__MODE="oidc", OPENCG__AUTH__OIDC__ISSUER="http://idp/realms/opencg"
    )
    assert client.get("/connectors").status_code == 401
    assert client.get("/healthz").status_code == 200


def test_guard_runs_before_the_response():
    # Review fix: the fallback access-audit write must finish before the response.
    from opencg_ingestion import server

    (dep,) = server.app.router.dependencies
    assert dep.dependency is server.guard
    assert dep.scope == "function"


# --- configured sources (add-connector-framework) ---------------------------------


class _States:
    def __init__(self, states=None, error: Exception | None = None) -> None:
        self.states = states or {}
        self.error = error

    async def load_all(self, tenant):
        if self.error:
            raise self.error
        return self.states


def _with_sources(client, *sources, states=None, error=None, scheduler=True):
    cfg = openCGConfig.model_validate(
        {"ingestion": {"git": {"allowed_hosts": ["example.com"]}, "sources": list(sources)}}
    )
    app = client.app
    app.state.cfg = cfg
    app.state.sources = resolve_sources(cfg)
    app.state.state_store = _States(states, error)
    if scheduler:
        from opencg_ingestion.scheduler import Scheduler

        app.state.scheduler = Scheduler(
            [r.source for r in app.state.sources.values()],
            tenant=cfg.tenant,
            load_states=lambda: app.state.state_store.load_all(cfg.tenant),
            run_one=srv.run_configured,
        )
    return cfg


HANDBOOK = {
    "name": "handbook",
    "connector": "git",
    "schedule": {"every_minutes": 60},
    "options": {"repo_url": "https://git.internal.example/handbook"},
}


def test_connectors_list_configured_sources_with_status(make_client):
    client = make_client()
    finished = datetime.now(UTC) - timedelta(minutes=10)
    state = SourceState(
        source_name="handbook",
        connector="git",
        last_run_at=finished,
        last_status="succeeded",
        last_success_at=finished,
        last_embed_errors=2,
    )
    _with_sources(client, HANDBOOK, states={"handbook": state})
    body = client.get("/connectors").json()
    by_name = {c["name"]: c for c in body}
    (source,) = by_name["git"]["sources"]
    assert source["name"] == "handbook"
    assert (source["status"], source["last_status"], source["error_count"]) == (
        "scheduled",
        "succeeded",
        0,
    )
    assert source["embed_errors"] == 2
    next_run = datetime.fromisoformat(source["next_run_at"])
    assert abs((next_run - (finished + timedelta(minutes=60))).total_seconds()) < 1
    for name in ("confluence", "custom-api", "web"):
        assert by_name[name]["sources"] == []
    assert "git.internal.example" not in client.get("/connectors").text


def test_retrying_source_shows_its_redacted_error(make_client):
    client = make_client()
    state = SourceState(
        source_name="handbook",
        connector="git",
        last_run_at=datetime.now(UTC),
        last_status="failed",
        last_error="clone of <options.repo_url> failed",
        consecutive_failures=1,
    )
    _with_sources(client, HANDBOOK, states={"handbook": state})
    (source,) = client.get("/connectors").json()[0]["sources"]
    assert source["status"] == "retrying"
    assert source["error_count"] == 1
    assert source["last_error"] == "clone of <options.repo_url> failed"


def test_source_without_a_schedule_is_manual(make_client):
    client = make_client()
    manual = {**HANDBOOK, "schedule": None}
    _with_sources(client, manual)
    (source,) = client.get("/connectors").json()[0]["sources"]
    assert (source["status"], source["next_run_at"]) == ("manual", None)


def test_scheduler_disabled_reports_manual(make_client):
    client = make_client()
    _with_sources(client, HANDBOOK, scheduler=False)
    (source,) = client.get("/connectors").json()[0]["sources"]
    assert (source["status"], source["next_run_at"]) == ("manual", None)


def test_unreadable_state_still_lists_sources(make_client):
    client = make_client()
    _with_sources(client, HANDBOOK, error=RuntimeError("postgres down"))
    resp = client.get("/connectors")
    assert resp.status_code == 200
    (source,) = resp.json()[0]["sources"]
    assert source["name"] == "handbook"
    for field in (
        "last_run_at",
        "last_status",
        "last_error",
        "next_run_at",
        "error_count",
        "embed_errors",
    ):
        assert source[field] is None


def test_one_off_run_is_manual_with_no_source(make_client):
    client = make_client()
    client.post("/run/git", json={"repo_url": "https://example.com/x.git"})
    run = client.get("/runs/recent").json()[0]
    assert (run["source"], run["trigger"], run["repo"]) == (
        None,
        "manual",
        "https://example.com/x.git",
    )


@pytest.mark.asyncio
async def test_a_scheduled_run_is_listed_without_its_url(make_client, monkeypatch):
    client = make_client()
    cfg = _with_sources(client, HANDBOOK)
    seen = {}

    async def run_source(source, cfg_, **kwargs):
        seen.update(kwargs)
        return IngestionSummary(parents=2, chunks=5, tombstoned=1, embed_errors=2)

    monkeypatch.setattr(srv, "run_source", run_source)
    await srv.run_configured(cfg.ingestion.sources[0], "schedule")
    run = (await client.app.state.runs.list_recent())[0]
    assert (run.source, run.trigger, run.repo) == ("handbook", "schedule", None)
    assert (run.requested_by, run.connector, run.status) == ("opencg-scheduler", "git", "succeeded")
    assert (run.parents, run.chunks, run.tombstoned, run.embed_errors) == (2, 5, 1, 2)
    assert seen["actor"].principal == "opencg-scheduler"


@pytest.mark.asyncio
async def test_a_failed_scheduled_run_records_the_redacted_error(make_client, monkeypatch):
    from opencg_ingestion.sync import SourceRunError

    client = make_client()
    cfg = _with_sources(client, HANDBOOK)

    async def run_source(source, cfg_, **kwargs):
        raise SourceRunError("clone of <options.repo_url> failed")

    monkeypatch.setattr(srv, "run_source", run_source)
    with pytest.raises(SourceRunError):
        await srv.run_configured(cfg.ingestion.sources[0], "retry")
    run = (await client.app.state.runs.list_recent())[0]
    assert (run.status, run.trigger) == ("failed", "retry")
    assert run.error == "clone of <options.repo_url> failed"


@pytest.mark.asyncio
@pytest.mark.parametrize("warning", [None, "chat model 'x' is unavailable"])
async def test_readyz_warnings_only_when_present(monkeypatch, warning):
    class _Conn:
        async def execute(self, *_a):
            return None

    class _Acquire:
        async def __aenter__(self):
            return _Conn()

        async def __aexit__(self, *_a):
            return False

    class _Pool:
        def acquire(self):
            return _Acquire()

    class _Catalog:
        def _require_pool(self):
            return _Pool()

    class _Qdrant:
        def __init__(self, **_k):
            pass

        async def get_collections(self):
            return None

        async def close(self):
            return None

    class _Emb:
        def __init__(self, **_k):
            pass

        async def embed(self, _t):
            return None

        async def close(self):
            return None

    async def _no_missing(_conn):
        return []

    monkeypatch.setattr(srv.schema, "missing_schema", _no_missing)
    monkeypatch.setattr(srv, "AsyncQdrantClient", _Qdrant)
    monkeypatch.setattr(srv, "OllamaEmbeddings", _Emb)
    monkeypatch.setattr(srv, "model_unavailable_warning", lambda: warning)
    srv.app.state.cfg = openCGConfig.model_validate({})
    srv.app.state.catalog = _Catalog()
    body = await srv.readyz()
    if warning:
        assert body == {"status": "ready", "warnings": [warning]}
    else:
        assert body == {"status": "ready"}
