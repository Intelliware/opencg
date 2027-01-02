#!/usr/bin/env python3
"""Deterministic Ollama-compatible chat endpoint for the full smoke test."""

from __future__ import annotations

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_lock = threading.Lock()
_stats = {"requests": 0}
# The two models the smoke catalogue offers (add-chat-model-selection). Both answer
# identically; the per-model count in /stats shows which one a request reached.
MODELS = ("smoke-chat", "smoke-chat-alt")
_by_model: dict[str, int] = {}


def build_content(user_text: str) -> str:
    match = re.search(r"Smoke run:\s*([A-Za-z0-9_-]+)", user_text)
    run_id = match.group(1) if match else "unknown"
    catalogue = f"Smoke catalogue {run_id}"
    context = f"Context windows {run_id}"
    # The confidential copy's kind must stay apart from the public one (kinds
    # close in meaning are reused), so it derives only from confidential chunks.
    kind = "Privileged settlement matter" if run_id.endswith("-legal") else "Context catalogue"
    # The ontology copy's concepts stay unkinded at ingest: a concept already
    # kinded is never reassigned, and kind induction must be able to place the
    # copy's two concepts in its "Catalogue kind" (add-ontology-admin-ui, e2e).
    if run_id.endswith("-onto"):
        kind = None
    return json.dumps(
        {
            "concepts": [
                {
                    "name": catalogue,
                    "description": "Private knowledge selected for an AI tool.",
                    "aliases": [],
                    **({"kind": kind} if kind else {}),
                },
                {
                    "name": context,
                    "description": "The bounded context supplied to a model.",
                    "aliases": [],
                    **({"kind": kind} if kind else {}),
                },
            ],
            "relations": [
                {
                    "from": catalogue,
                    "relation": "related_to",
                    "to": context,
                    "evidence_span": "The openCG catalogue is related to context windows.",
                    "confidence": 0.99,
                },
                # A second candidate, so the e2e suite can promote one and
                # reject the other; smoke promotes the higher-confidence one.
                {
                    "from": context,
                    "relation": "derived_from",
                    "to": catalogue,
                    "evidence_span": "retrieval supplies only the evidence needed",
                    "confidence": 0.9,
                },
            ],
        }
    )


def build_induction(user_text: str) -> str:
    """The canned kind-induction response (add-ontology-admin-ui, e2e).

    Every kind name carries the run ID that the sampled concepts' names carry,
    so the suite touches only its own run's kinds. Three kinds: a parent, a
    child holding both of the run's concepts, and a spare with no concepts for
    the rename and merge flows.
    """
    match = re.search(r"Smoke catalogue ([A-Za-z0-9_-]+)", user_text)
    run_id = match.group(1) if match else "unknown"
    catalogue = f"Smoke catalogue {run_id}"
    context = f"Context windows {run_id}"
    return json.dumps(
        {
            "kinds": [
                {
                    "name": f"Domain area {run_id}",
                    "definition": f"A broad area of the smoke domain for run {run_id}.",
                    "examples": [],
                },
                {
                    "name": f"Catalogue kind {run_id}",
                    "definition": f"Concepts about private knowledge catalogues for run {run_id}.",
                    "parent": f"Domain area {run_id}",
                    "examples": [catalogue, context],
                },
                {
                    "name": f"Spare kind {run_id}",
                    "definition": f"A kind the e2e suite renames and merges for run {run_id}.",
                    "examples": [],
                },
            ]
        }
    )


def is_induction_request(messages: list[dict]) -> bool:
    return any(
        m.get("role") == "system"
        and "You design a small domain ontology" in (m.get("content") or "")
        for m in messages
    )


def is_classification_request(messages: list[dict]) -> bool:
    return any(
        m.get("role") == "system"
        and "You assign each numbered concept to ONE kind" in (m.get("content") or "")
        for m in messages
    )


def sandbox_message(request: dict) -> dict | None:
    """The answer sandbox's scripted exchange, or None for any other request.

    With tools offered and no tool result yet, call `retrieve_for_context` with
    the question; once a tool result is present, answer citing [F1].
    """
    if not request.get("tools"):
        return None
    messages = request.get("messages") or []
    if not any(message.get("role") == "tool" for message in messages):
        question = next(
            (m.get("content", "") for m in reversed(messages) if m.get("role") == "user"), ""
        )
        return {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"function": {"name": "retrieve_for_context", "arguments": {"query": question}}}
            ],
        }
    return {
        "role": "assistant",
        "content": "The smoke fixture describes the amber-context protocol [F1].",
    }


def agent_message(request: dict) -> dict | None:
    """The agent sandbox's scripted run, or None when `submit_report` is not offered.

    Plan and look up the goal's name, retrieve for the goal, simulate one action for a
    downstream agent, then report citing [F1] with one work item. A request offering only
    `submit_report` (the final call) reports at once.
    """
    names = [(t.get("function") or {}).get("name") for t in request.get("tools") or []]
    if "submit_report" not in names:
        return None
    messages = request.get("messages") or []
    results = sum(1 for m in messages if m.get("role") == "tool")
    goal_message = next((m.get("content", "") for m in messages if m.get("role") == "user"), "")
    goal = goal_message.removeprefix("Goal: ").split("\n", 1)[0]

    def call(name: str, arguments: dict) -> dict:
        return {"function": {"name": name, "arguments": arguments}}

    if names == ["submit_report"] or results >= 3:
        return {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                call(
                    "submit_report",
                    {
                        "outcome": "done",
                        "findings": [
                            {
                                "text": "The smoke fixture describes the amber-context protocol.",
                                "citations": ["F1"],
                            }
                        ],
                        "work_items": [
                            {
                                "id": "w1",
                                "agent": "smoke-agent",
                                "action": "summarise_protocol",
                                "inputs": {"topic": "amber-context protocol"},
                                "context": ["F1"],
                                "depends_on": [],
                            }
                        ],
                        "gaps": [],
                        "next_actions": [],
                    },
                )
            ],
        }
    if results == 0:
        return {
            "role": "assistant",
            "content": (
                "PLAN:\n1. Look up the protocol in the graph\n2. Retrieve what the catalogue says\n"
                "3. Report\nINTENT: Resolve the protocol's name in the knowledge graph."
            ),
            "tool_calls": [call("lookup_graph", {"query": "amber-context protocol"})],
        }
    if results == 2:
        return {
            "role": "assistant",
            "content": "INTENT: Hand the summary to a downstream agent.",
            "tool_calls": [
                call(
                    "simulate_action",
                    {
                        "agent": "smoke-agent",
                        "action": "summarise_protocol",
                        "inputs": {"topic": "amber-context protocol"},
                        "rationale": "The catalogue describes it.",
                        "context": ["F1"],
                    },
                )
            ],
        }
    return {
        "role": "assistant",
        "content": "INTENT: Read what the catalogue says about the protocol.",
        "tool_calls": [call("retrieve_for_context", {"query": goal})],
    }


def build_understanding(user_text: str) -> str:
    """A fixed understanding for the document-understanding prompt (add-document-understanding)."""
    match = re.search(r"Smoke run:\s*([A-Za-z0-9_-]+)", user_text)
    run_id = match.group(1) if match else "unknown"
    return json.dumps(
        {
            "understanding": (
                f"A smoke fixture document for run {run_id} that describes the amber-context "
                "protocol, how the openCG catalogue selects private knowledge for an AI tool, "
                "and the bounded context windows it supplies. It is for the smoke suite and "
                "relies on the openCG catalogue."
            )
        }
    )


def build_inference(user_text: str) -> str:
    """One cross-chunk relation for the relationship-inference prompt (add-background-enrichment).

    Both ends are copied from the prompt's concept list, and the relation is one
    the extraction reply never makes, so the edge is new and the job's own.
    """
    catalogue = re.search(r"^- (Smoke catalogue [A-Za-z0-9_-]+)", user_text, re.M)
    context = re.search(r"^- (Context windows [A-Za-z0-9_-]+)", user_text, re.M)
    relations = []
    if catalogue and context:
        relations.append(
            {
                "from": catalogue.group(1),
                "relation": "depends_on",
                "to": context.group(1),
                "evidence_span": "The openCG catalogue keeps context windows small.",
                "confidence": 0.95,
            }
        )
    return json.dumps({"relations": relations})


def is_understanding_request(messages: list[dict]) -> bool:
    return any(
        m.get("role") == "system" and '{"understanding"' in (m.get("content") or "")
        for m in messages
    )


def is_inference_request(messages: list[dict]) -> bool:
    return any(
        m.get("role") == "system" and '{"relations"' in (m.get("content") or "") for m in messages
    )


class Handler(BaseHTTPRequestHandler):
    def _json(self, status: int, body: dict) -> None:
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:
        if self.path == "/healthz":
            self._json(200, {"status": "ok"})
            return
        if self.path == "/stats":
            with _lock:
                count = _stats["requests"]
            self._json(200, {"chat_requests": count, "by_model": dict(_by_model)})
            return
        self._json(404, {"error": "not found"})

    def do_POST(self) -> None:
        if self.path == "/api/show":
            length = int(self.headers.get("content-length", "0"))
            shown = json.loads(self.rfile.read(length) or b"{}")
            name = shown.get("model") or shown.get("name")
            if name not in MODELS:
                self._json(404, {"error": f"model '{name}' not found"})
                return
            self._json(200, {"capabilities": ["completion", "tools"]})
            return
        if self.path != "/api/chat":
            self._json(404, {"error": "not found"})
            return
        length = int(self.headers.get("content-length", "0"))
        request = json.loads(self.rfile.read(length) or b"{}")
        messages = request.get("messages") or []
        user_text = next(
            (
                message.get("content", "")
                for message in reversed(messages)
                if message.get("role") == "user"
            ),
            "",
        )
        model = request.get("model", "smoke-chat")
        if model not in MODELS:
            self._json(404, {"error": f"model '{model}' not found"})
            return
        with _lock:
            _stats["requests"] += 1
            _by_model[model] = _by_model.get(model, 0) + 1
        if is_understanding_request(messages):
            content = build_understanding(user_text)
        elif is_induction_request(messages):
            content = build_induction(user_text)
        elif is_classification_request(messages):
            content = json.dumps({"assignments": []})
        elif is_inference_request(messages):
            content = build_inference(user_text)
        else:
            content = build_content(user_text)
        message = (
            agent_message(request)
            or sandbox_message(request)
            or {"role": "assistant", "content": content}
        )
        self._json(
            200,
            {
                "model": model,
                "message": message,
                "done": True,
                "prompt_eval_count": 17,
                "eval_count": 11,
            },
        )

    def log_message(self, format: str, *args) -> None:
        return


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 11434), Handler).serve_forever()
