## ADDED Requirements

### Requirement: Map view of a vector search

The vector page SHALL offer "List" and "Map" views of the current search, with the map selected by `view=map` in the URL. The map MUST be loaded only when selected, through the same-origin route handler `/api/proxy/search/vector/projection`, and MUST NOT be fetched by a search in the list view.

#### Scenario: Open the map

- **WHEN** an operator on `/vectors?q=fee%20schedule&k=20` chooses "Map"
- **THEN** the URL gains `view=map` and the browser posts `{query: "fee schedule", top_k: 20}` to `/api/proxy/search/vector/projection`

#### Scenario: List view costs nothing extra

- **WHEN** an operator searches in the list view
- **THEN** no request is made to `/api/proxy/search/vector/projection`

### Requirement: Map content and text alternative

The map SHALL draw the query as a labelled point and each projected passage as a dot coloured by its document, with a legend of documents. It MUST have `role="img"` and a label giving the passage and document counts, keep the grouped result list as its text alternative, and say that distances are approximate.

#### Scenario: Points and label

- **WHEN** a projection returns 24 points from 9 documents
- **THEN** the map shows 24 dots and a "Your query" point, and its label reads "Map of 24 passages from 9 documents around your query"

#### Scenario: Highlight from the list

- **WHEN** an operator hovers or focuses a result row while the map is shown
- **THEN** that row's dot is highlighted

#### Scenario: Open an entity from the map

- **WHEN** an operator clicks a dot
- **THEN** the browser opens `/entities/<that point's entity_id>`

### Requirement: Map failure keeps the results

When the projection request fails, the vector page SHALL keep showing the search results and show "The map isn't available right now" with a Retry control. The proxy MUST pass a pipeline `503` through with its `code`, not collapse it to `502`. A `401` or `403` MUST be handled as for other proxy calls.

#### Scenario: Projector unavailable

- **WHEN** the pipeline answers the projection with `503` and `code = "projection_unavailable"`
- **THEN** the proxy responds `503` with the same `code`
- **AND** the results list is still shown, the map area shows the message and Retry, and Retry posts the projection again

### Requirement: Vector projection component stories

`VectorProjection` SHALL live in `src/components/` with a `VectorProjection.stories.tsx` covering loading, a full map, a PCA (small) map, no visible points, unavailable, and phone width, in both themes.

#### Scenario: Stories pass the accessibility gate

- **WHEN** `make storybook-a11y` runs
- **THEN** every `VectorProjection` story renders with no serious or critical axe finding
