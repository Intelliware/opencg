"""Stage 5b: compression (add-rerank-and-compression, design D7).

Fits the token budget by dropping whole fragments first, on candidates in
final order:

1. drop a fragment whose text duplicates a higher-ranked one's (`duplicate`);
2. keep whole fragments while they fit, dropping the rest whole (`budget_exhausted`);
3. only when no whole fragment fits, trim the top-ranked one at a boundary and
   mark it with ` […]`.

The assemble stage still runs afterwards and still enforces the budget.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from opencg_pipeline.stages.hybrid_retrieval import Candidate
from opencg_pipeline.util import estimate_tokens

MARKER = " […]"
_SENTENCE_ENDS = (". ", "? ", "! ")


@dataclass
class CompressOutcome:
    kept: list[Candidate]  # whole fragments, or one truncated copy
    decisions: list[dict]  # drops: `duplicate` and `budget_exhausted`
    truncated: dict[str, int]  # entity_id -> original_tokens, for the one truncated fragment
    context_tokens_in: int
    context_tokens_out: int
    duplicates: int
    dropped: int

    def span_attributes(self) -> dict[str, int]:
        return {
            "context_tokens_in": self.context_tokens_in,
            "context_tokens_out": self.context_tokens_out,
            "duplicates": self.duplicates,
            "dropped": self.dropped,
            "truncated": len(self.truncated),
        }


def _normalised(text: str) -> str:
    return " ".join(text.casefold().split())


def _boundary_cut(window: str) -> int:
    """Where to cut `window`: the last paragraph break, else line break, else sentence
    end, each only when it keeps at least half of the window; otherwise its end."""
    half = len(window) / 2
    candidates = (
        [window.rfind("\n\n")],
        [window.rfind("\n")],
        [window.rfind(end) + 1 for end in _SENTENCE_ENDS if window.rfind(end) >= 0],
    )
    for positions in candidates:
        cut = max(positions, default=-1)
        if cut >= half:
            return cut
    return len(window)


def truncate(text: str, token_budget: int, tokens_per_char: float) -> str | None:
    """The longest boundary-cut head of `text` that fits with the marker, or None."""
    if token_budget <= 0:
        return None
    limit = len(text) + len(MARKER) if tokens_per_char <= 0 else int(token_budget / tokens_per_char)
    while limit > 0 and math.ceil(limit * tokens_per_char) > token_budget:
        limit -= 1  # guard against float rounding in the division above
    allowed = min(limit - len(MARKER), len(text))
    if allowed < 1:
        return None
    window = text[:allowed]
    head = window[: _boundary_cut(window)].rstrip()
    if not head:
        head = window
    return head + MARKER


def run(
    *, candidates: list[Candidate], token_budget: int, tokens_per_char: float
) -> CompressOutcome:
    """Compress `candidates` (in final order) to fit `token_budget`."""

    def tokens(text: str) -> int:
        return estimate_tokens(text, tokens_per_char=tokens_per_char)

    decisions: list[dict] = []
    seen: set[str] = set()
    unique: list[Candidate] = []
    for c in candidates:
        key = _normalised(c.text)
        if key in seen:
            decisions.append({"entity_id": c.entity_id, "decision": "drop", "reason": "duplicate"})
            continue
        seen.add(key)
        unique.append(c)

    kept: list[Candidate] = []
    over: list[Candidate] = []
    used = 0
    for c in unique:
        t = tokens(c.text)
        if used + t <= token_budget:
            kept.append(c)
            used += t
        else:
            over.append(c)

    truncated: dict[str, int] = {}
    if not kept and over:
        top = over[0]
        head = truncate(top.text, token_budget, tokens_per_char)
        if head is not None:
            kept = [replace(top, text=head)]
            truncated[top.entity_id] = tokens(top.text)
            over = over[1:]

    decisions.extend(
        {"entity_id": c.entity_id, "decision": "drop", "reason": "budget_exhausted"} for c in over
    )
    return CompressOutcome(
        kept=kept,
        decisions=decisions,
        truncated=truncated,
        context_tokens_in=sum(tokens(c.text) for c in candidates),
        context_tokens_out=sum(tokens(c.text) for c in kept),
        duplicates=len(candidates) - len(unique),
        dropped=len(over),
    )
