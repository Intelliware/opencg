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

### Requirement: Map detail panel content and navigation

The Map detail panel SHALL present the selected concept with a readable, information-rich layout sourced from the existing `GET /graph/concepts/{id}` (`ConceptDetail`) payload, and MUST NOT require a new pipeline route or wire-type change other than the `community_id` and `community` fields on `ConceptDetail` and the `GET /graph/concepts/{id}/community` route that the Community section and "Show community" use. The panel MUST show the concept name, state, and description, a metadata block (aliases, a link to the source entity when `source_entity_id` is present, and neighbour degree), a Community section, and a footer with `extractor_version` and creation date when present. Confirmed and candidate neighbours MUST be presented under a segmented Confirmed/Candidate switch with per-group counts.

Each neighbour MUST be rendered by its **peer concept name** (from `Neighbour.peer`), never a raw concept UUID, alongside its relationship type, confidence, and evidence link(s) to the supporting entities. Selecting a neighbour SHALL re-focus the graph on that peer concept, so the operator can walk the graph from the panel.

Concept-level review actions (promote, demote, merge, tombstone) SHALL be available from an actions menu in the panel header. The panel MUST NOT render per-neighbour promote/demote/edit/delete controls; that candidate-edge review workflow remains on the Candidate review tab and is unchanged.

#### Scenario: Neighbours show names, not UUIDs

- **WHEN** the detail panel renders a concept that has confirmed or candidate neighbours
- **THEN** each neighbour row displays the peer concept's name, its relationship type, its confidence, and evidence link(s), and no raw concept UUID is shown

#### Scenario: Selecting a neighbour navigates the graph

- **WHEN** an operator selects a neighbour in the detail panel
- **THEN** the peer concept becomes the new focus, the traversal is refetched and re-centered around it, and the detail panel updates to that peer

#### Scenario: Confirmed and candidate neighbours are segmented

- **WHEN** a concept has both confirmed and candidate neighbours
- **THEN** the panel shows a Confirmed/Candidate switch with each group's count, and the selected group's neighbours are listed

#### Scenario: Concept actions are available without per-neighbour controls

- **WHEN** an operator opens the detail panel's actions menu
- **THEN** promote, demote, merge, and tombstone actions for the selected concept are available, AND no neighbour row exposes promote/demote/edit/delete controls

#### Scenario: The panel shows the concept's community

- **WHEN** the selected concept's `ConceptDetail` carries a non-null `community`
- **THEN** the panel's Community section shows its label and visible size, read from that payload

## ADDED Requirements

### Requirement: Map community colours and legend

The Map SHALL fill each node with one of eight token-based community colours chosen from its `community_id`, keep candidate styling on top, and show a `CommunityLegend` listing the communities in view with label and visible size, read from the response's `communities` list. Choosing a legend entry SHALL highlight its nodes. `CommunityLegend` MUST have a story.

#### Scenario: Legend lists communities in view

- **WHEN** the Map renders nodes from two communities
- **THEN** the legend shows two entries with each community's label and visible size, and choosing one highlights its nodes

#### Scenario: Colours work in both themes

- **WHEN** the Map renders community colours in light and dark themes
- **THEN** a vitest asserts that each of the eight community token pairs (fill and label/border colour) has a WCAG contrast ratio of at least 3:1 in both themes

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
