## ADDED Requirements

### Requirement: Understanding on the entity page

The entity page SHALL show, for a document, an Understanding section under the description with the understanding text, the model and date it was written, a note when only the start of the document was read, and the quality score with its rating count, labelled provisional below three ratings and "Not rated yet" with none. A document without an understanding SHALL say so. Chunks MUST NOT show the section.

#### Scenario: Rated document

- **WHEN** a user opens a document with an understanding rated by five people with a mean of 4.2
- **THEN** the section shows the text, "Written by <model> on <date>" and "4.2 · 5 ratings"

#### Scenario: Provisional score

- **WHEN** a document has two ratings
- **THEN** the score is labelled "Provisional · 2 ratings"

### Requirement: Rating control

The Understanding section SHALL include a rating control: five options from "1, wrong" to "5, exact" in a fieldset whose legend asks how well the understanding captures the document, operable with arrow keys, with an optional comment of up to 500 characters and Save. It SHALL show the caller's current rating, update the score in place after saving through the shared admin write helper, and show the helper's error on failure. `UnderstandingCard` and `RatingControl` MUST have stories for no understanding, unrated, provisional, rated, the caller's rating set, and an error.

#### Scenario: Reader rates from the entity page

- **WHEN** a reader picks 2, adds a comment and saves
- **THEN** the control shows their rating as 2 and the score and count update without a reload

#### Scenario: Keyboard only

- **WHEN** a keyboard user tabs into the control and presses the right arrow twice and Enter on Save
- **THEN** a rating of 3 is saved

### Requirement: Quality in the entity list and concept panel

The entity list SHALL show each document's quality score as a badge and offer a Quality sort. The concept panel's source documents SHALL show each document's description and quality badge, and the first document's Understanding section with the rating control.

#### Scenario: Sort by quality

- **WHEN** an operator picks the Quality sort on `/entities`
- **THEN** documents are listed highest score first, unrated last

#### Scenario: Rating from the concept panel

- **WHEN** a reader opens a concept's panel and rates the first source document's understanding
- **THEN** the rating is saved and the panel shows the updated score
