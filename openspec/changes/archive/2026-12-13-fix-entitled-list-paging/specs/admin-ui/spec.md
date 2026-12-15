## MODIFIED Requirements

### Requirement: Overview dashboard at /

The admin UI home page SHALL be an overview dashboard composed from pipeline read endpoints: a row of `StatCard`s (recent query count, entity total, candidate-edge count, supported-connector count), a `BreakdownCard` with a Tremor chart of recent query activity from `/audit/recent`, and a `RankedList` of the top five sources by visible entity count from `GET /entities/sources`. A card whose value can't be derived is omitted.

#### Scenario: Dashboard renders from existing endpoints

- **WHEN** an operator opens `/` with the stack running
- **THEN** the page issues reads only to pipeline read endpoints (audit, entities, entity sources, graph edges, ingestion connectors)
- **AND** stat cards, the activity chart, and the ranked list render with live values

#### Scenario: Dashboard degrades gracefully

- **WHEN** one of the underlying reads fails
- **THEN** the affected card renders an error/empty state
- **AND** the remaining cards render normally

#### Scenario: Top sources count the whole visible catalogue

- **WHEN** an operator opens `/` and their visible catalogue holds 5,600 entities, all from source `git`
- **THEN** the top-sources card shows `git` with 5,600
- **AND** the "Entities" stat card shows 5,600
