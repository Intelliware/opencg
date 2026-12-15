"""Freshness handler, worker registration and health (design D2, D8, D9)."""

from __future__ import annotations

import pytest
from click.testing import CliRunner
from enrichment_fakes import FakePool, FakeValkey
from opencg_ingestion.cli import main
from opencg_ingestion.enrichment import worker
from opencg_ingestion.enrichment.events import INGEST_STREAM
from opencg_ingestion.enrichment.freshness import freshness_sweep
from opencg_shared import openCGConfig
from opencg_shared.metrics import REGISTRY
from starlette.testclient import TestClient


class _Catalog:
    def __init__(self, pool=None, result=(2, 1)):
        self.pool = pool or FakePool()
        self.result = result
        self.sweeps: list[dict] = []

    def _require_pool(self):
        return self.pool

    async def sweep_freshness(self, **kwargs):
        self.sweeps.append(kwargs)
        return self.result


def _count(to_state: str) -> float:
    return (
        REGISTRY.get_sample_value("opencg_freshness_transitions_total", {"to_state": to_state})
        or 0.0
    )


@pytest.mark.asyncio
async def test_sweep_passes_thresholds_and_counts_transitions():
    cfg = openCGConfig.model_validate(
        {"enrichment": {"freshness": {"stale_after_days": 30, "per_source": {"git": 14}}}}
    )
    catalog = _Catalog(result=(12, 3))
    stale, fresh = _count("stale"), _count("fresh")
    await freshness_sweep(catalog, tenant="default", freshness=cfg.enrichment.freshness)
    assert catalog.sweeps == [
        {"tenant": "default", "per_source_days": {"git": 14}, "default_days": 30}
    ]
    assert _count("stale") == stale + 12 and _count("fresh") == fresh + 3


@pytest.mark.asyncio
async def test_disabled_worker_registers_no_job():
    cfg = openCGConfig.model_validate({"enrichment": {"enabled": False}})
    runtime = worker.build_runtime(cfg, valkey=FakeValkey(), catalog=_Catalog())
    assert runtime._consumers == [] and runtime._schedules == []


@pytest.mark.asyncio
async def test_default_worker_has_freshness_and_ingest_consumer_even_with_inference_off():
    cfg = openCGConfig()
    assert cfg.enrichment.inference.enabled is False
    runtime = worker.build_runtime(cfg, valkey=FakeValkey(), catalog=_Catalog())
    assert [s.name for s in runtime._schedules] == ["freshness_sweep", "usage-score"]
    assert [c.stream for c in runtime._consumers] == [INGEST_STREAM]


@pytest.mark.asyncio
async def test_inference_off_acks_events_without_job_state():
    valkey, pool = FakeValkey(), FakePool()
    runtime = worker.build_runtime(openCGConfig(), valkey=valkey, catalog=_Catalog(pool))
    consumer = runtime._consumers[0]
    await runtime._ensure_group(consumer)
    await valkey.xadd(INGEST_STREAM, {"type": "document_created", "entity_id": "e1"})
    await runtime.poll_once(consumer, block_ms=0)
    assert valkey.groups[(INGEST_STREAM, consumer.group)]["pending"] == {}
    assert pool.jobs == {}


@pytest.mark.asyncio
async def test_inference_on_without_chat_registers_schedule_and_leaves_events_pending(monkeypatch):
    cfg = openCGConfig.model_validate({"enrichment": {"inference": {"enabled": True}}})
    monkeypatch.setattr(worker, "_chat_client", lambda c: None)
    valkey, pool = FakeValkey(), FakePool()
    runtime = worker.build_runtime(cfg, valkey=valkey, catalog=_Catalog(pool))
    assert "relationship_inference_recent" in [s.name for s in runtime._schedules]
    assert runtime._consumers == []  # nothing reads or acks the stream
    await valkey.xadd(INGEST_STREAM, {"type": "document_created", "entity_id": "e1"})
    assert pool.jobs == {}


def test_health_is_503_when_valkey_is_down_and_200_otherwise():
    class Pool(FakePool):
        async def fetchval(self, sql):
            return 1

    valkey = FakeValkey()
    client = TestClient(worker.health_app(catalog=_Catalog(Pool()), valkey=valkey))
    assert client.get("/healthz").status_code == 200
    assert "opencg_enrichment_jobs_total" in client.get("/metrics").text
    valkey.down = True
    assert client.get("/healthz").status_code == 503


def test_cli_exposes_worker_and_enrichment_run():
    runner = CliRunner()
    assert "worker" in runner.invoke(main, ["--help"]).output
    assert "SCHEDULE" in runner.invoke(main, ["enrichment", "run", "--help"]).output
