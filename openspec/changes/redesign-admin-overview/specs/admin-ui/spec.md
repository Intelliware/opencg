## MODIFIED Requirements

### Requirement: Overview dashboard at /

The admin UI home page SHALL be an overview built only from pipeline read endpoints: four linked stat cards (entities, queries in the last 7 days, relationships to review, available connectors), a 14-day query activity chart, entities by source, and recent queries and ingestion runs panels. Every number MUST be a true total for the caller or say exactly what it counts, and a failed read MUST NOT be shown as zero or empty.

#### Scenario: Dashboard renders from existing endpoints

- **WHEN** an operator opens `/` with the stack running
- **THEN** the page reads only the audit, entity list, entity source count, graph edge and ingestion connector and run endpoints
- **AND** the stat cards, the activity chart, the sources list and both recent panels render with live values

#### Scenario: Dashboard degrades gracefully

- **WHEN** the ingestion service is stopped and an operator opens `/`
- **THEN** the Connectors card and the Recent ingestion runs panel each show an error naming ingestion, not `0` or an empty list
- **AND** the remaining cards render normally

#### Scenario: Top sources count the whole visible catalogue

- **WHEN** an operator opens `/` and their visible catalogue holds 5,600 entities, all from source `git`
- **THEN** the top-sources card shows `git` with 5,600
- **AND** the "Entities" stat card shows 5,600

#### Scenario: Entity counts are totals, not page sizes

- **WHEN** the caller may see 7,573 entities, all with source `git`
- **THEN** the Entities card shows 7,573 and Entities by source shows 7,573 for `git`, not a count taken from one page of entities

#### Scenario: The query count says what it counts

- **WHEN** 87 queries were audited in the last 7 days and older ones exist
- **THEN** the Queries card shows 87
- **AND** when the newest 200 audit rows all fall within the last 7 days, it shows "200+" with a caption saying the overview reads the newest 200, never "200" alone

#### Scenario: Quiet days are drawn as zero

- **WHEN** no query was audited on one of the last 14 days
- **THEN** the activity chart shows a zero bar for that day rather than leaving it out

#### Scenario: Plain labels and card links

- **WHEN** an operator opens `/`
- **THEN** no card is labelled "Candidate edges"; the candidate count is "Relationships to review" with a one-line explanation
- **AND** the stat cards link to `/entities`, `/queries`, `/graph?tab=candidates` and `/ingestion`, each source to `/entities?source=<source>`, and each recent query to `/queries/<id>`

#### Scenario: Empty panels point into the admin UI

- **WHEN** `/` renders on a stack with no entities, queries or runs
- **THEN** the empty panels link to `/ingestion#run-now` or `/help#connect`, and no text on the page mentions a `make` command

## ADDED Requirements

### Requirement: Overview reads report their status

The overview SHALL read each pipeline endpoint at most once per page render, shared by every card that uses it. Each read MUST report whether it succeeded and, if not, which service failed: ingestion for the ingestion reads, the pipeline otherwise. A 401 MUST still send the user to sign in, and a 403 MUST still show the permission page.

#### Scenario: One read per endpoint

- **WHEN** the overview renders the Queries card, the activity chart, the recent queries panel and the checklist
- **THEN** the pipeline receives exactly one `/audit/recent` request for that page view

#### Scenario: Sign-in and permission redirects are kept

- **WHEN** the pipeline answers an overview read with 401 in `oidc` mode
- **THEN** the browser is sent to sign in and returns to `/` afterwards
- **AND** a 403 shows the permission page instead of the overview

### Requirement: Overview loading and error states per card

While its data loads, each overview card SHALL show a skeleton of its final height, and cards MUST NOT move as others finish. A card whose read failed MUST keep its title and height and show the card variant of the error state: a plain title, the service that failed, a Retry that fetches the data again without a full reload, and a link to the help page's service status.

#### Scenario: A slow ingestion service holds only its cards

- **WHEN** the ingestion service takes five seconds to answer and an operator opens `/`
- **THEN** the Entities, Queries, activity and recent queries cards render first, the ingestion cards show skeletons, and the measured layout shift is below 0.1

#### Scenario: Retry recovers a card

- **WHEN** ingestion comes back and the operator activates Retry on the Connectors card
- **THEN** the card shows the connector count without a full browser reload

#### Scenario: The card error is a section heading

- **WHEN** a card shows its error state
- **THEN** its heading is an `h3` below the card's `h2` title, and the page still has exactly one `h1`

### Requirement: Getting-started checklist on the overview

The overview SHALL show a getting-started checklist while either step is incomplete: "Add a repository", done when the caller can see at least one entity and linking to `/ingestion#run-now`; and "Connect an AI tool and ask it a question", done when at least one query is audited and linking to `/help#connect`. A step whose read failed MUST say it couldn't be checked, not that it is undone.

#### Scenario: A fresh stack

- **WHEN** an operator opens `/` on a stack with no entities and no audited queries
- **THEN** the checklist shows both steps as not done, each with its link

#### Scenario: Steps tick off from real data

- **WHEN** an ingestion run adds entities and the operator reloads `/`
- **THEN** "Add a repository" shows as done
- **AND** after an AI tool's first audited query, the checklist is no longer shown

#### Scenario: A failed read is not an undone step

- **WHEN** the audit read fails
- **THEN** the second step says "Couldn't check" rather than "Not done"

### Requirement: Overview has no accessibility exceptions

`/` and the overview's components SHALL pass the automated accessibility checks in both themes with no entry in the accessibility exceptions file. The file MUST NOT list `/`, and MUST NOT list a story of `StatCard`, `RankedList`, `BreakdownCard`, `OverviewCard`, `ActivityList`, `GettingStarted` or `ErrorState`.

#### Scenario: The overview passes axe in every state

- **WHEN** the accessibility spec checks `/` in each theme, and the Storybook check runs the empty, loading and error stories of every overview component
- **THEN** axe reports no `serious` or `critical` violation, and the exceptions file has no entry for `/` or for those components

#### Scenario: Chart legends pass in Storybook

- **WHEN** `make storybook-a11y` checks the `BreakdownCard` stories, including one with two series
- **THEN** no violation is reported, and the exceptions file lists no `BreakdownCard` story
