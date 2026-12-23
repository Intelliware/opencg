## 1. Catalogue (`services/pipeline/src/opencg_pipeline/storage/catalog.py`)

- [x] 1.1 Add `get_entity_access_fields(tenant, entity_id)`: `entity_id`, `classification`, `source`, `source_uri`, tombstoned rows included, `None` when missing (design D2)
- [x] 1.2 Add `expected_classification: str | None = None` to `tombstone`; when set, the `UPDATE` adds `AND classification = $3` (design D5)
- [x] 1.3 Catalogue tests with the fake `_Pool` / `_Conn` pattern: the lookup's SQL has no `tombstoned_at` filter and selects no title or body; `tombstone` binds the expected classification only when given

## 2. Route (`services/pipeline/src/opencg_pipeline/admin_routes.py`)

- [x] 2.1 Move `_allowed_ids`'s body into `_entitlement(...) -> EntitlementResult`; keep `_allowed_ids` as a wrapper so the read routes are unchanged (design D1)
- [x] 2.2 In `tombstone_entity`: look up access fields (`404` if `None`), call `_entitlement` with `tool="entity.tombstone"`, on deny write the deny row with `security.write_access_row` (entitlement reason, package, revision; request correlation ID) and raise the same `404` as missing (design D3, D4)
- [x] 2.3 On allow, call `tombstone(..., expected_classification=<judged classification>, on_conn=security.insert_pending_access_row)`; `None` answers `404`
- [x] 2.4 Update the module docstring and `_allowed_ids`'s docstring to list the tombstone route

## 3. Unit tests (`services/pipeline/tests/test_admin_routes.py`)

- [x] 3.1 Extend `FakeCatalog` with the access-fields lookup and record `tombstone` calls and their `expected_classification`
- [x] 3.2 Allowed: `200`, `tombstone` called with the judged classification, OPA request has `tool = "entity.tombstone"` (and `FakeOpa.entitle` records `request`)
- [x] 3.3 Denied: `404` with the same body as missing, `tombstone` never called, one deny row with `policy_package = "opencg.entitlement"` and the reason, no allow row
- [x] 3.4 Missing: `404`, no OPA call, no audit row
- [x] 3.5 Policy down: `503 policy_unavailable`, `tombstone` never called
- [x] 3.6 Reclassification race: lookup says `internal`, `tombstone` returns `None`, response `404`, no allow row
- [x] 3.7 Deny-row write failure answers `500`
- [x] 3.8 `uv run pytest services/pipeline -q` passes; `make lint` passes

## 4. Smoke and docs

- [x] 4.1 In the oidc block of `tests/smoke/run.sh`: reuse an entity ID from `$LEGAL_IDS` (`confidential:legal`), call `DELETE /entities/<id>` as `opencg-smoke` (admin, no `legal`), assert `404` with `{"detail":"entity not found"}`, the entity still live, and a deny row with `policy_package = 'opencg.entitlement'`
- [x] 4.2 `docs/API.md`: the `DELETE /entities/{id}` row says it answers `404` when the entity is missing or the caller may not see it; `make check-docs` passes

## 5. Live stack and archive

- [x] 5.1 `make smoke` and `make e2e` pass against the live stack (oidc mode) (Covered by CI run 49646261738 on `development` at `1956ec0d` (2026-12-15), which includes this change: `static` (`make ci-static`), `stack` (`make smoke`, `make e2e` and `make demo-smoke`, `oidc` mode), `observability` (`make smoke-obs`) and `observability-negative` (`make smoke-obs-negative`) all passed.)
- [x] 5.2 `openspec validate entitle-entity-tombstone --strict` passes
- [x] 5.3 `openspec archive entitle-entity-tombstone`, delete the item from `ROADMAP.md` in the same PR, and run `make check-roadmap` (Done: archived on 2026-12-15.)

## Disposition at archive (2026-12-15)

| Task | Disposition |
|---|---|
| 5.1 Smoke and e2e (`oidc`) | Covered by CI run 49646261738 |
| 5.3 Archive | Done |
