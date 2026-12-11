## Why

Roadmap item `add-audit-search` (Next band; from `add-foundation` tasks 12.3 and 12.5). The pipeline's audit API offers two reads of the retrieval audit log, `opencg.audit_log`: `GET /audit/recent` (the newest rows) and `GET /audit/{id}` (one row). An investigator who asks "what did this user retrieve last Tuesday?", "which requests touched this document?" or "what happened under this correlation ID?" has to page through recent rows or query Postgres by hand. The table has a `legal_hold` column, and its immutability trigger already lets that column go from `false` to `true` and never back, but no API sets it. So a row can't be preserved for a legal matter without a direct SQL `UPDATE`, which leaves no record of who asked.

The item sits in Next, outside the Now band's benchmark programme. It changes no retrieval behaviour, so it isn't measured as a benchmark row and doesn't wait for the programme.

## What Changes

- **`GET /audit/search`, a filtered and paged read of `opencg.audit_log`.** Filters, all optional and combined with AND: `correlation_id`, `principal`, `tool`, `entity_id` (retrievals that considered the entity, whether it was returned, denied or dropped), and a time range `since` (inclusive) and `until` (exclusive). Results are newest first, at most 200 a page, with an opaque keyset cursor. Every search is limited to the caller's tenant.
- **A new OPA action, `audit.search`, granted to `admin` only by default.** Search reaches every user's history by name and by document, so it is a separate decision from `audit.read`, which readers hold today. Operators can grant it to another role in `infra/opa/data/opencg.json`.
- **Search reveals nothing about a document the searcher may not read.** Result rows carry `GET /audit/recent`'s summary fields, plus `legal_hold` and `query_withheld`, and no document text. A row's `query` is `null`, with `query_withheld = true`, unless the searcher may read every entity that retrieval returned, decided by at most one OPA entitlement call per page. A row lists only the returned entities the searcher may read, with counts in place of the full ID lists. An `entity_id` filter naming an entity the searcher may not read, or one that doesn't exist, returns an empty page, exactly like an entity nobody retrieved. The existing `GET /audit/recent` and `GET /audit/{id}` keep returning full records under `audit.read`; whether they should withhold too is left to the owner (design.md, Open Questions 1).
- **`POST /audit/{id}/legal-hold`, which sets `legal_hold` on one row.** It is a new state-changing action, `audit.legal_hold`, granted to `admin` only by default. The access audit row recording who placed the hold is written in the same transaction as the update. Placing a hold on a held row succeeds and changes nothing. No API clears a hold, and the existing trigger refuses it anyway.
- **One re-runnable index script**, `infra/postgres/init/115_audit_search.sql`: a GIN index on `audit_log.candidate_ids`, so the entity filter doesn't scan every row. Readiness doesn't require it.
- **No change to the append-only guarantees.** Search runs only `SELECT`. The legal-hold update is the one `UPDATE` the trigger already allows. No trigger, grant or existing column changes.
- **Admin UI: none in this change.** The API is the deliverable. The `/queries` pages are being rebuilt by `redesign-admin-ui` (PR #19) and `redesign-admin-data-pages` (PR #36), so a search page or a hold button there now would collide with both. This pull request removes `admin-ui` from the roadmap item's Capabilities and says so in its Scope.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `entitlement-audit`: adds seven requirements for audit search (filters; paging and fields; input validation; authorisation; query withholding; readable entity IDs only; the entity gate and policy failure) and two for legal hold (the route; its authorisation and record). Modifies "What the access audit log records" to list `audit.legal_hold` among the state-changing actions.
- `retrieval-pipeline`: modifies "API action authorization", whose closed list of pipeline actions gains `audit.search` and `audit.legal_hold`.

## Impact

- **Roadmap:** `add-audit-search` goes to `proposed`, Owner `emphilip`. Its Capabilities become `entitlement-audit, retrieval-pipeline` (was `entitlement-audit, admin-ui`) and its Scope says the change is API-only, for the reason above. Neighbours:
  - `add-audit-replay` owns vector snapshots and replay. This change reads no snapshot and rebuilds nothing.
  - `add-audit-partitions` owns weekly partitions and retention. This change creates no partition, but holds create a constraint retention must respect, so this pull request adds one sentence to that item's Scope: dropping a partition must keep rows under legal hold.
  - `redesign-admin-data-pages` (PR #36, a proposal) plans reader-visible filters on `GET /audit/recent` for the query log. This change leaves `/audit/recent` alone, uses the same cursor format so the two can share one implementation, and lists the overlap in design.md.
- **Deploying:** rebuild the pipeline image and restart OPA, which loads its data only at start-up (design.md, Migration Plan).
- **Pipeline:** a new `audit_routes.py` router with the two routes; `AuditStore.search` and `AuditStore.place_legal_hold` in `storage/audit.py`; `CatalogStore.entitlement_inputs` in `storage/catalog.py`; two `ROUTE_ACTIONS` entries and `audit.legal_hold` in `STATE_CHANGING` in `security.py`; the router registered in `app.py` ahead of `GET /audit/{audit_id}`.
- **Policy:** `infra/opa/data/opencg.json` gains `audit.search` and `audit.legal_hold` (both `["admin"]`); `admin_test.rego` covers them; the policy revision is recomputed.
- **Database:** `115_audit_search.sql` (a re-runnable index). Existing volumes apply it with `make db-apply SQL=115_audit_search.sql`.
- **API:** additive. Two new routes. Existing routes, their actions and their responses don't change.
- **Docs:** `docs/API.md` (both routes), `docs/OPERATIONS.md` (searching the audit log, placing a hold, the two actions), `docs/ARCHITECTURE.md` (the new init script and index), and `CHANGELOG.md`.
- **Rollback:** revert the pull request. Holds already placed stay set, because the trigger forbids clearing them. The index can stay, or be dropped with `DROP INDEX opencg.audit_log_candidate_ids_ix`.
