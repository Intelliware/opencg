## ADDED Requirements

### Requirement: Retrieval explanation for in-process callers

The retrieval stage SHALL return an explanation alongside its result when an in-process caller asks for one. The explanation MUST NOT be part of the `POST /retrieve` response or the MCP tool result, and MUST NOT be placed in a model's context. Explaining MUST NOT change the result: the fragments, their order and their scores are the same with or without it.

#### Scenario: Explanation matches the result

- **WHEN** an in-process caller retrieves the same request twice, once asking for an explanation
- **THEN** both results contain the same fragments in the same order with the same scores
- **AND** the explanation's final ranks are 1 to n in that order

#### Scenario: Not exposed to clients or models

- **WHEN** a client calls `POST /retrieve` or the MCP `retrieve_for_context` tool
- **THEN** the response contains no explanation field

### Requirement: Per-fragment explanation

For each returned fragment the explanation SHALL give its rank and score in the dense leg and in the keyword leg (or that the leg didn't return it), its fused score and final rank, its rerank score when rerank is enabled, whether it replaced a superseded version, and the tokens it counted against the budget.

#### Scenario: Leg ranks are reported

- **WHEN** a fragment is the 2nd dense hit and the 1st keyword hit
- **THEN** its explanation reports dense rank 2 with its similarity and keyword rank 1 with its keyword score

#### Scenario: A fragment found by one leg only

- **WHEN** a fragment is returned by the keyword leg and not by the dense leg
- **THEN** its explanation says the dense leg didn't return it

### Requirement: Retrieval funnel

The explanation SHALL give a funnel for the request: the candidates from each leg, the candidates after fusion, those removed as superseded, those cut for the token budget with their titles, and those returned.

#### Scenario: Budget cuts are named

- **WHEN** two entitled candidates are cut because the token budget is full
- **THEN** the funnel counts two cut for budget and lists their titles

### Requirement: Explanations reveal nothing about hidden rows

Every rank, count and title in an explanation SHALL be computed over the candidates the caller may read, so no part of it depends on rows hidden from the caller. Only when the caller is allowed `audit.search` MUST the funnel also report how many candidates entitlement removed.

#### Scenario: A reader's ranks skip hidden candidates

- **WHEN** a principal with roles `["reader"]` retrieves, and the dense leg's 1st hit is a confidential chunk the reader can't see
- **THEN** the reader's explanation gives the first visible dense hit rank 1
- **AND** the funnel's counts match those for a catalogue without the confidential chunk

#### Scenario: Admins see the entitlement step

- **WHEN** a principal allowed `audit.search` retrieves, and entitlement removes three candidates
- **THEN** the funnel reports three removed by entitlement

#### Scenario: Readers don't see the entitlement step

- **WHEN** a principal with roles `["reader"]` retrieves
- **THEN** the funnel has no entitlement count
