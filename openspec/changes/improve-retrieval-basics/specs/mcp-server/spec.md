## ADDED Requirements

### Requirement: Retrieval result keeps usage out of the model's context

The text content of a successful `opencg/retrieve_for_context` result SHALL be JSON with only `correlation_id` and `fragments`. The usage envelope and the final context hash SHALL be returned in the result's `_meta`, under `opencg/usage` and `opencg/final_context_hash`. The tool's input schema SHALL declare `filters` with only the `source` and `classification` keys, each a string or an array of strings, and no additional properties.

#### Scenario: Text content has no usage

- **WHEN** a client calls `opencg/retrieve_for_context` and the pipeline returns fragments with usage
- **THEN** the text content parses as JSON with keys `correlation_id` and `fragments` only
- **AND** `_meta["opencg/usage"]` holds the usage envelope

#### Scenario: Unknown filter key rejected by the schema

- **WHEN** a client calls `opencg/retrieve_for_context` with `filters = {"owner": "x"}`
- **THEN** the call fails with `isError: true` and `code = "invalid_arguments"`
