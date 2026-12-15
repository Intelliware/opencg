"""Endpoint smoke tests for the ingestion HTTP server.

We stub the actual ingest function so tests run in isolation and exercise
the routing + background-task orchestration only.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from conftest import MemoryRunStore, make_catalog
from fastapi.testclient import TestClient
from opencg_ingestion import server as srv
from opencg_ingestion.pipeline_runner import IngestionSummary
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
            return IngestionSummary(parents=1, chunks=2, tombstoned=3)

        async def chosen_ingest(repo_url: str, cfg: openCGConfig, tenant: str, **_kwargs):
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
        app.state.runs = MemoryRunStore()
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


def test_connectors_lists_git_and_web_supported_others_deferred(make_client):
    client = make_client()
    resp = client.get("/connectors")
    assert resp.status_code == 200
    by_name = {c["name"]: c for c in resp.json()}
    assert by_name["git"]["supported"] is True
    assert by_name["custom-api"]["supported"] is True
    assert by_name["custom-api"]["sources"] == []
    assert by_name["web"]["supported"] is True
    assert by_name["web"]["sources"] == []
    for n in ("confluence",):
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
    assert listed[0]["tombstoned"] == 3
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

    async def ingest(repo_url, cfg, tenant, **kwargs):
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
    # The sweep's audit rows are attributed to the request's identity.
    assert seen["actor"].principal == "local-dev"
    assert set(seen["actor"].roles) == {"admin", "reader"}
    assert seen["actor"].auth_method == "none"
    assert run["status"] == "succeeded" and run["tombstoned"] is None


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
    for name in ("custom-api", "confluence", "web"):
        assert by_name[name]["sources"] == []
    assert by_name["custom-api"]["supported"] is True
    assert "git.internal.example" not in client.get("/connectors").text


def test_web_sources_are_listed_without_their_urls(make_client):
    client = make_client()
    _with_sources(
        client,
        {
            "name": "handbook-site",
            "connector": "web",
            "options": {
                "start_urls": ["https://intranet.example.com/handbook/"],
                "allowed_prefixes": ["https://intranet.example.com/"],
            },
        },
    )
    resp = client.get("/connectors")
    by_name = {c["name"]: c for c in resp.json()}
    assert by_name["web"]["supported"] is True
    assert [s["name"] for s in by_name["web"]["sources"]] == ["handbook-site"]
    assert "intranet.example.com" not in resp.text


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

    async def run_source(source, cfg_, tenant, **kwargs):
        seen.update(kwargs)
        return IngestionSummary(parents=2, chunks=5, tombstoned=1, embed_errors=2)

    monkeypatch.setattr(srv, "run_source", run_source)
    await srv.run_configured(cfg.ingestion.sources[0], "schedule")
    run = (await client.app.state.runs.list_recent("default"))[0]
    assert (run.source, run.trigger, run.repo) == ("handbook", "schedule", None)
    assert (run.requested_by, run.connector, run.status) == ("opencg-scheduler", "git", "succeeded")
    assert (run.parents, run.chunks, run.tombstoned, run.embed_errors) == (2, 5, 1, 2)
    assert seen["actor"].principal == "opencg-scheduler"


@pytest.mark.asyncio
async def test_a_failed_scheduled_run_records_the_redacted_error(make_client, monkeypatch):
    from opencg_ingestion.sync import SourceRunError

    client = make_client()
    cfg = _with_sources(client, HANDBOOK)

    async def run_source(source, cfg_, tenant, **kwargs):
        raise SourceRunError("clone of <options.repo_url> failed")

    monkeypatch.setattr(srv, "run_source", run_source)
    with pytest.raises(SourceRunError):
        await srv.run_configured(cfg.ingestion.sources[0], "retry")
    run = (await client.app.state.runs.list_recent("default"))[0]
    assert (run.status, run.trigger) == ("failed", "retry")
    assert run.error == "clone of <options.repo_url> failed"


# --- readiness names the description script (add-entity-descriptions) --------


class _SchemaConn:
    def __init__(self, columns: list[tuple[str, str]]) -> None:
        self.columns = columns

    async def execute(self, sql: str, *args) -> None:
        return None

    async def fetch(self, sql: str, *args):
        return [
            {"table_schema": "opencg", "table_name": t, "column_name": c}
            for t, c in self.columns
            if t in args[0]
        ]


class _SchemaAcquire:
    def __init__(self, conn: _SchemaConn) -> None:
        self.conn = conn

    async def __aenter__(self) -> _SchemaConn:
        return self.conn

    async def __aexit__(self, *exc) -> None:
        return None


class _SchemaCatalog:
    def __init__(self, columns: list[tuple[str, str]]) -> None:
        self.conn = _SchemaConn(columns)

    def _require_pool(self):
        return self

    def acquire(self) -> _SchemaAcquire:
        return _SchemaAcquire(self.conn)


def test_readyz_names_the_description_script_when_the_column_is_missing(make_client):
    client = make_client()
    srv.app.state.catalog = _SchemaCatalog(
        [
            ("audit_log", "estimated_cost_usd"),
            ("audit_log", "usage_by_provider"),
            ("audit_log", "auth_method"),
            ("access_audit_log", "id"),
            ("entity", "search_tsv"),
            ("entity_edit_log", "edit_id"),
            ("entity", "understanding"),
            ("understanding_rating", "rating_id"),
        ]
    )
    resp = client.get("/readyz")
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "opencg.entity.description" in detail
    assert "096_entity_description.sql" in detail


def test_readyz_names_the_understanding_script_when_the_rating_table_is_missing(make_client):
    client = make_client()
    srv.app.state.catalog = _SchemaCatalog(
        [
            ("audit_log", "estimated_cost_usd"),
            ("audit_log", "usage_by_provider"),
            ("audit_log", "auth_method"),
            ("access_audit_log", "id"),
            ("entity", "search_tsv"),
            ("entity", "description"),
            ("entity_edit_log", "edit_id"),
            ("entity", "understanding"),
        ]
    )
    resp = client.get("/readyz")
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "opencg.understanding_rating" in detail
    assert "097_document_understanding.sql" in detail


# --- /readyz embedding probe (add-provider-adapters) ------------------------------


class _ReadyConn:
    async def execute(self, sql: str):
        return None


class _ReadyPool:
    def acquire(self):
        import contextlib

        @contextlib.asynccontextmanager
        async def _cm():
            yield _ReadyConn()

        return _cm()


class _Qdrant:
    def __init__(self, url: str) -> None:
        return None

    async def get_collections(self):
        return []

    async def close(self) -> None:
        return None


class _ProbeEmbeddings:
    def __init__(self, fail: bool) -> None:
        self.fail = fail
        self.closed = False

    async def embed(self, text: str):
        from opencg_pipeline.providers import EmbeddingResult

        if self.fail:
            raise RuntimeError("connection refused")
        return EmbeddingResult(vector=[0.1], tokens_in=2, model="probe-model", provider="probe")

    async def close(self) -> None:
        self.closed = True


def _probe_state(monkeypatch, embeddings: _ProbeEmbeddings) -> None:
    from types import SimpleNamespace

    async def no_missing(conn):
        return {}

    monkeypatch.setattr(srv.schema, "missing_schema", no_missing)
    monkeypatch.setattr(srv, "AsyncQdrantClient", _Qdrant)
    monkeypatch.setattr(srv, "build_embeddings", lambda cfg: embeddings)
    monkeypatch.setattr(
        srv.app,
        "state",
        SimpleNamespace(
            cfg=openCGConfig(), catalog=SimpleNamespace(_require_pool=lambda: _ReadyPool())
        ),
    )


@pytest.mark.asyncio
async def test_readyz_probe_tokens_are_counted(monkeypatch):
    from opencg_shared import metrics

    labels = {
        "stage": "readyz_probe",
        "model": "probe-model",
        "provider": "probe",
        "tenant": "default",
        "direction": "in",
    }
    before = metrics.REGISTRY.get_sample_value("opencg_tokens_total", labels) or 0.0
    embeddings = _ProbeEmbeddings(fail=False)
    _probe_state(monkeypatch, embeddings)
    assert await srv.readyz() == {"status": "ready"}
    assert metrics.REGISTRY.get_sample_value("opencg_tokens_total", labels) == before + 2
    assert embeddings.closed


@pytest.mark.asyncio
async def test_readyz_probe_failure_is_labelled_embeddings(monkeypatch):
    from fastapi import HTTPException

    embeddings = _ProbeEmbeddings(fail=True)
    _probe_state(monkeypatch, embeddings)
    with pytest.raises(HTTPException) as err:
        await srv.readyz()
    assert err.value.status_code == 503
    assert err.value.detail == "embeddings: connection refused"
    assert embeddings.closed


@pytest.mark.asyncio
@pytest.mark.parametrize("warning", [None, "chat model unavailable"])
async def test_readyz_warnings_only_when_present(monkeypatch, warning):
    _probe_state(monkeypatch, _ProbeEmbeddings(fail=False))
    monkeypatch.setattr(srv, "model_unavailable_warning", lambda: warning)
    body = await srv.readyz()
    assert body == ({"status": "ready", "warnings": [warning]} if warning else {"status": "ready"})


def test_policy_unavailable_counts_ingestion_service_and_action(make_client):
    from opencg_shared.metrics import REGISTRY
    from opencg_shared.testing import FakeOpa

    client = make_client()
    client.app.state.opa = FakeOpa(unavailable=True)
    before = (
        REGISTRY.get_sample_value(
            "opencg_policy_unavailable_total",
            {"service": "ingestion", "action": "ingestion.read"},
        )
        or 0.0
    )

    resp = client.get("/connectors")

    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "policy_unavailable"
    after = (
        REGISTRY.get_sample_value(
            "opencg_policy_unavailable_total",
            {"service": "ingestion", "action": "ingestion.read"},
        )
        or 0.0
    )
    assert after == before + 1.0


# --- on-demand kind induction (add-domain-ontology, design I16) -------------------

_CHAT = {"provider": "ollama", "base_url": "http://chat:11434", "model": "m"}


def _with_cfg(client, **providers):
    client.app.state.cfg = openCGConfig.model_validate({"providers": providers})


def test_induce_runs_in_the_background_for_the_source(make_client, monkeypatch):
    client = make_client()
    _with_cfg(client, chat=_CHAT)
    seen: list[str] = []

    async def induce(cfg, source):
        from opencg_pipeline.graph.kinds import OntologySummary

        seen.append(source)
        return OntologySummary()

    monkeypatch.setattr(srv.ontology, "induce", induce)
    resp = client.post("/ontology/induce", json={"source": "handbook"})
    assert resp.status_code == 202
    assert resp.json() == {"status": "accepted", "source": "git://handbook/"}
    assert seen == ["git://handbook/"]


@pytest.mark.parametrize(
    "providers",
    [{}, {"chat": _CHAT, "extraction": {"enabled": False}}],
    ids=["no chat model", "extraction off"],
)
def test_induce_without_a_chat_model_is_refused(make_client, monkeypatch, providers):
    client = make_client()
    _with_cfg(client, **providers)

    async def induce(cfg, source):
        raise AssertionError("induction started")

    monkeypatch.setattr(srv.ontology, "induce", induce)
    resp = client.post("/ontology/induce", json={"source": "handbook"})
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "extraction_disabled"


def test_induce_needs_graph_write(make_client, monkeypatch):
    from opencg_shared.testing import FakeOpa

    client = make_client()
    _with_cfg(client, chat=_CHAT)
    install(client.app, opa=FakeOpa(deny_actions={"graph.write"}))

    async def induce(cfg, source):
        raise AssertionError("induction started")

    monkeypatch.setattr(srv.ontology, "induce", induce)
    assert client.post("/ontology/induce", json={"source": "handbook"}).status_code == 403


def test_run_history_is_scoped_to_the_callers_tenant(make_client, monkeypatch):
    seen: list[str] = []

    async def ingest(repo_url, cfg, **_kwargs):
        return IngestionSummary(parents=1, chunks=1)

    async def tenant_ingest(repo_url, cfg, tenant, **_kwargs):
        seen.append(tenant)
        return IngestionSummary(parents=1, chunks=1)

    client = make_client(ingest)
    monkeypatch.setattr(srv, "ingest_run", tenant_ingest)
    monkeypatch.setattr(srv, "tenant_of", lambda request: request.headers["x-test-tenant"])

    body = {"repo_url": "https://example.com/x.git"}
    assert client.post("/run/git", json=body, headers={"x-test-tenant": "acme"}).status_code == 200

    acme = client.get("/runs/recent", headers={"x-test-tenant": "acme"}).json()
    other = client.get("/runs/recent", headers={"x-test-tenant": "default"}).json()
    assert [r["repo"] for r in acme] == ["https://example.com/x.git"]
    assert other == []
    assert seen == ["acme"]


def test_induce_runs_for_the_callers_tenant(make_client, monkeypatch):
    """An acme caller's induction reads and writes acme, not the deployment tenant."""
    client = make_client()
    client.app.state.cfg = openCGConfig.model_validate(
        {"providers": {"chat": _CHAT}, "tenancy": {"tenants": ["default", "acme"]}}
    )
    seen: list[str] = []

    async def induce(cfg, source):
        from opencg_pipeline.graph.kinds import OntologySummary

        seen.append(cfg.tenant)
        return OntologySummary()

    monkeypatch.setattr(srv.ontology, "induce", induce)
    monkeypatch.setattr(srv, "tenant_of", lambda request: request.headers["x-test-tenant"])
    resp = client.post(
        "/ontology/induce", json={"source": "handbook"}, headers={"x-test-tenant": "acme"}
    )
    assert resp.status_code == 202
    assert seen == ["acme"]
    assert client.app.state.cfg.tenant == "default"


def test_the_kind_store_uses_the_configs_tenant(monkeypatch):
    """`ontology._with_runner` builds the KindStore for `cfg.tenant` (the caller's copy)."""
    import asyncio

    from opencg_ingestion import ontology

    built: list[str] = []

    class _Catalog:
        def __init__(self, url):
            pass

        async def connect(self):
            pass

        async def close(self):
            pass

        def _require_pool(self):
            return object()

    class _Closable:
        async def close(self):
            pass

    def kind_store(pool, tenant):
        built.append(tenant)
        return object()

    monkeypatch.setattr(ontology, "CatalogStore", _Catalog)
    monkeypatch.setattr(ontology, "build_chat", lambda endpoint: _Closable())
    monkeypatch.setattr(ontology, "build_embeddings", lambda cfg: _Closable())
    monkeypatch.setattr(ontology, "KindStore", kind_store)
    monkeypatch.setattr(ontology, "OntologyRunner", lambda **kw: kw)
    cfg = openCGConfig.model_validate(
        {"providers": {"chat": _CHAT}, "tenancy": {"tenants": ["default", "acme"]}}
    ).for_tenant("acme")

    async def work(runner):
        assert runner["cfg"].tenant == "acme"
        from opencg_pipeline.graph.kinds import OntologySummary

        return OntologySummary()

    asyncio.run(ontology._with_runner(cfg, work))
    assert built == ["acme"]


# --- durable run history (add-durable-ingestion-runs) -------------------------


def _sample(name: str, labels: dict[str, str]) -> float:
    from opencg_shared import metrics

    return metrics.REGISTRY.get_sample_value(name, labels) or 0.0


def _errors(op: str) -> float:
    return _sample("opencg_ingestion_run_record_errors_total", {"op": op})


def test_run_is_refused_with_503_and_nothing_started_when_the_record_cannot_be_made(make_client):
    client = make_client()
    client.app.state.runs.fail["add"] = RuntimeError("connection refused")
    before = _errors("add")
    resp = client.post("/run/git", json={"repo_url": "https://example.com/repo.git"})
    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "run_history_unavailable"
    assert _errors("add") == before + 1
    assert client.app.state.runs.rows == []


def test_a_failed_record_update_never_fails_the_ingest(make_client):
    client = make_client()
    client.app.state.runs.fail["update"] = RuntimeError("connection lost")
    before = _errors("update")
    resp = client.post("/run/git", json={"repo_url": "https://example.com/repo.git"})
    assert resp.status_code == 200
    # Both the running and the succeeded update failed; the run row is still queued.
    assert _errors("update") == before + 2
    assert [r.status for r in client.app.state.runs.rows] == ["queued"]


def test_a_finished_run_prunes_history(make_client):
    client = make_client()
    client.post("/run/git", json={"repo_url": "https://example.com/repo.git"})
    assert client.app.state.runs.pruned == 1


def test_a_failed_prune_is_counted_and_the_run_still_succeeds(make_client):
    client = make_client()
    client.app.state.runs.fail["prune"] = RuntimeError("boom")
    before = _errors("prune")
    client.post("/run/git", json={"repo_url": "https://example.com/repo.git"})
    assert _errors("prune") == before + 1
    assert client.get("/runs/recent").json()[0]["status"] == "succeeded"


@pytest.mark.asyncio
async def test_a_scheduled_tick_is_skipped_when_the_record_cannot_be_made(make_client, monkeypatch):
    client = make_client()
    cfg = _with_sources(client, HANDBOOK)
    client.app.state.runs.fail["add"] = RuntimeError("down")
    started = []

    async def run_source(source, cfg_, **kwargs):
        started.append(source.name)
        return IngestionSummary()

    monkeypatch.setattr(srv, "run_source", run_source)
    before = _errors("add")
    with pytest.raises(srv.RunRecordUnavailable):
        await srv.run_configured(cfg.ingestion.sources[0], "schedule")
    assert started == [] and _errors("add") == before + 1


def _start_service(monkeypatch, rows, **fail):
    """Run the real lifespan over a shared `rows` list, as a service restart would."""
    from opencg_shared import openCGConfig as Cfg

    world = type("W", (), {})()
    world.catalog_connects = 0
    store = MemoryRunStore(rows, fail=fail)
    cfg = Cfg()
    monkeypatch.setattr(srv, "load_config", lambda: cfg)
    monkeypatch.setattr(srv, "CatalogStore", make_catalog(world))
    monkeypatch.setattr(srv, "RunStore", lambda pool, tenant, **kw: store)
    monkeypatch.setattr(srv, "setup_otel", lambda *a, **k: None)
    monkeypatch.setattr(srv, "startup_checks", lambda settings: None)
    monkeypatch.setattr(srv, "resolve_sources", lambda cfg: {})
    from opencg_shared.testing import FakeOpa, authenticator

    class _Opa(FakeOpa):
        async def close(self) -> None:
            return None

    monkeypatch.setattr(srv, "OpaClient", _Opa)
    monkeypatch.setattr(srv, "Authenticator", lambda settings: authenticator())
    return TestClient(srv.app), store


def test_history_survives_a_restart_and_interrupted_runs_are_marked(make_client, monkeypatch):
    client = make_client()
    client.post("/run/git", json={"repo_url": "https://example.com/done.git"})
    rows = client.app.state.runs.rows
    queued = rows[0].model_copy(update={"run_id": "11111111-1111-1111-1111-111111111111"})
    running = queued.model_copy(
        update={"run_id": "22222222-2222-2222-2222-222222222222", "status": "running"}
    )
    queued = queued.model_copy(update={"status": "queued"})
    rows.extend([queued, running])
    before = _sample("opencg_ingestion_runs_total", {"connector": "git", "status": "interrupted"})
    new_client, _ = _start_service(monkeypatch, rows)
    with new_client:
        listed = new_client.get("/runs/recent").json()
    by_id = {r["run_id"]: r for r in listed}
    assert len(listed) == 3
    assert by_id[queued.run_id]["status"] == "interrupted"
    assert by_id[running.run_id]["status"] == "interrupted"
    assert "no terminal status was recorded" in by_id[running.run_id]["error"]
    assert by_id[running.run_id]["finished_at"] is not None
    assert [r["status"] for r in listed].count("succeeded") == 1
    after = _sample("opencg_ingestion_runs_total", {"connector": "git", "status": "interrupted"})
    assert after == before + 2


def test_a_run_whose_final_update_failed_reads_interrupted_after_a_restart(
    make_client, monkeypatch
):
    client = make_client()
    store = client.app.state.runs
    store.fail["update"] = RuntimeError("lost")
    client.post("/run/git", json={"repo_url": "https://example.com/repo.git"})
    assert [r.status for r in store.rows] == ["queued"]
    new_client, _ = _start_service(monkeypatch, store.rows)
    with new_client:
        run = new_client.get("/runs/recent").json()[0]
    assert run["status"] == "interrupted"
    assert "may have finished" in run["error"]


def test_a_failed_recovery_is_counted_and_startup_continues(make_client, monkeypatch):
    client = make_client()
    client.post("/run/git", json={"repo_url": "https://example.com/repo.git"})
    rows = client.app.state.runs.rows
    rows[0] = rows[0].model_copy(update={"status": "running"})
    before = _errors("recover")
    new_client, _ = _start_service(
        monkeypatch, rows, recover_interrupted=RuntimeError("no such table")
    )
    with new_client:
        assert new_client.get("/healthz").status_code == 200
        assert new_client.get("/runs/recent").json()[0]["status"] == "running"
    assert _errors("recover") == before + 1


def _seed(client, n: int, **fields):
    from opencg_shared import IngestionRun

    base = datetime(2026, 12, 1, tzinfo=UTC)
    for i in range(n):
        client.app.state.runs.rows.append(
            IngestionRun(
                run_id=f"00000000-0000-0000-0000-{i:012d}",
                connector="git",
                started_at=base - timedelta(minutes=i),
                status=fields.get("status", "succeeded"),
                source=fields.get("source"),
            )
        )


def test_runs_pages_newest_first_without_gaps_or_repeats(make_client):
    client = make_client()
    _seed(client, 120)
    seen, cursor, sizes = [], None, []
    while True:
        params = {"limit": 50, **({"before": cursor} if cursor else {})}
        page = client.get("/runs", params=params).json()
        sizes.append(len(page["runs"]))
        seen += [r["run_id"] for r in page["runs"]]
        cursor = page["next_before"]
        if cursor is None:
            break
    assert sizes == [50, 50, 20]
    assert len(set(seen)) == 120
    assert seen == sorted(seen)  # newest first = lowest minute offset = lowest id


def test_runs_filters_by_source_and_status(make_client):
    client = make_client()
    _seed(client, 3, source="a")
    _seed(client, 2, source="b", status="failed")
    only_b = client.get("/runs", params={"source": "b"}).json()["runs"]
    assert {r["source"] for r in only_b} == {"b"}
    failed = client.get("/runs", params={"status": "failed", "source": "b"}).json()["runs"]
    assert len(failed) == 2
    assert client.get("/runs", params={"status": "interrupted"}).json()["runs"] == []


@pytest.mark.parametrize(
    "params",
    [{"limit": 0}, {"limit": 201}, {"limit": "x"}, {"status": "bogus"}, {"before": "not-a-cursor"}],
)
def test_runs_rejects_bad_query_with_400(make_client, params):
    client = make_client()
    assert client.get("/runs", params=params).status_code == 400


def test_runs_requires_ingestion_read_in_oidc_mode(make_client):
    from opencg_shared.testing import FakeOpa

    client = make_client()
    client.app.state.opa = FakeOpa(deny_actions={"ingestion.read"})
    assert client.get("/runs").status_code == 403
    assert client.get("/runs/recent").status_code == 403


def test_readyz_reports_missing_replay_schema(make_client):
    class _Conn:
        async def execute(self, _sql):
            pass

        async def fetch(self, _sql, tables):
            present = [
                ("audit_log", "estimated_cost_usd"),
                ("audit_log", "usage_by_provider"),
                ("audit_log", "auth_method"),
                ("access_audit_log", "id"),
                ("entity", "search_tsv"),
                ("audit_replay_log", "id"),
            ]
            return [
                {"table_schema": "opencg", "table_name": t, "column_name": c}
                for (t, c) in present
                if t in tables
            ]

    class _Acquire:
        async def __aenter__(self):
            return _Conn()

        async def __aexit__(self, *exc):
            return None

    class _Pool:
        def acquire(self):
            return _Acquire()

    class _Catalog:
        def _require_pool(self):
            return _Pool()

    client = make_client()
    srv.app.state.catalog = _Catalog()
    resp = client.get("/readyz")
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "opencg.context_text" in detail
    assert "opencg.audit_log.fragment_provenance" in detail
    assert "118_audit_replay.sql" in detail


class _FakeCatalog:
    def __init__(self, url):
        self.closed = False

    async def connect(self):
        pass

    def _require_pool(self):
        return object()

    async def close(self):
        self.closed = True


async def _lifespan_state(monkeypatch, communities: dict):
    cfg = openCGConfig.model_validate({"graph": {"communities": communities}})
    monkeypatch.setattr(srv, "load_config", lambda: cfg)
    monkeypatch.setattr(srv, "startup_checks", lambda _s: None)
    monkeypatch.setattr(srv, "setup_otel", lambda *a, **k: None)
    monkeypatch.setattr(srv, "CatalogStore", _FakeCatalog)
    monkeypatch.setattr(srv, "SourceStateStore", lambda pool: None)
    return srv.app


@pytest.mark.asyncio
async def test_lifespan_starts_and_cancels_the_communities_loop(monkeypatch):
    app = await _lifespan_state(monkeypatch, {"every_minutes": 5})
    async with srv.lifespan(app):
        task = app.state.communities_task
        assert task is not None and not task.done()
    assert task.cancelled() or task.done()


@pytest.mark.asyncio
@pytest.mark.parametrize("communities", [{"every_minutes": 0}, {"enabled": False}])
async def test_lifespan_has_no_communities_loop_when_off(monkeypatch, communities):
    app = await _lifespan_state(monkeypatch, communities)
    async with srv.lifespan(app):
        assert app.state.communities_task is None
