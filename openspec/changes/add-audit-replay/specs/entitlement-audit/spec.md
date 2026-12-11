## ADDED Requirements

### Requirement: Replay record on each retrieval

Every `opencg.audit_log` row written by a successful `/retrieve` SHALL record `vector_collection` (the sorted collections searched), `vector_snapshot_id` (`rs1:` plus a SHA-256 over the embedding profile fingerprint, the collections and the ordered candidate IDs and scores), the request's `top_k`, `token_budget` and `filters` under `intent_plan.request`, and the retrieval settings and policy revision under `retriever_versions`.

#### Scenario: Snapshot fields are filled

- **WHEN** a reader retrieves and the request succeeds
- **THEN** the audit row's `vector_snapshot_id` starts with `rs1:` and `vector_collection` is not null
- **AND** `intent_plan.request` holds the request's `top_k`, `token_budget` and `filters`

#### Scenario: Equal candidate lists give equal fingerprints

- **WHEN** two retrievals return the same candidates with the same scores from the same collections and embedding profile
- **THEN** their `vector_snapshot_id` values are equal

### Requirement: Scores and text hashes in candidate decisions

Each entry of `candidate_decisions` SHALL carry the candidate's fused `score`, and each `include` entry MUST carry `text_sha256`, the SHA-256 of the fragment text returned. Audit rows MUST still hold no document text.

#### Scenario: Included fragments are hashed

- **WHEN** a retrieval returns 3 fragments
- **THEN** the 3 `include` entries each hold a `score` and a 64-character hex `text_sha256`
- **AND** no column of the row holds any fragment's text

### Requirement: Fragment text store

The text, title and source URI of every returned fragment SHALL be stored once per tenant in `opencg.context_text`, keyed by `(tenant, text_sha256)`, with one batched insert in the same transaction as the `audit_log` row. A text already stored MUST NOT be written again. The table MUST refuse `UPDATE` and `DELETE` by row trigger and `TRUNCATE` by statement trigger.

#### Scenario: Text is stored with the audit row

- **WHEN** a retrieval returns a fragment whose text is not yet stored
- **THEN** after the response a `context_text` row holds that text, the fragment's title and source URI under its hash and the request's tenant

#### Scenario: Store and audit row fail together

- **WHEN** the `context_text` insert fails
- **THEN** no `audit_log` row is written for the request and the response is `500`

#### Scenario: Stored text cannot change

- **WHEN** any code path runs `UPDATE`, `DELETE` or `TRUNCATE` on `opencg.context_text`
- **THEN** the database raises an error and the rows are unchanged

### Requirement: Replay route

The pipeline SHALL expose `POST /audit/{audit_id}/replay` with body `{"mode": "reconstruct" | "rerun"}`, default `reconstruct`, for a row in the caller's tenant. A missing row or another tenant's row MUST answer `404`. Replay MUST NOT write to `opencg.audit_log`.

#### Scenario: Foreign row is not found

- **WHEN** an admin in tenant `acme` replays a row of tenant `default`
- **THEN** the response is `404`, no `audit_replay_log` row is written and the pending `audit.replay` allow row is dropped, so no `access_audit_log` row is written

#### Scenario: Unknown mode is rejected

- **WHEN** an admin sends `{"mode": "rewind"}`
- **THEN** the response is `422`

### Requirement: Reconstruct mode

`reconstruct` SHALL rebuild the returned fragments in order from the row's `final_entity_ids`, recorded scores and `context_text`, recompute the context hash, and answer `verified` when it equals `final_context_hash`, `diverged` when it differs or an included text is missing, and `unverifiable` only when the row predates the snapshot (no `rs1:` snapshot ID, or decisions without `score`). A row that included nothing is checked against `hash_context([])`. It MUST NOT call a model or Qdrant.

#### Scenario: Unchanged record verifies

- **WHEN** an admin reconstructs a row written after this change, after the source documents were re-ingested with new text
- **THEN** the outcome is `verified` and the fragments hold the text as originally returned

#### Scenario: Old rows are unverifiable

- **WHEN** an admin reconstructs a row written before this change
- **THEN** the outcome is `unverifiable` and no fragment text is returned

#### Scenario: A retrieval that returned nothing verifies

- **WHEN** an admin reconstructs a row written after this change whose candidates were all denied or dropped
- **THEN** the outcome is `verified`, because the recomputed empty-list hash equals `final_context_hash`, and no fragments are returned

### Requirement: Rerun mode

`rerun` SHALL run the recorded query, tool, `top_k`, `token_budget` and `filters` (current defaults, reported as `unknown`, for any not recorded) through the same retrieval code as `/retrieve`, with entitlement decided by OPA for the recorded principal, tenant, roles and auth method. It MUST write no `audit_log` row and MUST count its embedding tokens under stage `audit_replay`.

#### Scenario: Rerun uses the recorded identity

- **WHEN** an admin reruns a row recorded for `bob` with roles `["reader"]`
- **THEN** the entitlement input for every candidate names principal `bob` with roles `["reader"]`, not the admin

#### Scenario: Rerun leaves no retrieval row

- **WHEN** an admin reruns any row
- **THEN** the number of `audit_log` rows is unchanged

#### Scenario: A row without recorded settings reruns with current defaults

- **WHEN** an admin reruns a row written before this change, which has no `intent_plan.request`
- **THEN** the recorded query and tool run with the current defaults for `top_k`, `token_budget` and `filters`
- **AND** the report lists those settings as `unknown` and no `audit_log` row is written

### Requirement: Divergence report

A `rerun` SHALL answer `same` or `diverged` with the recorded and current `vector_snapshot_id`, candidates `added`, `removed` and `moved`, `decision_changes` with old and new decision and reason, `text_changes` by `text_sha256`, and differing settings and policy revisions. Score changes alone, with equal order and decisions, MUST NOT count as divergence.

#### Scenario: A newly denied document is reported

- **WHEN** a document returned to `bob` has since been reclassified `confidential:legal` and an admin reruns that row
- **THEN** the outcome is `diverged` and `decision_changes` lists the entity going from `include` to `deny` with the policy's reason

#### Scenario: Unchanged corpus is the same

- **WHEN** nothing changed since the recorded retrieval and an admin reruns it
- **THEN** the outcome is `same` and `added`, `removed`, `decision_changes` and `text_changes` are empty

### Requirement: Replay authorisation

`POST /audit/{audit_id}/replay` SHALL be authorised as the state-changing action `audit.replay`. `rerun` MUST also be allowed `audit.replay_as` by `opencg.admin`, with the recorded tenant, principal and roles as the target. The policy MUST deny `cross_tenant` when the target tenant differs from the replayer's and `role_escalation` when a target role isn't the replayer's.

#### Scenario: Reader may not replay

- **WHEN** a principal with roles `["reader"]` replays a row
- **THEN** the response is `403` and an `access_audit_log` row records `action = "audit.replay"` and `decision = "deny"`

#### Scenario: Replay as a more privileged identity is refused

- **WHEN** an admin without role `legal` reruns a row recorded with roles `["reader", "legal"]`
- **THEN** the response is `403` with reason `role_escalation` and no retrieval runs
- **AND** an `access_audit_log` row records `action = "audit.replay_as"` and `decision = "deny"`

#### Scenario: Replay into another tenant is refused

- **WHEN** an admin in tenant `acme` reruns a row whose recorded tenant is `default`
- **THEN** the response is `403` with reason `cross_tenant` and no retrieval runs

### Requirement: Replay text follows the replayer's entitlement

In both modes, a fragment's text, title and source URI, as stored in `context_text`, SHALL be returned only when the entitlement policy allows the replayer that entity now. Any other fragment MUST carry only its entity ID, `text_sha256`, decision and `text_withheld: true`. Outcomes and diffs MUST be computed on the full text either way.

#### Scenario: Confidential text is withheld from an admin without access

- **WHEN** an admin without role `legal` reconstructs a row that returned a `confidential:legal` fragment
- **THEN** that fragment has `text_withheld: true` and none of its text, title or source URI
- **AND** the outcome is the same as when a replayer with access reconstructs it

### Requirement: Replay log

Every allowed replay SHALL write one row to `opencg.audit_replay_log`, which refuses `UPDATE`, `DELETE` and `TRUNCATE` by trigger, with the actor, actor roles, audit row ID, mode, the identity replayed as, the outcome, a divergence summary and the policy revision, in the same transaction as its `access_audit_log` allow row. If either insert fails, the response MUST be `500` with no replay result.

#### Scenario: A rerun is recorded

- **WHEN** `alice` reruns row 42 recorded for `bob`
- **THEN** an `audit_replay_log` row records `actor = "alice"`, `audit_id = 42`, `mode = "rerun"`, `as_principal = "bob"` and the outcome

#### Scenario: Failed log write returns nothing

- **WHEN** the `audit_replay_log` insert fails
- **THEN** the response is `500` and contains no fragments

#### Scenario: The replay log cannot be emptied

- **WHEN** any code path runs `TRUNCATE opencg.audit_replay_log`
- **THEN** the database raises an error and the rows remain

## MODIFIED Requirements

### Requirement: What the access audit log records

A row SHALL be written to `access_audit_log` for every `deny` and for every `allow` of a state-changing action (`entity.tombstone`, `graph.write`, `vocab.write`, `ingestion.run`, `audit.legal_hold`, `audit.replay`), in the same transaction as the action when the action writes to Postgres. Any other allow row MUST be written before the response is sent, so a failed write fails the request instead of returning success. Allowed read actions and authentication failures MUST NOT be written to this table.

#### Scenario: Denied tombstone is recorded

- **WHEN** a principal with roles `["reader"]` calls `DELETE /entities/{id}`
- **THEN** the response is `403` and the entity is unchanged
- **AND** an `access_audit_log` row records the principal, `action = "entity.tombstone"`, `resource = <id>`, `decision = "deny"` and the policy's reason

#### Scenario: Allowed write is recorded with the real actor

- **WHEN** a principal `alice` with role `admin` promotes a candidate edge
- **THEN** an `access_audit_log` row records `principal = "alice"`, `action = "graph.write"`, `decision = "allow"`

#### Scenario: Failed audit write fails the request

- **WHEN** an admin's allowed `vocab.write` succeeds but its `access_audit_log` insert fails
- **THEN** the response is `500`, not `200`

#### Scenario: Reads and bad tokens are not recorded

- **WHEN** a reader lists entities, and separately a client sends an expired token
- **THEN** no `access_audit_log` row is written for either request

#### Scenario: Allowed legal hold is recorded

- **WHEN** an admin places a legal hold on an audit row
- **THEN** an `access_audit_log` row records `action = "audit.legal_hold"` and `decision = "allow"`, written in the hold's transaction

#### Scenario: Allowed replay is recorded

- **WHEN** an admin replays an audit row
- **THEN** an `access_audit_log` row records `action = "audit.replay"`, `resource = <audit id>` and `decision = "allow"`, written in the replay log's transaction

### Requirement: Policy decisions in the retrieval audit record

Every `opencg.audit_log` row written by `/retrieve` SHALL record, for each candidate in `candidate_decisions`, the `decision` (`include`, `deny` or `drop`), the `reason`, the fused `score`, and for policy decisions the `policy_package` and `policy_revision`. The row MUST record `auth_method` (`oidc`, `none` or `api_key`) and the principal and roles derived by the pipeline, never values from the request body in `oidc` mode.

#### Scenario: Denied and budget-dropped candidates are distinguishable

- **WHEN** a retrieval returns 10 candidates, the policy denies 2 and the token budget drops 3
- **THEN** `candidate_decisions` lists all 10, with 2 `deny` entries carrying the policy package and revision, 3 `drop` entries with `reason = "budget_exhausted"`, and 5 `include` entries

#### Scenario: Body identity cannot spoof the audit row

- **WHEN** in `oidc` mode a client authenticated as `bob` sends `/retrieve` with `identity.principal = "alice"` in the body
- **THEN** the audit row's principal is `bob`
