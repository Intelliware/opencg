"""One run of one source (`sync.run_source`), driven through the fixture connector."""

from __future__ import annotations

import pytest
from opencg_ingestion import pipeline_runner, sync
from opencg_ingestion.connectors.base import stable_entity_id
from opencg_ingestion.connectors.testing import FixtureItem
from opencg_ingestion.source_state import SourceState
from opencg_ingestion.sources import settings_fingerprint
from opencg_shared import metrics
from opencg_shared.config import IngestionSourceCfg

pytestmark = pytest.mark.asyncio

PREFIX = "fixture://docs/"


def _source(**overrides) -> IngestionSourceCfg:
    return IngestionSourceCfg.model_validate({"name": "docs", "connector": "fixture", **overrides})


async def _run(source, cfg, **kwargs):
    kwargs.setdefault("actor", sync.SCHEDULER_ACTOR)
    return await sync.run_source(source, cfg, "default", **kwargs)


def _items(plan, *paths: str, **item_kwargs) -> None:
    for path in paths:
        plan.items[path] = FixtureItem(body=f"text of {path}", path=path, **item_kwargs)


def _seed_state(world, source, cfg, **fields) -> None:
    fields.setdefault("settings_fingerprint", settings_fingerprint(source, cfg))
    world.states[(cfg.tenant, source.name)] = SourceState(
        source_name=source.name, connector="fixture", **fields
    )


def _state(world, cfg, name="docs") -> SourceState:
    return world.states[(cfg.tenant, name)]


def _sample(name: str, labels: dict[str, str]) -> float:
    return metrics.REGISTRY.get_sample_value(name, labels) or 0.0


def _parent(uri: str, tenant: str = "default") -> str:
    return stable_entity_id(tenant, uri)


# --- the connector writes under its own name ------------------------------------


async def test_a_registered_connector_writes_under_its_own_name(world, quiet_cfg, fixture_plan):
    _items(fixture_plan, "a.md")
    summary = await _run(_source(), quiet_cfg)
    assert (summary.parents, summary.chunks) == (1, 1)
    assert {row["source"] for row in world.entities.values()} == {"fixture"}
    assert world.collections == ["fixture"]
    assert {u["source"] for u in world.upserts} == {"fixture"}


async def test_metadata_attributes_merge_over_the_document(world, quiet_cfg, fixture_plan):
    _items(fixture_plan, "a.md")
    await _run(_source(), quiet_cfg)
    parent = world.entities[_parent(PREFIX + "a.md")]
    assert parent["metadata"] == {"path": "a.md", "fixture": True}


async def test_force_text_sends_code_to_the_paragraph_chunker(
    world, quiet_cfg, fixture_plan, monkeypatch
):
    graph_writes: list[str] = []

    async def write_code_graph(**kwargs):
        graph_writes.append(kwargs["file_entity_id"])

    monkeypatch.setattr(pipeline_runner, "write_code_graph", write_code_graph)
    fixture_plan.items["app.py"] = FixtureItem(body="def f():\n    return 1\n", path="app.py")
    await _run(_source(force_text=True), quiet_cfg)
    titles = sorted(row["title"] for row in world.entities.values())
    assert titles == ["app.py", "app.py (chunk 0)"]
    assert graph_writes == []


# --- classification ----------------------------------------------------------------


async def test_source_classification_applies(world, quiet_cfg, fixture_plan):
    _items(fixture_plan, "a.md")
    await _run(_source(classification="confidential:hr"), quiet_cfg)
    assert {row["classification"] for row in world.entities.values()} == {"confidential:hr"}
    assert {u["classification"] for u in world.upserts} == {"confidential:hr"}


async def test_empty_map_counts_as_none(world, quiet_cfg, fixture_plan):
    _items(fixture_plan, "a.md")
    await _run(_source(classification="internal", classification_map={}), quiet_cfg)
    assert {row["classification"] for row in world.entities.values()} == {"internal"}


async def test_mapped_and_unmapped_keys(world, quiet_cfg, fixture_plan):
    _items(fixture_plan, "fin.md", classification_key="finance")
    _items(fixture_plan, "hr.md", classification_key="hr")
    _items(fixture_plan, "none.md")
    before = _sample(
        "opencg_ingestion_skipped_total",
        {"connector": "fixture", "reason": "unmapped_classification"},
    )
    source = _source(classification_map={"finance": "confidential:finance"})
    summary = await _run(source, quiet_cfg)
    assert summary.parents == 1 and summary.skipped == 2
    assert {row["classification"] for row in world.entities.values()} == {"confidential:finance"}
    assert all("hr.md" not in u["source_uri"] for u in world.upserts)
    after = _sample(
        "opencg_ingestion_skipped_total",
        {"connector": "fixture", "reason": "unmapped_classification"},
    )
    assert after == before + 2


# --- the cursor ---------------------------------------------------------------------


async def test_cursor_advances_after_a_clean_run(world, quiet_cfg, fixture_plan):
    _items(fixture_plan, "a.md", "b.md")
    fixture_plan.deltas = {None: (["a.md", "b.md"], [], "c1"), "c1": (["b.md"], [], "c2")}
    source = _source()
    await _run(source, quiet_cfg)
    assert _state(world, quiet_cfg).cursor == "c1"
    summary = await _run(source, quiet_cfg)
    assert fixture_plan.calls[-1] == "list_changes:c1"
    assert summary.parents == 1
    state = _state(world, quiet_cfg)
    assert (state.cursor, state.last_status, state.consecutive_failures) == ("c2", "succeeded", 0)
    assert state.last_success_at is not None


async def test_a_failed_item_holds_the_cursor(world, quiet_cfg, fixture_plan):
    _items(fixture_plan, "a.md")
    fixture_plan.items["bad.md"] = FixtureItem(body="", path="bad.md", error="read timed out")
    fixture_plan.deltas = {"c1": (["a.md", "bad.md"], [], "c2")}
    source = _source()
    _seed_state(world, source, quiet_cfg, cursor="c1")
    before = _sample(
        "opencg_ingestion_skipped_total", {"connector": "fixture", "reason": "fetch_error"}
    )
    summary = await _run(source, quiet_cfg)
    assert summary.parents == 1  # the other item is ingested
    assert _state(world, quiet_cfg).cursor == "c1"
    after = _sample(
        "opencg_ingestion_skipped_total", {"connector": "fixture", "reason": "fetch_error"}
    )
    assert after == before + 1


async def test_an_unsupported_item_does_not_hold_the_cursor(world, quiet_cfg, fixture_plan):
    _items(fixture_plan, "a.md")
    _items(fixture_plan, "pic.png", unsupported=True)
    fixture_plan.deltas = {"c1": (["a.md", "pic.png"], [], "c2")}
    source = _source()
    _seed_state(world, source, quiet_cfg, cursor="c1")
    before = _sample(
        "opencg_ingestion_skipped_total", {"connector": "fixture", "reason": "unsupported"}
    )
    await _run(source, quiet_cfg)
    assert _state(world, quiet_cfg).cursor == "c2"
    after = _sample(
        "opencg_ingestion_skipped_total", {"connector": "fixture", "reason": "unsupported"}
    )
    assert after == before + 1


async def test_an_item_outside_the_prefix_holds_the_cursor(world, quiet_cfg, fixture_plan):
    _items(fixture_plan, "a.md")
    fixture_plan.deltas = {"c1": (["a.md"], [], "c2")}
    fixture_plan.extra_changed_uris = ["fixture://elsewhere/x.md"]
    source = _source()
    _seed_state(world, source, quiet_cfg, cursor="c1")
    before = _sample(
        "opencg_ingestion_skipped_total", {"connector": "fixture", "reason": "outside_prefix"}
    )
    await _run(source, quiet_cfg)
    assert _state(world, quiet_cfg).cursor == "c1"
    assert all("elsewhere" not in row["source_uri"] for row in world.entities.values())
    after = _sample(
        "opencg_ingestion_skipped_total", {"connector": "fixture", "reason": "outside_prefix"}
    )
    assert after == before + 1


async def test_an_embedding_failure_holds_the_cursor(world, quiet_cfg, fixture_plan):
    _items(fixture_plan, "a.md", "b.md")
    fixture_plan.deltas = {"c1": (["a.md", "b.md"], [], "c2")}
    source = _source()
    _seed_state(world, source, quiet_cfg, cursor="c1")
    world.embed_failures = 1
    summary = await _run(source, quiet_cfg)
    assert summary.embed_errors == 1
    state = _state(world, quiet_cfg)
    assert (state.cursor, state.last_status, state.last_embed_errors) == ("c1", "succeeded", 1)


async def test_a_failed_run_holds_the_cursor(world, quiet_cfg, fixture_plan):
    fixture_plan.list_error = "source unreachable"
    source = _source()
    _seed_state(world, source, quiet_cfg, cursor="c1", consecutive_failures=1)
    with pytest.raises(sync.SourceRunError):
        await _run(source, quiet_cfg)
    state = _state(world, quiet_cfg)
    assert (state.cursor, state.last_status, state.consecutive_failures) == ("c1", "failed", 2)
    assert state.last_error == "source unreachable"


async def test_a_settings_change_forces_a_full_run(world, quiet_cfg, fixture_plan):
    _items(fixture_plan, "a.md")
    fixture_plan.deltas = {None: (["a.md"], [], "c1"), "c1": ([], [], "c1")}
    old = _source(classification="internal")
    _seed_state(world, old, quiet_cfg, cursor="c1")
    new = _source(classification="confidential:legal")
    await _run(new, quiet_cfg)
    assert fixture_plan.calls[-1] == "list_changes:None"
    assert {row["classification"] for row in world.entities.values()} == {"confidential:legal"}
    state = _state(world, quiet_cfg)
    assert state.settings_fingerprint == settings_fingerprint(new, quiet_cfg)


async def test_a_failed_full_run_keeps_the_old_fingerprint(world, quiet_cfg, fixture_plan):
    old = _source(classification="internal")
    _seed_state(world, old, quiet_cfg, cursor="c1")
    old_fingerprint = _state(world, quiet_cfg).settings_fingerprint
    fixture_plan.list_error = "boom"
    with pytest.raises(sync.SourceRunError):
        await _run(_source(classification="confidential:legal"), quiet_cfg)
    state = _state(world, quiet_cfg)
    assert (state.cursor, state.settings_fingerprint) == ("c1", old_fingerprint)
    fixture_plan.list_error = None
    fixture_plan.calls.clear()
    _items(fixture_plan, "a.md")
    await _run(_source(classification="confidential:legal"), quiet_cfg)
    assert fixture_plan.calls[0] == "list_changes:None"


async def test_a_schedule_change_keeps_the_cursor(world, quiet_cfg, fixture_plan):
    fixture_plan.deltas = {"c1": ([], [], "c1")}
    _seed_state(world, _source(), quiet_cfg, cursor="c1")
    await _run(_source(schedule={"every_minutes": 30}), quiet_cfg)
    assert fixture_plan.calls[-1] == "list_changes:c1"


async def test_full_ignores_the_cursor(world, quiet_cfg, fixture_plan):
    _seed_state(world, _source(), quiet_cfg, cursor="c1")
    await _run(_source(), quiet_cfg, use_cursor=False)
    assert fixture_plan.calls[0] == "list_changes:None"


async def test_an_empty_change_set_ingests_nothing(world, quiet_cfg, fixture_plan):
    fixture_plan.deltas = {"c1": ([], [], "c1")}
    _seed_state(world, _source(), quiet_cfg, cursor="c1")
    summary = await _run(_source(), quiet_cfg)
    assert summary.unchanged is True
    assert world.vector_opens == 0 and world.upserts == []


async def test_one_off_runs_keep_no_state(world, quiet_cfg, fixture_plan):
    _items(fixture_plan, "a.md")
    await sync.run_source(_source(), quiet_cfg, "default", transient=True)
    assert world.states == {}
    assert world.audit == []


# --- the interface is enforced ----------------------------------------------------


async def test_an_invalid_prefix_is_refused_before_listing(world, quiet_cfg, fixture_plan):
    fixture_plan.prefix_override = "fixture:///"
    with pytest.raises(sync.SourceRunError, match="names nothing"):
        await _run(_source(), quiet_cfg)
    assert not any(call.startswith("list_changes") for call in fixture_plan.calls)


async def test_a_document_breaking_the_fetch_rules_fails_the_run(world, quiet_cfg, monkeypatch):
    from opencg_ingestion.connectors import registry
    from opencg_ingestion.connectors.testing import FixturePlan, fixture_connector

    plan = FixturePlan(
        items={"a.md": FixtureItem("a", "a.md")}, deltas={"c1": (["a.md"], [], "c2")}
    )

    class BadId(fixture_connector(plan)):
        def fetch(self, ref):
            document = super().fetch(ref)
            document.entity_id = "not-stable"
            return document

    monkeypatch.setitem(registry.CONNECTORS, "fixture", BadId)
    _seed_state(world, _source(), quiet_cfg, cursor="c1")
    with pytest.raises(sync.SourceRunError, match="breaks the fetch rules"):
        await _run(_source(), quiet_cfg)
    assert _state(world, quiet_cfg).cursor == "c1"
    assert world.entities == {}


# --- reported deletions -----------------------------------------------------------


def _ingested(world, uri: str, chunks: int = 2) -> list[str]:
    parent = _parent(uri)
    world.entities[parent] = {"entity_id": parent, "parent_entity_id": None, "tombstoned": False}
    ids = [parent]
    for index in range(chunks):
        chunk = f"{parent}-chunk-{index}"
        world.entities[chunk] = {
            "entity_id": chunk,
            "parent_entity_id": parent,
            "tombstoned": False,
        }
        ids.append(chunk)
    return ids


async def test_a_deleted_document_and_its_chunks_are_tombstoned(world, quiet_cfg, fixture_plan):
    ids = _ingested(world, PREFIX + "a.md")
    fixture_plan.deltas = {"c1": ([], [PREFIX + "a.md"], "c2")}
    _seed_state(world, _source(), quiet_cfg, cursor="c1")
    before = _sample("opencg_ingestion_tombstoned_total", {"connector": "fixture"})
    summary = await _run(_source(), quiet_cfg, run_id="run-del")
    assert summary.tombstoned == 3
    assert all(world.entities[eid]["tombstoned"] for eid in ids)
    tombstones = [row for row in world.audit if row["action"] == "entity.tombstone"]
    assert [row["resource"] for row in tombstones] == ids[1:] + ids[:1]  # chunks first
    for row in tombstones:
        assert row["reason"] == "source_deleted"
        assert row["principal"] == "opencg-scheduler"
        assert row["auth_method"] == "scheduler"
        assert row["tenant"] == quiet_cfg.tenant
        assert row["correlation_id"] == "run-del"
        assert row["decision"] == "allow"
        assert row["policy_package"] is None
    assert _sample("opencg_ingestion_tombstoned_total", {"connector": "fixture"}) == before + 3
    assert _state(world, quiet_cfg).cursor == "c2"


async def test_a_recreated_item_is_not_deleted(world, quiet_cfg, fixture_plan):
    _items(fixture_plan, "a.md")
    fixture_plan.deltas = {"c1": (["a.md"], [PREFIX + "a.md"], "c2")}
    _seed_state(world, _source(), quiet_cfg, cursor="c1")
    summary = await _run(_source(), quiet_cfg)
    assert summary.tombstoned is None
    assert not world.entities[_parent(PREFIX + "a.md")]["tombstoned"]


async def test_an_unknown_or_repeated_deletion_is_a_no_op(world, quiet_cfg, fixture_plan):
    ids = _ingested(world, PREFIX + "gone.md")
    for eid in ids:
        world.entities[eid]["tombstoned"] = True
    fixture_plan.deltas = {"c1": ([], [PREFIX + "gone.md", PREFIX + "never.md"], "c2")}
    _seed_state(world, _source(), quiet_cfg, cursor="c1")
    summary = await _run(_source(), quiet_cfg)
    assert summary.tombstoned == 0
    assert [row for row in world.audit if row["action"] == "entity.tombstone"] == []


async def test_a_deletion_outside_the_prefix_is_refused(world, quiet_cfg, fixture_plan):
    ids = _ingested(world, "git://other/README.md")
    fixture_plan.deltas = {"c1": ([], ["git://other/README.md"], "c2")}
    _seed_state(world, _source(), quiet_cfg, cursor="c1")
    with pytest.raises(sync.SourceRunError, match="outside"):
        await _run(_source(), quiet_cfg)
    assert not any(world.entities[eid]["tombstoned"] for eid in ids)


async def test_an_audit_failure_fails_the_deletion(world, quiet_cfg, fixture_plan, monkeypatch):
    ids = _ingested(world, PREFIX + "a.md", chunks=1)
    fixture_plan.deltas = {"c1": ([], [PREFIX + "a.md"], "c2")}
    _seed_state(world, _source(), quiet_cfg, cursor="c1")

    # The pre-run row succeeds; the tombstone's row fails.
    calls = {"n": 0}

    async def write_access_row(pool, row):
        calls["n"] += 1

    monkeypatch.setattr(sync, "write_access_row", write_access_row)
    world.fail_audit = True
    with pytest.raises(sync.SourceRunError, match="audit insert failed"):
        await _run(_source(), quiet_cfg)
    assert calls["n"] == 1
    assert not any(world.entities[eid]["tombstoned"] for eid in ids)
    state = _state(world, quiet_cfg)
    assert (state.cursor, state.last_status) == ("c1", "failed")


# --- the run's own audit row --------------------------------------------------------


async def test_each_configured_run_is_audited_before_it_starts(world, quiet_cfg, fixture_plan):
    await _run(_source(), quiet_cfg, run_id="run-1")
    (row,) = world.audit
    assert (row["action"], row["resource"], row["principal"]) == (
        "ingestion.run",
        "docs",
        "opencg-scheduler",
    )
    assert (row["reason"], row["auth_method"], row["tenant"]) == (
        "scheduled",
        "scheduler",
        "default",
    )
    assert row["correlation_id"] == "run-1"
    await _run(_source(), quiet_cfg, actor=sync.CLI_ACTOR)
    assert (world.audit[-1]["principal"], world.audit[-1]["reason"]) == ("opencg-ingest", "cli")


async def test_an_audit_failure_stops_the_run_before_it_starts(world, quiet_cfg, fixture_plan):
    _items(fixture_plan, "a.md")
    world.fail_audit = True
    with pytest.raises(sync.SourceRunError):
        await _run(_source(), quiet_cfg)
    assert fixture_plan.calls == []
    assert _state(world, quiet_cfg).last_status == "failed"


# --- secrets and redaction --------------------------------------------------------


async def test_the_connector_receives_its_secret(world, quiet_cfg, fixture_plan, monkeypatch):
    monkeypatch.setenv("OPENCG_SOURCE_TEST_KEY", "value-from-env")
    await _run(_source(secrets={"api_key": {"env": "OPENCG_SOURCE_TEST_KEY"}}), quiet_cfg)
    assert fixture_plan.seen_secrets == ["value-from-env"]


async def test_a_missing_secret_fails_the_run_naming_the_variable(
    world, quiet_cfg, fixture_plan, monkeypatch
):
    monkeypatch.delenv("OPENCG_SOURCE_TEST_KEY", raising=False)
    with pytest.raises(sync.SourceRunError, match="OPENCG_SOURCE_TEST_KEY is not set"):
        await _run(_source(secrets={"api_key": {"env": "OPENCG_SOURCE_TEST_KEY"}}), quiet_cfg)
    assert fixture_plan.calls == []


async def test_a_secret_in_an_error_is_redacted_and_not_chained(
    world, quiet_cfg, fixture_plan, monkeypatch, caplog
):
    monkeypatch.setenv("OPENCG_SOURCE_TEST_KEY", "tok-SECRET-123")
    fixture_plan.list_error = "401 for https://api.example/?key=tok-SECRET-123"
    source = _source(secrets={"api_key": {"env": "OPENCG_SOURCE_TEST_KEY"}})
    with pytest.raises(sync.SourceRunError) as info:
        await _run(source, quiet_cfg)
    error = info.value
    assert "tok-SECRET-123" not in str(error) and "***" in str(error)
    assert error.__cause__ is None and error.__context__ is None
    assert "tok-SECRET-123" not in _state(world, quiet_cfg).last_error
    assert "tok-SECRET-123" not in caplog.text


async def test_a_fetch_error_is_logged_redacted(
    world, quiet_cfg, fixture_plan, monkeypatch, caplog
):
    monkeypatch.setenv("OPENCG_SOURCE_TEST_KEY", "tok-SECRET-123")
    fixture_plan.items["a.md"] = FixtureItem(body="", path="a.md", error="bad key tok-SECRET-123")
    await _run(_source(secrets={"api_key": {"env": "OPENCG_SOURCE_TEST_KEY"}}), quiet_cfg)
    assert "skip fixture://docs/a.md: fetch failed: bad key ***" in caplog.text
    assert "tok-SECRET-123" not in caplog.text


async def test_a_configured_sources_options_are_redacted(world, quiet_cfg, fixture_plan):
    fixture_plan.list_error = "cannot reach internal-docs"
    with pytest.raises(sync.SourceRunError) as info:
        await _run(_source(options={"root": "internal-docs"}), quiet_cfg)
    assert str(info.value) == "cannot reach <options.root>"
    assert _state(world, quiet_cfg).last_error == "cannot reach <options.root>"


async def test_a_one_off_error_is_unchanged(world, quiet_cfg, fixture_plan):
    fixture_plan.list_error = "clone of https://example.com/x.git refused"
    with pytest.raises(RuntimeError, match="clone of https://example.com/x.git refused") as info:
        await sync.run_source(_source(), quiet_cfg, "default", transient=True)
    assert not isinstance(info.value, sync.SourceRunError)


async def test_run_metrics_carry_the_connector_name(world, quiet_cfg, fixture_plan):
    _items(fixture_plan, "a.md")
    ok = {"connector": "fixture", "status": "succeeded"}
    before = _sample("opencg_ingestion_runs_total", ok)
    await _run(_source(), quiet_cfg)
    assert _sample("opencg_ingestion_runs_total", ok) == before + 1


async def test_a_failed_state_load_leaves_the_saved_state_alone(world, quiet_cfg, fixture_plan):
    _seed_state(world, _source(), quiet_cfg, cursor="c1", consecutive_failures=0)
    saved = _state(world, quiet_cfg)
    world.fail_state_load = True
    with pytest.raises(sync.SourceRunError, match="state load failed"):
        await _run(_source(), quiet_cfg)
    assert _state(world, quiet_cfg) == saved
    assert fixture_plan.calls == []


async def test_a_guard_rejection_does_not_expose_the_git_host(world, quiet_cfg, monkeypatch):
    from opencg_ingestion.connectors import git as git_module
    from opencg_ingestion.repo_url import RepoUrlError

    def reject(url, **kwargs):
        raise RepoUrlError(
            "repository host 'git.internal.example' resolves to a non-public address"
        )

    monkeypatch.setattr(git_module, "validate_repo_url", reject)
    source = IngestionSourceCfg.model_validate(
        {
            "name": "handbook",
            "connector": "git",
            "options": {"repo_url": "https://git.internal.example/team/handbook.git"},
        }
    )
    with pytest.raises(sync.SourceRunError) as info:
        await _run(source, quiet_cfg)
    assert "git.internal.example" not in str(info.value)
    assert "<options.repo_url host>" in str(info.value)
    assert "git.internal.example" not in _state(world, quiet_cfg, "handbook").last_error


async def test_an_unmapped_document_ingested_earlier_is_withdrawn(world, quiet_cfg, fixture_plan):
    ids = _ingested(world, PREFIX + "hr.md", chunks=1)
    _items(fixture_plan, "hr.md", classification_key="hr")
    summary = await _run(_source(classification_map={"finance": "confidential:finance"}), quiet_cfg)
    assert summary.tombstoned == 2
    assert all(world.entities[eid]["tombstoned"] for eid in ids)
    reasons = {row["reason"] for row in world.audit if row["action"] == "entity.tombstone"}
    assert reasons == {"unmapped_classification"}


async def test_a_connector_that_does_not_sweep_keeps_unlisted_rows(world, quiet_cfg, fixture_plan):
    _items(fixture_plan, "a.md")
    fixture_plan.deltas = {None: (["a.md"], [], "c1")}
    source = _source()
    prefix = sync.connector_class("fixture").uri_prefix_for(source)
    world.entities["old"] = {"source_uri": f"{prefix}old.md", "tombstoned": False}
    summary = await _run(source, quiet_cfg)
    assert summary.parents == 1
    assert world.entities["old"]["tombstoned"] is False
    assert summary.tombstoned is None
