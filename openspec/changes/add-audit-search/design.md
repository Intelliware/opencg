## Context

What the code does today, checked on `roadmap-next-band` at `5467333`:

- **The retrieval audit log.** `opencg.audit_log` (`infra/postgres/init/030_audit.sql`) has one row per `/retrieve` call, range-partitioned on `created_at` with only the default partition. Its primary key is `(id, created_at)`. Indexes: `audit_log_correlation_ix (correlation_id)`, `audit_log_principal_ix (principal, created_at DESC)` and `audit_log_tenant_ix (tenant, created_at DESC)`. Nothing indexes `tool`, `candidate_ids` or `final_entity_ids`.
- **What a row holds.** The requester's `query` text, `candidate_ids` and `final_entity_ids` (`uuid[]`), `candidate_decisions` (entity ID, decision, reason, policy package and revision), token counts, latency, outcome, cost, `auth_method` and `legal_hold`. It holds no document text, title or snippet (`app.py` builds the row at lines 388–411; `stages/assemble.py` and `stages/entitle.py` build the decisions).
- **The trigger.** `audit_log_immutable()` refuses every `DELETE`. It allows an `UPDATE` only when every column but `legal_hold` is unchanged and `legal_hold` doesn't go from `true` to `false`. So `SET legal_hold = TRUE` on a held row passes as a no-op, and clearing fails. `090_grants.sql` grants the application role `UPDATE` on every `opencg` table, so no grant is missing.
- **The reads.** `GET /audit/recent?limit=` (no upper bound on `limit`) and `GET /audit/{audit_id}` are in `app.py`, scoped to the caller's tenant (`security.auth_of(request).identity.tenant`). Both map to `audit.read`, which `infra/opa/data/opencg.json` grants to `reader` and `admin`. `GET /entities/{id}` also lists up to 20 "audit appearances" with their query text.
- **Authorization.** `security.guard` maps each route to one action in `ROUTE_ACTIONS` and asks OPA (`opencg.admin`). A deny writes an `access_audit_log` row and answers `403`. For an action in `STATE_CHANGING`, the allow row is left pending; storage code inserts it in its own transaction through `insert_pending_access_row`, and the guard writes any row still pending before the response. `tests/test_security.py` fails when a route has no action or an action has no route.
- **Entitlement for reads.** `admin_routes._allowed_ids` makes one `opencg.entitlement` call for a list of `{entity_id, classification, source, source_uri}` and answers `503 policy_unavailable` when OPA fails. Entity routes use it so a hidden entity looks missing.
- **The other two audit logs**, `graph_audit_log` and `access_audit_log`, have no read API. They are outside this item's Problem, which names the audit API's two reads.

The neighbouring work:

- `add-audit-replay` (Next) records vector snapshots and replays a request. `add-audit-partitions` (Next) pre-creates weekly partitions and documents retention.
- `redesign-admin-data-pages` (Now, PR #36, a draft proposal) plans `before`, `principal`, `outcome`, `correlation_id` and `q` filters on `GET /audit/recent` for the admin query log, with a base64url `created_at|id` cursor and a trigram index in `105_audit_query_search.sql`. Its Open Questions 1 and 2 ask whether audit records should be filtered by entitlement and whether readers should see other users' queries.
- `redesign-admin-ui` (PR #19) rewrites `/queries`, `/queries/[id]` and `lib/api.ts`. `add-graph-entitlement` (PR #25), `add-domain-ontology` (PR #27) and `add-answerability-check` (PR #38) edit `security.py`, `app.py` or `storage/catalog.py`.

## Goals / Non-Goals

**Goals:**

- Find retrieval audit rows by correlation ID, principal, tool, entity and time, a page at a time.
- Let an authorised operator place a legal hold on a row, with a record of who did it.
- Decide both through OPA, as their own actions, with policy tests.
- Return nothing through search about a document the searcher may not read: no document text, no ID of such a document, and no query from a retrieval that returned one.
- Keep every audit table append-only.

**Non-Goals:**

- Searching `graph_audit_log` or `access_audit_log` (Open Questions, 2).
- Changing `GET /audit/recent`, `GET /audit/{id}` or `audit.read` (Open Questions, 1).
- Full-text search of query text. `redesign-admin-data-pages` proposes `q` on `/audit/recent`.
- Releasing a hold, retention, partitions or replay.
- An admin UI page (D9).

## Decisions

### D1. A new route, `GET /audit/search`, not more parameters on `/audit/recent`

Search gets its own route and its own action, `audit.search`.

- **Why its own action:** search finds every row for a named user or document across all history. That is an investigative power, not browsing. `/audit/recent` maps to `audit.read`, which readers hold, so adding the item's filters there would hand that power to every reader.
- **Why not reuse `/audit/recent` and change its action:** readers use `/audit/recent` for the admin query log and the overview page today. Taking it away from them is a policy change for the owner (Open Questions, 1).
- **Overlap with PR #36:** that proposal adds `principal` and `correlation_id` to `/audit/recent`. Under the default policy a reader would then filter by user there, but not by entity, tool or time. That is #36's Open Question 2, and this change doesn't decide it. Both use the same cursor (D4), so whichever lands second can call the first one's store function rather than writing a second query.
- *Alternative:* `POST /audit/search` with a JSON body. Rejected: the filters are a handful of scalars, GET keeps a search bookmarkable, and the guard maps either method the same way.

### D2. Two admin-only actions

`infra/opa/data/opencg.json` gains:

| Action | Default roles | State-changing |
|---|---|---|
| `audit.search` | `admin` | no |
| `audit.legal_hold` | `admin` | yes |

- Neither ends in `.read`, so the baseline rule "reader gets every `*.read` action; admin gets every action" (retrieval-pipeline, "Default action permissions") holds unchanged and needs no delta.
- The baseline "API action authorization" (retrieval-pipeline) lists every pipeline action by name, so this change modifies that requirement to add the two actions.
- `admin.rego` needs no change: an action listed in the data is decided by the roles listed for it.
- An operator who wants a separate auditor role adds it to both lists. The bundled Keycloak realm has no such role, and adding one is out of scope (Open Questions, 5).
- `audit.legal_hold` joins `security.STATE_CHANGING`, so every allowed hold writes an `access_audit_log` row, and the spec's list of state-changing actions grows by one (the MODIFIED requirement).

### D3. Filters

All optional; all combined with AND; always inside `tenant = <caller's tenant>`.

| Parameter | Matches | Served by |
|---|---|---|
| `correlation_id` | equal | `audit_log_correlation_ix` |
| `principal` | equal | `audit_log_principal_ix` |
| `tool` | equal | the tenant scan |
| `entity_id` | `candidate_ids @> ARRAY[$n::uuid]` | new `audit_log_candidate_ids_ix` (D7) |
| `since` | `created_at >= since` | the tenant or principal index |
| `until` | `created_at < until` | the tenant or principal index |
| `limit` | 1–200, default 50 | — |
| `before` | cursor (D4) | the tenant index |

- **The entity filter matches candidates, not only final context.** `final_entity_ids` is a subset of `candidate_ids`, so this finds retrievals that returned the entity and those where it was denied or dropped. "Who tried to reach this document?" is the investigator's question. Each row carries its readable `final_entity_ids` (D5), so the caller can tell the two apart.
- **`@>`, not `= ANY`.** A GIN index on an array serves containment, not `= ANY(...)`.
- **Validation answers `422`:** an `entity_id` that isn't a UUID; `since` or `until` without a timezone offset (an offset-free time is ambiguous against `timestamptz`); `since` not earlier than `until`; an empty string for a text filter; `limit` outside 1–200; a malformed cursor.
- **Response:** `{ "items": [...], "next_cursor": "<cursor>" | null }`. Each item has `id`, `created_at`, `correlation_id`, `tenant`, `principal`, `roles`, `tool`, `query`, `query_withheld`, `final_entity_ids` (readable ones only, D5), `final_count`, `candidate_count`, `final_context_hash`, `tokens_in`, `tokens_out`, `latency_ms`, `outcome`, `error_code`, `estimated_cost_usd`, `usage_by_provider`, `auth_method` and `legal_hold`. These are `GET /audit/recent`'s fields, except that the two ID lists become a filtered list and two counts. The full record stays at `GET /audit/{id}`.

### D4. Keyset paging, with a cursor encoding for PR #36 to share

- Order is `(created_at, id) DESC`. The store fetches `limit + 1` rows; if the extra row exists, `next_cursor` names the last returned row, else it is `null`.
- The cursor is unpadded base64url (RFC 4648 section 5) of `<created_at>|<id>`, where `created_at` is Python's `datetime.isoformat()` of the `timestamptz` asyncpg returns: ISO 8601 with a UTC offset and microseconds, which round-trips to the same `timestamptz`. A cursor without an offset, without an `|`, or with a non-integer ID is malformed. A page condition is `(created_at, id) < ($ts, $id)`.
- `redesign-admin-data-pages` D5 proposes "base64url of `created_at|id`" without fixing the timestamp format. This change defines the encoding in `storage/audit.py` (`encode_cursor`, `decode_cursor`); if this change lands first, that change should call these functions so both routes accept each other's cursors. If it lands first, this change adopts its functions instead, provided they round-trip microseconds and offsets.
- *Why keyset:* rows arrive continuously, so an offset page shifts and repeats rows. A keyset page is stable.

### D5. What search withholds

Audit rows hold no document text (Context). Three things could still tell the searcher about a document they may not read: the query of a retrieval that returned it, the document's ID in a row's ID lists, and the list of retrievals that touched it. Search handles all three.

- **Query withholding.** For each page, the pipeline collects the distinct `final_entity_ids`, reads their `classification`, `source` and `source_uri` from `opencg.entity` in the caller's tenant (tombstoned rows included), and makes at most one `opencg.entitlement` call through `_allowed_ids` with `tool = "audit.search"`. There is no call when no row returned anything, or when none of the IDs is in the catalogue (`_allowed_ids` skips an empty list). A row's `query` is returned only when every entity in its final context is allowed. Otherwise `query` is `null` and `query_withheld` is `true`. An entity missing from the catalogue counts as not allowed. A row with an empty final context (an error, or nothing matched) shows its query, because the requester received no document.
- **ID filtering.** Each item's `final_entity_ids` keeps only the entities the same decision allowed, and `final_count` gives the full count. `candidate_ids` is replaced by `candidate_count`: candidate lists hold up to 200 IDs per row (the entitlement overfetch), so deciding them would multiply the policy call by ten for a list the investigator can read in full at `GET /audit/{id}`. So no hidden entity's ID leaves through search, and an entity filter on a hidden entity can't be bypassed by searching without it.
- **Why final context, not candidates:** the requester read only what was returned. A denied candidate's text never reached them, so their query can't echo it.
- **The entity gate.** With `entity_id` set, the pipeline first checks that entity the same way. If the searcher may not read it, or it doesn't exist, the response is `{items: [], next_cursor: null}` and the audit table isn't queried. That is the same answer as an entity nobody retrieved, as `GET /entities/{id}` answers `404` for a hidden entity exactly as for a missing one.
- **Policy failure fails closed:** either entitlement call failing answers `503 policy_unavailable` with no rows.
- **Cost:** at most two entitlement calls and two catalogue reads per page (one each for the entity gate, one each for the page). With 200 rows and the default `top_k` of 20 that is at most 4,000 distinct IDs; at the `top_k` ceiling of 200 it is 40,000. Usually it is far fewer, because retrievals share documents.
- **Limit, stated plainly:** search itself reveals nothing the searcher may not read, but the older routes do. Under the default policy anyone with `audit.read` (readers and admins) can open `GET /audit/{id}` for a row ID that search returned, or browse `GET /audit/recent`, and see the full query and both ID lists. This change keeps the new, more powerful surface within entitlement and leaves the existing routes to the owner's decision (Open Questions, 1), because changing them changes what readers see on the query pages that PRs #19 and #36 are rebuilding. The withholding helper is a separate function, so applying it to the other routes later is a small change in each.
- *Alternative:* never return query text from search. Rejected: the query is what an investigator most needs, and for most rows the searcher may read every returned document.
- *Alternative:* withhold based on the requester's roles (show a query only when the searcher holds every role the requester held). Rejected: it ties visibility to who asked, not to what was returned, and hides harmless queries from users who happened to hold a domain role.

### D6. Placing a legal hold

`POST /audit/{audit_id}/legal-hold`, no body.

- **Storage**, in one transaction: `SELECT legal_hold ... WHERE id = $1 AND tenant = $2 FOR UPDATE`; if no row, return nothing (the route answers `404`, as for another tenant's row); if not held, `UPDATE opencg.audit_log SET legal_hold = TRUE WHERE id = $1 AND tenant = $2`; then the pending access row through `insert_pending_access_row`. The update touches only `legal_hold`, which is the one change the trigger allows.
- **Response:** `200 {"id": <id>, "legal_hold": true, "changed": <bool>}`. `changed` is `false` when the row was already held.
- **Idempotent and recorded every time.** A second hold changes nothing and still records an access row, as a repeated tombstone does today. `FOR UPDATE` serialises two concurrent holds, so exactly one reports `changed: true`.
- **No clear.** There is no route to clear a hold, and the trigger refuses it. Releasing a hold would need a database owner to change the trigger, which this change neither does nor documents as a procedure.
- **A 404 writes no allow row.** The handler raises before the storage transaction claims the pending row, and the guard drops a pending row when the handler raises, as for a tombstone of a missing entity. A deny still writes its row.
- **Retention:** `add-audit-partitions` will drop old partitions. It must keep held rows, for example by moving them out of a partition before dropping it. This pull request adds that constraint to the item's Scope in `ROADMAP.md`, and adds no retention code.
- *Alternative:* hold every row of a correlation ID in one call. Rejected for now: a `/retrieve` call writes one row, so a correlation ID usually names one row, and per-row holds keep the access record exact.

### D7. One new index, `115_audit_search.sql`

- `CREATE INDEX IF NOT EXISTS audit_log_candidate_ids_ix ON opencg.audit_log USING gin (candidate_ids);`. On a partitioned table, Postgres builds it on every partition, including the default.
- Re-runnable, with the `make db-apply` note in its header, like `080_retrieval_fts.sql`.
- Readiness doesn't require it, because without it the entity filter is slow, not wrong. `docs/OPERATIONS.md` names the command.
- The number avoids `100_ontology.sql` (PR #27) and `105_audit_query_search.sql` (PR #36).
- No index for `tool`: it is low-cardinality and always combined with the tenant scan and a `LIMIT`.
- *Cost:* a GIN entry per candidate on each retrieval insert. GIN's pending list keeps the insert cheap; the alternative is a sequential scan of the tenant's audit history on every entity search.

### D8. Where the code goes

- A new router, `services/pipeline/src/opencg_pipeline/audit_routes.py`, holds both routes and the withholding helper, so `app.py` changes by one `include_router` line. It is included before `@app.get("/audit/{audit_id}")` is declared, so `/audit/search` isn't captured by the path parameter. A test checks the order.
- `AuditStore.search` and `AuditStore.place_legal_hold` go in `storage/audit.py`, beside `list_recent`. The cursor encode and decode are module functions there.
- `CatalogStore.entitlement_inputs(tenant, entity_ids)` in `storage/catalog.py` returns `{entity_id, classification, source, source_uri}` for existing rows, tombstoned included, and makes no query for an empty list. PR #36's proposed `POST /entities/lookup` reads a superset of these columns; whichever lands second can fold one into the other.
- `_allowed_ids` stays in `admin_routes.py` and is imported. Moving it would touch a file three other PRs edit.
- No new metric. Search calls no model, so there is no token accounting; FastAPI's request span covers latency. Every hold is counted by `opencg_audit_writes_total{log="access"}` through the access row.

### D9. No admin UI in this change

- The roadmap item listed `admin-ui`. `redesign-admin-ui` (PR #19) rewrites the query pages and `redesign-admin-data-pages` (PR #36) rebuilds them again with filter bars. A search page or a hold button added now would conflict with both and be rebuilt soon after.
- The API is usable from the command line today (`docs/OPERATIONS.md` gives the calls), and the query pages can call it once they settle (Open Questions, 4).
- This pull request changes the item's Capabilities to `entitlement-audit, retrieval-pipeline` (dropping `admin-ui`, adding the action-list delta of D2) and adds that reason to its Scope.

## Alternatives considered

- **Search across all three audit logs in one route.** Rejected for this item: the logs have different columns (`graph_audit_log` has no correlation ID or tool, `access_audit_log` has no entity or query), `graph_audit_log`'s `before` and `after` snapshots can hold text drawn from documents and would need their own withholding rule, and the item's Problem names only the retrieval audit API.
- **Narrow `audit.read` to admins and put the filters on `/audit/recent`.** Rejected: it removes the query log from readers, which is the owner's call and overlaps PR #36.
- **Store a matter reference with each hold.** Deferred (Open Questions, 3): it needs a column or a table, and the access audit row already records who placed the hold and when.

## Risks / Trade-offs

- **[Search withholds a query and IDs that `GET /audit/{id}` and `GET /audit/recent` return]** → Stated in D5, in the spec and in the docs. Open Questions, 1 asks the owner whether every audit read should withhold the same way.
- **[Admins without a domain role can't investigate that domain's documents through search]** → The entity gate hides them on purpose. An operator grants the investigator the domain role, or a dedicated role, in the policy data (Open Questions, 6).
- **[Withholding costs catalogue reads and OPA calls per page]** → At most two of each, bounded by 200 rows and deduplicated IDs; the same pattern already serves `/entities` and `/search/vector`.
- **[A hold can't be undone by mistake or on purpose]** → That is the trigger's existing rule. The endpoint is admin-only, and each hold leaves an access audit row naming who placed it.
- **[Merge conflicts with PRs #25, #27, #36 and #38]** → New code lives in new files; `app.py`, `security.py`, `catalog.py` and `audit.py` gain small, separate additions.
- **[The GIN index slows retrieval inserts]** → GIN's fast-update pending list absorbs single-row inserts. Task 2.1 times a batch of audit inserts with and without the index on a throwaway Postgres, where the difference can be isolated; a single smoke `/retrieve` is too noisy for that.

## Migration Plan

1. Merge. Fresh volumes get `115_audit_search.sql` automatically.
2. On an existing volume, run `make db-apply SQL=115_audit_search.sql`. Search works without it, only slower for `entity_id`.
3. Rebuild the pipeline image (`docker compose -f infra/compose/docker-compose.yml --env-file .env --profile dev build pipeline`) and run `make up-d` to recreate it; `make up-d` alone doesn't rebuild.
4. Restart OPA so it loads the new data file (`docker compose -f infra/compose/docker-compose.yml --env-file .env --profile dev restart opa`); it reads `/policy/data` only at start-up. Until it has the new actions, both routes answer `403 unknown_action` (fail closed).

Rollback: revert the pull request. Held rows stay held. The index can stay, or be dropped with `DROP INDEX opencg.audit_log_candidate_ids_ix`.

## Open Questions

Each was decided by the conservative default below; the owner's review of the pull request confirms or changes it.

1. **Should every audit read withhold queries and hidden IDs, and require more than `reader`?** Default: no change to `GET /audit/recent`, `GET /audit/{id}`, entity audit appearances or `audit.read`. This is the same question as PR #36's Open Questions 1 and 2. If the answer is yes, apply D5's helper to those routes in one follow-up change.
2. **Should search cover `graph_audit_log` and `access_audit_log`?** Default: no. They need their own filters and, for graph snapshots, their own withholding rule.
3. **Should a hold record a matter reference or reason?** Default: no. The access audit row records who and when.
4. **Should the admin query pages offer search and a hold button?** Default: not in this change (D9). A follow-up, or `redesign-admin-data-pages`, can call this API.
5. **Should the default policy and bundled realm add an `auditor` role?** Default: no; both actions are `admin` only.
6. **Should the entity gate let an admin search a document they may not read?** Default: no; a hidden entity returns an empty page.
7. **Should search offer a `legal_hold` filter to list held rows?** Default: no, because the item's Scope lists the five filters. Each result carries `legal_hold`.
8. **Should an allowed search itself be recorded in `access_audit_log`?** Default: no. The baseline records allowed reads nowhere, and `audit.search` is a read. Recording who searched whose history would need that rule changed, which is a policy decision.
