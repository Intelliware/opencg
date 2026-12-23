"""Audit replay: reconstruct, rerun, divergence diff and replayer withholding (add-audit-replay).

- `reconstruct(row, texts_by_sha)` verifies a recorded retrieval purely from
  Postgres (`audit_log` + `context_text`) without calling any model or Qdrant.
- `rerun(state, row, correlation_id=...)` calls `retrieve_core`
  as the recorded identity (under stage `audit_replay`, writing no `audit_log`
  row) and computes a structured divergence report.
- `withhold_fragments(...)` gates fragment text, title and source URI against
  the replayer's current entitlement. Reconstruction also checks historical
  provenance before returning content. Withholding preserves outcomes and diffs.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from opencg_shared.auth import AuthenticatedIdentity
from opencg_shared.types import IdentityContext

from opencg_pipeline.stages.hybrid_retrieval import InvalidFilters, parse_filters
from opencg_pipeline.util import hash_context, sha256_text


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


@dataclass(frozen=True)
class ReplayResult:
    mode: str
    outcome: str
    recorded_context_hash: str
    recomputed_context_hash: str | None
    fragments: list[dict[str, Any]]
    diff: dict[str, Any] | None
    summary: dict[str, Any]


def reconstruct(
    row: dict[str, Any],
    texts_by_sha: dict[str, str],
) -> ReplayResult:
    """Rebuild returned fragments from stored `context_text` and verify `final_context_hash`."""
    recorded_hash = str(row.get("final_context_hash") or "")
    snapshot_id = row.get("vector_snapshot_id")
    decisions = row.get("candidate_decisions") or []
    final_ids = list(row.get("final_entity_ids") or [])

    if not isinstance(snapshot_id, str) or not snapshot_id.startswith("rs1:"):
        return ReplayResult(
            mode="reconstruct",
            outcome="unverifiable",
            recorded_context_hash=recorded_hash,
            recomputed_context_hash=None,
            fragments=[],
            diff=None,
            summary={"reason": "missing_snapshot_id"},
        )

    if any(not isinstance(d, dict) or not _is_number(d.get("score")) for d in decisions):
        return ReplayResult(
            mode="reconstruct",
            outcome="unverifiable",
            recorded_context_hash=recorded_hash,
            recomputed_context_hash=None,
            fragments=[],
            diff=None,
            summary={"reason": "missing_decision_scores"},
        )

    include_by_id = {
        d["entity_id"]: d
        for d in decisions
        if isinstance(d, dict) and d.get("decision") == "include" and "entity_id" in d
    }

    full_fragments: list[dict[str, Any]] = []
    missing_texts: list[str] = []
    for eid in final_ids:
        dec = include_by_id.get(eid)
        sha = dec.get("text_sha256") if dec else None
        stored = texts_by_sha.get(sha) if isinstance(sha, str) else None
        if dec is None or not isinstance(sha, str) or not sha or stored is None:
            missing_texts.append(eid)
            full_fragments.append(
                {
                    "entity_id": eid,
                    "text_sha256": sha if isinstance(sha, str) else None,
                    "decision": "include",
                    "score": float(dec["score"]) if dec and _is_number(dec.get("score")) else None,
                    "text": None,
                }
            )
            continue
        full_fragments.append(
            {
                "entity_id": eid,
                "text_sha256": sha,
                "decision": "include",
                "score": float(dec["score"]),
                "text": stored,
            }
        )

    if missing_texts:
        return ReplayResult(
            mode="reconstruct",
            outcome="diverged",
            recorded_context_hash=recorded_hash,
            recomputed_context_hash=None,
            fragments=full_fragments,
            diff=None,
            summary={"reason": "missing_context_text", "missing_entity_ids": missing_texts},
        )

    recomputed_hash = hash_context(
        [
            {"entity_id": f["entity_id"], "score": f["score"], "text": f["text"]}
            for f in full_fragments
        ]
    )
    outcome = "verified" if recomputed_hash == recorded_hash else "diverged"
    summary: dict[str, Any] = {
        "fragment_count": len(full_fragments),
        "hash_match": outcome == "verified",
    }
    return ReplayResult(
        mode="reconstruct",
        outcome=outcome,
        recorded_context_hash=recorded_hash,
        recomputed_context_hash=recomputed_hash,
        fragments=full_fragments,
        diff=None,
        summary=summary,
    )


def compute_diff(
    row: dict[str, Any],
    core: Any,
    *,
    unknown_settings: list[str],
) -> tuple[str, dict[str, Any]]:
    """Compare a recorded audit row against a fresh `RetrievalCoreResult` (design D7)."""
    old_ids = list(row.get("candidate_ids") or [])
    new_ids = [c.entity_id for c in core.candidates]
    old_pos = {eid: i for i, eid in enumerate(old_ids)}
    new_pos = {eid: i for i, eid in enumerate(new_ids)}

    added = [eid for eid in new_ids if eid not in old_pos]
    removed = [eid for eid in old_ids if eid not in new_pos]
    moved = [
        {"entity_id": eid, "before": old_pos[eid], "after": new_pos[eid]}
        for eid in new_ids
        if eid in old_pos and old_pos[eid] != new_pos[eid]
    ]

    old_dec = {
        d["entity_id"]: d
        for d in (row.get("candidate_decisions") or [])
        if isinstance(d, dict) and "entity_id" in d
    }
    new_dec = {d["entity_id"]: d for d in core.decisions}

    decision_changes: list[dict[str, Any]] = []
    text_changes: list[dict[str, Any]] = []
    for eid in new_ids:
        if eid not in old_dec or eid not in new_dec:
            continue
        od = old_dec[eid]
        nd = new_dec[eid]
        if (od.get("decision"), od.get("reason")) != (nd.get("decision"), nd.get("reason")):
            decision_changes.append(
                {
                    "entity_id": eid,
                    "before_decision": od.get("decision"),
                    "before_reason": od.get("reason"),
                    "after_decision": nd.get("decision"),
                    "after_reason": nd.get("reason"),
                }
            )
        if od.get("decision") == "include" and nd.get("decision") == "include":
            old_sha = od.get("text_sha256")
            new_sha = nd.get("text_sha256")
            if isinstance(old_sha, str) and isinstance(new_sha, str) and old_sha != new_sha:
                text_changes.append(
                    {
                        "entity_id": eid,
                        "before_sha256": old_sha,
                        "after_sha256": new_sha,
                    }
                )

    old_rv = (
        row.get("retriever_versions") if isinstance(row.get("retriever_versions"), dict) else {}
    )
    new_rv = core.retriever_versions or {}
    settings_diff: dict[str, dict[str, Any]] = {}
    for key in sorted((set(old_rv) | set(new_rv)) - {"policy_revision"}):
        old_val = old_rv[key] if key in old_rv else "unknown"
        new_val = new_rv.get(key)
        if old_val != new_val:
            settings_diff[key] = {"recorded": old_val, "current": new_val}

    current_req = {
        "top_k": core.top_k,
        "token_budget": core.token_budget,
        "filters": core.filters,
    }
    for key in unknown_settings:
        settings_diff[key] = {"recorded": "unknown", "current": current_req[key]}

    policy_revisions = {
        "recorded": old_rv.get("policy_revision"),
        "current": new_rv.get("policy_revision"),
    }

    diff_body: dict[str, Any] = {
        "fingerprint": {
            "recorded": row.get("vector_snapshot_id"),
            "current": core.vector_snapshot_id,
        },
        "added": added,
        "removed": removed,
        "moved": moved,
        "decision_changes": decision_changes,
        "text_changes": text_changes,
        "settings": settings_diff,
        "policy_revisions": policy_revisions,
    }

    # Score changes alone do not count as divergence when order, decisions and texts match.
    diverged = bool(added or removed or moved or decision_changes or text_changes)
    return ("diverged" if diverged else "same"), diff_body


async def rerun(
    state: Any,
    row: dict[str, Any],
    *,
    correlation_id: str,
) -> ReplayResult:
    """Re-execute the recorded retrieval as the recorded identity without writing `audit_log`."""
    from opencg_pipeline.app import retrieve_core

    recorded_identity = IdentityContext(
        principal=row["principal"],
        roles=tuple(row.get("roles") or ()),
        tenant=row["tenant"],
    )
    recorded_auth_method = str(row.get("auth_method") or "none")

    intent_plan = row.get("intent_plan")
    req_settings = intent_plan.get("request") if isinstance(intent_plan, dict) else None
    unknown_settings: list[str] = []

    if isinstance(req_settings, dict) and "top_k" in req_settings:
        top_k = req_settings["top_k"]
    else:
        top_k = None
        unknown_settings.append("top_k")

    if isinstance(req_settings, dict) and "token_budget" in req_settings:
        token_budget = req_settings["token_budget"]
    else:
        token_budget = None
        unknown_settings.append("token_budget")

    if isinstance(req_settings, dict) and "filters" in req_settings:
        try:
            filters = parse_filters(req_settings["filters"])
        except InvalidFilters:
            filters = {}
            unknown_settings.append("filters")
    else:
        filters = {}
        unknown_settings.append("filters")

    core = await retrieve_core(
        state,
        ident=recorded_identity,
        auth_method=recorded_auth_method,
        correlation_id=correlation_id,
        tool=row["tool"],
        query=row["query"],
        top_k=top_k,
        token_budget=token_budget,
        filters=filters,
        include_superseded=bool(
            isinstance(req_settings, dict) and req_settings.get("include_superseded")
        ),
        stage="audit_replay",
    )

    outcome, diff_body = compute_diff(row, core, unknown_settings=unknown_settings)
    fragments = [
        {
            "entity_id": f.entity_id,
            "text_sha256": sha256_text(f.text),
            "decision": "include",
            "score": f.score,
            "text": f.text,
            "title": f.title,
            "source_uri": f.source_uri,
        }
        for f in core.fragments
    ]
    summary = {
        "added": len(diff_body["added"]),
        "removed": len(diff_body["removed"]),
        "moved": len(diff_body["moved"]),
        "decision_changes": len(diff_body["decision_changes"]),
        "text_changes": len(diff_body["text_changes"]),
        "unknown_settings": unknown_settings,
    }
    return ReplayResult(
        mode="rerun",
        outcome=outcome,
        recorded_context_hash=str(row.get("final_context_hash") or ""),
        recomputed_context_hash=core.context_hash,
        fragments=fragments,
        diff=diff_body,
        summary=summary,
    )


async def withhold_fragments(
    fragments: list[dict[str, Any]],
    *,
    catalog: Any,
    opa: Any,
    replayer: AuthenticatedIdentity,
    correlation_id: str,
    recorded_provenance: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Gate live fragments, or require both live and recorded provenance for historical text."""
    if not fragments:
        return []

    policy_fields = ("classification", "source", "source_uri")

    tenants: dict[str, str] = {}

    async def allowed(metadata: dict[str, dict[str, Any]]) -> set[str]:
        if not metadata:
            return set()
        result = await opa.entitle(
            identity=replayer.identity,
            auth_method=replayer.auth_method,
            request={"tool": "audit.replay", "correlation_id": correlation_id},
            candidates=[
                {
                    "entity_id": eid,
                    "tenant": tenants.get(eid, ""),
                    **{key: fields[key] for key in policy_fields},
                }
                for eid, fields in metadata.items()
            ],
        )
        return {
            eid for eid, decision in result.decisions.items() if decision.allow and eid in metadata
        }

    entity_ids = list(dict.fromkeys(f["entity_id"] for f in fragments))
    live_meta = await catalog.live_entities_for_entitlement(
        tenant=replayer.identity.tenant,
        entity_ids=entity_ids,
    )
    # The row's tenant (the lookup is scoped to the caller's) is what the policy checks.
    tenants.update({eid: str(m.get("tenant") or "") for eid, m in live_meta.items()})
    allowed_ids = await allowed(live_meta)
    historical: dict[str, dict[str, Any]] = {}
    if recorded_provenance is not None:
        for eid in entity_ids:
            fields = recorded_provenance.get(eid)
            if (
                eid in allowed_ids
                and isinstance(fields, dict)
                and all(isinstance(fields.get(key), str) for key in policy_fields)
            ):
                historical[eid] = fields
        allowed_ids = await allowed(historical)

    out: list[dict[str, Any]] = []
    for fragment in fragments:
        eid = fragment["entity_id"]
        visible = {
            "entity_id": eid,
            "text_sha256": fragment.get("text_sha256"),
            "decision": fragment["decision"],
            "text_withheld": eid not in allowed_ids,
        }
        if eid in allowed_ids:
            metadata = historical.get(eid, fragment)
            visible.update(
                score=fragment.get("score"),
                text=fragment.get("text"),
                title=metadata.get("title"),
                source_uri=metadata.get("source_uri"),
            )
        out.append(visible)
    return out
