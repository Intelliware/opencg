## ADDED Requirements

### Requirement: Retrieval result keeps usage out of the model's context

The text content of a successful `opencg/retrieve_for_context` result SHALL be JSON with only `correlation_id` and `fragments`. The usage envelope and the final context hash SHALL be returned in the result's `_meta`, under `opencg/usage` and `opencg/final_context_hash`.

#### Scenario: Text content has no usage

- **WHEN** a client calls `opencg/retrieve_for_context` and the pipeline returns fragments with usage
- **THEN** the text content parses as JSON with keys `correlation_id` and `fragments` only
- **AND** `_meta["opencg/usage"]` holds the usage envelope

### Requirement: Retrieval tool declares its filters

The `opencg/retrieve_for_context` input schema SHALL declare `filters` with only the `source` and `classification` keys, each a non-empty string or a non-empty array of non-empty strings, and no additional properties. The advertised schema MUST accept exactly the values the tool accepts at call time.

#### Scenario: Unknown filter key rejected by the schema

- **WHEN** a client calls `opencg/retrieve_for_context` with `filters = {"owner": "x"}`
- **THEN** the call fails with `isError: true` and `code = "invalid_arguments"`

#### Scenario: Empty filter values

- **WHEN** a client reads the tool's input schema, and calls the tool with `filters = {"source": ""}` or `{"classification": []}`
- **THEN** the schema declares `minLength: 1` for the strings and `minItems: 1` for the arrays
- **AND** each call fails with `code = "invalid_arguments"`
