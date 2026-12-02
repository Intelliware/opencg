"""Transient failures become missing results with their spend; bugs fail the run."""

from __future__ import annotations

import contextlib
from pathlib import Path

import httpx
import pytest
from fakes import ScriptedClient, turn
from opencg_bench.agent import Tools, run_conversation, transient_reason
from opencg_bench.providers import ToolSpec
from opencg_bench.runner import Options, RunError, plan, start
from test_end_to_end import ACCOUNTS, SEED, FakeStack, hypotheses_file, inputs, make_runner


def test_transient_classification() -> None:
    req = httpx.Request("GET", "http://x")
    assert transient_reason(httpx.ConnectError("x")) == "connection_error"
    assert transient_reason(httpx.ReadTimeout("x")) == "timeout"
    assert transient_reason(TimeoutError()) == "timeout"
    err = httpx.HTTPStatusError("x", request=req, response=httpx.Response(503, request=req))
    assert transient_reason(err) == "server_error"
    err = httpx.HTTPStatusError("x", request=req, response=httpx.Response(429, request=req))
    assert transient_reason(err) == "rate_limit"
    err = httpx.HTTPStatusError("x", request=req, response=httpx.Response(400, request=req))
    assert transient_reason(err) is None
    assert transient_reason(KeyError("bug")) is None


def _tools(exc: Exception) -> Tools:
    async def call(name, args):
        raise exc

    return Tools([ToolSpec("search_knowledge", "s", {})], call)


async def test_transient_tool_failure_keeps_the_spend() -> None:
    client = ScriptedClient([turn(calls=[("search_knowledge", {"query": "q"})])])
    res = await run_conversation(
        client,
        system_blocks=["i"],
        question="q",
        tools=_tools(httpx.ConnectError("qdrant down")),
        call_limit=6,
    )
    assert res.answer is None and res.missing_reason == "connection_error"
    assert res.usage.input == 100 and res.turns == 1
    assert res.tool_calls == [
        {"name": "search_knowledge", "input": {"query": "q"}, "error": "ConnectError"}
    ]


async def test_a_bug_in_a_tool_is_raised() -> None:
    client = ScriptedClient([turn(calls=[("search_knowledge", {"query": "q"})])])
    with pytest.raises(KeyError):
        await run_conversation(
            client, system_blocks=["i"], question="q", tools=_tools(KeyError("bug")), call_limit=6
        )


@pytest.fixture
def ds(tmp_path: Path):
    from minicorpus import build
    from opencg_bench import dataset

    return dataset.load(build(tmp_path / "c"))


class FlakyStack(FakeStack):
    def __init__(self, ds, exc, fail_after=1):
        super().__init__(ds)
        self.exc, self.opened, self.fail_after = exc, 0, fail_after

    @contextlib.asynccontextmanager
    async def mcp(self, identity):
        self.opened += 1
        if self.opened > self.fail_after:  # the start-up check opens one session first
            raise self.exc
        async with super().mcp(identity) as s:
            yield s


async def test_session_that_cannot_open_is_a_missing_result(tmp_path, ds) -> None:
    stack = FlakyStack(ds, httpx.ConnectError("mcp down"))
    runner = make_runner(tmp_path, ds, stack)
    opts = Options(arms=["A3"], models=["opus"], runs=1, confirmed=True, slice="all")
    await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    await runner.execute(plan(ds, ACCOUNTS, opts, SEED), False)
    recs = list(runner.store.records())
    assert recs and all(r["missing_reason"] == "connection_error" for r in recs)


async def test_a_bug_fails_the_run(tmp_path, ds) -> None:
    stack = FlakyStack(ds, KeyError("bug"))
    runner = make_runner(tmp_path, ds, stack)
    opts = Options(arms=["A3"], models=["opus"], runs=1, confirmed=True, slice="all")
    await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    with pytest.raises(ExceptionGroup) as err:
        await runner.execute(plan(ds, ACCOUNTS, opts, SEED), False)
    assert err.group_contains(KeyError)


async def test_tool_name_collision_fails_at_start(tmp_path, ds) -> None:
    class Colliding(FakeStack):
        @contextlib.asynccontextmanager
        async def mcp(self, identity):
            class S:
                async def list_tools(self):
                    return [{"name": "opencg/x"}, {"name": "opencg__x"}]

            yield S()

    runner = make_runner(tmp_path, ds, Colliding(ds))
    opts = Options(arms=["A3"], models=["opus"], runs=1, confirmed=True, slice="all")
    with pytest.raises(RunError, match="can't be mapped"):
        await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    assert runner.models["opus"].n == 0


def test_exception_groups_are_unwrapped() -> None:
    group = ExceptionGroup("mcp task group", [httpx.ReadTimeout("x")])
    assert transient_reason(group) == "timeout"
    nested = BaseExceptionGroup("outer", [ExceptionGroup("inner", [httpx.ConnectError("x")])])
    assert transient_reason(nested) == "connection_error"
    mixed = ExceptionGroup("mixed", [httpx.ConnectError("x"), KeyError("bug")])
    assert transient_reason(mixed) is None  # transient only if every leaf is


def test_the_cause_is_followed() -> None:
    try:
        try:
            raise httpx.ConnectError("qdrant down")
        except httpx.ConnectError as inner:
            raise RuntimeError("search failed") from inner
    except RuntimeError as outer:
        assert transient_reason(outer) == "connection_error"


def test_database_and_keycloak_failures_are_transient() -> None:
    import psycopg
    from opencg_bench.identities import SecretError

    assert transient_reason(psycopg.OperationalError("connection refused")) == "connection_error"
    assert transient_reason(SecretError("token request failed: HTTP 503", 503)) == "server_error"
    assert transient_reason(SecretError("token request failed: HTTP 401", 401)) is None
    assert transient_reason(SecretError("no secret loaded for x")) is None


async def test_a_grouped_session_failure_is_a_missing_result(tmp_path, ds) -> None:
    stack = FlakyStack(ds, ExceptionGroup("tg", [httpx.ReadTimeout("mcp stalled")]))
    runner = make_runner(tmp_path, ds, stack)
    opts = Options(arms=["A3"], models=["opus"], runs=1, confirmed=True, slice="all")
    await start(runner, opts, SEED, hypotheses_file(tmp_path), inputs(tmp_path))
    await runner.execute(plan(ds, ACCOUNTS, opts, SEED), False)
    assert all(r["missing_reason"] == "timeout" for r in runner.store.records())
