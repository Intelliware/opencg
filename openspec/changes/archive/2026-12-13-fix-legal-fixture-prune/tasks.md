## 1. Prune service account

- [x] 1.1 Realm: `opencg-smoke-prune` client and service-account user (`admin`, `reader`, `legal`), enabled by `${OPENCG_KEYCLOAK_TEST_CLIENTS_ENABLED}`.
- [x] 1.2 `.env.keycloak.example`: `OPENCG__SMOKE_PRUNE__CLIENT_SECRET`; entrypoint keeps it optional and gives it a random value when unset or outside dev/test (D2); compose passes it to Keycloak.
- [x] 1.3 Keycloak-only name lists in `opencg_shared.auth`, the admin UI and the MCP server; restrict-registration's expected clients and dev-client check; their tests.

## 2. Prune

- [x] 2.1 `lib.sh`: the prune's header comes from `opencg-smoke-prune`, falling back to `opencg-smoke` with one line (D3).
- [x] 2.2 `prune.py tombstone --not-found-file`: graph `404`s are written there instead of failing; entities still fail.
- [x] 2.3 `prune.py graph-direct`, run in the pipeline container: `GraphStore.transition_*` to `tombstoned`, actor `opencg-smoke-prune (direct)` (D4); `lib.sh` runs it for the collected IDs.
- [x] 2.4 Script tests for the not-found file and the direct mode's arguments.

## 3. Docs and verification

- [x] 3.1 `docs/OPERATIONS.md`: the realm's service accounts, the Keycloak secret names, the fresh-import client list, and how the prune reaches legal copies; `CHANGELOG.md`.
- [x] 3.2 On a stack whose realm predates the client: smoke then e2e then smoke, with no volume reset (fallback path).
- [x] 3.3 After `make down-v`: smoke then e2e then smoke (prune account path).

## Disposition at archive (2026-12-13)

| Task | Disposition |
|---|---|
| All tasks | Done before archive |
