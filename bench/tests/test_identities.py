from __future__ import annotations

import asyncio
import json
import logging

import httpx
import pytest
import respx
from opencg_bench import identities
from opencg_bench.identities import TokenCache, division_accounts, load_secrets

TOKEN_URL = "https://kc.test/realms/opencg/protocol/openid-connect/token"


def test_division_accounts_from_personas_file() -> None:
    accounts = division_accounts()
    # the pack accounts serve their divisions; never derived from a naming pattern
    assert accounts["wealth"] == "opencg-demo-advisor"
    assert accounts["payments"] == "opencg-demo-payments-ops"
    assert accounts["retail"] == "opencg-demo-branch"
    assert accounts["hr"] == "opencg-demo-hr"
    assert len(accounts) == 14
    assert "opencg-demo-reader" not in accounts.values()
    assert "opencg-demo-admin" not in accounts.values()


def test_secrets_read_once_and_serially() -> None:
    calls: list[str] = []
    active = {"n": 0, "max": 0}

    def reader(cid: str) -> str:
        active["n"] += 1
        active["max"] = max(active["max"], active["n"])
        calls.append(cid)
        active["n"] -= 1
        return f"s-{cid}"

    secrets = load_secrets(["b", "a", "b", "c"], reader)
    assert calls == ["a", "b", "c"]  # each once, one after another
    assert active["max"] == 1
    assert secrets == {"a": "s-a", "b": "s-b", "c": "s-c"}


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


@respx.mock
async def test_concurrent_workers_share_one_refresh() -> None:
    route = respx.post(TOKEN_URL)

    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.01)
        return httpx.Response(200, json={"access_token": "tok-1", "expires_in": 300})

    route.side_effect = slow
    async with httpx.AsyncClient() as client:
        cache = TokenCache(TOKEN_URL, {"opencg-demo-branch": "s3cret"}, client, Clock())
        tokens = await asyncio.gather(*(cache.token("opencg-demo-branch") for _ in range(8)))
    assert tokens == ["tok-1"] * 8
    assert route.call_count == 1
    sent = route.calls[0].request.content.decode()
    assert "grant_type=client_credentials" in sent and "client_id=opencg-demo-branch" in sent


@respx.mock
async def test_token_cached_until_thirty_seconds_before_expiry() -> None:
    n = {"i": 0}

    def issue(request: httpx.Request) -> httpx.Response:
        n["i"] += 1
        return httpx.Response(200, json={"access_token": f"tok-{n['i']}", "expires_in": 300})

    respx.post(TOKEN_URL).side_effect = issue
    clock = Clock()
    async with httpx.AsyncClient() as client:
        cache = TokenCache(TOKEN_URL, {"a": "s"}, client, clock)
        assert await cache.token("a") == "tok-1"
        clock.t += 269  # 31 s left: still fresh
        assert await cache.token("a") == "tok-1"
        clock.t += 2  # 29 s left: refresh
        assert await cache.token("a") == "tok-2"
        assert cache.fetches == 2


@respx.mock
async def test_secrets_and_tokens_never_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    respx.post(TOKEN_URL).respond(401, json={"error": "unauthorized_client"})
    async with httpx.AsyncClient() as client:
        cache = TokenCache(TOKEN_URL, {"a": "TOPSECRET"}, client, Clock())
        with pytest.raises(identities.SecretError) as err:
            await cache.token("a")
    assert "TOPSECRET" not in str(err.value)
    assert "TOPSECRET" not in caplog.text


async def test_unknown_account_has_no_secret() -> None:
    async with httpx.AsyncClient() as client:
        cache = TokenCache(TOKEN_URL, {}, client, Clock())
        with pytest.raises(identities.SecretError, match="no secret loaded"):
            await cache.token("nobody")


@pytest.mark.parametrize(
    ("url", "ok"),
    [
        ("http://localhost:8380/realms/opencg/protocol/openid-connect/token", True),
        ("http://127.0.0.1:8380/token", True),
        ("https://sso.example/realms/opencg/protocol/openid-connect/token", True),
        ("http://sso.example/realms/opencg/protocol/openid-connect/token", False),
        ("ftp://localhost/token", False),
    ],
)
def test_secrets_go_only_to_this_machine_or_over_https(url: str, ok: bool) -> None:
    async def never(request):  # pragma: no cover - the cache refuses before any request
        raise AssertionError("posted")

    client = httpx.AsyncClient(transport=httpx.MockTransport(never))
    if ok:
        TokenCache(url, {"a": "s"}, client)
    else:
        with pytest.raises(identities.SecretError, match="OPENCG__KEYCLOAK__PUBLIC_URL"):
            TokenCache(url, {"a": "s"}, client)


def test_personas_file_is_json() -> None:
    json.loads((identities.DEMO / "personas.json").read_text())
