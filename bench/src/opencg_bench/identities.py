"""Who asks each question, and access tokens for them (design D5, D14).

Tokens come straight from Keycloak's token endpoint by client credentials. Each
service account's secret is read once at start, one account after another,
through `demo/scripts/client-secret.sh` (which uses `kcadm`), and kept in memory
only. After that, `kcadm` is never called again. One token is cached per account
until 30 seconds before it expires, and a per-account lock lets only one refresh
run at a time. Secrets and tokens are never logged or written to results.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from opencg_bench.settings import DEMO

READER = "opencg-demo-reader"
EXPIRY_MARGIN_SECONDS = 30


def division_accounts(personas_path: Path | None = None) -> dict[str, str]:
    """Division -> the service account holding `reader` plus exactly that division's role.

    Read from `demo/personas.json`, never derived from a naming pattern: wealth,
    payments and retail are served by the pack accounts (advisor, payments-ops, branch).
    """
    data = json.loads((personas_path or DEMO / "personas.json").read_text())
    out: dict[str, str] = {}
    for sa in data["service_accounts"]:
        roles = sa["roles"]
        domains = [r for r in roles if r not in ("reader", "admin")]
        if "reader" in roles and "admin" not in roles and len(domains) == 1:
            out.setdefault(domains[0], sa["client_id"])
    return out


class SecretError(RuntimeError):
    """A secret or token couldn't be had. `status_code` is Keycloak's HTTP status, when
    there was one, so a 5xx is a transient failure (agent.transient_reason)."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def read_secret_with_kcadm(client_id: str) -> str:
    """One `kcadm` round trip through `client-secret.sh`; the secret stays in memory."""
    out = subprocess.run(
        [str(DEMO / "scripts" / "client-secret.sh"), client_id],
        check=False,
        capture_output=True,
        text=True,
    )
    secret = out.stdout.strip()
    if out.returncode != 0 or not secret:
        # stderr never carries the secret; keep only its tail for the operator.
        raise SecretError(f"no client secret for {client_id}: {out.stderr.strip()[-200:]}")
    return secret


def load_secrets(
    client_ids: Iterable[str], reader: Callable[[str], str] = read_secret_with_kcadm
) -> dict[str, str]:
    """Read every secret once, serially (kcadm shares one config file in Keycloak)."""
    secrets: dict[str, str] = {}
    for cid in sorted(set(client_ids)):
        secrets[cid] = reader(cid)
    return secrets


@dataclass
class _Cached:
    token: str = ""
    expires_at: float = 0.0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "::1")


def check_token_url(url: str) -> None:
    """Client secrets go only to this machine or over HTTPS: an `OPENCG__KEYCLOAK__PUBLIC_URL`
    on another host over plain HTTP would send them in the clear."""
    parts = urlsplit(url)
    if parts.scheme == "https" and parts.hostname:
        return
    if parts.scheme == "http" and (parts.hostname or "").lower() in LOOPBACK_HOSTS:
        return
    raise SecretError(
        f"the token endpoint {parts.scheme}://{parts.hostname or ''} is neither HTTPS nor "
        "this machine: set OPENCG__KEYCLOAK__PUBLIC_URL to an https:// or localhost URL"
    )


class TokenCache:
    """Client-credentials tokens from Keycloak's token endpoint, one per account."""

    def __init__(
        self,
        token_url: str,
        secrets: dict[str, str],
        client: httpx.AsyncClient,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        check_token_url(token_url)
        self._url = token_url
        self._secrets = secrets
        self._client = client
        self._clock = clock
        self._cache: dict[str, _Cached] = {}
        self.fetches = 0  # token requests made, for tests and the run log

    def _fresh(self, entry: _Cached, margin: float) -> bool:
        return bool(entry.token) and self._clock() < entry.expires_at - margin

    async def token(self, client_id: str, min_remaining: float = EXPIRY_MARGIN_SECONDS) -> str:
        """A token with at least `min_remaining` seconds left (30 by default). A3's MCP
        session asks on every request (stack.BearerAuth), so a long conversation never
        outlives its token."""
        margin = max(EXPIRY_MARGIN_SECONDS, min_remaining)
        entry = self._cache.setdefault(client_id, _Cached())
        if self._fresh(entry, margin):
            return entry.token
        async with entry.lock:
            if self._fresh(entry, margin):  # another worker refreshed while we waited
                return entry.token
            secret = self._secrets.get(client_id)
            if secret is None:
                raise SecretError(f"no secret loaded for {client_id}")
            resp = await self._client.post(
                self._url,
                data={
                    "grant_type": "client_credentials",
                    "client_id": client_id,
                    "client_secret": secret,
                },
                timeout=15,
            )
            self.fetches += 1
            if resp.status_code != 200:
                raise SecretError(
                    f"token request for {client_id} failed: HTTP {resp.status_code}",
                    status_code=resp.status_code,
                )
            body = resp.json()
            entry.token = body["access_token"]
            entry.expires_at = self._clock() + float(body.get("expires_in", 300))
            return entry.token

    async def header(
        self, client_id: str, min_remaining: float = EXPIRY_MARGIN_SECONDS
    ) -> dict[str, str]:
        return {"Authorization": f"Bearer {await self.token(client_id, min_remaining)}"}
