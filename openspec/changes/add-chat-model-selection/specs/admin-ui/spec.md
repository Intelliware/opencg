## ADDED Requirements

### Requirement: Sandbox model picker

The Chat page SHALL load the caller's models through a route handler under `src/app/api/proxy/sandbox/` and SHALL show a model picker beside the question box, preselecting the tenant default when it is available, otherwise the first available model, and showing unavailable models disabled with their reason. The picker MUST be a shared component in `src/components/` with a `*.stories.tsx` neighbour.

#### Scenario: Unavailable model

- **WHEN** one of the caller's models is unavailable
- **THEN** its option is disabled and shows the reason

#### Scenario: Default model unavailable

- **WHEN** the tenant default is unavailable and a second model is available
- **THEN** the picker preselects the second model

### Requirement: Sandbox model per question

The Chat page SHALL send the chosen model with each question, keep the choice only in the tab's state, and show the answering model's label on each answer. With exactly one model it SHALL show that model's label instead of a picker.

#### Scenario: Choosing a model

- **WHEN** `bob` selects a non-default model and asks a question
- **THEN** the request carries that model's ID and the answer's header shows its label

#### Scenario: One model

- **WHEN** exactly one model is offered to the caller
- **THEN** the page shows its label as text and no select control

### Requirement: Model picker coverage

The model picker SHALL have stories for one model, several models, and an unavailable model, SHALL pass the Storybook accessibility gate in both themes, and SHALL be exercised by an e2e test that asks a question on a non-default model.

#### Scenario: e2e on a second model

- **WHEN** the e2e suite runs against a stack whose chat stub serves two model names
- **THEN** a question asked on the non-default model shows that model's label on its answer
