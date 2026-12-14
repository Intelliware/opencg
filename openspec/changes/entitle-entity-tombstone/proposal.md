Roadmap item: [`entitle-entity-tombstone`](../../../ROADMAP.md#entitle-entity-tombstone)

## Why

Roadmap item `entitle-entity-tombstone` (Next band, size S), found in the code review of `add-ossie-import` (PR #53).

`DELETE /entities/{id}` checks only the `entity.tombstone` action, which every `admin` holds. It never asks the `opencg.entitlement` policy whether the caller may see the entity. An admin without the `legal` role can therefore tombstone a `confidential:legal` document, and the `200` response (`EntityListItem`) hands back its title, source URI and classification. `GET /entities/{id}` already answers `404` for the same caller, so the delete route is the one place an admin can confirm a hidden entity exists and read its metadata.

The item sits outside **Now** because it is not a benchmark row: it doesn't touch `/retrieve`. It is picked up now because it is a confidentiality leak on an admin route, the benchmark target is zero leaks, and the fix is small and self-contained.

## What Changes

- `DELETE /entities/{id}` asks the `opencg.entitlement` policy about the entity, through the same helper the entity read routes use (`_allowed_ids` in `admin_routes.py`), before it changes anything.
- A denied entity gets the same `404 entity not found` as a missing one, and is left untouched: no `tombstoned_at` is set and no allow row for the action is written.
- The denial is audited: one `access_audit_log` deny row with `action = "entity.tombstone"`, the entity ID, the entitlement reason, and the `opencg.entitlement` package and revision.
- The tombstone only applies if the entity's classification still matches the one the policy judged, so a re-ingest that reclassifies the entity between the check and the update can't slip through.
- Fail closed: if the policy is unavailable, the route answers `503 policy_unavailable` and tombstones nothing, as the read routes do.
- Tests: unit tests for allow, deny, missing, policy-down and the reclassification race; a smoke step where the `opencg-smoke` admin (no `legal` role) tries to tombstone a `confidential:legal` entity.

Graph tombstones (`DELETE /graph/concepts/{id}`, `DELETE /graph/edges/{id}`) share the gap; `add-graph-entitlement` (PR #25) already covers them, so this change leaves them alone (design D6).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `entitlement-audit`: the entity tombstone route applies the entitlement decision, hides denied entities as missing, and audits the denial.
- `catalog-store`: the tombstone operation can be made conditional on the classification the caller was judged on.

## Impact

- **Code:** `services/pipeline/src/opencg_pipeline/admin_routes.py` (`tombstone_entity`, `_allowed_ids`), `services/pipeline/src/opencg_pipeline/storage/catalog.py` (an access-fields lookup that includes tombstoned rows; a conditional `tombstone`).
- **Tests:** `services/pipeline/tests/test_admin_routes.py`, the catalogue tests, `tests/smoke/run.sh` (oidc block).
- **API:** no new routes, fields or status codes. An admin who could tombstone a hidden entity before now gets `404`. The admin UI only offers tombstone from an entity it could read, so its normal flow is unaffected.
- **Docs:** the `DELETE /entities/{id}` row in `docs/API.md` says it answers `404` for an entity that is missing or that the caller may not see.
- **Policy, schema:** no change to `infra/opa/` or the database schema.
