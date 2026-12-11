## MODIFIED Requirements

### Requirement: Interactive graph exploration view

The `/graph` page SHALL provide a force-directed graph exploration view ("Map" tab) that renders concepts as nodes and relationships as edges, seeded from a focused concept and expandable by navigation. The Map view SHALL be the **default** view of the `/graph` page when no `tab` query parameter is given. The view SHALL consume `GET /graph/traverse` via the graph proxy, and MAY read the community fields and routes of the knowledge graph through the same proxy. The existing Concepts, Candidate review, and Vocabulary tabs and their behaviour MUST remain unchanged and reachable.

#### Scenario: Map is the default graph view

- **WHEN** an operator opens `/graph` with no `tab` query parameter
- **THEN** the Map view is rendered (seeded from a default concept) rather than the Concepts list, while the Concepts, Candidate review, and Vocabulary tabs remain reachable via their tab links

#### Scenario: Map tab renders the focused neighbourhood

- **WHEN** an operator opens `/graph?tab=map` with a `focus` concept id (or a default seed when none is given)
- **THEN** the client calls `GET /graph/traverse` for that concept and renders the returned `nodes` as a force-directed layout with `edges` drawn between them, labelled relationship by type

#### Scenario: Clicking a node re-centers the graph and opens its detail

- **WHEN** an operator clicks a node in the Map view
- **THEN** that concept becomes the new focus (reflected in the URL query), the traversal is refetched and re-rendered around it, AND the concept's detail card is shown, so the operator can both walk the graph node by node and inspect the selected concept

#### Scenario: Obsidian-style interaction

- **WHEN** an operator interacts with the Map canvas
- **THEN** the layout settles via force simulation, nodes can be dragged, the canvas can be panned and zoomed, the view fits the current neighbourhood after a refocus, and hovering a node spotlights its local cluster

#### Scenario: Core nodes are always labelled

- **WHEN** the Map view renders any neighbourhood
- **THEN** the focused node and "core" nodes (degree at or above the core threshold) display their concept name label at all times

#### Scenario: A selected node's neighbours are labelled

- **WHEN** an operator selects or hovers a node
- **THEN** that node and its directly connected neighbour nodes display their name labels, and the labelling updates dynamically as the selection, hover, or zoom changes

#### Scenario: Candidate inclusion is toggleable and visually distinct

- **WHEN** an operator toggles "include candidates"
- **THEN** the traversal is refetched with `include_candidates` set accordingly, and candidate concepts/edges are rendered with a visually distinct style (e.g. amber / dashed) from confirmed ones in both light and dark themes

#### Scenario: Empty or unreachable graph degrades gracefully

- **WHEN** there is no concept to focus on, or the traverse request fails or returns no nodes
- **THEN** the Map view shows a clear empty/error state (e.g. a prompt to pick a concept) instead of a blank canvas or an unhandled error

#### Scenario: Nodes show their community

- **WHEN** the traversal returns nodes with a `community_id`
- **THEN** each such node is filled with that community's colour, and nodes with a null `community_id` keep the neutral fill

## ADDED Requirements

### Requirement: Map community colours and legend

The Map SHALL fill each node with one of eight token-based community colours chosen from its `community_id`, keep candidate styling on top, and show a `CommunityLegend` listing the communities in view with label and visible size. Choosing a legend entry SHALL highlight its nodes. `CommunityLegend` MUST have a story.

#### Scenario: Legend lists communities in view

- **WHEN** the Map renders nodes from two communities
- **THEN** the legend shows two entries with each community's label and visible size, and choosing one highlights its nodes

#### Scenario: Colours work in both themes

- **WHEN** the Map renders community colours in light and dark themes
- **THEN** every node fill meets the contrast checks the admin UI's quality gates apply

### Requirement: Community in the map detail panel

The Map detail panel SHALL show a Community section with the selected concept's community label, visible size and summary when present, and a "Show community" control. When the concept has no community, the section SHALL say so.

#### Scenario: Summary shown only when returned

- **WHEN** the concept's community response has `summary: null`
- **THEN** the panel shows the label and size with no summary text and no hint that one exists

#### Scenario: No community

- **WHEN** the selected concept's `community` is null
- **THEN** the Community section says the concept is not in a community yet

### Requirement: Show community view

"Show community" SHALL load `GET /graph/concepts/{id}/community` through the graph proxy, render its nodes and edges on the Map, and put `community=<concept id>` in the URL so the view can be shared.

#### Scenario: Opening a shared community link

- **WHEN** an operator opens `/graph?tab=map&community=<concept id>`
- **THEN** the Map renders that concept's community as returned for the operator

#### Scenario: Community unavailable

- **WHEN** the community request returns `503 policy_unavailable`
- **THEN** the Map shows "Access policy unavailable" instead of an empty community
