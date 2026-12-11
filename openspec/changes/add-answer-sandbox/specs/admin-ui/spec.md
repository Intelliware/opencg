## ADDED Requirements

### Requirement: Sandbox page

The admin UI SHALL serve `/sandbox`, titled "Ask", listed in the sidebar's Explore group after Vectors, with the palette entry "Ask a question" and the shortcut `G A`. The page MUST reach the pipeline only through a route handler under `src/app/api/proxy/sandbox/` that streams events without buffering.

#### Scenario: Asking from the page

- **WHEN** `bob` opens `/sandbox` and submits a question
- **THEN** steps appear in the Reasoning tab before the answer appears

#### Scenario: Shortcut

- **WHEN** a user presses `G` then `A` outside a text field
- **THEN** the browser navigates to `/sandbox`

### Requirement: Sandbox inspector

The page SHALL show, for the selected answer, an inspector with three tabs: Reasoning (model turns, tool calls and results in order), Context window (each block with its token count and a bar of tokens by kind), and Sources (fragments by tool call, each with label, title, source, URI, classification, score, tokens and a cited or unused marker).

#### Scenario: Citation opens its source

- **WHEN** a user selects the `F2` chip in an answer
- **THEN** the Sources tab opens with fragment `F2` highlighted

#### Scenario: Links to the catalogue and audit

- **WHEN** the Sources tab shows a fragment from a retrieval
- **THEN** it links to `/entities/<entity_id>` and to `/queries/<audit_id>`

#### Scenario: Reasoning text is labelled

- **WHEN** a `model_turn` event carries reasoning text
- **THEN** the Reasoning tab shows it under the label "The model's own account; not verified"

### Requirement: Sandbox states

The page SHALL show distinct states for not configured (503 `sandbox_unavailable`), rate limited (with the time to retry), busy, provider error, and a first visit with example questions. Model and fragment text MUST be rendered as plain text, never as HTML.

#### Scenario: Not configured

- **WHEN** the route returns 503 `sandbox_unavailable`
- **THEN** the page explains that a chat provider must be configured and links to the help page

#### Scenario: Markup in an answer

- **WHEN** an answer contains `<img src=x onerror=alert(1)>`
- **THEN** the text is shown literally and no element is created from it

### Requirement: Sandbox page coverage

Every new shared component on the sandbox page SHALL have a story, the page MUST pass the accessibility and layout gates, and an e2e spec MUST ask a question as `alice` and as `bob` against the chat stub, checking the answer, a resolved citation and the Sources links.

#### Scenario: e2e

- **WHEN** `make e2e` runs
- **THEN** the sandbox spec passes for `alice` and `bob`
