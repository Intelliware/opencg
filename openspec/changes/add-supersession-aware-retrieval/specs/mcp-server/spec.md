## ADDED Requirements

### Requirement: Retrieval tool history option

`opencg/retrieve_for_context` SHALL declare an optional boolean argument `include_superseded` (default `false`) whose description says to use it when the question asks about earlier versions or what changed. The server MUST forward it to `/retrieve` only when the caller sets it, and MUST reject a value that is not a boolean with `invalid_arguments` before calling the pipeline. The fragments' `version` objects MUST reach the model's text content unchanged.

#### Scenario: History is forwarded

- **WHEN** a client calls `opencg/retrieve_for_context` with `{query: "q", include_superseded: true}`
- **THEN** the pipeline request carries `include_superseded = true`

#### Scenario: Absent means the default

- **WHEN** a client calls `opencg/retrieve_for_context` without `include_superseded`
- **THEN** the pipeline request has no `include_superseded` key

#### Scenario: A non-boolean is rejected

- **WHEN** a client calls `opencg/retrieve_for_context` with `include_superseded: "yes"`
- **THEN** the server returns `invalid_arguments` and makes no pipeline request
