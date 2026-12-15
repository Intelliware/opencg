"""Stage 5: entitlement (add-identity-and-opa, design D8).

One batched OPA call per retrieval decides every candidate. Denied candidates
are removed here, before the token budget, and recorded with the policy package
and revision for the audit row. `PolicyUnavailable` propagates: callers fail
closed.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from opencg_shared import IdentityContext
from opencg_shared.authz import EntitlementResult, OpaClient, PolicyUnavailable

from opencg_pipeline.stages.hybrid_retrieval import Candidate


@dataclass(frozen=True)
class EntitleOutcome:
    allowed: list[Candidate]  # at most top_k (the rerank pool when rerank is on), in fused order
    denied: list[dict]  # candidate_decisions entries for denied candidates
    result: EntitlementResult
    overflow: list[dict] = field(default_factory=list)  # allowed beyond top_k
    requested: int = 0  # candidates sent to OPA
    short: int = 0  # short_of (default top_k) minus allowed kept, floored at zero


async def run(
    *,
    opa: OpaClient,
    identity: IdentityContext,
    auth_method: str,
    tool: str,
    correlation_id: str,
    candidates: list[Candidate],
    top_k: int | None = None,
    short_of: int | None = None,
) -> EntitleOutcome:
    """Decide every candidate in one OPA call; keep the first `top_k` allowed.

    `top_k=None` keeps every allowed candidate (no backfill cut). `short_of` is the
    count `short` is measured against when it differs from `top_k`: with rerank on,
    this stage keeps the rerank pool, or every allowed candidate with backfill off,
    and the caller asked for `short_of`. Without it, `short` is 0 when `top_k` is None.
    """

    def short(kept: int) -> int:
        target = short_of if short_of is not None else top_k
        return max(0, target - kept) if target is not None else 0

    if not candidates:
        # Nothing to decide: no OPA call, so an empty search still answers while OPA is down.
        return EntitleOutcome(
            allowed=[],
            denied=[],
            result=EntitlementResult({}, "opencg.entitlement", ""),
            short=short(0),
        )
    result = await opa.entitle(
        identity=identity,
        auth_method=auth_method,
        request={"tool": tool, "correlation_id": correlation_id},
        candidates=[
            {
                "entity_id": c.entity_id,
                "classification": c.classification,
                "source": c.source,
                "source_uri": c.source_uri,
                "tenant": c.tenant,
            }
            for c in candidates
        ],
    )
    allowed: list[Candidate] = []
    denied: list[dict] = []
    for c in candidates:
        decision = result.decisions.get(c.entity_id)
        if decision is None:
            # OpaClient already checks this; never let a gap become a KeyError (500).
            raise PolicyUnavailable(f"OPA gave no decision for candidate {c.entity_id}")
        if decision.allow:
            allowed.append(c)
        else:
            denied.append(
                {
                    "entity_id": c.entity_id,
                    "decision": "deny",
                    "reason": decision.reason,
                    "score": c.score,
                    "policy_package": result.package,
                    "policy_revision": result.revision,
                }
            )
    overflow: list[dict] = []
    if top_k is not None and len(allowed) > top_k:
        overflow = [
            {
                "entity_id": c.entity_id,
                "decision": "drop",
                "reason": "beyond_top_k",
                "score": c.score,
            }
            for c in allowed[top_k:]
        ]
        allowed = allowed[:top_k]
    return EntitleOutcome(
        allowed=allowed,
        denied=denied,
        result=result,
        overflow=overflow,
        requested=len(candidates),
        short=short(len(allowed)),
    )
