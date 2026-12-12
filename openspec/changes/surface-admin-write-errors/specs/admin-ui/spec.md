## ADDED Requirements

### Requirement: Admin writes report their outcome

Every admin UI write to `/api/proxy/**` SHALL go through one shared client helper. A 2xx response MUST show a success toast naming the action and then refresh the page. Any other response, or no response, MUST show an error toast with the pipeline's message (or a fallback naming the action and status), clear the busy state, and leave the page as it was. A 401 MUST still start sign-in, and a 403 MUST show the permission-denied message.

#### Scenario: Successful promote is confirmed

- **WHEN** an operator clicks "Promote" on a candidate relationship and the proxy answers 200
- **THEN** a "Relationship promoted" toast appears
- **AND** the page refreshes and the row leaves the candidate queue

#### Scenario: Pipeline error message is shown

- **WHEN** a write is answered 400 or 404 with `{"detail": "edge not found"}`, or 409 or 422 with `{"detail": {"code": "invalid_arguments", "message": "type is required"}}`
- **THEN** an error toast shows the pipeline's message
- **AND** the page does not refresh and the row stays

#### Scenario: Validation error from the request schema

- **WHEN** a write is answered 422 with a FastAPI validation body `{"detail": [{"loc": ["body", "reason"], "msg": "Field required"}]}`
- **THEN** the error toast shows the field name and "Field required"

#### Scenario: Server error without a JSON body

- **WHEN** a write is answered 500 with an HTML error page, or the request fails before any response
- **THEN** the error toast reads "Couldn't <action>" with the status, or says the server didn't respond
- **AND** the control's busy state is cleared

#### Scenario: Expired session on a write

- **WHEN** a write is answered 401
- **THEN** the browser is sent to sign in and returns to the same page

#### Scenario: Permission denied on a write

- **WHEN** a write is answered 403
- **THEN** an error toast reads "You don't have permission to <action>."
- **AND** the page does not refresh

### Requirement: Policy outage message on writes

When a write is answered 503 with `detail.code` equal to `policy_unavailable`, the admin UI SHALL show a fixed message saying permissions couldn't be checked because the policy service is unavailable, that nothing was changed, and to try again. It MUST NOT show the pipeline's `detail.message` for this code. Other 503 responses MUST follow the normal error message rules.

#### Scenario: OPA is down during a promote

- **WHEN** an operator promotes a candidate relationship and the proxy answers 503 `{"detail": {"code": "policy_unavailable", "message": "ConnectError: opa:8181"}}`
- **THEN** the error toast says the policy service is unavailable and nothing was changed
- **AND** the toast does not contain "opa:8181"
- **AND** the row stays in the candidate queue

### Requirement: Proxy routes keep the pipeline's write errors

Admin UI route handlers under `src/app/api/proxy/**` that forward a write SHALL answer with the pipeline's status and JSON body when the pipeline answers a non-2xx other than 401 or 403. They MUST NOT replace it with a generic status. If the pipeline can't be reached, the handler MUST answer 502 with a JSON `error` message.

#### Scenario: Entity tombstone during a policy outage

- **WHEN** the pipeline answers `DELETE /entities/E1` with 503 `policy_unavailable`
- **THEN** the admin UI route `DELETE /api/proxy/entities/E1` answers 503 with the same JSON body
- **AND** the entity page shows the policy-outage message

### Requirement: Destructive admin actions are confirmed

Deleting a relationship, tombstoning a concept or an entity, and deprecating a relationship type SHALL first open a shared `ConfirmDialog` built on the vendored Radix dialog, naming what will change. Focus MUST start on Cancel; Cancel, Esc and the close button MUST send nothing. Where the API takes a reason, the dialog MUST offer an optional reason, defaulting to today's fixed text. The browser's `confirm()` MUST NOT be used, and `ConfirmDialog` MUST have stories.

#### Scenario: Cancelling a delete sends nothing

- **WHEN** an operator clicks "Delete" on a candidate relationship and then presses Esc
- **THEN** the dialog closes and no request is sent
- **AND** the row stays

#### Scenario: Deprecating with a reason

- **WHEN** an admin clicks "Deprecate" on a relationship type, types "replaced by depends_on" and confirms
- **THEN** the UI posts `/graph/vocab/{name}/deprecate` with that reason
- **AND** a "Relationship type deprecated" toast appears

#### Scenario: Confirming with no reason keeps the default

- **WHEN** an operator confirms a concept tombstone with the reason field left empty
- **THEN** the request carries the existing default reason, so the audit row's reason is never empty

#### Scenario: Entity tombstone uses the dialog

- **WHEN** an operator clicks "Tombstone" on an entity page
- **THEN** the shared confirmation dialog opens instead of a browser dialog
- **AND** confirming issues `DELETE /api/proxy/entities/{id}`

### Requirement: Write failure test coverage

The admin UI SHALL have vitest coverage of the shared write helper for 200, 400, 401, 403, 404, 409, 422 (both body shapes), 500 (JSON and non-JSON), 503 `policy_unavailable`, another 503, and a network failure. The Playwright suite MUST include a test that stubs a failed promote and checks the error is shown and the relationship is unchanged.

#### Scenario: Failed promote in the browser

- **WHEN** the e2e test stubs `POST /api/proxy/graph/edges/{id}/promote` to answer 503 `policy_unavailable` and clicks "Promote" on one of the current run's candidates
- **THEN** the policy-outage toast is visible
- **AND** the row is still listed
- **AND** the pipeline still reports the edge as a candidate
