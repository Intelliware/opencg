"""Fragment labels, the tool-result text the model reads, and citation parsing (design D5)."""

from __future__ import annotations

import re

from opencg_shared import ContextFragment
from opencg_shared.types import SandboxAnswerEvent, SandboxCitation, SandboxFragment

from opencg_pipeline.sandbox.prompt import is_abstention

_CITATION = re.compile(r"\[\s*(F\d+)\s*\]")
# Inside a bracket the model may list several labels: [F1, F3].
_GROUP = re.compile(r"\[\s*(F\d+(?:\s*[,;]\s*F\d+)*)\s*\]")


class FragmentLabels:
    """Labels F1, F2... in the order the model first receives each fragment.

    A fragment that a later tool call returns again keeps its first label.
    """

    def __init__(self) -> None:
        self._by_entity: dict[str, SandboxFragment] = {}
        self._order: list[SandboxFragment] = []

    def label(self, fragments: list[ContextFragment]) -> list[SandboxFragment]:
        out: list[SandboxFragment] = []
        for frag in fragments:
            existing = self._by_entity.get(frag.entity_id)
            if existing is None:
                existing = SandboxFragment(**frag.model_dump(), label=f"F{len(self._order) + 1}")
                self._by_entity[frag.entity_id] = existing
                self._order.append(existing)
            out.append(existing)
        return out

    @property
    def all(self) -> list[SandboxFragment]:
        return list(self._order)

    def get(self, label: str) -> SandboxFragment | None:
        index = int(label[1:]) - 1 if label[1:].isdigit() else -1
        return self._order[index] if 0 <= index < len(self._order) else None


def render_fragments(fragments: list[SandboxFragment]) -> str:
    """The retrieval result as the model sees it: label, title, source URI and text."""
    if not fragments:
        return "No fragments matched this query."
    parts = []
    for frag in fragments:
        title = frag.title or frag.source_uri
        parts.append(f"[{frag.label}] {title}\nSource: {frag.source_uri}\n{frag.text.strip()}")
    return "\n\n".join(parts)


def cited_labels(answer: str) -> list[str]:
    """Every distinct `Fn` cited in the answer, in order of first citation."""
    seen: list[str] = []
    for group in _GROUP.findall(answer):
        for label in re.findall(r"F\d+", group):
            if label not in seen:
                seen.append(label)
    return seen


def build_answer(answer: str, labels: FragmentLabels) -> SandboxAnswerEvent:
    citations: list[SandboxCitation] = []
    unknown: list[str] = []
    for label in cited_labels(answer):
        frag = labels.get(label)
        if frag is None:
            unknown.append(label)
        else:
            citations.append(
                SandboxCitation(
                    label=label,
                    entity_id=frag.entity_id,
                    title=frag.title,
                    source_uri=frag.source_uri,
                )
            )
    cited = {c.label for c in citations}
    return SandboxAnswerEvent(
        text=answer,
        citations=citations,
        unknown_citations=unknown,
        unused=[f.label for f in labels.all if f.label not in cited],
        abstained=is_abstention(answer),
    )
