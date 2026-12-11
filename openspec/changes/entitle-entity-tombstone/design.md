## Context

`tombstone_entity` in `services/pipeline/src/opencg_pipeline/admin_routes.py` calls `catalog.tombstone(...)` directly. The guard in `security.py` has already allowed the `entity.tombstone` action (admin only) and left a pending allow row, which the catalogue writes in the tombstone's transaction through `on_conn=security.insert_pending_access_row`. Nothing asks the `opencg.entitlement` policy. `GET /entities` and `GET /entities/{id}` do, through `_allowed_ids(request, candidates, tool=...)`, which makes one OPA call, fails closed with `503 policy_unavailable`, and returns the allowed IDs.

Two details shape the fix. `catalog.get_entity` excludes tombstoned rows, but tombstoning is idempotent and must keep working on an already-tombstoned entity. And `catalog.tombstone` returns the updated row, which the route returns to the caller.

## Goals / Non-Goals

**Goals:** no state change and no metadata for an entity the caller isn't entitled to; the same answer as a missing entity; an audit row for the denial; no time-of-check gap.

**Non-goals:** graph tombstones (D6), entitlement on other admin writes, changing the policy or its data, and the list-paging work in `fix-entitled-list-paging` (PR #33).

## Decisions

### D1. Reuse `_allowed_ids`, exposing the full decision

The route calls the existing helper with `tool="entity.tombstone"`. Auditing a denial needs the reason and the policy revision, which `_allowed_ids` throws away. So the helper's body moves into `_entitlement(request, candidates, tool, correlation_id=None) -> EntitlementResult`, and `_allowed_ids` becomes a one-line wrapper over it. Same OPA call, same fail-closed `503`, same candidate shape; the read routes don't change.

*Alternative:* a separate tombstone-only OPA call. Rejected: two code paths that build the candidate and handle `PolicyUnavailable` would drift.

### D2. Look up the entity first, including tombstoned rows

A new catalogue method `get_entity_access_fields(tenant, entity_id)` returns `entity_id`, `classification`, `source` and `source_uri` for the row, tombstoned or not, or `None`. It returns no title or body, so nothing sensitive is loaded before the decision. `None` answers `404` without calling OPA, as today.

*Alternative:* `get_entity_with_lineage`. Rejected: it loads the body, lineage and children for a decision that needs four columns.

### D3. Denied answers like missing

A denied entity gets `404` with `detail = "entity not found"`, the body `GET /entities/{id}` uses. The route raises before calling `tombstone`, so the guard's pending allow row is discarded (the guard resets it on any exception) and nothing changes.

*Alternative:* `403`. Rejected: it confirms the ID exists, which is the leak the item closes.

### D4. Audit the denial with the entitlement decision

Before raising, the route writes one `access_audit_log` row with `write_access_row`: `action = "entity.tombstone"`, `resource = <id>`, `decision = "deny"`, the entitlement reason (for example `classification_restricted`), `policy_package` and `policy_revision` from the `EntitlementResult`. If the write fails the request answers `500`, matching the baseline rule that non-transactional rows are written before the response. The caller-visible answer for a denial and a missing ID stays identical; only the audit log tells them apart, and only auditors read it.

*Alternative:* write nothing, as the read routes do for hidden rows. Rejected: the item's Scope asks for the decision to be audited, and the baseline already records every deny of a state-changing action.

### D5. Conditional update closes the check-to-write gap

`catalog.tombstone` gains an optional `expected_classification`. When given, the `UPDATE` adds `AND classification = $3`. If a re-ingest reclassified the entity after the policy check, no row matches, `tombstone` returns `None`, and the route answers `404` without writing the allow row. The admin can retry and get a fresh decision.

*Alternatives:* `SELECT ... FOR UPDATE` and call OPA while holding the row lock (holds a lock across a network call of up to `OPENCG__OPA__TIMEOUT_MS`); or ignore the race (a reclassification to a more restricted class would be tombstoned and echoed back). The conditional update costs one predicate.

### D6. Graph tombstones share the gap; `add-graph-entitlement` owns them

`DELETE /graph/concepts/{concept_id}` and `DELETE /graph/edges/{edge_id}` (`graph/routes.py`, `tombstone_concept` and `tombstone_edge`) check only `graph.write`, and their responses return the stored concept or edge, including descriptions written from confidential sources. They share this gap. `add-graph-entitlement` (roadmap Now, PR #25) already specifies that `graph.write` actions on a hidden concept or edge get the missing-item response, change nothing and write a deny row per hidden ID. No new roadmap item is needed; if PR #25's Scope is ever cut, a follow-up item `entitle-graph-writes` should carry that part. This change keeps to entity tombstones.

## Risks / Trade-offs

- **An admin can no longer remove an entity they can't see.** Intended: an operator who must remove a hidden document needs the classification's role, or a principal that holds it. Listed under Open questions in case a break-glass path is wanted.
- **One more OPA call per tombstone.** Tombstones are rare admin actions; the call is the same one `GET /entities/{id}` makes.
- **Race answers `404` for an existing entity.** Only when a re-ingest changes the classification mid-request; a retry resolves it.

## Migration Plan

No schema, policy or config change. Deploy the pipeline. Rollback is reverting the commit. Existing audit rows are untouched.

## Open Questions

- **Break-glass removal.** Should a dedicated role (for example `catalogue-owner`) tombstone any entity regardless of classification? Conservative default: no; entitlement applies to every admin.
- **Correlation ID on the deny row.** The default is the request's `x-correlation-id`, as the guard uses, so the deny row and any later retry can be joined.
