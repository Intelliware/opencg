## ADDED Requirements

### Requirement: Entity descriptions in the entity browser and page

The entity list SHALL show an entity's description as one truncated line under its title, with the full text as a tooltip, and nothing extra when it is null. The entity page SHALL show a Description row, and Document type and Owner rows when present, above the metadata, and SHALL show descriptions under lineage entries. `EntityRow` and `EntityDetail` stories MUST cover both cases.

#### Scenario: Description under the title

- **WHEN** an operator opens `/entities` and a listed entity has a description
- **THEN** its row shows the title with the description on a muted line beneath it

#### Scenario: No description

- **WHEN** a listed entity's description is null
- **THEN** its row shows the title only, with no empty placeholder line

#### Scenario: Entity page fields

- **WHEN** an operator opens `/entities/{id}` for a document with a description, `doc_type` `policy` and an owner
- **THEN** the page shows Description, Document type `policy` and Owner rows above the metadata JSON
- **AND** each chunk listed under the document shows its own description when it has one

#### Scenario: Stories cover both states

- **WHEN** Storybook builds
- **THEN** `EntityRow` and `EntityDetail` each have a story with a description and one without
