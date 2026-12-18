"""The caller's connected view of stored communities (add-graph-communities, D5 to D7).

A route loads the stored communities it touches (`load`), puts their members,
confirmed intra-community edges and summary sources into its one entitlement
decision (`decision_inputs`), then builds what this caller may see
(`build_views`):

- Members whose concept is not `confirmed` now are dropped first.
- Each stored community's visible members, joined by its visible confirmed
  edges, split into connected components; a component of at least two
  concepts is a *view community*. A visible member left alone has none, and a
  hidden concept or edge never joins two pieces.
- A view community's ID is `uuid5` over the stored ID and its sorted visible
  member IDs; stored IDs are never returned.
- Its label is the projected names of up to three members with the highest
  degree inside it, ties broken by name.
- A summary is shown only when summaries are enabled, the view is one view
  community holding every stored member, the loaded source rows number
  `source_count`, and every source is entitled and at its recorded revision.

With `graph.communities.enabled` false, `current_run` is None, so every read
behaves as if no run exists.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from fastapi import Request

from opencg_pipeline import security
from opencg_pipeline.graph.entitlement import GraphView

COMMUNITY_VIEW_NAMESPACE = uuid.UUID("5b0f6a3e-2c1d-4e8f-9a7b-3d6c1e0f4a82")


@dataclass
class ViewCommunity:
    id: str
    label: str
    member_ids: list[str]
    nodes: list[dict[str, Any]] = field(default_factory=list)
    edges: list[dict[str, Any]] = field(default_factory=list)
    summary: str | None = None

    @property
    def size(self) -> int:
        return len(self.member_ids)

    def ref(self) -> dict[str, Any]:
        return {"id": self.id, "label": self.label, "size": self.size}

    def item(self) -> dict[str, Any]:
        return {**self.ref(), "member_ids": list(self.member_ids), "summary": self.summary}


def _cfg(request: Request) -> Any:
    return request.app.state.cfg.graph.communities


async def current_run(request: Request) -> dict[str, Any] | None:
    """The current successful run, or None when communities are disabled or none ran."""
    if not _cfg(request).enabled:
        return None
    return await request.app.state.graph.current_community_run(tenant=security.tenant_of(request))


async def communities_of(
    request: Request, run: Mapping[str, Any] | None, concept_ids: Iterable[str]
) -> dict[str, str]:
    if run is None:
        return {}
    return await request.app.state.graph.communities_of_concepts(
        tenant=security.tenant_of(request),
        run_id=str(run["run_id"]),
        concept_ids=list(dict.fromkeys(str(c) for c in concept_ids)),
    )


async def load(
    request: Request,
    run: Mapping[str, Any] | None,
    community_ids: Iterable[str],
    *,
    summaries: bool = True,
) -> dict[str, dict[str, Any]]:
    """Stored communities; `summaries=False` for callers that never show a summary."""
    ids = list(dict.fromkeys(str(c) for c in community_ids))
    if run is None or not ids:
        return {}
    return await request.app.state.graph.load_communities(
        tenant=security.tenant_of(request),
        run_id=str(run["run_id"]),
        community_ids=ids,
        summaries=summaries and _cfg(request).summaries.enabled,
    )


def decision_inputs(stored: Mapping[str, Mapping[str, Any]]) -> dict[str, list[Any]]:
    """`entitle_graph` keyword arguments covering every loaded community row."""
    concept_ids: list[str] = []
    edges: list[Mapping[str, Any]] = []
    entity_ids: list[str] = []
    for community in stored.values():
        concept_ids.extend(str(m["concept_id"]) for m in community["members"])
        edges.extend(community["edges"])
        summary = community.get("summary")
        if summary:
            entity_ids.extend(str(s["entity_id"]) for s in summary["sources"])
    return {
        "concept_ids": list(dict.fromkeys(concept_ids)),
        "edges": edges,
        "entity_ids": list(dict.fromkeys(entity_ids)),
    }


def _view_id(stored_id: str, member_ids: list[str]) -> str:
    return str(uuid.uuid5(COMMUNITY_VIEW_NAMESPACE, f"{stored_id}|{','.join(member_ids)}"))


def _components(nodes: Iterable[str], links: Iterable[tuple[str, str]]) -> list[list[str]]:
    parent = {n: n for n in nodes}

    def find(n: str) -> str:
        while parent[n] != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n

    for a, b in links:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    groups: dict[str, list[str]] = {}
    for n in parent:
        groups.setdefault(find(n), []).append(n)
    return [sorted(g) for g in groups.values()]


def _summary_visible(
    view: GraphView,
    community: Mapping[str, Any],
    components: list[list[str]],
) -> bool:
    summary = community.get("summary")
    if not summary:
        return False
    stored_members = {str(m["concept_id"]) for m in community["members"]}
    # Every stored member still present (a deleted concept cascades its row away)
    # and every one in the caller's single view community.
    if len(stored_members) != community["size"]:
        return False
    if len(components) != 1 or set(components[0]) != stored_members:
        return False
    sources = summary["sources"]
    count = summary["source_count"]
    if count <= 0 or len({str(s["entity_id"]) for s in sources}) != count or len(sources) != count:
        return False
    return all(
        view.entity_allowed(str(s["entity_id"]))
        and view.entity_revision(str(s["entity_id"]))
        == (s["entity_content_hash"], s["entity_classification"] or "")
        for s in sources
    )


def build_views(
    view: GraphView, stored: Mapping[str, Mapping[str, Any]]
) -> dict[str, list[ViewCommunity]]:
    """The caller's view communities, by stored community ID (never returned)."""
    out: dict[str, list[ViewCommunity]] = {}
    for stored_id, community in stored.items():
        rows = {
            str(m["concept_id"]): m for m in community["members"] if m.get("state") == "confirmed"
        }
        projected = {
            cid: p for cid, row in rows.items() if (p := view.project_concept(row)) is not None
        }
        edges = [
            p
            for e in community["edges"]
            if e.get("state") == "confirmed"
            and str(e["from_concept_id"]) in projected
            and str(e["to_concept_id"]) in projected
            and (p := view.project_edge(e)) is not None
        ]
        neighbours: dict[str, set[str]] = {cid: set() for cid in projected}
        for e in edges:
            a, b = str(e["from_concept_id"]), str(e["to_concept_id"])
            if a != b:
                neighbours[a].add(b)
                neighbours[b].add(a)
        components = [
            c
            for c in _components(
                projected, ((str(e["from_concept_id"]), str(e["to_concept_id"])) for e in edges)
            )
            if len(c) >= 2
        ]
        summary = (
            community["summary"]["summary"]
            if _summary_visible(view, community, components)
            else None
        )
        views = []
        for members in components:
            inside = set(members)
            ranked = sorted(
                members,
                key=lambda cid: (-len(neighbours[cid] & inside), projected[cid]["name"], cid),
            )
            views.append(
                ViewCommunity(
                    id=_view_id(stored_id, members),
                    label=" · ".join(projected[cid]["name"] for cid in ranked[:3]),
                    member_ids=members,
                    nodes=[projected[cid] for cid in members],
                    edges=[
                        e
                        for e in edges
                        if str(e["from_concept_id"]) in inside and str(e["to_concept_id"]) in inside
                    ],
                    summary=summary,
                )
            )
        out[stored_id] = views
    return out


def by_concept(views: Mapping[str, list[ViewCommunity]]) -> dict[str, ViewCommunity]:
    return {cid: vc for vcs in views.values() for vc in vcs for cid in vc.member_ids}
