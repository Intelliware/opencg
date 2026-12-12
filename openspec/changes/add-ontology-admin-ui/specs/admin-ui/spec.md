## ADDED Requirements

### Requirement: Ontology section routes

The admin UI SHALL serve the ontology at `/ontology` (concept browser), `/ontology/kinds` (kind review), `/ontology/kinds/[id]` (kind page) and `/ontology/concepts/[id]` (concept page). Each route MUST use the shared page header, have its own loading state and set its document title. The map MUST stay at `/graph`.

#### Scenario: Each ontology route renders

- **WHEN** a signed-in user opens each of the four ontology routes for a visible kind and concept of the current run
- **THEN** each shows one `h1`, a loading skeleton during navigation and no error
- **AND** the document title ends with "· openCG"

### Requirement: Ontology in the navigation and command palette

The sidebar SHALL list "Ontology" in the Explore group directly after Graph, reachable with `G` then `K`. The command palette SHALL offer "Go to Ontology", "Review candidate kinds" and "Find in ontology" with the typed text, and the concept and kind pages' actions as page actions.

#### Scenario: Navigate to the ontology from the keyboard

- **WHEN** a user on `/entities` presses `G` then `K`
- **THEN** the browser opens `/ontology` and the sidebar marks Ontology as the current page

#### Scenario: Find in ontology carries the typed text

- **WHEN** a user types `catalogue` in the palette and runs "Find in ontology “catalogue”"
- **THEN** the browser opens `/ontology?q=catalogue`

#### Scenario: Registry covers ontology commands

- **WHEN** the command registry unit test runs
- **THEN** it finds a command for each ontology navigation entry and each concept and kind page action

### Requirement: Concept browser grouped by kind

`/ontology` SHALL show the caller's visible kinds as a tree, nested by visible parent, with an "Unkinded" entry, and the selected kind's concepts beside it. Search results MUST be grouped under kind headings. The kind, search text, state filter and page MUST be held in the URL.

#### Scenario: Selecting a kind lists its concepts

- **WHEN** a user selects the current run's kind in the tree
- **THEN** the URL gains `kind=<id>` and the list shows that kind's visible concepts, each linking to its concept page

#### Scenario: Search groups results by kind

- **WHEN** a user searches `/ontology` for the current run's ID
- **THEN** the run's concepts are listed under the heading of their kind, and concepts without a visible kind under "Unkinded"

#### Scenario: Paging without totals

- **WHEN** the concept list response has `has_more = true`
- **THEN** the page offers "Next page" and shows no total, page count or per-kind count

### Requirement: Concept page content

The concept page SHALL show the concept's name, state, definition, aliases and kind, its broader and narrower concepts, its other relationships grouped by type, its links and its lineage trail. Every concept and kind it names MUST link to that item's page. The page MUST offer "Open in map".

#### Scenario: A concept page shows its sections

- **WHEN** a user opens the concept page of a run concept with a kind, a link and lineage
- **THEN** the page shows Definition, Links and Lineage sections, and the kind links to `/ontology?kind=<id>`

#### Scenario: Open in map

- **WHEN** a user activates "Open in map" on a concept page
- **THEN** the browser opens `/graph?tab=map&focus=<concept id>`

### Requirement: Kind trail breadcrumbs

Concept and kind pages SHALL show breadcrumbs from "Ontology" through the item's kind and its visible parents. A parent that isn't visible to the caller MUST end the trail, so its child shows as a top-level kind.

#### Scenario: Breadcrumbs follow the kind hierarchy

- **WHEN** a user opens a concept whose kind `Function` has the parent `Code`
- **THEN** the breadcrumbs read Ontology › Code › Function, each linking to its kind in the browser

#### Scenario: A hidden parent ends the trail

- **WHEN** a reader opens a concept whose kind's parent is hidden from them
- **THEN** the breadcrumbs read Ontology › <kind>, with no other crumb

### Requirement: Broader and narrower concepts

The concept page SHALL list as broader each concept that an outgoing `broader` relationship points to, and as narrower each concept with a `broader` relationship to it. Curators MUST be able to promote, demote and remove these relationships and re-type an existing relationship as `broader`. When the vocabulary has no `broader` type, the sections MUST NOT render.

#### Scenario: Re-typing a relationship builds the hierarchy

- **WHEN** an admin re-types a run relationship from concept `A` to concept `B` as `broader`
- **THEN** `A`'s page lists `B` under Broader and `B`'s page lists `A` under Narrower

### Requirement: Kind page content

The kind page SHALL show the kind's name, definition, aliases, state, origin, its visible narrower kinds, its concepts with paging and its lineage. Candidate aliases MUST be shown only when the API returns them.

#### Scenario: A kind page lists its concepts

- **WHEN** a user opens the current run's kind page
- **THEN** the page shows its name, definition and origin, and lists its visible concepts, each linking to its concept page

### Requirement: Lineage trail

The admin UI SHALL show a lineage trail, newest first, giving each row's activity in plain words, its agent, its time and each input's document title, source URI, revision and classification from the snapshot. Backfilled rows MUST say that the revision may be later than the one extracted. Rows for merged elements MUST be nested under their merge.

#### Scenario: A concept traces to its document

- **WHEN** a user opens a run concept's page
- **THEN** its lineage lists an extraction from the run's document with that document's source URI and revision and the extracting model

#### Scenario: A backfilled row is marked

- **WHEN** the lineage response has a row marked as backfilled
- **THEN** that row says the revision shown may be later than the one it was extracted from

### Requirement: Kind review

`/ontology/kinds` SHALL list kinds by state, candidates by default, each with its definition, origin, example concepts and candidate aliases. Curators MUST be able to confirm, reject, rename, edit the definition of, change the parent of and merge a kind through the kind routes, with a confirm step for reject and merge.

#### Scenario: Confirm a candidate kind

- **WHEN** an admin confirms the current run's candidate kind
- **THEN** the UI posts `/graph/kinds/{id}/promote`, the kind leaves the candidate list, and the toast says its candidate aliases still need review

#### Scenario: Rename a kind

- **WHEN** an admin renames the run's kind
- **THEN** the UI patches `/graph/kinds/{id}`, the kind page shows the new name, and the old name is listed among its aliases

#### Scenario: Merge one kind into another

- **WHEN** an admin merges run kind `B` into run kind `A` and confirms
- **THEN** the UI posts `/graph/kinds/merge`, opens `A`'s page, and `B`'s concepts are listed under `A`
- **AND** the confirm dialog showed no number of concepts

### Requirement: Candidate alias review

The kind page and kind review SHALL list each candidate alias with Promote and Reject actions, posting to the alias promote route and deleting the alias label respectively. A promoted alias MUST then appear among the kind's aliases.

#### Scenario: Promote one alias and reject another

- **WHEN** an admin promotes one of the run kind's candidate aliases and rejects the other
- **THEN** the promoted alias is listed among the kind's aliases and neither remains a candidate

### Requirement: Concept kind assignment

The concept page SHALL let a curator assign a visible kind, or clear it, through `PATCH /graph/concepts/{id}` with `kind_id`. The kind picker MUST list confirmed kinds before candidate kinds, mark candidates, and filter without a network request.

#### Scenario: Assign a kind

- **WHEN** an admin picks the run's kind for an unkinded run concept
- **THEN** the UI patches the concept with that `kind_id` and the page shows the kind and its trail

### Requirement: Link editing

The concept page SHALL let a curator create, edit, promote, demote and remove links. The editor MUST take a link type from the link vocabulary and exactly one target: a document from the concept's lineage, a pasted entity ID shown as a preview first, or an `https` IRI with a label. A `409` MUST show that the link already exists.

#### Scenario: Link a concept to a document from its lineage

- **WHEN** an admin adds a `documented_in` link from a run concept to a run document offered in the editor
- **THEN** the UI posts `/graph/concepts/{id}/links` and the Links section lists the confirmed link

#### Scenario: Edit a link's type

- **WHEN** an admin changes that link's type to `defined_in`
- **THEN** the UI patches `/graph/links/{id}` and the link is listed as `defined_in`

#### Scenario: Promote a candidate link

- **WHEN** an admin promotes the run concept's candidate `mentioned_in` link
- **THEN** the UI posts `/graph/links/{id}/promote` and the link shows as confirmed

### Requirement: Owner-written text notice

Every dialog that writes a concept's definition or aliases, or a kind's name or definition, SHALL state that the text will be shown to everyone who can see the item. The kind rename dialog MUST also say that readers who can't see the kind's source documents will see the new name.

#### Scenario: Rename warns that the name is published

- **WHEN** an admin opens the rename dialog for a kind
- **THEN** the dialog states that the new name is shown to everyone who can read the graph, including readers who can't see the documents the kind came from

### Requirement: Hidden ontology items look missing

Opening a hidden kind or concept by URL SHALL render the same not-found state as an ID that doesn't exist, with no name and no error. A write that returns `404` MUST show the same message for a hidden and a missing item.

#### Scenario: Reader opens a legal kind by URL

- **WHEN** `bob` opens the page of a kind induced only from the legal run
- **THEN** the page is identical to the page for a random kind ID

#### Scenario: Reader opens a legal concept by URL

- **WHEN** `bob` opens `/ontology/concepts/<legal concept id>`
- **THEN** the page shows the not-found state and nothing from the legal run

### Requirement: No withheld signals on ontology screens

Ontology screens SHALL show only what the API returned for the caller: no count, gap or label suggesting hidden material. A concept whose kind is hidden MUST read as unkinded. Empty states MUST use the same text for every caller, such as "No kinds to show".

#### Scenario: A public concept with a hidden kind

- **WHEN** a reader opens a visible concept whose kind is hidden from them
- **THEN** the page shows "No kind" and the concept is listed under Unkinded

#### Scenario: Lineage without the confidential rows

- **WHEN** `bob` opens a public run concept that the legal run also mentions
- **THEN** its lineage lists no row from the legal run and nothing that says rows were left out

### Requirement: Ontology screens during a policy outage

When an ontology read returns `503` with `code = "policy_unavailable"`, the affected page or section SHALL show that the access policy is unavailable and show no ontology data. It MUST NOT present the outage as an empty result.

#### Scenario: OPA unavailable on the browser

- **WHEN** the pipeline answers `GET /graph/kinds` with `503 policy_unavailable`
- **THEN** `/ontology` shows the policy-unavailable message, no kinds and no "No kinds to show" text

### Requirement: Graph pages link to concept pages

The concept detail on `/graph` SHALL offer "Open concept page", linking to `/ontology/concepts/<id>`. Once the shared `ConceptPanel` from `redesign-admin-graph-and-vectors` exists, that link MUST be the panel's "Open full page" action.

#### Scenario: From the map to the concept page

- **WHEN** a user activates "Open concept page" (or "Open full page") in the map's concept detail
- **THEN** the browser opens that concept's page

### Requirement: Concept names open the concept panel

On the ontology screens, activating a concept name in a list, a search result, a relationship, a link or a lineage row SHALL open the shared `ConceptPanel` on the right, with the concept in a `concept=<id>` URL parameter, instead of navigating. The panel MUST show the concept's kind and kind trail, and its "Open full page" MUST open `/ontology/concepts/<id>`. Kind names still link to kind pages.

#### Scenario: Quick look from the concept browser

- **WHEN** a user activates a concept name in the `/ontology` list
- **THEN** the panel opens on the right with that concept, the list keeps its scroll and filters, and the URL gains `concept=<id>`

#### Scenario: Esc returns to the list

- **WHEN** the panel is open and the user presses `Esc`
- **THEN** the panel closes and focus returns to the concept name that opened it

### Requirement: Storybook coverage for ontology components

Every shared ontology component SHALL have a `*.stories.tsx` neighbour covering its default, empty and loading states, writer and reader variants, a partial view and the policy-unavailable state where each applies. The Storybook accessibility gate MUST pass on them in both themes with no exceptions entry.

#### Scenario: Stories exist and pass the gate

- **WHEN** `make storybook-a11y` runs
- **THEN** each ontology component has at least one story and none has a `serious` or `critical` violation in either theme

### Requirement: Accessibility gates cover ontology routes

The route accessibility, layout-shift, phone-width and keyboard gates SHALL cover `/ontology`, `/ontology` with a kind selected, `/ontology/kinds`, a kind page and a concept page, in both themes, with no entry in the accessibility exceptions file.

#### Scenario: Phone width

- **WHEN** a concept page with a long source URI renders at 360 px
- **THEN** the page doesn't scroll sideways and the kind tree opens in a sheet

#### Scenario: Axe on ontology routes

- **WHEN** the axe gate runs on the five ontology views in light and dark
- **THEN** it reports no `serious` or `critical` violation

### Requirement: Ontology e2e coverage by role

In `oidc` mode the e2e suite SHALL drive the ontology flows as `alice` and check visibility as `bob` and `carol` against kinds induced from the current run and its legal copy. `bob` MUST see no legal kind or concept, and `carol` MUST see them. In `none` mode the role tests MUST be skipped with a stated reason.

#### Scenario: Reader without the legal role

- **WHEN** `bob` opens `/ontology` and `/ontology/kinds`
- **THEN** no kind induced only from the legal run is listed

#### Scenario: Reader with the legal role

- **WHEN** `carol` opens `/ontology`
- **THEN** the legal run's kind is listed and its concept page shows lineage from the legal document

#### Scenario: Reader edits are refused

- **WHEN** `bob` tries to confirm a visible candidate kind
- **THEN** the page shows the permission-denied message naming "confirm this kind" and the kind stays a candidate
