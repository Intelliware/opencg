## MODIFIED Requirements

### Requirement: Retrieval result keeps usage out of the model's context

The text content of a successful `opencg/retrieve_for_context` result SHALL be JSON with only `correlation_id` and `fragments`, plus `coverage` when the pipeline returns a non-null `coverage`. The usage envelope and the final context hash SHALL be returned in the result's `_meta`, under `opencg/usage` and `opencg/final_context_hash`. When the pipeline's `coverage` is `null`, the text content MUST NOT contain a `coverage` key. The tool's advertised description and input schema SHALL NOT depend on coverage.

#### Scenario: Text content has no usage

- **WHEN** a client calls `opencg/retrieve_for_context` and the pipeline returns fragments with usage
- **THEN** the text content parses as JSON with keys `correlation_id` and `fragments` only, plus `coverage` when the pipeline returned one
- **AND** `_meta["opencg/usage"]` holds the usage envelope

#### Scenario: Coverage reaches the model

- **WHEN** a client calls `opencg/retrieve_for_context` and the pipeline returns a non-null `coverage`
- **THEN** the text content parses as JSON with keys `correlation_id`, `fragments` and `coverage`
- **AND** `coverage` is the pipeline's object, unchanged

#### Scenario: Coverage off

- **WHEN** a client calls `opencg/retrieve_for_context` and the pipeline returns `coverage: null`
- **THEN** the text content parses as JSON with keys `correlation_id` and `fragments` only

#### Scenario: Tool listing does not mention coverage

- **WHEN** a client calls `tools/list`
- **THEN** `opencg/retrieve_for_context`'s description and input schema contain no `coverage` property or mention of coverage, so the listing is the same whether the pipeline's switch is on or off
