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

### Requirement: Editing a description on the entity page

For an admin, the entity page's Description row SHALL offer Edit, which turns it into a text area with a 300-character counter, Save and Cancel, and SHALL offer "Reset to the document's own text" when the description was edited. The row SHALL note who edited it and when. Saving MUST go through the shared admin write helper and a proxy route, and MUST show the helper's error on failure. Readers MUST NOT see Edit.

#### Scenario: Admin edits and saves

- **WHEN** an admin edits a document's description on `/entities/{id}` and saves
- **THEN** the row shows the new text and "Edited by <principal> on <date>"
- **AND** a reload shows the same text

#### Scenario: Reader sees no edit control

- **WHEN** a reader opens the same page
- **THEN** the Description row has no Edit button

#### Scenario: Edited description differs from the document

- **WHEN** an edited description differs from `metadata.description_derived`
- **THEN** the row shows the document's own text beneath it, labelled, with "Reset to the document's own text"
