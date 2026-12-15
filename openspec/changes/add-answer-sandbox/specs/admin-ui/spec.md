## ADDED Requirements

### Requirement: Sandbox page

The admin UI SHALL serve the sandbox at `/chat`, titled "Chat", as the first link in a **Test** group of the sidebar after the Operate group, with the palette entry "Ask a question" and the shortcut `G T`. `/sandbox` MUST redirect permanently to `/chat`, and the Explore group MUST NOT list the page. The page MUST reach the pipeline only through a route handler under `src/app/api/proxy/sandbox/` that streams events without buffering.

#### Scenario: Asking from the page

- **WHEN** `bob` opens `/chat` and submits a question
- **THEN** steps appear in the Reasoning tab before the answer appears

#### Scenario: Chat is in the Test section

- **WHEN** a signed-in user opens any page
- **THEN** the sidebar shows a Test group after Operate with a Chat link to `/chat`
- **AND** the Explore group lists Graph, Vectors and Entities only

#### Scenario: Old address redirects

- **WHEN** a user opens `/sandbox`
- **THEN** the browser lands on `/chat`

#### Scenario: Shortcut

- **WHEN** a user presses `G` then `T` outside a text field
- **THEN** the browser navigates to `/chat`

### Requirement: Sandbox inspector

The page SHALL show, for the selected answer, an inspector with four tabs: Reasoning (model turns, tool calls and results in order), Context window (each block with its token count and a bar of tokens by kind), Sources (fragments by tool call, each with label, title, source, URI, classification, score, tokens and a cited or unused marker), and Graph (the nodes and edges involved in the answer).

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

Every new shared component on the Chat page SHALL have a story, including `ContextGraph` (with an empty retrieval role and a capped graph), `ContextFunnel` and `SelectionReason`. The page MUST pass the accessibility and layout gates with no exception for `/chat`. An e2e spec MUST ask a question as `alice` and as `bob` against the chat stub, checking the answer, a resolved citation, the Sources links, a reason under each source, the funnel, and the Graph tab's roles and list.

#### Scenario: e2e

- **WHEN** `make e2e` runs
- **THEN** the Chat spec passes for `alice` and `bob`, and `bob`'s Graph tab contains no concept that has only confidential evidence

### Requirement: Chat graph view

The Chat inspector SHALL have a **Graph** tab that draws the selected answer's latest `graph_context`, with nodes coloured and patterned by role and a legend naming each role: used by the model, added by retrieval, and linked to your sources. Linked nodes MUST be labelled as not used to build the answer. When no node has the retrieval role, the tab MUST say that retrieval doesn't add graph context yet. When nodes were left out, it MUST say how many.

#### Scenario: Roles are drawn with a legend

- **WHEN** an answer's trace has two `used` nodes and five `linked` nodes
- **THEN** the Graph tab draws seven nodes in two role styles with a legend

#### Scenario: Retrieval doesn't use the graph yet

- **WHEN** no node has the `retrieval` role
- **THEN** the tab says that retrieval doesn't add graph context yet

### Requirement: Chat graph node list

The Graph tab SHALL list the drawn nodes grouped by role, reachable by keyboard, each item giving the node's reason and linking to the concept on `/graph`. Choosing a node MUST highlight the fragments it is linked to, and choosing a fragment MUST highlight its linked nodes.

#### Scenario: Grouped and labelled

- **WHEN** an answer's trace has two `used` nodes and five `linked` nodes
- **THEN** the list groups them under "Used by the model" and "Linked to your sources (not used to build this answer)"

#### Scenario: Keyboard path

- **WHEN** a keyboard user tabs into the Graph tab
- **THEN** focus reaches the node list, and each item names its role and reason and links to `/graph`

#### Scenario: Fragment and node highlight each other

- **WHEN** a user selects node `Wire transfer`, linked to `F2`
- **THEN** `F2` is highlighted in the Sources tab

### Requirement: Chat source reasons

The Sources tab SHALL show, under each fragment, one plain-language sentence built from retrieval's explanation, for example "2nd by meaning, 1st by keywords; kept within the budget", with the ranks and scores behind it on demand. The reasons MUST be labelled as computed by openCG, separately from the model's own reasoning text.

#### Scenario: A reason under each source

- **WHEN** an answer's retrieval returned four fragments with explanations
- **THEN** each of the four fragments in Sources shows a reason sentence, and expanding it shows its dense and keyword ranks and scores

### Requirement: Chat context funnel

The Context window tab SHALL open with "How this context was built": the explanation's funnel as a row of stages with their counts, including the budget cuts by title. The entitlement step MUST appear only when the trace contains it.

#### Scenario: The funnel heads the context window

- **WHEN** a user opens the Context window tab
- **THEN** it begins with "How this context was built" and the funnel's stages and counts

#### Scenario: Readers see no entitlement step

- **WHEN** `bob` (role `reader`) asks a question
- **THEN** the funnel shows no entitlement step
