"""The model catalogue end to end with fakes (add-chat-model-selection 3.1-3.6).

`GET /sandbox/models` is allowed to a caller holding `sandbox.chat` or `sandbox.agent`;
`POST /sandbox/chat` and `POST /sandbox/agent` resolve `model` through one shared check.
"""

from __future__ import annotations

import dataclasses
import json

import pytest
from authfakes import FakeOpa
from opencg_pipeline.sandbox.models import Catalogue, CatalogueEntry
from opencg_shared import metrics
from opencg_shared.config import ChatModelEntry
from opencg_shared.testing import FakeAuditPool
from opencg_shared.types import SandboxModel
from sandboxfakes import ScriptedChat, call, reply
from test_sandbox_agent_route import PLAN, ask_agent
from test_sandbox_route import Setup, events
from test_tenant_isolation_catalog import _AcmeAuth

SECRET = "sk-test-0123456789abcdef-not-a-real-key"
BODY_FIELDS = ("base_url", "api_key")


class NamedChat(ScriptedChat):
    def __init__(self, model: str, provider: str, *script) -> None:
        super().__init__(*script)
        self.model, self.provider = model, provider


def _reply(chat: NamedChat, text: str = "", calls=None):
    return dataclasses.replace(
        reply(text, calls), model=chat.model, provider=chat.provider, tokens_in=7, tokens_out=3
    )


def _entry(model_id, chat, *, tenants=None, default=False, tools=True, think=False, reason=None):
    config = ChatModelEntry(
        provider=chat.provider if chat else "ollama",
        base_url="https://secret.example.invalid",
        model=chat.model if chat else "m",
        api_key=SECRET,
        label=f"Label {model_id}",
        tenants=tenants,
        default=default,
    )
    return CatalogueEntry(
        model_id, config, chat=chat, tools=tools, think=think, unavailable_reason=reason
    )


def _catalogue(*entries) -> Catalogue:
    return Catalogue(list(entries))


def _setup(catalogue, *, opa=None, tenant=None):
    s = Setup(opa=opa, chat=False)
    s.client.app.state.sandbox_models = catalogue
    if tenant is not None:
        s.client.app.state.authenticator = _AcmeAuth()
        s.client.app.state.cfg.tenancy.tenants = ["default", tenant]
    return s


def _models(s: Setup):
    return s.client.get("/sandbox/models")


def _two():
    gemma = NamedChat("gemma4:31b", "ollama-cloud")
    qwen = NamedChat("qwen3:14b", "ollama")
    return (
        gemma,
        qwen,
        _catalogue(
            _entry("gemma_cloud", gemma, default=True),
            _entry("qwen_local", qwen, tenants=["default"]),
        ),
    )


# --- GET /sandbox/models ---


def test_the_list_route_has_an_entry_and_expands_to_both_sandbox_actions():
    from opencg_pipeline.security import ANY_OF_ACTIONS, ROUTE_ACTIONS

    assert ROUTE_ACTIONS[("GET", "/sandbox/models")] == "sandbox.models"
    assert ANY_OF_ACTIONS["sandbox.models"] == ("sandbox.chat", "sandbox.agent")


def test_list_is_in_configuration_order_with_one_default():
    *_, catalogue = _two()
    resp = _models(_setup(catalogue))
    assert resp.status_code == 200
    items = resp.json()
    assert [i["id"] for i in items] == ["gemma_cloud", "qwen_local"]
    assert [i["default"] for i in items] == [True, False]
    assert items[0]["label"] == "Label gemma_cloud"
    assert set(items[0]) == set(SandboxModel.model_fields)


def test_list_is_filtered_by_the_callers_tenant_and_default_falls_back():
    gemma = NamedChat("gemma4:31b", "ollama-cloud")
    qwen = NamedChat("qwen3:14b", "ollama")
    catalogue = _catalogue(
        _entry("gemma_cloud", gemma, tenants=["default"], default=True),
        _entry("qwen_local", qwen),
    )
    default_ids = [i["id"] for i in _models(_setup(catalogue)).json()]
    acme = _models(_setup(catalogue, tenant="acme")).json()
    assert default_ids == ["gemma_cloud", "qwen_local"]
    # acme may not use the entry marked default, so its default is the first it may use
    assert [(i["id"], i["default"]) for i in acme] == [("qwen_local", True)]


def test_list_carries_no_secret_and_not_the_keys_value():
    *_, catalogue = _two()
    resp = _models(_setup(catalogue))
    assert SECRET not in resp.text and "secret.example.invalid" not in resp.text
    for field in BODY_FIELDS:
        assert field not in resp.text
        assert all(field not in item for item in resp.json())


def test_list_reports_unavailable_models_and_unknown_tools():
    off = NamedChat("tiny", "ollama")
    unknown = NamedChat("odd", "ollama")
    catalogue = _catalogue(
        _entry("no_tools", off, tools=False, reason="no_tool_calling"),
        _entry("unread", unknown, tools=None, think=False),
    )
    a, b = _models(_setup(catalogue)).json()
    assert (a["available"], a["unavailable_reason"], a["tools"]) == (
        False,
        "no_tool_calling",
        False,
    )
    assert (b["available"], b["unavailable_reason"], b["tools"], b["thinking"]) == (
        True,
        None,
        None,
        False,
    )


@pytest.mark.parametrize(
    ("denied", "status"),
    [
        (set(), 200),
        ({"sandbox.chat"}, 200),  # agent-only
        ({"sandbox.agent"}, 200),  # chat-only
        ({"sandbox.chat", "sandbox.agent"}, 403),  # neither
    ],
    ids=["both", "agent-only", "chat-only", "neither"],
)
def test_list_is_allowed_by_either_sandbox_action(denied, status):
    *_, catalogue = _two()
    s = _setup(catalogue, opa=FakeOpa(deny_actions=denied))
    resp = _models(s)
    assert resp.status_code == status
    if status == 403:
        assert resp.json()["detail"]["code"] == "forbidden"
        audit: FakeAuditPool = s.client.app.state.audit_pool
        assert audit.actions() == [("local-dev", "sandbox.models", "deny")]
    else:
        assert len(resp.json()) == 2


def test_the_route_asks_opa_about_the_real_actions_never_the_route_name():
    *_, catalogue = _two()
    opa = FakeOpa(deny_actions={"sandbox.chat"})
    _models(_setup(catalogue, opa=opa))
    assert [c["action"] for c in opa.decide_calls] == ["sandbox.chat", "sandbox.agent"]


def test_an_unavailable_policy_fails_closed():
    *_, catalogue = _two()
    resp = _models(_setup(catalogue, opa=FakeOpa(unavailable=True)))
    assert resp.status_code == 503


def test_list_is_empty_when_no_model_is_offered_to_the_tenant():
    chat = NamedChat("m", "ollama")
    catalogue = _catalogue(_entry("only_default", chat, tenants=["default"], default=True))
    assert _models(_setup(catalogue, tenant="acme")).json() == []


# --- POST /sandbox/chat ---


def _start(resp):
    evts = events(resp)
    assert evts[0][0] == "start"
    return evts[0][1]


def test_chat_uses_the_chosen_model_and_names_it_on_start():
    gemma, qwen, catalogue = _two()
    qwen.script = [_reply(qwen, "Plain answer.")]
    s = _setup(catalogue)
    resp = s.ask(model="qwen_local")
    start = _start(resp)
    assert (start["id"], start["label"], start["model"], start["provider"]) == (
        "qwen_local",
        "Label qwen_local",
        "qwen3:14b",
        "ollama",
    )
    assert len(qwen.calls) == 1 and gemma.calls == []


def test_chat_without_a_model_uses_the_tenant_default():
    gemma, qwen, catalogue = _two()
    gemma.script = [_reply(gemma, "Plain answer.")]
    start = _start(_setup(catalogue).ask())
    assert start["id"] == "gemma_cloud" and len(gemma.calls) == 1 and qwen.calls == []


def test_chat_refuses_unknown_and_other_tenant_ids_with_one_body_and_counts_nothing():
    gemma = NamedChat("gemma4:31b", "ollama-cloud")
    acme_only = NamedChat("acme-model", "ollama")
    catalogue = _catalogue(
        _entry("gemma_cloud", gemma, default=True),
        _entry("acme_only", acme_only, tenants=["acme"]),
    )
    s = _setup(catalogue)
    other = s.ask(model="acme_only")
    unknown = s.ask(model="no_such_model")
    assert other.status_code == unknown.status_code == 422
    detail = other.json()["detail"]
    assert detail["code"] == "sandbox_model_unavailable"
    assert detail["message"].replace("acme_only", "X") == unknown.json()["detail"][
        "message"
    ].replace("no_such_model", "X")
    assert gemma.calls == [] and acme_only.calls == []
    assert s.store.counts == {} and s.store.locks == {}


def test_chat_refuses_an_unavailable_model_before_any_model_call():
    off = NamedChat("tiny", "ollama")
    catalogue = _catalogue(_entry("tiny", off, tools=False, reason="no_tool_calling", default=True))
    s = _setup(catalogue)
    assert s.ask(model="tiny").status_code == 422
    # no model named: the default is itself unavailable
    resp = s.ask()
    assert resp.status_code == 422 and resp.json()["detail"]["code"] == "sandbox_model_unavailable"
    assert off.calls == [] and s.store.counts == {}


def test_chat_is_503_when_the_tenant_has_no_model():
    chat = NamedChat("m", "ollama")
    s = _setup(_catalogue(_entry("d", chat, tenants=["default"], default=True)), tenant="acme")
    resp = s.ask(model="d")
    assert resp.status_code == 503 and resp.json()["detail"]["code"] == "sandbox_unavailable"
    assert chat.calls == [] and s.store.counts == {}


def test_a_failed_read_leaves_the_model_usable_without_thinking():
    chat = NamedChat("odd", "ollama")
    chat.script = [_reply(chat, "Plain answer.")]
    s = _setup(_catalogue(_entry("odd", chat, tools=None, think=False, default=True)))
    resp = s.ask(model="odd")
    assert resp.status_code == 200
    assert chat.calls[0]["think"] is False


def test_think_follows_the_chosen_entry():
    chat = NamedChat("thinker", "ollama")
    chat.script = [_reply(chat, "Plain answer.")]
    s = _setup(_catalogue(_entry("thinker", chat, think=True, default=True)))
    s.ask()
    assert chat.calls[0]["think"] is True


def test_tokens_are_labelled_by_the_chosen_model():
    def tokens() -> float:
        return (
            metrics.REGISTRY.get_sample_value(
                "opencg_tokens_total",
                {
                    "stage": "sandbox_answer",
                    "model": "qwen3:14b",
                    "provider": "ollama",
                    "tenant": "default",
                    "direction": "in",
                },
            )
            or 0.0
        )

    _, qwen, catalogue = _two()
    qwen.script = [_reply(qwen, "Plain answer.")]
    before = tokens()
    _setup(catalogue).ask(model="qwen_local")
    assert tokens() - before == 7


# --- POST /sandbox/agent ---


def _report_script(chat: NamedChat):
    return [
        _reply(chat, PLAN + "\nINTENT: Look.", [call("retrieve_for_context", {"query": "wire"})]),
        _reply(chat, "", [call("submit_report", {"outcome": "done", "findings": []})]),
    ]


def test_agent_uses_the_chosen_model_and_names_it_on_start():
    gemma, qwen, catalogue = _two()
    qwen.script = _report_script(qwen)
    start = _start(ask_agent_with(_setup(catalogue), model="qwen_local"))
    assert (start["id"], start["label"], start["model"], start["mode"]) == (
        "qwen_local",
        "Label qwen_local",
        "qwen3:14b",
        "agent",
    )
    assert qwen.calls and gemma.calls == []


def ask_agent_with(s: Setup, **extra):
    return s.client.post("/sandbox/agent", json={"goal": "Check the wire", **extra})


def test_agent_without_a_model_uses_the_tenant_default():
    gemma, qwen, catalogue = _two()
    gemma.script = _report_script(gemma)
    start = _start(ask_agent(_setup(catalogue)))
    assert start["id"] == "gemma_cloud" and qwen.calls == []


def test_agent_refuses_other_tenant_and_unknown_ids_alike_and_counts_no_run():
    gemma = NamedChat("gemma4:31b", "ollama-cloud")
    acme_only = NamedChat("acme-model", "ollama")
    catalogue = _catalogue(
        _entry("gemma_cloud", gemma, default=True),
        _entry("acme_only", acme_only, tenants=["acme"]),
    )
    s = _setup(catalogue)
    other = ask_agent_with(s, model="acme_only")
    unknown = ask_agent_with(s, model="no_such_model")
    assert other.status_code == unknown.status_code == 422
    assert other.json()["detail"]["code"] == "sandbox_model_unavailable"
    assert other.json()["detail"]["message"].replace("acme_only", "X") == unknown.json()["detail"][
        "message"
    ].replace("no_such_model", "X")
    assert gemma.calls == [] and acme_only.calls == []
    assert s.store.counts == {} and s.store.locks == {}


def test_agent_refuses_an_unavailable_model_and_503s_with_none():
    off = NamedChat("tiny", "ollama")
    s = _setup(_catalogue(_entry("tiny", off, tools=False, reason="no_tool_calling", default=True)))
    assert ask_agent_with(s, model="tiny").status_code == 422
    assert off.calls == []
    empty = _setup(Catalogue([]))
    assert ask_agent_with(empty).status_code == 503


def test_agent_tokens_are_labelled_by_the_chosen_model():
    def tokens() -> float:
        return (
            metrics.REGISTRY.get_sample_value(
                "opencg_tokens_total",
                {
                    "stage": "sandbox_agent",
                    "model": "qwen3:14b",
                    "provider": "ollama",
                    "tenant": "default",
                    "direction": "in",
                },
            )
            or 0.0
        )

    _, qwen, catalogue = _two()
    qwen.script = _report_script(qwen)
    before = tokens()
    ask_agent_with(_setup(catalogue), model="qwen_local")
    assert tokens() > before


def test_start_event_is_valid_json_with_the_model_fields():
    *_, catalogue = _two()
    s = _setup(catalogue)
    s.client.app.state.sandbox_models.entries[0].chat.script = [
        _reply(NamedChat("gemma4:31b", "ollama-cloud"), "ok")
    ]
    first = json.loads(s.ask().text.split("\n\n")[0].split("data: ", 1)[1])
    assert {"id", "label", "provider", "model"} <= set(first)


def test_list_puts_the_default_first_even_when_it_is_not_first_in_the_file():
    a, b = NamedChat("a", "ollama"), NamedChat("b", "ollama")
    catalogue = _catalogue(_entry("smoke_alt", a), _entry("smoke_chat", b, default=True))
    items = _models(_setup(catalogue)).json()
    assert [(i["id"], i["default"]) for i in items] == [("smoke_chat", True), ("smoke_alt", False)]


def test_unmarked_default_is_the_first_entry_in_catalogue_order():
    a, b, c = (NamedChat(m, "ollama") for m in "abc")
    catalogue = _catalogue(_entry("alpha", a), _entry("beta", b), _entry("gamma", c))
    assert catalogue.default_for("default").id == "alpha"
    items = _models(_setup(catalogue)).json()
    assert [(i["id"], i["default"]) for i in items] == [
        ("alpha", True),
        ("beta", False),
        ("gamma", False),
    ]
