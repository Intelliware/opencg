"""Document understanding (add-document-understanding, design D2-D5), with a stub chat client.

No test here makes a real model call.
"""

from __future__ import annotations

import asyncio
import json

import pytest
from opencg_ingestion import understand
from opencg_ingestion.understand import (
    PROMPT_VERSION,
    build_user_message,
    estimate_input_tokens,
    is_current,
    limit_words,
    parse_reply,
    understand_document,
)
from opencg_pipeline.providers import ChatResult
from opencg_shared import metrics
from opencg_shared.config import UnderstandingCfg


def _words(n: int, *, stop_at: int | None = None) -> str:
    """`n` words; word `stop_at` (1-based) ends a sentence."""
    out = [f"w{i}" for i in range(1, n + 1)]
    if stop_at is not None:
        out[stop_at - 1] += "."
    return " ".join(out)


def _sample(name: str, labels: dict[str, str]) -> float:
    return metrics.REGISTRY.get_sample_value(name, labels) or 0.0


class _Chat:
    model = "gemma4:31b"
    provider = "ollama-cloud"

    def __init__(self, reply: str | Exception, *, tokens_in: int = 1800, tokens_out: int = 140):
        self.reply = reply
        self.tokens_in = tokens_in
        self.tokens_out = tokens_out
        self.calls: list[dict] = []

    async def chat(self, *, system, user, response_schema=None):
        self.calls.append({"system": system, "user": user, "schema": response_schema})
        if isinstance(self.reply, Exception):
            raise self.reply
        return ChatResult(
            content=self.reply,
            tokens_in=self.tokens_in,
            tokens_out=self.tokens_out,
            model=self.model,
            provider=self.provider,
        )


GOOD = (
    "A whistleblowing policy that tells staff how to report suspected wrongdoing in "
    "confidence, who receives reports and how fast they are escalated. It is for all "
    "employees and relies on the Code of Conduct."
)


async def _run(chat, *, body="# Policy\n\nBody text.", cfg=None, **kwargs):
    return await understand_document(
        chat=chat,
        understanding_cfg=cfg or UnderstandingCfg(),
        tenant="default",
        entity_id="e1",
        source_uri="git://repo/policy.md",
        title="Whistleblowing Policy",
        body=body,
        content_hash="hash-1",
        **kwargs,
    )


# --- D3: the word limit --------------------------------------------------------


def test_under_the_limit_is_kept_whole():
    assert limit_words(_words(40), 100) == (_words(40), False)


def test_over_the_limit_cuts_at_the_last_sentence_end():
    text, clipped = limit_words(_words(130, stop_at=92), 100)
    assert clipped is True
    assert len(text.split()) == 92
    assert text.endswith("w92.")


def test_over_the_limit_without_a_usable_sentence_end_adds_an_ellipsis():
    # The only sentence end is at word 40, which would keep fewer than 60 words.
    text, clipped = limit_words(_words(130, stop_at=40), 100)
    assert clipped is True
    assert len(text.split()) == 100
    assert text.endswith("w100…")


def test_whitespace_and_newlines_are_collapsed():
    assert limit_words("one\n\ntwo   three\tfour", 100) == ("one two three four", False)


# --- parsing --------------------------------------------------------------------


def test_parse_reply_accepts_json_in_fences():
    raw = "```json\n" + json.dumps({"understanding": GOOD}) + "\n```"
    assert parse_reply(raw, 100) == (GOOD, False)


@pytest.mark.parametrize(
    "raw",
    [
        json.dumps({"understanding": "A policy."}),  # too short
        json.dumps({"understanding": 42}),  # not a string
        json.dumps({"summary": GOOD}),  # wrong key
        "not json at all",
        "{broken",
    ],
)
def test_unusable_replies_are_parse_failures(raw):
    assert parse_reply(raw, 100) is None


# --- D2: the input --------------------------------------------------------------


def test_user_message_has_title_fields_and_body_without_front_matter():
    body = "---\ndoc_type: policy\nsummary: x\n---\n# Policy\n\nThe body."
    user, truncated = build_user_message(
        title="Whistleblowing Policy",
        body=body,
        fields={"doc_type": "policy", "owner": "CHRO", "division": "hr"},
        max_input_tokens=6000,
    )
    assert truncated is False
    assert user.startswith("Title: Whistleblowing Policy\ndoc_type: policy\nowner: CHRO\n\n")
    assert "division" not in user  # only doc_type, owner, version and effective
    assert "summary: x" not in user
    assert user.endswith("# Policy\n\nThe body.")


def test_long_body_is_cut_to_the_token_budget():
    body = "x" * 1000
    user, truncated = build_user_message(title=None, body=body, fields=None, max_input_tokens=100)
    assert truncated is True
    assert user == "x" * 400


def test_dry_run_estimate_is_capped_by_the_budget():
    small = estimate_input_tokens("x" * 400, 6000)
    big = estimate_input_tokens("x" * 400_000, 6000)
    assert small < big
    assert big == 6000 + len(understand.SYSTEM_PROMPT) // 4


# --- D4: the skip rule ------------------------------------------------------------


def test_skip_rule_needs_same_content_model_and_prompt():
    meta = {
        "content_hash": "h",
        "model": "m",
        "prompt_version": PROMPT_VERSION,
        "understanding_hash": "u",
    }
    assert is_current(meta, content_hash="h", model="m") is True
    assert is_current(json.dumps(meta), content_hash="h", model="m") is True
    assert is_current(meta, content_hash="h2", model="m") is False
    assert is_current(meta, content_hash="h", model="other") is False
    assert (
        is_current({**meta, "prompt_version": "understanding-v0"}, content_hash="h", model="m")
        is False
    )
    # A failure note alone is not an understanding.
    assert is_current({"last_error": "timeout"}, content_hash="h", model="m") is False
    assert is_current(None, content_hash="h", model="m") is False


# --- D5: the call, best-effort and accounted ---------------------------------------


@pytest.mark.asyncio
async def test_new_document_gets_an_understanding_and_its_meta():
    chat = _Chat(json.dumps({"understanding": GOOD}))
    outcome = await _run(chat)
    result = outcome.understanding
    assert outcome.reason is None and result is not None
    assert (outcome.tokens_in, outcome.tokens_out) == (1800, 140)
    assert result.text == GOOD
    assert result.meta["prompt_version"] == "understanding-v1"
    assert result.meta["content_hash"] == "hash-1"
    assert result.meta["model"] == "gemma4:31b"
    assert result.meta["understanding_hash"] == understand.text_hash(GOOD)
    assert result.meta["input_truncated"] is False
    assert result.meta["clipped"] is False
    assert result.meta["generated_at"]
    assert chat.calls[0]["schema"] == understand.RESPONSE_SCHEMA
    assert "at most 100 words" in chat.calls[0]["system"]


@pytest.mark.asyncio
async def test_tokens_are_counted_under_the_understand_stage():
    labels = {
        "stage": "understand",
        "model": "gemma4:31b",
        "provider": "ollama-cloud",
        "tenant": "default",
    }
    before_in = _sample("opencg_tokens_total", {**labels, "direction": "in"})
    before_out = _sample("opencg_tokens_total", {**labels, "direction": "out"})
    await _run(_Chat(json.dumps({"understanding": GOOD}), tokens_in=1800, tokens_out=140))
    assert _sample("opencg_tokens_total", {**labels, "direction": "in"}) == before_in + 1800
    assert _sample("opencg_tokens_total", {**labels, "direction": "out"}) == before_out + 140


@pytest.mark.asyncio
async def test_long_document_is_flagged_truncated():
    chat = _Chat(json.dumps({"understanding": GOOD}))
    result = (
        await _run(chat, body="y" * 50_000, cfg=UnderstandingCfg(max_input_tokens=1000))
    ).understanding
    assert result is not None and result.meta["input_truncated"] is True
    assert chat.calls[0]["user"].endswith("y" * 4000)
    assert "y" * 4001 not in chat.calls[0]["user"]


@pytest.mark.asyncio
async def test_too_long_reply_is_clipped():
    chat = _Chat(json.dumps({"understanding": _words(130, stop_at=92)}))
    result = (await _run(chat)).understanding
    assert result is not None
    assert len(result.text.split()) == 92
    assert result.meta["clipped"] is True


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        (TimeoutError(), "timeout"),
        (RuntimeError("502 from provider"), "provider"),
        ('{"understanding": "A policy."}', "parse"),
        ("{not json", "parse"),
    ],
)
@pytest.mark.asyncio
async def test_failures_are_counted_and_never_raise(reply, reason, caplog):
    before = _sample("opencg_understanding_errors_total", {"reason": reason})
    outcome = await _run(_Chat(reply))
    assert outcome.understanding is None
    assert outcome.reason == reason
    # A parse failure spent tokens; a timeout or provider error didn't reply.
    assert outcome.tokens_in == (1800 if reason == "parse" else 0)
    assert _sample("opencg_understanding_errors_total", {"reason": reason}) == before + 1
    assert "git://repo/policy.md" in caplog.text


@pytest.mark.asyncio
async def test_a_slow_provider_times_out():
    class Slow(_Chat):
        async def chat(self, **kwargs):
            await asyncio.sleep(1)

    before = _sample("opencg_understanding_errors_total", {"reason": "timeout"})
    outcome = await _run(Slow(""), cfg=UnderstandingCfg(timeout_seconds=0.01))
    assert (outcome.understanding, outcome.reason) == (None, "timeout")
    assert _sample("opencg_understanding_errors_total", {"reason": "timeout"}) == before + 1
