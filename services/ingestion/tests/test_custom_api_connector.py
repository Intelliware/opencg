"""The custom API connector: settings, field mapping, limits and full runs.

Requests go to an `httpx.MockTransport` (or, for the address checks, to a fake
resolver and network backend); nothing here reaches the internet. Full runs go
through `sync.run_source` on the framework's fakes (`world`, `quiet_cfg`).
"""

from __future__ import annotations

import json
import logging
import socket

import httpcore
import httpx
import pytest
from opencg_ingestion import pipeline_runner, sync
from opencg_ingestion.connectors.base import Secrets, stable_entity_id
from opencg_ingestion.connectors.custom_api import CustomApiConnector
from opencg_ingestion.connectors.testing import check_connector_contract
from opencg_ingestion.sources import SourceError, resolve_sources
from opencg_shared import metrics, openCGConfig
from opencg_shared.config import IngestionSourceCfg

TOKEN = "not-a-real-token"  # a made-up test value
TOKEN_ENV = "OPENCG_SOURCE_TEST_POLICY_TOKEN"
PREFIX = "custom-api://policies/"
URL = "https://api.example.com/v1/policies"

ITEMS = [
    {"id": "P-1", "title": "Leave", "content": "Take it."},
    {"id": "P-2", "title": "Travel", "content": "Book early."},
]


def source_dict(options: dict | None = None, **overrides) -> dict:
    opts = {
        "url": URL,
        "records": "$.items[*]",
        "fields": {"id": "$.id", "title": "$.title", "body": "$.content"},
        **(options or {}),
    }
    return {"name": "policies", "connector": "custom-api", "options": opts, **overrides}


def make_source(options: dict | None = None, **overrides) -> IngestionSourceCfg:
    return IngestionSourceCfg.model_validate(source_dict(options, **overrides))


class Api:
    """A fake JSON API: serves `payload` and records every request."""

    def __init__(self) -> None:
        self.payload: object = {"items": list(ITEMS)}
        self.raw: bytes | None = None
        self.status = 200
        self.content_type = "application/json"
        self.requests: list[httpx.Request] = []
        self.handler_override = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.handler_override is not None:
            return self.handler_override(request)
        content = self.raw if self.raw is not None else json.dumps(self.payload).encode()
        return httpx.Response(
            self.status, headers={"content-type": self.content_type}, content=content
        )


@pytest.fixture
def api(monkeypatch) -> Api:
    fake = Api()
    monkeypatch.setattr(CustomApiConnector, "transport", httpx.MockTransport(fake.handler))
    return fake


def connector(source: IngestionSourceCfg, secrets: dict | None = None) -> CustomApiConnector:
    return CustomApiConnector(source, cfg=openCGConfig(), secrets=Secrets(secrets or {}))


def docs_of(conn: CustomApiConnector) -> dict:
    return {ref.uri: conn.fetch(ref) for ref in conn.list_changes(None).changed}


def startup_error(source: dict) -> str:
    cfg = openCGConfig()
    cfg.ingestion.sources = [IngestionSourceCfg.model_validate(source)]
    with pytest.raises(SourceError) as exc:
        resolve_sources(cfg)
    return str(exc.value)


def sample(name: str, labels: dict) -> float:
    return metrics.REGISTRY.get_sample_value(name, labels) or 0.0


SKIPPED = ("opencg_ingestion_skipped_total", {"connector": "custom-api", "reason": "unsupported"})


@pytest.mark.asyncio
async def run(source, cfg, tenant, **kwargs):
    kwargs.setdefault("actor", sync.SCHEDULER_ACTOR)
    return await sync.run_source(source, cfg, "default", **kwargs)


# --- the connector -------------------------------------------------------------------


def test_the_connector_meets_the_framework_contract(api):
    with connector(make_source()) as conn:
        check_connector_contract(conn, tenant="default")


def test_records_become_documents(api):
    with connector(make_source()) as conn:
        docs = docs_of(conn)
    assert sorted(docs) == [PREFIX + "P-1", PREFIX + "P-2"]
    leave = docs[PREFIX + "P-1"]
    assert (leave.title, leave.body, leave.source) == ("Leave", "Take it.", "custom-api")
    assert leave.entity_id == stable_entity_id("default", PREFIX + "P-1")
    assert leave.metadata == {"record_id": "P-1"}


def test_an_id_with_a_slash_stays_one_segment(api):
    api.payload = {"items": [{"id": "hr/leave?v=2", "content": "x"}]}
    with connector(make_source()) as conn:
        (uri,) = docs_of(conn)
    assert uri == PREFIX + "hr%2Fleave%3Fv%3D2"


def test_a_run_makes_exactly_one_request(api):
    with connector(make_source()) as conn:
        docs_of(conn)
        conn.discover()
    assert len(api.requests) == 1
    assert api.requests[0].method == "GET"
    assert api.requests[0].headers["accept"] == "application/json"


def test_records_default_to_a_top_level_array(api):
    api.payload = [{"id": 1, "content": "one"}]
    source = make_source({"records": "$[*]"})
    with connector(source) as conn:
        assert list(docs_of(conn)) == [PREFIX + "1"]


# --- startup checks -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("options", "field"),
    [
        ({"fields": {"id": "$.id", "body": "$.content["}}, "options.fields.body"),
        ({"fields": {"id": "$.id"}}, "options.fields.body"),
        ({"records": "$.items[?match(@.status, 'pub.*')]"}, "options.records"),
        ({"records": "$.items[?search(@.status, 'x')]"}, "options.records"),
        ({"url": "http://api.example.com/items"}, "options.url"),
        ({"url": "https://user:pw@api.example.com/items"}, "options.url"),
        ({"url": "https://api.example.com/items#frag"}, "options.url"),
        ({"url": "ftp://api.example.com/items"}, "options.url"),
        ({"url": "https://127.0.0.1/items"}, "options.url"),
        ({"surprise": 1}, "options.surprise"),
        ({"timeout_seconds": 600}, "options.timeout_seconds"),
        ({"max_response_bytes": 100}, "options.max_response_bytes"),
        ({"max_records": 50_001}, "options.max_records"),
        ({"headers": {"X-Api-Key": "<API_KEY>"}}, "options.headers"),
        ({"headers": {"Authorization": "Bearer <API_KEY>"}}, "options.headers"),
        ({"headers": {"X-Session-Id": "abc"}}, "options.headers"),
        ({"headers": {"Host": "internal.example"}}, "options.headers"),
        ({"headers": {"Transfer-Encoding": "chunked"}}, "options.headers"),
        ({"headers": {"Proxy-Connection": "keep-alive"}}, "options.headers"),
        ({"headers": {"X-Trace": "a\r\nInjected: 1"}}, "options.headers"),
        ({"allow_private_hosts": ["10.0.0.0/8"]}, "options.allow_private_hosts"),
        ({"allow_private_hosts": ["https://api.internal"]}, "options.allow_private_hosts"),
        ({"allow_private_hosts": ["*.internal"]}, "options.allow_private_hosts"),
        ({"ca_file": "certs/ca.pem"}, "options.ca_file"),
        (
            {"fields": {"id": "$.id", "body": "$.b", "metadata": {"path": "$.path"}}},
            "options.fields.metadata",
        ),
        (
            {"fields": {"id": "$.id", "body": "$.b", "metadata": {"Owner": "$.o"}}},
            "options.fields.metadata",
        ),
    ],
)
def test_invalid_options_stop_startup(options, field):
    message = startup_error(source_dict(options))
    assert message.startswith(f"source 'policies': {field}"), message


def test_plain_http_needs_an_opt_in():
    assert startup_error(source_dict({"url": "http://api.example.com/items"}))
    cfg = openCGConfig()
    cfg.ingestion.sources = [
        make_source({"url": "http://api.example.com/items", "allow_http": True})
    ]
    assert "policies" in resolve_sources(cfg)


def test_auth_secret_must_be_referenced():
    source = source_dict({"auth": {"header": "Authorization", "secret": "api_token"}})
    assert startup_error(source).startswith("source 'policies': secrets.api_token")


def test_auth_over_plain_http_refused():
    source = source_dict(
        {
            "url": "http://api.example.com/items",
            "allow_http": True,
            "auth": {"header": "Authorization", "secret": "api_token"},
        },
        secrets={"api_token": {"env": TOKEN_ENV}},
    )
    assert startup_error(source).startswith("source 'policies': options.auth")


def test_auth_header_may_not_also_be_static():
    source = source_dict(
        {
            "headers": {"X-Client": "opencg"},
            "auth": {"header": "x-client", "secret": "api_token"},
        },
        secrets={"api_token": {"env": TOKEN_ENV}},
    )
    assert startup_error(source).startswith("source 'policies': options.headers")


def test_a_valid_source_resolves_with_its_prefix():
    cfg = openCGConfig()
    cfg.ingestion.sources = [
        make_source(
            {
                "auth": {"header": "Authorization", "secret": "api_token", "prefix": "Bearer "},
                "allow_private_hosts": ["API.Internal.example"],
                "headers": {"X-Client": "opencg"},
            },
            secrets={"api_token": {"env": TOKEN_ENV}},
        )
    ]
    resolved = resolve_sources(cfg)["policies"]
    assert resolved.prefix == PREFIX
    assert resolved.source.options["allow_private_hosts"] == ["API.Internal.example"]


def test_two_custom_api_sources_never_overlap():
    cfg = openCGConfig()
    cfg.ingestion.sources = [make_source(), make_source(name="policies-archive")]
    assert set(resolve_sources(cfg)) == {"policies", "policies-archive"}


# --- record IDs and bodies ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_invalid_records_are_left_out_and_counted_once(api, world, quiet_cfg):
    api.payload = {
        "items": [
            *ITEMS,
            {"title": "no id", "content": "x"},
            {"id": "P-1", "content": "duplicate"},
            {"id": True, "content": "boolean id"},
            {"id": 1.5, "content": "float id"},
            {"id": "   ", "content": "blank id"},
            {"id": "a\x07b", "content": "control character"},
            {"id": "x" * 513, "content": "too long"},
            {"id": ["a"], "content": "list id"},
            "not an object",
        ]
    }
    before = sample(*SKIPPED)
    summary = await run(make_source(), quiet_cfg, "default")
    assert summary.parents == 2
    assert sample(*SKIPPED) - before == 9
    # An unchanged second run doesn't count them again.
    again = await run(make_source(), quiet_cfg, "default")
    assert again.unchanged
    assert sample(*SKIPPED) - before == 9


@pytest.mark.parametrize(
    ("body", "ingested"),
    [
        ("text", "text"),
        (["one", "two"], "one\n\ntwo"),
        (None, None),
        ("   ", None),
        (42, None),
        ({"nested": "object"}, None),
        (["one", 2], None),
        ("x" * 1_000_001, None),
    ],
)
def test_body_rules(api, body, ingested):
    api.payload = {"items": [{"id": "A", "content": body}]}
    with connector(make_source()) as conn:
        docs = docs_of(conn)
    document = docs[PREFIX + "A"]
    assert (document.body if document else None) == ingested


def test_a_body_spread_over_several_matches_is_joined(api):
    api.payload = {"items": [{"id": "A", "paras": [{"t": "one"}, {"t": "two"}]}]}
    source = make_source({"fields": {"id": "$.id", "body": "$.paras[*].t"}})
    with connector(source) as conn:
        assert docs_of(conn)[PREFIX + "A"].body == "one\n\ntwo"


@pytest.mark.asyncio
async def test_a_skipped_body_counts_in_the_run(api, world, quiet_cfg):
    api.payload = {"items": [*ITEMS, {"id": "BAD", "content": None}]}
    summary = await run(make_source(), quiet_cfg, "default")
    assert (summary.parents, summary.skipped) == (2, 1)


# --- values Postgres can store, and no echoed credentials ---------------------------------


@pytest.mark.parametrize(
    "record",
    [
        {"id": "A", "title": "\ud800", "content": "body"},
        {"id": "A", "title": "ok", "content": "has \x00 nul"},
        {"id": "A", "title": "ok", "content": "body", "rev": "r\x00"},
        {"id": "A", "title": "ok", "content": "body", "owner": "x\x00"},
        {"id": "A", "title": "ok", "content": "body", "owner": {"k\x00": 1}},
        {"id": "A", "title": "ok", "content": "body", "owner": "x" * 70_000},
        {"id": "A", "title": "ok", "content": "body", "tags": list(range(101))},
    ],
)
def test_unstorable_records_are_skipped_and_the_rest_ingested(api, record):
    api.payload = {"items": [record, ITEMS[1]]}
    source = make_source(
        {
            "fields": {
                "id": "$.id",
                "title": "$.title",
                "body": "$.content",
                "revision": "$.rev",
                "metadata": {"owner": "$.owner", "tags": "$.tags[*]"},
            }
        }
    )
    with connector(source) as conn:
        docs = docs_of(conn)
    assert docs[PREFIX + "A"] is None
    assert docs[PREFIX + "P-2"] is not None


def test_nan_and_infinity_fail_the_response(api):
    api.raw = b'{"items": [{"id": "A", "content": "x", "score": NaN}]}'
    with connector(make_source()) as conn, pytest.raises(Exception, match="not valid JSON"):
        conn.list_changes(None)


def test_deep_nesting_fails_the_response(api):
    api.raw = b'{"items": ' + b"[" * 100_000 + b"]" * 100_000 + b"}"
    with connector(make_source()) as conn, pytest.raises(Exception, match="not valid JSON"):
        conn.list_changes(None)


def test_an_echoed_token_is_not_ingested(api, caplog):
    api.payload = {"items": [{"id": "A", "content": f"debug: {TOKEN}"}, ITEMS[1]]}
    source = make_source(
        {"auth": {"header": "Authorization", "secret": "api_token", "prefix": "Bearer "}},
        secrets={"api_token": {"env": TOKEN_ENV}},
    )
    with caplog.at_level(logging.WARNING), connector(source, {"api_token": TOKEN}) as conn:
        docs = docs_of(conn)
    assert docs[PREFIX + "A"] is None and docs[PREFIX + "P-2"] is not None
    assert "skip record 0" in caplog.text
    assert TOKEN not in caplog.text


def test_an_id_that_echoes_a_token_is_skipped_and_never_stored(api, caplog):
    api.payload = {"items": [{"id": f"x-{TOKEN}", "content": "hi"}, ITEMS[1]]}
    source = make_source(
        {"auth": {"header": "Authorization", "secret": "api_token", "prefix": "Bearer "}},
        secrets={"api_token": {"env": TOKEN_ENV}},
    )
    with caplog.at_level(logging.WARNING), connector(source, {"api_token": TOKEN}) as conn:
        refs = conn.discover()
        docs = docs_of(conn)
    assert [r.uri for r in refs] == [PREFIX + "P-2"]
    assert all(TOKEN not in uri for uri in docs)
    assert TOKEN not in caplog.text


def test_a_caller_accept_header_in_any_case_is_kept(api):
    source = make_source({"headers": {"ACCEPT": "application/vnd.api+json"}})
    with connector(source) as conn:
        docs_of(conn)
    sent = api.requests[0].headers.get_list("accept")
    assert sent == ["application/vnd.api+json"]


# --- document fields and metadata -----------------------------------------------------------


def test_title_and_revision_fallbacks(api):
    api.payload = {"items": [{"id": 7, "content": "x"}, {"id": 8, "content": "y", "rev": 3}]}
    source = make_source(
        {"fields": {"id": "$.id", "title": "$.title", "body": "$.content", "revision": "$.rev"}}
    )
    with connector(source) as conn:
        docs = docs_of(conn)
    seven, eight = docs[PREFIX + "7"], docs[PREFIX + "8"]
    assert seven.title == "7" and seven.source_revision == seven.content_hash
    assert eight.source_revision == "3"


def test_titles_are_trimmed(api):
    api.payload = {"items": [{"id": "A", "title": ["", "  " + "t" * 600], "content": "x"}]}
    source = make_source({"fields": {"id": "$.id", "title": "$.title[*]", "body": "$.content"}})
    with connector(source) as conn:
        assert docs_of(conn)[PREFIX + "A"].title == "t" * 500


def test_metadata_mapping(api):
    api.payload = {
        "items": [
            {
                "id": "A",
                "content": "x",
                "owner": {"name": "Ana"},
                "tags": ["a", "b"],
                "url": "https://api.example.com/internal/A",
            }
        ]
    }
    source = make_source(
        {
            "fields": {
                "id": "$.id",
                "body": "$.content",
                "metadata": {"owner": "$.owner.name", "tags": "$.tags[*]", "missing": "$.nope"},
            }
        }
    )
    with connector(source) as conn:
        document = docs_of(conn)[PREFIX + "A"]
    assert document.metadata == {"record_id": "A", "owner": "Ana", "tags": ["a", "b"]}
    assert "api.example.com" not in json.dumps(document.metadata)


def test_the_content_hash_is_stable_and_follows_the_mapped_values(api):
    source = make_source()
    with connector(source) as conn:
        first = docs_of(conn)[PREFIX + "P-1"].content_hash
    api.payload = {"items": [{**ITEMS[0], "views": 99}, ITEMS[1]]}  # an unmapped field
    with connector(source) as conn:
        assert docs_of(conn)[PREFIX + "P-1"].content_hash == first
    api.payload = {"items": [{**ITEMS[0], "content": "Changed."}, ITEMS[1]]}
    with connector(source) as conn:
        assert docs_of(conn)[PREFIX + "P-1"].content_hash != first


@pytest.mark.asyncio
async def test_classification_from_a_record_field(api, world, quiet_cfg):
    api.payload = {
        "items": [
            {"id": "A", "content": "restricted body", "sensitivity": "restricted"},
            {"id": "B", "content": "unknown body", "sensitivity": "unknown"},
        ]
    }
    source = make_source(
        {
            "fields": {
                "id": "$.id",
                "body": "$.content",
                "classification_key": "$.sensitivity",
            }
        },
        classification_map={"restricted": "confidential:hr"},
    )
    before = sample(
        "opencg_ingestion_skipped_total",
        {"connector": "custom-api", "reason": "unmapped_classification"},
    )
    summary = await run(source, quiet_cfg, "default")
    assert summary.parents == 1
    rows = [r for r in world.entities.values() if r["source_uri"].startswith(PREFIX + "A")]
    assert rows and {r["classification"] for r in rows} == {"confidential:hr"}
    assert {u["classification"] for u in world.upserts} == {"confidential:hr"}
    assert not any(r["source_uri"].startswith(PREFIX + "B") for r in world.entities.values())
    after = sample(
        "opencg_ingestion_skipped_total",
        {"connector": "custom-api", "reason": "unmapped_classification"},
    )
    assert after - before == 1


# --- runs through the framework ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_run_writes_under_the_connector_name(api, world, quiet_cfg):
    summary = await run(make_source(), quiet_cfg, "default")
    assert (summary.parents, summary.chunks) == (2, 2)
    assert {row["source"] for row in world.entities.values()} == {"custom-api"}
    assert world.collections == ["custom-api"]
    assert {u["source"] for u in world.upserts} == {"custom-api"}
    titles = {row["title"] for row in world.entities.values() if "#" not in row["source_uri"]}
    assert titles == {"Leave", "Travel"}


@pytest.mark.asyncio
async def test_a_code_like_title_is_still_text(api, world, quiet_cfg, monkeypatch):
    async def no_code(*args, **kwargs):
        raise AssertionError("the code chunker ran on API content")

    monkeypatch.setattr(pipeline_runner, "_extract_code", no_code)
    api.payload = {"items": [{"id": "S", "title": "setup.py", "content": "import os\n\nos.x()"}]}
    summary = await run(make_source(), quiet_cfg, "default")
    assert summary.parents == 1


@pytest.mark.asyncio
async def test_markdown_bodies_keep_heading_paths(api, world, quiet_cfg):
    api.payload = {"items": [{"id": "M", "content": "# Leave\n\nTake it.\n\n## Sick\n\nRest."}]}
    await run(make_source({"body_format": "markdown"}), quiet_cfg, "default")
    headings = {
        row["metadata"].get("heading_path")
        for row in world.entities.values()
        if "#chunk=" in row["source_uri"]
    }
    assert any(h and "Leave" in h for h in headings)


@pytest.mark.asyncio
async def test_the_token_is_sent_from_its_secret(api, world, quiet_cfg, monkeypatch):
    monkeypatch.setenv(TOKEN_ENV, TOKEN)
    source = make_source(
        {"auth": {"header": "Authorization", "secret": "api_token", "prefix": "Bearer "}},
        secrets={"api_token": {"env": TOKEN_ENV}},
    )
    await run(source, quiet_cfg, "default")
    assert api.requests[0].headers["authorization"] == f"Bearer {TOKEN}"


@pytest.mark.asyncio
async def test_the_token_is_redacted_from_a_stored_error(api, world, quiet_cfg, monkeypatch):
    monkeypatch.setenv(TOKEN_ENV, TOKEN)

    def leaky(request):
        raise RuntimeError(f"transport blew up with {request.headers['authorization']}")

    api.handler_override = leaky
    source = make_source(
        {"auth": {"header": "Authorization", "secret": "api_token", "prefix": "Bearer "}},
        secrets={"api_token": {"env": TOKEN_ENV}},
    )
    with pytest.raises(sync.SourceRunError) as exc:
        await run(source, quiet_cfg, "default")
    state = world.states[(quiet_cfg.tenant, "policies")]
    assert TOKEN not in state.last_error and "***" in state.last_error
    assert TOKEN not in str(exc.value)


@pytest.mark.asyncio
async def test_the_token_is_not_forwarded_across_origins(api, world, quiet_cfg, monkeypatch):
    monkeypatch.setenv(TOKEN_ENV, TOKEN)

    def redirect(request):
        if request.url.host == "api.example.com":
            return httpx.Response(302, headers={"location": "https://files.example.net/p.json"})
        return httpx.Response(
            200, headers={"content-type": "application/json"}, content=json.dumps({"items": ITEMS})
        )

    api.handler_override = redirect
    source = make_source(
        {"auth": {"header": "Authorization", "secret": "api_token", "prefix": "Bearer "}},
        secrets={"api_token": {"env": TOKEN_ENV}},
    )
    summary = await run(source, quiet_cfg, "default")
    assert summary.parents == 2
    assert [r.headers.get("authorization") for r in api.requests] == [f"Bearer {TOKEN}", None]


@pytest.mark.asyncio
async def test_a_secret_with_a_control_character_fails_without_its_value(
    api, world, quiet_cfg, monkeypatch
):
    monkeypatch.setenv(TOKEN_ENV, "abc\ndef-ghi")
    source = make_source(
        {"auth": {"header": "Authorization", "secret": "api_token"}},
        secrets={"api_token": {"env": TOKEN_ENV}},
    )
    with pytest.raises(sync.SourceRunError, match="contains a control character") as exc:
        await run(source, quiet_cfg, "default")
    assert "def-ghi" not in str(exc.value)
    assert api.requests == []


@pytest.mark.asyncio
async def test_the_host_is_redacted_from_a_stored_error(world, quiet_cfg, monkeypatch):
    def private(host, port, type=None, **_):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", port))]

    class NoNetwork(httpcore.NetworkBackend):
        def connect_tcp(self, *args, **kwargs):
            raise AssertionError("connected to a refused address")

    monkeypatch.setattr(CustomApiConnector, "transport", None)
    monkeypatch.setattr(CustomApiConnector, "resolver", private)
    monkeypatch.setattr(CustomApiConnector, "inner_backend", NoNetwork())
    with pytest.raises(sync.SourceRunError):
        await run(make_source(), quiet_cfg, "default")
    error = world.states[(quiet_cfg.tenant, "policies")].last_error
    assert "private address" in error
    assert "api.example.com" not in error and "10.0.0.5" not in error
    assert "<options.url host>" in error


@pytest.mark.parametrize("content_type", ["application/pdf", "text/html"])
@pytest.mark.asyncio
async def test_a_non_json_response_fails_the_run(api, world, quiet_cfg, content_type):
    api.content_type = content_type
    with pytest.raises(sync.SourceRunError, match="content type"):
        await run(make_source(), quiet_cfg, "default")
    assert world.entities == {}


@pytest.mark.asyncio
async def test_a_failed_status_is_reported_by_number(api, world, quiet_cfg):
    api.status = 503
    with pytest.raises(sync.SourceRunError, match="status 503"):
        await run(make_source(), quiet_cfg, "default")


@pytest.mark.asyncio
async def test_too_many_records_fails_and_keeps_the_cursor(api, world, quiet_cfg):
    source = make_source({"max_records": 2})
    await run(source, quiet_cfg, "default")
    cursor = world.states[(quiet_cfg.tenant, "policies")].cursor
    world.entities.clear()
    api.payload = {"items": [*ITEMS, {"id": "P-3", "content": "third"}]}
    with pytest.raises(sync.SourceRunError, match="more than max_records"):
        await run(source, quiet_cfg, "default")
    state = world.states[(quiet_cfg.tenant, "policies")]
    assert world.entities == {}
    assert state.cursor == cursor and state.last_status == "failed"


# --- the digest cursor ------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_unchanged_poll_ingests_nothing(api, world, quiet_cfg):
    source = make_source()
    await run(source, quiet_cfg, "default")
    first = world.states[(quiet_cfg.tenant, "policies")].cursor
    upserts, opens = len(world.upserts), world.vector_opens
    world.entities.clear()

    summary = await run(source, quiet_cfg, "default")
    assert summary.unchanged and summary.parents == 0
    assert world.entities == {}  # no entity written
    assert len(world.upserts) == upserts and world.vector_opens == opens  # no embedding
    assert world.states[(quiet_cfg.tenant, "policies")].cursor == first
    assert len(api.requests) == 2  # the API is still asked each run


@pytest.mark.asyncio
async def test_a_changed_record_re_ingests(api, world, quiet_cfg):
    source = make_source()
    await run(source, quiet_cfg, "default")
    first = world.states[(quiet_cfg.tenant, "policies")].cursor
    api.payload = {"items": [{**ITEMS[0], "content": "Take it twice."}, ITEMS[1]]}
    summary = await run(source, quiet_cfg, "default")
    assert summary.parents == 2 and not summary.unchanged
    assert world.states[(quiet_cfg.tenant, "policies")].cursor != first


@pytest.mark.asyncio
async def test_a_body_that_becomes_valid_changes_the_cursor(api, world, quiet_cfg):
    source = make_source()
    api.payload = {"items": [{"id": "A", "content": None}]}
    await run(source, quiet_cfg, "default")
    api.payload = {"items": [{"id": "A", "content": "now valid"}]}
    summary = await run(source, quiet_cfg, "default")
    assert summary.parents == 1


def test_the_cli_reports_an_unchanged_source(api, world, tmp_path, monkeypatch):
    import yaml
    from click.testing import CliRunner
    from opencg_ingestion.cli import main

    path = tmp_path / "opencg.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "providers": {"extraction": {"enabled": False}},
                "ingestion": {"sources": [source_dict()]},
            }
        )
    )
    monkeypatch.setenv("OPENCG_CONFIG", str(path))
    monkeypatch.setattr("opencg_ingestion.cli.setup_otel", lambda *a, **k: None)
    first = CliRunner().invoke(main, ["source", "policies"])
    assert first.exit_code == 0, first.output
    assert "source=policies" in first.output and "unchanged" not in first.output
    second = CliRunner().invoke(main, ["source", "policies"])
    assert second.exit_code == 0, second.output
    assert "unchanged source=policies" in second.output
