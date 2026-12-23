"""One-off git runs through the framework produce what the old direct path did."""

from __future__ import annotations

import pytest
from opencg_ingestion import pipeline_runner
from opencg_ingestion.connectors import git as git_connector
from opencg_ingestion.connectors.testing import make_git_repo

pytestmark = pytest.mark.asyncio

FILES = {
    "README.md": "# Handbook\n\nWelcome.\n\n## Leave\n\nTake it.\n",
    "guide.md": "---\ntitle: The Guide\n---\nBody text.\n",
    "config.yaml": "key: value\n",
}


def _snapshot(world):
    entities = {
        eid: (row["source"], row["source_uri"], row["title"], row["classification"])
        for eid, row in world.entities.items()
    }
    upserts = sorted(
        (u["entity_id"], u["source"], u["source_uri"], u["title"], u["classification"], u["text"])
        for u in world.upserts
    )
    return entities, upserts


@pytest.mark.parametrize("profile_on", [True, False])
async def test_one_off_output_is_identical(world, quiet_cfg, tmp_path, profile_on):
    repo = tmp_path / "handbook"
    make_git_repo(repo, FILES)
    quiet_cfg.retrieval.basics.document_profile = profile_on

    # The path before this change: clone and walk, then ingest the list.
    docs = list(git_connector.ingest_repo(str(repo), quiet_cfg.tenant, content_titles=profile_on))
    before = await pipeline_runner.ingest_documents(
        docs, cfg=quiet_cfg, tenant="default", classification="confidential:legal"
    )
    expected = _snapshot(world)
    world.entities.clear()
    world.upserts.clear()

    after = await pipeline_runner.run(
        str(repo), quiet_cfg, "default", classification="confidential:legal"
    )
    assert _snapshot(world) == expected
    assert world.states == {} and world.audit == []  # one-off runs keep no state
    assert (after.parents, after.chunks) == (before.parents, before.chunks)
    assert after.parents == 3
    titles = {row[2] for row in expected[0].values() if "#" not in row[1]}
    assert ("The Guide" in titles) is profile_on


async def test_health_answers_while_a_one_off_clone_blocks(world, quiet_cfg, monkeypatch):
    """The connector runs in a worker thread, so the event loop stays free."""
    import asyncio
    import threading

    release = threading.Event()

    def slow_ingest_repo(url, tenant, **kwargs):
        release.wait(timeout=5)
        return []

    monkeypatch.setattr(git_connector, "ingest_repo", slow_ingest_repo)
    run = asyncio.create_task(
        pipeline_runner.run("https://example.com/x.git", quiet_cfg, "default")
    )
    await asyncio.sleep(0.05)
    ticks = 0
    for _ in range(3):
        await asyncio.sleep(0.01)
        ticks += 1
    assert ticks == 3 and not run.done()
    release.set()
    summary = await run
    assert (summary.parents, summary.chunks) == (0, 0)


async def test_a_failed_file_listing_fails_a_configured_run_and_holds_the_cursor(
    world, quiet_cfg, tmp_path, monkeypatch
):
    from opencg_ingestion import sync
    from opencg_ingestion.source_state import SourceState
    from opencg_ingestion.sources import settings_fingerprint
    from opencg_shared.config import IngestionSourceCfg

    repo = tmp_path / "handbook"
    make_git_repo(repo, FILES)
    quiet_cfg.ingestion.git.local_roots = [str(tmp_path)]
    source = IngestionSourceCfg.model_validate(
        {"name": "handbook", "connector": "git", "options": {"repo_url": str(repo)}}
    )
    world.states[(quiet_cfg.tenant, "handbook")] = SourceState(
        source_name="handbook",
        connector="git",
        cursor="old-sha",
        settings_fingerprint=settings_fingerprint(source, quiet_cfg),
    )

    def broken(_path):
        raise OSError("tree unreadable")

    monkeypatch.setattr(git_connector, "_discover_files", broken)
    with pytest.raises(sync.SourceRunError, match="file discovery failed"):
        await sync.run_source(source, quiet_cfg, "default")
    state = world.states[(quiet_cfg.tenant, "handbook")]
    assert (state.cursor, state.last_status) == ("old-sha", "failed")
