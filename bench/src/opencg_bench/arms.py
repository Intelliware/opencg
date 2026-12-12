"""The five arms: what each gives the model (design D3).

- A0: nothing.
- A1: the documents the identity may read from the question's divisions.
- A2 / A2b: `search_knowledge`, mirroring `retrieve_for_context` without access
  control (A2b adds a classification filter) and without the lexical leg.
- A3: every tool the openCG MCP server lists, names mapped `opencg/x` <-> `opencg__x`.
- A4 onward: A3 against a later stack, labelled (e.g. `A4-rerank`).
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from opencg_bench.agent import ToolOutcome, Tools
from opencg_bench.dataset import Dataset, Doc, Question
from opencg_bench.identities import READER
from opencg_bench.providers import ToolSpec

RETRIEVAL_TOOL_NAMES = ("search_knowledge", "opencg__retrieve_for_context")


BASE_ARMS = ("A0", "A1", "A2", "A2b", "A3")
_LATER_ARM = re.compile(r"^A(?:[4-9]|[1-9]\d+)(?:-[A-Za-z0-9_.-]+)?$")


def is_valid_arm(arm: str) -> bool:
    """A0, A1, A2, A2b, A3, or A4 onward with an optional label (A4, A5-rerank, A12-x)."""
    return arm in BASE_ARMS or bool(_LATER_ARM.match(arm))


def base_arm(arm: str) -> str:
    """A4 onward is A3 against a later stack; anything unknown is refused."""
    if arm in BASE_ARMS:
        return arm
    if _LATER_ARM.match(arm):
        return "A3"
    raise ValueError(f"unknown arm {arm!r}: use A0, A1, A2, A2b, A3, or A4 onward (A4-<label>)")


# --- A1 -------------------------------------------------------------------------------

CLASS_ORDER = {"public": 0, "internal": 1, "confidential": 2}


def _cls_key(classification: str) -> int:
    return CLASS_ORDER[classification.split(":", 1)[0]]


def readable(doc: Doc, identity_division: str | None) -> bool:
    if not doc.confidential:
        return True
    return identity_division is not None and doc.classification == (
        f"confidential:{identity_division}"
    )


def question_divisions(ds: Dataset, q: Question) -> list[str]:
    if q.a1_divisions:
        return sorted(set(q.a1_divisions))
    ids = list(q.needed_docs) + ([q.near_doc] if q.near_doc else [])
    return sorted({ds.docs[d].division for d in ids if d in ds.docs})


@dataclass
class A1Context:
    text: str
    included: list[str]
    tokens: int
    empty_groups: list[str]
    answer_doc_in: bool | None
    support_docs_in: bool | None
    divisions: list[str]
    window: int
    skipped: int = 0

    def record(self) -> dict:
        return {
            "included": self.included,
            "tokens_estimated": self.tokens,
            "empty_groups": self.empty_groups,
            "answer_doc_in": self.answer_doc_in,
            "support_docs_in": self.support_docs_in,
            "divisions": self.divisions,
            "window": self.window,
            "skipped": self.skipped,
        }


def estimate_doc_tokens(text: str, chars_per_token: float) -> int:
    return math.ceil(len(text) / chars_per_token) + 16  # header and separator


def build_a1_context(
    ds: Dataset,
    q: Question,
    identity_division: str | None,
    window: int,
    reserve: int,
    chars_per_token: float = 3.5,
    read: Callable[[Doc], str] = lambda d: d.path.read_text(encoding="utf-8"),
    include_packs: bool = True,
) -> A1Context:
    """The documents for A1, interleaved round-robin across (division, classification)
    groups in a fixed order, added while they fit (skip and continue), D3. Each group's
    smallest document goes in first, so a group is left empty only when one document from
    every group can't fit; the context keeps the round-robin order.

    `include_packs` follows the live pack state: on a corpus-only stack the packs aren't
    in the index, so A1 mustn't see them either (one document universe, D2)."""
    divisions = question_divisions(ds, q)
    candidates = [
        d
        for d in list(ds.docs.values()) + (ds.pack_docs if include_packs else [])
        if d.division in divisions and readable(d, identity_division)
    ]
    groups: dict[tuple[str, int], list[Doc]] = {}
    for d in candidates:
        groups.setdefault((d.division, _cls_key(d.classification)), []).append(d)
    order = sorted(groups)
    for key in order:
        groups[key].sort(key=lambda d: (d.origin, d.id))
    interleaved: list[Doc] = []
    for i in range(max((len(g) for g in groups.values()), default=0)):
        interleaved += [groups[k][i] for k in order if i < len(groups[k])]

    budget = max(0, window - reserve)
    bodies = [read(d) for d in interleaved]
    costs = [estimate_doc_tokens(b, chars_per_token) for b in bodies]
    used = 0
    chosen: set[int] = set()

    def add(i: int) -> bool:
        nonlocal used
        if i in chosen or used + costs[i] > budget:
            return False
        used += costs[i]
        chosen.add(i)
        return True

    by_group: dict[tuple[str, int], list[int]] = {}
    for i, d in enumerate(interleaved):
        by_group.setdefault((d.division, _cls_key(d.classification)), []).append(i)
    for key in order:  # one document per group first: the smallest, ties in group order
        add(min(by_group[key], key=lambda i: costs[i]))
    for i in range(len(interleaved)):
        add(i)
    parts, included = [], []
    filled: set[tuple[str, int]] = set()
    for i in sorted(chosen):
        d = interleaved[i]
        parts.append(f"Document ID: {d.id}\nTitle: {d.title}\n\n{bodies[i]}")
        # pack documents are tagged so they never collide with a corpus ID (D8)
        included.append(d.id if d.origin == "corpus" else f"pack:{d.id}")
        filled.add((d.division, _cls_key(d.classification)))
    skipped = len(interleaved) - len(chosen)
    names = {0: "public", 1: "internal", 2: "confidential"}
    empty = [f"{div}/{names[c]}" for div, c in order if (div, c) not in filled]
    inc = set(included)
    return A1Context(
        text="\n\n---\n\n".join(parts),
        included=included,
        tokens=used,
        empty_groups=empty,
        answer_doc_in=(q.answer_doc in inc) if q.answer_doc else None,
        support_docs_in=all(s in inc for s in q.support_docs) if q.support_docs else None,
        divisions=divisions,
        window=window,
        skipped=skipped,
    )


# --- A2 / A2b -------------------------------------------------------------------------

# `retrieve_for_context`'s input schema in the openCG build this commit sits on
# (services/mcp-server/src/tools.ts). It is only the offline default: a run reads the live
# server's schema from `tools/list` at start and gives A2 that one (D3), because later
# builds change it (a closed `filters` object, for one).
RETRIEVAL_INPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {"type": "string", "description": "Natural language query."},
        "top_k": {"type": "integer", "minimum": 1, "maximum": 200, "default": 20},
        "token_budget": {"type": "integer", "minimum": 100, "default": 4000},
        "filters": {"type": "object", "additionalProperties": True},
    },
    "required": ["query"],
    "additionalProperties": False,
}

SEARCH_DESCRIPTION = (
    "Retrieve context fragments from the knowledge catalogue for a natural language query. "
    "Returns ordered fragments fitting a token budget."
)
SEARCH_KNOWLEDGE = ToolSpec("search_knowledge", SEARCH_DESCRIPTION, RETRIEVAL_INPUT_SCHEMA)


def search_knowledge_spec(input_schema: dict | None = None) -> ToolSpec:
    """A2's tool: the live `retrieve_for_context` input schema, word for word. The
    description is A2's own, since A2 returns no correlation ID or usage."""
    return ToolSpec(
        SEARCH_KNOWLEDGE.name, SEARCH_DESCRIPTION, input_schema or RETRIEVAL_INPUT_SCHEMA
    )


def filter_keys(input_schema: dict | None) -> tuple[str, ...] | None:
    """The `filters` keys a closed schema declares, which openCG validates and applies; None
    for an open `filters` object, which openCG ignores (D3)."""
    props = (input_schema or {}).get("properties") or {}
    filters = props.get("filters")
    if not isinstance(filters, dict) or filters.get("additionalProperties", True) is not False:
        return None
    return tuple(sorted((filters.get("properties") or {}).keys()))


def parse_filters(raw: object, keys: tuple[str, ...]) -> dict[str, list[str]] | str:
    """openCG's validation of a closed `filters` object (its tool and /retrieve): each
    declared key takes a non-empty string or a non-empty list of them. Returns the filters
    as lists, or the error message openCG gives."""
    if not isinstance(raw, dict):
        return "filters must be an object"
    out: dict[str, list[str]] = {}
    for key, value in raw.items():
        if key not in keys:
            return f'unknown filter "{key}"; supported filters: {", ".join(keys)}'
        values = [value] if isinstance(value, str) else value
        if (
            not isinstance(values, list)
            or not values
            or not all(isinstance(v, str) and v for v in values)
        ):
            return f'filter "{key}" must be a non-empty string or a non-empty list of strings'
        out[key] = values
    return out


@dataclass
class Hit:
    entity_id: str
    score: float
    payload: dict


Embed = Callable[[str], Awaitable[tuple[list[float], int]]]
Search = Callable[[list[float], int, list[str] | None], Awaitable[list[Hit]]]
Live = Callable[[list[str]], Awaitable[set[str]]]

OVERFETCH_CAP = 200  # stages/hybrid_retrieval.py


def retrieval_out_of_bounds(args: dict) -> bool:
    """Arguments outside retrieve_for_context's declared bounds (top_k 1-200, token_budget
    at least 100), judged on the raw values the model sent; absent means in bounds."""

    def raw(key: str):
        value = args.get(key)
        if isinstance(value, str) and re.fullmatch(r"-?\d+", value.strip()):
            return int(value)
        if isinstance(value, float) and value.is_integer():
            return int(value)
        return value

    top_k, budget = raw("top_k"), raw("token_budget")
    if "top_k" in args and isinstance(top_k, int) and not isinstance(top_k, bool):
        if not 1 <= top_k <= 200:
            return True
    if "token_budget" in args and isinstance(budget, int) and not isinstance(budget, bool):
        if budget < 100:
            return True
    return False


def overfetch_limit(top_k: int) -> int:
    return min(2 * top_k, max(top_k, OVERFETCH_CAP))


def estimate_tokens(text: str, tokens_per_char: float) -> int:
    """openCG's estimate (services/pipeline/.../util.py)."""
    if not text:
        return 0
    return max(1, math.ceil(len(text) * tokens_per_char))


@dataclass
class DenseSearch:
    """`search_knowledge`: openCG's retrieval surface, dense only, no access control."""

    embed: Embed
    search: Search
    live: Live
    tokens_per_char: float
    allowed_classes: list[str] | None = None  # A2b's filter; None for A2
    default_top_k: int = 20  # opencg.yaml retrieval.default_top_k
    default_token_budget: int = 4000  # opencg.yaml retrieval.default_token_budget
    out_of_bounds: int = field(default=0)
    # From the live schema (filter_keys): None ignores `filters`, as an open schema's
    # openCG does; a tuple validates them and narrows the search, as a closed one's does.
    filter_keys: tuple[str, ...] | None = None

    @staticmethod
    def _int_arg(args: dict, key: str, default: int) -> int | str:
        """openCG's handling: absent or 0 takes the default (`req.top_k or default`); null or
        a non-integer is rejected by its request model. Returns the value or an error."""
        if key not in args:
            return default
        value = args[key]
        if isinstance(value, str) and re.fullmatch(r"-?\d+", value.strip()):
            value = int(value)  # the request model coerces numeric strings
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        if value is None or isinstance(value, bool) or not isinstance(value, int):
            return f"{key} must be an integer"
        return value or default

    async def run(self, args: dict) -> ToolOutcome:
        query = args.get("query")
        if not isinstance(query, str) or not query.strip():
            # openCG's tool rejects this the same way (ToolValidationError).
            body = {
                "code": "invalid_arguments",
                "message": "query is required and must be a non-empty string",
            }
            return ToolOutcome(json.dumps(body), True, {"fragments": []})
        filters: dict[str, list[str]] = {}
        if self.filter_keys is not None and "filters" in args:
            parsed = parse_filters(args["filters"], self.filter_keys)
            if isinstance(parsed, str):  # openCG's tool refuses it before retrieving
                body = {"code": "invalid_arguments", "message": parsed}
                return ToolOutcome(json.dumps(body), True, {"fragments": []})
            filters = parsed
        top_k = self._int_arg(args, "top_k", self.default_top_k)
        budget = self._int_arg(args, "token_budget", self.default_token_budget)
        for problem in (top_k, budget):
            if isinstance(problem, str):
                body = {"code": "invalid_arguments", "message": problem}
                return ToolOutcome(json.dumps(body), True, {"fragments": []})
        # Bounds are judged on the arguments as the model sent them, before 0 becomes the
        # default (D3), and counted the same way for A3 (retrieval_out_of_bounds).
        oob = retrieval_out_of_bounds(args)
        if oob:
            self.out_of_bounds += 1
        if top_k < 0:
            # openCG passes a negative top_k on to Qdrant, which refuses it; the MCP tool
            # then returns an error. Mirror the error, not the crash.
            body = {"code": "pipeline_error", "message": "top_k must not be negative"}
            return ToolOutcome(json.dumps(body), True, {"fragments": [], "out_of_bounds": True})
        vector, embed_tokens = await self.embed(query)
        try:
            extra = {"filters": filters} if filters else {}
            hits = await self.search(vector, overfetch_limit(top_k), self.allowed_classes, **extra)
        except Exception as exc:  # Qdrant refusing the query is a tool error, as in openCG
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if isinstance(status, int) and 400 <= status < 500:
                body = {"code": "pipeline_error", "message": f"vector search refused: {status}"}
                return ToolOutcome(json.dumps(body), True, {"fragments": [], "out_of_bounds": oob})
            raise
        live = await self.live([h.entity_id for h in hits])
        kept = [h for h in hits if h.entity_id in live][:top_k]
        fragments, used = [], 0
        for h in kept:
            text = str(h.payload.get("text", ""))
            tokens = estimate_tokens(text, self.tokens_per_char)
            if used + tokens > budget:
                continue  # skip and continue, as openCG's assembler does
            used += tokens
            fragments.append(
                {
                    "entity_id": h.entity_id,
                    "source": h.payload.get("source", "unknown"),
                    "source_uri": h.payload.get("source_uri", ""),
                    "title": h.payload.get("title"),
                    "text": text,
                    "score": h.score,
                    "tokens": tokens,
                    "classification": h.payload.get("classification", "internal"),
                }
            )
        record = {
            "fragments": [
                {"source_uri": f["source_uri"], "classification": f["classification"]}
                for f in fragments
            ],
            "retrieval_tokens": embed_tokens,
            "out_of_bounds": oob,
            "args": {
                "top_k": top_k,
                "token_budget": budget,
                **({"filters": filters} if filters else {}),
            },
        }
        return ToolOutcome(json.dumps({"fragments": fragments}, indent=2), False, record)


def dense_tools(search: DenseSearch, input_schema: dict | None = None) -> Tools:
    """A2's tools. With the live server's schema, A2 offers it and treats `filters` the
    way that build does."""
    spec = search_knowledge_spec(input_schema)
    if input_schema is not None:
        search.filter_keys = filter_keys(input_schema)

    async def call(name: str, args: dict) -> ToolOutcome:
        if name != spec.name:
            return ToolOutcome(json.dumps({"code": "unknown_tool", "message": name}), True)
        return await search.run(args)

    return Tools([spec], call)


def a2b_classes(identity_division: str | None) -> list[str]:
    out = ["public", "internal"]
    if identity_division:
        out.append(f"confidential:{identity_division}")
    return out


def identity_division(identity: str, accounts: dict[str, str]) -> str | None:
    if identity == READER:
        return None
    return next((d for d, a in accounts.items() if a == identity), None)


# --- A3 -------------------------------------------------------------------------------


class ToolNameCollision(RuntimeError):
    pass


def to_provider_name(mcp_name: str) -> str:
    return mcp_name.replace("/", "__")


def map_tool_names(mcp_names: list[str]) -> dict[str, str]:
    """Provider name -> MCP name, reversible; a collision is an error at start."""
    out: dict[str, str] = {}
    for name in mcp_names:
        provider = to_provider_name(name)
        if provider in out and out[provider] != name:
            raise ToolNameCollision(f"{name} and {out[provider]} both map to {provider}")
        out[provider] = name
    return out


def parse_retrieval_result(text: str) -> dict:
    """Fragments and correlation ID from `retrieve_for_context`'s JSON result."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {"fragments": []}
    frags = data.get("fragments") or []
    return {
        "correlation_id": data.get("correlation_id"),
        "fragments": [
            {"source_uri": f.get("source_uri", ""), "classification": f.get("classification", "")}
            for f in frags
            if isinstance(f, dict)
        ],
    }


# (text, is_error) or (text, is_error, _meta): later openCG builds put retrieval usage in
# the result's `_meta` ("opencg/usage"), not in the text the model sees.
McpCall = Callable[[str, dict], Awaitable[tuple]]
ResolveCandidates = Callable[[str], Awaitable[list[str]]]


class ToolUnavailable(Exception):
    """An MCP tool error that is an outage, not an answer: the conversation is missing
    (a server error, retried once under RETRY_MISSING), never a refusal the model chose."""

    status_code = 503  # read by agent.transient_reason


# Node's own socket errors, and Undici's (the MCP server's fetch), whose messages carry
# no errno: "other side closed", "Headers Timeout Error", "UND_ERR_SOCKET" and the like.
_OUTAGE_MESSAGE = re.compile(
    r"^pipeline 5\d\d\b|ECONNREFUSED|ECONNRESET|ETIMEDOUT|socket hang up|fetch failed"
    r"|other side closed|(?:Headers|Body|Connect) Timeout Error|\bUND_ERR_\w+",
    re.I,
)


def tool_outage(text: str) -> str | None:
    """Why an MCP tool error is an outage, or None for an ordinary tool error the model
    may act on. Only positive evidence counts: the policy engine down
    (`policy_unavailable`, 503), the harness's own credential refused
    (`unauthenticated`), or a generic `error` from a pipeline 5xx or a lost connection.
    A rejected request ("pipeline 4xx"), `forbidden` and the tools' own codes are
    answers to the call."""
    try:
        body = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(body, dict):
        return None
    code, message = body.get("code"), str(body.get("message") or "")
    if code in ("policy_unavailable", "unauthenticated"):
        return code
    if code == "error" and _OUTAGE_MESSAGE.search(message):
        return f"error: {message[:120]}"
    return None


def mcp_tools(
    listed: list[dict], call_tool: McpCall, resolve_candidates: ResolveCandidates | None
) -> Tools:
    """A3's tools: the MCP server's list passed through, names mapped for the provider.

    `listed` items have `name`, `description` and `inputSchema` as the server sends them.
    After each `retrieve_for_context` call the audit row's candidates are resolved to
    source URIs at run time and stored with the call (D8).
    """
    names = map_tool_names([t["name"] for t in listed])
    specs = [
        ToolSpec(
            to_provider_name(t["name"]), t.get("description") or "", t.get("inputSchema") or {}
        )
        for t in listed
    ]

    async def call(name: str, args: dict) -> ToolOutcome:
        mcp_name = names.get(name)
        if mcp_name is None:
            return ToolOutcome(json.dumps({"code": "unknown_tool", "message": name}), True)
        text, is_error, *rest = await call_tool(mcp_name, args)
        if is_error and (outage := tool_outage(text)):
            raise ToolUnavailable(f"{mcp_name}: {outage}")
        meta = rest[0] if rest and isinstance(rest[0], dict) else {}
        record: dict = {"mcp_name": mcp_name}
        if isinstance(meta.get("opencg/usage"), dict):
            record["usage"] = meta["opencg/usage"]  # read for retrieval tokens (D9)
        if mcp_name.endswith("retrieve_for_context"):
            record["out_of_bounds"] = retrieval_out_of_bounds(args)
        if mcp_name.endswith("retrieve_for_context") and not is_error:
            parsed = parse_retrieval_result(text)
            record.update(parsed)
            cid = parsed.get("correlation_id")
            if cid and resolve_candidates is not None:
                record["candidate_uris"] = await resolve_candidates(cid)
        return ToolOutcome(text, is_error, record)

    return Tools(specs, call)
