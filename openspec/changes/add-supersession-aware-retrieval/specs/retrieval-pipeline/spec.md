## ADDED Requirements

### Requirement: Supersession stage

When `retrieval.supersession.enabled` is on, the retrieval path SHALL run a supersession stage (span `pipeline.supersession`) between hybrid retrieval and entitle. The stage MUST find, in one catalogue lookup per request, which candidates belong to a superseded document. A candidate's document is its parent row, or the candidate itself when it is a document row. With no candidates, the stage MUST make no catalogue query.

#### Scenario: No candidates, no lookup

- **WHEN** hybrid retrieval returns no candidates
- **THEN** the supersession stage runs no catalogue query

### Requirement: When one document supersedes another

Document S SHALL supersede document D only when D's metadata `superseded_by` contains S's `doc_id` or S's `supersedes` contains D's `doc_id`; both are live document rows in the request's tenant; S is not D; both have the same `source`, repository (the non-empty authority of a `scheme://` source URI, as in `git://<repo>/…`) and `classification`; and neither S's `superseded_by` contains D's `doc_id` nor D's `supersedes` contains S's `doc_id`. Any other reference MUST be ignored.

#### Scenario: Declared on the old version

- **WHEN** document `fee-schedule-v1` declares `superseded_by: fee-schedule` and a live document with `doc_id` `fee-schedule` exists in the same repository with the same classification
- **THEN** candidates from `fee-schedule-v1` are superseded

#### Scenario: Declared on the new version

- **WHEN** document `fee-schedule` declares `supersedes: [fee-schedule-v1]`, `fee-schedule-v1` declares nothing, and both are live in the same repository with the same classification
- **THEN** candidates from `fee-schedule-v1` are superseded and candidates from `fee-schedule` are not

#### Scenario: Replacement not ingested

- **WHEN** document `fee-schedule-v1` declares `superseded_by: fee-schedule` and no live document with `doc_id` `fee-schedule` exists, or it is tombstoned
- **THEN** candidates from `fee-schedule-v1` are not superseded

#### Scenario: Another repository cannot retire a document

- **WHEN** a document in repository `git://handbook` declares `supersedes: [fee-schedule-v1]` and `fee-schedule-v1` is in repository `git://pricing`
- **THEN** candidates from `fee-schedule-v1` are not superseded

#### Scenario: A link across classifications is ignored

- **WHEN** a `public` document declares `supersedes` naming a `confidential:payments` document in the same repository
- **THEN** the `confidential:payments` document is not superseded

#### Scenario: Mutual claims are ignored

- **WHEN** documents A and B each declare that they supersede the other
- **THEN** neither is superseded

#### Scenario: A chain leaves the newest version current

- **WHEN** `v1` is superseded by `v2` and `v2` by `v3`, all live in one repository with one classification
- **THEN** candidates from `v1` and `v2` are superseded and candidates from `v3` are not

### Requirement: Superseded candidates ranked last

Unless the request sets `include_superseded`, the supersession stage SHALL move superseded candidates after every current candidate, keeping fused order within each group, before entitle. Entitle MUST still send every candidate to the `opencg.entitlement` policy in one request, and its first-`top_k`-allowed cut MUST follow this order instead of fused order. The audit row's `candidate_ids` MUST stay in fused order.

#### Scenario: One policy call over every candidate

- **WHEN** a `/retrieve` call produces 12 candidates, 3 of them superseded
- **THEN** exactly one OPA entitlement request is sent, with all 12 candidates in it

#### Scenario: The audit row keeps fused order

- **WHEN** the fused order is `fee-schedule-v1`, `fee-schedule`, `other` and `fee-schedule-v1` is superseded
- **THEN** the audit row's `candidate_ids` are `fee-schedule-v1`, `fee-schedule`, `other`, in that order

### Requirement: Superseded versions left out by default

Unless the request sets `include_superseded`, every allowed superseded candidate, within `top_k` or beyond it, SHALL be removed before the token budget is applied. The audit row MUST record each one with `decision = "drop"`, `reason = "superseded"` (not `beyond_top_k`) and `superseded_by` listing the successor documents' entity IDs. A denied superseded candidate MUST keep its `deny` decision.

#### Scenario: The old version is not returned

- **WHEN** a query retrieves chunks from both `fee-schedule` and `fee-schedule-v1`, and `fee-schedule-v1` is superseded by `fee-schedule`
- **THEN** the response contains no fragment from `fee-schedule-v1`
- **AND** the audit row records each `fee-schedule-v1` candidate with `decision = "drop"`, `reason = "superseded"` and `fee-schedule`'s entity ID in `superseded_by`

#### Scenario: Current candidates fill top_k

- **WHEN** `top_k = 5`, entitlement backfill is on, the seven best fused candidates are three superseded and four current, and further current candidates follow in the overfetched list
- **THEN** the response's fragments come only from current documents, up to five, as the budget allows

#### Scenario: A denied superseded candidate stays denied

- **WHEN** a superseded candidate is classified `confidential:payments` and the principal lacks the `payments` role
- **THEN** the audit row records it with `decision = "deny"` and the policy's reason, not `superseded`

### Requirement: Superseded versions on request

When the request sets `include_superseded = true`, entitle SHALL cut to `top_k` in fused order, and the kept superseded candidates MUST then be ranked after every kept current candidate, before the token budget. They MUST count towards `top_k` and the budget like any other candidate. `include_superseded` MUST be a JSON boolean: `/retrieve` MUST reject any other value with HTTP 422.

#### Scenario: History ranks the old version below its replacement

- **WHEN** a request sets `include_superseded = true` and retrieves chunks from both `fee-schedule` and `fee-schedule-v1`
- **THEN** every superseded fragment, `fee-schedule-v1`'s included, comes after every current fragment
- **AND** each `fee-schedule-v1` fragment's `version.status` is `superseded`

#### Scenario: A relevant old version keeps its place in top_k

- **WHEN** a request sets `include_superseded = true` and `top_k = 3`, and the fused order is `fee-schedule`, `fee-schedule-v1`, `c1`, `c2`, `c3`, all allowed
- **THEN** the fragments are `fee-schedule`, `c1`, `fee-schedule-v1`, in that order
- **AND** `c2` and `c3` are recorded as `beyond_top_k`

#### Scenario: A non-boolean is rejected

- **WHEN** a `/retrieve` body sets `include_superseded` to `"yes"`, `"true"`, `1` or `null`
- **THEN** the response is HTTP 422 and no retrieval runs

### Requirement: Fragment version

When the supersession stage runs, a fragment whose document declares `supersedes` or `superseded_by`, or is superseded, SHALL carry a `version` object: `document_id`, `version` and `effective` (declared values, or null), `status` (`current` or `superseded`), and `supersedes` and `superseded_by` (declared lists, empty when undeclared). `status` MUST be `superseded` exactly when the stage found the document superseded.

#### Scenario: The current version says what it replaces

- **WHEN** a fragment comes from `fee-schedule`, which declares `version: "1.5"`, `effective: 2026-09-01` and `supersedes: [fee-schedule-v1]`
- **THEN** its `version` is `{document_id: "fee-schedule", version: "1.5", effective: "2026-09-01", status: "current", supersedes: ["fee-schedule-v1"], superseded_by: []}`

#### Scenario: A declared replacement that is missing

- **WHEN** a fragment comes from a document that declares `superseded_by: fee-schedule` and no live `fee-schedule` exists
- **THEN** its `version.status` is `current` and its `version.superseded_by` is `["fee-schedule"]`

### Requirement: Unversioned fragments unchanged

When the supersession stage runs, a fragment from a document that declares neither `supersedes` nor `superseded_by` and is not superseded SHALL carry no `version` key in the response JSON.

#### Scenario: No version key

- **WHEN** a fragment comes from a document with no declared versions
- **THEN** the fragment's JSON has no `version` key

### Requirement: Supersession switch

`retrieval.supersession.enabled` (default `true`) SHALL turn the supersession stage on or off. When it is off, retrieval MUST behave as without the stage: no catalogue lookup, no reordering, no exclusion and no `version` key, and `include_superseded` MUST be accepted and have no effect. Every `/retrieve` audit row, `outcome = "error"` included, MUST record `retriever_versions.supersession` as `exclude`, `history` or `off`, from the switch and the request.

#### Scenario: Switch off restores the old behaviour

- **WHEN** `OPENCG__RETRIEVAL__SUPERSESSION__ENABLED=false` and a query retrieves chunks from both `fee-schedule` and `fee-schedule-v1`
- **THEN** fragments from both appear in fused order, with no `version` key
- **AND** no supersession lookup query runs
- **AND** the audit row records `retriever_versions.supersession = "off"`

#### Scenario: Mode in the audit row

- **WHEN** the switch is on and a request sets `include_superseded = true`
- **THEN** the audit row records `retriever_versions.supersession = "history"`

#### Scenario: Error rows record the mode

- **WHEN** the switch is on and a default-mode request gets `503 policy_unavailable`
- **THEN** its `outcome = "error"` audit row records `retriever_versions.supersession = "exclude"`

### Requirement: Supersession telemetry

When the stage runs, the `pipeline.supersession` span SHALL record `mode`, `candidates_in`, `superseded` and `demoted` (in history mode, the superseded candidates found before entitle, else 0) and `latency_ms`. After entitle succeeds, the `pipeline.retrieve` span MUST record `superseded_excluded`. Stage latency MUST go to `opencg_stage_latency_seconds{stage="supersession"}`, and `usage.by_stage` MUST include a zero-token `supersession` entry. The stage MUST NOT call a model.

#### Scenario: Exclusions are recorded

- **WHEN** a default-mode request has exactly two superseded candidates, both allowed
- **THEN** the `pipeline.retrieve` span records `superseded_excluded = 2`
- **AND** the `pipeline.supersession` span records `superseded = 2` and `demoted = 0`

### Requirement: Supersession counter

`opencg_retrieval_superseded_total{tenant,action}` SHALL increase, after entitle succeeds, by the allowed superseded candidates removed (`action="excluded"`), or in history mode by the allowed superseded candidates kept within `top_k` and ranked last (`action="demoted"`). Denied candidates MUST never be counted, and a request that fails before entitle completes MUST NOT increase it.

#### Scenario: Exclusions are counted

- **WHEN** a default-mode request excludes two superseded candidates
- **THEN** `opencg_retrieval_superseded_total{action="excluded"}` increases by 2

#### Scenario: History counts the allowed ones

- **WHEN** a history-mode request with `top_k = 10` has two superseded candidates, one denied and one allowed and kept within `top_k`
- **THEN** the `pipeline.supersession` span records `demoted = 2`
- **AND** `opencg_retrieval_superseded_total{action="demoted"}` increases by 1

#### Scenario: Denied candidates are not counted

- **WHEN** a history-mode request's only superseded candidate is classified `confidential:payments` and the principal lacks the `payments` role
- **THEN** `opencg_retrieval_superseded_total{action="demoted"}` does not change

#### Scenario: Policy unavailable counts nothing

- **WHEN** a request with superseded candidates gets `503 policy_unavailable` from entitle
- **THEN** `opencg_retrieval_superseded_total` does not change

### Requirement: Supersession lookup fails closed

A failed supersession lookup SHALL fail the `/retrieve` request rather than return superseded candidates.

#### Scenario: Lookup failure

- **WHEN** the supersession lookup query raises an error
- **THEN** `/retrieve` responds with a server error and returns no fragments

### Requirement: Supersession lookup index

The init script `095_supersession_index.sql` SHALL create a partial GIN index (`jsonb_path_ops`) on `opencg.entity.metadata` for document rows, and MUST be safe to re-run. The supersession lookup MUST use JSONB containment on document rows so the index can serve it. `/readyz` MUST NOT require the index.

#### Scenario: Re-applying the index script is safe

- **WHEN** `095_supersession_index.sql` is applied to a database that already has the index
- **THEN** it completes without error
