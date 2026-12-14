Roadmap item: [`add-audit-replay`](../../../ROADMAP.md#add-audit-replay)

Status: proposed, awaiting the owner's approval. Stacked on `add-audit-search` (PR #51); see design.md D1.

## Why

Roadmap item `add-audit-replay` (Next band; from `add-foundation` tasks 5.10, 9.4, 12.4 and 12.6). Every retrieval writes a row to `opencg.audit_log` with the candidates, the decision on each, the IDs it returned and a hash of the context window. That tells an investigator *what* was returned, but not *what it said*, and it can't be checked: `vector_snapshot_id` and `vector_collection` are always null, the fragment text isn't kept anywhere that survives re-ingestion (`opencg.entity.body` and the Qdrant payload are overwritten in place), and nothing records the scores, the request's `top_k`, budget and filters, or the policy revision that decided it. So "show me exactly what the agent was told on 3 March, and would it be told the same today?" has no answer.

The item sits in Next, outside the Now band's benchmark programme. It changes what a retrieval records, not what it returns, so it isn't measured as a benchmark row. It does help the programme: a flipped benchmark question can be replayed to see whether the corpus, the index, the policy or the code moved.

## What Changes

- **Each retrieval records enough to rebuild its context window.** The `audit_log` row gains, inside its existing JSONB columns and its existing null columns:
  - `vector_collection`: the Qdrant collections searched; `vector_snapshot_id`: a retrieval snapshot fingerprint (`rs1:<sha256>`) over the ordered candidates, their scores, the collections and the embedding profile (design.md D2);
  - per candidate in `candidate_decisions`: its fused `score`, and for each `include` its `text_sha256`;
  - in `intent_plan.request`: `top_k`, `token_budget` and `filters`; in `retriever_versions`: the retrieval settings, the embedding profile fingerprint and the policy revision.
  The `audit_log` immutability trigger also protects the internal provenance column.
- **A content-addressed fragment store, `opencg.context_text`.** Fragment bodies are kept once per tenant under the text's SHA-256, inserted with the audit row in one transaction (one batched `INSERT … ON CONFLICT DO NOTHING`). Triggers refuse `UPDATE`, `DELETE` and `TRUNCATE`. The companion `bind-audit-replay-provenance` change stores per-retrieval provenance in an internal column. Audit rows still hold no document text.
- **`POST /audit/{audit_id}/replay`**, in the `audit_routes.py` router that `add-audit-search` adds, with two modes:
  - `reconstruct` (default): rebuilds the context window from the stored text, recomputes the hash and answers `verified`, `diverged` or `unverifiable` (rows written before this change). No model call, no Qdrant.
  - `rerun`: runs the recorded query again now, as the recorded identity, and reports the divergence: candidates added and removed, decisions that changed and why, text that changed, rank moves, and settings, policy revision and index fingerprint that differ.
- **Replay never bypasses entitlement** (design.md D4, D5):
  - `audit.replay`, a new action, `admin` only by default.
  - `rerun` also needs `audit.replay_as`, decided by `opencg.admin` with the recorded principal, tenant and roles as the resource. The policy refuses another tenant, and a recorded role the replayer doesn't hold.
  - The rerun's entitlement is decided by OPA for the recorded identity, as the original was.
  - Fragment text is returned to the replayer only where the replayer may read that entity now; otherwise the item carries its ID, hash and decision, and `text_withheld: true`. Verification still runs on the full text server-side.
- **Every replay is audited.** A new append-only table, `opencg.audit_replay_log`, records the actor, the audit row, the mode, the identity replayed as, the outcome and a divergence summary. It is written in the same transaction as the `access_audit_log` allow row (`audit.replay` joins the state-changing actions). A denied replay writes the usual deny row. A rerun writes no new `audit_log` retrieval row, so the original user's history isn't polluted (design.md D6).
- **Metrics:** `opencg_audit_replays_total{mode,outcome}`; the rerun's embedding call is counted under the new stage `audit_replay` on `opencg_tokens_total`.
- **One re-runnable init script,** `infra/postgres/init/118_audit_replay.sql`, for both tables and their triggers and grants. Readiness of both the pipeline and the ingestion service requires it (they share one schema list), because `/retrieve` writes `context_text`.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `entitlement-audit`: adds requirements for the replay record on each retrieval, the fragment text store, the replay route and its two modes, divergence reporting, replay authorisation and identity, text withholding, and the replay log. Modifies "What the access audit log records" (adds `audit.replay`) and "Policy decisions in the retrieval audit record" (scores and text hashes).
- `retrieval-pipeline`: modifies "API action authorization" (adds `audit.replay`, building on `add-audit-search`'s list) and "Readiness requires the current schema" (adds `118_audit_replay.sql`); adds the `audit_replay` token-accounting stage.
- `vector-index`: adds a requirement that the wrapper reports the collections it searched and the embedding profile fingerprint, so the snapshot fingerprint can be computed.

## Impact

- **Stacking:** this branch is cut from `add-audit-search` (PR #51) and merges after it. It reuses that change's router, audit-ID validator, and the same-transaction access-audit pattern of legal hold.
- **Overlap with `add-answer-sandbox` (PR #29):** none in code. The sandbox asks a *new* question live as the signed-in caller through a chat model; replay re-examines a *recorded* retrieval, without a chat model, as the recorded identity only when policy allows. The sandbox's retrievals write normal audit rows, so they can be replayed (design.md D9).
- **Neighbours:** `add-audit-partitions` must keep `context_text` rows referenced by held or retained audit rows; this pull request adds one sentence to that item's Scope. `filter-audit-reads-by-entitlement` (added by PR #51) is unaffected: replay's withholding is its own.
- **Pipeline:** `app.py` (`_retrieve` records the new fields, and its body moves into a reusable `retrieve_core` the rerun calls without writing an audit row); `storage/audit.py` (write `context_text` in the audit transaction; `replay_inputs`, `write_replay`); a new `replay.py` (reconstruct, rerun, diff); `audit_routes.py` (the route); `security.py` (`ROUTE_ACTIONS`, `STATE_CHANGING`); `storage/vector.py` and `stages/hybrid_retrieval.py` (collections and profile in telemetry); `storage/schema.py` (readiness).
- **Policy:** `audit.replay` and `audit.replay_as` (`["admin"]`) in `infra/opa/data/opencg.json` and the demo data; an `audit.replay_as` rule in `admin.rego` with the reasons `cross_tenant` and `role_escalation`; tests; a new revision.
- **Shared:** the metric family in `metrics.py`; the replay wire types in `opencg_shared/types.py` and `packages/shared`.
- **Database:** `118_audit_replay.sql`; existing volumes apply it with `make db-apply SQL=118_audit_replay.sql`. Storage grows by one copy of each distinct returned fragment per tenant.
- **API:** additive. One new route; `GET /audit/{id}` returns the newly filled fields.
- **Docs:** `docs/API.md`, `docs/OPERATIONS.md` (replaying a decision, the two actions, storage growth), `docs/ARCHITECTURE.md` (the init script and tables), `CHANGELOG.md`.
- **Admin UI:** none, for the same reason as `add-audit-search`: the `/queries` pages are being rebuilt by PRs #19 and #36.
- **Rollback:** revert the pull request. The two tables can stay; rows already written keep their extra JSONB keys, which older code ignores.
