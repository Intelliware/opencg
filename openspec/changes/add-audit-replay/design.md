## Context

`/retrieve` writes one `opencg.audit_log` row per request (`app.py` `_retrieve`, stage 7). The row holds the ordered `candidate_ids`, a `candidate_decisions` entry per candidate (`include` with `tokens`, `deny` with the policy package and revision, `drop` with a reason), `final_entity_ids`, and `final_context_hash`, a SHA-256 over each returned fragment's `entity_id`, `score` and `text` (`util.hash_context`). `vector_collection` and `vector_snapshot_id` are written as `None`. The request's `top_k`, `token_budget` and `filters` are not recorded; `intent_plan` is `{"mvp": "hybrid_only"}`.

Fragment text comes from the Qdrant payload for dense hits and from `opencg.entity.body` for lexical hits. Both are overwritten in place on re-ingestion (`CatalogStore.insert_entity` upserts on `(tenant, source, source_uri)`), so the text a past retrieval returned is lost. The scores that feed the hash are not recorded either, so even an unchanged corpus can't reproduce the hash.

`add-audit-search` (PR #51, approved, not merged) adds `audit_routes.py` with `GET /audit/search` and `POST /audit/{audit_id}/legal-hold`, the actions `audit.search` and `audit.legal_hold`, and a pattern for writing the `access_audit_log` allow row in the same transaction as the action. `add-answer-sandbox` (PR #29, proposal) runs a live agent loop as the signed-in caller.

The roadmap Scope: "record vector snapshots per request, and add a replay endpoint that rebuilds the context from stored versions and reports any divergence."

## Goals / Non-Goals

**Goals:**
- Every new retrieval records enough to rebuild its context window byte for byte and to prove it via the recorded hash.
- An admin can replay a recorded retrieval and see whether today's corpus, index, settings and policy would give the same answer, and why not.
- Replay never shows anyone text they couldn't retrieve themselves, never runs as another identity unless policy allows, and is always audited.

**Non-Goals:**
- Replaying the answering model. openCG never sees the answer; the sandbox (PR #29) covers live answers.
- Physical Qdrant snapshots, or point-in-time restore of the index.
- Making rows written before this change verifiable.
- Retention or deletion of stored fragment text (belongs to `add-audit-partitions`).
- An admin UI page (the `/queries` pages are being rebuilt by PRs #19 and #36).
- Replaying graph traversals (`traverse_graph`): it writes no `audit_log` row today.

## Decisions

### D1. Stack on `add-audit-search`

Replay is a route in the same router, guarded by the same `ROUTE_ACTIONS` table, and it modifies two requirements PR #51 also modifies ("API action authorization" and "What the access audit log records"). Two parallel deltas to one requirement would conflict at archive, and the second would silently drop the first's actions. So this branch is cut from `origin/add-audit-search`, its deltas restate #51's additions, and it merges and archives after #51.

*Alternative:* branch from `roadmap-next-band` and add `/audit/{id}/replay` to `app.py`. Rejected: it duplicates #51's router and validation and guarantees a spec conflict.

### D2. "Vector snapshot" is a retrieval snapshot fingerprint, not a Qdrant snapshot

A Qdrant snapshot is a file of the whole collection. Taking one per request is impossible at any useful rate, and `VectorIndex.collection_snapshot_id` (listing whatever snapshots exist) says nothing about the state a request saw. What replay needs is what the index *returned*. So each retrieval records:
- `vector_collection`: the sorted names of the collections actually queried, comma-joined. `search` queries every collection when `sources` is unset and applies filters as payload conditions, so a filter never narrows this list; `search_all` reports its prefix-matched set;
- each candidate's fused `score` in `candidate_decisions`;
- `vector_snapshot_id = "rs1:" + sha256` over the embedding profile fingerprint, the collections, and the ordered `(entity_id, score)` pairs.

Two retrievals with equal fingerprints saw identical candidate lists. A rerun compares its own fingerprint with the recorded one to say "the index returned something different", then the candidate diff says what.

*Alternatives:* (a) periodic Qdrant snapshots with the nearest one's name recorded: heavy, and a snapshot still can't be queried without restoring it; left as an open question for operators who need index-level restore. (b) A monotonic "index generation" bumped per ingestion run: needs a runs table that doesn't exist (`add-durable-ingestion-runs` owns that) and says nothing about a single request.

### D3. Fragment text in a content-addressed store, written with the audit row

`opencg.context_text(tenant, text_sha256, text, first_seen_at)`, primary key `(tenant, text_sha256)`. For each `include`, the pipeline records `text_sha256` in its decision and inserts all included fragments in one batched `INSERT … ON CONFLICT DO NOTHING`, in the same transaction as the `audit_log` insert. Row triggers forbid `UPDATE` and `DELETE`, and a `BEFORE TRUNCATE` statement trigger forbids `TRUNCATE`, as in `070_access_audit.sql`; `audit_replay_log` gets the same three. The retrieval audit row stores the fragment's title, source, source URI and classification per included entity. See the companion `bind-audit-replay-provenance` change for the persistence and disclosure contract.

This keeps the property PR #51 relies on, that audit rows hold no document text, while making exact reconstruction possible. It stores the text *as delivered*, so the Qdrant-payload versus entity-body difference doesn't matter. A fragment returned a thousand times is stored once.

*Alternatives:* (a) an `entity_version` table filled by a trigger on `opencg.entity`: captures bodies, not Qdrant payload text, so dense fragments wouldn't verify. (b) Text inside `candidate_decisions`: puts document text in the audit log, readable by every `audit.read` holder. (c) A separate write after the audit row: a crash between them leaves an unverifiable row.

*Cost:* one extra statement per retrieval, whose rows are nearly always no-op conflicts. Storage is one copy of each distinct returned text per tenant.

### D4. Two modes, two actions

`POST /audit/{audit_id}/replay` with body `{"mode": "reconstruct" | "rerun"}`, default `reconstruct`.

- `reconstruct` needs `audit.replay`. It reads only Postgres: the audit row and `context_text`. It recomputes `hash_context` over the recorded IDs, scores and texts in order and answers `verified` (equal), `diverged` (unequal, or a text missing from the store) or `unverifiable` (the row predates this change: no `rs1:` snapshot ID, or decisions without `score`). A row that included nothing is still verifiable: its hash is `hash_context([])`.
- `rerun` needs `audit.replay` from the route guard and then `audit.replay_as`, asked of `opencg.admin` with `resource = "<tenant>/<principal>"` and an extra `target` input holding the recorded tenant and roles. The new rule in `admin.rego` denies with `cross_tenant` when the recorded tenant isn't the replayer's, and `role_escalation` when a recorded role isn't one the replayer holds, before the ordinary role check.

Both are granted to `admin` by default, because "Default action permissions" requires `admin` to hold every action. Operators can narrow `audit.replay_as` to a dedicated role.

*Alternative:* one action for both. Rejected: reconstruct reads stored facts; rerun acts as someone else, which deserves its own decision and its own deny reasons.

### D5. A rerun decides entitlement as the recorded identity; disclosure follows the replayer

The rerun calls the retrieval core with the recorded principal, tenant, roles and `auth_method`, the recorded `query`, `tool`, `top_k`, `token_budget` and `filters`. A row written before this change has no `intent_plan.request`; it reruns with the current defaults for those fields, and the report lists them as `unknown`. OPA decides each candidate for that identity, as it did originally. That is the only way to answer "would this user be told the same today?".

The response, though, goes to the replayer. In both modes each fragment's text is returned only when the `opencg.entitlement` policy allows the replayer that live entity. Reconstruction also evaluates the recorded provenance with current policy. A withheld fragment carries only `entity_id`, `text_sha256`, its decision and `text_withheld: true`. Visible historical titles and source URIs come from the recorded provenance. Verification and diffs are computed server-side over the full text, so withholding never changes the outcome. A tombstoned or deleted entity is withheld, because there is nothing to evaluate the replayer against.

### D6. The replay log, and no new retrieval row

`opencg.audit_replay_log(id, created_at, correlation_id, tenant, actor, actor_roles, auth_method, audit_id, audit_created_at, mode, as_principal, as_roles, outcome, summary JSONB, policy_revision)`, append-only by trigger. It is written in the same transaction as the `access_audit_log` allow row; `audit.replay` joins `STATE_CHANGING` so the guard makes that row pending, as for legal hold. If either insert fails, the response is `500` and the replay result is not returned.

A rerun writes no `audit_log` row. A row there would carry the recorded principal, show up in `GET /audit/search?principal=…` as a retrieval that user never made, and be replayable itself. The replay log is where reruns are found.

*Alternative:* a rerun `audit_log` row with `tool = "replay"`. Rejected for the reason above; listed as an open question.

### D7. The divergence report

A `rerun` answers `same` or `diverged` with:
- `fingerprint`: recorded and current `vector_snapshot_id`;
- `added` and `removed` candidates, and `moved` candidates (rank before and after);
- `decision_changes`: candidates whose decision or reason changed (e.g. `include` → `deny`, `insufficient_role`);
- `text_changes`: included entities whose `text_sha256` differs;
- `settings`: keys of `retriever_versions` and `intent_plan.request` that differ, with both values; and the policy revisions.

Score changes alone don't count as divergence when the order and decisions are equal, because embedding inference isn't bit-stable across hardware. The fingerprint still differs and is reported.

### D8. Refactor `_retrieve` once, carefully

The rerun must run the same code path, not a copy. `_retrieve` splits into `retrieve_core(identity, auth_method, params) -> (fragments, decisions, telemetry)` and the wrapper that writes the audit row and records request metrics. The rerun calls `retrieve_core` and records tokens under stage `audit_replay`. Existing retrieval tests must pass unchanged; that is the refactor's gate.

### D9. No overlap with the answer sandbox

The sandbox (PR #29) asks a new question live as the signed-in caller, with a chat model, and writes ordinary audit rows tagged `sandbox`. Replay re-examines a recorded retrieval, without a chat model, as the recorded identity only under `audit.replay_as`. A sandbox question can later be replayed like any other retrieval. Neither change touches the other's files beyond `security.py` and the OPA data, where the entries don't conflict.

## Risks / Trade-offs

- **Fragment text outlives re-ingestion and tombstones** → It is readable only through replay, gated by `audit.replay` and the replayer's entitlement. Erasure ("right to be forgotten") isn't solved here; it is listed as an open question and the `add-audit-partitions` Scope gains a sentence on it.
- **Storage growth** → One copy per distinct text per tenant; documented with a sizing query in `docs/OPERATIONS.md`.
- **Retrieval latency** → One batched `INSERT … ON CONFLICT DO NOTHING` in the existing audit transaction. Unit tests assert a single statement.
- **Float round-trip** → Scores go through JSONB as doubles; `str(float)` of a round-tripped Python float equals the original, so the hash matches. A unit test pins this.
- **Rerun cost** → One embedding call per rerun, counted and metered; no rate limit in this change (admin only).
- **Replaying a held row** → Allowed; replay reads, never writes, `audit_log`.

## Migration Plan

1. Apply `118_audit_replay.sql` (re-runnable): new volumes get it at init; existing volumes run `make db-apply SQL=118_audit_replay.sql`. It runs after #51's `115_audit_search.sql`.
2. Restart OPA (it loads data at start-up) and rebuild the pipeline. The pipeline's and the ingestion service's `/readyz` report `503` naming the script until it is applied (they share `schema.REQUIRED`), because `/retrieve` would otherwise fail on the missing table.
3. Rows written before the deploy replay as `unverifiable` in `reconstruct`; `rerun` still works for them, reporting `settings` as unknown.

Rollback: revert the pull request; the tables can stay or be dropped (nothing else references them).

## Open Questions

1. Should operators be able to take periodic Qdrant snapshots and record the nearest one, for index-level restore? Default here: no.
2. Should a rerun write an `audit_log` row (`tool = "replay"`) as well as the replay log row? Default here: no (D6).
3. How should stored fragment text be erased when a source document must be forgotten? Default here: nothing deletes it; a future change owns erasure, with legal hold taking precedence.
4. Should `audit.replay_as` be narrowed by default to a dedicated `auditor` role? Default here: `admin`, as "Default action permissions" requires.
5. Should replays be rate-limited per principal? Default here: no.
